import asyncio
import logging
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web
from aiortc import (RTCPeerConnection, RTCRtpSender, RTCConfiguration,
                    RTCIceServer, RTCSessionDescription, RTCBundlePolicy)

from engine import Detector
from media import Camera, LiveTrack

logging.basicConfig(level=logging.INFO)
logging.getLogger('aioice').setLevel(logging.WARNING)
PUBLIC = os.getenv("PUBLIC","0") == "1"
PASSWORD = os.getenv("VIEW_PASSWORD","")
UI = Path("dashboard/dist")
publications = []
cams = []


class MissingTracks(RuntimeError):
    def __init__(self, indices):
        super().__init__("SFU tracks unavailable")
        self.indices = indices


def check_reply(data, payload):
    requested = (payload or {}).get("tracks", [])
    missing = {"not_found_track_error","empty_track_error"}
    if data.get("errorCode") in missing:
        raise MissingTracks(range(len(requested)))
    failed = []
    for i,item in enumerate(data.get("tracks", [])):
        if item.get("errorCode") in missing:
            failed.append(next((k for k,req in enumerate(requested)
                                if req.get("trackName")==item.get("trackName")), i))
    if failed:
        raise MissingTracks(failed)
    for item in [data]+data.get("tracks",[]):
        if item.get("errorCode"):
            raise RuntimeError(str(item["errorCode"]))
    return data


async def api(path, payload=None, method='POST'):
    url = 'https://rtc.live.cloudflare.com/v1/apps/'+os.environ['SFU_APP_ID']+'/sessions/'+path
    headers = {"Authorization": "Bearer "+os.environ["SFU_SECRET"]}
    async with client.request(method,url,json=payload,headers=headers) as resp:
        if resp.status == 404 and payload and "tracks" in payload:
            check_reply(await resp.json(), payload)
        resp.raise_for_status()
        return check_reply(await resp.json(), payload)


async def publisher_ice():
    """Keep all TURN credentials on the publisher. Never send them to viewers."""
    servers = [RTCIceServer("stun:stun.cloudflare.com:3478")]
    key, token = os.getenv("TURN_KEY_ID"), os.getenv("TURN_KEY_API_TOKEN")
    if not key and not token:
        return servers
    if not key or not token:
        logging.warning("Incomplete TURN credentials, trying direct WebRTC")
        return servers
    try:
        url = f"https://rtc.live.cloudflare.com/v1/turn/keys/{key}/credentials/generate-ice-servers"
        async with client.post(url, headers={"Authorization":"Bearer "+token},
                               json={"ttl":86400}, timeout=aiohttp.ClientTimeout(total=8)) as resp:
            resp.raise_for_status()
            data = await resp.json()
        endpoint = "turns:turn.cloudflare.com:443?transport=tcp"
        relay = next(item for item in data["iceServers"] if endpoint in item["urls"])
        servers.append(RTCIceServer(endpoint, username=relay["username"], credential=relay["credential"]))
        logging.info("TURN TLS 443 credentials ready")
    except Exception as exc:
        logging.warning("TURN credentials unavailable (%s, status=%s), trying direct WebRTC",
                        type(exc).__name__, getattr(exc, "status", "unknown"))
    return servers


def transport_status(pc):
    dtls = pc.getTransceivers()[0].sender.transport
    ice = dtls.transport
    local = sorted({c.type for c in ice.iceGatherer.getLocalCandidates()})
    remote = sorted({c.protocol for c in ice.getRemoteCandidates()})
    return (f"peer={pc.connectionState} ICE={ice.state} DTLS={dtls.state} "
            f"local={local} remote={remote}")


class Publication:
    def __init__(self, cam):
        self.cam = cam
        self.current = None
        self.restart = asyncio.Event()
        self.missing_at = None

    def missing(self, source):
        # Ignore late errors for a replaced session. Coalesce simultaneous
        # viewers and require a second failed lookup after propagation.
        if self.current != source or self.restart.is_set():
            return
        now = time.monotonic()
        if self.missing_at is None:
            self.missing_at = now
        elif now - self.missing_at >= 3:
            logging.warning("%s SFU publication missing, republishing", self.cam.name)
            self.restart.set()

    async def run(self):
        while True:
            self.restart.clear()
            self.missing_at = None
            pc = RTCPeerConnection(RTCConfiguration(
                iceServers=await publisher_ice(), bundlePolicy=RTCBundlePolicy.MAX_BUNDLE))
            try:
                # A distinct transport per source prevents one missing publication
                # from invalidating the other cameras' publisher sessions.
                trans = pc.addTransceiver(LiveTrack(self.cam), direction="sendonly")
                trans.setCodecPreferences([c for c in RTCRtpSender.getCapabilities("video").codecs
                                           if c.mimeType == "video/H264"])
                await pc.setLocalDescription(await pc.createOffer())
                session = (await api("new"))["sessionId"]
                name = self.cam.name
                track = dict(location="local",mid=trans.mid,trackName=name)
                reply = await api(session+"/tracks/new",dict(tracks=[track],
                        sessionDescription=dict(type="offer",sdp=pc.localDescription.sdp)))
                if len(reply["tracks"]) != 1:
                    raise RuntimeError("Incomplete publication")
                name = reply["tracks"][0].get("trackName") or name
                await pc.setRemoteDescription(RTCSessionDescription(**reply["sessionDescription"]))
                logging.info("%s SFU answer received %s", self.cam.name, transport_status(pc))
                previous = 0
                async with asyncio.timeout(30):
                    while True:
                        if pc.connectionState in ("failed","closed"):
                            raise ConnectionError("WebRTC handshake failed")
                        if pc.connectionState == "connected":
                            stats = await trans.sender.getStats()
                            previous = sum(s.packetsSent for s in stats.values() if s.type=="outbound-rtp")
                            if previous:
                                break
                        await asyncio.sleep(.2)
                self.current = (session,name)
                logging.info("%s Cloudflare SFU connected, sending RTP", self.cam.name)
                while pc.connectionState=="connected":
                    try:
                        await asyncio.wait_for(self.restart.wait(), timeout=6)
                        break
                    except TimeoutError:
                        pass
                    stats = await trans.sender.getStats()
                    count = sum(s.packetsSent for s in stats.values() if s.type=="outbound-rtp")
                    if count <= previous:
                        raise RuntimeError("Stalled video sender")
                    previous = count
            except (TimeoutError, ConnectionError) as exc:
                status = transport_status(pc) if pc.getTransceivers() else "initializing"
                logging.error("%s SFU %s %s", self.cam.name, type(exc).__name__, status)
            except Exception:
                logging.exception("%s SFU connection failed", self.cam.name)
            finally:
                self.current = None
                await pc.close()
            await asyncio.sleep(1 if self.restart.is_set() else 5)


