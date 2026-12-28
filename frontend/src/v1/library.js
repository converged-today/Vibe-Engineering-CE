import {same} from './mechanics-state.js'
import * as Files from './document-files.js'
import {exportPdf,pdfPages,valueCandidates} from './document-values.js'
import {fingerprint} from './portable.js'
import {massLedger,massReport,showMassLedger} from './mass-ledger.js'
import {pluginCatalog} from './plugin-center.js'
import {abaqusResults} from './abaqus-results.js'

;(()=>{

'use strict';
const V=window.VE,$=(el,q)=>el.querySelector(q),all=(el,q)=>[...el.querySelectorAll(q)];
const e=v=>V.esc(String(v??'')),ic=(k,size=16)=>V.ico(k,size),S=()=>V.s,L=()=>V.s.lib||=( {} ),id=k=>V.uid(k),node=k=>V.node(k), save=()=>V.save(),refresh=()=>V.render();
const btn=(a,b,k='',cl='btn',attrs='')=>`<button type="button" class="${cl}" data-lib="${e(a)}" ${attrs}>${k?ic(k):''}${e(b)}</button>`;
const tag=v=>`<span class="lib-tag">${e(v)}</span>`;
const badge=v=>`<span class="lib-state ${/达标|已就绪|完成|通过/.test(v)&&!v.startsWith("未")?'lib-ok':/失败|未达标|冲突/.test(v)?'lib-no':'lib-wait'}">${e(v)}</span>`;
const option=(k,t,v)=>`<option value="${e(k)}"${k===v?' selected':''}>${e(t)}</option>`,opts=(list,v)=>list.map(x=>option(x,x,v)).join('');
const label=(t,b)=>`<label class="lib-lab">${e(t)}${b}</label>`;
const inp=(n,v='',type='text',attrs='')=>`<input name="${n}" value="${e(v)}" type="${type}" ${type==='number'?'step="any"':'maxlength="140"'} ${attrs}>`;
const note=(t,cl='')=>`<div class="lib-note ${cl}">${e(t)}</div>`;
const time=()=>new Date().toLocaleTimeString('zh-CN',{hour12:false});
const log=(cat,msg)=>{const l=L();l.activity||=[];l.activity.unshift({cat,msg,time:time()});l.activity=l.activity.slice(0,80)};
const history=(cat,n=6)=>`<div class="lib-audit">${(L().activity||[]).filter(x=>x.cat===cat).slice(0,n).map(x=>`<div><time>${e(x.time)}</time>${e(x.msg)}</div>`).join('')||'<div class="lib-small">暂无变更记录</div>'}</div>`;
const wrap=(ico,title,trail,actions,html)=>`<div class="lib-view"><div class="lib-shell"><div class="lib-top"><div><div class="lib-crumb">${ic(ico,14)} ${e(trail)}</div><h1>${e(title)}</h1></div><div class="lib-row">${actions}</div></div>${html}</div></div>`;
function on(el,fn){el.onclick=ev=>{const b=ev.target.closest('[data-lib]');if(b&&el.contains(b)){ev.preventDefault();fn(b.dataset.lib,b)}}}
function form(title,body,go,commit,setup,width=486){
 V.modal(title,`<form class="lib-dialog">${body}<div class="lib-error" role="alert"></div><div class="lib-footer">${btn('cancel','取消')}<button class="primary" type="submit">${e(go)}</button></div></form>`,box=>{
 const f=$(box,'.lib-dialog');setup?.(f);$(f,'[data-lib=cancel]').onclick=()=>V.close();
 f.onsubmit=ev=>{ev.preventDefault();const d=Object.fromEntries(new FormData(f));const stop=msg=>$(f,'.lib-error').textContent=msg;
 try{const res=commit(d,f);if(typeof res==='string'){stop(res);return}V.close();if(typeof res==='function')res();else refresh()}catch(err){stop(err.message)}}
 },width)
}
function pick(rows,key){return `<div class="lib-seline"><select aria-label="选择条目" data-lib-pick>${rows.map(x=>option(x.id,x.label,key)).join('')}</select></div><div class="lib-pane">${rows.map(x=>btnChoice(x,key)).join('')}</div>`}
function btnChoice(x,key){return `<button class="lib-choice" type="button" aria-pressed="${x.id===key}" data-lib="select" data-id="${e(x.id)}">${ic(x.icon||'file-text')}<span><strong>${e(x.label)}</strong><span class="lib-small">${e(x.sub)}</span></span></button>`}
const num=x=>Number.isFinite(Number(x))?Number(Number(x).toFixed(5)).toString():'—',sign=x=>(x>0?'+':'')+num(x);
const valuePart=v=>{const m=String(v??'').trim().match(/^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*(.*)$/i);return m&&Number.isFinite(+m[1])?{x:+m[1],u:m[2].trim()}:{x:null,u:''}};
const roleOptions=['必验','参考','未绑定'];
const modeList=['下限','上限','区间','公差','相对基线增幅'];
// 对象名仅用于展示。重名时保留装配路径和实例编号，选择与引用始终使用 ID。
function objectLabel(n){
 if(!n)return '来源已移除'
 if(!S().nodes.some(t=>t!==n&&t.type===n.type&&t.name===n.name))return n.name
 return [node(n.parent)?.name,n.name,n.code||n.id].filter(Boolean).join(' / ')
}
V.objectLabel=objectLabel
V.showMassLedger=id=>showMassLedger(V,id)
const model=n=>['part','assembly'].includes(n?.type)&&!n.standalone
function ownerOf(key=S().selected){
 const n=node(key)
 if(model(n))return key
 const parent=node(n?.input||n?.parent)
 return model(parent)?parent.id:'engine'
}
function ownerSelect(key,includeAnalysis=false){
 const rows=S().nodes.filter(n=>model(n)||includeAnalysis&&n.type==='analysis'&&!n.standalone)
 return label('关联对象',`<select name="parent">${rows.map(n=>option(n.id,objectLabel(n),key)).join('')}</select>`)
}
function inScope(n,owner){
 const seen=new Set()
 for(let item=n;item&&!item.standalone&&!seen.has(item.id);item=node(item.input||item.parent)){
  if(item.id===owner)return true
  seen.add(item.id)
 }
 return false
}
const analyzable=(n,owner)=>n?.type==='analysis'&&!n.counterpart&&!n.staticRecord&&!String(n.rev).startsWith('草稿-')&&inScope(n,owner)
function newRequirement(parent=ownerOf(),name=''){
 form('新建工程需求',ownerSelect(parent)+label('名称',inp('name',name,'text','required'))+
  label('工程描述','<textarea name="desc" maxlength="1400"></textarea>'),'保存',d=>{
   if(!d.name.trim())return '请填写名称'
   if(!model(node(d.parent)))return '关联对象已改变，请重新选择'
   const key=id('req')
   S().nodes.push({id:key,name:d.name.trim(),type:'req',parent:d.parent,rev:'V1',desc:d.desc.trim()})
   reqData(key)
   return ()=>V.open('req',key)
  })
}
V.newRequirement=newRequirement
function reqData(rid){
 const l=L();l.req||={};let r=l.req[rid];if(!r){
 const main=rid==='req1'&&!!node('block');
 r=l.req[rid]={list:main?[{id:'base',name:'一阶弹性频率',unit:'Hz',mode:'下限',lo:S().threshold??620,scope:'气缸体 · 裸缸体自由模态',sources:[{id:'b1',key:'modal',kind:'CAE',role:'必验'}]}]:[],desc:main?'检查裸缸体自由模态下的一阶弹性频率，避免与工作频段重叠。':node(rid)?.desc||''}
 }
 if(rid==='req1'&&node('block')&&r.list[0]?.id==='base') r.list[0].lo=Number(S().threshold??620);
 if(rid==='capModalReq'&&!r.seededFourHole&&r.list[0]){
  const c=node('capModal')?.cases?.find(x=>x.name==='四孔固定'&&x.historic),m=r.list[0];
  if(c&&!m.sources.some(x=>x.caseId===c.id)&&m.sources.some(x=>x.key==='capModal'))m.sources.push({id:'refFourHole',key:'capModal',caseId:c.id,kind:'示例工况',role:'参考'});
  r.seededFourHole=true
 }
 return r
}
const conditions=n=>n?.cases?.length?n.cases:[{id:'default',name:'默认工况'}]
const caseKey=(n,caseId)=>caseId??conditions(n)[0].id
const copy=value=>JSON.parse(JSON.stringify(value))
const raw=x=>Number.isFinite(x)?String(x):'—'
const actual=r=>!Number.isFinite(r.x)?'暂无正式读数':raw(r.x)+' '+(r.u||'单位待核对')
const eligible=r=>r.id&&r.rev&&!r.trial&&!r.counterpart&&!r.frozen&&!r.input?.trial&&!String(r.rev).startsWith('草稿-')&&
 (!r.status||['completed','done','已完成'].includes(r.status))
function reading(r){
 const {x,u}=valuePart(r?.value)
 return {x:r&&Object.hasOwn(r,'rawValue')?(Number.isFinite(r.rawValue)?r.rawValue:null):x,u:r?.unit??u}
}
function sameCase(r,n,c){
 const input=r.input||{},owner=n.input||n.parent
 // 内置整机视图的渲染标识为 drive。只在原分析、对象、工况及几何版本均可核对时识别。
 const engineView=input.geometry?.pid==='drive'&&owner==='engine'&&n.id==='engmode'&&
  V.sys?.()==='ice'&&V.isExample()&&input.object===owner&&input.analysisId===n.id&&
  input.caseId===c.id&&input.geometry.revision===r.rev
 return eligible(r)&&r.node===n.id&&(!r.systemId||r.systemId===V.sys?.())&&(!input.systemId||input.systemId===V.sys?.())&&
  (!input.object||input.object===owner)&&(!input.geometry?.pid||input.geometry.pid===owner||engineView)&&
  (!input.analysisId||input.analysisId===n.id)&&(!input.kind||input.kind===n.kind)&&
  (r.caseId??input.caseId??(conditions(n).length===1?c.id:null))===c.id&&(!input.caseId||input.caseId===c.id)
}
function matchesInput(r,n,c){
 const target=c===conditions(n)[0]||!n.cases?.length?n:c
 const input=r.input||{},source=r.sourceRun&&(S().runs||[]).find(item=>item.id===r.sourceRun)
 if(r.sourceRun&&(!source||source.node!==n.id||source.vtSnap!==r.sourceSnap||source.value!==r.value||
    source.solver!==r.solver||!sameCase(source,n,c)))return false
 const rev=source?.rev||n.rev,snap=source?.vtSnap||n.vtSnap
 return r.rev===n.rev&&(!c.rev||c.rev===n.rev)&&!n.mappingIssue&&!target.mappingIssue&&
  (!r.solver||!(target.solver||n.solver)||r.solver===(target.solver||n.solver))&&
  (!input.solver||input.solver===r.solver)&&(!input.revision||input.revision===rev)&&
  (!input.geometry?.revision||input.geometry.revision===rev)&&(!input.geometry?.vtSnap||input.geometry.vtSnap===snap)&&
  (n.vtSnap||'')===(r.vtSnap||'')&&(!input.vtSnap||input.vtSnap===snap)&&
  (!r.key||target!==n||!V.vtCompatible||V.vtCompatible(r))
}
function matchesMode({run,value,unit},modeIndex,field){
 if(field!==undefined)return field==='mises'&&modeIndex===undefined&&run?.field===field&&
  run.scope?.analysis==='static'&&unit==='MPa'&&value===run.stress?.max_mises&&
  run.stress?.frd_sha256===run.outputs_sha256?.['mod.frd']&&run.stress?.region==='all_nodes'&&
  run.stress?.averaging==='ccx_nodal_components'
 if(run?.field==='mises')return false
 if(modeIndex===undefined)return !run?.modeIndex
 return Number.isInteger(modeIndex)&&modeIndex>=1&&modeIndex<=24&&run?.modeIndex===modeIndex&&
  run.scope?.analysis==='frequency'&&unit==='Hz'&&Array.isArray(run.frequencies_hz)&&run.frequencies_hz.length===run.modes&&
  modeIndex<=run.modes&&Number.isFinite(value)&&value>=0&&run.frequencies_hz[modeIndex-1]===value
}
function caseResult(n,c,modeIndex,field){
 const primary=c.id===conditions(n)[0].id,target=primary?n:c
 const pending='暂无正式读数'
 if(n.counterpart||String(n.rev).startsWith('草稿-'))return {pending:'草稿或对算'}
 const evidence=V.caseEvidence?.(n,c.id,modeIndex,field)
 // 外部冻结输入的唯一读口。未采信、已失效或不可核验时不得借用页面显示值。
 if(evidence!=null||target.externalBinding||modeIndex!==undefined||field!==undefined){
  const {value,unit,run,reason,candidates=[]}=evidence||{}
  const selected=modeIndex===undefined&&run?.modeIndex!==undefined?1:modeIndex
  const valid=run?.accepted===true&&run.id&&run.node===n.id&&run.caseId===c.id&&run.rev===n.rev&&
   Number.isFinite(value)&&matchesMode(evidence,selected,field)
  return {x:valid?value:null,u:unit||'',run:valid?run:null,external:true,modeIndex:selected,field,
    pending:reason||(selected!==undefined?'原始阶次待核对':pending),candidates:valid?candidates:[]}
 }
 const value=target.value
 if(value==null||value==='')return {pending:'待计算'}
 const matches=(S().runs||[]).filter(r=>r.accepted===true&&sameCase(r,n,c)&&matchesInput(r,n,c)&&
  (!target.vtRun||target.vtRun===r.id)&&r.value===value)
 if(matches.length!==1)return {pending:matches.length?'采信记录不唯一':'尚未采信'}
 const run=matches[0]
 return {...reading(run),run,pending}
}
function current(src){
 const n=node(src.key);
 if(src.kind==='示例工况'){
  const c=n?.cases?.find(x=>x.historic&&x.id===src.caseId),ok=c&&n.rev===c.rev&&!n.counterpart&&(!src.owner||analyzable(n,src.owner))&&!String(c.rev).startsWith('草稿-');
  const {x,u}=valuePart(ok?c.value:null);
  return {name:c?.name||'原工况不可用',x,u,ref:[c?.rev,'历史示例',ok?'':'输入已变更'].filter(Boolean).join(' · '),key:src.key,pending:'待复核'}
 }
 if(src.kind==='CAE'){
 if(n?.type!=='analysis'||src.owner&&!analyzable(n,src.owner)||src.objectId&&src.objectId!==(n.input||n.parent))
  return {name:objectLabel(n),x:null,u:'',ref:'关联对象已改变',pending:'待复核'}
 const caseId=caseKey(n,src.caseId),c=conditions(n).find(c=>c.id===caseId&&!c.historic)
 if(!c)return {name:objectLabel(n),x:null,u:'',caseId,ref:'原工况不可用',pending:'待复核'}
 const result=caseResult(n,c,src.modeIndex,src.field),name=objectLabel(n)+(n.cases?.length>1?' · '+c.name:'')+
  (src.field==='mises'?' · 全模型节点 Mises 峰值':result.modeIndex!==undefined?' · 第 '+result.modeIndex+' 阶频率':'')
 return {name,x:null,u:'',...result,caseId,caseName:c.name,ref:[n.rev,result.run?.id||result.pending].filter(Boolean).join(' · '),key:src.key};
 }
 if(src.kind==='CAD'){
  const ledger=model(n)&&(!src.owner||inScope(n,src.owner))?massLedger(V,n.id):null
  const pending=!ledger?'关联位置已改变':ledger.missing?'数据不全 · 缺 '+ledger.missing+' 项':''
  return {name:objectLabel(n)+'设计质量',x:ledger?.kg??null,u:'kg',ledger,
   ref:['CAD',ledger?.basis,ledger?.rev,pending].filter(Boolean).join(' · '),key:ledger?.id,pending}
 }
 return {name:src.name,x:Number.isFinite(src.x)?src.x:null,u:src.u,ref:src.kind+' · '+src.ref,pending:'缺少读数'}
}
function margin(m,x){
 if(!Number.isFinite(x)||!Number.isFinite(m.lo)||modeList.indexOf(m.mode)<0)return null
 if(modeList.indexOf(m.mode)>=2&&!Number.isFinite(m.hi))return null
 if(m.mode==='下限')return x-m.lo;
 if(m.mode==='上限')return m.lo-x;
 if(m.mode==='区间')return m.hi<m.lo?null:Math.min(x-m.lo,m.hi-x);
 if(m.mode==='公差')return m.hi<0?null:m.hi-Math.abs(x-m.lo);
 return m.hi?(x-m.hi)*100/Math.abs(m.hi)-m.lo:null
}
const scale={Hz:['frequency',0],kHz:['frequency',3],Pa:['pressure',0],kPa:['pressure',3],MPa:['pressure',6],GPa:['pressure',9],
 mm:['length',-3],cm:['length',-2],m:['length',0],kg:['mass',0],g:['mass',-3],N:['force',0],kN:['force',3]}
function converted(x,from,to){
 if(!Number.isFinite(x)||!from||!to)return null
 if(from===to)return x
 const a=scale[from],b=scale[to]
 if(!Array.isArray(a)||!Array.isArray(b)||a[0]!==b[0])return null
 const [v,power=0]=String(x).split('e'),value=Number(v+'e'+(Number(power)+a[1]-b[1]))
 return Number.isFinite(value)&&(value||!x)?value:null
}
const ruleOf=m=>({id:m.id,name:m.name,unit:m.unit,mode:m.mode,lo:m.lo,hi:m.hi,scope:m.scope,revision:m.revision||1})
const diffUnit=m=>m.mode==='相对基线增幅'?'%':m.unit
const displayDelta=x=>x!==0&&Math.abs(x)<.0001?(x>0?'+':'')+String(x):sign(x)
function alternatives(r,src){
 if(!r.run)return []
 const n=node(src.key),c=conditions(n).find(item=>item.id===r.caseId)
 if(r.external)return r.candidates.filter(a=>a.run?.id&&a.run.id!==r.run.id&&a.run.node===n.id&&matchesMode(a,r.modeIndex,r.field)&&
  a.run.caseId===c.id&&a.run.rev===n.rev&&a.run.accepted!==true).map(a=>({
   run:a.run,x:a.value,u:a.unit,modeIndex:r.modeIndex,field:r.field,comparable:a.comparable===true&&same(a.run.scope,r.run.scope)&&a.run.modes===r.run.modes,id:a.run.id}))
 const alternatives=(S().runs||[]).filter(a=>a.id!==r.run.id&&a.accepted===false&&sameCase(a,n,c)).map(a=>{
  const comparable=matchesInput(a,n,c)&&!!a.input&&!!r.run.input&&a.solver===r.run.solver&&
   (!a.key||!r.run.key||a.key===r.run.key)&&same(a.input,r.run.input)
  return {id:a.id,run:a,...reading(a),comparable}
 })
 if(Number.isFinite(src.alt)&&src.refKey===r.ref&&V.isExample())alternatives.push({
   id:src.altRef,x:src.alt,u:r.u,comparable:src.comparable!==false,demo:true})
 return alternatives
}
function goal(m){return (m.mode==='区间'?`${m.lo} ~ ${m.hi}`:m.mode==='公差'?`${m.lo} ± ${m.hi}`:m.mode==='相对基线增幅'?`相对 ${m.hi} ${m.unit} 增幅 ≥ ${m.lo}%`:(m.mode==='下限'?'≥ ':'≤ ')+m.lo)+(m.mode==='相对基线增幅'?'':' '+m.unit)}
function evalMetric(m){
 const rows=m.sources.map(src=>{
 const r=current(src),value=converted(r.x,r.u,m.unit),diff=margin(m,value)
 const delta=Number.isFinite(diff)?diff:null
 const candidates=alternatives(r,src).map(item=>{
  const diff=margin(m,converted(item.x,item.u,m.unit))
  const comparable=item.comparable&&Number.isFinite(diff)&&delta!=null
  const reviewed=item.demo?src.resolved===goal(m):!r.external&&src.reviews?.some(decision=>
    decision.accepted===r.run.id&&decision.candidate===item.id&&decision.rule.revision===(m.revision||1)&&decision.goal===goal(m))
  const conflict=comparable&&!reviewed&&(delta>=0)!==(diff>=0)
  return {...item,comparable,delta:comparable?diff:null,conflict,status:!comparable?'仅并列':reviewed?'已复核':diff<0?'未达标':'达标'}
 })
 const conflict=candidates.some(item=>item.conflict)
 return {...r,src,value,candidates,delta,status:conflict?'结果冲突':r.x==null?'待验证':value==null?'单位待核对':
  delta==null?m.mode==='相对基线增幅'&&!m.hi?'零基线不可计算':'判据待核对':delta<0?'未达标':'达标'}
 });
 const required=rows.filter(x=>x.src.role==='必验');
 const status=!required.length?'待绑定':required.some(x=>x.status==='结果冲突')?'结果冲突':required.some(x=>x.status==='未达标')?'未达标':required.some(x=>x.status!=='达标')?'待验证':'达标';
 return {rows,status}
}
V.evaluateMetric=evalMetric
V.requirementStatus=rid=>{
 const states=(L().req?.[rid]?.list||[]).map(m=>evalMetric(m).status)
 return ['结果冲突','未达标','待验证','待绑定'].find(status=>states.includes(status))||(states.length?'达标':'待绑定')
}
function rowActions(row){
 const actions=[]
 if(row.ledger)actions.push(btn('massLedger','质量明细','','lib-link'),btn('unlink','解绑','','lib-link'))
 if(row.run){
  actions.push(btn('evidence','查看依据','','lib-link'))
  if(row.external)actions.push(btn('source','核对结果','','lib-link'))
  else if(row.candidates.some(a=>a.run))actions.push(btn('review','复核运行','','lib-link'))
  if(!row.external&&V.isExample()&&row.delta!=null)actions.push(btn('contrast','对算复核','','lib-link'))
 }
 if(!actions.length)actions.push(btn('unlink','解绑','','lib-link'))
 return actions.join('')
}
function comparison(row){
 return row.candidates.map(item=>'<div class="lib-small">'+e(
   [item.run?.rev,item.id,actual(item),item.status,item.conflict?'待复核':''].filter(Boolean).join(' · '))+'</div>').join('')
}
function metricCard(rid,m){
 const z=evalMetric(m),sample=z.rows.filter(x=>x.src.role==='必验'&&x.delta!=null).sort((a,b)=>a.delta-b.delta)[0];
 const main=m.id==='base';
 return `<section class="lib-box" data-mid="${e(m.id)}"><div class="lib-between"><h2>${e(m.name)}</h2><div class="lib-row">${badge(z.status)}${btn('editRule','编辑判据','pencil','lib-link')}</div></div>
 <div class="${main?'lib-hero':''}"><div><div class="lib-small lib-topgap">${e(m.scope||'指标范围')} · ${e(m.mode)}</div>
 ${main?`<div class="lib-number">${sample?num(sample.value):'—'} <small>${e(m.unit)}</small></div>`:''}
 <div class="lib-row"><strong>目标 ${e(goal(m))}</strong>${sample?`<span class="${sample.delta>=0?'lib-ok':'lib-no'}">余量 ${displayDelta(sample.delta)} ${e(diffUnit(m))}</span>`:''}</div>
 <div class="lib-small lib-topgap">最不利必验项　${e(sample?sample.name+' · '+sample.ref:'暂无可判定读数')}</div></div>
 ${main&&sample?.key==='modal'&&sample?.x===638&&node('modal')?.rev==='V8'?`<figure><img src="${V.img('result')}" alt="气缸体 V8 示例振型"><figcaption>V8 · 示意振型</figcaption></figure>`:main?`<div>${note('本页仅显示已有证据。查看对应振型需打开本次运行。')}</div>`:''}</div>
 <div class="lib-between lib-topgap"><h3>验证来源 ${m.sources.length}</h3>${btn('bind','绑定来源','plus','lib-link')}</div>
 ${!z.rows.length?note('仅有判据。绑定已计算的分析或补充测量结果后才能判定。'):`
 <div class="lib-tablewrap"><table class="lib-grid"><thead><tr><th>输入或证据</th><th>角色</th><th>实际值</th><th>余量</th><th>判定</th><th>操作</th></tr></thead><tbody>${z.rows.map(x=>`<tr data-sid="${e(x.src.id)}"><td>${x.key?btn('source',x.name,'','lib-link'):e(x.name)}<div class="lib-small">${e(x.ref)}</div>${comparison(x)}</td><td><select data-role-key aria-label="${e(x.name)}的角色">${opts(roleOptions,x.src.role)}</select></td><td>${x.x!=null?e(actual(x)):'—'}</td><td>${x.delta!=null?displayDelta(x.delta)+(m.mode==='相对基线增幅'?'%':''):'—'}</td><td>${badge(x.status)}</td><td>${rowActions(x)}</td></tr>`).join('')}</tbody></table></div>`}
 ${z.rows.some(r=>r.status==='结果冲突')?note('可比结果位于判据两侧。保留原采信值，待复核。','warn'):''}</section>`
}
function editRule(rid,m){
 const main=m?.id==='base',title=m?'编辑判据':'新增定量指标',r=reqData(rid);
 const rule=m||{name:'',unit:'',mode:'上限',lo:'',scope:''};
 const rebind=o=>m&&((m.scope??'').trim()!==o.scope||m.unit!==o.unit)
 const html=label('指标名称',inp('name',rule.name,'text','required'))+`<div class="lib-row">${label('判据',`<select name="mode">${opts(main?['下限']:modeList,rule.mode)}</select>`)}${label('结果单位',inp('unit',rule.unit,'text',main?'readonly':'required'))}</div><div class="lib-row"><label class="lib-lab"><span data-k="lim">门限</span>${inp('lo',rule.lo,'number','required')}</label><label class="lib-lab"><span data-k="second"></span>${inp('hi',rule.hi??'','number')}</label></div>`+label('区域、步或阶',inp('scope',rule.scope))+`<div class="lib-note info" data-preview></div>`;
 const make=d=>({name:d.name.trim(),unit:d.unit.trim(),mode:d.mode,lo:d.lo.trim()?+d.lo:NaN,hi:+d.hi,scope:d.scope.trim()});
 const validate=o=>!o.unit||!Number.isFinite(o.lo)?'请填写门限与结果单位':o.mode==='区间'&&o.hi<o.lo?'上限须大于等于下限':o.mode==='公差'&&o.hi<0?'对称公差不能小于零':o.mode==='相对基线增幅'&&!o.hi?'基线不能为零':'';
 form(title,html,'保存判据',d=>{
 const o=make(d);if(!o.name||!o.unit)return '请填写名称与单位';if(validate(o))return validate(o);
 if(r.list.some(item=>item!==m&&item.name===o.name))return '该需求中已有同名指标';
 if(m){
 const old=goal(m)
 const before=evalMetric(m)
 ;(m.changes??=[]).push(copy({at:new Date().toISOString(),rule:ruleOf(m),status:before.status,
  readings:before.rows.map(row=>({binding:row.src.id,role:row.src.role,run:row.run?.id,modeIndex:row.modeIndex,x:row.x,u:row.u,delta:row.delta,status:row.status}))}))
 m.revision=(m.revision||1)+1
 if(rebind(o)){m.sources=[];V.toast('范围或单位改变，请重新绑定适用来源')}
 Object.assign(m,o);if(main)S().threshold=m.lo;if(r.list[0]===m&&node(rid))node(rid).goal=goal(m);
 log(rid,`${m.name}　${old} → ${goal(m)} · ${evalMetric(m).status}`)
 }else{r.list.push({...o,id:id('met'),revision:1,sources:[]});if(r.list.length===1)node(rid).goal=goal(o);log(rid,'新增指标 '+o.name)}
 },f=>{
 const update=()=>{
 const mode=f.elements.mode.value,hi=f.elements.hi,need=modeList.indexOf(mode)>=2;
 hi.required=need;hi.parentElement.hidden=!need;
 $(f,'[data-k=lim]').textContent=mode==='区间'?'下限':mode==='公差'?'标称值':mode==='相对基线增幅'?'最低增幅 (%)':'门限';
 $(f,'[data-k=second]').textContent=mode==='区间'?'上限':mode==='公差'?'对称偏差':'基线值';
 const o=make(Object.fromEntries(new FormData(f)));
 const changed=rebind(o);
 $(f,'[data-preview]').textContent=validate(o)||(changed?'单位或区域变化将解除当前指标的绑定，原始证据仍保留。':`${goal(o)}　·　${m?evalMetric({...m,...o}).status:'待绑定'}。修改门限只重判，不重新求解。`)
 };f.oninput=update;update()
 })
}
function caseChoices(owner){
 return S().nodes.filter(n=>analyzable(n,owner)).flatMap(n=>conditions(n).flatMap((c,index)=>{
  if(c.historic&&c.rev!==n.rev)return []
  const src={owner,key:n.id,objectId:n.input||n.parent,caseId:c.id,kind:c.historic?'示例工况':'CAE'}
  const binding=(index?c:n).externalBinding
  const modes=!c.historic&&binding?.analysis==='frequency'&&Number.isInteger(binding.modes)&&
   binding.modes>0&&binding.modes<=24&&binding.modes===binding.model?.modes?binding.modes:0
  const choice={id:index?n.id+'#'+c.id:n.id,src,modes,input:binding?.model?.input_sha256,value:modes?'原始频率 '+modes+' 阶':actual(current(src)),
   name:objectLabel(n)+' · '+(c.name||c.id)+(c.historic?'（历史示例）':'')}
  if(c.historic||binding?.analysis!=='static'||binding.stress!==true)return [choice]
  const stress={...src,field:'mises'}
  return [{...choice,name:choice.name+' · 最大位移'},
   {...choice,id:choice.id+'#mises',name:choice.name+' · 全模型节点 Mises 峰值（MPa）',src:stress,value:actual(current(stress))}]
 }))
}
function renderModes(f,choices){
 const box=$(f,'[data-modes]'),choice=choices.find(item=>item.id===f.elements.key.value)
 if(!choice?.modes){box.innerHTML='';return}
 const selections=Array.from({length:choice.modes},(_,i)=>{
  const modeIndex=i+1,x=current({...choice.src,modeIndex})
  return option(String(modeIndex),'第 '+modeIndex+' 阶 · '+actual(x))
 })
 box.innerHTML=label('原始频率阶次','<select name="modeIndex">'+selections.join('')+'</select>')+
  note('按求解器原始顺序取值。未区分刚体与弹性模态，未做振型配对。')
}
function selectedSource(owner,choices,d){
 const selected=choices.find(item=>item.id===d.key)
 if(!selected||!caseChoices(owner).some(item=>same(item,selected)))return
 if(!selected.modes)return selected.src
 const modeIndex=Number(d.modeIndex)
 if(Number.isInteger(modeIndex)&&modeIndex>0&&modeIndex<=selected.modes)return {...selected.src,modeIndex}
}
function bind(rid,m){
 const owner=node(rid).parent,cases=caseChoices(owner)
 const designs=S().nodes.filter(n=>model(n)&&inScope(n,owner))
 const html=`<div class="lib-row">${label('来源',`<select name="kind">${opts(['CAE','CAD','手工录入','人工试验',...(V.isExample()?['插件回读样例']:[])],'CAE')}</select>`)}
 ${label('角色',`<select name="role">${opts(['必验','参考'],'必验')}</select>`)}</div>
 <div data-case>${label('仿真工况',`<select name="key">${cases.map(n=>option(n.id,n.name+' · '+(n.value||'暂无正式读数'),m.unit==='MPa'?'stress':'modal')).join('')||option('','关联对象尚无分析')}</select>`)}<div data-modes></div></div>
 <div data-manual>${label('工况名称',inp('name'))}<div class="lib-row">${label('读数 ('+m.unit+')',inp('x','','number'))}${label('来源 / 记录编号',inp('ref'))}</div></div>
 <div data-cad>${label('设计质量（kg）',`<select name="cad">${designs.map(n=>option(n.id,objectLabel(n),owner)).join('')}</select>`)}</div>`+
 note('同一来源可验证多个指标。草稿试算和对算不能直接作为正式验证来源。');
 form('绑定验证来源',html,'确认绑定',d=>{
 const src={id:id('b'),kind:d.kind,role:d.role};
 if(['CAE','CAD'].includes(d.kind)){
 if(d.kind==='CAD'){
  if(!designs.some(n=>n.id===d.cad&&inScope(n,owner)))return '请选择关联对象下的有效来源'
  if(converted(1,'kg',m.unit)==null)return '设计质量的单位为 kg，请核对指标单位'
  Object.assign(src,{key:d.cad,owner})
 }else{
  const selected=selectedSource(owner,cases,d)
  if(!selected)return '请选择关联对象下的有效工况和阶次'
  Object.assign(src,selected)
 }
 if(!src.key||!node(src.key))return '来源在当前工程中不可用';
 if(m.sources.some(s=>s.key===src.key&&caseKey(node(src.key),s.caseId)===caseKey(node(src.key),src.caseId)&&
   s.field===src.field&&(s.modeIndex??1)===(src.modeIndex??1)))return '该来源已绑定';
 const cur=current(src);if(cur.x!=null&&converted(cur.x,cur.u,m.unit)==null)return '请先核对数据单位，目标单位为 '+m.unit
 }else{
 if(d.x===''||!Number.isFinite(+d.x)||!d.name.trim()||!d.ref.trim())return '工况、读数与记录编号都需要填写';
 Object.assign(src,{x:+d.x,u:m.unit,name:d.name.trim(),ref:d.ref.trim()})
 }
 m.sources.push(src);log(rid,`新增${src.role}来源 · ${current(src).name}`)
 },f=>{
  f.elements.key.onchange=()=>renderModes(f,cases);renderModes(f,cases)
  const fn=()=>{const k=f.elements.kind.value;$(f,'[data-case]').hidden=k!=='CAE';$(f,'[data-cad]').hidden=k!=='CAD';$(f,'[data-manual]').hidden=['CAE','CAD'].includes(k)}
  f.onchange=fn;fn()
 })
}
function contrast(rid,m,src){
 const cur=current(src);
 if(!V.isExample()||cur.external||!cur.run)return
 const compare=['同一输入、工况与提取范围','边界或范围不同，仅并列']
 form('对算复核 · '+cur.name,note(`原值 ${cur.x} ${cur.u}　·　${cur.ref}　·　${goal(m)}。下方可录入一份演示对算结果。`)+label('对算候选值 ('+cur.u+')',inp('x',src.refKey===cur.ref?src.alt??'':'','number','required'))+label('方案或运行编号',inp('ref',src.altRef||'对算示例','text','required'))+label('可比性',`<select name="compare">${opts(compare,compare[src.comparable===false?1:0])}</select>`)+label('处理',`<select name="keep">${opts(['登记候选，等待复核','核对后保留原证据'],'登记候选，等待复核')}</select>`)+label('复核理由',inp('why')),'记录',d=>{
 if(current(src).ref!==cur.ref)return '输入已变更，请重新核对';
 if(d.keep.startsWith('核对')&&!d.why.trim())return '请填写保留原证据的理由';
 if(!d.x.trim()||!Number.isFinite(+d.x)||!d.ref.trim())return '请填写有效读数和记录编号'
 src.alt=+d.x;src.altRef=d.ref.trim();src.refKey=cur.ref;src.comparable=d.compare===compare[0];src.resolved=d.keep.startsWith('核对')?goal(m):'';
 log(rid,`${cur.name} · ${src.altRef} ${d.x} ${cur.u} · ${d.keep} ${d.why}`)
 })
}
function showEvidence(title,data){
 V.modal(title,`<div class="lib-dialog"><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${e(JSON.stringify(data,null,2))}</pre></div>`,()=>{})
}
function reviewRuns(rid,m,src,row){
 if(!row.run||row.external)return
 const state=S(),before=copy(row),rule=copy(ruleOf(m)),options=row.candidates.filter(item=>item.run)
 const labelFor=item=>[item.run.rev,item.id,actual(item),item.status].join(' · ')
 form('复核运行 · '+row.name,note('原采信 '+row.run.id+' · '+actual(row)+' · '+goal(m))+
  label('候选运行',`<select name="candidate">${options.map(item=>option(item.id,labelFor(item))).join('')}</select>`)+
  '<div data-compare></div>'+label('决定','<select name="decision"><option value="keep">保留原证据</option><option value="replace">改用候选</option></select>')+
  label('复核理由',inp('reason','','text','required'))+note('仅相同工况和输入可替换。替换后引用这一工况的指标将重新判定，固定报告保持不变。'),'确认复核',d=>{
   const latest=evalMetric(m).rows.find(r=>r.src===src)
   if(state!==S()||!latest||!same(before,copy(latest))||!same(rule,copy(ruleOf(m))))return '输入、运行或判据已改变，请重新核对'
   const item=latest.candidates.find(c=>c.run&&c.id===d.candidate)
   if(!item?.comparable||latest.external)return '输入不可比，仅能并列查看'
   if(!d.reason.trim())return '请填写复核理由'
   const replace=d.decision==='replace',n=node(src.key),c=conditions(n).find(x=>x.id===latest.caseId)
   const target=c.id===conditions(n)[0].id?n:c
   const [used,other]=replace?[item,latest]:[latest,item]
   const decision={at:new Date().toISOString(),rule,goal:goal(m),binding:src.id,caseId:c.id,
    accepted:used.run.id,candidate:other.run.id,previous:latest.run.id,reason:d.reason.trim(),replace}
   ;(src.reviews??=[]).push(decision)
   if(replace){
    latest.run.accepted=false;item.run.accepted=true
    target.vtRun=item.run.id;target.value=item.run.value
    if(n.cases?.length)c.value=item.run.value
    ;(item.run.history??=[]).push(copy(decision))
   }
   log(rid,row.name+' · '+(replace?'改用':'保留')+used.run.id+' · '+decision.reason)
  },f=>{
   const update=()=>{
    const candidate=options.find(item=>item.id===f.elements.candidate.value)
    const fprint=v=>e(JSON.stringify(v??'未附输入',null,2))
    const details=(title,r)=>`<details><summary>${title}</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${fprint(r.input)}</pre></details>`
    $(f,'[data-compare]').innerHTML=note(candidate?.comparable?'输入和工况一致。':'输入有差异或证据不足，仅并列查看。')+
     details('原采信输入',row.run)+details('候选输入',candidate.run)
    $(f,'[type=submit]').disabled=!candidate?.comparable
   }
   f.elements.candidate.onchange=update;update()
  })
}
V.req=(el,requested)=>{
 const ns=S().nodes.filter(n=>n.type==='req'),rid=ns.some(n=>n.id===requested)?requested:ns[0]?.id;
 if(!ns.length){el.innerHTML=wrap('target','工程需求','VibeFlow',btn('start','新建需求','plus','primary'),note('还没有需求。建立第一条需求后，可增加定量指标并绑定验证来源。'));on(el,()=>newRequirement());return}
 const n=node(rid),r=reqData(rid);
 const desc=()=>`<div class="lib-box"><div class="lib-between"><h2>${e(n.name)+' · '+e(objectLabel(node(n.parent)))}</h2>${btn('desc','编辑描述','pencil','lib-link')}</div><p style="margin-top:7px">${e(r.desc||'尚未填写描述')}</p></div>`;
 el.innerHTML=wrap('target','工程需求','VibeFlow / 指标与验证',btn('addRule','增加指标','plus')+btn('newReq','新建需求','plus','primary'),`<div class="lib-tabs">${ns.map(t=>btn('choose',objectLabel(t),'','lib-chip',`data-id="${e(t.id)}" aria-pressed="${t.id===rid}"`)).join('')}</div>${desc()}${r.list.map(x=>metricCard(rid,x)).join('')||note('仅有需求描述。添加定量指标并绑定来源后可判定。')}<div class="lib-box"><div class="lib-between"><h3>判定与变更记录</h3>${btn('report','工程资料','file-text','lib-link')}</div>${history(rid)}</div>`);
 const resolve=b=>{const m=r.list.find(x=>x.id===b.closest('[data-mid]')?.dataset.mid);return [m,m?.sources.find(x=>x.id===b.closest('[data-sid]')?.dataset.sid)]};
 const unlink=(m,src)=>form('解除此处引用',note('原始证据及其他指标保留。此操作只解除「'+current(src).name+'」在该指标上的引用。'),'解除绑定',()=>{m.sources=m.sources.filter(x=>x!==src);log(rid,'解除 '+current(src).name+' 的绑定')});
 el.onchange=ev=>{if(!ev.target.hasAttribute('data-role-key'))return;const [m,src]=resolve(ev.target);if(ev.target.value==='未绑定'){ev.target.value=src.role;unlink(m,src);return}src.role=ev.target.value;log(rid,`${current(src).name} 改为${src.role} · ${evalMetric(m).status}`);refresh()};
 on(el,(k,b)=>{
 const [m,src]=resolve(b);
 if(k==='choose')V.open('req',b.dataset.id);
 if(k==='report'){
  const related=rid==='req1'&&node('doc1')||asDoc().find(d=>d.parent===n.parent)
  if(related)V.open('docs',related.id);else newDoc(n.parent)
 }
 if(k==='massLedger'&&src?.kind==='CAD')return V.showMassLedger(src.key)
 if(k==='source'){
  if(src.kind==='CAD')return V.open('cad',src.key)
  const n=node(src.key),cid=caseKey(n,src.caseId)
  if(!n||!conditions(n).some(c=>c.id===cid))return V.toast('原工况已失效')
  ;(S().activeCase??={})[src.key]=cid
  return V.open('cae',src.key)
 }
 if(k==='review'||k==='evidence'){
  const row=evalMetric(m).rows.find(row=>row.src===src)
  return k==='review'?reviewRuns(rid,m,src,row):showEvidence('判定依据 · '+row.name,{rule:ruleOf(m),reading:row})
 }
 if(k==='contrast')contrast(rid,m,src);
 if(k==='addRule'||k==='editRule')editRule(rid,m);
 if(k==='bind')bind(rid,m);
 if(k==='unlink')unlink(m,src);
 if(k==='newReq')newRequirement(n.parent)
 if(k==='desc')form('编辑工程需求',label('名称',inp('name',n.name,'text','required'))+
  label('工程描述',`<textarea name="desc" maxlength="1400">${e(r.desc)}</textarea>`),'保存',d=>{
   if(!d.name.trim())return '请填写名称'
   n.name=d.name.trim();n.desc=r.desc=d.desc.trim();log(rid,'修改需求描述')
  })

 })
};


const asDoc=()=>S().nodes.filter(n=>n.type==='doc');
function reportRevision(parent){
 const modelNode=node(ownerOf(parent||'engine'))
 if(modelNode?.id==='engine'&&V.isExample())return node('block')?S().rev:node('cap')?.rev||modelNode.rev
 return modelNode?.rev||'未指定'
}
// 归档以正文实际引用的对象为边界。同一次运行即使被多个指标引用也只保留一份。
const references=d=>Files.resolveReferences(d,key=>({doc:L().docs?.[key],name:node(key)?.name}))
function evidenceSet(d){
 return {template:'requirement-v1',system:V.sys?.()||S().systemKey,name:node('engine')?.name,
  document:{version:d.version,parent:d.parent,design:reportRevision(d.parent),owner:objectLabel(node(d.parent))},
  requirements:[],readings:[],runs:[],attachments:references(d),origin:d.origin}
}
function capture(set,row,metric){
 const {run,candidates=[],...data}=row
 function index(r){
  if(!r)return
  const found=set.runs.findIndex(x=>x.id===r.id&&x.node===r.node&&x.caseId===r.caseId&&x.rev===r.rev&&
   x.ticket_id===r.ticket_id&&x.extraction_id===r.extraction_id&&same(x.scope,r.scope)&&same(x.frequencies_hz,r.frequencies_hz)&&
   same(x.outputs_sha256,r.outputs_sha256)&&same(x.stress,r.stress)&&x.max_displacement===r.max_displacement)
  if(r.stress){
   // 同份 FRD 可同时提供位移和应力。选择的量与单位只属于各条读数。
   const {field,value,unit,quantity,...shared}=r
   return found<0?set.runs.push(shared)-1:found
  }
  if(r.modeIndex!==undefined){
   // 一次运行只存一张原始频率表。各读数用自己的阶次，避免首个引用的值代表所有阶。
   const {modeIndex,value,quantity,...shared}=r
   if(found<0)return set.runs.push({...shared,selectedModes:[modeIndex]})-1
   const modes=set.runs[found].selectedModes
   if(!modes.includes(modeIndex))modes.push(modeIndex)
   return found
  }
  return found<0?set.runs.push(r)-1:found
 }
 const item={...data,metric,runIndex:index(run),
  candidates:candidates.map(({run,...rest})=>({...rest,runIndex:index(run)}))}
 return set.readings.push(item)-1
}
function report(set){
 const lines=['# 工程验证报告','',V.isExample()?'个人开源版 · 交互样例':'个人开源版 · '+node('engine').name,'',
   '设计修订 '+reportRevision()+'。具体分析输入按以下各条记录核对。']
 for(const n of S().nodes.filter(x=>x.type==='req')){
  const d=reqData(n.id),requirement={id:n.id,owner:n.parent,name:n.name,rev:n.rev,desc:d.desc,metrics:[]}
  set.requirements.push(requirement)
  lines.push('','## '+objectLabel(n),'关联对象 · '+objectLabel(node(n.parent)),d.desc)
  if(!d.list.length)lines.push('暂无定量指标，待绑定。')
  for(const m of d.list){
   const z=evalMetric(m),rule=ruleOf(m),entries=z.rows.map(row=>capture(set,row,m.id))
   requirement.metrics.push({rule,status:z.status,entries,changes:m.changes||[]})
   lines.push('','**'+m.name+'**　'+goal(m)+'　·　'+z.status+' · 判据修订 '+rule.revision+(m.scope?' · '+m.scope:''))
   for(const row of z.rows){
    const value=actual(row)+(row.value!=null&&row.u!==m.unit?'（'+row.value+' '+m.unit+'）':'')
    lines.push('- '+[row.src.role,row.name,row.ref,value,row.status,
     row.delta!=null?'余量 '+displayDelta(row.delta)+' '+diffUnit(m):null].filter(Boolean).join(' · '))
    if(row.ledger)lines.push(...massReport(row.ledger))
    for(const a of row.candidates)lines.push('- 对算候选 '+[a.id,a.modeIndex?'第 '+a.modeIndex+' 阶':'',actual(a),a.status,a.conflict?'待复核':''].filter(Boolean).join(' · '))
   }
  }
 }
 lines.push('','## 本报告运行索引')
 if(!set.runs.length)lines.push('没有引用正式运行。')
 for(const r of set.runs){
  const values=r.stress?'最大位移 '+r.max_displacement+' mm':r.selectedModes?.map(i=>'第 '+i+' 阶 '+r.frequencies_hz[i-1]+' Hz').join('、')
  lines.push('- '+[r.id,node(r.node)?.name||r.node,r.rev,r.vtSnap,r.caseId||r.input?.caseId,r.solver||'未附求解器',
   r.mesh||r.scope?.source_sha256||'未附网格',values??r.value??'未附读数',r.accepted?'已采信':'候选记录',r.reason].filter(Boolean).join(' · '))
  if(r.stress)lines.push('- 全模型节点 Mises 峰值 '+r.stress.max_mises+' MPa · 原节点 '+r.stress.node_id+
    ' · 相邻单元 '+r.stress.element_ids.join('、')+' · 由 CalculiX 外推至节点并平均的六个分量计算，非积分点峰值 · FRD '+r.stress.frd_sha256)
  if(r.scope)lines.push('- '+[r.scope.object_id,r.scope.model_id,r.scope.input_sha256,r.ticket_id,r.request_id,r.extraction_id].filter(Boolean).join(' · '))
 }
 if(set.runs.some(r=>r.selectedModes))lines.push('已列频率按求解器原始阶次读取。未区分刚体与弹性模态，未做振型配对。')
 lines.push('','## 使用说明',(V.isExample()?'此报告采用演示数据。':'')+'请核对几何、输入、单位、工况、求解器和实际结果文件。')
 return lines.join('\n')
}
function docData(k){
 const l=L();l.docs||={};
 if(!l.docs[k])l.docs[k]={kind:'md',body:k==='doc1'?'{{验证报告}}':'# '+(node(k)?.name||'设计说明')+'\n\n',version:1,changes:[],parent:node(k)?.parent||'engine'};
 return l.docs[k]
}
function resolveDoc(d,set){
 if(d.locked||d.kind!=='md')return d.body||''
 set??=evidenceSet(d)
 const modal=node('modal')||node('capModal'),rid=node('modal')?'req1':'capModalReq',m=node(rid)&&reqData(rid).list[0]
 let full
 return d.body.replace(/\{\{(验证报告|一阶频率|当前设计|频率门限|分析结果:([A-Za-z0-9_-]+)(?:#([A-Za-z0-9_-]+)(?:#([^{}]*))?)?)\}\}/g,(_,key,analysisId,cid,mode)=>{
  if(key==='验证报告')return full??=report(set)
  if(key==='当前设计')return set.document.design
  if(key==='频率门限'){
   if(m?.unit!=='Hz')return '暂无适用判据'
   set.document.frequencyRule=ruleOf(m)
   return m.lo+' Hz'
  }
  const n=key==='一阶频率'?modal:node(analysisId)
  if(!n||analysisId&&!analyzable(n,d.parent))return '分析引用失效，请核对关联对象'
  const c=conditions(n).find(c=>c.id===caseKey(n,cid))
  if(!c||c.historic&&n.rev!==c.rev)return '原工况已失效，暂无正式读数'
  const src={kind:c.historic?'示例工况':'CAE',caseId:c.id,key:n.id}
  if(mode==='mises'&&n.kind==='静力分析'&&!c.historic)src.field='mises'
  else if(mode!==undefined){
   if(c.historic||!/^([1-9]|1\d|2[0-4])$/.test(mode))return '原始阶次无效，暂无正式读数'
   src.modeIndex=Number(mode)
  }
  const row=current(src)
  capture(set,{...row,src})
  if(key==='一阶频率')return actual(row)
  return [objectLabel(n),c.name,n.rev,row.field==='mises'?'全模型节点 Mises 峰值':row.modeIndex?'原始第 '+row.modeIndex+' 阶':'',c.historic?'历史示例':row.run?.id,actual(row),row.x==null?row.pending:''].filter(Boolean).join(' · ')
 })
}
function snapshotDoc(n,d){
 const evidence=evidenceSet(d)
 evidence.document.id=n.id;evidence.document.name=n.name
 const body=resolveDoc(d,evidence)
 return copy({body,evidence})
}
V.requirementSnapshot=key=>{
 const n=node(key),d=n?.type==='doc'&&docData(key)
 if(d?.kind==='md')return d.locked?copy({body:d.body,evidence:d.evidence}):snapshotDoc(n,d)
}

function markup(md){
 const lines=md.split(/\r?\n/),out=[];
 const fmt=raw=>e(raw).replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>');
 const split=line=>line.trim().slice(1,-1).split('|').map(cell=>fmt(cell.trim()));
 const isRow=v=>v?.trim().startsWith('|')&&v.trim().endsWith('|');
 for(let i=0;i<lines.length;i++){
  const raw=lines[i];
  if(isRow(raw)&&isRow(lines[i+1])&&split(lines[i+1]).every(cell=>/^:?-{3,}:?$/.test(cell))){
   const header=split(raw),rows=[];i++;
   while(isRow(lines[i+1]))rows.push(split(lines[++i]));
   out.push(`<div class="lib-tablewrap"><table class="lib-grid"><thead><tr>${header.map(cell=>`<th>${cell}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(cell=>`<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);continue
  }
  const q=fmt(raw);
  if(q.startsWith('# '))out.push('<h2>'+q.slice(2)+'</h2>');
  else if(q.startsWith('## '))out.push('<h3>'+q.slice(3)+'</h3>');
  else if(q.startsWith('- '))out.push('<p class="lib-point">'+q.slice(2)+'</p>');
  else if(q)out.push('<p>'+q+'</p>')
 }
 return out.join('')
}
function fileSource(item){
 if(item.missing)throw Error('引用的附件修订已失效。')
 if(item.kind==='attachment')return item
 const found=Files.atVersion(L().docs?.[item.id],item.version)
 if(!found||found.kind!=='external'||found.hash!==item.hash)throw Error('原外部引用已失效。')
 return found
}
const fileInfo=item=>[item.filename,'D'+item.version,item.bytes+' 字节','SHA-256 '+item.hash].join(' · ')
function fileList(refs,locked){
 if(!refs.length)return ''
 return '<h3>引用附件</h3>'+refs.map((item,index)=>{
  const action=(key,text)=>btn(key,text,'','lib-link','data-index="'+index+'"')
  const source=item.missing?'修订缺失':locked?'固定副本':item.follow?'跟随最新修订':'固定修订'
  return '<div class="lib-box" data-attachment="'+index+'">'+
   '<div class="lib-small">'+e(source+' · '+(item.missing?item.filename:fileInfo(item)))+'</div>'+
   '<div class="lib-row">'+(item.missing?'':action('previewFile',item.page?'查看第 '+item.page+' 页':'查看原件')+action('downloadFile','下载原件'))+
   (!locked&&!item.origin?action('unlinkFile','解除引用'):'')+'</div></div>'
 }).join('')
}
function fileView(entry,content,page=1){
 if(entry.attachmentKind==='md')return {html:'<div class="lib-mark">'+markup(content.text)+'</div>'}
 if(entry.attachmentKind==='csv')return {html:csvBody(content.text)}
 const pdf=entry.attachmentKind==='pdf'
 const url=URL.createObjectURL(new Blob([content.data],{type:pdf?'application/pdf':entry.mime}))
 const html=pdf?'<iframe class="lib-pdf" title="PDF 预览" src="'+e(url)+'#page='+(Number.isInteger(page)&&page>0?page:1)+'"></iframe>':
  '<img class="lib-preview" alt="'+e(entry.filename)+'" src="'+e(url)+'">'
 return {html,release:()=>URL.revokeObjectURL(url)}
}
function releaseWith(el,release){
 if(!release)return
 const dispose=el._dispose
 el._dispose=()=>{dispose?.();release()}
}
function fileHistory(d,n){
 return (d.versions||[]).map((record,i)=>
  '<div class="lib-box"><b>历史修订 D'+e(record.version)+'</b><p>'+e(fileInfo(record))+'</p>'+
  btn('previewVersion','查看此版','','lib-link','data-version="'+i+'"')+btn('downloadVersion','下载此版','','lib-link','data-version="'+i+'"')+
  (record.kind==='external'?btn('relocateVersion','重新定位此版','','lib-link','data-version="'+i+'"'):'')+'</div>').join('')
}
function asAttachment(d,n){
 const title=d.kind==='external'?'外部引用':'工程副本'
 return '<div class="lib-small lib-topgap">'+e(title+' · '+fileInfo(Files.metadata(d,n.name)))+'</div>'+
  (d.locatedName?note('本次定位文件 · '+d.locatedName):'')+
  '<div data-original aria-live="polite">正在核验原件…</div>'+fileHistory(d,n)
}
function appendRevision(n,d,changes){
 d.changes.unshift({v:d.version,body:d.body,attachments:copy(d.attachments||[]),at:new Date().toISOString()})
 d.version++
 Object.assign(d,changes)
 n.rev='D'+d.version
 log('docs','保存 '+n.name+' '+n.rev)
}
function attachFile(n,d){
 const rows=asDoc().filter(x=>Files.isFile(L().docs[x.id]))
 if(!rows.length)return V.toast('请先导入附件或建立外部引用。')
 const files=new Map(rows.map(x=>[x.id,[docData(x.id),...(docData(x.id).versions||[])].map(f=>Files.metadata(f,x.name))]))
 const choices=rows.map(x=>option(x.id,objectLabel(x)+' · D'+docData(x.id).version+' · '+docData(x.id).hash.slice(0,12))).join('')
 form('关联附件',label('文件','<select name="file">'+choices+'</select>')+
  label('修订方式','<select name="policy"></select>')+
  note('保存新的文档修订。锁定报告时会核对并固定所选原件。'),'确认关联',q=>{
   const versions=files.get(q.file),follow=q.policy==='follow'
   const chosen=follow||q.policy==='current'?versions?.[0]:versions?.slice(1).find(f=>'D'+f.version===q.policy)
   const file=chosen&&Files.atVersion(L().docs?.[q.file],follow||q.policy==='current'?null:chosen.version)
   if(!Files.isFile(file)||!node(q.file)||file.hash!==chosen.hash||file.version!==chosen.version)return '文件已变化，请重新选择'
   const refs=d.attachments||[]
   if(refs.some(x=>x.id===q.file&&(x.follow||follow||x.version===chosen.version)))return '此文档已引用该文件或正在跟随其修订'
   appendRevision(n,d,{attachments:[...refs,Files.reference(file,q.file,node(q.file).name,follow)]})
  },f=>{
   const select=f.elements.file
   const draw=()=>{
    const [latest,...older]=files.get(select.value)
    f.elements.policy.innerHTML=option('current','固定当前修订 D'+latest.version)+option('follow','跟随最新修订')+
      older.map(file=>option('D'+file.version,'固定历史修订 D'+file.version+' · '+file.filename+' · '+file.hash.slice(0,12))).join('')
   }
   select.onchange=draw
   draw()
  })
}
function download(text,mime,name){
 const a=document.createElement('a'),url=URL.createObjectURL(new Blob([text],{type:mime}));a.download=name.replace(/[<>:"/\\|?*]/g,'-');a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
}
const attachmentIndex=refs=>refs.length?'\n\n## 引用附件\n'+refs.map(item=>'- '+fileInfo(item)).join('\n'):''
async function exportDoc(n,d,type,active){
 const name=n.name+'-D'+d.version,refs=references(d),workspace=V.session.workspace
 const text=resolveDoc(d)+(d.locked?'':attachmentIndex(refs))
 if(type==='csv')return download('\uFEFF'+text,'text/csv;charset=utf-8',n.name)
 for(const ref of refs){
  await Files.readAttachment(workspace,fileSource(ref))
  if(!active())return
 }
 const deliver=async(data,mime)=>{
  const bytes=typeof data==='string'?new TextEncoder().encode(data):data
  const hash=await fingerprint(bytes)
  if(!active())return
  download(data,mime,name+'.'+type)
  ;(L().exports??=[]).push({id:n.id,version:d.version,template:d.evidence?.template||'requirement-v1',
   format:type,at:new Date().toISOString(),hash,attachments:refs.map(r=>r.hash)})
  log('docs','导出 '+name+' · '+type.toUpperCase())
  save()
 }
 if(type==='md')return deliver(text,'text/markdown;charset=utf-8')
 if(type==='pdf'&&V.session.hasDocumentPdf)return deliver(await exportPdf(workspace,name,text),'application/pdf')
 const html=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>${e(n.name)}</title><style>body{max-width:810px;margin:3em auto;padding:0 24px;font:15px/1.75 system-ui,sans-serif;color:#213750;overflow-wrap:anywhere}h2{font-size:26px}h3{margin-top:24px}table{border-collapse:collapse;max-width:100%}th,td{border:1px solid #d1d9e6;padding:6px 12px;overflow-wrap:anywhere}th{background:#f6f8fa}p{margin:5px 0;white-space:pre-wrap}small{color:#58718b}h2,h3{break-after:avoid}p{break-inside:avoid}@page{size:A4;margin:20mm}</style><small>Vibe Engineering　·　${e(name)}　·　${d.locked?'固定版本':'当前内容副本'}</small>${markup(text)}</html>`;
 if(type==='html')return deliver(html,'text/html;charset=utf-8');
 const frame=document.createElement('iframe');frame.style.cssText='width:1px;height:1px;position:fixed;left:-20px;top:0;border:0';frame.onload=()=>{const w=frame.contentWindow;w.focus();w.print();setTimeout(()=>frame.remove(),45000)};frame.srcdoc=html;document.body.append(frame)
}
function addDoc(name,data){
 const key=id('doc')
 S().nodes.push({id:key,name,parent:data.parent||'engine',rev:'D1',type:'doc'})
 if(Files.isFile(data))(L().docs??={})[key]=Object.assign(data,{body:'',changes:[]})
 else Object.assign(docData(key),data)
 log('docs','新增 '+name)
 return key
}
function newDoc(parent=ownerOf(),name='',initial){
 const title=initial!=null?'从当前内容创建副本':'新建 Markdown 文档'
 form(title,label('文档名称',inp('name',name,'text','required'))+ownerSelect(parent,true),'创建并编辑',d=>{
  if(!d.name.trim())return '请填写名称'
  if(!node(d.parent))return '关联对象已改变，请重新选择'
  const key=addDoc(d.name.trim(),{body:initial??'# '+d.name.trim()+'\n\n',editing:true,parent:d.parent})
  return ()=>V.open('docs',key)
 })
}
V.newDocument=newDoc
function csvBody(src){
 const rows=[],row=[];let part='',q=false;
 for(let i=0;i<=src.length&&rows.length<50;i++){
 const ch=src[i];
 if(ch==='"'){if(q&&src[i+1]==='"'){i++;part+='"'}else q=!q}
 else if(ch===undefined||(!q&&(ch===','||ch==='\n'))){row.push(part.trim());part='';if(ch!==','){rows.push(row.splice(0,18));row.length=0}}
 else part+=ch
 }
 return `<div class="lib-tablewrap"><table class="lib-grid">${rows.map((r,i)=>'<tr>'+r.map(c=>i?'<td>'+e(c)+'</td>':'<th>'+e(c)+'</th>').join('')+'</tr>').join('')}</table></div>${note('只读预览，最多 50 行、18 列。不执行公式。')}`
}
function sourceLabel(item){
 return (item.page?'第 '+item.page+' 页 · ':'')+'第 '+item.line+' 行 · 第 '+item.column+' 列'
}
function excerpt(origin){
 if(!origin?.text)return ''
 return '<details open><summary>取值原文 · '+e(sourceLabel(origin))+'</summary>'+
  '<pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+e(origin.text)+'</pre>'+
  (origin.reason?note('复核记录 · '+origin.reason):'')+'</details>'
}
async function extractCandidates(n,d,txt,active){
 const workspace=V.session.workspace
 let pages
 if(Files.isFile(d)){
  const content=await Files.readAttachment(workspace,d)
  if(!active())return
  pages=d.attachmentKind==='pdf'?await pdfPages(workspace,d):[{text:content.text}]
 }else pages=[{text:txt}]
 if(!active())return
 const hits=valueCandidates(pages)
 if(!hits.length)throw Error('未找到可定位的带单位文本。扫描件或图片需先提供可读的文字版本。')
 const describe=row=>[sourceLabel(row),row.name,row.value+' '+row.unit,row.conflict?'数值或单位冲突':row.units?'单位不同':''].filter(Boolean).join(' · ')
 const choices=hits.map((row,i)=>option(String(i),describe(row))).join('')
 const title=d.attachmentKind==='pdf'?'PDF 取值候选':'提取指标与参数'
 form(title,label('候选类型','<select name="target">'+opts(['需求','材料','参数'],d.attachmentKind==='pdf'?'材料':'需求')+'</select>')+
  ownerSelect(d.parent,true)+label('来源原文','<select name="idx" required><option value="">请明确选择一条读数</option>'+choices+'</select>')+
  '<div data-fragment></div>'+label('核对理由',inp('reason'))+
  note('只保存所选原文及待核对条目。不会执行附件中的指令、设置材料或派发计算。'),'保存待复核项',q=>{
   const hit=hits[Number(q.idx)]
   if(!active()||!node(q.parent))return '来源或关联对象已变化，请重新核对'
   if(!q.idx||!hit)return '请选择要保留的原文'
   if(hit.conflict&&!q.reason.trim())return '请说明如何处理冲突和选择此读数的依据'
   const origin={id:n.id,filename:d.filename||n.name,version:d.version,hash:d.hash,owner:q.parent,...hit,reason:q.reason.trim()}
   const label='待核对'+q.target+' · '+n.name
   const summary=n.name+' D'+d.version+' · '+sourceLabel(hit)+' · '+hit.value+' '+hit.unit
   log('docs','保存取值候选 · '+summary)
   if(q.target==='需求'){
    const key=id('req')
    S().nodes.push({id:key,name:label,type:'req',parent:q.parent,rev:'V1',desc:summary,origin})
    reqData(key)
    return ()=>V.open('req',key)
   }
   const key=addDoc(label,{parent:q.parent,origin,body:'# '+label+'\n\n来源 '+summary+'\n\n请核对原文、单位和适用范围。尚未应用到工程。'})
   return ()=>V.open('docs',key)
  },f=>{
   f.elements.idx.onchange=()=>{
    const row=f.elements.idx.value!==''&&hits[Number(f.elements.idx.value)]
    f.elements.reason.required=!!row?.conflict
    $(f,'[data-fragment]').innerHTML=!row?'':excerpt(row)+(row.conflict||row.units?
     note(row.conflict?'同名属性存在数值或单位冲突，请逐项对照并填写理由。':'单位不同，换算后读数一致。',row.conflict?'warn':'info')+
      hits.filter(x=>x.name===row.name&&x!==row).map(x=>'<div class="lib-small">'+e(describe(x))+'</div>').join(''):'')
   }
  },620)
}
V.docs=(el,requested)=>{
 const docs=asDoc(),n=docs.find(n=>n.id===requested)||docs[0],d=n&&docData(n.id)
 const state=S(),session=V.session,workspace=session?.workspace,version=d?.version
 const active=()=>S()===state&&session===V.session&&el.isConnected!==false&&
  (!n||node(n.id)===n&&docData(n.id)===d&&d.version===version)
 const perform=async action=>{
  if(!active())return
  try{await action()}catch(error){if(active())V.toast(error.message)}
 }
 const md=d?.kind==='md',edit=md&&d.editing&&!d.locked,fileDoc=Files.isFile(d)
 const preview=md&&!edit&&!d.locked?snapshotDoc(n,d):null,txt=d?(preview?.body??resolveDoc(d)):''
 const refs=md&&!edit?references(d):[]
 const top=btn('import','导入文件','upload')+btn('link','外部引用','link')+btn('new','新建文档','plus')+btn('newReport','生成报告','file-text','primary')
 const input='<input type="file" hidden accept="'+Files.accept+'" data-import>'
 if(!n)el.innerHTML=wrap('folder','工程资料','VibeFlow',top,input+note('还没有工程资料。可导入本地副本或新建 Markdown 文档。'))
 else{
  const rows=docs.map(x=>{
   const r=docData(x.id)
   const type=r.locked?'固定报告':r.kind==='external'?'外部引用':r.imported||Files.isFile(r)?'工程副本':r.body.includes('{{')?'动态引用':'工程文档'
   return {id:x.id,label:objectLabel(x),icon:r.locked?'lock':r.attachmentKind==='image'||r.kind==='image'?'image':r.kind==='csv'?'table':'file-text',
     sub:'D'+r.version+' · '+type+(r.draft!=null?' · 草稿':'')}
  })
  const content=fileDoc?asAttachment(d,n):edit?
   '<div class="lib-row lib-topgap">'+btn('token','当前设计','','lib-chip')+
   (V.isExample()?btn('token','一阶频率','','lib-chip')+btn('token','频率门限','','lib-chip'):btn('reference','分析结果','','lib-chip'))+
   btn('token','验证报告','','lib-chip')+'</div><textarea class="lib-editor" aria-label="Markdown 正文" maxlength="100000">'+e(d.draft??d.body)+
   '</textarea><div class="lib-small">插入动态引用后可跟随当前输入。草稿保存在本地，保存修订后更新正文。</div>':
   md?'<div class="lib-mark">'+markup(txt)+'</div>'+excerpt(d.origin)+fileList(refs,d.locked):
   d.kind==='csv'?csvBody(txt):d.kind==='image'&&/^data:image\/(png|jpeg);base64,/.test(txt)?
    '<img alt="'+e(n.name)+'" class="lib-preview" src="'+e(txt)+'">':
    d.kind==='pdf'&&txt.startsWith('data:application/pdf;base64,')?'<iframe class="lib-pdf" title="PDF 预览" src="'+e(txt)+'"></iframe>':'缺少内容'
  const tools=fileDoc?(d.kind==='external'?btn('relink','重新定位','link','primary')+
    (Files.located(d)?btn('disconnect','断开外链')+btn('collect','收存副本'):''):btn('orig','下载原件','download'))+btn('replace','导入新修订'):
   edit?btn('discard','放弃')+btn('save','保存修订','save','primary'):
   md?(d.locked?btn('copy','创建可编辑副本','copy'):btn('edit',d.draft!=null?'继续草稿':'编辑','pencil')+
    btn('attach','关联附件','link')+btn('lock','锁定报告','lock'))+btn('export','导出','download','primary'):
    btn('register','登记原件')+btn('orig','下载副本','download')
  const extract=md&&!d.locked&&!edit||d.kind==='attachment'&&(['md','csv'].includes(d.attachmentKind)||d.attachmentKind==='pdf'&&session?.hasDocumentPdf)
  const footer=(extract?btn('extract','提取指标与参数','sparkles','lib-link'):'')+
   (d.locked&&d.evidence?btn('evidence','查看固定证据','lock','lib-link'):'')+
   (d.changes?.length?btn('history','文档历史','history','lib-link'):'')+
   '<span class="lib-spacer"></span>'+btn('req','工程需求','target','lib-link')+
   (!d.locked&&n.id==='doc1'?btn('cae','查看当前分析','arrow-up-right','lib-link'):'')
  const status=d.locked?'固定报告 · 只读':edit?'Markdown 草稿':d.kind==='external'?'外部引用 · 只读':d.imported||fileDoc?'工程副本':
    d.body.includes('{{')?'动态引用':'工程文档'
  const owner=d.locked&&d.evidence?.document?.owner||objectLabel(node(d.parent))
  el.innerHTML=wrap('files','工程资料','VibeFlow / 文档与报告',top,input+'<div class="lib-panes">'+pick(rows,n.id)+
    '<article class="lib-paper"><div class="lib-work"><div><h2>'+e(n.name)+'</h2><div class="lib-small">D'+e(d.version)+' · '+
    status+' · '+e(owner)+'</div></div><div class="lib-row">'+tools+'</div></div>'+
    (d.locked?note('锁定于 '+d.at+'。原设计 '+d.design+'，当时记录 '+(d.ref||'未附')+'。','info'):'')+
    content+'<div class="lib-footer">'+footer+'</div></article></div>')
  $(el,'[data-lib-pick]').onchange=ev=>V.open('docs',ev.target.value)
  if(edit)$(el,'textarea').oninput=ev=>{d.draft=ev.target.value;save()}
  if(fileDoc)perform(async()=>{
   const target=$(el,'[data-original]')
   try{
    const value=await Files.readAttachment(workspace,d)
    if(!active())return
    const view=fileView(d,value)
    releaseWith(el,view.release)
    target.innerHTML=note('已核验原件。'+(d.kind==='external'?'重新打开工程后须再次定位文件。':''),'info')+view.html
   }catch(error){if(active())target.innerHTML=note(error.message,'warn')}
  })
 }
 const file=$(el,'[data-import]')
 file.onchange=()=>perform(async()=>{
  const chosen=file.files[0],mode=file.dataset.mode
  if(!chosen)return
  if(mode==='relink'||mode==='relocateVersion'){
   const entry=mode==='relink'?d:d.versions[Number(file.dataset.version)]
   try{await Files.relocate(entry,chosen,n.name)}
   catch(error){if(active()){refresh();V.toast(error.message)}return}
   if(active()){log('docs','重新定位 · '+n.name+' D'+entry.version);refresh()}
   return
  }
  const replacing=mode==='replace',external=mode==='link'||replacing&&d.kind==='external'
  const entry=await Files.importAttachment(workspace,chosen,external,replacing?version+1:1)
  if(!active())return
  if(replacing){
   Files.replaceAttachment(d,n.name,entry)
   n.rev='D'+d.version
   log('docs','附件换版 · '+n.name+' '+n.rev)
   return refresh()
  }
  entry.parent=d?.parent||ownerOf()
  V.open('docs',addDoc(chosen.name,entry))
 })
 async function original(entry,item,downloadOnly){
  const content=await Files.readAttachment(workspace,entry)
  if(!active())return
  if(downloadOnly)return download(content.data,item.mime,item.filename)
  const view=fileView(item,content,item.page)
  V.modal('附件原件 · D'+item.version,note(fileInfo(item))+view.html,()=>{},840)
  if(view.release){
   const dialog=document.querySelector('#vedlg')
   dialog.addEventListener('close',view.release,{once:true})
  }
 }
 on(el,(k,b)=>{
  if(k==='new')return newDoc(d?.parent)
  if(k==='newReport')return V.open('docs',addDoc('工程验证报告'+(docs.length?' '+(docs.length+1):''),{body:'{{验证报告}}',parent:'engine'}))
  if(['import','link','relink','replace','relocateVersion'].includes(k)){
   file.dataset.mode=k;file.dataset.version=b.dataset.version||''
   file.value='';file.click();return
  }
  if(!n)return
  if(k==='select')return V.open('docs',b.dataset.id)
  if(k==='copy')return newDoc(d.parent,n.name+' · 副本',txt)
  if(k==='evidence'&&d.locked&&d.evidence)return showEvidence('固定报告 · 证据快照',d.evidence)
  if(k==='attach'&&md&&!edit&&!d.locked)return attachFile(n,d)
  if(k==='disconnect'&&d.kind==='external')return form('断开此处外链',note('只释放此修订在当前会话的读取权限。原文件、引用记录和已固定副本保留。'),'断开外链',()=>{
   Files.disconnect(d);log('docs','断开外链 · '+n.name)
  })
  if(k==='collect'&&d.kind==='external')return perform(async()=>{
   const {data}=await Files.readAttachment(workspace,d)
   if(!active())return
   const entry=await Files.importAttachment(workspace,new File([data],d.filename||n.name))
   if(!active())return
   entry.parent=d.parent
   V.open('docs',addDoc(n.name+' · 工程副本',entry))
  })
  if(k==='register'&&d.imported&&!md)return perform(async()=>{
   const bytes=d.kind==='csv'?new TextEncoder().encode(txt):Uint8Array.from(atob(txt.split(',')[1]),x=>x.charCodeAt(0))
   if(bytes.length!==d.bytes)throw Error('旧附件与原始字节数不符，请重新导入原件。')
   const entry=await Files.importAttachment(workspace,new File([bytes],n.name),false,d.version)
   if(!active())return
   Object.assign(d,entry,{body:''})
   log('docs','登记工程副本 · '+n.name)
   refresh()
  })
  if(k==='previewVersion'||k==='downloadVersion')return perform(()=>{
   const entry=d.versions[Number(b.dataset.version)]
   return original(entry,entry,k==='downloadVersion')
  })
  if(k==='previewFile'||k==='downloadFile')return perform(()=>{
   const item=refs[Number(b.dataset.index)]
   return original(fileSource(item),item,k==='downloadFile')
  })
  if(k==='unlinkFile'&&!d.locked){
   const index=Number(b.dataset.index),item=refs[index]
   return form('解除附件引用',note('仅解除当前文档对“'+item.filename+'”的引用。源文件、其他文档和已固定报告保留。'),'确认解除',()=>{
    if(!active()||!same(item,references(d)[index]))return '引用已变化，请重新选择'
    appendRevision(n,d,{attachments:d.attachments.filter((_,i)=>i!==index)})
   })
  }
 if(k==='edit'&&md&&!d.locked){d.editing=true;refresh()}
 if(k==='token'||k==='reference'){
  const field=$(el,'textarea')
  const insert=key=>{
   field.setRangeText('{{'+key+'}}',field.selectionStart,field.selectionEnd,'end')
   field.focus();d.draft=field.value;save()
  }
  if(k==='token')return insert(b.textContent.trim())
  const choices=caseChoices(d.parent)
  if(!choices.length)return V.toast('关联对象下没有可引用的分析，请先创建分析')
  form('引用分析结果',label('分析与工况',`<select name="key">${choices.map(x=>option(x.id,x.name+' · '+x.value)).join('')}</select>`)+'<div data-modes></div>','插入引用',q=>{
   const src=selectedSource(d.parent,choices,q)
   if(!src)return '分析或阶次已改变，请重新选择'
   return ()=>insert('分析结果:'+src.key+'#'+src.caseId+(src.field==='mises'?'#mises':src.modeIndex?'#'+src.modeIndex:''))
  },f=>{f.elements.key.onchange=()=>renderModes(f,choices);renderModes(f,choices)})
 }
 if(k==='discard'){d.editing=false;delete d.draft;refresh()}
 if(k==='save'){
 appendRevision(n,d,{body:$(el,'textarea').value,editing:false});delete d.draft;refresh()
 }
 if(k==='req'){
  const owner=ownerOf(d.parent)
  const related=n.id==='doc1'&&node('req1')||S().nodes.find(x=>x.type==='req'&&x.parent===owner)
  if(related)V.open('req',related.id);else newRequirement(owner)
 }
 if(k==='cae'){S().request='result';V.open('cae','modal')}
  if(k==='orig'){
   if(fileDoc)return perform(()=>original(d,Files.metadata(d,n.name),true))
   if(d.kind==='csv')return perform(()=>exportDoc(n,d,'csv',active))
   if(/^data:(application\/pdf|image\/(jpeg|png));base64,/.test(txt)){
    const a=document.createElement('a');a.href=txt;a.download=n.name;a.click()
   }
  }
  if(k==='export'){
   const format=option('md','Markdown · .md')+option('html','自包含 HTML · .html')+
    (session?.hasDocumentPdf?option('pdf','PDF · .pdf'):'')+option('print','系统打印 · 另存为 PDF')
   return form('导出当前文档',label('格式','<select name="format">'+format+'</select>')+
    note('按已显示的正文和引用清单导出。附件将逐份核验，下载件不包含原件。'),'导出',q=>{
     if(preview&&!same(preview,snapshotDoc(n,d)))return '来源已变化，请重新打开预览'
     return ()=>perform(()=>exportDoc(n,d,q.format,active))
    })
  }
  if(k==='lock'&&preview){
   const linked=refs.filter(r=>r.kind==='external').length
   const info=note('锁定正文、判据、原值和所引用的运行记录。仿真场文件仍须在原工作区保留。')+
    (linked?note('确认锁定将把 '+linked+' 份外部引用复制到本机工程，作为此报告的固定附件。','warn'):'')
   const unchanged=()=>active()&&same(preview,snapshotDoc(n,d))
   return form('固定当前报告',label('归档名称',inp('name',n.name+' · '+reportRevision(d.parent)+' · 归档','text','required'))+info,'锁定副本',q=>{
    if(!q.name.trim())return '请填写名称'
    if(!unchanged())return '来源已变化，请重新打开预览'
    return ()=>perform(async()=>{
     const evidence=copy(preview.evidence)
     evidence.attachments=await Files.freezeFiles(workspace,evidence.attachments,fileSource,unchanged)
     if(!unchanged())throw Error('来源已变化，请重新打开预览。')
     const at=evidence.lockedAt=new Date().toISOString()
     const ref=evidence.runs.map(r=>r.id).join('、')
     const body=txt+'\n\n## 固定报告索引\n'+evidence.template+' · '+n.name+' D'+d.version+' · '+at+
      '\n设计 '+evidence.document.design+' · '+evidence.document.owner+'\n运行 '+(ref||'未附')+attachmentIndex(evidence.attachments)
     const key=addDoc(q.name.trim(),{locked:true,body,evidence,design:evidence.document.design,parent:d.parent,at,ref})
     V.open('docs',key)
    })
   })
  }
  if(k==='history')V.modal('文档修订记录','<div class="lib-dialog">'+d.changes.map(x=>
    '<details><summary>D'+e(x.v)+' · '+e(x.at)+'</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+e(x.body)+'</pre>'+
    (x.attachments?.length?note('附件引用 · '+x.attachments.map(a=>a.filename||a.id).join('、')):'')+'</details>').join('')+'</div>',()=>{})
  if(k==='extract'&&!d.locked)return perform(()=>extractCandidates(n,d,txt,active))
 })
}
// 复用 VibeWorks v2.7 的插件与集成目录、图标、状态筛选和右侧详情抽屉。
// 界面中的连接状态属于当前工程，离线样机不启动第三方程序。
const plugCats={all:'全部类别',office:'办公文档',cad:'设计 CAD',cae:'仿真 CAE',team:'协作与数据',tools:'AI 与扩展'}
const builtinPlugins=[
 {id:'gmsh',name:'Gmsh',cat:'cae',color:'#177e9e',desc:'生成有限元网格，检查网格质量与区域。',kind:'网格工具',access:'受控执行',range:'读取所选几何和划分配方，生成单独的网格与质量记录。',stage:'首版 · 内置适配器',use:'查看网格设置',env:'本机 · gmsh.exe',fail:'找不到 gmsh.exe',why:'无法定位网格工具。请选择可用的示例环境。',probe:'识别到网格划分与物理分组接口。未生成网格。',keys:'网格 单元 有限元 mesh 划分'},
 {id:'ccx',name:'CalculiX',cat:'cae',color:'#6351be',desc:'提交结构模态分析，回读频率和振型。',kind:'本机求解器',access:'受控执行',range:'读取已复核输入，仅在本次运行目录写入结果。启动求解需有适用的运行授权。',stage:'首版 · 内置适配器',use:'查看模态分析',env:'本机 · ccx.exe',fail:'找不到 ccx.exe',why:'无法定位求解器。请重新指定可执行文件。',probe:'已识别 ccx.exe 和运行目录。未提交作业。',keys:'有限元 FEA ccx 结构分析 模态 求解器'},
 {id:'solid',name:'SolidCraft',cat:'cad',color:'#2c67be',desc:'修改气缸体参数，发布可追溯的 STEP 几何。',kind:'本机设计软件',access:'受控发布',range:'读取单件模板和草稿。发布前确认改参和质量差异，保留旧版几何。',stage:'首版 · 内置适配器',use:'打开气缸体设计',env:'本机 · 单件模板环境',fail:'缺少模板',why:'未找到原生模板。请重选包含气缸体模板的环境。',probe:'识别到气缸体模板与 STEP 导出能力。未发布设计。',keys:'零件 三维 几何 STEP 参数化'},
 {id:'aba',name:'Abaqus',cat:'cae',color:'#206591',desc:'创建独立对算方案，对比两次运行的结论。',kind:'原厂软件',access:'受控执行',range:'只操作独立工作副本。回传后复核版本和输入，运行与采信另行授权。',stage:'首版增量 · 待实机验证',use:'查看求解方案',env:'本机 · Abaqus/CAE',fail:'许可不可用',why:'未找到可用许可。请核实许可服务并复测。',probe:'示例命令与许可均可用。未启动原厂程序。',keys:'结构 有限元 对算 FEA'},
 {id:'fatigue',name:'疲劳计算',cat:'cae',color:'#195984',desc:'读取应力历程与 S-N 曲线，输出疲劳寿命。',kind:'工程工具',access:'受控执行',range:'按选定应力历程与材料曲线生成新的寿命结果，不修改原运行。',stage:'首版 · 标准插件',use:'添加到画布',env:'本机 · 疲劳工具',fail:'缺少输入定义',why:'工具没有声明应力历程端口，无法建立计算节点。',probe:'输入为历程和材料曲线，输出为寿命。未运行计算。',keys:'损伤 寿命 节点 扩展'},
 {id:'cli',name:'Codex CLI',cat:'tools',color:'#242937',desc:'在助手中查询工程证据，起草变更计划。',kind:'本机 AI',access:'授权调用',range:'使用工作台当前授权的上下文。对话仅用预设响应，无法访问外部服务。',stage:'首版 · 一款 CLI 示例',use:'打开 Agent',env:'本机 · Codex CLI',fail:'未登录',why:'请在客户端完成登录，再测试连接。无需向聊天框提供凭据。',probe:'模拟客户端可用。未向外部服务发送任何内容。',keys:'人工智能 助手 agent'},
 {id:'check',name:'安装孔支承检查',cat:'tools',color:'#4763b7',desc:'检查八孔固定是否缺少支承，定位待复核孔面。',kind:'示例扩展',access:'只读',range:'只读八孔安装模板和已选孔面。检查结果不能代替输入核验。停用扩展后，工作台基础校验仍生效。',stage:'首版 · 开源示例',use:'检查八孔支承',env:'内置 · 八孔安装模板',fail:'模板不兼容',why:'当前模板没有可读的孔面集合。请改选八孔模板。',probe:'模板声明了 F1 至 F8，检查只读取选区。',keys:'社区 skill 诊断 约束'},
 {id:'skill',name:'结构检查 Skill',cat:'tools',color:'#4763b7',desc:'按检查清单核对分析前的单位、选区和约束。',kind:'Skill',access:'只读',range:'仅读取所选分析摘要，提供操作说明。外部调用须另外授权。',stage:'首版 · 方法扩展',use:'查看检查清单',env:'内置 · 结构检查说明',fail:'版本不匹配',why:'该说明适用的模板版本与当前配置不符。',probe:'示例说明可读，仅提供检查步骤。',keys:'说明 技能 结构分析'},
 {id:'mcp',name:'资料检索 MCP',cat:'tools',color:'#242937',desc:'按关键词检索选中的资料，返回原文位置。',kind:'MCP 服务',access:'授权读取',range:'仅允许 search_document 查询用户选定的文档。新增工具需逐项确认。',stage:'首版 · 工具扩展',use:'查看检索能力',env:'本机 · 资料检索服务',fail:'缺少工具授权',why:'所选服务无法提供获准的只读工具。请切换示例环境并复测。',probe:'示例服务声明了 search_document，仅读取指定资料。',keys:'搜索 文档 工具 服务'},
 ...[
 ['excel','Microsoft Excel','office','#13794d','读取工作簿内的指标，核对来源与单位。','本地文件','只读','表格 xlsx'],
 ['word','Microsoft Word','office','#2857b9','将指定记录导出到本机报告模板。','报告模板','新建副本','office docx'],
 ['feishu','飞书','team','#3972d5','将摘要发送至用户选定的项目群。','协作消息','授权发送','团队'],
 ['foam','OpenFOAM','cae','#0c8987','关联流体算例，核对采用的几何版本。','流体环境','只读引用','流体 CFD'],
 ['sheets','Google Sheets','office','#198660','关联指定工作表，比较需求行的版本差异。','云端表格','限定读取','谷歌 表格'],
 ['ppt','PowerPoint','office','#c15230','将振型截图与指标导出到汇报模板。','演示文稿','新建副本','演示文稿 office pptx 微软'],
 ['sp','SharePoint','team','#087c82','从授权文档库选择设计规范，记录来源版本。','文档库','限定读取','OneDrive 微软'],
 ['jira','Jira','team','#2768c8','把未达标需求关联到指定工程问题。','问题跟踪','限定读取','issue 缺陷 任务'],
 ['ansys','Ansys Mechanical','cae','#373638','将结构求解结果关联到工况与运行。','结构仿真','结果读取','ansys 结构有限元'],
 ['matlab','MATLAB','cae','#c4612e','关联脚本版本，导入计算指标和单位。','数值计算','结果读取','数学 脚本'],
 ['sw','SOLIDWORKS','cad','#ba3c40','经原厂副本交换单件几何与质量信息。','原厂软件','文件交换','solid works 达索 三维'],
 ['catia','CATIA','cad','#325989','核对原生零件与 STEP 快照的版本配对。','原厂软件','文件交换','达索 三维'],
 ['nx','Siemens NX','cad','#067e83','读取零件属性和发布的几何快照。','原厂软件','文件交换','西门子 UG']
 ].map(([id,name,cat,color,desc,kind,access,keys])=>({id,name,cat,color,desc,kind,access,keys,plan:true}))
]

const pluginKeys={gmsh:'Gmsh',ccx:'CalculiX',solid:'SolidCraft',aba:'Abaqus',fatigue:'疲劳计算',cli:'CLI',check:'安装孔支承检查',skill:'Skill',mcp:'MCP'};
const seenPluginTabs=new WeakSet();

V.plugins=(el,requested)=>{
 const s=S(),l=L(),dialog=document.querySelector('#vedlg');
 const live=!!V.assist?.available();
 if(!live){l.ext||=[];l.extConfig||={};l.plugEvents||=[]}
 const hub=l.pgHub||={query:'',cat:'all',filter:'all'};
 const ci=(key,size)=>ic(key==='chev'?'chevron-right':key,size);
 const cb=(act,html,cl='btn',disabled=false)=>`<button type="button" data-a="${e(act)}" class="${e(cl)}" ${disabled?'disabled':''}>${html}</button>`;
 const B=(act,label,cl='btn',icon='',disabled=false)=>cb(act,(icon?ci(icon,15):'')+e(label),cl,disabled);
 const builtins=builtinPlugins.map(p=>({...p,key:pluginKeys[p.id]}));
 if(live)Object.assign(builtins.find(p=>p.id==='aba'),{
   desc:'连接本机 Abaqus 2026 学习版，读取 ODB 结果并在 CAE 打开独立副本。',
   kind:'本机软件',access:'只读结果'
 })
 if(live)Object.assign(builtins.find(p=>p.id==='cli'),{
   desc:'连接本机 Codex CLI，为当前项目提供工程咨询与支架建模草案。',
   readiness:['未连接','off']
 })
 let plugs=[...builtins],center;
 for(const ext of live?[]:l.ext){
  if(!ext||!/^ext[a-zA-Z0-9_-]+$/.test(ext.id))continue;
  const p={id:ext.id,key:ext.id,name:ext.label,cat:'tools',color:'#4258a7',desc:ext.about,kind:ext.type,access:'仅读摘要',stage:ext.src+' · 示例清单',range:'仅演示清单登记和授权。无已验证的工程输入输出声明，不能创建执行节点。',use:'查看能力',env:'本机 · 扩展示例',fail:'清单缺失',why:'未找到工具声明。请切换到可用的演示环境。',probe:'清单校验通过。仅支持示例授权。',keys:'本地 工具 扩展',ext:true};
  plugs.splice(plugs.findIndex(x=>x.plan),0,p)
 }
 const pgFind=key=>plugs.find(p=>p.id===key);
 const conf=p=>l.extConfig[p.key]||={path:p.env,allowed:!!s.enabled[p.key],healthy:p.id!=='mcp'||!!s.enabled.MCP};
 function pgStatus(key){
  const p=pgFind(key);if(p.plan)return ['规划中','plan'];
  if(live&&key==='aba')return V.session.hasAbaqusOdb?['ODB 已就绪','on']:['未连接','off']
  if(live&&V.toolStatus&&['solid','ccx','gmsh'].includes(key)){
    const t=V.toolStatus(key)
    return [t.label,t.ready?'on':t.invalid?'fix':'off']
  }
  if(live&&key==='fatigue'&&V.session.hasValidationRuns)return ['内置计算','on']
  if(live)return p.readiness||['内置示例','off'];
  const c=conf(p);
  return s.enabled[p.key]?['已连接','on']:c.healthy===false?['待修复','fix']:['未连接','off']
 }
 const pgOn=key=>pgStatus(key)[1]==='on';
 function pgEvent(key,label){
  l.plugEvents.unshift({id:key,label,time:new Date().toLocaleString('zh-CN',{hour12:false})});
  l.plugEvents.length=Math.min(l.plugEvents.length,40);save()
 }
 const dependencies=p=>s.nodes.filter(n=>n.solver===p.key||n.plugin===p.key||p.id==='gmsh'&&n.type==='analysis'||p.id==='solid'&&n.type==='part');

const pgMarks={
 gmsh:'<path fill="#087e93" d="M16 1 30 9v14l-14 8L2 23V9z"/><path stroke="#fff" stroke-width="1.2" fill="none" d="M2 9 16 17 30 9 16 1 2 9 16 31 30 9M16 1v30M2 23l14-6 14 6M9 5l14 8v14M23 5 9 13v14"/>',
 fatigue:'<rect x="1" y="2" width="30" height="28" rx="6" fill="#3779ae"/><path fill="none" stroke="white" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" d="M5 17h4l3-10 5 17 3-12 2 5h5"/>',
 skill:'<path fill="#4965cb" d="M4 2h19a4 4 0 0 1 4 4v24H8a4 4 0 0 1-4-4z"/><path stroke="#fff" stroke-width="2" fill="none" d="M10 8h12m-12 5h7M10 23l4 3 8-8"/>',
 mcp:'<path d="m2 17 12-12a5 5 0 1 1 7 7l-9 9m-6 0 12-12a6 6 0 1 1 8 8l-9 9 4 4M9 24l8-8" stroke="#262a38" stroke-width="2.5" fill="none" stroke-linecap="round"/>',
 word:'<rect x="8" y="4" width="22" height="24" rx="2" fill="#275cc4"/><path fill="#4994ec" d="M8 11V6q0-2 2-2h18q2 0 2 3v4z"/><path fill="#1c3d88" d="M8 21h22v5q0 2-2 2H10q-2 0-2-2z"/><rect x="1" y="9" width="17" height="15" rx="2" fill="#103e9a"/><path d="m4 12 2.6 9 3-8 3 8 2.6-9" stroke="#fff" stroke-width="1.8" fill="none"/>',
 feishu:'<path d="M3 5C14 5 14 16 27 14L15 25Q7 21 3 5Z" fill="#24b8d7"/><path d="m6 26 15-13 10-2-17 17a7 7 0 0 1-8-2" fill="#2a66ed"/><path d="M14 11 24 1l4 7-8 7Z" fill="#26bd85"/>',
 excel:'<rect x="8" y="4" width="20" height="24" rx="2" fill="#119654"/><path fill="#25ba73" d="M8 11V6q0-2 2-2h15q3 0 3 3v4z"/><path fill="#07653f" d="M8 20h20v6q0 2-2 2H10q-2 0-2-2z"/><path d="M19 4v24" stroke="#fff" opacity=".3"/><rect x="1" y="9" width="16" height="15" rx="1.8" fill="#0b633b"/><path d="m6 12.5 6 8m-6 0 6-8" stroke="white" stroke-width="2.3"/>',
 solid:'<path d="M16 1 29 8.5 16 16 3 8.5z" fill="#659cfa"/><path d="M3 10.5 15 17.5v13L3 23z" fill="#2650b1"/><path d="M29 10.5 17 17.5v13L29 23z" fill="#367def"/><path d="M10 12.5 22 5.6" stroke="white" stroke-width="1.8"/>',
 ccx:'<path fill="#684ec8" d="M16 1 30 9v14l-14 8L2 23V9z"/><g stroke="#fff" stroke-width="1.1" fill="none"><path d="M2 9 16 17 30 9M16 17v14M2 23 16 17 30 23 16 1 2 23M16 1v16M2 9h28M2 23h28"/><circle cx="16" cy="17" r="2" fill="#fff"/></g>',
 foam:'<g fill="none" stroke-width="3.3" stroke-linecap="round"><path d="M3 11c9 0 9-11 26-5" stroke="#42abc4"/><path d="M3 18c9 0 10-12 26-5" stroke="#008b97"/><path d="M3 25c12 0 10-12 26-5" stroke="#146388"/></g>',
 aba:'<path d="m1 26 15-24 6 9L10 28H2z" fill="#184982"/><path d="m17 3 14 23h-9l-6-10z" fill="#4a96ce"/><path d="M12 22h14l3 5H9z" fill="#18649f"/>',
 cli:'<rect x="1" y="3" width="30" height="26" rx="6" fill="#242937"/><path d="m8 10 6 6-6 6m9 0h7" stroke="white" stroke-width="2.5" stroke-linecap="round" fill="none"/>',
 check:'<path d="M16 2 28 7v9q0 8-12 14Q4 24 4 16V7z" fill="#4163c7"/><path d="m10 16 4 4 8-9" stroke="#fff" stroke-width="2.6" fill="none"/>'
}
function pgMark(p){
 const code={word:'W',sheets:'▤',ppt:'P',sp:'S',feishu:'飞',jira:'J',ansys:'An',matlab:'M',sw:'SW',catia:'C',nx:'NX'}[p.id]||'P'
 return `<span class="pg-icon" style="--pc:${p.color}"><svg viewBox="0 0 32 32" aria-hidden="true">${pgMarks[p.icon||p.id]||`<rect x="2" y="2" width="28" height="28" rx="6" fill="${p.color}"/><text x="16" y="22" font-size="${code.length>1?13:17}" fill="white" font-weight="650" text-anchor="middle">${code}</text>`}</svg></span>`
}
function pgBadge(id){
 const [label,style]=pgStatus(id)
 return `<span class="pg-badge pg-${style}">${label}</span>`
}
function pgCard(p){
 const [,s]=pgStatus(p.id)
 const verb=live&&p.id==='aba'?(s==='on'?'本机结果':'测试连接'):
  live&&!p.plan&&!p.record?'查看范围':{off:'连接',on:'管理',fix:'修复',plan:'查看规划'}[s]
 return `<button type="button" class="pg-card pg-${s}" data-a="pgDetail:${p.id}" data-lib="select" data-id="${e(p.key||p.id)}" aria-label="${verb} ${e(p.name)}">
 <span class="pg-row">${pgMark(p)}<strong>${e(p.name)}</strong>${pgBadge(p.id)}</span>
 <span class="pg-desc">${e(p.desc)}</span>
 <span class="pg-row pg-foot"><span>${e(p.kind)} · ${e(p.access)}</span><span class="pg-act">${verb}${ci('chev',12)}</span></span></button>`
}
function pgResults(){
 const query=hub.query.trim().toLowerCase().split(/\s+/)
 const matches=plugs.filter(p=>(hub.cat==='all'||p.cat===hub.cat)&&query.every(w=>[p.name,plugCats[p.cat],p.desc,p.keys,p.kind,p.access,pgStatus(p.id)[0]].join(' ').toLowerCase().includes(w)))
 const tabs=Object.entries({all:'全部插件',on:'已连接',off:'未连接',fix:'待修复',plan:'规划中'}).map(([k,name])=>{
 const count=matches.filter(p=>k==='all'||pgStatus(p.id)[1]===k).length
 return `<button type="button" data-a="pgFilter:${k}" aria-pressed="${hub.filter===k}">${name}<span>${count}</span></button>`
 }).join('')
 const visible=matches.filter(p=>hub.filter==='all'||pgStatus(p.id)[1]===hub.filter)
 const list=items=>items.length?`<div class="pg-grid">${items.map(pgCard).join('')}</div>`:''
 const now=visible.filter(p=>!p.plan),later=visible.filter(p=>p.plan)
 return `<div class="pg-tabs" aria-label="连接状态">${tabs}</div><div class="pg-content">${list(now)}${later.length?`<div class="pg-row pg-later"><h2>规划中</h2><span>仅展示接入方向，尚未开放连接</span></div>${list(later)}`:''}${!visible.length?`<div class="pg-empty">${ci('search',26)}<b>没有匹配的插件</b><span>试试其他关键词，或清除类别和连接状态筛选。</span>${cb('pgClear','清除筛选','pg-btn')}</div>`:''}</div>`
}
function pluginPage(){
 return `<section class="pg-page" aria-label="插件与集成">
 <div class="pg-body"><div class="pg-wrap">
 <div class="pg-row pg-title"><h1>插件与集成</h1><div class="pg-row pg-actions">${cb('pgInstall',ci('plus',15)+'添加插件','pg-btn')}${cb('pgLog',ci('history',15)+'最近活动','pg-btn')}</div></div>
 <p class="pg-sub">${live?'正在读取本机插件与当前工程的连接状态…':'为当前系统连接设计、仿真软件与工程扩展。当前使用模拟环境，不访问本机文件或外部服务。'}</p>
 <div class="pg-row pg-tools"><label class="pg-search">${ci('search',17)}<input type="search" class="pg-query" placeholder="搜索插件名称或用途" value="${e(hub.query)}" aria-label="搜索插件名称或用途"></label>
 <div class="pg-cats">${Object.entries(plugCats).map(([k,v])=>`<button type="button" data-a="pgCat:${k}" aria-pressed="${hub.cat===k}">${v}</button>`).join('')}</div></div>
 <div class="pg-results">${pgResults()}</div></div></div></section>`
}


 function pgDialog(label,body,actions='',handle=pgAction){
  if(dialog.contains(document.getElementById('toast')))document.body.appendChild(document.getElementById('toast'));
  dialog.innerHTML=`<header class="pg-row"><b>${e(label)}</b>${cb('close',ic('x'),'pg-close').replace('type="button"','type="button" aria-label="关闭"')}</header><div class="pg-scroll">${body}</div>${actions?`<footer class="pg-row">${actions}</footer>`:''}`;
  if(!dialog.open)dialog.showModal();
  dialog.scrollTop=0;
  all(dialog,'[data-a]').forEach(b=>b.onclick=()=>b.dataset.a==='close'?V.close():handle(b.dataset.a,b))
 }
 const pgIntro=p=>`<div class="pg-row pg-id">${pgMark(p)}<h2>${e(p.name)}</h2>${pgBadge(p.id)}</div><p>${e(p.desc)}</p>`;
 const pgInfo=(key,v)=>`<div class="pg-info"><span>${e(key)}</span><b>${e(v)}</b></div>`;
 const pgHint=(content,c='')=>`<div class="pg-hint ${c}">${content}</div>`;
 function pgLogs(key=''){
  const events=l.plugEvents.filter(row=>!key||row.id===key).slice(0,key?3:40);
  return events.length?events.map(x=>{
   const p=pgFind(x.id)||{id:'removed',name:'已移除扩展',color:'#4d6aaa'};
   return `<div class="pg-event">${pgMark(p)}<div><b>${e(p.name)}</b> · ${e(x.label)}<small>${e(x.time)} · ${e(s.nodes[0].name)}</small></div></div>`
  }).join(''):'<p class="pg-muted">还没有操作记录。测试连接后可在这里查看结果。</p>'
 }
 function pgDisconnect(p){
  const affected=dependencies(p);
  const impact={cli:'暂停助手调用，已有的待执行授权将失效。',ccx:'暂停新的 CalculiX 求解。',aba:'暂停新的 Abaqus 求解和原厂交接。',solid:'暂停发布新的 CAD 修订。',gmsh:'暂停新的网格划分。',check:'暂停扩展检查，基础输入校验仍保留。',fatigue:'暂停新增疲劳计算。'}[p.id];
  pgDialog('断开连接？',pgIntro(p)+pgHint((impact||'暂停后续调用。')+'仅对当前工程生效。已提交作业、草稿和历史证据保留。','err')+pgInfo('关联对象',affected.map(n=>n.name).join('、')||'无直接引用'),B('pgDetail:'+p.id,'取消')+B('pgOff:'+p.id,'确认断开','pri pg-stop'))
 }
 function pgSwitch(p,on){
  const c=conf(p);c.allowed=on;c.healthy=true;s.enabled[p.key]=on;
  if(p.id==='cli'&&!on){s.mode='只读';V.deauthorize?.()}
  pgEvent(p.id,on?'已为本项目启用':'已断开，保留历史记录');
  V.close();refresh()
 }
 function pgCaps(p){
  const io={ccx:'网格与设置 → 结构结果集',solid:'原生几何与参数 → 几何快照',aba:'输入文件 → 对算结果集',gmsh:'几何快照与配方 → 网格',cli:'授权上下文 → 回答与工具请求',skill:'对象摘要 → 人工检查步骤',mcp:'search_document → 行号与摘录',fatigue:'应力历程与 S-N 曲线 → 寿命',check:'孔位及支承 → 覆盖率'}[p.id];
  const extra=p.id==='skill'?pgHint('检查单位与材料 → 核对参与体 → 核对连接与支承 → 验证网格和输出。Skill 只提供方法说明。'):p.id==='mcp'?pgHint('search_document(query, documentId) 只读指定文档，返回命中行号及摘录。服务未实际启动。'):'';
  pgDialog('能力与权限',pgIntro(p)+'<h3>能力声明</h3>'+pgInfo('接入类型',p.ext?p.kind:p.id==='skill'?'Skill':p.id==='mcp'?'MCP':'标准插件')+pgInfo('数据方向',io||'尚无可验证的输入输出声明')+pgInfo('环境标识',conf(p).path||p.env)+pgInfo('工程授权',pgOn(p.id)?'已授权 · 演示':'未授权')+pgInfo('关联对象',dependencies(p).map(n=>n.name).join('、')||'无直接引用')+`<p>${e(p.range)}</p>`+extra,B('pgDetail:'+p.id,'返回详情')+B('close','完成','pri'))
 }
 function pgConfigure(p){
  pgDialog('环境配置',pgIntro(p)+'<h3>本机配置</h3><label class="pg-setup">环境标识'+inp('path',conf(p).path||p.env,'text','required')+'</label>'+pgHint('仅保存演示标识。修改后撤销旧授权，需重新测试并启用。请勿填写密钥、用户凭据或真实私密路径。'),B('pgDetail:'+p.id,'取消')+B('pgSave:'+p.id,'保存配置','pri'));
 }
 function pgUse(p){
  if(!pgOn(p.id))return pgDetail(p.id);
  pgEvent(p.id,p.use);
  if(p.id==='cli'){V.close();V.open('flow');return V.refreshAgent()}
  if(p.id==='solid')return V.open('cad',node('block')?'block':s.nodes.find(x=>x.type==='part')?.id||'engine');
  if(['gmsh','ccx','aba'].includes(p.id)){
   const n=(p.id==='aba'&&s.nodes.find(x=>x.solver==='Abaqus'))||node('modal')||s.nodes.find(x=>x.type==='analysis');
   if(!n){V.close();return V.newAnalysis()}
   s.request=p.id==='gmsh'?'mesh':'';
   V.open('cae',n.id);if(p.id==='aba'&&n.solver!=='Abaqus')V.toast('在求解方案中复制为 Abaqus 对算方案');return
  }
  if(p.id==='fatigue'){
   const key=id('plug');
   s.nodes.push({id:key,parent:'engine',type:'plugin',name:p.name+' '+(dependencies(p).length+1),plugin:p.key,solver:p.key,rev:'V1',status:'待配置'});s.selected=key;
   V.open('flow');V.locate?.(key);return
  }
  if(p.id==='check'){
   pgDialog('安装孔支承检查',pgIntro(p)+pgHint('独立八孔样例。勾选受约束孔位仅用于检查覆盖率，不会修改当前分析。')+`<div class="pg-check">${Array.from({length:8},(_,i)=>`<label><input type="checkbox" ${i!==3?'checked':''} value="H0${i+1}">H0${i+1}</label>`).join('')}</div><div class="pg-hint" role="status"></div>`,B('pgDetail:'+p.id,'返回详情')+B('close','完成','pri'));
   const update=()=>{const missing=all(dialog,'.pg-check input:not(:checked)').map(x=>x.value),r=$(dialog,'[role=status]');r.textContent=(8-missing.length)+'/8 · '+(missing.length?'缺少支承 '+missing.join('、'):'全部已覆盖');r.className='pg-hint '+(missing.length?'err':'ok')};
   $(dialog,'.pg-check').onchange=update;update();return
  }
  pgCaps(p)
 }

function pgDetail(id,selection='',tested=false){
 const p=pgFind(id),on=pgOn(id),fix=pgStatus(id)[1]==='fix'
 if(p.plan){
  pgDialog('接入规划',pgIntro(p)+'<h3>拟支持的范围</h3>'+pgInfo('类别',plugCats[p.cat])+pgInfo('接入方式',p.kind)+pgInfo('权限',p.access)+pgHint('该连接尚未开发。接入前需确认目标版本、授权方式和示例数据，完成实机验收后再开放。'),B('close','返回目录'))
  return
 }
 if(live){
  if(p.record)return center.detail(p)
  if(p.id==='aba')return abaqusResults(V,{dialog,pgDialog,pgInfo,pgHint,B,
    refresh(){if(el.isConnected)$(el,'.pg-results').innerHTML=pgResults()}
  })
  if(V.toolStatus&&['solid','ccx','gmsh'].includes(p.id)){
    const t=V.toolStatus(p.id)
    return pgDialog('插件详情',pgIntro(p)+'<h3>本机连接</h3>'+pgInfo(t.task,t.label)+pgInfo('允许操作',p.access)+
      pgHint(e(t.detail),t.ready?'ok':t.invalid?'err':''),
      B('close','返回目录')+B('pgSetup','本机配置','pri'))
  }
  if(p.id==='cli')return pgDialog('Codex CLI',pgIntro(p)+pgHint('检测本机 Codex，为当前项目启用联网只读咨询。每次发送前须单独确认外发范围。'),
    B('close','返回目录')+B('pgAgent','打开 Agent')+B('pgCodex','连接 Codex','pri'))
  const action=B('pgInstall','添加插件','pri')
  return pgDialog('插件详情',pgIntro(p)+'<h3>接入范围</h3>'+pgInfo('交付阶段',p.stage)+pgInfo('允许操作',p.access)+
   '<p>'+e(p.range)+'</p>'+pgHint('此卡片展示内置样例的适用范围。实际就绪性以本机配置、已安装插件和工作页检查为准。'),
   B('close','返回目录')+action)
 }
 const selected=selection||(fix?'bad':'ok'),pass=selected==='ok'
 const label='模拟环境'
 const test=pass?p.probe:p.why
 const env=conf(p).path||p.env;
 const setup=`<label class="pg-setup">${label}<select aria-label="${label}" id="pg-env" data-pg="${id}">
 <option value="ok" ${pass?'selected':''}>${e(env)}</option>
 <option value="bad" ${selected==='bad'?'selected':''}>${e(p.fail)} · 异常示例</option></select></label>`
 const health=on?'可用':'待修复'
 const scope=on?'已启用':'未启用'
 let body=pgIntro(p)+'<h3>接入范围</h3>'+pgInfo('适用项目',s.nodes[0].name)+pgInfo('交付阶段',p.stage)+pgInfo('允许操作',p.access)+`<p>${e(p.range)}</p><h3>连接设置</h3>`
 body+=pgInfo('项目状态',scope+' · '+(on||fix?'当前环境'+health:tested&&pass?'测试通过，可启用':'需先测试再启用'))+setup
 body+=tested?pgHint(`<b>${pass?'测试通过':'测试失败'}</b>　${test}${on&&!pass?'当前连接保持不变。':''}`,pass?'ok':'err'):fix&&!pass?pgHint(p.why,'err'):''
 if(on&&!pass)body+=`<p class="pg-muted">当前配置仍为 ${e(env)}。只测试下拉框内的示例。</p>`
 body+='<p class="pg-muted">离线演示使用预设数据，不会访问外部程序或文件。</p>'
 body+=`<div class="pg-row pg-test">${B('pgTest:'+id,tested?'重新测试':'测试连接','btn','check')}${on||fix?B('pgDisconnect:'+id,'断开连接','link pg-danger'):''}</div>`
 body+='<h3>最近活动</h3>'+pgLogs(id)+`<div class="pg-row pg-options">${B('pgCaps:'+id,'查看能力','link')}${B('pgConfigure:'+id,'环境配置','link')}${p.ext?B('pgRemove:'+id,'移除示例','link pg-danger'):''}</div>`
 const next=on?B('pgUse:'+id,p.use,'pri','',!pass):B('pgConnect:'+id,fix?'保存并启用':'连接到项目','pri','',!(tested&&pass))
 const back=B('close','返回目录')
 if(tested&&pass&&!on)body+=pgHint('连接到项目即授权上述操作范围。正式计算、导出和外发仍须另行授权。');
 pgDialog('插件详情',body,back+next);
 const select=$(dialog,'#pg-env');
 select.onchange=()=>{pgDetail(id,select.value);$(dialog,'#pg-env').focus({preventScroll:true})};
 if(!on&&!(tested&&pass)){
  const testBtn=dialog.querySelector('.pg-test .btn')
  testBtn.className='pri'
  dialog.querySelector('.pg-test').insertAdjacentHTML('beforeend','<small>测试通过后可启用</small>')
 }
 if(tested)dialog.querySelector('.pg-hint').scrollIntoView({block:'nearest'})
}


 function installDemo(){
  form('添加插件 · 离线演示',label('来源',`<select name="src">${opts(['本地目录','本地安装包','Git 仓库'])}</select>`)+label('路径或仓库地址',inp('addr','','text','required placeholder="仅登记来源，不访问文件或网络"'))+label('显示名称',inp('name','','text','required'))+label('接口类型',`<select name="type">${opts(['标准插件','Skill','MCP'])}</select>`)+note('仅添加待配置的示例清单。不会下载、解压、安装或运行代码。请勿填写令牌、密码或私有地址。','info'),'添加到演示',d=>{
   const title=d.name.trim();if(!title||!d.addr.trim())return '请填写来源和名称';
   if(plugs.some(x=>x.name.toLowerCase()===title.toLowerCase()))return '同名条目已存在';
   const key=id('ext');l.ext.push({id:key,label:title,type:d.type,about:'本地示例 · '+d.src,src:d.src});s.enabled[key]=false;
   Object.assign(hub,{cat:'all',query:title,filter:'all'});
   pgEvent(key,'已录入清单，尚未授权')
  })
 }
 function pgAction(action){
  if(s!==S())return V.close();
  const [k,key]=action.split(':'),p=pgFind(key);
  if(k==='close')return V.close();
  if(k==='pgInstall')return live?center?.install():installDemo();
  if(k==='pgCat'||k==='pgFilter'||k==='pgClear'){
   if(k==='pgCat'){hub.cat=key;hub.filter='all'}
   if(k==='pgFilter')hub.filter=key;
   if(k==='pgClear'){hub.query='';hub.cat='all';hub.filter='all';$(el,'.pg-query').value=''}
   all(el,'.pg-cats button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.a==='pgCat:'+hub.cat)));
   $(el,'.pg-results').innerHTML=pgResults();save();return
  }
  if(k==='pgLog')return live?center?.activity():pgDialog('最近活动',pgHint('显示本项目最近 40 条模拟操作，按时间倒序排列。')+pgLogs(),B('close','返回目录'));
  if(k==='pgAgent'){V.close();V.open('flow');return V.refreshAgent()}
  if(k==='pgSetup'&&live)return V.actions.setup()
  if(k==='pgCodex'&&live)return V.actions.connectCodex()
  if(!p)return;
  if(k==='pgDetail')return pgDetail(key);
  if(p.plan||live)return;
  if(k==='pgTest'){
   const selected=$(dialog,'#pg-env').value;
   if(selected==='bad'&&!pgOn(key))conf(p).healthy=false;
   pgEvent(key,selected==='ok'?'测试连接通过':'测试连接失败 · '+p.fail);
   if(el.isConnected)$(el,'.pg-results').innerHTML=pgResults();
   return pgDetail(key,selected,true)
  }
  if(k==='pgConnect'&&$(dialog,'#pg-env')?.dataset.pg===key&&$(dialog,'#pg-env').value==='ok'&&$(dialog,'.pg-hint.ok')){
   pgSwitch(p,true);V.toast(p.name+' 已连接到当前工程 · 模拟环境');return
  }
  if(k==='pgDisconnect')return pgDisconnect(p);
  if(k==='pgOff')return pgSwitch(p,false);
  if(k==='pgUse')return pgUse(p);
  if(k==='pgCaps')return pgCaps(p);
  if(k==='pgConfigure')return pgConfigure(p);
  if(k==='pgSave'){
   const field=$(dialog,'[name=path]'),path=field.value.trim();
   if(!path){field.value='';return field.reportValidity()}
   const c=conf(p);if(c.path===path)return pgDetail(key);
   c.path=path;c.healthy=true;c.allowed=false;s.enabled[p.key]=false;
   if(p.id==='cli')V.deauthorize?.();
   pgEvent(key,'环境配置已更新，原授权已撤销');V.close();refresh();return
  }
  if(p.ext&&k==='pgRemove'){
   return pgDialog('移除示例？',pgIntro(p)+pgHint('只移除当前工程的示例条目并撤销授权，不会删除本机文件。','err'),B('pgDetail:'+key,'取消')+B('pgDelete:'+key,'确认移除','pri pg-stop'))
  }
  if(p.ext&&k==='pgDelete'){
   l.ext=l.ext.filter(x=>x.id!==p.key);delete s.enabled[p.key];delete l.extConfig[p.key];hub.query='';pgEvent(key,'已移除 '+p.name);V.close();refresh()
  }
 }
 el.innerHTML=`<div class="pg-frame">${pluginPage()}</div>`;
 $(el,'.pg-query').oninput=evt=>{hub.query=evt.target.value;$(el,'.pg-results').innerHTML=pgResults();save()};
 el.onclick=evt=>{const b=evt.target.closest('[data-a]');if(b&&el.contains(b))pgAction(b.dataset.a)};
 const tab=V.active?.(),target=node(requested)?.plugin||node(requested)?.solver||requested;
 function openRequested(){
  const entry=target&&plugs.find(p=>p.id===target||p.key===target||(['CLI','cli'].includes(target)&&p.key==='ce.codex.bracket'));
  if(entry&&tab?.k==='plugins'&&tab.id===requested&&!seenPluginTabs.has(tab)&&!dialog.open){
   seenPluginTabs.add(tab);pgDetail(entry.id)
  }
 }
 if(live){
  center=V.pluginCenter(V,{el,dialog,B,pgMark,pgIntro,pgInfo,pgHint,pgDialog,dependencies,
   update(cards,message){
    plugs=pluginCatalog(cards,builtins)
    $(el,'.pg-sub').textContent=message
    $(el,'.pg-results').innerHTML=pgResults()
    openRequested()
   }})
  center.load()
 }else openRequested()
};
})();
