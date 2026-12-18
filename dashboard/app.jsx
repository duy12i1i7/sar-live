import React,{useEffect,useState,useRef,useLayoutEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {Battery,BatteryWarning,Wifi,Activity,Radio,Crosshair,ShieldAlert,Cpu,Server,Navigation} from 'lucide-react'
import {feeds,toggle,current,start,device} from './player'
import '@fontsource/inter/latin-400.css'
import '@fontsource/inter/vietnamese-400.css'
import '@fontsource/inter/latin-600.css'
import '@fontsource/inter/vietnamese-600.css'
import '@fontsource/inter/latin-700.css'
import '@fontsource/inter/vietnamese-700.css'
import '@fontsource/jetbrains-mono/latin-700.css'
import './index.css'
import './local.css'

// Shared SAR components from ground-station/dashboard/src/App.jsx.
const FOV_DEG = 78;                       // camera lắp phía TRƯỚC drone
const VN_LABEL = { person: 'Người', fire: 'Lửa', smoke: 'Khói' };
const clamp01 = (v) => Math.min(1, Math.max(0, v));

const signalColor = (pct) => {
  if (pct === null || pct === undefined) return 'var(--text-muted)';
  if (pct >= 60) return 'var(--success)';
  if (pct >= 30) return 'var(--warning)';
  return 'var(--danger, #ff3366)';
};
function DemoRadar({ det, index, select }) {
  const fresh = !!det;
  const objs = (fresh && det.live !== false) ? (det.objects || []) : [];
  return (
    <>
      <div className="panel-header" style={{ display: 'flex', justifyContent: 'space-between' }}>
        <span>RADAR {select}</span>
        <span style={{ color: 'var(--accent)', fontSize: '0.7rem' }}>◎ D{index+1} · {fresh ? objs.length : "—"} người</span>
      </div>
      <div className="radar-grid">
        <div className="radar-circle"></div>
        <div className="radar-circle"></div>
        <div className="radar-circle"></div>
        <div className="radar-cross v"></div>
        <div className="radar-cross h"></div>
        <div className="radar-sweep"></div>
        <div style={{ position: 'absolute', inset: 0, pointerEvents: 'none', background: `conic-gradient(from ${-FOV_DEG / 2}deg, rgba(0,240,255,0.14), rgba(0,240,255,0.03) ${FOV_DEG}deg, transparent ${FOV_DEG}deg 360deg)` }} />
        <div style={{ position: 'absolute', top: '50%', left: '50%', transform: 'translate(-50%,-50%)', width: 0, height: 0, borderLeft: '6px solid transparent', borderRight: '6px solid transparent', borderBottom: '13px solid var(--accent)', filter: 'drop-shadow(0 0 6px var(--accent))', zIndex: 4 }} />
        {objs.map((o, i) => {
          const ang = (o.cx - 0.5) * FOV_DEG * Math.PI / 180;
          const frac = clamp01(((o.by ?? 0.8) - 0.5) / 0.47);
          const r = 0.9 - frac * 0.68;
          const left = 50 + Math.sin(ang) * r * 46;
          const top = 50 - Math.cos(ang) * r * 46;
          const isFire = o.label === 'fire' || o.label === 'smoke';
          const col = isFire ? 'var(--danger)' : 'var(--accent)';
          return <div key={i} className="radar-dot" data-label={VN_LABEL[o.label] || o.label} style={{ left: `${left}%`, top: `${top}%`, background: col, boxShadow: `0 0 10px ${col}` }} />;
        })}
        {objs.length === 0 && (
          <div style={{ position: 'absolute', bottom: 10, width: '100%', textAlign: 'center', color: 'var(--text-muted)', fontSize: '0.68rem' }}>{fresh ? "Chưa phát hiện người" : "Chờ dữ liệu AI"}</div>
        )}
      </div>
    </>
  );
}

function DronePanel({ title, battery, alt, pitch, roll, warning = false, linkDown = null, wifiPercent = null, wifiRssi = null, children }) {
  return (
    <div className="panel" style={{ borderColor: warning ? 'var(--warning)' : 'var(--panel-border)' }}>
      <div className="panel-header" style={{ color: warning ? 'var(--warning)' : 'var(--text-muted)' }}>
        {title}
        {warning && <Activity size={14} className="animate-pulse" />}
      </div>
      <div className="telemetry-grid">
        <div className="stat-box">
          <div className="stat-label">Battery</div>
          <div className="stat-value" style={{ color: battery != null && battery < 50 ? 'var(--warning)' : 'var(--success)' }}>
            {battery != null && battery < 50 ? <BatteryWarning size={18} /> : <Battery size={18} />}{battery == null ? "—" : battery+"%"}
          </div>
        </div>
        <div className="stat-box">
          <div className="stat-label">Drone → RC</div>
          <div className="stat-value" style={{ color: signalColor(linkDown) }}><Wifi size={18} /> {linkDown === null ? '--' : `${linkDown}%`}</div>
        </div>
        <div className="stat-box" style={{ gridColumn: '1 / 3' }}>
          <div className="stat-label">RC → Trạm (WiFi)</div>
          <div className="stat-value" style={{ color: signalColor(wifiPercent) }}>
            <Radio size={18} /> {wifiPercent === null ? '--' : `${wifiPercent}%`}
            {wifiRssi !== null && <span style={{ fontSize: '0.7rem', color: 'var(--text-muted)', marginLeft: 6 }}>{wifiRssi} dBm</span>}
          </div>
        </div>
        <div className="stat-box" style={{ gridColumn: '1 / 3' }}>
          <div className="stat-label">Orientation (Pitch | Roll)</div>
          <div className="stat-value"><Crosshair size={18} color="var(--text-muted)" /> {pitch} | {roll}</div>
        </div>
        <div className="stat-box" style={{ gridColumn: '1 / 3' }}>
          <div className="stat-label">Altitude</div>
          <div className="stat-value">{alt}</div>
        </div>
      </div>
      {children}
    </div>
  );
}
function SysRow({ icon, label, ok, text }) {
  return (
    <div className="sys-item">
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>{icon} {label}</div>
      <span
        className={ok ? 'badge ok' : 'badge'}
        style={ok ? undefined : { background: 'rgba(255,255,255,0.12)', color: 'var(--text-muted)' }}
      >{text}</span>
    </div>
  );
}

const didLoad = f => f.video.readyState>=2 && f.video.videoWidth>0 && !f.error && !f.converting
function Source({index,setIndex,count,label}){
  return <select aria-label={label} value={index} onChange={e=>setIndex(+e.target.value)}>
    {feeds.slice(0,count).map(f=><option key={f.id} value={f.id}>D{f.id+1}</option>)}
  </select>
}

function Camera({id,title,crosshair}){
  const feed=feeds[id], ref=useRef()
  useLayoutEffect(()=>{
    const v=feed.video
    ref.current.append(v)
    return ()=>v.remove()
  },[feed])
  const ready=didLoad(feed)
  return <div className="panel vid-panel">
    <div className="panel-header floating">{title}</div>
    <div className="video-container" ref={ref}/>
    {ready && crosshair && <div className="crosshair"/>}
    {!ready && <div className="empty">{feed.error || feed.message || "Đang mở videos/"+feed.name}</div>}
    {ready && <div className="timeline"><span>{feed.name}</span>PHÁT LẶP · LIVE</div>}
  </div>
}

function DetectionBox({id}){
  const feed=feeds[id], result=current(feed), ref=useRef()
  useLayoutEffect(()=>{
    ref.current.replaceChildren(...(result?[result.snapshot]:[]))
  },[result])
  return <div className="detection-item" data-camera={id+1}>
    <div className="snapshot" ref={ref}/>
    {!result && <div className="empty">D{id+1} — {feed.error?'LỖI VIDEO':'CHỜ AI'}</div>}
    {result && <div className={'det-label'+(result.count?' found':'')}>
      {result.count?'NGƯỜI ×'+result.count:'KHÔNG PHÁT HIỆN'} — D{id+1}</div>}
  </div>
}

function Radar({index,setIndex,count}){
  return <div className="panel radar-panel" title="Vị trí ước lượng trong ảnh, không phải tọa độ GPS">
    <DemoRadar index={index} det={current(feeds[index])} select={
      <Source {...{index,setIndex,count}} label="Nguồn radar"/>}/>
  </div>
}

function GroundStation(){
  const [index,setIndex]=useState(0)
  const ref=useRef()
  useEffect(()=>{
    const canvas=ref.current, v=feeds[index].video
    const draw=()=>{
      if(!v.videoWidth || v.readyState<2) return
      const w=480,h=Math.round(w*v.videoHeight/v.videoWidth)
      if(canvas.width!==w || canvas.height!==h){canvas.width=w; canvas.height=h}
      canvas.getContext('2d').drawImage(v,0,0,w,h)
    }
    draw()
    const timer=setInterval(draw,80)
    return ()=>clearInterval(timer)
  },[index])
  return <div className="panel vid-panel">
    <div className="panel-header floating">GROUND STATION CAM</div>
    <div className="corner"><Source {...{index,setIndex}} count={3} label="Nguồn trạm"/></div>
    <canvas ref={ref} hidden={!didLoad(feeds[index])}/>
    {!didLoad(feeds[index]) && <div className="empty">Chờ video D{index+1}</div>}
    <div className="timeline">Nguồn D{index+1}</div>
  </div>
}

function Telemetry({id,children}){
  const f=feeds[id]
  return <DronePanel title={'DRONE '+(id+1)+' · '+(f.name)}
    alt="—" pitch="—" roll="—">{children}</DronePanel>
}

// sar-system @ 1b176278: three feeds, station monitor, AI sidebar and footer.
function Three({index,setIndex,failed}){
  return <div className="dashboard">
    <div className="main-view">
      <div className="top-row">
        <Camera id={0} title="LIVE FEED 1" crosshair/>
        <Radar {...{index,setIndex}} count={3}/>
      </div>
      <div className="middle-row">
        <Camera id={1} title="LIVE FEED 2"/>
        <Camera id={2} title="LIVE FEED 3"/>
        <GroundStation/>
      </div>
    </div>
    <div className="sidebar panel">
      <div className="sidebar-title"><ShieldAlert size={16}/> AI DETECTION</div>
      <div className="detection-list">
        {feeds.map(f=><DetectionBox key={f.id} id={f.id}/>)}
      </div>
    </div>
    <div className="footer">
      {feeds.map(f=><Telemetry key={f.id} id={f.id}/>)}
      <div className="panel">
        <div className="panel-header">SYSTEM STATUS <span>{new Date().toLocaleTimeString('vi-VN')}</span></div>
        <div className="sys-list">
          <SysRow icon={<Server size={14}/>} label="Nguồn" ok text="VIDEO PHÁT LẶP"/>
          <SysRow icon={<Cpu size={14}/>} label="YOLO26n" ok={!failed} text={failed?'LỖI':device}/>
          <SysRow icon={<Activity size={14}/>} label="Video Ready" ok={feeds.some(didLoad)} text={feeds.filter(didLoad).length+'/3'}/>
          <SysRow icon={<Navigation size={14}/>} label="GPS" text="—"/>
          <SysRow icon={<Radio size={14}/>} label="Telemetry" text="—"/>
        </div>
      </div>
    </div>
  </div>
}

function App(){
  const [index,setIndex]=useState(0)
  const [failed,setFailed]=useState(false), [,render]=useState(0)
  useEffect(()=>start(error=>{setFailed(error);render(n=>n+1)}),[])
  useEffect(()=>{
    const key=e=>{
      if(e.code==='Space' && !e.repeat && e.target.tagName!=='SELECT'){
        e.preventDefault()
        toggle()
      }
    }
    window.addEventListener('keydown',key)
    return ()=>window.removeEventListener('keydown',key)
  },[])
  return <Three {...{index,setIndex,failed}}/>
}
createRoot(document.getElementById('root')).render(<App/>)
