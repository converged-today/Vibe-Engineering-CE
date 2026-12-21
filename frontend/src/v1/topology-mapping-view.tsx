import {useMemo,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {createPortal} from 'react-dom'
import ModalViewport from '../ModalViewport'
import type {Camera} from '../ModalViewport'
import type {TetMesh} from './step-geometry'

type Location={label:string,center:number[],targetCenter?:number[],targetLabel?:string,source:number[],target:number[],pending?:boolean}
type Stage={mesh:TetMesh,element:HTMLElement}
type Frame=TetMesh['frame']

const initial:Camera={yaw:-.26,pitch:-.55,zoom:1.48}

// 与 ModalViewport 共用正交相机。缺失时只标出源孔中心的投影，不生成目标网格片。
function Marker({camera,frame,location,missing}:{
  camera:Camera,frame:Frame,location:Location,missing:boolean
}) {
  const {yaw,pitch,zoom,pan=[0,0]}=camera
  const [x,y,z]=location.center.map((p,i)=>(p-frame.center[i])*frame.scale*zoom/141)
  const u=Math.cos(yaw)*x-Math.sin(yaw)*y+pan[0]
  const v=-Math.cos(pitch)*(Math.sin(yaw)*x+Math.cos(yaw)*y)-Math.sin(pitch)*z+pan[1]
  const style={left:`calc(50% + ${100*u}cqmin)`,top:`calc(50% + ${100*v}cqmin)`}
  return <div className={'tm-mark'+(missing?' tm-missing':'')} style={style}>
    <span style={u>0?{right:'100%'}:{left:'100%'}}>{location.label}{missing?' 原位置':''}</span>
  </div>
}

function Scene({mesh,camera,setCamera,wire,frame,ids,locate}:{
  mesh:TetMesh,camera:Camera,setCamera:(next:Camera)=>void,wire:boolean,frame:Frame,ids:number[],
  locate:(id:number)=>void
}) {
  const model=useMemo(()=>({points:mesh.points,triangles:mesh.triangles,frame,fields:[],supports:{}}),[mesh,frame])
  const marks=useMemo(()=>{
    const faces=new Set(ids),marks=new Uint8Array(mesh.triangles.length)
    for(const face of mesh.elementFaces) {
      if(face.cadId && faces.has(face.cadId))
        marks.fill(2,face.firstTriangle,face.firstTriangle+mesh.trianglesPerSide)
    }
    return marks
  },[mesh,ids])
  return <ModalViewport model={model} mode={0} camera={camera} onCamera={setCamera}
    wire={wire} anchors={false} hole="" scale={0} legend={false} onHole={()=>{}}
    inspection={{marks,pan:false,onPick:i=>{
      const face=mesh.elementFaces[Math.floor(i/mesh.trianglesPerSide)]
      if (face?.cadId) locate(face.cadId)
    }}}/>
}

function Comparison({stages,location,locate}:{
  stages:Stage[],location:Location,locate:(index:number,id:number)=>void
}) {
  const [camera,setCamera]=useState(initial)
  const [wire,setWire]=useState(false)
  // 两个视窗必须同一原点与缩放，换版引起的包围盒差异不可通过分别适配掩盖。
  const frame=useMemo(()=>{
    const [a,b]=stages.map(s=>s.mesh.bounds)
    const low=[0,1,2].map(i=>Math.min(a[i],b[i]))
    const span=low.map((x,i)=>Math.max(a[i+3],b[i+3])-x)
    return {center:low.map((x,i)=>x+span[i]/2),scale:124/Math.hypot(...span)}
  },[stages])
  return <>
    {stages.map(({mesh,element},index)=>createPortal(<>
      <Scene mesh={mesh} camera={camera} setCamera={setCamera} wire={wire} frame={frame}
        ids={index?location.target:location.source} locate={id=>locate(index,id)}/>
      {(!index || !location.pending) && <Marker camera={camera} frame={frame}
        location={index && location.targetCenter?{...location,center:location.targetCenter,label:location.targetLabel??location.label}:location}
        missing={!!index&&!location.target.length}/>}
    </>,element))}
    <button type="button" className={'btn'+(wire?' ve-on':'')} aria-pressed={wire}
      onClick={()=>setWire(!wire)}>网格线</button>
    <button type="button" className="btn" onClick={()=>setCamera(initial)}>适合窗口</button>
  </>
}

export function compareMeshes(root:HTMLElement,meshes:TetMesh[],locate:(index:number,id:number)=>void) {
  const stages=Array.from(root.querySelectorAll<HTMLElement>('.tm-stage'),(element,i)=>({element,mesh:meshes[i]}))
  const container=createRoot(root.querySelector<HTMLElement>('.tm-tools')!)
  return {
    show:(location:Location)=>container.render(<Comparison stages={stages} location={location} locate={locate}/>),
    dispose:()=>container.unmount()
  }
}
