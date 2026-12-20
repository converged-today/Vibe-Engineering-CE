(function(){
'use strict'
const V=window.VE,T=V.vt,{esc:E,button:B,ico:I,node:N}=V,S=()=>V.s
const c=(key,text,icon,cls='btn',attr='')=>B(key,text,icon,cls,attr)
const local=(id,name,icon='',cls='btn')=>`<button class="${cls}" data-vt="${E(id)}">${icon?I(icon):''}${E(name)}</button>`
const note=s=>`<div class="ve-note">${s}</div>`
const tag=s=>`<span class="ve-tag">${E(s)}</span>`
const call=(body,action,fn)=>{const b=body.querySelector('[data-vt="'+action+'"]');if(b)b.onclick=fn}
const current=T.current
const when=t=>t?String(t).replace(new Date().toLocaleDateString('zh-CN')+' ','今天 '):'初始设计'
const kg=d=>d.mass==null?'未记录':Number(d.mass).toFixed(3).replace(/0$/,'')+' kg'
const model=(id,d)=>d.rib!=null&&id==='block'?d.rib+' mm':d.name||'设计'
const human=(id,d)=>id==='block'&&d.rib!=null?'加强筋 '+d.rib+' mm':d.note||d.name
function pick(id){
 const p=T.part(id),d=current(id)
 if(!p||!d)return
 const item=e=>{
  const live=e.key===p.active,t=!!e.trial
  return `<div class="vt-choice${t?' vt-sub':''}${live?' vt-current':''}">${B('vtSwitch:'+id+':'+e.key,`<b>${E(e.trial||e.key)}</b><span><strong>${E(e.name)}</strong><small>${E([id==='block'?model(id,e):'',e.example?'内置示例':'',e.dirty?'草稿':'',when(e.time)].filter(Boolean).join(' · '))}</small></span>${!N(id).standalone&&e.key===p.adopted?tag('装配采用'):''}${live?I('check'):''}`,'','vt-pick',`aria-pressed="${live}"`)}${t?B('vtRename:'+id+':'+e.key,'','pencil','',`title="重命名 ${E(e.name)}"`):''}</div>`
 }
 const list=T.list(id)
 V.modal(N(id).name+' · 切换设计',`<div class="vt-context"><span>当前查看 <b>${E(d.label)}</b></span>${N(id).standalone?'':'<span>装配采用 '+E(p.adopted)+'</span>'}</div><div class="vt-options">${list.filter(x=>!x.trial).map(v=>{
  const trials=list.filter(t=>t.base===v.key&&t.trial)
  return `<div class="vt-base">${item(v)}${trials.length?`<details ${d.base===v.key?'open':''}><summary>${E(v.key)} 下的 ${trials.length} 个试验方案</summary>${trials.map(item).join('')}</details>`:''}</div>`
 }).join('')}</div><div class="vt-bar">${c('vtNew:'+id,'新建方案','plus','btn primary')}${c('vtHistory:'+id,'历史','history')}${c('vtCompare:'+id,'方案对比','columns-2')}${d.trial?c('vtPromote:'+id,'生成 '+E(T.next(id)),'arrow-up'):d.key!==p.adopted&&!N(id).standalone?c('vtAdopt:'+id,'装配采用','link'):''}</div>`,null,520)
}
function newTrial(id,key){
 const d=current(id),editing=key&&T.entry(id,key)
 if(!d||d.history||key&&!editing?.trial)return
 const label=editing?'重命名 '+T.labels(key):'从 '+d.label+' 创建试验方案'
 V.modal(label,`<label class="ve-field">方案名称<input id="vt-name" maxlength="48" value="${E(editing?.name||'')}" placeholder="例如，局部加强"></label>${editing?'':note('复制当前设计与分析设置。后续修改在新方案内保存，装配继续使用原设计。')}<div class="ve-act">${c('close','取消','')}${local('create',editing?'保存名称':'创建并切换','check','btn primary')}</div>`,el=>{
  const field=el.querySelector('input'),go=el.querySelector('[data-vt=create]')
  field.focus();field.select();field.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)go.click()}
  go.onclick=async()=>{
   const name=field.value.trim()
   if(editing){
    if(!name)return V.toast('请填写方案名称')
    const old=editing.name;editing.name=name
    if(!V.save()){editing.name=old;return V.toast('未能保存方案名称')}
    V.close();V.render();return
   }
   go.disabled=true
   const res=await T.create(id,name)
   if(res)V.toast('已切换到 '+res.label+' · '+res.name)
   else go.disabled=false
  }
 })
}
function candidates(id,r){
 return T.rows(id).filter(n=>!n.counterpart).map(n=>[n,T.selected(id,r.id,n.id)])
}
function promoteDialog(id,snapId){
 const d=current(id),r=T.snapshot(id,snapId||d.snap),e=r&&T.entry(id,r.rev)
 if(!e?.trial)return V.modal('先保留这次设计',note('保存当前试验设计，或从历史中选择一次完整设计，再生成正式版。')+`<div class="ve-act">${c('vtHistory:'+id,'选择历史设计','history')}${c('cad:'+id,'返回 CAD','box','btn primary')}</div>`)
 const nr=T.next(id),opts=candidates(id,r)
 V.modal('生成正式版 '+nr,`<div class="vt-context">${tag(T.labels(r.rev))}<b>${E(human(id,r))}</b><span>${E(when(r.time))}</span></div><label class="ve-field">设计说明<input maxlength="90" value="${E(e.name+' · '+human(id,r))}"></label><div class="vt-checklist">${opts.map(([n,x])=>`<div><span>${E(n.name)}</span><b>${x?E(x.value):'待验证'}</b><small>${x?E(x.solver+' · '+x.mesh):'无匹配的选用结果'}</small></div>`).join('')}</div>${note('只关联这次设计已选用的结果。保留所有 T 方案和原工作草稿。'+(!N(id).standalone?'装配仍使用 '+E(d.adopted)+'，可在生成后另行采用。':''))}<div class="ve-act">${c('close','取消','')}${local('final','生成 '+nr,'arrow-up','btn primary')}</div>`,body=>{
  call(body,'final',async ev=>{
   ev.currentTarget.disabled=true
   const check=candidates(id,r)
   if(check.some(([n,x],i)=>x?.id!==opts[i]?.[1]?.id))return promoteDialog(id,r.id)
   const result=await T.promote(id,r.id,body.querySelector('input').value.trim())
   if(result)V.toast('已生成 '+result.key+(N(id).standalone?'':' · 装配仍采用 '+result.adopted))
  })
 },560)
}
function adopt(id){
 const d=current(id),p=T.part(id),s=S(),n=N(id)
 if(!d||d.history||d.trial||d.key===d.adopted||n.standalone)return V.toast('请选择尚未用于装配的正式设计')
 const previous=current(id,d.adopted)
 const diff=Number.isFinite(d.mass)&&Number.isFinite(previous?.mass)?d.mass-previous.mass:null
 V.modal('确认装配采用',`<h2>${E(n.name)}　${E(d.adopted)} → ${E(d.key)}</h2><p>${E(kg(previous||{}))} → ${E(kg(d))}</p>${note('只切换此装配位置的引用。受影响的上级装配将保留旧版并生成新版本，整机分析需单独更新。'+(diff==null?'质量资料不全，需重新核算。':''))}${N('engmode')?'<label class="ve-row"><input id="eupdate" type="checkbox">更新整机模态输入，暂不求解</label>':''}<div class="ve-act">${c('close','取消','')}<button id="adoptconfirm" class="btn primary">采用 ${E(d.key)}</button></div>`,body=>{
  body.querySelector('#adoptconfirm').onclick=()=>{
   if(p.active!==d.key||p.adopted!==d.adopted||S()!==s)return V.toast('设计已变化，请重新核对')
   const changed=[],assembly=s.assembly
   p.adopted=d.key;if(id==='block')s.assembly=d.key
   const seen=new Set()
   for(let a=N(n.parent);a&&!seen.has(a.id);a=N(a.parent)){
    seen.add(a.id)
    if(a.type!=='assembly')continue
    changed.push([a,structuredClone(a)])
    a.rev=String(a.rev).replace(/(\d+)$/,m=>String(Number(m)+1).padStart(m.length,'0'))
    a.mass=diff!=null&&Number.isFinite(a.mass)?Number((a.mass+diff).toFixed(3)):undefined
   }
   if(body.querySelector('#eupdate')?.checked&&N('engmode')){
    const g=N('engmode');changed.push([g,structuredClone(g)])
    Object.assign(g,{rev:N('engine').rev,value:'',mesh:'待重划',status:'待复算'})
    if(g.cases?.[0])Object.assign(g.cases[0],{rev:g.rev,value:''})
   }
   s.log.push(V.date()+'　装配采用 '+n.name+' '+d.key)
   if(!V.save()){
    p.adopted=d.adopted;s.assembly=assembly;s.log.pop()
    for(const [node,old] of changed)Object.assign(node,old)
    return V.toast('无法保存装配引用，已保留原版本')
   }
   V.close();V.render();V.toast('已更新装配引用，其他方案及历史保持不变')
  }
 })
}
function compare(id,seedSnap){
 const active=current(id),list=T.list(id)
 if(!active)return
 const selected=new Map(),use=x=>selected.set(x.key,x.snap)
 const initial=[list.find(x=>x.key===active.base),active,...list.filter(x=>x.base===active.base),...list.filter(x=>!x.trial)]
 for(const v of initial)if(v&&!selected.has(v.key)&&selected.size<4)use(v)
 if(seedSnap){const r=T.snapshot(id,seedSnap);if(r)selected.set(r.rev,r.id)}
 const data=([k,uid])=>{
  const d=current(id,k),r=T.snapshot(id,uid)
  return {...d,...(r||{}),snap:uid,key:k,label:d.label,design:d.name,live:uid===d.snap}
 }
 V.modal(N(id).name+' · 方案对比','<div class="vt-comparator"></div>',body=>{
  const host=body.firstElementChild
  const controls=list.map((v,i)=>`<label><input type="checkbox" value="${i}" ${selected.has(v.key)?'checked':''}>${E(v.label)} · ${E(v.name)}</label>`).join('')
  host.innerHTML=`<div class="vt-bar vt-filters">${controls}</div><div class="vt-matrix"></div>`
  const matrix=host.lastElementChild
  function refresh(){
   const cols=[...selected].map(data)
   const values=(d,aid)=>d.live?T.results(id,d.key).find(t=>t.id===aid)?.value:T.selected(id,d.snap,aid)?.value
   const row=(name,cell)=>`<tr><th>${E(name)}</th>${cols.map((x,i)=>`<td>${cell(x,i)}</td>`).join('')}</tr>`
   const option=(d,i)=>{
    const xs=T.entry(id,d.key).records.slice().reverse()
    const items=xs.map(r=>`<option value="${E(r.id)}" ${r.id===d.snap?'selected':''}>${E(when(r.time)+' · '+human(id,r))}</option>`).join('')
    return d.trial?`<select data-ct="${i}" aria-label="${E(d.label)} 历史设计">${!xs.some(x=>x.id===current(id,d.key).snap)?'<option value="'+E(current(id,d.key).snap)+'">当前草稿</option>':''}${items}</select>`:E(human(id,d))
   }
   const analysis=T.rows(id).filter(n=>!n.counterpart)
   matrix.innerHTML=`<table><tbody>${row('查看设计',d=>`<b>${E(d.label)}</b> ${!N(id).standalone&&d.key===active.adopted?tag('装配采用'):''}<small>${E(d.design)}</small>`)}${row('几何',d=>`<div class="vt-model">${V.flowPreview?.(id,d)||`<img src="${V.img(id)}" alt="">`}</div>${id==='block'&&d.rib!=null?'<div class="vt-mm">加强筋 '+E(d.rib)+' mm</div>':''}`)}${row('设计记录',option)}${row('零件质量',d=>E(kg(d)))}${analysis.map(a=>row(a.name,d=>{
    const x=T.selected(id,d.snap,a.id),v=values(d,a.id)
    return v?`<b>${E(v)}</b><small>${E([x?.mesh,x?.solver].filter(Boolean).join(' · '))}</small>`:'<span class="ve-sub">待验证</span>'
   })).join('')}${row('操作',(d,i)=>local('go'+i,d.live?'切换查看':'只读回看','eye')+(d.trial&&T.snapshot(id,d.snap)?local('up'+i,'生成 '+T.next(id),'arrow-up'):'') )}</tbody></table>`
   matrix.querySelectorAll('select').forEach(x=>x.onchange=()=>{selected.set(cols[x.dataset.ct].key,x.value);refresh()})
   cols.forEach((d,i)=>{
    call(matrix,'go'+i,()=>d.live?T.select(id,d.key):T.inspectDesign(id,d.snap))
    call(matrix,'up'+i,()=>promoteDialog(id,d.snap))
   })
  }
  host.querySelectorAll('input').forEach(x=>x.onchange=()=>{
   if(!x.checked&&selected.size===1){x.checked=true;return}
   const d=list[+x.value];if(x.checked)use(d);else selected.delete(d.key);refresh()
  })
  refresh()
  host.insertAdjacentHTML('beforeend',note('每列只显示所选设计匹配的结果。比较前请核对工况、边界、网格和求解器。示例数值仅用于演练。'))
 },1080)
}
const caseOf=r=>r.caseId||r.input?.caseId
function useResult(runId){
 const r=V.historyRecord(runId),n=N(r?.node),id=T.owner(n)
 if(!r||!n||!r.vtSnap||r.trial||n.counterpart||!r.value||current(id)?.history)return V.toast('此记录仅供对照')
 const record=T.snapshot(id,r.vtSnap)
 if(!record)return V.toast('未附设计快照，不能更换选用结果')
 const compatible=()=>V.vtCompatible(r)
 if(!compatible())return V.toast('当前分析条件已变，原结果仅供对照')
 const prev=T.selected(id,r.vtSnap,r.node)
 V.modal('更换选用结果',`<p>${E(T.labels(r.rev))} · ${E(human(id,record))} · ${E(n.name)}</p><h2>${E(prev?.value||'未选用')} → ${E(r.value)}</h2>${note('只更新此设计、此分析与此工况的选用值，已生成的正式版与锁定报告保持原样。')}<label class="ve-field">选用说明<input maxlength="180" value="已复核输入与求解设置"></label><div class="ve-act">${local('apply','确认选用','check','btn primary')}</div>`,body=>call(body,'apply',()=>{
  if(!compatible())return V.toast('条件已变化，需重新核对')
  for(const x of recordsFor(id,r.vtSnap,r.node))if(V.vtSameInput(x,r))x.accepted=x.id===runId
  const a=T.jobTarget(S(),r)
  if(a){a.value=r.value;a.vtRun=r.id;a.mesh=r.mesh;a.status='已完成';const t=a.cases?.find(x=>x.id===caseOf(r));if(t)t.value=r.value}
  S().log.push(V.date()+'　'+r.id+' · '+body.querySelector('input').value)
  V.close();V.render();history(id,n.id)
 }))
}
const recordsFor=(...a)=>T.records(...a)
function history(id,aid='',mode=aid?'cae':'cad'){
 const p=T.part(id),d=current(id)
 if(!d)return V.pickVersion(aid?'cae':'cad',aid||id)
 const e=T.entry(id),ams=T.rows(id),s=S()
 V.modal(N(id).name+' · '+d.label+' 历史',`<div class="vt-context">${tag(d.label)}<b>${E(d.name)}</b>${d.example?tag('含演示记录'):''}</div><div class="vt-bar vt-tabs">${local('cad','按设计','box')}${local('cae','按分析','activity')}<span class="ve-fill"></span><button class="btn" data-vt-all>全部存档</button></div><div class="vt-stream"></div><div class="vt-bar vt-bottom">${c('vtCompare:'+id,'方案对比','columns-2')}${c('vtNew:'+id,'新建方案','plus')}</div>`,body=>{
  const dlg=body.closest('dialog');dlg.classList.add('vt-drawer')
  body.querySelector('[data-vt-all]').onclick=()=>V.pickVersion(aid?'cae':'cad',aid||id)
  const stream=body.querySelector('.vt-stream')
  const run=r=>`<div class="vt-runrow"><button data-record="${E(r.id)}"><b>${E(r.value||r.name||'设置记录')}</b><small>${E([when(r.submittedAt||r.time),r.input?.caseName,r.mesh,r.solver].filter(Boolean).join(' · '))}</small></button>${r.accepted?'<span class="vt-used">'+(V.vtCompatible(r)?'✓ 选用':'历史选用')+'</span>':r.value&&V.vtCompatible(r)?local('use'+r.id,'选用','','btn'):''}</div>`
  const recordLine=r=>{
   const jobs=s.jobs.filter(j=>j.vtSnap===r.id&&j.status!=='done')
   const rows=ams.map(a=>{
    const records=T.records(id,r.id,a.id),live=jobs.filter(j=>j.node===a.id)
    if(!records.length&&!live.length)return ''
    return `<div class="vt-hgroup"><b>${E(a.name)}</b><small>　${records.length} 次计算</small>${records.map(run).join('')}${live.map(j=>B('monitor:'+j.id,E(j.stage)+' · '+j.progress+'%','activity','ve-q')).join('')}</div>`
   }).join('')
   return `<article class="vt-design"><button class="vt-open" data-snap="${E(r.id)}">${I('box')}<span><b>${E(human(id,r))}</b><small>${E(when(r.time))}　${E(r.example?'内置示例':r.note||'')}</small></span>${I('chevron-right')}</button>${rows||'<p class="ve-sub">尚未完成计算</p>'}<div class="vt-bar">${local('from'+r.id,'从这里继续','git-fork')}${e.trial?local('up'+r.id,'生成 '+T.next(id),'arrow-up'):''}</div></article>`
  }
  const byAnalysis=()=>{
   const group=a=>{
    const records=s.runs.filter(r=>r.node===a.id&&r.rev===e.key&&r.value)
    const freezes=V.listFreezes(a.id).filter(r=>r.rev===e.key)
    const items=[...records,...freezes.filter(x=>!x.applied)].sort((a,b)=>(Date.parse(b.submittedAt||b.time)||0)-(Date.parse(a.submittedAt||a.time)||0))
    const appl=freezes.filter(x=>x.applied)
    const renderItem=r=>{
     const m=T.snapshot(id,r.vtSnap||r.input?.vtSnap)
     return `<small>${E(m?human(id,m):'历史输入')} · ${E(r.frozen?r.applied?'已应用':'已冻结':r.demo?'内置示例':'计算记录')}</small>${run(r)}`
    }
    const tasks=s.jobs.filter(j=>j.node===a.id&&j.rev===e.key&&j.status!=='done')
    return `<details class="vt-a" ${!aid||a.id===aid?'open':''}><summary>${E(a.name)}　${records.length} 次计算</summary>${tasks.map(j=>B('monitor:'+j.id,E(j.stage)+' · '+j.progress+'%','activity','ve-q')).join('')}${items.map(renderItem).join('')||'<p class="ve-sub">尚无计算结果</p>'}${appl.length?`<details><summary>设置历史 · ${appl.length}</summary>${appl.map(renderItem).join('')}</details>`:''}</details>`
   }
   return [...ams].sort((a,b)=>Number(b.id===aid)-Number(a.id===aid)).map(group).join('')||note('此零件暂未创建分析。')
  }
  function show(key){
   mode=key
   body.querySelectorAll('.vt-tabs [data-vt]').forEach(b=>b.classList.toggle('ve-on',b.dataset.vt===key))
   stream.innerHTML=`<div class="vt-live"><b>${E(d.trial?(d.dirty?'当前工作草稿':'当前设计'):'当前正式设计')} · ${E(human(id,d))}</b>${d.dirty?'<small>修改已留在当前工作副本</small>':''}</div>`+(key==='cad'?e.records.slice().reverse().map(recordLine).join(''):byAnalysis())
   stream.querySelectorAll('[data-snap]').forEach(b=>b.onclick=()=>T.inspectDesign(id,b.dataset.snap))
   stream.querySelectorAll('[data-record]').forEach(b=>b.onclick=()=>T.inspectRun(b.dataset.record))
   for(const r of e.records){
    call(stream,'up'+r.id,()=>promoteDialog(id,r.id))
    call(stream,'from'+r.id,()=>resumeDialog(id,r.id))
   }
   for(const b of stream.querySelectorAll('[data-vt^="use"]'))b.onclick=()=>useResult(b.dataset.vt.slice(3))
  }
  call(body,'cad',()=>show('cad'));call(body,'cae',()=>show('cae'));show(mode)
 },435)
}
function resumeDialog(id,snap){
 const r=T.snapshot(id,snap)
 if(!r)return
 V.modal('从这次设计继续',`<p>${E(T.labels(r.rev))} · ${E(human(id,r))} · ${E(when(r.time))}</p>`+note(T.entry(id,r.rev).trial?'先保留现有草稿，再在这个 T 内继续编辑。历史记录和计算结果都会保留。':'从此正式版创建新的试验方案，保留正式版和已有 T。')+`<div class="ve-act">${local('resume','保留草稿并继续','git-fork','btn primary')}</div>`,body=>call(body,'resume',async()=>{
  if(await T.continueFrom(id,snap)){const a=V.active();if(a?.vtPin)T.part(id).view=T.part(id).active;if(!a?.vtPin||a.k!=='cad'||a.id!==id)V.open('cad',id);V.toast('已保留历史，当前为新工作草稿')}
 }))
}
Object.assign(T,{pick,newTrial,history,compare,useResult,adopt,promoteDialog,resumeDialog})
Object.assign(V.actions,{vtRename:v=>newTrial(...v.split(':')),vtAdopt:adopt,vtPromote:id=>promoteDialog(id),vtFrom:s=>resumeDialog(...s.split(':')),vtUpgrade:s=>promoteDialog(...s.split(':'))})
})();
