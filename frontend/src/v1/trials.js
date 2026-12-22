import {positions,commitPosition} from './assembly-positions.js'

(function(){
'use strict'
// V is a fixed design. T is a mutable workspace rooted at V. A snapshot ID, never a T label, identifies geometry for jobs.
const V=window.VE,S=()=>V.s,N=V.node,copy=o=>o==null?o:structuredClone(o),uid=()=>V.uid('g'),clock=V.date
const owner=n=>n?.type==='part'?n.id:n?.kind?n.input||n.parent:''
const part=(id,s=S())=>s?.vt?.parts?.[id]
const entry=(id,key,p=part(id))=>p&&Object.hasOwn(p.entries,key??p.active)?p.entries[key??p.active]:undefined
const inspecting=id=>V.active()?.vtLook?.part===id
const rows=(id,s=S())=>s.nodes.filter(n=>n.kind&&owner(n)===id)
const labels=k=>String(k||'').replace(/-T(\d+)$/,' · T$1')
const formal=(id,s=S())=>id==='block'?s.cadVersions:(s.cadLedger[id]??=[])
const valueMass=rib=>Number((28.4+(Number(rib)-4)*.25).toFixed(3))
const order=(p)=>Object.values(p.entries).sort((a,b)=>Number(b.base.match(/\d+$/)?.[0]||0)-Number(a.base.match(/\d+$/)?.[0]||0)||parseInt(a.trial.slice(1)||0)-parseInt(b.trial.slice(1)||0))
const editable=['scDraft','scDirty','emptySC','modelRef','rib','mass','vtSnap','scDemo']
const changing=['rev','vtSnap','inputVersion','mappingIssue','solver','status','value','mesh','cases','vtCaeKey','vtRun','vtSource','externalMesh','externalBinding']
const grab=(o,keys)=>Object.fromEntries(keys.filter(k=>o[k]!==undefined).map(k=>[k,copy(o[k])]))
const assign=(o,keys,data)=>{for(const k of keys)if(Object.hasOwn(data,k))o[k]=copy(data[k]);else delete o[k]}
const keyOf=(id,rev)=>'base-'+id+'-'+rev
function snapshot(id,snap,s=S()){
 const p=part(id,s)
 if(!snap||!p)return
 for(const e of Object.values(p.entries)){const found=e.records.find(x=>x.id===snap);if(found)return found}
}
function current(id,key){
 const p=part(id),e=entry(id,key,p)
 if(!e)return
 const d=e.key===p.active?N(id):e.cad
 const rib=e.key===p.active&&id==='block'?S().rib:d.rib
 const r=e.records.find(x=>x.id===d.vtSnap)
 return {key:e.key,base:e.base,trial:e.trial,label:labels(e.key),name:e.name,note:r?.note||e.name,rib,mass:d.mass,adopted:p.adopted,
  snap:d.vtSnap,ref:d.scDraft||d.modelRef||r?.ref,history:inspecting(id),time:r?.time,dirty:!r||!!d.scDirty,example:e.example}
}
function list(id){const p=part(id);return p?order(p).map(e=>current(id,e.key)):[]}
const adoptedMass=id=>part(id)?current(id,part(id).adopted)?.mass:N(id)?.mass
const matching=(r,n=N(r?.node))=>!!(n&&(!n.kind||!n.vtSnap||n.vtSnap===r.vtSnap&&n.rev===r.rev))
function records(id,snapId,analysisId){
 const design=snapshot(id,snapId)
 if(!design)return []
 const a=rows(id).map(x=>x.id)
 return S().runs.filter(r=>!r.frozen&&r.value&&a.includes(r.node)&&(!analysisId||r.node===analysisId)&&r.vtSnap===snapId&&r.rev===design.rev)
}
function blank(n,rev,snap){
 n.value='';n.mesh='待重划';n.status='待复算';n.rev=rev;n.vtSnap=snap;n.inputVersion=(n.inputVersion||0)+1
 delete n.vtRun;delete n.vtCaeKey;delete n.vtSource
 delete n.externalBinding
 for(const c of n.cases||[])if(!c.historic){
  c.value='';c.rev=rev
  if(c.externalCase){delete c.externalBinding;delete c.mesh;c.status='待配置'}
 }
}
// A V reference keeps the original frozen input. Its geometry belongs to the source T.
function validSource(id,r){
 const input=r.input,source=r.sourceRun&&S().runs.find(x=>x.id===r.sourceRun)
 if(r.trial||r.counterpart||input?.trial||!r.solver)return false
 if(r.sourceRun&&(!source||source.node!==r.node||source.vtSnap!==r.sourceSnap||source.value!==r.value||source.solver!==r.solver))return false
 if(!input)return !/-T\d+$/.test(r.rev)&&!r.sourceRun
 const snap=source?.vtSnap||r.vtSnap,rev=source?.rev||r.rev
 return (!input.object||input.object===id)&&(!input.geometry?.pid||input.geometry.pid===id)&&
  (!input.analysisId||input.analysisId===r.node)&&(!input.solver||input.solver===r.solver)&&
  (!input.caseId||!r.caseId||input.caseId===r.caseId)&&(!input.revision||input.revision===rev)&&
  (!input.geometry?.revision||input.geometry.revision===rev)&&(!input.geometry?.vtSnap||input.geometry.vtSnap===snap)&&
  input.vtSnap===snap
}
function selected(id,snapId,aid){
 const n=N(aid),p=part(id),design=snapshot(id,snapId)
 if(!design||owner(n)!==id||n.counterpart)return
 const e=entry(id,design.rev),live=e.key===p.active
 const a=live?n:e.states[aid],latest=(live?N(id):e.cad).vtSnap===snapId
 if(latest&&a&&(!a.value||a.vtSnap!==snapId||a.rev!==e.key||a.mappingIssue))return
 return records(id,snapId,aid).find(r=>{
  if(!r.accepted||!validSource(id,r))return false
  if(latest&&a&&(a.vtRun&&a.vtRun!==r.id||a.value!==r.value||a.solver!==r.solver))return false
  return V.vtCompatible(r)
 })
}
function results(id,key){
 const p=part(id),e=entry(id,key,p)
 if(!e)return []
 const snap=current(id,e.key).snap
 return rows(id).map(n=>{
  const a=e.key===p.active?n:e.states[n.id]
  const r=selected(id,snap,n.id)
  const status=r?'已完成':a?.status&&a.status!=='已完成'?a.status:e.trial?'待复算':'待计算'
  return {id:n.id,name:n.name,kind:n.kind,status,value:r?.value||'',solver:r?.solver||a?.solver||n.solver}
 })
}
function makeEntry(key,name,r,base=key,trial=''){
 return {key,base,trial,name,records:r?[r]:[],cad:{vtSnap:r?.id,rib:r?.rib,mass:r?.mass,modelRef:r?.ref},states:{},cache:{},focus:{}}
}
function seedExamples(id,p){
 if(id!=='block'||!p.entries.V8||!S().runs.some(r=>r.id==='ENG-502'))return
 const s=S()
 for(const [nr,title,rib] of [[1,'加强筋厚度优化',5.5],[2,'加强筋厚度微调',4.5]]){
  const key='V8-T'+nr
  if(p.entries[key])continue
  const sample=(v,time,note)=>({id:uid(),rev:key,rib:v,mass:valueMass(v),note,time:'2026/12/17 '+time,example:true})
  const r=sample(rib,nr===1?'11:10':'10:45','示例 · 加强筋 '+rib+' mm')
  const e=p.entries[key]=makeEntry(key,title,r,'V8','T'+nr)
  e.example=true;e.source=p.entries.V8.records[0].id
  const origin=nr===1?sample(5,'10:35','示例 · 加强筋 5 mm'):r
  if(nr===1)e.records.unshift(origin)
  for(const [aid,v,t,mesh,accepted] of (nr===1?[['modal','665 Hz','10:38','M6',true],['stress','163 MPa','10:43','M6',true],['modal','668 Hz','10:52','M7',false]]:[['modal','651.5 Hz','10:49','M6',true]])){
   const a=N(aid)
   if(!a)continue
   const runId='DEMO-'+nr+'-'+aid+'-'+mesh
   const input={example:true,object:'block',objectName:'气缸体',revision:key,analysisId:aid,analysisName:a.name,kind:a.kind,caseName:a.cases?.[0]?.name,caseId:a.cases?.[0]?.id,solver:'CalculiX',mesh,vtSnap:origin.id,geometry:{pid:'block',revision:key,rib:origin.rib}}
   s.runs.push({id:runId,node:aid,caseId:input.caseId,rev:key,vtSnap:origin.id,accepted,solver:input.solver,mesh,time:'2026/12/17 '+t,submittedAt:'2026/12/17 '+t,value:v,input,demo:true})
  }
 }
}
function init(){
 const s=S();s.vt??={schema:1,parts:{}}
 for(const n of s.nodes.filter(x=>x.type==='part')){
  let p=part(n.id)
  if(!p){
   const id=n.id,active=n.rev||'V1',store=formal(id)
   p=s.vt.parts[id]={active,view:active,adopted:id==='block'?s.assembly:active,entries:{}}
   if(!store.some(x=>x.rev===active))store.push({rev:active,rib:n.rib,mass:n.mass,note:'初始设计',ref:n.modelRef})
   for(const row of store){
    row.id??=keyOf(id,row.rev)
    const r=copy(row)
    p.entries[r.rev]=makeEntry(r.rev,r.note||'正式设计',r)
   }
   if(!p.entries[p.adopted])p.adopted=active
   const live=p.entries[active],base=live.records[0]
   n.vtSnap=base.id
   if(id==='block'){s.rev=active;n.rib=s.rib;n.mass=base.mass??n.mass}
   for(const a of rows(id)){
    a.vtSnap=entry(id,a.rev)?.cad.vtSnap||base.id
    for(const r of [...s.runs,...(s.frozen||[]),...s.jobs].filter(t=>t.node===a.id&&p.entries[t.rev])){
     const snap=p.entries[r.rev].cad.vtSnap
     r.vtSnap??=snap;if(r.input)r.input.vtSnap??=snap
    }
   }
   seedExamples(id,p)
   if((id==='block'&&s.cadDirty)||n.scDirty){
    const draft=grab(n,editable)
    ensureTrial(id,'原有工作草稿');Object.assign(n,draft);if(id==='block')s.rib=draft.rib??s.rib
    changed(id)
   }
  }
 }
 for(const a of s.nodes.filter(n=>n.kind)){
  const id=owner(a),p=part(id)
  if(p&&!a.vtSnap){a.vtSnap=N(id).vtSnap;a.rev=p.active}
 }
}
function remember(id){
 const s=S(),p=part(id),n=N(id),e=entry(id)
 if(!p||!n||!e)return
 if(id==='block')n.rib=s.rib
 e.cad=grab(n,editable)
 e.ops=copy(s.ops)
 for(const a of rows(id)){
  // 票据只归原分析请求。切换方案时不创建第二份可被迟到回执污染的副本。
  const {externalSubmissions,...state}=a
  const z=e.states[a.id]=copy(state)
  e.cache[a.id]=copy(s.cae[a.id]||{})
  z.vtCaeKey=e.cache[a.id].key||z.vtCaeKey
  e.focus[a.id]=s.activeCase?.[a.id]
 }
}
function inheritCache(id,target){
 const s=S()
 for(const a of rows(id)){
  const t=V.caeTemplate?.(a.id)||s.cae?.[a.id]?.template
  target.cache[a.id]=t?{template:copy(t)}:{}
 }
}
function project(id,key){
 const s=S(),p=part(id),e=entry(id,key),n=N(id)
 if(!p||!e||!n)return
 p.active=key;n.rev=key
 assign(n,editable,e.cad)
 if(id==='block'){s.rev=key;s.rib=n.rib??4;s.cadDirty=!snapshot(id,n.vtSnap);s.ops=copy(e.ops)}
 for(const a of rows(id)){
  const t=e.states[a.id]
  if(t&&t.rev===key&&t.vtSnap===n.vtSnap)assign(a,changing,t)
  else{
   // 目标方案从未保存此分析时，不能把刚离开的工况或原件显示成目标方案的数据。
   if(a.externalCaseSchema||a.externalMesh||a.cases?.some(c=>c.externalCase)){
    delete a.externalMesh
    if(a.cases?.some(c=>c.externalCase))delete a.cases
   }
   blank(a,key,n.vtSnap)
   const r=records(id,n.vtSnap,a.id).find(x=>x.accepted&&validSource(id,x)&&!a.counterpart)
   if(r){
    Object.assign(a,{value:r.value,mesh:r.mesh,solver:r.solver,status:'已完成',vtRun:r.id})
    if(a.cases?.[0])a.cases[0].value=a.value
   }
  }
  s.cae[a.id]=copy(e.cache[a.id]||{})
  if(a.value&&!a.counterpart&&!selected(id,n.vtSnap,a.id))blank(a,key,n.vtSnap)
  s.activeCase??={};s.activeCase[a.id]=e.focus[a.id]||a.cases?.[0]?.id
 }
}
function fork(id,name,source){
 const p=part(id),n=N(id),from=entry(id,source?.rev)||entry(id)
 if(!p||!n||!from)return
 const base=from.base
 let seq=1
 while(p.entries[base+'-T'+seq])seq++
 const key=base+'-T'+seq
 const e=makeEntry(key,name?.trim()||'设计方案 '+seq,null,base,'T'+seq)
 e.source=source?.id||n.vtSnap
 e.cad={vtSnap:uid(),rib:source?source.rib:(id==='block'?S().rib:n.rib),mass:source?source.mass:n.mass,modelRef:source?source.ref:(n.scDraft||n.modelRef)}
 e.ops=copy(S().ops)
 inheritCache(id,e)
 for(const a of rows(id)){
  if(!a.externalMesh&&!a.cases?.some(c=>c.externalCase))continue
  if(source&&source.id!==n.vtSnap){delete e.cache[a.id];continue}
  const {externalSubmissions,...state}=a
  const inherited=e.states[a.id]=copy(state)
  blank(inherited,key,e.cad.vtSnap)
  e.focus[a.id]=S().activeCase?.[a.id]
 }
 p.entries[key]=e
 return e
}
function ensureTrial(id,title){
 const n=N(id),p=part(id)
 if(!p||inspecting(id))return false
 if(entry(id).trial)return current(id)
 const prior=p.active,orig=entry(id).records[0]
 const before=grab(n,editable)
 remember(id)
 const e=fork(id,title,orig)
 const formalEntry=entry(id,prior)
 formalEntry.cad={vtSnap:orig.id,mass:orig.mass,rib:orig.rib,modelRef:orig.ref}
 if(!before.scDirty&&before.scDraft)formalEntry.cad.scDraft=before.scDraft
 project(id,e.key)
 const active=V.active()
 if(active?.vtPin===prior&&owner(N(active.id))===id)active.vtPin=e.key
 else p.view=e.key
 n.scDraft=before.scDraft
 n.emptySC=before.emptySC
 if(id==='block')S().cadDirty=true
 return current(id)
}
function changed(id){
 const p=part(id),s=S(),n=N(id)
 if(!p||inspecting(id))return false
 if(!entry(id).trial){
  const rib=s.rib
  if(!ensureTrial(id))return false
  if(id==='block')s.rib=rib
 }
 const e=entry(id)
 if(id==='block'){n.rib=s.rib;n.mass=valueMass(n.rib);s.cadDirty=true}
 const previous=snapshot(id,n.vtSnap)
 if(previous||!n.vtSnap||rows(id).some(a=>a.value||a.externalBinding||a.cases?.some(c=>c.externalBinding)||s.cae?.[a.id]?.key)||s.jobs.some(j=>j.vtSnap===n.vtSnap))n.vtSnap=uid()
 n.scDirty=true
 for(const a of rows(id)){
  const template=(e.parent&&V.caePriorTemplate?.(a.id,e.parent,s.activeCase?.[a.id]))||V.caeTemplate?.(a.id)||s.cae?.[a.id]?.template
  blank(a,e.key,n.vtSnap)
  s.cae[a.id]=template?{template:copy(template)}:{}
 }
 e.cad=grab(n,editable)
 return current(id)
}
function checkpoint(id,options={},persist=true){
 const d=current(id),s=S(),p=part(id),n=N(id),e=entry(id)
 if(!p||!d||!e||inspecting(id))return false
 let row=snapshot(id,d.snap)
 if(row)return row.rev===e.key&&row
 if(!e.trial)return false
 const old=[n.scDirty,s.cadDirty,e.parent,e.cad,n.scDraft]
 if(options.ref)n.scDraft=options.ref
 row={id:d.snap,rev:e.key,rib:d.rib,mass:d.mass,name:n.name,note:options.note?.trim()||(d.rib!=null?'加强筋 '+d.rib+' mm':'修改模型'),time:clock(),ref:options.ref||d.ref,preview:options.preview,source:e.parent||e.records.at(-1)?.id||e.source}
 e.records.push(row)
 n.scDirty=false
 if(id==='block')s.cadDirty=false
 delete e.parent
 e.cad=grab(n,editable)
 if(persist&&!V.save()){
  e.records.pop();[n.scDirty,s.cadDirty,e.parent,e.cad,n.scDraft]=old
  V.toast('本机存储已满，未保存设计。请先导出工程和原生文档。')
  return false
 }
 return row
}
async function flush(id,detach=false){
 if(!V.hasCAD?.(id))return true
 try{
  if(await V.flushCAD(id)===false)return false
  if(detach)await V.detachCAD(id)
  return true
 }catch(err){V.toast('草稿未能保存 · '+err.message);return false}
}
// 重置、选中及新建可能连续触发。保存未返回时排队，切换系统后丢弃原系统的待办。
let versionQueue=Promise.resolve()
function serialize(action){
 const system=S()
 const result=versionQueue.then(()=>S()===system&&action())
 versionQueue=result.catch(()=>false)
 return result
}
function transact(id,fn){
 return serialize(async()=>{
  const s=S(),p=part(id)
  if(!p||!await flush(id,true)||S()!==s)return false
  remember(id)
  const tab=V.active(),restore=copy({p,formal:formal(id),runs:s.runs.length,log:s.log.length,look:tab?.vtLook,pin:tab?.vtPin})
  if(inspecting(id))delete tab.vtLook
  const rollback=()=>{
   if(restore.look)tab.vtLook=restore.look
   if(restore.pin)tab.vtPin=restore.pin
   s.vt.parts[id]=restore.p
   if(id==='block')s.cadVersions=restore.formal;else s.cadLedger[id]=restore.formal
   s.runs.length=restore.runs;s.log.length=restore.log
   project(id,restore.p.active);V.render()
  }
  let result
  try{result=fn(p)}catch(err){rollback();V.toast(err.message);return false}
  if(!result){rollback();return false}
  // 一个渲染周期内刷新图、树和表。落盘期间由底栏标识未保存状态。
  V.close();V.render()
  if(!await (V.session?.flush()??V.save())){rollback();V.toast('无法写入本机存储，已保留原版本');return false}
  return result
 })
}
function setView(id,key){
 const t=V.active(),p=part(id)
 if(t?.vtPin&&owner(N(t.id))===id)t.vtPin=key
 else p.view=key
 project(id,key)
}
async function select(id,key){
 if(!key||!entry(id,key))return false
 return transact(id,()=>{setView(id,key);return current(id)})
}
async function create(id,name,source){
 return transact(id,()=>{
  const e=fork(id,name,source)
  if(!e)return false
  setView(id,e.key)
  const r=checkpoint(id,{note:'创建方案 · '+e.name},false)
  if(!r)return false
  S().log.push(clock()+'　'+N(id).name+' · 新建 '+labels(e.key))
  return current(id)
 })
}
function jobTarget(s,j){
 const a=s.nodes.find(n=>n.id===j.node),id=owner(a),p=part(id,s)
 if(!p)return a
 if(!j.vtSnap||!p.entries[j.rev])return null
 const target=p.active===j.rev?a:p.entries[j.rev]?.states[j.node]
 return target&&target.rev===j.rev&&target.vtSnap===j.vtSnap?target:null
}
function next(id){
 const versions=formal(id),prev=versions.at(-1)?.rev||'V1'
 const match=prev.match(/^(.*?)(\d+)$/),prefix=match?.[1]||'V'
 const num=Math.max(0,...versions.map(r=>r.rev.startsWith(prefix)?Number(r.rev.slice(prefix.length))||0:0))+1
 return prefix+String(num).padStart(prefix==='R'?2:1,'0')
}
async function promote(id,snapId,note){
 return transact(id,p=>{
  const r=snapshot(id,snapId),origin=entry(id,r?.rev)
  if(!r||!origin?.trial)return false
  const rev=next(id),row={...copy(r),rev,id:uid(),source:r.id,note:note||origin.name,time:clock(),origin:origin.key}
  formal(id).push(row)
  const ne=p.entries[rev]=makeEntry(rev,row.note,copy(row))
  ne.source=r.id
  for(const n of rows(id)){
   const prior=V.caePriorTemplate?.(n.id,r.id)
   if(prior)ne.cache[n.id]={template:copy(prior)}
   const best=selected(id,r.id,n.id)
   if(!best||n.counterpart)continue
   S().runs.push({...copy(best),id:V.uid('REF-'),rev,sourceRun:best.id,sourceSnap:r.id,vtSnap:row.id,accepted:true})
   const saved=origin.cache[n.id]
   if(!prior&&saved&&origin.cad.vtSnap===r.id)ne.cache[n.id]=copy(saved)
  }
  setView(id,rev)
  S().log.push(clock()+'　'+N(id).name+' · '+labels(origin.key)+' 于 '+r.time+' → '+rev)
  return current(id)
 })
}
async function continueFrom(id,snapId){
 const r=snapshot(id,snapId)
 if(!r)return false
 const from=entry(id,r.rev)
 if(!from.trial)return create(id,'基于 '+from.key+' 的优化',r)
 return transact(id,p=>{
  const n=N(id),e=entry(id,r.rev)
  if(!snapshot(id,e.cad.vtSnap)){
   const d=e.cad
   e.records.push({id:d.vtSnap,rev:e.key,rib:d.rib,mass:d.mass,note:'继续历史前的草稿',time:clock(),ref:d.scDraft||d.modelRef})
  }
  setView(id,e.key)
  e.parent=r.id
  n.scDraft=r.ref;n.modelRef=r.ref;n.rib=r.rib;n.mass=r.mass;n.scDirty=true
  if(id==='block')S().rib=r.rib
  changed(id)
  S().log.push(clock()+'　从 '+r.time+' 继续，原草稿已保留')
  return current(id)
 })
}
function reset(){
 return serialize(async()=>{
  const s=S()
  const changes=Object.entries(s.vt.parts).filter(([id,p])=>N(id)&&!N(id).standalone&&p.view!==p.adopted)
  // Finish every pending editor write before changing any part's view.
  for(const [id,p] of changes){
   if(!entry(id,p.adopted)||entry(id,p.adopted).trial||!await flush(id,true)||s!==S())return false
  }
  const prior=changes.map(([id,p])=>[id,p.view,p.active])
  for(const [id,p] of changes){
   remember(id);p.view=p.adopted
   if(!V.active()?.vtPin||owner(N(V.active().id))!==id)project(id,p.view)
  }
  const tab=V.active(),look=tab?.vtLook
  if(look)delete tab.vtLook
  V.close();V.render()
  if(!await (V.session?.flush()??V.save())){
   if(look)tab.vtLook=look
   for(const [id,view,active] of prior){part(id).view=view;project(id,active)}
   V.render();V.toast('无法保存查看位置，已恢复原方案');return false
  }
  return true
 })
}
V.vt={init,current,part,owner,entry,labels,list,adoptedMass,results,snapshot,records,selected,rows,project,remember,jobTarget,flush,ensureTrial,changed,checkpoint,select,create,promote,continueFrom,reset,next,
 positions:id=>positions(V,N(id)),savePosition:(plan,options)=>serialize(()=>commitPosition(V,plan,options)),
 jobMatches:j=>matching(j),runMatches:r=>matching(r)}
})();
