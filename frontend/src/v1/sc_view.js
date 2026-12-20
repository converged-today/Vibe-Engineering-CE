// Read-only history viewer for SolidCraft Web 0.64.0.
// A fresh inert editor is used for each immutable revision. Only camera controls
// are returned, never the command API or the host's editable document handle.
(function(){
'use strict'
const occupied=new WeakSet()
const directions=new Map([
  ['front','front'],['back','back'],['left','left'],['right','right'],
  ['side','right'],['top','top'],['bottom','bottom'],
  ['iso','isometric'],['isometric','isometric'],['fit','fit']
])
const clamp=(v,low,high)=>Math.max(low,Math.min(high,v))
window.SCReadOnly=async function SCReadOnly(frame,raw,name,mm){
  if(frame?.tagName!=='IFRAME'||!frame.isConnected)throw Error('只读查看需要已挂载的独立窗口')
  if(occupied.has(frame)||frame.contentWindow?.solidcraft)throw Error('此窗口已有编辑器，请另建历史窗口')
  const sample=raw==null||raw===''
  const text=typeof raw==='string'?raw:raw?.text
  if(!sample&&(typeof text!=='string'||!text.trim()))throw Error('历史文档内容无效，已保留原记录')
  if(typeof window.mountSolidCraft!=='function')throw Error('请先加载本地 SolidCraft 编辑器')
  occupied.add(frame)
  frame.tabIndex=-1
  frame.inert=true
  frame.style.pointerEvents='none'
  frame.style.userSelect='none'
  frame.setAttribute('aria-hidden','true')
  const label=String(name||'气缸体')
  let disposed=false,api,camera,baseDistance=1
  let scheduled=0,active=null,next=null
  const alive=()=>!disposed&&frame.isConnected
  function assertOpen(){if(!alive())throw Error('只读窗口已关闭')}
  function dispose(){
    if(disposed)return
    disposed=true
    if(scheduled)cancelAnimationFrame(scheduled)
    next?.resolve(false)
    active?.resolve(false)
    next=null;active=null;api=null
    frame.remove()
  }
  // A view change fits the newly chosen direction. Orbit and zoom preserve
  // the same target and never write a saved camera or a feature.
  async function orient(direction){
    assertOpen()
    if(direction!=='fit')await api.execute('view.'+direction)
    assertOpen()
    await api.execute('view.fit')
    assertOpen()
    camera=await api.request('ui.camera')
    baseDistance=camera.distance
  }
  try{
    api=await window.mountSolidCraft(frame)
    assertOpen()
    frame.title=label+' · 历史只读'
    if(sample)await window.makeSCBlock(api,mm??4)
    else{
      const loaded=await api.request('document.import',{text,name:label})
      if(loaded?.errors)throw Error('历史设计包含未能重建的特征，请核对原始文档')
    }
    assertOpen()
    await api.execute('tab.window.clean',{on:true})
    await orient('isometric')
    assertOpen()
  }catch(error){
    dispose()
    throw error
  }

  // One outstanding camera request and at most one coalesced pending update.
  // No raw pointer event can enqueue a separate engine command.
  function schedule(){
    if(!active&&!scheduled&&next&&alive())scheduled=requestAnimationFrame(flush)
  }
  async function flush(){
    scheduled=0
    if(!alive()){dispose();return}
    const task=next
    active=task;next=null
    try{
      if(task.direction)await orient(task.direction)
      assertOpen()
      if(task.dx||task.dy||task.factor!==1){
        const limit=Math.PI/2-1e-5
        const yaw=camera.yaw-task.dx*.008
        const pitch=clamp(camera.pitch+task.dy*.008,-limit,limit)
        const distance=clamp(camera.distance/task.factor,baseDistance/25,baseDistance*12)
        camera=await api.request('ui.camera',{target:camera.target,yaw,pitch,distance})
      }
      task.resolve(alive())
    }catch(error){
      if(alive())task.reject(error)
      else task.resolve(false)
    }finally{
      active=null
      if(!alive())dispose()
      else schedule()
    }
  }
  function update(direction,dx=0,dy=0,factor=1){
    if(!alive()){dispose();return Promise.resolve(false)}
    if(![dx,dy,factor].every(Number.isFinite)||factor<=0)return Promise.resolve(false)
    if(!next){
      const task={direction:null,dx:0,dy:0,factor:1}
      task.promise=new Promise((resolve,reject)=>{task.resolve=resolve;task.reject=reject})
      next=task
    }
    if(direction){
      if(direction!=='fit'||!next.direction)next.direction=direction
      next.dx=0;next.dy=0;next.factor=1
    }
    next.dx+=dx;next.dy+=dy
    next.factor=clamp(next.factor*factor,.001,1000)
    schedule()
    return next.promise
  }
  return Object.freeze({
    sample,
    view:key=>directions.has(key)?update(directions.get(key)):Promise.resolve(false),
    orbit:(dx,dy)=>update(null,dx,dy),
    zoom:factor=>update(null,0,0,factor),
    dispose
  })
}
})();
