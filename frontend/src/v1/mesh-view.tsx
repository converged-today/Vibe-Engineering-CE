import {useLayoutEffect,useMemo,useState} from 'react'
import {createPortal} from 'react-dom'
import {createRoot} from 'react-dom/client'
import ModalViewport from '../ModalViewport'
import type {Camera} from '../ModalViewport'
import {sideKey} from './step-geometry'
import type {MeshFace,TetMesh} from './step-geometry'
import {createFacePicker,faceCode,faceLabel} from './step-faces'
import type {FaceOptions,FacePicker} from './step-faces'
import {Button,FaceControls,FaceDialog,ObjectList} from './step-faces-ui'
import './mesh-view.css'

const initial:Camera = {yaw:-.5,pitch:-.8,zoom:1}
// 对准选中的边界平面，保留三维倾角，使支承位于可见侧。
const views = [[-.75,-.92],[-.42,.94],[-.5,-2.5],[.75,-.92],[-.42,-.94],[-.5,-.64]]
const poses = [
  [initial.yaw,initial.pitch],[0,-Math.PI/2],[Math.PI/2,-Math.PI/2],[0,0],
  [-Math.PI/2,-Math.PI/2],[Math.PI,-Math.PI/2],[0,-Math.PI],
]
const names=['等轴测','正视','右视','俯视','左视','后视','仰视']

function normal(mesh:TetMesh,side:MeshFace['sides'][number]) {
  const [a,b,c]=mesh.bySide.get(sideKey(side))!.nodes.map(i=>mesh.points[i])
  const x=b[1]-a[1], y=b[2]-a[2], z=b[3]-a[3]
  const u=c[1]-a[1], v=c[2]-a[2], w=c[3]-a[3]
  const n=[y*w-z*v,z*u-x*w,x*v-y*u],length=Math.hypot(...n)
  return n.map(value=>value/length)
}

// 圆柱从孔口斜看。利用该面的多个法向估计轴线，不假定轴向为 Z。
function facing(mesh:TetMesh,face:MeshFace):Camera {
  let [nx,ny,nz]=normal(mesh,face.sides[0])
  if (face.kind==='Cylinder') {
    let best=0, axis:number[]=[]
    for (const side of face.sides) {
      const [x,y,z]=normal(mesh,side)
      const cross=[ny*z-nz*y,nz*x-nx*z,nx*y-ny*x],length=Math.hypot(...cross)
      if (length>best) { best=length; axis=cross }
    }
    if (best>.1) {
      const sign=axis[2]<0?-1:1
      nx=axis[0]*sign/best+.3*nx
      ny=axis[1]*sign/best+.3*ny
      nz=axis[2]*sign/best+.3*nz
    }
  }
  const yaw=Math.atan2(nx,ny), pitch=-Math.atan2(Math.hypot(nx,ny),nz)
  return {yaw,pitch,zoom:1}
}

