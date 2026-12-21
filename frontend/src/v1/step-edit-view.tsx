import {useEffect,useMemo,useState} from 'react'
import {createRoot} from 'react-dom/client'
import ModalViewport from '../ModalViewport'
import type {Camera} from '../ModalViewport'
import type {TetMesh} from './step-geometry'

type Target={id:number,normal?:number[]}
const poses=[[-.5,-.8],[0,-Math.PI/2],[0,0],[Math.PI/2,-Math.PI/2]]
const pose=(index:number):Camera=>({yaw:poses[index][0],pitch:poses[index][1],zoom:1})

// 只拾取当前网格的 CAD 面；不读写支承、命名选集或单元面草稿。
function Source({mesh,target,pick}:{mesh:TetMesh,target:Target,pick:(id:number)=>void}) {
  const [camera,setCamera]=useState(pose(0))
  const [hover,setHover]=useState(0)
  const [wire,setWire]=useState(false)
  const model=useMemo(()=>({points:mesh.points,triangles:mesh.triangles,frame:mesh.frame,
    fields:[],supports:{}}),[mesh])
  const idAt=(i:number)=>mesh.elementFaces[Math.floor(i/mesh.trianglesPerSide)]?.cadId??0
  const marks=useMemo(()=>{
    const array=new Uint8Array(mesh.triangles.length)
    for (const {cadId,firstTriangle} of mesh.elementFaces) {
      if (cadId===target.id || cadId===hover)
        array.fill(cadId===target.id?2:3,firstTriangle,firstTriangle+mesh.trianglesPerSide)
    }
    return array
  },[mesh,target.id,hover])
  useEffect(()=>{
    if (!target.normal) return
    const [x,y,z]=target.normal
    setHover(0)
    setCamera({yaw:Math.atan2(x,y),pitch:-Math.atan2(Math.hypot(x,y),z),zoom:1})
  },[target])
  return <>
    <ModalViewport model={model} mode={0} camera={camera} onCamera={setCamera}
      wire={wire} anchors={false} hole="" scale={0} legend={false} onHole={()=>{}}
      inspection={{marks,pan:false,onPick:i=>pick(idAt(i)),onHover:i=>setHover(idAt(i))}}/>
    <div className="ve-row">
      {['等轴测','正视','俯视','右视'].map((label,i)=>
        <button className="btn" type="button" key={label} onClick={()=>setCamera(pose(i))}>{label}</button>)}
      <button className="btn" type="button" aria-pressed={wire} onClick={()=>setWire(!wire)}>网格</button>
      <button className="btn" type="button" onClick={()=>setCamera(pose(0))}>适应</button>
    </div>
    <span className="ve-tag">原件{hover?' · F'+hover:target.id?' · 选区 F'+target.id:''}　拖动旋转 / 滚轮缩放</span>
  </>
}

export function editViewport(element:HTMLElement,mesh:TetMesh,pick:(id:number)=>void) {
  const root=createRoot(element)
  return {
    show:(target:Target)=>root.render(<Source mesh={mesh} target={target} pick={pick}/>),
    dispose:()=>root.unmount()
  }
}
