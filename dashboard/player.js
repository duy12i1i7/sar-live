export const feeds = [0,1,2].map(id=>{
  const video=document.createElement('video')
  video.muted=true
  video.playsInline=true
  video.autoplay=true
  const snapshot=document.createElement('canvas')
  snapshot.width=480
  snapshot.height=270
  return {id,video,snapshot,name:'D'+(id+1),message:'Đang kết nối…'}
})
export let device='…'
let paused=false
export function toggle(){
  paused=!paused
  for(const f of feeds) paused ? f.video.pause() : f.video.play().catch(()=>{})
}
export function current(f){
  return !f.error && f.video.readyState>=2 ? f.result : null
}
function attach(f,stream){
  f.video.srcObject=stream
  f.video.autoplay=!paused
  if(!paused) f.video.play().catch(()=>{})
}
async function subscribe(pc,ws,msg){
  pc.ontrack=e=>{
    const f=feeds[msg.mids[e.transceiver.mid]]
    attach(f,new MediaStream([e.track]))
  }
  pc.onconnectionstatechange=()=>{
    if(pc.connectionState==='failed') ws.close()
  }
  await pc.setRemoteDescription(msg.offer)
  await pc.setLocalDescription(await pc.createAnswer())
  if(pc.iceGatheringState!=='complete') await new Promise(resolve=>{
    pc.onicegatheringstatechange=()=>{if(pc.iceGatheringState==='complete') resolve()}
    setTimeout(resolve,3500)
  })
  ws.send(JSON.stringify(pc.localDescription))
}

export function start(refresh){
  let stopped=false,timer,socket
  function connect(){
    const ws=socket=new WebSocket(new URL('/live',location.href.replace(/^http/,'ws')))
    ws.binaryType='arraybuffer'
    let pc,last=Date.now()
    const watchdog=setInterval(()=>{
      if(Date.now()-last>25000 || (!paused && feeds.some(f=>f.last && Date.now()-f.last>15000))) ws.close()
    },3000)
    ws.onmessage=async({data})=>{
      last=Date.now()
      try{
        if(data instanceof ArrayBuffer){
          const f=feeds[new Uint8Array(data)[0]]
          const bmp=await createImageBitmap(new Blob([data.slice(1)],{type:'image/jpeg'}))
          if(ws.readyState===1){
            if(!f.preview){
              f.preview=document.createElement('canvas')
              f.preview.width=bmp.width
              f.preview.height=bmp.height
              attach(f,f.preview.captureStream(15))
            }
            f.preview.getContext('2d').drawImage(bmp,0,0)
          }
          bmp.close()
          return
        }
        const msg=JSON.parse(data)
        if(msg.wait) return
        if(msg.offer){
          pc=new RTCPeerConnection({iceServers:[{urls:'stun:stun.cloudflare.com:3478'}],bundlePolicy:'max-bundle'})
          return await subscribe(pc,ws,msg)
        }
        device=msg.device
        msg.cameras.forEach(({ready,objects},i)=>{
          const f=feeds[i],v=f.video
          f.error=ready?'':'Chờ videos/'+(i+1)+'.mp4'
          if(!ready){f.result=null;f.last=0;return}
          if(!f.last || v.currentTime!==f.time || paused) f.last=Date.now()
          f.time=v.currentTime
          if(v.readyState<2 || paused) return
          f.snapshot.getContext('2d').drawImage(v,0,0,480,270)
          f.result={snapshot:f.snapshot,objects,count:objects.length}
        })
        refresh(false)
      }catch(e){console.warn(e);ws.close()}
    }
    ws.onclose=()=>{
      clearInterval(watchdog)
      pc?.close()
      for(const f of feeds){
        f.video.srcObject?.getTracks().forEach(t=>t.stop())
        f.video.srcObject=null
        Object.assign(f,{preview:null,last:0,result:null,error:'Đang kết nối lại…'})
      }
      if(!stopped){refresh(true);timer=setTimeout(connect,4000)}
    }
  }
  connect()
  return ()=>{stopped=true;clearTimeout(timer);socket.close()}
}
