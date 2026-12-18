"""Offline WebRTC smoke test. No Cloudflare credentials or video uploads."""
import asyncio
import os
import aiortc
import server

async def check_turn():
    from unittest.mock import AsyncMock, MagicMock, patch
    from aiortc.rtcicetransport import connection_kwargs
    response = MagicMock()
    response.json = AsyncMock(return_value={"iceServers":[
        {"urls":["stun:stun.cloudflare.com:3478"]},
        {"urls":["turn:turn.cloudflare.com:3478?transport=udp",
                 "turns:turn.cloudflare.com:443?transport=tcp"],
         "username":"short-lived","credential":"temporary"}]})
    http = MagicMock()
    http.post.return_value.__aenter__.return_value = response
    with patch.dict(os.environ, TURN_KEY_ID="test", TURN_KEY_API_TOKEN="dummy"), patch.object(server,"client",http,create=True):
        options = connection_kwargs(await server.publisher_ice())
        assert options["turn_server"] == ("turn.cloudflare.com",443)
        assert options["turn_ssl"] and options["turn_transport"]=="tcp"
        assert options["turn_password"]=="temporary"
        response.raise_for_status.side_effect = ValueError("mock failure")
        assert len(await server.publisher_ice())==1
        print("PASS mocked TURN TLS configuration and direct fallback")


async def check():
    await check_turn()
    import logging
    logging.getLogger("aioice").setLevel(logging.INFO)
    import aioice.ice
    try:
        aioice.ice.get_host_addresses(use_ipv4=True, use_ipv6=False)
    except PermissionError:
        aioice.ice.get_host_addresses = lambda **kw: ["127.0.0.1"]
    os.environ["ENCODER"]="cpu"
    config = aiortc.RTCConfiguration(iceServers=[],bundlePolicy=aiortc.RTCBundlePolicy.MAX_BUNDLE)
    peers = {}
    server.RTCPeerConnection = lambda _: aiortc.RTCPeerConnection(config)
    server.cams = [server.Camera(i,None,False) for i in range(1,4)]
    for i,cam in enumerate(server.cams):
        cam.empty[:] = (i+1)*50

    async def local_api(path,payload=None):
        if path=="new":
            sid = str(len(peers))
            peers[sid] = aiortc.RTCPeerConnection(config)
            return {"sessionId":sid}
        sid = path.split("/")[0]
        peer = peers[sid]
        assert len(payload["tracks"]) == 1
        await peer.setRemoteDescription(aiortc.RTCSessionDescription(**payload['sessionDescription']))
        await peer.setLocalDescription(await peer.createAnswer())
        return dict(tracks=payload['tracks'],sessionDescription=vars(peer.localDescription))

    server.api = local_api
    pubs = [server.Publication(c) for c in server.cams]
    server.publications[:] = pubs
    tasks = [asyncio.create_task(p.run()) for p in pubs]
    try:
        async with asyncio.timeout(40):
            while not all(server.sources()):
                await asyncio.sleep(.1)
            initial = server.sources()
            assert len(set(s for s,n in initial))==3
            for i,(sid,name) in enumerate(initial):
                assert name==f"D{i+1}"
                frame = await peers[sid].getTransceivers()[0].receiver.track.recv()
                assert abs(frame.to_ndarray(format="bgr24").mean()-(i+1)*50)<8
            print("PASS three independent H.264 WebRTC sessions")
            original = server.api
            async def missing(path,payload=None):
                if path=="new":
                    return dict(sessionId="viewer")
                assert [t["sessionId"] for t in payload["tracks"]]==[s for s,n in initial]
                return server.check_reply({"tracks":[{},{"trackName":"D2","errorCode":"not_found_track_error"},{}]},payload)
            server.api = missing
            assert not await server.subscribe(None,initial)
            assert not any(p.restart.is_set() for p in pubs)
            await asyncio.sleep(3.2)
            assert not await server.subscribe(None,initial)
            server.api = original
            while not pubs[1].current or pubs[1].current == initial[1]:
                await asyncio.sleep(.1)
            assert pubs[0].current == initial[0] and pubs[2].current == initial[2]
            pubs[1].missing(initial[1])
            assert pubs[1].missing_at is None
            await asyncio.sleep(3)
            print("PASS missing D2 republished, D1 and D3 unchanged")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        for peer in peers.values():
            await peer.close()

if __name__=="__main__":
    asyncio.run(check())