function MeshView({picker,stage}:{picker:FacePicker,stage:HTMLElement}) {
  const {mesh,enabled,options}=picker
  const {display,body,mode}=picker.state
  const [camera,setCamera]=useState(initial)
  const [wire,setWire]=useState(true)
  const [hover,setHover]=useState(0)
  const [pool,showPool]=useState(false)
  const [discard,setDiscard]=useState(false)
  const [pan,setPan]=useState(false)
  const [cut,setCut]=useState(false)
  const [axis,setAxis]=useState(0)
  const [sign,setSign]=useState(1)
  const [position,setPosition]=useState(0)
  const [pose,setPose]=useState(0)
  const activate=()=>{setPan(false);setHover(0)}
  const setPool=(open:boolean)=>{
    if (pool && !open) stage.querySelector('canvas')?.focus({preventScroll:true})
    showPool(open)
  }
  const panel={picker,pool,setPool,activate}

  useLayoutEffect(()=>{
    setCamera(initial)
    setPose(0)
    setHover(0)
  },[body])
  useLayoutEffect(()=>{
    setHover(0)
    if (display.plane>=0) {
      const [yaw,pitch]=views[mesh.planes[display.plane].side]
      setCamera({yaw,pitch,zoom:1})
      setPose(-1)
    } else if (display.focus) {
      setCamera(facing(mesh,display.focus))
      setPose(-1)
    }
  },[mesh,display])
  useLayoutEffect(()=>{
    const controls=options.controls
    if (!controls) return
    const key=(e:KeyboardEvent)=>{
      if (e.isComposing || (e.target as Element).closest('dialog')) return
      if ((e.ctrlKey||e.metaKey) && e.key==='Enter') {
        if (!e.repeat && (picker.state.dirty || picker.state.draft.ids.length)) {
          setPool(false)
          picker.apply()
        }
      } else if (e.key==='Escape') {
        if (pool) setPool(false)
        else if (picker.state.dirty) setDiscard(true)
        else picker.cancel()
      } else return
      e.preventDefault()
      e.stopPropagation()
    }
    for (const target of [stage,controls]) target.addEventListener('keydown',key)
    return ()=>{for (const target of [stage,controls]) target.removeEventListener('keydown',key)}
  },[options,stage,picker,pool])

  const visible=useMemo(()=>body?mesh.elementFaces.filter(f=>f.body===body):mesh.elementFaces,[mesh,body])
  const count=mesh.trianglesPerSide
  const model=useMemo(()=>({
    points:mesh.points,frame:mesh.frame,fields:[],supports:{},
    triangles:body?visible.flatMap(f=>mesh.triangles.slice(f.firstTriangle,f.firstTriangle+count)):mesh.triangles,
  }),[mesh,visible,body,count])
  function idAt(i:number) {
    const face=visible[Math.floor(i/count)]
    return (mode==='cad'?face?.cadId:face?.id)??0
  }
  const marks=useMemo(()=>{
    const result=new Uint8Array(visible.length*count)
    visible.forEach((f,i)=>{
      const id=mode==='cad'?f.cadId:f.id
      const tint=hover && id===hover ? 3 : display.marks.get(sideKey(f.sides[0]))
      if (tint) result.fill(tint,i*count,(i+1)*count)
    })
    return result
  },[display,hover,visible,count,mode])
  const section=useMemo(()=>{
    if (!cut) return
    const half=(mesh.bounds[axis+3]-mesh.bounds[axis])*mesh.frame.scale/2
    const plane:[number,number,number,number]=[0,0,0,-sign*position*half]
    plane[axis]=sign
    return plane
  },[mesh,cut,axis,sign,position])

  const hovered=mesh.byId.get(hover)
  function orient(index:number) {
    const [yaw,pitch]=poses[index]
    setPose(index)
    setCamera({yaw,pitch,zoom:1})
    setHover(0)
  }
  const zoom=(factor:number)=>setCamera({...camera,zoom:Math.max(.18,Math.min(12,camera.zoom*factor))})
  return <>
    <ModalViewport model={model} mode={0} camera={camera} onCamera={next=>{
      if (camera.yaw!==next.yaw || camera.pitch!==next.pitch) setPose(-1)
      setCamera(next)
    }} wire={wire} anchors={false} hole="" onHole={()=>{}} scale={0} legend={false}
    inspection={{marks,section,pan,
      onPick:enabled?i=>picker.toggle(idAt(i),true):undefined,
      onHover:enabled?i=>setHover(idAt(i)):undefined}}/>
    {!enabled ? <div className="ve-row vm-view-actions">
      <button type="button" className={'btn'+(wire?' ve-on':'')} aria-pressed={wire}
        onClick={()=>setWire(!wire)}>网格线</button>
      <button type="button" className="btn" onClick={()=>orient(0)}>适合窗口</button>
    </div> :
    <div className="st27 vm-faces vm-overlay" data-hover={hover||undefined}>
      <div className="s-area">
        <div className="s-vtools">
          <Button icon="select" title="选择" on={!pan} onClick={()=>{activate();picker.preview()}}/>
          <Button icon="pan" title="平移" on={pan} onClick={()=>setPan(!pan)}/>
          <Button icon="tree" title="对象列表" on={pool} onClick={()=>{activate();setPool(!pool)}}/>
          <Button icon="mesh" title="网格线" on={wire} onClick={()=>setWire(!wire)}/>
          <Button icon="clip" title="剖切" on={cut} onClick={()=>setCut(!cut)}/>
          <Button icon="zoom" title="适应窗口" onClick={()=>orient(0)}/>
        </div>
        {cut && <div className="s-isolate"><div className="s-cut">
          <select aria-label="剖切方向" value={axis} onChange={e=>setAxis(+e.target.value)}>
            {['X','Y','Z'].map((name,i)=><option key={i} value={i}>{name}</option>)}
          </select>
          <input aria-label="剖切位置" type="range" min="-1" max="1" step=".01" value={position}
            onChange={e=>setPosition(e.target.valueAsNumber)}/>
          <Button icon="undo" title="反向" onClick={()=>setSign(-sign)}/>
          <Button icon="x" title="关闭剖切" onClick={()=>setCut(false)}/>
        </div></div>}
        {pool && <ObjectList {...panel}/>}
        {discard && <FaceDialog picker={picker} discard close={()=>setDiscard(false)}/>}
        {hovered && <div className="s-tip">{faceCode(hovered)} · {faceLabel(hovered)}</div>}
        <div className="s-vbar">
          <select aria-label="标准视图" value={pose} onChange={e=>orient(+e.target.value)}>
            {pose<0 && <option disabled value={-1}>自定义</option>}
            {names.map((name,i)=><option key={i} value={i}>{name}</option>)}
          </select>
          <Button title="缩小" icon="minus" onClick={()=>zoom(1/1.2)}/>
          <span>{Math.round(camera.zoom*100)}%</span>
          <Button title="放大" icon="add" onClick={()=>zoom(1.2)}/>
        </div>
      </div>
    </div>}
    {options.controls && createPortal(<FaceControls {...panel}/>,options.controls)}
  </>
}

export function mountMesh(el:HTMLElement,mesh:TetMesh,options:FaceOptions={}) {
  const picker=createFacePicker(mesh,options,render)
  const root=createRoot(el)
  function render() { root.render(<MeshView picker={picker} stage={el}/>) }
  render()
  const {select,highlight,isolate,selection,setSelection,preview}=picker
  return {select,highlight,isolate,selection,setSelection,preview,dispose:()=>root.unmount()}
}
