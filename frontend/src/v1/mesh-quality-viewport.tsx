import {useLayoutEffect,useMemo,useRef,useState} from 'react'
import ModalViewport from '../ModalViewport'
import type {Camera} from '../ModalViewport'
import {Button} from './step-faces-ui'
import {edges,failed,surface,warning} from './mesh-quality-data'
import type {Cell,Mode,Quality} from './mesh-quality-data'

const poses=[[-.5,-.8],[0,-Math.PI/2],[Math.PI/2,-Math.PI/2],[0,0],
  [-Math.PI/2,-Math.PI/2],[Math.PI,-Math.PI/2],[0,-Math.PI]]
const names=['等轴测','正视','右视','俯视','左视','后视','仰视']
const pose=(i:number)=>({yaw:poses[i][0],pitch:poses[i][1],zoom:1})
type Props={
  data:Quality
  group:Cell[]
  selected:Cell|null
  mode:Mode
  threshold:number
  reset:number
  pick:(c:Cell)=>void
  restore:()=>void
}

// 与 ModalViewport 共用正交投影。蓝线可穿透外壁标出内部单元，灰线只作定位参照。
// 实际拾取始终交给视口的逐像素深度测试，辅助线和标签不参与命中。
function Trace({data,selected,camera,mode,frame}:{data:Quality,selected:Cell,camera:Camera,
  mode:Mode,frame:{center:number[],scale:number}}) {
  const ref=useRef<SVGSVGElement>(null)
  const [[width,height],size]=useState([0,0])
  useLayoutEffect(()=>{
    const el=ref.current!
    const resize=()=>size([el.clientWidth,el.clientHeight])
    const observer=new ResizeObserver(resize)
    observer.observe(el)
    resize()
    return ()=>observer.disconnect()
  },[])
  const nodes=data.rows[selected.id-1]
  const adjacent=useMemo(()=>{
    if (mode!=='focus') return []
    const corner=new Set(nodes.slice(0,4))
    return data.rows.filter(r=>r!==nodes && (corner.has(r[0])||corner.has(r[1])||corner.has(r[2])||corner.has(r[3])))
  },[data,mode,nodes])
  const {yaw,pitch,zoom,pan:[px,py]=[0,0]}=camera
  const s=Math.min(width,height),r=s*zoom*frame.scale/141
  const cy=Math.cos(yaw),sy=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch)
  function project(i:number) {
    const [,x,y,z]=data.report.points[i],a=x-frame.center[0],b=y-frame.center[1],c=z-frame.center[2]
    return [width/2+px*s+r*(cy*a-sy*b),height/2+py*s-r*(cp*(sy*a+cy*b)+sp*c)]
  }
  function path(row:number[]) {
    const p=row.map(project)
    return edges.map(([a,b],i)=>'M'+p[a]+(p[i+4]?'L'+p[i+4]:'')+'L'+p[b]).join('')
  }
  const p=nodes.map(project)
  const center=[0,1].map(j=>(p[0][j]+p[1][j]+p[2][j]+p[3][j])/4)
  return <svg className="mq-trace" ref={ref} data-quality-trace={selected.id} aria-hidden="true">
    {adjacent.length>0 && <path d={adjacent.map(path).join('')} stroke="#375470" opacity=".26"/>}
    <path d={path(nodes)} stroke="white" strokeWidth="3.6"/>
    <path d={path(nodes)} stroke="#164ee4" strokeWidth="1.7"/>
    {mode==='all' ? <circle cx={center[0]} cy={center[1]} r="6" stroke="white" strokeWidth="2" fill="#164ee4"/>
      : p.map(([x,y],i)=><circle key={i} cx={x} cy={y} r={i<4?4:3} stroke="white" fill="#164ee4"/>)}
  </svg>
}

export function QualityViewport({data,group,selected,mode,threshold,reset,pick,restore}:Props) {
  const local=mode==='all'?null:selected
  const {model,owners,frame}=useMemo(()=>surface(data,group,local),[data,group,local])
  const cells=data.report.cells
  const [camera,move]=useState<Camera>(pose(0))
  const [pan,setPan]=useState(false)
  const [wire,setWire]=useState(true)
  const canvas=useRef<HTMLDivElement>(null)
  const tip=useRef<HTMLDivElement>(null)
  const marks=useMemo(()=>Uint8Array.from(owners,id=>{
    const c=cells[id-1]
    return c===selected?2:failed(c)||warning(c,threshold)?1:0
  }),[owners,selected,cells,threshold])
  useLayoutEffect(()=>{
    const stage=canvas.current!
    const tag=()=>{
      const c=stage.querySelector('canvas')
      if (c) c.dataset.qualityCanvas=''
    }
    tag()
    const observer=new MutationObserver(tag)
    observer.observe(stage,{childList:true,subtree:true})
    return ()=>observer.disconnect()
  },[])
  useLayoutEffect(()=>{
    move(pose(0))
    setPan(false)
  },[model,mode,reset])
  useLayoutEffect(()=>{tip.current!.textContent=''},[model,pan,camera])
  const zoom=(f:number)=>move({...camera,zoom:Math.min(12,Math.max(.18,camera.zoom*f))})
  const orientation=poses.findIndex(([y,p])=>y===camera.yaw && p===camera.pitch)
  return <div className="ds st27 mq-stage">
    <div className="s-area"><div className="s-canvas" ref={canvas}>
      <ModalViewport model={model} mode={0} camera={camera} onCamera={move} wire={wire}
        anchors={false} hole="" onHole={()=>{}} scale={0} legend={false}
        inspection={{marks,pan,onPick:i=>pick(cells[owners[i]-1]),onHover:i=>{
          if (!tip.current) return
          const c=cells[owners[i]-1]
          tip.current.textContent=c?'单元 '+c.id+' · 实体 '+c.body+' · minSICN '+Number(c.min_sicn.toPrecision(6)):''
        }}}/>
      {selected && <Trace {...{data,selected,camera,mode,frame}}/>}
      {!group.length && <div className="mq-empty">当前分组没有单元</div>}
      <div className="s-vtools">
        <Button icon="select" title="选择" on={!pan} onClick={()=>setPan(false)}/>
        <Button icon="pan" title="平移" on={pan} onClick={()=>setPan(!pan)}/>
        <Button icon="mesh" title="网格线" on={wire} onClick={()=>setWire(!wire)}/>
        <Button icon="zoom" title="适应窗口" data-quality-reset="" onClick={restore}/>
      </div>
      <div className="s-tip" ref={tip}/>
      <div className="s-vbar">
        <select aria-label="标准视图" value={orientation} onChange={e=>move(pose(+e.target.value))}>
          <option value="-1" disabled>自定义</option>
          {names.map((name,i)=><option key={i} value={i}>{name}</option>)}
        </select>
        <Button icon="minus" title="缩小" onClick={()=>zoom(1/1.2)}/>
        <span data-quality-zoom="">{Math.round(camera.zoom*100)}%</span>
        <Button icon="add" title="放大" onClick={()=>zoom(1.2)}/>
      </div>
    </div></div>
  </div>
}
