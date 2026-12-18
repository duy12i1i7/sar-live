import asyncio
import logging
import os
import threading
import time
from fractions import Fraction
from pathlib import Path

import av
from av.codec.hwaccel import HWAccel
import cv2
import numpy as np
from aiortc import VideoStreamTrack

FPS = min(30, max(5, int(os.getenv("FPS", "20"))))
W, H = 1280, 720
cv2.setNumThreads(1)


def annotate(frame, detector):
    scale = min(W/frame.width, H/frame.height)
    w, h = max(1, int(frame.width*scale)), max(1, int(frame.height*scale))
    x, y = (W-w)//2, (H-h)//2
    image = np.zeros((H, W, 3), np.uint8)
    image[y:y+h, x:x+w] = frame.reformat(w, h, 'bgr24').to_ndarray()
    sample = np.full((512, 512, 4), 114, np.uint8)
    sample[112:400] = cv2.cvtColor(cv2.resize(image, (512, 288)), cv2.COLOR_BGR2RGBA)
    objects = []
    for a,b,c,d,p in detector(sample):
        l,t,r,bottom = int(a*2.5), max(0,int((b-112)*2.5)), int(c*2.5), min(H-1,int((d-112)*2.5))
        if bottom <= t:
            continue
        cv2.rectangle(image, (l,t), (r,bottom), (136,255,0), 2)
        cv2.putText(image, f'{p:.0%}', (l,max(20,t-4)), cv2.FONT_HERSHEY_SIMPLEX, .6, (136,255,0), 2)
        objects.append(dict(label="person", cx=(l+r)/(2*W), by=bottom/H, conf=p))
    return image, objects


class Camera:
    def __init__(self, number, detector, preview):
        self.name = f"D{number}"
        self.path = Path("videos") / f"{number}.mp4"
        self.detector, self.preview = detector, preview
        self.empty = np.zeros((H,W,3), np.uint8)
        self.latest = (self.empty, [], None, False)
        self.loops = 0

        self.frames = 0
        self.last_log = 0
        self.signature = None
        self.try_gpu = False
        self.first_output = False

    def play_once(self):
        stat = self.path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        if signature != self.signature:
            self.signature = signature
            self.first_output = False
            self.last_log = 0
            self.try_gpu = (os.getenv("DECODER","auto") != "cpu" and
                            os.getenv("DEVICE","cuda") == "cuda")
        accel = HWAccel("cuda", allow_software_fallback=True) if self.try_gpu else None
        with av.open(str(self.path), format="mov", options={"protocol_whitelist":"file"},
                     hwaccel=accel) as src:
            # Some drone files have additional low-resolution preview tracks.
            stream = max(src.streams.video, key=lambda s: (
                not bool(s.disposition & av.stream.Disposition.attached_pic),
                s.width*s.height))
            ctx = stream.codec_context
            ctx.thread_count = 1 if ctx.is_hwaccel else 3
            rate = float(stream.average_rate or 25)
            if not 1 <= rate <= 240:
                rate = 25
            previous, elapsed, due = None, 0., 0.
            start = None
            for frame in src.decode(stream):
                now = time.monotonic()
                if start is None:
                    start = now
                    if not self.last_log:
                        logging.info("%s %s codec=%s profile=%s %dx%d %s %.2f fps decoder=%s",
                                     self.name, self.path, ctx.name, ctx.profile, frame.width,
                                     frame.height, frame.format.name, rate,
                                     "NVDEC" if ctx.is_hwaccel else "CPU")
                        self.last_log = now
                        self.frames = 0
                else:
                    delta = frame.time-previous if previous is not None and frame.time is not None else 0
                    elapsed += delta if 0 < delta <= 1 else 1/rate
                previous = frame.time
                if elapsed+1e-5 < due:
                    continue
                delay = start+elapsed-now
                # If decode or detection falls behind, rebase instead of dropping
                # every remaining frame. Playback may slow down under load.
                if delay < -.15:
                    start = now-elapsed
                elif delay > 0:
                    time.sleep(delay)
                image, objects = annotate(frame, self.detector)
                jpeg = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY,75])[1].tobytes() if self.preview else None
                self.latest = (image, objects, jpeg, True)
                if not self.first_output:
                    self.first_output = True
                    self.last_log = time.monotonic()
                    logging.info("%s first frame processed after %.2fs", self.name, self.last_log-start)
                self.frames += 1
                due = max(due+1/FPS, elapsed)
                now = time.monotonic()
                if now-self.last_log >= 15:
                    logging.info("%s %.2f processed fps, frames=%d, period=%.1fs, loops=%d", self.name,
                                 self.frames/(now-self.last_log), self.frames, now-self.last_log, self.loops)
                    self.last_log, self.frames = now, 0
            if start is None:
                raise ValueError("No decodable frames")
            time.sleep(max(0, start+elapsed+1/rate-time.monotonic()))
            self.loops += 1

    def run(self):
        while True:
            try:
                self.play_once()
            except Exception as exc:
                if self.try_gpu and not isinstance(exc, FileNotFoundError):
                    logging.warning("%s GPU path failed (%s), retrying CPU decode", self.name, exc)
                    self.try_gpu = False
                    self.last_log = 0
                    continue
                self.latest = (self.empty, [], None, False)
                logging.warning('%s %s: %s: %s', self.name, self.path, type(exc).__name__, exc)
                time.sleep(4)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()


class LiveTrack(VideoStreamTrack):
    """Pre-encode a single H.264 stream for all subscribers."""
    def __init__(self, camera):
        super().__init__()
        self.camera = camera
        self.start = time.monotonic()
        self.tick = -1
        self.codec = None

    def setup(self, name):
        codec = av.CodecContext.create(name, "w")
        codec.width, codec.height = W,H
        codec.pix_fmt = "yuv420p"
        codec.time_base = Fraction(1,FPS)
        codec.framerate = FPS
        codec.gop_size = FPS
        codec.max_b_frames = 0
        codec.bit_rate = 2000000
        codec.options = ({"preset":"p3","tune":"ull","zerolatency":"1","profile":"baseline","rc":"cbr"}
                         if name=="h264_nvenc" else
                         {"preset":"veryfast","tune":"zerolatency","profile":"baseline","x264-params":"repeat-headers=1"})
        codec.open()
        self.codec = codec
        logging.info("%s encoder %s", self.camera.name, name)

    def encode(self):
        frame = av.VideoFrame.from_ndarray(self.camera.latest[0], format="bgr24")
        frame.pts = self.tick
        frame.time_base = Fraction(1,FPS)
        if self.codec is None:
            mode = os.getenv("ENCODER","auto")
            try:
                self.setup("libx264" if mode=="cpu" else "h264_nvenc")
            except Exception:
                if mode != "auto":
                    raise
                logging.warning("NVENC unavailable, using libx264")
                self.setup("libx264")
        return self.codec.encode(frame)

    async def recv(self):
        while True:
            self.tick = max(self.tick+1, int((time.monotonic()-self.start)*FPS))
            await asyncio.sleep(max(0,self.start+self.tick/FPS-time.monotonic()))
            packets = await asyncio.to_thread(self.encode)
            if packets:
                return packets[0]
