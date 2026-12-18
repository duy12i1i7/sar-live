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
    peer = aiortc.RTCPeerConnection(config)
    server.RTCPeerConnection = lambda _: aiortc.RTCPeerConnection(config)
    server.cams = [server.Camera(i,None,False) for i in range(1,4)]
    for i,cam in enumerate(server.cams):
        cam.empty[:] = (i+1)*50

    async def local_api(path,payload=None):
        if path=="new":
            return {"sessionId":"local"}
        assert path=="local/tracks/new"
        await peer.setRemoteDescription(aiortc.RTCSessionDescription(**payload['sessionDescription']))
        await peer.setLocalDescription(await peer.createAnswer())
        # In a bundled answer only the primary section needs ICE candidates.
        answer = vars(peer.localDescription)
        lines = []
        section = 0
        for line in answer["sdp"].splitlines():
            if line.startswith("m="):
                section += 1
            if section > 1 and line.startswith(("a=candidate:", "a=end-of-candidates")):
                continue
            lines.append(line)
        assert section == 3 and any(line.startswith("a=candidate:") for line in lines)
        answer["sdp"] = "\r\n".join(lines)+"\r\n"
        return dict(tracks=payload['tracks'],sessionDescription=answer)

    server.api=local_api
    task=asyncio.create_task(server.publish())
    try:
        async with asyncio.timeout(40):
            while not server.publisher:
                if task.done():
                    await task
                await asyncio.sleep(.1)
            for step in range(2):
                frames=await asyncio.gather(*(t.receiver.track.recv() for t in peer.getTransceivers()))
                assert len(frames)==3
                assert all(abs(f.to_ndarray(format="bgr24").mean()-(i+1)*50)<8 for i,f in enumerate(frames))
            await asyncio.sleep(6.3)
            assert server.publisher=="local"
            print("PASS three H.264 WebRTC tracks")
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
        await peer.close()

if __name__=="__main__":
    asyncio.run(check())
