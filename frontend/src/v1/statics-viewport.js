import {createElement} from 'react'
import {createRoot} from 'react-dom/client'
import ModalViewport from '../ModalViewport'
import {fmt} from './mechanics-fields.js'

const poses=[[-.5,.8],[0,Math.PI/2],[-Math.PI/2,Math.PI/2],[0,0],
  [Math.PI/2,Math.PI/2],[Math.PI,Math.PI/2],[0,-Math.PI]]
const names=['等轴测','正视','右视','俯视','左视','后视','仰视']
const pose=i=>({yaw:poses[i][0],pitch:poses[i][1],zoom:1})
const modes=[['geometry','几何处理','box'],['setup','前处理','sliders-horizontal'],['mesh','网格','grid-3x3'],
  ['solve','求解','play'],['result','后处理','chart-no-axes-combined']]

export function header(view,title,version,solver,readOnly=false,bodies=1) {
  const {ico,esc}=view
  return `<div class="ce-top"><b>${ico('activity',17)} VibeCAE</b>
    <select aria-label="分析" disabled><option>线性静力分析</option></select>
    <span class="vs-title" title="${esc(title)}">${esc(title)}</span><i></i>
    <button class="ce-version" data-s="version">${ico(readOnly?'history':'layers')}${esc(version)}</button>
    <button data-s="solver">${ico('cpu')}${esc(solver)}</button></div>
    <nav class="ce-tabs">${modes.map(([key,label,icon])=>`<button data-mode="${key}">${ico(icon)}${label}</button>`).join('')}
    <i></i><span>${readOnly?'本次运行 · 历史只读':bodies>1?'STEP · '+bodies+' 个独立实体':'STEP · 单实体'}</span></nav>`
}
export function mountViewport(view,stage,state,options) {
  const {ico}=view
  const tool=(id,name,icon)=>`<button type="button" data-tool="${id}" title="${name}" aria-label="${name}" class="s-btn">${ico(icon)}</button>`
  stage.innerHTML=`<div class="vs-render"></div><div class="s-vtools">
    ${tool('select',options.result?'节点探针':'选择','mouse-pointer-2')}${tool('pan','平移','hand')}
    ${options.objects?tool('objects','对象列表','list-tree'):''}${tool('wire','网格线','grid-3x3')}
    ${tool('cut','剖切','scissors')}${tool('fit','适应窗口','maximize')}</div>
    <div class="s-isolate" hidden><div class="s-cut">
    <select aria-label="剖切方向" name="axis"><option>X</option><option>Y</option><option>Z</option></select>
    <input aria-label="剖切位置" name="position" type="range" min="-1" max="1" step=".01">
    <output></output>${tool('flip','反向','arrow-right-left')}${tool('close','关闭剖切','x')}</div></div>
    <div class="s-side" hidden></div><div class="s-tip"></div>
    <div class="s-vbar"><select aria-label="标准视图"><option value="-1" disabled>自定义</option>
    ${names.map((n,i)=>`<option value="${i}">${n}</option>`).join('')}</select>${tool('minus','缩小','minus')}
    <span></span>${tool('plus','放大','plus')}</div>`
  const q=k=>stage.querySelector(k)
  const root=createRoot(q('.vs-render')),tip=q('.s-tip')
  const axis=q('[name=axis]'),position=q('[name=position]'),orient=q('.s-vbar select')
  const {camera=pose(0),wire=false,cut=false,sign=1}=state
  Object.assign(state,{camera,wire,cut,sign,axis:state.axis??0,position:state.position??0})
  axis.selectedIndex=state.axis
  position.value=state.position
  let data,marks,pan=false,section,pointer,disposed=false
  function onCamera(camera) {
    if (disposed) return
    state.camera=camera
    paint()
    options.onCamera?.(camera)
  }
  function onPick(i) {options.pick(i,pointer,project)}
  // 复用 ModalViewport 的正交投影，用于标注与命中三角形内的最近节点定位。
  function project(row) {
    const {yaw,pitch,zoom,pan:[px,py]=[0,0]}=state.camera
    const {center,scale}=data.frame
    const [,x,y,z]=Array.isArray(row)?row:data.points[row]
    const a=x-center[0],b=y-center[1],c=z-center[2]
    const w=stage.clientWidth,h=stage.clientHeight,size=Math.min(w,h),r=size*zoom*scale/141
    return [w/2+px*size+r*(Math.cos(yaw)*a-Math.sin(yaw)*b),
      h/2+py*size-r*(Math.cos(pitch)*(Math.sin(yaw)*a+Math.cos(yaw)*b)+Math.sin(pitch)*c)]
  }
  function capture(e) {
    const rect=stage.getBoundingClientRect()
    pointer=[e.clientX-rect.x,e.clientY-rect.y]
  }
  stage.addEventListener('pointerup',capture,true)
  function paint() {
    if (!data || disposed) return
    const a=state.camera
    orient.value=poses.findIndex(([y,p])=>y===a.yaw && p===a.pitch)
    q('.s-vbar span').textContent=Math.round(a.zoom*100)+'%'
    q('.s-isolate').hidden=!state.cut
    for (const [k,on] of Object.entries({pan,select:!pan,wire:state.wire,cut:state.cut})) {
      const btn=q('[data-tool='+k+']')
      btn.classList.toggle('on',on)
      btn.setAttribute('aria-pressed',String(on))
    }
    const inspection={pan,marks,section,onPick,onHover:options.hover}
    root.render(createElement(ModalViewport,{model:data,mode:options.result?1:0,camera:a,onCamera,
      anchors:false,wire:state.wire,hole:'',scale:0,legend:false,inspection}))
    options.overlay?.(project)
  }
  function update(model,tints) {
    data=model
    marks=tints
    paint()
  }
  function rebuild() {
    const {axis:k,position:t,sign}=state
    const {bounds,frame}=options
    const at=bounds[k]+(bounds[k+3]-bounds[k])*(1+t)/2
    q('.s-cut output').textContent=fmt(at)+' mm'
    section=undefined
    if (state.cut) {
      section=[0,0,0,-sign*(at-frame.center[k])*frame.scale]
      section[k]=sign
      // 留出 Float32 投影的舍入余量，截面与外壁共用同一剖切位置。
      if (options.result) section[3]-=1e-5
    }
    options.section?.(state.cut?{axis:k,at,sign}:null)
    paint()
  }
  function focus(dir) {
    const [x,y,z]=dir
    onCamera({yaw:Math.atan2(-x,-y),pitch:Math.atan2(Math.hypot(x,y),z),zoom:1})
  }
  orient.onchange=()=>onCamera(pose(+orient.value))
  axis.onchange=()=>{state.axis=axis.selectedIndex;rebuild()}
  position.oninput=()=>{state.position=position.valueAsNumber;rebuild()}
  stage.onclick=e=>{
    const key=e.target.closest('[data-tool]')?.dataset.tool
    if (!key) return
    if (key==='objects') options.objects()
    else if (key==='select' || key==='pan') pan=key==='pan'
    else if (key==='wire') state.wire=!state.wire
    else if (key==='cut' || key==='close') {state.cut=key==='cut' && !state.cut;rebuild()}
    else if (key==='flip') {state.sign=-state.sign;rebuild()}
    else if (key==='fit') return onCamera(pose(0))
    else if (key==='plus' || key==='minus') return onCamera({...state.camera,
      zoom:Math.max(.18,Math.min(12,state.camera.zoom*(key==='plus'?1.2:1/1.2)))})
    paint()
  }
  const observer=new ResizeObserver(()=>{if (data) options.overlay?.(project)})
  observer.observe(stage)
  // 接收另一视口的相机时不回传，探针、剖切、显示范围仍归本视口。
  function setCamera(camera) {
    if (disposed) return
    state.camera=structuredClone(camera)
    paint()
  }
  return {update,focus,rebuild,tip,project,paint,setCamera,getCamera:()=>structuredClone(state.camera),dispose() {
    disposed=true
    observer.disconnect()
    stage.removeEventListener('pointerup',capture,true)
    root.unmount()
  }}
}

export function watchMount(host,dispose) {
  let stopped=false
  function stop() {
    if (stopped) return
    stopped=true
    removal.disconnect()
    dispose()
  }
  const removal=new MutationObserver(()=>{if (!host.isConnected) stop()})
  removal.observe(document.body,{childList:true,subtree:true})
  return stop
}
