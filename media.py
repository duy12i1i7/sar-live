import asyncio
import logging
import os
import threading
import time
from fractions import Fraction
from pathlib import Path

import av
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

    def run(self):
        while True:
            try:
                with av.open(str(self.path), format="mov", options={"protocol_whitelist":"file"}) as src:
                    stream = src.streams.video[0]
                    stream.codec_context.thread_count = 2
                    rate = float(stream.average_rate or 25)
                    start, due, first = time.monotonic(), 0, None
                    for i, frame in enumerate(src.decode(stream)):
                        if first is None:
                            first = frame.time or 0
                        pts = frame.time-first if frame.time is not None else i/rate
                        if pts+1e-5 < due:
                            continue
                        delay = start+pts-time.monotonic()
                        if delay < -.15 and i:
                            continue
                        time.sleep(max(0,delay))
                        image, objects = annotate(frame, self.detector)
                        jpeg = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY,75])[1].tobytes() if self.preview else None
                        self.latest = (image, objects, jpeg, True)
                        due = max(due+1/FPS, pts)
                    if first is None:
                        raise ValueError("Empty video")
                    time.sleep(max(0, start+pts+1/rate-time.monotonic()))
                    self.loops += 1
            except Exception as exc:
                self.latest = (self.empty, [], None, False)
                logging.warning('%s: %s', self.name, exc)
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