def sources():
    return tuple(pub.current for pub in publications)


async def subscribe(ws, source):
    session = (await api("new"))["sessionId"]
    remote = [dict(location="remote",sessionId=sid,trackName=name) for sid,name in source]
    try:
        reply = await api(session+"/tracks/new",dict(tracks=remote))
    except MissingTracks as exc:
        for i in exc.indices:
            if i < len(source):
                publications[i].missing(source[i])
                logging.warning("%s SFU track unavailable, waiting for retry", cams[i].name)
        return False
    ids = {name:i for i,(_,name) in enumerate(source)}
    mids = {t['mid']:ids[t['trackName']] for t in reply["tracks"]}
    if set(mids.values())!={0,1,2}:
        raise RuntimeError("Missing camera")
    await ws.send_json(dict(offer=reply["sessionDescription"],mids=mids))
    ans = await ws.receive_json(timeout=18)
    await api(session+"/renegotiate",dict(sessionDescription=dict(type="answer",sdp=ans["sdp"])),"PUT")
    for i,pub in enumerate(publications):
        if pub.current == source[i]:
            pub.missing_at = None
    logging.info("Viewer subscribed to D1 D2 D3")
    return True


def is_preview(request):
    # Never serve JPEG frames through the public tunnel, even with a Host override.
    return (request.host.split(':')[0].lower() in ("localhost","127.0.0.1")
            and not any(h in request.headers for h in
                        ("CF-Ray","CF-Connecting-IP","X-Forwarded-For","Forwarded","X-Forwarded-Proto")))


@web.middleware
async def guard(request,handler):
    if PUBLIC:
        try:
            auth = aiohttp.BasicAuth.decode(request.headers.get("Authorization",""))
        except ValueError:
            auth = None
        if not auth or auth.login!="sar" or not secrets.compare_digest(auth.password.encode(),PASSWORD.encode()):
            raise web.HTTPUnauthorized(headers={"WWW-Authenticate":'Basic realm="SAR"'})
    elif not is_preview(request):
        raise web.HTTPForbidden()
    if request.path=="/live" and urlsplit(request.headers.get("Origin","")).netloc!=request.host:
        raise web.HTTPForbidden()
    return await handler(request)


async def live(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=65536)
    await ws.prepare(request)
    preview = is_preview(request)
    if preview:
        for cam in cams:
            cam.preview += 1
    try:
        source = sources()
        if not preview:
            if not source or not all(source) or not await subscribe(ws,source):
                await ws.send_json(dict(wait=True))
                return ws
        async def read():
            async for msg in ws:
                break
        reader = asyncio.create_task(read())
        try:
            while not reader.done() and (preview or source==sources()):
                state = [c.latest for c in cams]
                await ws.send_json(dict(device=cams[0].detector.device, cameras=[
                    dict(objects=s[1],ready=s[3],loops=c.loops) for s,c in zip(state,cams)]))
                if preview:
                    for i,s in enumerate(state):
                        if s[2]:
                            await ws.send_bytes(bytes([i])+s[2])
                await asyncio.sleep(.1)
        finally:
            reader.cancel()
            await asyncio.gather(reader,return_exceptions=True)
    except (ConnectionResetError, aiohttp.ClientConnectionResetError):
        pass
    except Exception:
        logging.exception("Viewer disconnected")
    finally:
        if preview:
            for cam in cams:
                cam.preview -= 1
        await ws.close()
    return ws


async def lifecycle(app):
    global client
    if PUBLIC and (not os.getenv("SFU_APP_ID") or not os.getenv("SFU_SECRET") or len(PASSWORD)<16 or not PASSWORD.isascii()):
        raise RuntimeError("Set SFU_APP_ID, SFU_SECRET and VIEW_PASSWORD (16+ ASCII characters)")
    detector = Detector()
    logging.info("YOLO26n %s warming up", detector.device)
    started = time.monotonic()
    await asyncio.to_thread(detector, bytes(detector.frame_bytes))
    logging.info("YOLO26n ready after %.1fs", time.monotonic()-started)
    for i in range(1,4):
        cams.append(Camera(i,detector,0))
        cams[-1].start()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as client:
        if PUBLIC:
            publications.extend(Publication(cam) for cam in cams)
        tasks = [asyncio.create_task(pub.run()) for pub in publications]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


async def index(request):
    return web.FileResponse(UI/"index.html",headers={"Cache-Control":"no-store"})


if __name__=="__main__":
    app = web.Application(middlewares=[guard])
    app.cleanup_ctx.append(lifecycle)
    app.router.add_get("/live",live)
    app.router.add_get("/",index)
    app.router.add_static("/",UI)
    web.run_app(app,host="0.0.0.0",port=8080)
