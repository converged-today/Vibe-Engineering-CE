(function(){
'use strict'
const V=window.VE,T=V.vt,{node:N,button:B,esc:E}=V,S=()=>V.s
const owner=a=>a&&['cad','cae'].includes(a.k)?T.owner(N(a.id)):''
const saved=a=>a?.vtLook
const target=a=>{const id=owner(a);return a.vtPin||T.part(id)?.view}
function matchingPin(k,id){
 if(k!=='cad'&&k!=='cae')return
 const view=T.part(T.owner(N(id)))?.view
 return view&&S().tabs.find(t=>t.k===k&&t.id===id&&t.vtPin===view&&!saved(t))
}
const sameEditor=(a,b)=>a!==b&&owner(a)&&!saved(a)&&!saved(b)&&a.k===b?.k&&a.id===b.id&&target(a)===target(b)
function projection(a,id){
 // 历史页不占用编辑实例。切去只读侧时，另一侧仍可保留自己的设计。
 const live=saved(a)||['cadHistory','caeHistory','archive'].includes(a?.k)?S().tabs.find(t=>t.key===S().split):a
 return live?.vtPin&&owner(live)===id?live.vtPin:T.part(id).view
}
function needsProjection(a){
 return Object.entries(S().vt.parts).some(([id,p])=>p.active!==projection(a,id))
}
function clearInspection(id){
 for(const a of S().tabs)if(saved(a)&&(!id||a.vtLook.part===id))delete a.vtLook
}
function inspect(look){
 const a=V.active()
 if(!a)return
 a.vtLook=look;V.deauthorize?.();V.close();V.render()
}
function inspectDesign(id,snap){
 if(T.snapshot(id,snap))inspect({kind:'cad',part:id,snap})
 else V.toast('这次设计没有附带模型记录')
}
function inspectRun(run){
 const r=V.historyRecord(run),part=T.owner(N(r?.node))
 if(!r)return V.toast('找不到这次计算记录')
 if(!T.part(part))return V.open('caeHistory',run)
 inspect({kind:'cae',part,run,snap:r.vtSnap||r.input?.vtSnap})
}
function resume(id){
 const a=V.active();if(!saved(a)||id&&saved(a).part!==id)return
 delete a.vtLook
 V.close();V.render()
}
function pageLabel(a){
 if(saved(a))return '只读 · '+(a.vtLook.kind==='cae'?a.vtLook.run:T.labels(T.snapshot(a.vtLook.part,a.vtLook.snap)?.rev)||'CAD')
 const id=owner(a),d=id&&T.current(id,target(a))
 if(d)return (a.vtPin?'固定 · ':'')+(a.k==='cad'?'CAD':'CAE')+' · '+N(a.id).name+' '+d.label
}
let aligning=false
function align(a){
 if(aligning)return false
 const s=S()
 for(const [id,p] of Object.entries(s.vt.parts)){
  if(!N(id))continue
  const key=projection(a,id)
  if(!p.entries[key]||key===p.active)continue
  if(V.hasCAD?.(id)){
   aligning=true
   T.flush(id,true).then(ok=>{
    aligning=false
    if(s===S()&&!ok){
     const previous=s.tabs.find(t=>t.k==='cad'&&t.id===id&&target(t)===p.active)
     if(!previous)return V.toast('草稿尚未保存，请先返回 CAD 工作页')
     if(s.split===previous.key){s.split=s.active;s.activeLeft=!s.activeLeft}
     s.active=previous.key;s.selected=id
    }
    V.render()
   })
   return false
  }
  T.remember(id);T.project(id,key)
 }
 return true
}
function pin(tabKey){
 const s=S(),t=s.tabs.find(a=>a.key===tabKey),id=owner(t)
 if(!id||!T.part(id)||saved(t))return
 const normal=t.k+':'+t.id
 if(!t.vtPin){
  const existing=matchingPin(t.k,t.id)
  if(existing)return V.cmd('tab:'+existing.key)
  t.vtPin=target(t);t.key='vtPin:'+V.uid('p')
 }else{
  const live=s.tabs.find(a=>a.key===normal)
  if(live){
   // 合并回已有跟随页，保留它的回看记录与编辑现场。
   s.tabs.splice(s.tabs.indexOf(t),1)
   if(s.active===tabKey)s.active=normal
   if(s.split===tabKey)s.split=normal
   V.deauthorize?.()
   return V.render()
  }
  t.key=normal;delete t.vtPin
 }
 if(s.active===tabKey)s.active=t.key
 if(s.split===tabKey)s.split=t.key
 V.render()
}
function bar(a,id){
 const d=T.current(id,target(a))
 return `${B('vtPick:'+id,`<b>${E(d.label)}</b>`,'chevron-down','btn vt-key','title="切换版本或方案"')}<span class="vt-wname">${E(d.name)}${d.dirty?' · 草稿':''}</span>${N(id).standalone?'':`<span class="vt-ref">装配 ${E(d.adopted)}</span>`}<div class="ve-fill"></div>${B('vtNew:'+id,'新建方案','plus')}${B('vtCompare:'+id,'方案对比','columns-2')}${d.trial?B('vtPromote:'+id,'生成 '+E(T.next(id)),'arrow-up','btn'):d.key!==d.adopted&&!N(id).standalone?B('vtAdopt:'+id,'装配采用','link','btn'):''}${B('vtPin:'+a.key,a.vtPin?'取消固定':'固定此页','pin',a.vtPin?'ve-on':'',`title="${a.vtPin?'重新跟随 VibeFlow':'固定本页设计，可另开标签查看其他方案'}"`)}`
}
function refresh(id){
 for(const el of V.views()){
  const a=S().tabs.find(t=>t.key===el.dataset.pane),b=el.querySelector('.vt-top[data-live]')
  if(b&&owner(a)===id)b.innerHTML=bar(a,id)
 }
}
// 与固定页分屏时，Flow 的图和表仍使用工程选中的方案。只投影到显示副本，
// 保持编辑器持有的对象、设置、工况和本机会话中的活动版本不变。
function mountFlow(el,fn){
 const s=S(),id=owner(V.active()),p=T.part(id)
 if(!p||p.active===p.view)return false
 const display={...s,selected:s.flowSelected||s.selected,cae:{...s.cae},activeCase:{...s.activeCase},
  nodes:s.nodes.map(n=>T.owner(n)===id?{...n,cases:structuredClone(n.cases)}:n),
  vt:{...s.vt,parts:{...s.vt.parts,[id]:{...p}}}}
 try{
  V.s=display
  T.project(id,p.view)
  fn(el,'')
 }finally{V.s=s}
 return true
}
function mount(el,a,fn){
 if(a.k==='flow'&&!saved(a))return mountFlow(el,fn)
 const look=saved(a),id=look?.part||owner(a),p=T.part(id)
 if(!p)return false
 const key=target(a),ghost=!look&&(key!==p.active||sameEditor(a,V.active()))
 let r=look&&T.snapshot(id,look.snap),head
 if(look){
  const rec=look.run&&V.historyRecord(look.run),rev=r?.rev||rec?.rev
  head=`<b>只读回看 · ${E(T.labels(rev))}</b><span class="vt-wname">${E([r?.rib!=null?'加强筋 '+r.rib+' mm':'',rec?.value||'',rec?.time||r?.time||''].filter(Boolean).join(' · '))}</span><div class="ve-fill"></div>${r?B('vtFrom:'+id+':'+r.id,'从这里继续','git-fork')+(T.entry(id,r.rev)?.trial?B('vtUpgrade:'+id+':'+r.id,'生成 '+T.next(id),'arrow-up'):''):''}${B('vtResume:'+id,'返回工作区','arrow-left','btn primary')}`
 }else if(ghost){
  const d=T.current(id,key)
  if(!d){el.innerHTML=`<div class="ve-note">找不到固定的设计 · ${E(key)}</div>`;return true}
  r=T.snapshot(id,d.snap)
  head=`<b>${E(d.label)} · 并排只读</b><div class="ve-fill"></div>${B('tab:'+a.key,'激活编辑','mouse-pointer-2','btn')}`
 }else head=bar(a,id)
 el.innerHTML=`<section class="vt-work" ${look||ghost?'data-vt-inspect':''}><div class="vt-top" ${look||ghost?'':'data-live'}>${head}</div><div class="vt-surface"></div></section>`
 const surface=el.firstElementChild.lastElementChild
 el._dispose=()=>surface._dispose?.()
 el._tick=()=>surface._tick?.()
 if(look?.kind==='cae')V.caeHistory(surface,look.run)
 else if(look&&r)V.cadHistory(surface,id+'@!'+r.id)
 else if(ghost){
  const d=T.current(id,key),x=T.selected(id,d.snap,a.id)
  if(a.k==='cae'&&x)V.caeHistory(surface,x.id)
  else if(r&&a.k==='cad')V.cadHistory(surface,id+'@!'+r.id)
  else surface.innerHTML=`<div class="vt-ghost"><div>${V.flowPreview?.(id,d)||''}</div><h2>${E(d.name)}</h2>${E(a.k==='cad'?'草稿尚未保存为设计记录':'此设计暂无选用结果')} · 激活此页继续工作</div>`
 }else if(look)surface.textContent='此历史记录暂不可用'
 else fn(surface,a.id)
 return true
}
function beforeClose(tab,el,finish){
 if(tab.k==='cad'&&!saved(tab)&&V.hasCAD?.(tab.id)&&target(tab)===T.part(tab.id)?.active){
  return T.flush(tab.id).then(ok=>{if(ok)finish()})
 }
 const editor=el?._staticDraft
 const dirty=editor?editor.dirty():el?.querySelector('.s-eh [data-s=apply].pending')||el?.querySelector('.s-status')?.textContent.includes('有未应用的更改')
 if(!dirty)return finish()
 V.modal('尚有未应用的设置','<div class="ve-note">保存草稿后，在本次会话重新打开该设计即可继续编辑。设置不会自动应用。</div>'+
  '<div class="ve-act">'+B('close','取消','','btn')+'<button class="btn" data-discard>放弃</button><button class="btn primary" data-keep>保存草稿</button></div>',body=>{
   body.querySelector('[data-keep]').onclick=()=>{V.close();finish()}
   body.querySelector('[data-discard]').onclick=()=>{
    // 批量关闭的后续页面仍可取消。全部确认后才放弃，静力页不再触发一次原生确认。
    V.close()
    finish(editor?editor.discard:()=>el.querySelector('.s-eh [data-s=cancel]')?.click())
   }
  })
}
// V1 的视口提供 camera / set 接口，编辑器仍自行管理表单、选区和销毁。
const scenes=new WeakMap()
const scrollAreas=['.s-tree','.s-scroll','.ceh article','.vr-design aside']
const viewer=window.VEView27
if(viewer){
 const create=viewer.mount
 viewer.mount=(canvas,options)=>{
  const scene=create(canvas,options)
  scenes.set(canvas,{scene,onCamera:options?.onCamera})
  return scene
 }
}
function restoreView(el,a){
 const canvas=el.querySelector('.s-canvas canvas,.ceh-model canvas,.vr-design canvas')
 const view=scenes.get(canvas)
 if(!view)return
 const s=S(),look=saved(a),history=el.querySelector('.ceh'),design=target(a)
 const key=JSON.stringify(look?[look.kind,look.part,look.run||look.snap]:
  [a.k,a.id,design,s.activeCase?.[a.id],!!el.querySelector('[data-vt-inspect]')])
 const prior=s.paneViews?.[key]
 const pose=el.querySelector('[data-tool=pose]')
 if(prior){
  if(history&&prior.page)history.querySelectorAll('[data-page]')[prior.page]?.click()
  if(pose&&pose.value!==prior.camera.pose){
   pose.value=prior.camera.pose
   pose.dispatchEvent(new Event('change',{bubbles:true}))
  }
  view.scene.set({camera:prior.camera})
  view.onCamera?.(prior.camera)
  for(const selector of scrollAreas){
   const area=el.querySelector(selector)
   if(area&&prior.scroll?.[selector])area.scrollTop=prior.scroll[selector]
  }
 }
 function remember(){
  const state={camera:view.scene.camera()}
  if(history)state.page=history.querySelector('select').selectedIndex
  for(const selector of scrollAreas){
   const y=el.querySelector(selector)?.scrollTop
   if(y)(state.scroll??={})[selector]=y
  }
  s.paneViews??={}
  s.paneViews[key]=state
 }
 let pending
 function update(){
  clearTimeout(pending)
  pending=setTimeout(()=>{if(el.isConnected){remember();V.save()}},180)
 }
 for(const event of ['pointerup','change','wheel'])el.addEventListener(event,update,true)
 const dispose=el._dispose
 el._dispose=()=>{clearTimeout(pending);remember();dispose?.()}
}
Object.assign(T,{align,mount,pageLabel,resume,inspectDesign,inspectRun,clearInspection,refresh,matchingPin,needsProjection,sameEditor,beforeClose,restoreView})
// Commit pending SolidCraft edits before choosing the version for a panel.
for(const method of ['history','compare','pick','newTrial','promoteDialog','adopt']){
 const open=T[method]
 T[method]=function(id,...args){
  if(!V.hasCAD?.(id))return open(id,...args)
  const state=S(),a=V.active()
  return T.flush(id).then(ok=>{if(ok&&S()===state&&V.active()===a)return open(id,...args)})
 }
}
Object.assign(V.actions,{vtPin:pin,adopt:()=>T.adopt('block'),vtAdopt:id=>T.adopt(id),vtPromote:id=>T.promoteDialog(id)})
})();
