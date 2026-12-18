"""Emulate SFU remote track negotiation with a real WebRTC peer in CI."""
import os
import aiortc
from aiohttp import web
import server

assert os.getenv("DEVICE") == "cpu" and os.getenv("CI") == "true"
peers = {}


async def api(path, payload=None, method=None):
    if path == "new":
        sid = str(len(peers))
        config = aiortc.RTCConfiguration(iceServers=[], bundlePolicy=aiortc.RTCBundlePolicy.MAX_BUNDLE)
        peers[sid] = aiortc.RTCPeerConnection(config)
        return dict(sessionId=sid)
    peer = peers[path.split('/')[0]]
    if method == "PUT":
        await peer.setRemoteDescription(aiortc.RTCSessionDescription(**payload['sessionDescription']))
        return {}
    assert [t["sessionId"] for t in payload["tracks"]] == ["source-1","source-2","source-3"]
    for cam in server.cams:
        trans = peer.addTransceiver(server.LiveTrack(cam), direction="sendonly")
        trans.setCodecPreferences([x for x in aiortc.RTCRtpSender.getCapabilities("video").codecs
                                   if x.mimeType == "video/H264"])
    await peer.setLocalDescription(await peer.createOffer())
    tracks = [dict(mid=t.mid, trackName=c.name) for t,c in zip(peer.getTransceivers(),server.cams)]
    return dict(sessionDescription=vars(peer.localDescription),tracks=tracks)


server.api = api

detector = server.Detector()
for i in range(1,4):
    cam = server.Camera(i,detector,False)
    cam.start()
    server.cams.append(cam)
    pub = server.Publication(cam)
    pub.current = (f"source-{i}", cam.name)
    server.publications.append(pub)
app = web.Application(middlewares=[server.guard])
app.router.add_get('/live',server.live)
app.router.add_get('/',server.index)
app.router.add_static('/',server.UI)
web.run_app(app,host='127.0.0.1',port=8080)
