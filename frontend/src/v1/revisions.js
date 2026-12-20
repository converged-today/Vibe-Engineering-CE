(function(){
'use strict'
const V=window.VE,{button:B,esc:E,node:N}=V,S=()=>V.s
const isModel=n=>n&&['assembly','part'].includes(n.type)
const sample={rev:'V7',rib:3.5,mass:28.275,note:'初版加强筋 · 内置示例',time:'2026/12/12',demo:true}
const exampleRun={id:'DEMO-490',node:'modal',rev:'V7',solver:'CalculiX',mesh:'M4',value:'609 Hz',time:sample.time,demo:true,input:{object:'block',objectName:'气缸体',analysisName:'自由模态分析 · 历史示例',kind:'模态分析',caseName:'裸缸体自由模态 · 内置示例',solver:'CalculiX',mesh:'M4',revision:'V7',configVersion:1,geometry:{pid:'block',revision:'V7',rib:3.5},config:{nodes:[{id:'root',name:'模态分析',v:{support:'自由模态',modes:6},fields:{support:{label:'支承方式'},modes:{label:'提取阶数'}}},{id:'geometry',name:'气缸体',v:{rib:3.5},fields:{rib:{label:'加强筋厚度',unit:'mm'}}},{id:'material',name:'铸铝',v:{library:'铸铝'},fields:{library:{label:'材料'}}},{id:'mesh',name:'示例网格',v:{size:6},fields:{size:{label:'全局尺寸',unit:'mm'}}}]}}}
const demo=()=>!!(N('modal')&&N('block')&&S().runs.some(x=>x.id==='ENG-502')&&!S().cadVersions.some(x=>x.rev==='V7'))
const modelKey=(id,rev)=>id+'@'+rev
const parse=key=>[key.slice(0,key.lastIndexOf('@')),key.slice(key.lastIndexOf('@')+1)]
const tag=t=>`<span class="ve-tag">${E(t)}</span>`
const msg=t=>`<div class="ve-note">${E(t)}</div>`
V.initRevisions=()=>{
 const s=S()
 s.cadLedger??={}
 for(const n of s.nodes.filter(isModel)){
  if(n.id==='block'||!n.rev||/-T\d+$/.test(n.rev))continue
  const rows=s.cadLedger[n.id]??=[]
  if(!rows.some(x=>x.rev===n.rev))rows.push({rev:n.rev,name:n.name,mass:n.mass,rib:n.rib,source:n.source,ref:n.modelRef,note:n.source?'来源 · '+n.source:'初始记录',members:n.type==='assembly'?s.nodes.filter(t=>isModel(t)&&!t.standalone&&t.parent===n.id).map(t=>[t.name,t.id==='block'?s.assembly:(s.vt?.parts[t.id]?.adopted||t.rev)]):null})
 }
 if(s.baselinePending){
  delete s.baselinePending
  for(const r of s.runs.filter(x=>['ENG-502','ENG-505','ENG-503'].includes(x.id))){
   const f=V.freezeAnalysis?.(r.node)
   if(f){f.mesh=r.mesh;r.input=f}
  }
 }
}
V.designHistory=id=>{
 const s=S(),list=id==='block'?s.cadVersions:(s.cadLedger?.[id]||[])
 return [...(id==='block'&&demo()?[sample]:[]),...list]
}
const frozenByKey=key=>{const x=S().frozen?.find(r=>r.id===key);return x&&V.expandFreeze?V.expandFreeze(x):x}
V.historyRecord=key=>S().runs.find(r=>r.id===key)||frozenByKey(key)||(key===exampleRun.id&&demo()?exampleRun:null)
const recs=id=>{
 const rows=[...V.listFreezes(id),...S().runs.filter(r=>r.node===id),...(id==='modal'&&demo()?[exampleRun]:[])]
 const stamp=r=>Date.parse(r.time||r.date)||0
 return rows.sort((a,b)=>stamp(b)-stamp(a))
}
const objectOf=r=>r.input?.object||({'ENG-502':'block','ENG-505':'block','ENG-503':'engine','CAP-04-8':'cap'})[r.id]||(r.input?.geometry?.pid==='drive'?'engine':r.input?.geometry?.pid)
const designOf=key=>{
 const [id,rev]=parse(key)
 if(rev.startsWith('!'))return V.vt?.snapshot(id,rev.slice(1))
 if(rev.startsWith('~')){
  const r=V.historyRecord(rev.slice(1)),x=r?.input?.trial
  if(!x||objectOf(r)!==id)return
  return {rev:x.rev,rib:x.rib,note:'仅本次试算 · 基于 '+x.source,time:x.time,trial:r.id}
 }
 return V.designHistory(id).find(x=>x.rev===rev)
}
V.showCadOfRun=key=>{
 const r=V.historyRecord(key)
 if(!r)return V.toast('未找到该条历史记录')
 const id=objectOf(r),snap=r.vtSnap||r.input?.vtSnap,k=modelKey(id,r.input?.trial?'~'+r.id:(/-T\d+$/.test(r.rev)&&V.vt?.snapshot(id,snap)?'!'+snap:r.rev))
 if(!id||!designOf(k))return V.modal('缺少当时的 CAD',msg(`${r.id} 记录了 ${r.rev||'未知版本'}，本工程没有随附对应设计。可查看本次运行保存的输入。`)+B('caeHistory:'+key,'查看本次输入','lock-keyhole','btn'))
 V.open('cadHistory',k)
}
V.historyLabel=t=>{
 if(t.k==='cadHistory'){const [id]=parse(t.id),v=designOf(t.id);return `只读 · ${v?.name||N(id)?.name||'CAD'} ${v?.rev||t.id}`}
 const r=V.historyRecord(t.id)
 return `只读 · ${r?.input?.analysisName||N(r?.node)?.name||'CAE'} ${r?.rev||''} · ${t.id}`
}
V.pairVersion=(kind,id,key)=>{
 if(!N(id))return V.toast('当前对象已移除，可继续查看历史')
 V.vt?.clearInspection(V.vt.owner(N(id)))
 const s=S(),type=kind+'History',k=type+':'+key
 for(const tab of [{k:kind,id,key:kind+':'+id},{k:type,id:key,key:k}])if(!s.tabs.some(x=>x.key===tab.key))s.tabs.push(tab)
 s.active=kind+':'+id;s.selected=id;s.showToolsSide=false;V.cmd('left:'+k)
}
V.pickVersion=(kind,id,selected='')=>{
 const cad=kind==='cad',n=N(id),s=S()
 if(!n)return V.toast('请先选择一个工程对象')
 const list=cad?V.designHistory(id).reverse():recs(id)
 const current=cad?(id==='block'&&s.cadDirty?`草稿 · ${s.rib} mm`:(n.scDirty?'原生草稿':'可编辑')):`${n.kind} · ${n.solver||'待选择'}`
 const row=(v,i)=>{
  const key=cad?modelKey(id,v.rev):v.id
  const title=cad?v.rev:(v.applied?'已应用设置 · D'+(v.version||v.input?.configVersion):v.frozen?'冻结设置 · '+(v.name||v.id):v.id)
  const info=cad?[v.note,v.rib!=null?v.rib+' mm':'',v.ref?'SolidCraft 文档':'',v.time]:[v.rev,v.input?.configVersion!=null?'D'+v.input.configVersion:'',v.input?.caseName,v.solver,v.mesh,v.time]
  const badge=cad?(v.rev===n.rev?'最新保存':''):(v.applied?'已应用':v.frozen?'未运行':v.value||'')
  return `<article class="vr-row ${key===selected?'vr-here':''}" data-index="${i}"><div><b>${E(title)}</b> ${badge?tag(badge):''} ${v.demo?tag('内置示例'):''}${key===selected?tag('正在查看'):''}<small>${E(info.filter(Boolean).join(' · '))}</small></div><div class="vr-actions">${B(kind+'History:'+key,'只读打开','lock-keyhole','btn')}<button class="btn" data-pair="${i}">${V.ico('columns-2')}与当前对比</button></div></article>`
 }
 V.modal(`${n.name} · ${cad?'CAD':'CAE'} 版本历史`,`<div class="vr-row vr-current"><div><b>当前工作页 · ${E(n.rev)}</b><small>${E(current)}</small></div>${B('live:'+kind+':'+id,'打开当前','arrow-right','btn')}</div>
 <div class="vr-head"><b>${cad?'已保存的设计':'设置版本、冻结输入与运行记录'} · ${list.length}</b><input type="search" placeholder="搜索版本、时间或说明" aria-label="搜索历史"></div><div class="vr-items">${list.map(row).join('')}<p class="ve-sub" ${list.length?'hidden':''}>${list.length?'没有匹配的历史记录':cad?'保存新版本后可在这里回看。':'应用一次设置、冻结输入或提交分析，即可保留当时的设置。'}</p></div><div class="vr-footer">只读打开保留当前草稿。对比时，旧版与当前工作页并列显示。</div>`,body=>{
  body.querySelector('input').oninput=e=>{
   let found=0
   for(const a of body.querySelectorAll('article')){a.hidden=!a.textContent.toLowerCase().includes(e.target.value.trim().toLowerCase());if(!a.hidden)found++}
   body.querySelector('p').hidden=!!found
  }
  body.querySelectorAll('[data-pair]').forEach(b=>b.onclick=()=>{const x=list[b.dataset.pair];V.pairVersion(kind,id,cad?modelKey(id,x.rev):x.id)})
 },760)
}
V.actions.live=x=>{const [k,id]=x.split(':');S().split=null;V.vt?.clearInspection(V.vt.owner(N(id)));V.open(k,id)}
V.actions.modelVersions=id=>V.pickVersion('cad',id)
V.actions.analysisVersions=id=>V.pickVersion('cae',id)
V.actions.runDesign=key=>V.showCadOfRun(key)
V.actions.branchModel=key=>{
 const [obj]=parse(key),n=N(obj),v=designOf(key)
 if(!n||!v)return
 if(v.id&&V.vt?.snapshot(obj,v.id))return V.vt.resumeDialog(obj,v.id)
 V.modal('从 '+v.rev+' 继续设计',msg('将在新标签打开独立设计副本。当前草稿、装配引用与已完成分析保持原样。')+'<div class="ve-act"><button class="btn primary" id="fromold">创建工作副本</button></div>',body=>{
  body.querySelector('#fromold').onclick=()=>{
   const id=V.uid('cad')
   S().nodes.push({id,name:n.name+' · 派生自 '+v.rev,type:'part',rev:'V1',parent:n.parent||'engine',rib:v.rib,source:v.rev,modelRef:v.ref,sampleBlock:obj==='block'||n.sampleBlock,standalone:true})
   S().split=null;V.open('cad',id)
  }
 })
}
V.actions.derive=rev=>V.actions.branchModel(modelKey('block',rev))
V.cadHistory=(el,key)=>{
 const [id]=parse(key),v=designOf(key),n=N(id)
 if(!v){el.innerHTML=msg('此版本未随当前工程保存。')+B('versions','全部历史','history','btn');return}
 const rows=[['修订',V.vt.labels(v.rev)],['保存时间',v.time],['加强筋',v.rib!=null?v.rib+' mm':null],['示例质量',v.mass!=null?Number(v.mass).toFixed(3)+' kg':null],['说明',v.note],...(v.members||[])]
 const runs=[...S().runs,...(demo()?[exampleRun]:[]),...[...new Set((S().frozen||[]).map(r=>r.node))].flatMap(x=>V.listFreezes(x))].filter(r=>v.trial?r.id===v.trial:r.rev===v.rev&&objectOf(r)===id&&(!v.id||!r.vtSnap||r.vtSnap===v.id))
 const canShow=(id==='block'||n?.sampleBlock)&&v.rib!=null||['cap','head'].includes(id)
 el.innerHTML=`<section class="ve-ca vr-design"><header class="ve-ca-tools">${tag('历史只读')}${v.demo?tag('内置示例'):''}<b>${E(v.name||n?.name)} · ${E(V.vt.labels(v.rev))}</b><div class="ve-fill"></div>${B('modelVersions:'+id,'版本历史','history','btn')}<button data-vr-pair class="btn">${V.ico('columns-2')}并排对比</button>${B('live:cad:'+id,'返回当前','arrow-right','btn primary')}</header><div class="vr-body"><aside><h3>设计记录</h3>${rows.filter(x=>x[1]!=null).map(([k,val])=>`<div class="vr-field"><span>${E(k)}</span><b>${E(val)}</b></div>`).join('')}${n?.type==='part'&&!el.closest('[data-vt-inspect]')?B('branchModel:'+key,'从此继续','git-fork','btn'):''}<h3>引用此版的 CAE</h3>${runs.map(r=>B('caeHistory:'+r.id,`<div>${E(r.input?.analysisName||N(r.node)?.name)}<small>${E(r.id+' · '+(r.value||(r.applied?'已应用设置 D'+r.version:'冻结设置')))}</small></div>`,'activity','ve-q')).join('')||'<small>暂无已关联的分析记录</small>'}</aside><div class="ve-ca-view">${v.ref?'<div class="vr-native"></div>':canShow?'<canvas></canvas><span class="vr-caption">历史参数示意 · 拖动旋转 / 滚轮缩放</span>':msg('此版本仅存设计记录，未附模型文件。')}</div></div></section>`
 el.querySelector('[data-vr-pair]').onclick=()=>V.pairVersion('cad',id,key)
 if(v.ref){V.previewNative(el,v);return V.modelViewer(el,v)}
 if(canShow&&window.VEView27){
  let view=VEView27.mount(el.querySelector('canvas'),{pid:n?.sampleBlock?'block':id,rib:v.rib})
  el._dispose=()=>view.dispose()
  if(id==='block'||n?.sampleBlock)V.modelViewer(el,v)
 }
}
const oldPage=V.versions
V.versions=(el)=>{
 oldPage(el)
 const page=el.querySelector('.ve-page')
 if(!page)return
 const rows=S().nodes.filter(n=>isModel(n)||n.kind).sort((a,b)=>Number(b.id==='block')-Number(a.id==='block'))
 page.firstElementChild.insertAdjacentHTML('afterend',`<div class="vr-focus"><b>按对象回看</b><select aria-label="历史对象">${rows.map((n,i)=>`<option value="${i}">${n.kind?'CAE':'CAD'} · ${E(n.name)} · ${E(n.rev)}</option>`).join('')}</select><button class="btn" data-vr-list>${V.ico('history')}版本历史</button></div>`)
 page.querySelector('[data-vr-list]').onclick=()=>{const n=rows[page.querySelector('select').value];if(n)V.pickVersion(n.kind?'cae':'cad',n.id)}
 page.querySelectorAll('[data-ve^="archive:cad-"]').forEach(btn=>btn.dataset.ve='cadHistory:block@'+btn.dataset.ve.slice(12))
 page.querySelectorAll('[data-ve^="record:"]').forEach(btn=>btn.dataset.ve='caeHistory:'+btn.dataset.ve.slice(7))
}
})();
