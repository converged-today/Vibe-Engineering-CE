(()=>{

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
const analyzable=(n,owner)=>n?.type==='analysis'&&!n.counterpart&&!String(n.rev).startsWith('草稿-')&&inScope(n,owner)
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
function officialRun(r){
 const n=node(r?.node);
 return !!(r&&r.accepted===true&&!r.trial&&!r.input?.trial&&n?.type==='analysis'&&!n.counterpart&&r.rev&&!String(r.rev).startsWith('草稿-'))
}
function acceptedResult(n){
 if(!n||n.counterpart||String(n.rev).startsWith('草稿-')||!n.value)return;
 return (S().runs||[]).find(r=>r.node===n.id&&r.rev===n.rev&&
  (!r.input?.object||r.input.object===(n.input||n.parent))&&(!r.input?.analysisId||r.input.analysisId===n.id)&&
  (!r.caseId||r.caseId===n.cases?.[0]?.id)&&(!r.input?.caseId||r.input.caseId===n.cases?.[0]?.id)&&
  (!r.input?.revision||r.sourceRun||r.input.revision===n.rev)&&(!n.vtSnap||n.vtSnap===r.vtSnap)&&(!n.vtRun||n.vtRun===r.id)&&r.value===n.value&&officialRun(r))
}
function current(src){
 const n=node(src.key);
 if(src.kind==='示例工况'){
  const c=n?.cases?.find(x=>x.historic&&x.id===src.caseId),ok=c&&n.rev===c.rev&&!n.counterpart&&!String(c.rev).startsWith('草稿-');
  const {x,u}=valuePart(ok?c.value:null);
  return {name:c?.name||'原工况不可用',x,u,ref:[c?.rev,'历史示例',ok?'':'输入已变更'].filter(Boolean).join(' · '),key:src.key,pending:'待复核'}
 }
 if(src.kind==='CAE'){
 if(src.owner&&!analyzable(n,src.owner))return {name:objectLabel(n),x:null,u:'',ref:'关联对象已改变',pending:'待复核'}
 const run=acceptedResult(n),{x,u}=valuePart(run?.value);
 const pending=n?.counterpart?'仅对算':String(n?.rev).startsWith('草稿-')?'草稿试算':n?.value?'尚未采信':'待计算';
 return {name:n?.cases?.length>1?objectLabel(n)+' · '+n.cases[0].name:objectLabel(n),x,u,ref:[n?.rev,run?.id||pending].filter(Boolean).join(' · ')||'缺少记录',key:src.key,alt:src.alt,pending};
 }
 if(src.kind==='CAD'){
  const design=V.vt?.current(src.key)
  const mass=design?design.mass:n?.mass
  const valid=model(n)&&(!src.owner||inScope(n,src.owner))&&Number.isFinite(mass)
  return {name:objectLabel(n)+'设计质量',x:valid?mass:null,u:'kg',ref:['CAD',design?.key||n?.rev].filter(Boolean).join(' · '),key:n?.id,pending:'缺少质量'}
 }
 return {name:src.name,x:Number.isFinite(src.x)?src.x:null,u:src.u,ref:src.kind+' · '+src.ref,pending:'缺少读数'}
}
function margin(m,x){
 if(m.mode==='下限')return x-m.lo;
 if(m.mode==='上限')return m.lo-x;
 if(m.mode==='区间')return Math.min(x-m.lo,m.hi-x);
 if(m.mode==='公差')return m.hi-Math.abs(x-m.lo);
 return (x-m.hi)*100/Math.abs(m.hi)-m.lo
}
function goal(m){return (m.mode==='区间'?`${m.lo} ~ ${m.hi}`:m.mode==='公差'?`${m.lo} ± ${m.hi}`:m.mode==='相对基线增幅'?`相对 ${m.hi} ${m.unit} 增幅 ≥ ${m.lo}%`:(m.mode==='下限'?'≥ ':'≤ ')+m.lo)+(m.mode==='相对基线增幅'?'':' '+m.unit)}
function evalMetric(m){
 const rows=m.sources.map(src=>{
 const r=current(src),ok=Number.isFinite(r.x)&&r.u===m.unit&&!!m.unit;
 const delta=ok?margin(m,r.x):null;
 const conflict=ok&&src.alt!=null&&src.refKey===r.ref&&((delta>=0)!==(margin(m,src.alt)>=0))&&src.resolved!==goal(m);
 return {...r,src,delta,status:conflict?'结果冲突':r.x===null?r.pending||'待计算':!ok?'单位待核对':delta<0?'未达标':'达标'}
 });
 const required=rows.filter(x=>x.src.role==='必验');
 const status=!required.length?'待绑定':required.some(x=>x.status==='结果冲突')?'结果冲突':required.some(x=>x.status==='未达标')?'未达标':required.some(x=>x.status!=='达标')?'待验证':'达标';
 return {rows,status}
}
V.requirementStatus=rid=>{
 const states=(L().req?.[rid]?.list||[]).map(m=>evalMetric(m).status)
 return ['结果冲突','未达标','待验证','待绑定'].find(status=>states.includes(status))||(states.length?'达标':'待绑定')
}
function metricCard(rid,m){
 const z=evalMetric(m),sample=z.rows.filter(x=>x.src.role==='必验'&&x.delta!=null).sort((a,b)=>a.delta-b.delta)[0];
 const main=m.id==='base';
 return `<section class="lib-box" data-mid="${e(m.id)}"><div class="lib-between"><h2>${e(m.name)}</h2><div class="lib-row">${badge(z.status)}${btn('editRule','编辑判据','pencil','lib-link')}</div></div>
 <div class="${main?'lib-hero':''}"><div><div class="lib-small lib-topgap">${e(m.scope||'指标范围')} · ${e(m.mode)}</div>
 ${main?`<div class="lib-number">${sample?num(sample.x):'—'} <small>${e(m.unit)}</small></div>`:''}
 <div class="lib-row"><strong>目标 ${e(goal(m))}</strong>${sample&&main?`<span class="${sample.delta>=0?'lib-ok':'lib-no'}">余量 ${sign(sample.delta)} ${e(m.unit)}</span>`:''}</div>
 ${main?`<div class="lib-small lib-topgap">最不利必验项　${e(sample?sample.name+' · '+sample.ref:'暂无可判定读数')}</div>`:''}</div>
 ${main&&sample?.key==='modal'&&sample?.x===638&&node('modal')?.rev==='V8'?`<figure><img src="${V.img('result')}" alt="气缸体 V8 示例振型"><figcaption>V8 · 示意振型</figcaption></figure>`:main?`<div>${note('本页仅显示已有证据。查看对应振型需打开本次运行。')}</div>`:''}</div>
 <div class="lib-between lib-topgap"><h3>验证来源 ${m.sources.length}</h3>${btn('bind','绑定来源','plus','lib-link')}</div>
 ${!z.rows.length?note('仅有判据。绑定已计算的分析或补充测量结果后才能判定。'):`
 <div class="lib-tablewrap"><table class="lib-grid"><thead><tr><th>输入或证据</th><th>角色</th><th>实际值</th><th>余量</th><th>判定</th><th>操作</th></tr></thead><tbody>${z.rows.map(x=>`<tr data-sid="${e(x.src.id)}"><td>${x.key?btn('source',x.name,'','lib-link'):e(x.name)}<div class="lib-small">${e(x.ref)}</div></td><td><select data-role-key aria-label="${e(x.name)}的角色">${opts(roleOptions,x.src.role)}</select></td><td>${x.x!=null?num(x.x)+' '+e(x.u):'—'}</td><td>${x.delta!=null?sign(x.delta)+(m.mode==='相对基线增幅'?'%':''):'—'}</td><td>${badge(x.status)}</td><td>${x.src.kind==='CAE'&&x.delta!=null?btn('contrast','对算复核','','lib-link'):btn('unlink','解绑','','lib-link')}</td></tr>`).join('')}</tbody></table></div>`}
 ${z.rows.some(r=>r.status==='结果冲突')?note('两份可比结果位于判据两侧。保留原值，进入「对算复核」核对差异。','warn'):''}</section>`
}
function editRule(rid,m){
 const main=m?.id==='base',title=m?'编辑判据':'新增定量指标',r=reqData(rid);
 const rule=m||{name:'',unit:'',mode:'上限',lo:'',scope:''};
 const html=label('指标名称',inp('name',rule.name,'text','required'))+`<div class="lib-row">${label('判据',`<select name="mode">${opts(main?['下限']:modeList,rule.mode)}</select>`)}${label('结果单位',inp('unit',rule.unit,'text',main?'readonly':'required'))}</div><div class="lib-row"><label class="lib-lab"><span data-k="lim">门限</span>${inp('lo',rule.lo,'number','required')}</label><label class="lib-lab"><span data-k="second"></span>${inp('hi',rule.hi??'','number')}</label></div>`+label('区域、步或阶',inp('scope',rule.scope))+`<div class="lib-note info" data-preview></div>`;
 const make=d=>({name:d.name.trim(),unit:d.unit.trim(),mode:d.mode,lo:d.lo.trim()?+d.lo:NaN,hi:+d.hi,scope:d.scope.trim()});
 const validate=o=>!o.unit||!Number.isFinite(o.lo)?'请填写门限与结果单位':o.mode==='区间'&&o.hi<o.lo?'上限须大于等于下限':o.mode==='公差'&&o.hi<0?'对称公差不能小于零':o.mode==='相对基线增幅'&&!o.hi?'基线不能为零':'';
 form(title,html,'保存判据',d=>{
 const o=make(d);if(!o.name||!o.unit)return '请填写名称与单位';if(validate(o))return validate(o);
 if(r.list.some(item=>item!==m&&item.name===o.name))return '该需求中已有同名指标';
 if(m){
 const old=goal(m);if(m.scope!==o.scope||m.unit!==o.unit){m.sources=[];V.toast('范围或单位改变，请重新绑定适用来源')}
 Object.assign(m,o);if(main)S().threshold=m.lo;if(r.list[0]===m&&node(rid))node(rid).goal=goal(m);
 log(rid,`${m.name}　${old} → ${goal(m)} · ${evalMetric(m).status}`)
 }else{r.list.push({...o,id:id('met'),sources:[]});if(r.list.length===1)node(rid).goal=goal(o);log(rid,'新增指标 '+o.name)}
 },f=>{
 const update=()=>{
 const mode=f.elements.mode.value,hi=f.elements.hi,need=modeList.indexOf(mode)>=2;
 hi.required=need;hi.parentElement.hidden=!need;
 $(f,'[data-k=lim]').textContent=mode==='区间'?'下限':mode==='公差'?'标称值':mode==='相对基线增幅'?'最低增幅 (%)':'门限';
 $(f,'[data-k=second]').textContent=mode==='区间'?'上限':mode==='公差'?'对称偏差':'基线值';
 const o=make(Object.fromEntries(new FormData(f)));
 const changed=m&&(m.scope!==o.scope||m.unit!==o.unit);
 $(f,'[data-preview]').textContent=validate(o)||(changed?'单位或区域变化将解除当前指标的绑定，原始证据仍保留。':`${goal(o)}　·　${m?evalMetric({...m,...o}).status:'待绑定'}。修改门限只重判，不重新求解。`)
 };f.oninput=update;update()
 })
}
function bind(rid,m){
 const owner=node(rid).parent
 const choices=S().nodes.filter(n=>analyzable(n,owner))
 const cases=choices.flatMap(n=>[{id:n.id,name:objectLabel(n),value:acceptedResult(n)?.value},
  ...(n.cases||[]).filter(c=>c.historic&&c.rev===n.rev).map(c=>({id:n.id+'#'+c.id,name:objectLabel(n)+' · '+c.name+'（历史示例）',value:c.value}))])
 const designs=S().nodes.filter(n=>model(n)&&inScope(n,owner))
 const html=`<div class="lib-row">${label('来源',`<select name="kind">${opts(['CAE','CAD','手工录入','人工试验',...(V.isExample()?['插件回读样例']:[])],'CAE')}</select>`)}
 ${label('角色',`<select name="role">${opts(['必验','参考'],'必验')}</select>`)}</div>
 <div data-case>${label('仿真工况',`<select name="key">${cases.map(n=>option(n.id,n.name+' · '+(n.value||'暂无正式读数'),m.unit==='MPa'?'stress':'modal')).join('')||option('','关联对象尚无分析')}</select>`)}</div>
 <div data-manual>${label('工况名称',inp('name'))}<div class="lib-row">${label('读数 ('+m.unit+')',inp('x','','number'))}${label('来源 / 记录编号',inp('ref'))}</div></div>
 <div data-cad>${label('设计质量（kg）',`<select name="cad">${designs.map(n=>option(n.id,objectLabel(n),owner)).join('')}</select>`)}</div>`+
 note('同一来源可验证多个指标。草稿试算和对算不能直接作为正式验证来源。');
 form('绑定验证来源',html,'确认绑定',d=>{
 const src={id:id('b'),kind:d.kind,role:d.role};
 if(['CAE','CAD'].includes(d.kind)){
 const [key,caseId]=String(d.key||'').split('#');
 src.key=d.kind==='CAD'?d.cad:key;
 src.owner=owner;
 if(d.kind==='CAD'&&m.unit!=='kg')return '设计质量的单位为 kg，请核对指标单位';
 if(d.kind==='CAD'?!designs.some(n=>n.id===src.key):!cases.some(n=>n.id===d.key))return '请选择关联对象下的有效来源';
 if(caseId&&d.kind==='CAE'){src.caseId=caseId;src.kind='示例工况'}
 if(!src.key||!node(src.key))return '来源在当前工程中不可用';
 if(m.sources.some(s=>s.key===src.key&&s.caseId===src.caseId))return '该来源已绑定';
 const cur=current(src);if(cur.x!=null&&cur.u!==m.unit)return '请先核对数据单位，目标单位为 '+m.unit
 }else{
 if(d.x===''||!Number.isFinite(+d.x)||!d.name.trim()||!d.ref.trim())return '工况、读数与记录编号都需要填写';
 Object.assign(src,{x:+d.x,u:m.unit,name:d.name.trim(),ref:d.ref.trim()})
 }
 m.sources.push(src);log(rid,`新增${src.role}来源 · ${current(src).name}`)
 },f=>{const fn=()=>{const k=f.elements.kind.value;$(f,'[data-case]').hidden=k!=='CAE';$(f,'[data-cad]').hidden=k!=='CAD';$(f,'[data-manual]').hidden=['CAE','CAD'].includes(k)};f.onchange=fn;fn()})
}
function contrast(rid,m,src){
 const cur=current(src);
 form('对算复核 · '+cur.name,note(`原值 ${cur.x} ${cur.u}　·　${cur.ref}　·　${goal(m)}。下方可录入一份可比的演示对算结果。`)+label('对算候选值 ('+cur.u+')',inp('x',src.refKey===cur.ref?src.alt??'':'','number','required'))+label('方案或运行编号',inp('ref',src.altRef||'对算示例','text','required'))+label('处理',`<select name="keep">${opts(['登记候选，等待复核','核对后保留原证据'],'登记候选，等待复核')}</select>`)+label('复核理由',inp('why')),'记录',d=>{
 if(current(src).ref!==cur.ref)return '输入已变更，请重新核对';
 if(d.keep.startsWith('核对')&&!d.why.trim())return '请填写保留原证据的理由';
 src.alt=+d.x;src.altRef=d.ref.trim();src.refKey=cur.ref;src.resolved=d.keep.startsWith('核对')?goal(m):'';
 log(rid,`${cur.name} · ${src.altRef} ${d.x} ${cur.u} · ${d.keep} ${d.why}`)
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
 if(k==='source')V.open(src.kind==='CAD'?'cad':'cae',src.key);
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
function report(){
 const lines=['# 工程验证报告','',V.isExample()?'个人开源版 · 交互样例':'个人开源版 · '+node('engine').name,'',`${node("block")?.name||node("cap")?.name||node("engine")?.name||"设计"} · 设计修订 ${reportRevision()}。具体分析输入按以下各条记录核对。`];
 for(const n of S().nodes.filter(x=>x.type==='req')){
 const d=reqData(n.id);
 lines.push('','## '+objectLabel(n),'关联对象 · '+objectLabel(node(n.parent)),d.desc);
 if(!d.list.length)lines.push('暂无定量指标，待绑定。');
 for(const m of d.list){
 const z=evalMetric(m);
 lines.push('','**'+m.name+'**　'+goal(m)+'　·　'+z.status);
 for(const row of z.rows)lines.push(`- ${row.src.role} · ${row.name} · ${row.ref} · ${row.x==null?'待计算':num(row.x)+' '+row.u} · ${row.status}${row.delta!=null?'，余量 '+sign(row.delta)+(m.mode==='相对基线增幅'?'%':' '+row.u):''}${row.src.alt!=null&&row.src.refKey===row.ref?'，对算候选 '+row.src.alt+' '+row.u+'（'+row.src.altRef+'）':''}`)
 }
 }
 lines.push('','## 已采信运行索引（最近 10 条）');
 const refs=(S().runs||[]).filter(officialRun).slice(0,10);
 if(!refs.length)lines.push('当前没有已采信的正式运行。');
 for(const r of refs)lines.push(`- ${r.id} · ${node(r.node)?.name||r.node} · ${r.rev} · ${r.solver||'未附求解器'} · ${r.mesh||'未附网格'} · ${r.value||'未附读数'} · ${r.accepted?'已采信':'候选记录'}`);
 lines.push('','## 使用说明',(S().systemKey?'此报告采用演示数据。':'')+'验收时请核对几何、输入、单位、工况、求解器和实际结果文件。');
 return lines.join('\n')
}
function docData(k){
 const l=L();l.docs||={};
 if(!l.docs[k])l.docs[k]={kind:'md',body:k==='doc1'?'{{验证报告}}':'# '+(node(k)?.name||'设计说明')+'\n\n',version:1,changes:[],parent:node(k)?.parent||'engine'};
 return l.docs[k]
}
function resolveDoc(d){
 if(d.locked||d.kind!=='md')return d.body||'';
 const modal=node('modal')||node('capModal'),rid=node('modal')?'req1':'capModalReq',m=node(rid)&&reqData(rid).list[0];
 return d.body.replace(/\{\{(验证报告|一阶频率|当前设计|频率门限|分析结果:([A-Za-z0-9_-]+))\}\}/g,(_,key,analysisId)=>{
  if(key==='验证报告')return report()
  if(key==='当前设计')return reportRevision(d.parent)
  if(key==='一阶频率')return acceptedResult(modal)?.value||'暂无正式读数'
  if(key==='频率门限')return m?.unit==='Hz'?m.lo+' Hz':'暂无适用判据'
  const n=node(analysisId)
  if(!analyzable(n,d.parent))return '分析引用失效，请核对关联对象'
  const run=acceptedResult(n)
  return [objectLabel(n),n.rev,run?.id,run?.value||'暂无正式读数'].filter(Boolean).join(' · ')
 })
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
const externalMemo=new WeakMap();
async function addExternal(file,prior){
 if(!file)return;
 if(file.size>650*1024)return V.toast('离线样机仅预览 650 KB 以内的外部文件');
 const ext=file.name.split('.').pop().toLowerCase(),kind=({md:'md',txt:'md',csv:'csv',png:'image',jpg:'image',jpeg:'image',pdf:'pdf'})[ext];
 if(!kind)return V.toast('请选择 Markdown、TXT、CSV、PNG、JPEG 或 PDF');
 const origin=S();
 try{
  const bytes=await file.arrayBuffer(),hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(x=>x.toString(16).padStart(2,'0')).join('');
  if(S()!==origin)return;
  if(prior&&(prior.hash!==hash||prior.attachmentKind!==kind)){
   prior.mismatch=true;externalMemo.delete(prior);refresh();return V.toast('内容已变化，原始引用保留。请选择原文件或另建引用。')
  }
  const data=kind==='image'||kind==='pdf'?bytes:new TextDecoder().decode(bytes),key=prior?null:addDoc(file.name,{kind:'external',attachmentKind:kind,bytes:file.size,body:'',hash});
  const entry=prior||docData(key);
  externalMemo.set(entry,data);entry.mismatch=false;
  if(prior)refresh();else V.open('docs',key)
 }catch(err){V.toast('无法读取或校验所选内容，外部引用未改变。')}
}
function externalContent(el,d,n){
 const meta=`外部引用 · ${d.bytes} 字节 · SHA-256 ${d.hash?.slice(0,12)}…`;
 if(!externalMemo.has(d))return note(meta+'。'+(d.mismatch?'所选文件内容已变化。':'当前会话尚未关联原件。')+' 请重新选择并核对原文件。','warn');
 const data=externalMemo.get(d),kind=d.attachmentKind;
 const sub=note(meta+'。当前仅在内存中预览，重新打开页面后需重新定位。','info');
 if(kind==='md')return sub+`<div class="lib-mark">${markup(data)}</div>`;
 if(kind==='csv')return sub+csvBody(data);
 const url=URL.createObjectURL(new Blob([data],{type:kind==='pdf'?'application/pdf':'image/'+(n.name.toLowerCase().endsWith('.png')?'png':'jpeg')}));
 el._dispose=()=>URL.revokeObjectURL(url);
 return sub+(kind==='pdf'?`<iframe class="lib-pdf" title="外部 PDF 预览" src="${e(url)}"></iframe>`:`<img class="lib-preview" alt="外部图片预览" src="${e(url)}">`)
}
function download(text,mime,name){
 const a=document.createElement('a'),url=URL.createObjectURL(new Blob([text],{type:mime}));a.download=name.replace(/[<>:"/\\|?*]/g,'-');a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000)
}
function exportDoc(n,d,type){
 const text=resolveDoc(d),name=n.name+'-D'+d.version;
 if(type==='md')return download(text,'text/markdown;charset=utf-8',name+'.md');
 if(type==='csv')return download('\uFEFF'+text,'text/csv;charset=utf-8',n.name);
 const html=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>${e(n.name)}</title><style>body{max-width:810px;margin:3em auto;padding:0 24px;font:15px/1.75 system-ui,sans-serif;color:#213750;overflow-wrap:anywhere}h2{font-size:26px}h3{margin-top:24px}table{border-collapse:collapse;max-width:100%}th,td{border:1px solid #d1d9e6;padding:6px 12px;overflow-wrap:anywhere}th{background:#f6f8fa}p{margin:5px 0;white-space:pre-wrap}small{color:#58718b}h2,h3{break-after:avoid}p{break-inside:avoid}@page{size:A4;margin:20mm}</style><small>Vibe Engineering　·　${e(name)}　·　${d.locked?'固定版本':'当前内容副本'}</small>${markup(text)}</html>`;
 if(type==='html')return download(html,'text/html;charset=utf-8',name+'.html');
 const frame=document.createElement('iframe');frame.style.cssText='width:1px;height:1px;position:fixed;left:-20px;top:0;border:0';frame.onload=()=>{const w=frame.contentWindow;w.focus();w.print();setTimeout(()=>frame.remove(),45000)};frame.srcdoc=html;document.body.append(frame)
}
function addDoc(name,data){
 const key=id('doc');S().nodes.push({id:key,name,parent:data.parent||'engine',rev:'D1',type:'doc'});Object.assign(docData(key),data);log('docs','新增 '+name);return key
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
function importFile(file){
 if(!file)return;
 const ext=file.name.split('.').pop().toLowerCase(),k=({md:'md',txt:'md',csv:'csv',png:'image',jpg:'image',jpeg:'image',pdf:'pdf'})[ext];
 if(!k)return V.toast('请选择 Markdown、TXT、CSV、PNG、JPEG 或 PDF');
 if(file.size>650*1024)return V.toast('原型为浏览器本地存储，请选小于 650 KB 的演示附件');
 const reader=new FileReader(),origin=S(),parent=ownerOf();
 reader.onerror=()=>V.toast('文件读取失败');
 reader.onload=()=>{
 if(origin!==S())return V.toast('工程已切换，请重新导入');
 let text=String(reader.result);
 if(k==='pdf'||k==='image'){
 const prefix=k==='pdf'?'application/pdf':ext==='png'?'image/png':'image/jpeg';
 text='data:'+prefix+';base64,'+text.split(',').pop()
 }
 V.open('docs',addDoc(file.name,{parent,kind:k,body:text,imported:true,bytes:file.size}))
 };
 if(k==='pdf'||k==='image')reader.readAsDataURL(file);else reader.readAsText(file,'utf-8')
}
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
V.docs=(el,requested)=>{
 const l=L(),docs=asDoc();
 if(!docs.length){el.innerHTML=wrap('folder','工程资料','VibeFlow',btn('import','导入文件','upload')+btn('link','外部引用','link')+btn('new','新建文档','plus')+btn('newReport','生成报告','file-text','primary'),'<input type="file" hidden accept=".md,.csv,.txt,.png,.jpg,.jpeg,.pdf" data-import>'+note('还没有工程资料。可导入本地副本或新建 Markdown 文档。'));const file=$(el,'[data-import]');file.onchange=()=>file.dataset.mode==='link'?addExternal(file.files[0]):importFile(file.files[0]);on(el,k=>{if(k==='new')return newDoc();if(k==='newReport')return V.open('docs',addDoc('工程验证报告',{body:'{{验证报告}}',parent:'engine'}));file.dataset.mode=k;file.value='';file.click()});return}
 const n=docs.find(n=>n.id===requested)||docs[0],d=docData(n.id),edit=d.editing&&d.kind==='md'&&!d.locked,md=d.kind==='md',txt=resolveDoc(d);
 const rows=docs.map(x=>{const r=docData(x.id);return {id:x.id,label:objectLabel(x),icon:r.locked?'lock':r.kind==='image'?'image':r.kind==='csv'?'table':'file-text',sub:`D${r.version} · ${r.locked?'固定报告':r.kind==='external'?'外部引用':r.imported?'工程副本':r.body.includes('{{')?'动态引用':'工程文档'}${r.draft!=null?' · 草稿':''}`}});
 const content=d.kind==='external'?externalContent(el,d,n):edit?`<div class="lib-row lib-topgap">${btn('token','当前设计','','lib-chip')}${V.isExample()?btn('token','一阶频率','','lib-chip')+btn('token','频率门限','','lib-chip'):btn('reference','分析结果','','lib-chip')}${btn('token','验证报告','','lib-chip')}</div><textarea class="lib-editor" aria-label="Markdown 正文" maxlength="100000">${e(d.draft??d.body)}</textarea><div class="lib-small">插入动态引用后可跟随当前输入。草稿保存在本地，保存修订后更新正文。</div>`:md?`<div class="lib-mark">${markup(txt)}</div>`:d.kind==='csv'?csvBody(txt):d.kind==='image'&&/^data:image\/(png|jpeg);base64,/.test(txt)?`<img alt="${e(n.name)}" class="lib-preview" src="${e(txt)}">`:d.kind==='pdf'&&txt.startsWith('data:application/pdf;base64,')?`<iframe class="lib-pdf" title="PDF 预览" src="${e(txt)}"></iframe>`:'缺少内容';
 const tools=d.kind==='external'?btn('relink','重新定位','link','primary'):edit?btn('discard','放弃')+btn('save','保存修订','save','primary'):md?(d.locked?btn('copy','创建可编辑副本','copy'):btn('edit',d.draft!=null?'继续草稿':'编辑','pencil')+btn('lock','锁定报告','lock'))+btn('export','导出','download','primary'):btn('orig','下载副本','download');
 el.innerHTML=wrap('files','工程资料','VibeFlow / 文档与报告',btn('import','导入文件','upload')+btn('link','外部引用','link')+btn('new','新建文档','plus')+btn('newReport','生成报告','file-text','primary'),`<input type="file" hidden accept=".md,.csv,.txt,.png,.jpg,.jpeg,.pdf" data-import><div class="lib-panes">${pick(rows,n.id)}<article class="lib-paper"><div class="lib-work"><div><h2>${e(n.name)}</h2><div class="lib-small">D${d.version} · ${d.locked?'固定报告 · 只读':edit?'Markdown 草稿':d.kind==='external'?'外部引用 · 只读':d.imported?'工程副本':d.body.includes('{{')?'动态引用':'工程文档'} · ${e(objectLabel(node(d.parent)))}</div></div><div class="lib-row">${tools}</div></div>${d.locked?note(`锁定于 ${d.at}。原设计 ${d.design}，当时记录 ${d.ref||'未附'}。`,'info'):''}${content}
 <div class="lib-footer">${md&&!d.locked&&!edit?btn('extract','提取指标与参数','sparkles','lib-link'):''}${d.changes.length?btn('history','文档历史','history','lib-link'):''}<span class="lib-spacer"></span>${btn('req','工程需求','target','lib-link')}${!d.locked&&n.id==='doc1'?btn('cae','查看当前分析','arrow-up-right','lib-link'):''}</div></article></div>`);
 const file=$(el,'[data-import]');file.onchange=()=>file.dataset.mode==='import'?importFile(file.files[0]):addExternal(file.files[0],file.dataset.mode==='relink'?d:null);
 $(el,'[data-lib-pick]').onchange=ev=>V.open('docs',ev.target.value);
 if(edit)$(el,'textarea').oninput=ev=>{d.draft=ev.target.value;save()};
 on(el,(k,b)=>{
 if(k==='select')V.open('docs',b.dataset.id);
 if(k==='new')newDoc(d.parent);
 if(k==='copy')newDoc(d.parent,n.name+' · 副本',txt);
 if(k==='newReport')V.open('docs',addDoc('工程验证报告 '+(docs.length+1),{body:'{{验证报告}}',parent:'engine'}));
 if(['import','link','relink'].includes(k)){file.dataset.mode=k;file.value='';file.click()}
 if(k==='edit'){d.editing=true;refresh()}
 if(k==='token'||k==='reference'){
  const field=$(el,'textarea')
  const insert=key=>{
   field.setRangeText('{{'+key+'}}',field.selectionStart,field.selectionEnd,'end')
   field.focus();d.draft=field.value;save()
  }
  if(k==='token')return insert(b.textContent.trim())
  const choices=S().nodes.filter(x=>analyzable(x,d.parent))
  if(!choices.length)return V.toast('关联对象下没有可引用的分析，请先创建分析')
  form('引用分析结果',label('分析',`<select name="key">${choices.map(x=>option(x.id,objectLabel(x)+' · '+(acceptedResult(x)?.value||'暂无正式读数'))).join('')}</select>`),'插入引用',q=>{
   if(!analyzable(node(q.key),d.parent))return '分析已改变，请重新选择'
   return ()=>insert('分析结果:'+q.key)
  })
 }
 if(k==='discard'){d.editing=false;delete d.draft;refresh()}
 if(k==='save'){
 d.changes.unshift({v:d.version,body:d.body,at:time()});d.body=$(el,'textarea').value;delete d.draft;d.version++;n.rev='D'+d.version;d.editing=false;log('docs','保存 '+n.name+' '+n.rev);refresh()
 }
 if(k==='req'){
  const owner=ownerOf(d.parent)
  const related=n.id==='doc1'&&node('req1')||S().nodes.find(x=>x.type==='req'&&x.parent===owner)
  if(related)V.open('req',related.id);else newRequirement(owner)
 }
 if(k==='cae'){S().request='result';V.open('cae','modal')}
 if(k==='orig'){
 if(d.kind==='csv')exportDoc(n,d,'csv');
 else if(/^data:(application\/pdf|image\/(jpeg|png));base64,/.test(txt)){const a=document.createElement('a');a.href=txt;a.download=n.name;a.click()}
 }
 if(k==='export')form('导出当前文档',label('格式',`<select name="format">${option('md','Markdown · .md')+option('html','自包含 HTML · .html')+option('pdf','PDF · 使用系统打印另存')}</select>`)+note('按当前显示内容生成副本。需要固定引用时，请先锁定报告。'),'导出',q=>()=>exportDoc(n,d,q.format));
 if(k==='lock')form('固定当前报告',label('归档名称',inp('name',n.name+' · '+reportRevision(d.parent)+' · 归档','text','required'))+note('复制当前正文和已经解析的指标，另建只读记录。演示不复制真实的仿真场文件。'),'锁定副本',q=>{
 if(!q.name.trim())return '请填写名称';
 if(txt!==resolveDoc(d))return '来源已变化，请重新打开预览';
 const key=addDoc(q.name.trim(),{locked:true,body:txt,design:reportRevision(d.parent),parent:d.parent,at:new Date().toLocaleString('zh-CN'),ref:(S().runs||[]).filter(officialRun).slice(0,10).map(x=>x.id).join('、')});
 return ()=>V.open('docs',key)
 });
 if(k==='history')V.modal('文档修订记录',`<div class="lib-dialog">${d.changes.map(x=>`<details><summary>D${x.v} · ${e(x.at)}</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${e(x.body)}</pre></details>`).join('')}</div>`,()=>{});
 if(k==='extract'){
 const hits=txt.split('\n').map((v,i)=>[i+1,v.trim()]).filter(([,v])=>/[-+]?\d+(?:\.\d+)?\s*(Hz|MPa|GPa|Pa|kg|mm|kN|N|°C|℃|%)/i.test(v)).slice(0,12);
 if(!hits.length)return V.toast('未识别到含支持单位的数值，请先补充单位');
 form('提取候选 · 离线规则示例',label('候选类型',`<select name="target">${opts(['需求','材料','参数'])}</select>`)+label('来源原文',`<select name="idx">${hits.map(([i,v],j)=>option(String(j),'第 '+i+' 行 · '+v.slice(0,55))).join('')}</select>`)+note('需求保存到待复核条目，材料和参数保存为待复核资料。此处不会改写材料库、几何或求解输入。'),'保存待复核项',q=>{
 const [i,v]=hits[+q.idx];
 if(q.target!=='需求'){
  const title='待核对'+q.target+' · '+n.name;
  const key=addDoc(title,{parent:d.parent,body:'# '+title+'\n\n来源 '+n.name+' D'+d.version+' · 第 '+i+' 行\n\n'+v+'\n\n请核对原文、单位、适用对象与使用条件。尚未应用到工程。',origin:{id:n.id,version:d.version,line:i}});
  return ()=>V.open('docs',key)
 }
 const key=id('req');S().nodes.push({id:key,name:'待核对 · '+n.name,type:'req',parent:d.parent||'engine',rev:'V1',desc:`${n.name} D${d.version} · 第 ${i} 行　${v}`});reqData(key);return ()=>V.open('req',key)})
 }
 })
};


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
 const verb=live&&!p.plan&&!p.record?'查看范围':{off:'连接',on:'管理',fix:'修复',plan:'查看规划'}[s]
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
  const action=p.id==='cli'?B('pgAgent','打开 Agent','pri'):B('pgInstall','添加插件','pri')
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
  const entry=target&&plugs.find(p=>p.id===target||p.key===target);
  if(entry&&tab?.k==='plugins'&&tab.id===requested&&!seenPluginTabs.has(tab)&&!dialog.open){
   seenPluginTabs.add(tab);pgDetail(entry.id)
  }
 }
 if(live){
  center=V.pluginCenter(V,{el,dialog,B,pgMark,pgIntro,pgInfo,pgHint,pgDialog,dependencies,
   update(cards,message){
    plugs=[...cards,...builtins]
    $(el,'.pg-sub').textContent=message
    $(el,'.pg-results').innerHTML=pgResults()
    openRequested()
   }})
  center.load()
 }else openRequested()
};
})();
