(function(){
'use strict'
const V=window.VE
V.modelViewer=(el,v)=>{
 const box=el.querySelector('.ve-ca-view'),btn=document.createElement('button')
 const extra=el.querySelector('aside h3:last-of-type')
 btn.className='btn vr-3d';btn.dataset.scReadonly=''
 btn.innerHTML=V.ico('box')+(v.ref?'查看三维模型':'按历史参数重建预览')
 btn.title=v.ref?'使用已存的 SolidCraft 文档打开只读视图':'使用已记录的厚度重建示例模型'
 extra.before(btn)
 let editor,dead=false
 const off=el._dispose
 el._dispose=()=>{dead=true;off?.();editor?.dispose()}
 btn.onclick=async()=>{
  if(btn.disabled)return
  btn.disabled=true
  const pane=document.createElement('section')
  pane.className='vr-orbit'
  pane.innerHTML=`<iframe inert tabindex="-1" title="SolidCraft 只读几何"></iframe><div class="vr-gestures" role="img" aria-label="历史三维模型，拖动旋转，滚轮缩放"></div><div class="vr-orbit-tools" hidden>${[['iso','等轴测'],['front','正视'],['top','俯视'],['right','右视'],['fit','适应']].map(([k,t])=>`<button class="btn" data-dir="${k}">${t}</button>`).join('')}</div><span class="vr-caption">正在加载只读模型…</span>`
  box.appendChild(pane)
  const tip=pane.querySelector('span'),frame=pane.querySelector('iframe'),drag=pane.querySelector('.vr-gestures')
  try{
   const raw=v.ref?await V.readSC(v.ref):null
   await V.loadSC()
   if(dead)return
   editor=await window.SCReadOnly(frame,raw,v.name||'气缸体',v.rib)
   if(dead)return editor.dispose()
   frame.style.opacity=1
   btn.textContent='三维视图 · 只读'
   tip.textContent=(v.ref?'原生历史模型':'按历史参数重建的示例')+' · 拖动旋转 / 滚轮缩放'
   pane.querySelector('.vr-orbit-tools').hidden=false
   const err=e=>{if(!dead)V.toast(e.message)}
   pane.querySelectorAll('button').forEach(b=>b.onclick=()=>Promise.resolve(editor.view(b.dataset.dir)).catch(err))
   let pos,x=0,y=0,scale=1,running=false
   async function flush(){
    if(running||dead)return
    running=true
    try{
     while(!dead&&(x||y||scale!==1)){
      const dx=x,dy=y,k=scale
      x=y=0;scale=1
      if(dx||dy)await editor.orbit(dx,dy)
      if(k!==1&&!dead)await editor.zoom(k)
     }
    }catch(e){err(e)}finally{running=false}
   }
   drag.onpointerdown=e=>{drag.setPointerCapture(e.pointerId);pos=e}
   drag.onlostpointercapture=()=>{pos=null}
   drag.onpointermove=e=>{if(!pos||e.pointerId!==pos.pointerId)return;x+=e.clientX-pos.clientX;y+=e.clientY-pos.clientY;pos=e;flush()}
   drag.onwheel=e=>{e.preventDefault();scale=Math.min(3,Math.max(.33,scale*Math.exp(-e.deltaY*.001)));flush()}
   drag.ondblclick=()=>editor.view('fit')
  }catch(e){if(!dead){pane.remove();btn.disabled=false;V.toast('历史模型暂不可用 · '+e.message)}}
 }
 if((v.ref&&!v.preview)||(V.s.split&&V.active()?.k==='cad'&&window.mountSolidCraft))btn.click()
}
})();
