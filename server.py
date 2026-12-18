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
publisher = None
cams = []


async def api(path, payload=None, method='POST'):
    url = 'https://rtc.live.cloudflare.com/v1/apps/'+os.environ['SFU_APP_ID']+'/sessions/'+path
    headers = {"Authorization": "Bearer "+os.environ["SFU_SECRET"]}
    async with client.request(method,url,json=payload,headers=headers) as resp:
        resp.raise_for_status()
        data = await resp.json()
        for item in [data]+data.get("tracks",[]):
            if item.get("errorCode"):
                raise RuntimeError(str(item["errorCode"]))
        return data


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


def bundled_answer(answer):
    """Preserve the shared ICE candidates when aiortc uses MAX_BUNDLE.

    aiortc 1.14 indexes remote media by ICE transport. The last section
    overwrites the first one, even when only the bundle tag has candidates.
    Keep original SDP attributes and only fill missing shared candidates.
    """
    lines = answer["sdp"].splitlines()
    sections = [[]]
    for line in lines:
        if line.startswith("m="):
            sections.append([])
        sections[-1].append(line)
    group = next((s.split()[1:] for s in sections[0] if s.startswith("a=group:BUNDLE ")), [])
    by_mid = {line[6:]: part for part in sections[1:] for line in part if line.startswith("a=mid:")}
    counts = [sum(s.startswith("a=candidate:") for s in part) for part in sections[1:]]
    logging.info("SFU answer ICE counts=%s bundle=%d", counts, len(group))
    if not group or group[0] not in by_mid:
        return RTCSessionDescription(**answer)
    primary = by_mid[group[0]]
    candidates = [s for s in primary if s.startswith("a=candidate:")]
    if not candidates:
        return RTCSessionDescription(**answer)
    for mid in group[1:]:
        part = by_mid.get(mid)
        if not part or part[0].split()[1] == "0" or any(s.startswith("a=candidate:") for s in part):
            continue
        index = part.index("a=end-of-candidates") if "a=end-of-candidates" in part else len(part)
        part[index:index] = candidates
        if "a=end-of-candidates" in primary and "a=end-of-candidates" not in part:
            part.append("a=end-of-candidates")
    return RTCSessionDescription(type=answer["type"], sdp="\r\n".join(
        line for part in sections for line in part)+"\r\n")


async def publish():
    global publisher
    while True:
        pc = RTCPeerConnection(RTCConfiguration(
            iceServers=await publisher_ice(),
            bundlePolicy=RTCBundlePolicy.MAX_BUNDLE))
        try:
            codecs = [c for c in RTCRtpSender.getCapabilities("video").codecs if c.mimeType=="video/H264"]
            for cam in cams:
                trans = pc.addTransceiver(LiveTrack(cam),direction="sendonly")
                trans.setCodecPreferences(codecs)
            await pc.setLocalDescription(await pc.createOffer())
            session = (await api("new"))["sessionId"]
            tracks = [dict(location="local",mid=t.mid,trackName=c.name)
                      for t,c in zip(pc.getTransceivers(),cams)]
            reply = await api(session+"/tracks/new",dict(tracks=tracks,
                    sessionDescription=dict(type="offer",sdp=pc.localDescription.sdp)))
            if len(reply["tracks"])!=3:
                raise RuntimeError("Incomplete publication")
            await pc.setRemoteDescription(bundled_answer(reply["sessionDescription"]))
            logging.info("SFU answer received %s", transport_status(pc))
            async with asyncio.timeout(30):
                while pc.connectionState!="connected":
                    if pc.connectionState in ("failed","closed"):
                        raise ConnectionError("WebRTC handshake failed")
                    await asyncio.sleep(.2)
            publisher = session
            logging.info("Cloudflare SFU connected")
            previous = None
            while pc.connectionState=="connected":
                await asyncio.sleep(6)
                stats = await pc.getStats()
                counts = [s.packetsSent for s in stats.values() if s.type=="outbound-rtp"]
                if len(counts)!=3 or (previous and any(a==b for a,b in zip(counts,previous))):
                    raise RuntimeError("Stalled video sender")
                previous = counts
        except (TimeoutError, ConnectionError) as exc:
            status = transport_status(pc) if pc.getTransceivers() else "initializing"
            logging.error("SFU %s %s", type(exc).__name__, status)
        except Exception:
            logging.exception("SFU connection failed")
        finally:
            publisher = None
            await pc.close()
        await asyncio.sleep(5)


@web.middleware
async def guard(request,handler):
    if PUBLIC:
        try:
            auth = aiohttp.BasicAuth.decode(request.headers.get("Authorization",""))
        except ValueError:
            auth = None
        if not auth or auth.login!="sar" or not secrets.compare_digest(auth.password.encode(),PASSWORD.encode()):
            raise web.HTTPUnauthorized(headers={"WWW-Authenticate":'Basic realm="SAR"'})
    elif request.host.split(':')[0] not in ("localhost","127.0.0.1") or "CF-Ray" in request.headers:
        raise web.HTTPForbidden()
    if request.path=="/live" and urlsplit(request.headers.get("Origin","")).netloc!=request.host:
        raise web.HTTPForbidden()
    return await handler(request)


async def live(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=65536)
    await ws.prepare(request)
    try:
        source = publisher
        if PUBLIC:
            if not source:
                await ws.send_json(dict(wait=True))
                return ws
            session = (await api("new"))["sessionId"]
            remote = [dict(location="remote",sessionId=source,trackName=c.name) for c in cams]
            reply = await api(session+"/tracks/new",dict(tracks=remote))
            mids = {t['mid']:int(t['trackName'][1:])-1 for t in reply["tracks"]}
            if set(mids.values())!={0,1,2}:
                raise RuntimeError("Missing camera")
            await ws.send_json(dict(offer=reply["sessionDescription"],mids=mids))
            ans = await ws.receive_json(timeout=18)
            await api(session+"/renegotiate",dict(sessionDescription=dict(type="answer",sdp=ans["sdp"])),"PUT")
        async def read():
            async for msg in ws:
                break
        reader = asyncio.create_task(read())
        try:
            while not reader.done() and source==publisher:
                state = [c.latest for c in cams]
                await ws.send_json(dict(device=cams[0].detector.device, cameras=[
                    dict(objects=s[1],ready=s[3],loops=c.loops) for s,c in zip(state,cams)]))
                if not PUBLIC:
                    for i,s in enumerate(state):
                        if s[2]:
                            await ws.send_bytes(bytes([i])+s[2])
                await asyncio.sleep(.1)
        finally:
            reader.cancel()
            await asyncio.gather(reader,return_exceptions=True)
    except Exception:
        logging.exception("Viewer disconnected")
    finally:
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
        cams.append(Camera(i,detector,not PUBLIC))
        cams[-1].start()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as client:
        task = asyncio.create_task(publish()) if PUBLIC else None
        yield
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)


async def index(request):
    return web.FileResponse(UI/"index.html",headers={"Cache-Control":"no-store"})


if __name__=="__main__":
    app = web.Application(middlewares=[guard])
    app.cleanup_ctx.append(lifecycle)
    app.router.add_get("/live",live)
    app.router.add_get("/",index)
    app.router.add_static("/",UI)
    web.run_app(app,host="0.0.0.0",port=8080)
