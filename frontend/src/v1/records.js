(function(){
'use strict'
const V=window.VE,{esc:E,button:B,node:N,modal:M}=V
const note=x=>`<div class="ve-note">${x}</div>`
const snap=r=>r?.vtSnap||r?.input?.vtSnap,condition=r=>r?.caseId||r?.input?.caseId
const edition=r=>r.demo||r.sourceRun?1:r.input?.configVersion
V.vtSameInput=(a,b)=>!!(a&&b&&a.node===b.node&&a.rev===b.rev&&snap(a)===snap(b)&&condition(a)===condition(b)&&a.solver===b.solver&&
 (a.key&&a.key===b.key||a.id===b.id||(!a.key||!b.key||a.sourceRun||b.sourceRun)&&edition(a)&&edition(a)===edition(b)))
// A candidate is checked against its own workspace, even if a different trial
// is visible. Archived CAD records can only change their own historical choice.
V.vtCompatible=r=>{
 if(!r?.value||r.trial||r.frozen||r.input?.trial||r.rev?.startsWith('草稿-'))return false
 const n=N(r.node),s=V.s
 if(!n||n.counterpart)return false
 const target=snap(r)&&V.vt?.jobTarget?V.vt.jobTarget(s,r):n
 if(target){
  if(target.rev!==r.rev||target.vtSnap!==snap(r)||target.solver!==r.solver||target.mappingIssue)return false
  if(condition(r)&&target.cases?.length&&target.cases[0].id!==condition(r))return false
  if(r.sourceRun)return r.accepted&&target.vtRun===r.id&&!!target.value
  if(r.demo)return (s.ceData?.configs?.[target.vtCaeKey]?.version||1)===1
  if(!r.input||!r.key)return !!(r.accepted&&target.value===r.value)
  const expected=V.fingerprint(target,s)
  return r.key===expected||(!/-T\d+$/.test(r.rev)&&snap(r)&&expected===r.key+'|'+snap(r))
 }
 const cad=V.vt?.snapshot(V.vt.owner(n),snap(r))
 if(!cad||cad.rev!==r.rev||!r.input)return false
 const version=V.caeVersionAt?.(r.node,snap(r))
 if(version&&version!==edition(r))return false
 const known=s.runs.filter(q=>q.node===r.node&&q.rev===r.rev&&snap(q)===snap(r)&&condition(q)===condition(r))
 const accepted=known.find(q=>q.accepted&&(!version||edition(q)===version))
 if(accepted)return V.vtSameInput(r,accepted)
 return !!r.key&&known.filter(q=>!version||edition(q)===version).every(q=>V.vtSameInput(q,r))
}
const localCandidate=(r,n)=>!!(r&&n?.value&&n.rev===r.rev&&n.vtSnap===snap(r)&&r.input&&!r.accepted&&V.vtCompatible(r))
V.archive=(el,id)=>{
let s=V.s,r=s.runs.find(x=>x.id===id),v=id.startsWith('cad-')&&s.cadVersions.find(x=>x.rev===id.slice(4)),n=r&&N(r.node)
if(!r&&!v){el.innerHTML=note('此记录在当前工程中不可用。');return}
let title=r?`${n?.name||'历史分析'} · ${r.id}`:`气缸体 · ${v.rev}`
let rows=r?[['几何版本',r.rev],['求解器',r.solver],['网格',r.mesh],['当次结果',r.value],['记录时间',r.time],['当次工况',r.input?.caseName||r.caseId||'历史记录未附工况名称']]:[['修订',v.rev],['加强筋厚度',v.rib+' mm'],['质量',v.mass.toFixed(2)+' kg'],['说明',v.note],['保存时间',v.time]]
let same=localCandidate(r,n)
el.innerHTML=`<div class="ve-scroll"><div class="ve-page"><div class="ve-row"><span class="ve-tag">${V.ico('lock-keyhole')} 历史只读</span>${B('versions','版本历史','history')}${r?B('caeHistory:'+r.id,'查看当时的 CAE','activity','btn primary')+B('runDesign:'+r.id,'当时的 CAD','box','btn'):B('cadHistory:block@'+v.rev,'查看历史 CAD','box','btn primary')}<div class="ve-fill"></div>${B('split','与其他工作页分屏','columns-2','btn')}</div><h1>${E(title)}</h1><div class="ve-grid"><img class="ve-picture" src="${V.img(r?'result':'block')}" alt="历史记录示意图"><div>${rows.map(([k,v])=>`<div class="ve-job"><span class="ve-sub">${k}</span><div class="ve-fill"></div><b>${E(v)}</b></div>`).join('')}</div></div>${note(r?'数值来自当前选定的运行。图片为原型示意。未保存的输入和结果场不从其他运行补齐。':'从历史设计继续会建立独立工作副本。当前草稿和已归档版本保留。')}<div class="ve-row">${r?B('compare:'+r.node,'运行对比','columns-2','btn')+B('cae:'+r.node,'打开当前设置','activity','btn')+(same?B('adoptRecord:'+id,'复核并采用','check','btn primary'):''):B('compare','版本对比','columns-2','btn')+B('derive:'+v.rev,'从此继续','git-fork','btn primary')}</div>${r?`<h3>冻结输入</h3>${r.input?`<pre class="ve-codebox" style="overflow-wrap:anywhere">${E(JSON.stringify(r.input,null,2))}</pre>`:note('这是一条历史示例，缺少原始输入文件。')}`:`<h3>使用该设计的历史运行</h3>${s.runs.filter(t=>t.rev===v.rev&&N(t.node)?.input==='block').map(t=>B('archive:'+t.id,E(t.id+' · '+N(t.node)?.name+' · '+t.value),'lock-keyhole','ve-q')).join('')||note('此修订暂无历史运行')}`}</div></div>`
}
V.actions.adoptRecord=id=>{
let r=V.s.runs.find(x=>x.id===id),n=r&&N(r.node)
if(!localCandidate(r,n))return V.toast('当前输入已变化，本记录只作历史对照')
M('采用同输入的对照结果',`<p>${E(n.name)} · ${E(n.rev)} · ${E(r.solver)}</p>${note('将当前值 '+E(n.value)+' 更新为 '+E(r.value)+'。保留历史、锁定报告及各次运行。')}<label class="ve-field">选择理由<input id="vwhy" maxlength="180" placeholder="已复查输入、收敛和输出"></label><div class="ve-act"><button class="primary" id="vadopt">采用此运行</button></div>`,()=>{
document.getElementById('vadopt').onclick=()=>{
let reason=document.getElementById('vwhy').value.trim()
if(!reason)return V.toast('请记录选择理由')
if(!localCandidate(r,n))return V.toast('当前输入已变化，本记录只作历史对照')
for(let q of V.s.runs)if(V.vtSameInput(q,r))q.accepted=q.id===r.id
n.vtRun=r.id
if(n.cases?.[0])n.cases[0].value=r.value
n.value=r.value;V.s.log.push(V.date()+'　采用 '+r.id+' · '+reason);V.close();V.render()
}
})
}
V.actions.record=id=>V.open('archive',id)
V.systemHistory=(el)=>{
const s=V.s,parts=s.nodes.filter(n=>n.type==='part'&&!n.standalone)
el.innerHTML=`<div class="ve-scroll"><div class="ve-page"><div class="ve-row"><h1>版本历史 · ${E(N('engine').name)}</h1><div class="ve-fill"></div>${B('snapshot','保存工程快照','camera','btn primary')}</div><h3>运行历史</h3>${s.runs.map(r=>B('record:'+r.id,E(`${r.id} · ${N(r.node)?.name} · ${r.rev} · ${r.value}`),'history','ve-q')).join('')||note('暂无已完成的运行')}<h3>工程快照</h3>${s.snaps.map(x=>B('snapview:'+x.id,E(x.name+'　'+x.time),'camera','ve-q')).join('')||note('尚无工程快照')}<h3>当前零件与修订</h3>${parts.map(n=>B('cad:'+n.id,E(n.name+' · '+n.rev),'box','ve-q')).join('')||note('尚无零件')}</div></div>`
}
V.actions.mass=id=>{
let s=V.s,scope=N(id),sum=0,missing=0
function descendants(x,seen=[]){return s.nodes.filter(t=>!t.standalone&&['assembly','part'].includes(t.type)&&t.parent===x&&!seen.includes(t.id)).flatMap(n=>n.type==='assembly'?descendants(n.id,seen.concat(n.id)):[n])}
let list=descendants(id)
let rows=list.map(n=>{
let v=V.vt?.part(n.id),kg=v?V.vt.adoptedMass(n.id):n.mass
if(kg==null)missing++;else sum+=kg
return `<tr><td>${E(N(n.parent)?.name)}</td><td>${E(n.name)}</td><td>${E(v?.adopted||n.rev)}</td><td>${kg==null?'待补充':Number(kg).toFixed(3)}</td></tr>`
}).join('')
M('质量明细 · '+scope.name,`<h3>${list.length} 个装配位置　${list.length&&!missing?sum.toFixed(3)+' kg':'数据不全'}</h3>${note('按当前装配实际引用的零件设计质量汇总。备选方案、工况和求解器不重复计重。表中质量为示例。')}<table class="ve-table"><thead><tr><th>机构</th><th>零件</th><th>采用版</th><th>质量 / kg</th></tr></thead><tbody>${rows}</tbody></table>`,null,710)
}
})();
