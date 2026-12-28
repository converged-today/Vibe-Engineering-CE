import {putCAD,getCAD} from './portable.js'

;(function(){
'use strict'
const V=window.VE,{node:N,button:B,esc:E}=V
const instances=new Map(),legacy=V.cad
let loader,store
function loadEditor(){
 if(window.mountSolidCraft)return Promise.resolve()
 return loader??=new Promise((ok,no)=>{
  if(!V.session.hasKit){loader=null;no(Error('未挂载 SolidCraft，请打开本机配置，按提示接入编辑器。'));return}
  const js=document.createElement('script')
  js.src='SolidCraft/embed.js';js.onload=ok;js.onerror=()=>{loader=null;no(Error('未找到编辑器资源。请完整解压并保留与原型同级的 SolidCraft 目录。'))}
  document.head.append(js)
 })
}
function database(workspace){
 return store??=new Promise((resolve,reject)=>{
  const q=indexedDB.open('ve.solidcraft.v1.'+workspace,1)
  q.onupgradeneeded=()=>q.result.createObjectStore('content')
  q.onsuccess=()=>resolve(q.result)
  q.onerror=()=>reject(q.error)
 })
}
async function keep(text,preview=false){
 if(!preview&&text.length<=96000)return {text}
 return putCAD(V.session.workspace,text)
}
V.readLegacyCAD=async(workspace,key)=>{
 const db=await database(workspace)
 return new Promise((resolve,reject)=>{
  const q=db.transaction('content').objectStore('content').get(key)
  q.onsuccess=()=>typeof q.result==='string'&&q.result?resolve(q.result):reject(Error('缺少原浏览器中的 CAD 文件。请在原设备重新导出完整备份。'))
  q.onerror=()=>reject(q.error)
 })
}
async function read(ref){
 if(typeof ref?.text==='string')return ref.text
 if(ref?.blob_sha256)return getCAD(V.session.workspace,ref.blob_sha256)
 if(!ref?.key||Object.keys(ref).length!==1||!/^(sc|shot)[a-z0-9]+$/.test(ref.key))throw Error('未附原生文档')
 return V.readLegacyCAD(V.session.workspace,ref.key)
}
function tell(f,text,failed=false){
 const label=f.el?.querySelector('[data-sc-state]')
 if(label){label.textContent=text;label.title=text;label.classList.toggle('ve-red',failed)}
}
const block=n=>n.id==='block'||n.sampleBlock
const thickness=(s,n)=>n.id==='block'?s.rib:n.rib
const activePlan=n=>V.vt?.current(n.id)
const readOnly=id=>V.active()?.vtLook?.part===id||V.vt?.current(id)?.history
const setMM=(s,n,rib)=>{
 if(!Number.isFinite(rib)||!block(n))return
 n.rib=rib
 if(n.id==='block'){s.rib=rib;s.cadDirty=true}
}
const latest=(s,n)=>activePlan(n)||(n.id==='block'?s.cadVersions.at(-1):s.cadLedger[n.id]?.at(-1))
const owns=f=>!f.disposed&&f.n.rev===f.key&&V.s===f.s&&N(f.n.id)===f.n&&instances.get(f.n)===f
function status(f){
 const msg=f.failed?'待导出 · 未持久化':f.n.scDirty?'草稿已保存':'已保存'
 tell(f,msg+(f.rib==null?'':' · '+f.rib+' mm'),f.failed)
 f.el?.querySelectorAll('[data-mm]').forEach(b=>b.classList.toggle('ve-on',+b.dataset.mm===f.rib))
}
function serial(f,task){
 const pending=f.queue.then(task)
 f.queue=pending.catch(()=>{})
 return pending
}
async function storeDraft(f,force=false){
 const {api,n,s}=f
 if(!api||!f.initialized||!owns(f))return
 const d=await api.request('document.export')
 if(!owns(f))return
 // Imported documents can be re-serialized with different whitespace or name.
 // Compare with this editor's first export, never another plan's last save.
 if(d.text===f.text){
  if(f.failed&&force){f.failed=!await V.session.flush();status(f)}
  return d
 }
 const rib=block(n)?await getSCRib(api):null
 if(!owns(f))return
 const ref=await keep(d.text)
 if(!owns(f))return
 const plan=activePlan(n)
 if(n.type==='part'&&!plan)throw Error('当前零件没有可写方案，请先下载原生文档。')
 if(plan?.history)throw Error('历史记录为只读，请先返回工作草稿')
 if(plan&&!plan.trial){
  const trial=V.vt.ensureTrial(n.id)
  if(!trial?.trial||n.rev!==trial.key)throw Error('未能创建独立试验方案，原生编辑保留在工作页')
  f.key=n.rev
 }
 n.scDraft=ref;n.scDirty=true;n.emptySC=false
 setMM(s,n,rib)
 if(plan)V.vt.changed(n.id)
 f.text=d.text;f.rib=rib
 f.failed=!await V.session.flush()
 status(f)
 // Keep the real native iframe alive while the title and Flow projection change.
 if(plan&&owns(f)&&!f.saving){
  if(!plan.trial)V.render()
  else V.vt.refresh?.(n.id)
 }
 return d
}
function auto(f,force=false){
 if(!f.initialized||f.disposed||f.saving||f.polling)return
 f.polling=true
 return serial(f,()=>storeDraft(f,force)).catch(e=>tell(f,'草稿未保存 · '+e.message,true)).finally(()=>f.polling=false)
}
function release(f){
 f.disposed=true
 clearInterval(f.timer);clearTimeout(f.expire);clearTimeout(f.fit)
 f.observer?.disconnect();f.frame.remove()
 if(instances.get(f.n)===f)instances.delete(f.n)
}
V.disposeEditors=state=>{for(const f of instances.values())if(!state||f.s===state)release(f)}
V.hasCAD=id=>{const f=instances.get(N(id));return !!f&&owns(f)}
V.flushCAD=async id=>{
 const f=instances.get(N(id))
 if(!f||!owns(f)||f.error||(!f.initialized&&!f.queued))return true
 return serial(f,async()=>{
  await f.ready
  if(!owns(f)||!f.initialized)return true
  const d=await storeDraft(f,true)
  if(owns(f)&&(!d||f.failed))throw Error('原生草稿没有成功保存，已暂停切换。请先下载当前文档。')
  return true
 })
}
V.detachCAD=async id=>{
 const f=instances.get(N(id))
 if(f)release(f)
}
function park(f){
 f.el=null;f.observer?.disconnect();f.frame.style.visibility='hidden'
 if(f.frame===document.activeElement)f.frame.blur()
 if(f.initialized)auto(f,true)
 f.expire=setTimeout(()=>{if(!f.el&&!f.failed&&!f.saving&&!f.polling&&!f.s.tabs.some(t=>t.k==='cad'&&t.id===f.n.id))release(f)},25000)
}
function position(f){
 if(!owns(f)||!f.el?.isConnected)return
 const slot=f.el.querySelector('.vr-stage')
 if(!slot)return
 const a=slot.getBoundingClientRect()
 Object.assign(f.frame.style,{left:a.x+'px',top:a.y+'px',width:Math.max(1,a.width)+'px',height:Math.max(1,a.height)+'px',visibility:f.initialized?'visible':'hidden'})
}
function loadingError(f,e){
 if(f.disposed)return
 f.error=String(e.message||e);f.initialized=false
 if(f.el){
  f.el.querySelector('.vr-load').innerHTML=`<b>SolidCraft 暂未打开</b><p>${E(f.error)}</p>${B('setup','本机配置','settings-2','btn')} <button class="btn" data-again>重新加载</button>`
  f.el.querySelector('[data-again]').onclick=()=>{release(f);V.render()}
  tell(f,'加载失败',true)
 }
}
async function boot(f){
 const {n,s,frame}=f
 await loadEditor()
 if(!owns(f))return
 const api=f.api=await window.mountSolidCraft(frame)
 if(!owns(f))return
 const base=latest(s,n),desired=base?.rib??thickness(s,n)
 const ref=n.scDraft||base?.ref
 if(ref){
  const raw=await read(ref)
  if(!owns(f))return
  const reopened=await api.request('document.import',{text:raw,name:JSON.parse(raw).name||n.name})
  if(reopened?.errors)throw Error('原生特征重建失败，已保留原文档。')
  await api.execute('view.fit')
 }
 else if(block(n)){
  tell(f,'正在构建气缸体')
  await makeSCBlock(api,desired||4)
 }
 if(!owns(f))return
 f.rib=block(n)?await getSCRib(api):null
 if(f.rib!=null&&desired!=null&&f.rib!==desired&&n.id==='block'&&s.cadDirty&&!n.scDraft){
  await setSCRib(api,desired)
  f.rib=await getSCRib(api)
 }
 const d=await api.request('document.export')
 if(!owns(f))return
 f.text=d.text;f.initialized=true
 frame.contentWindow.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='s'){
   e.preventDefault();e.stopImmediatePropagation()
   if(owns(f))V.persistCAD(n.id)
  }
 },true)
 status(f)
 position(f)
 f.timer=setInterval(()=>{if(f.el&&!document.hidden)auto(f)},2400)
 f.el?.querySelector('.vr-load')?.setAttribute('hidden','')
}
function getEditor(s,n){
 let f=instances.get(n)
 if(f&&owns(f))return f
 if(f)release(f)
 const frame=document.createElement('iframe')
 frame.className='vr-editor';frame.style.visibility='hidden'
 document.body.appendChild(frame)
 f={frame,n,s,key:n.rev,queue:Promise.resolve(),initialized:false,queued:0}
 instances.set(n,f)
 f.ready=Promise.resolve().then(()=>boot(f)).catch(e=>loadingError(f,e)).finally(()=>{
  // A system switch may cancel the import before we have a usable document.
  if(!f.initialized&&!f.error&&!f.disposed)release(f)
 })
 return f
}
function quick(f,rib){
 f.queued++
 tell(f,'正在应用 '+rib+' mm')
 return serial(f,async()=>{
  await f.ready
  if(!owns(f))throw Error('设计已切换，本次参数修改未执行')
  if(readOnly(f.n.id))throw Error('历史记录为只读，请先返回工作草稿')
  if(!f.initialized)throw Error(f.error||'请先打开编辑器')
  if(await getSCRib(f.api)!==rib)await setSCRib(f.api,rib)
  await storeDraft(f,true)
  if(f.failed)throw Error('草稿未写入本机，请先下载原生文档。')
  status(f)
 }).finally(()=>{f.queued--})
}
V.agentSetRib=async rib=>{
 const s=V.s,f=instances.get(N('block'))
 if(!f)return V.toast('请先返回 SolidCraft 工作页')
 try{
  await quick(f,rib)
  if(!owns(f))return
  s.log.push(V.date()+'　助手试改 '+rib+' mm')
  V.save();V.impact()
 }catch(e){V.toast(e.message)}
}
V.persistCAD=async id=>{
 if(readOnly(id))return V.toast('历史记录为只读，请先返回工作草稿')
 const f=instances.get(N(id));if(!f?.initialized)return V.toast('编辑器尚未就绪')
 try{await V.flushCAD(id);if(owns(f)&&await V.session.flush())V.toast('工作草稿已保存，未生成设计记录')}catch(e){V.toast(e.message)}
}
V.cad=(el,id)=>{
 const s=V.s,n=N(id)
 if(!n)return
 const plan=activePlan(n)
 const history=plan?B('vtHistory:'+id,'历史记录','history','btn vr-history'):B('modelVersions:'+id,E(n.rev)+' · 版本历史','history','btn vr-history')
 if(n.scDemo){
  legacy(el,id)
  const tools=el.querySelector('.ve-ca-tools')
  tools.insertAdjacentHTML('afterbegin',`<button class="btn" data-native>${V.ico('arrow-left')}SolidCraft</button>${history}`)
  tools.querySelector('[data-native]').onclick=()=>{n.scDemo=false;V.render()}
  // The preparation demo can inspect selections and operations, not edit CAD.
  el.querySelectorAll('[data-rib],[data-mm],[data-undo],[data-preview],[data-ve^="cadver:"]').forEach(b=>b.disabled=true)
  return
 }
 const blank=!block(n)&&!n.scDraft&&!latest(s,n)?.ref
 el.innerHTML=`<section class="ve-ca"><header class="ve-ca-tools vr-tools">${B('flow','','arrow-left','','title="返回 VibeFlow"')}<b>SolidCraft</b><span class="vr-sep"></span><span class="ve-ellipsis">${E(n.name)}</span>${history}<span class="ve-sub" data-sc-state>正在打开</span><div class="ve-fill"></div>${id==='block'?`<div class="vr-presets" title="示例加强筋厚度">${[4,5,6].map(i=>`<button data-mm="${i}" class="${s.rib===i?'ve-on':''}">${i} mm</button>`).join('')}</div>${B('impact','变更影响','network')}`:''}${B('anof:'+id,'新建分析','plus')}<button class="btn" data-sc-more title="文档与演示">${V.ico('ellipsis')}</button>${B('cadver:'+id,plan?'保存设计':'保存版本','save','btn primary')}</header>${blank||n.emptySC?`<div class="vr-empty">${n.imported?'此 STEP 仅记录了来源。':'这个零件未附原生模型。'} 当前为独立的空白设计，可在 SolidCraft 中开始建模。</div>`:''}<div class="vr-stage"><div class="vr-load"><div class="vr-pulse"></div><b>正在打开 SolidCraft</b><p>首次启动需要解压本地建模内核和字体</p></div></div></section>`
 if(blank)n.emptySC=true
 const f=getEditor(s,n)
 f.el=el;f.observer?.disconnect();clearTimeout(f.expire)
 f.observer=new ResizeObserver(()=>{position(f);if(f.initialized&&f.width&&f.width!==f.frame.clientWidth){clearTimeout(f.fit);f.fit=setTimeout(()=>{if(f.el&&f.initialized)f.api.execute('view.fit').catch(()=>{})},160)}f.width=f.frame.clientWidth});f.observer.observe(el.querySelector('.vr-stage'));position(f)
 if(f.error)loadingError(f,Error(f.error))
 if(f.initialized){el.querySelector('.vr-load').hidden=true;status(f)}
 el._dispose=()=>{if(f.el===el)park(f)}
 el.querySelectorAll('[data-mm]').forEach(b=>b.onclick=()=>quick(f,+b.dataset.mm).catch(e=>{tell(f,e.message,true);V.toast(e.message)}))
 const tip=plan?'修改正式设计时自动进入独立 T 方案。Ctrl+S 保存工作草稿。「保存设计」在当前 T 内记录几何，另行确认才能生成下一正式版本。':'Ctrl+S 保存工作草稿。通过「保存版本」创建新的装配设计记录。'
 el.querySelector('[data-sc-more]').onclick=()=>V.modal('SolidCraft · 设计文档',`<div class="ve-note">${tip}${V.isExample()?'CAE、质量及复算采用示例数据。':'保存设计不会启动网格划分或求解。'}</div><button class="ve-q" data-doc>${V.ico('download')}下载当前 SolidCraft 文档</button>${V.isExample()?'<button class="ve-q" data-demo>'+V.ico('box')+'几何准备与联动示例</button>':''}${B('import','记录 STEP 来源','file-input','ve-q')}`,body=>{
  if(V.isExample())body.querySelector('[data-demo]').onclick=async()=>{try{await V.flushCAD(id);if(owns(f)){n.scDemo=true;V.close();V.render()}}catch(e){V.toast(e.message)}}
  body.querySelector('[data-doc]').onclick=async()=>{
   try{await f.ready;if(!f.initialized)throw Error('编辑器未打开');const doc=await f.api.request('document.export');V.download(doc.text,n.name+'-草稿.json')}catch(e){V.toast(e.message)}
  }
 })
}
V.actions.cadver=id=>{
 const s=V.s,n=N(id),f=instances.get(n)
 if(!n)return
 if(n.scDemo||f?.error)return V.toast('请返回 SolidCraft 保存原生设计。联动演示不覆盖原生文档。')
 if(!f)return V.toast('请先打开 CAD 工作页')
 const vt=activePlan(n)
 if(readOnly(id))return V.toast('历史记录为只读，请先返回工作草稿')
 const prompt=vt?'在当前 T 内记录完整原生文档和预览。保存后可以选择复算，不会生成正式版或改变总成采用。':'新版本保存完整原生文档，保留现有分析输入。'
 const buttonText=vt?'保存设计':'保存版本'
 V.modal(buttonText+' · '+n.name,`<label class="ve-field">变更摘要<input maxlength="140" id="vsummary" placeholder="选填，例如调整加强筋厚度"></label><div class="ve-note">${prompt}</div><p data-err class="ve-red" role="status"></p><div class="ve-act"><button class="btn primary" id="vnewrev">${buttonText}</button></div>`,body=>{
  const btn=body.querySelector('#vnewrev')
  btn.onclick=async()=>{
   const note=body.querySelector('#vsummary').value.trim()
   btn.disabled=true;btn.textContent='正在冻结原生文档…';f.saving=true
   try{
    await serial(f,async()=>{
     await f.ready
     if(!f.initialized)throw Error(f.error||'编辑器暂未就绪')
     const doc=await storeDraft(f,true)
     if(!doc||!owns(f))throw Error('请先打开当前设计')
     if(f.failed)throw Error('本机草稿写入失败，请先下载当前文档。')
     if(vt&&!activePlan(n)?.trial)throw Error('正式版没有修改。编辑模型时会自动创建 T 方案。')
     if(!n.scDirty)throw Error('当前设计没有新的修改。')
     // Continuing a parameter-only example can create a draft without a file yet.
     const ref=n.scDraft||await keep(doc.text)
     let preview
     try{const image=await window.captureSC?.(f.frame,f.api);if(image)preview=await keep(image,true)}catch{}
     if(!btn.isConnected||!owns(f))return
     if(vt){
      const row=V.vt.checkpoint(id,{note:note||undefined,preview,ref})
      if(!row)throw Error('未能写入设计记录。请检查本机存储并下载当前文档。')
     }else{
      const rev=n.rev,next=rev.replace(/(\d+)$/,num=>String(Number(num)+1).padStart(num.length,'0'))
      const row={name:n.name,rev:!rev?'V1':next===rev?rev+'.1':next,note:note||'SolidCraft 设计变更',time:V.date(),ref,preview,rib:thickness(s,n),mass:n.mass}
      const list=s.cadLedger[id]??=[]
      list.push(row);n.rev=row.rev;n.scDirty=false
      if(!V.save()){
       list.pop();n.rev=rev;n.scDirty=true
       throw Error('工作区保存失败，原记录已保留。请先下载当前原生文档。')
      }
      f.key=n.rev
     }
     n.scDirty=false
     if(!await V.session.flush())throw Error('设计记录未写入本机，请先下载当前原生文档。')
     try{await f.api.request('document.saved',{revision:doc.revision})}catch{}
     if(!btn.isConnected||!owns(f))return
     V.close();V.render()
     if(id==='block')V.impact();else V.toast('已保存 '+(activePlan(n)?.label||n.rev)+' 的设计记录')
    })
   }catch(e){if(btn.isConnected)body.querySelector('[data-err]').textContent=e.message}
   finally{f.saving=false;btn.disabled=false;btn.textContent=buttonText}
  }
 })
}
V.readSC=read
V.loadSC=loadEditor
V.previewNative=async(el,v)=>{
 const area=el.querySelector('.vr-native')
 const download=document.createElement('button')
 download.textContent='下载原生文档';download.className='btn'
 el.querySelector('aside h3:last-of-type').before(download)
 download.onclick=async()=>{try{V.download(await read(v.ref),v.name+'-'+v.rev+'.json')}catch(e){V.toast(e.message)}}
 try{
  area.textContent='正在读取历史设计…'
  if(v.preview){
   const data=await read(v.preview).catch(()=>null)
   if(data?.startsWith('data:image/')){
    const image=document.createElement('img');image.src=data;image.alt=v.rev+' 保存时的 SolidCraft 视图'
    const caption=document.createElement('div');caption.className='vr-caption';caption.textContent='保存时的原生视图 · 点击放大'
    image.onclick=()=>{area.classList.toggle('zoom');caption.hidden=area.classList.contains('zoom')}
    area.replaceChildren(image,caption);return
   }
  }
  area.textContent='预览未随包保存，可点击「查看三维模型」打开原生文档。'
 }catch(e){area.textContent=e.message}
}
window.addEventListener('blur',()=>{for(const f of instances.values())if(f.el)auto(f)})
window.addEventListener('visibilitychange',()=>{if(document.hidden)for(const f of instances.values())if(f.el)auto(f,true)})
})();
