import {same} from './mechanics-state.js'
import {enabled,selectedCase,inputVersion,planDemo,sameSubmission,missingDependency,cancellation} from './demo-job-paths.js'

(function(){
'use strict'
const V=window.VE,{esc:E,ico:I,node:N,button:B,modal:M,open:O,toast:T,close:C,render:R,date:D,uid:U}=V,$=id=>document.getElementById(id),S=()=>V.s
const btn=(k,t,i,c='btn')=>B(k,t,i,c)
const all=()=>Object.values(V.all()).flatMap(s=>s.jobs.map(j=>({s,j})))
const locate=id=>all().find(x=>x.j.id===id)
function finger(n,s){
 const key=n.vtCaeKey||s.cae[n.id]?.key
 return [n.rev,n.inputVersion||0,n.solver,s.ceData?.configs?.[key]?.version||0,n.mappingIssue||false,...(n.vtSnap?[n.vtSnap]:[])].join('|')
}
function target(s,j){
 const n=j.vtSnap&&V.vt?.jobTarget?V.vt.jobTarget(s,j):s.nodes.find(n=>n.id===j.node)
 return n&&!j.trial&&finger(n,s)===j.key&&(!j.version||same(j.version,inputVersion(s,n)))?n:null
}
const spec=j=>[V.vt?.labels?.(j.rev)||j.rev,j.input?.geometry?.rib!=null?j.input.geometry.rib+' mm':'',j.submittedAt||j.time].filter(Boolean).join(' · ')
const fmt=j=>({running:'运行中',queued:'排队',failed:'失败',canceled:'已取消',blocked:'待处理',done:'完成',stopped:'已中断'})[j.status]
const activeJobs=()=>all().filter(x=>enabled(x.j))
V.fingerprint=finger
const sim=(n,s)=>{if(n.exampleValue)return n.exampleValue
if(n.kind&&!s.systemKey)return ''
let rib=s.cadVersions.find(x=>x.rev===n.rev)?.rib??s.rib,d=rib-4
return ({模态分析: n.id==='engmode'?'318 Hz':(638+d*27+(n.solver==='Abaqus'?2:0))+' Hz',静力分析:(174-12*d)+' MPa',屈曲分析:'3.8 倍',谐响应分析:'0.12 mm',瞬态动力学:'0.26 mm',非线性力学:'0.63 mm',稳态传热:'65 °C',瞬态传热:'84 °C',热应力分析:'132 MPa',疲劳分析:'1580000 次'})[n.kind]||'演示输出'}
function queue(list,path=false,extract=false,trial=null){
 const s=S(),plan=U('batch'),ids=[...new Set([list].flat())],skip=[],used=new Map()
 let graph
 try{graph=planDemo(V,s,ids,path)}catch(error){return T(error.message)}
 if(!graph.ordered.length)return T('请运行分析、工具或下游资料节点')
 for(const n of graph.ordered){
  const part=n.kind&&V.vt?.owner(n)
  if(!trial&&part&&V.vt.part(part)&&!V.vt.checkpoint(part))return T(n.name+' · 无法保存本次 CAD 输入')
 }
 for(const n of graph.ordered){
  const id=n.id,condition=selectedCase(s,n),reads=graph.reads.get(id)
  const reasons=[...(V.check?.(id)||[])]
  if(n.kind&&!s.systemKey)reasons.push('当前系统没有演示结果。实算请使用本机计算服务。')
  if(condition?.historic||s.activeCase?.[id]&&s.activeCase[id] !== (condition?.id||'default'))
   reasons.push('工况只读或已变化，请切回可编辑工况')
  if(n.mappingIssue||trial?.missing&&id==='stress')reasons.push('请重新指定 H04 支承')
  if(n.kind&&s.enabled.Gmsh===false&&n.mesh==='待重划')reasons.push('需启用 Gmsh 重新网格化')
  if(n.type==='plugin'&&s.enabled[n.plugin||n.name]===false)reasons.push('请启用插件')
  for(const read of reads)if(read.missing)reasons.push('缺少上游有效输入 · '+read.missing)
  const deps=[...new Set(s.edges.filter(e=>e.kind==='data'&&e.b===id&&used.has(e.a)).map(e=>used.get(e.a)))]
  const job={id:U('J'),node:id,name:n.name,plan,requested:ids.includes(id),path,reads,deps,
   caseId:condition?.id,rev:n.rev,kind:n.kind,solver:condition?.solver||n.solver||n.type,
   output:n.type==='doc'?'已更新':n.type==='req'?'已检查':sim(n,s),
   progress:extract?82:0,extract,time:D(),input:{caseName:condition?.name,object:n.input,revision:n.rev,
    kind:n.kind,solver:n.solver,mesh:n.mesh==='待重划'?'M6':n.mesh||'M5',config:n.kind?V.caeTemplate?.(id):undefined}}
  if(n.kind){
   const f=V.freezeAnalysis?.(id)
   if(f){f.mesh=job.input.mesh;f.caseId??=job.caseId;job.input=f;job.caseId=f.caseId}
  }
  job.key=finger(n,s)
  job.version=inputVersion(s,n)
  job.submittedAt=job.time
  if(n.kind&&n.vtSnap&&!trial){
   job.vtSnap=job.input.vtSnap=n.vtSnap
   job.counterpart=!!n.counterpart
   if(job.input.geometry)job.input.geometry.vtSnap=n.vtSnap
  }
  if(trial){
   if(job.input.geometry)Object.assign(job.input.geometry,{rib:trial.rib,revision:trial.rev})
   job.trial=structuredClone(trial);job.rev=trial.rev;job.name+=' · 试算';job.input.revision=trial.rev
   job.input.trial=job.trial;job.input.mesh='试算网格'
   job.output=sim({...n,rev:trial.rev},{...s,rib:trial.rib})
  }
  job.input=JSON.parse(JSON.stringify(job.input))
  const missing=missingDependency(s,job)
  if(missing)reasons.push('缺少上游有效输出 · '+missing)
  const existing=!reasons.length&&s.jobs.find(j=>sameSubmission(j,job,s.jobs)&&(
   enabled(j)||!job.requested&&!j.kind&&j.status==='done'&&s.jobs.some(x=>enabled(x)&&x.deps?.includes(j.id))))
  if(existing){
   if(job.requested)existing.requested=true
   if(path)existing.path=true
   skip.push(n.name+' 已共享原任务')
   used.set(id,existing.id)
   continue
  }
  job.stage=reasons[0]||'等待调度'
  job.status=reasons.length?'blocked':'queued'
  if(reasons.length)job.output=''
  s.jobs.unshift(job);used.set(id,job.id)
  if(!trial&&!n.value)n.status=reasons.length?'待复核':'已排队'
 }
 s.log.push(D()+'　提交演示任务 '+used.size+' 项，复用 '+skip.length+' 项');C();V.jobsShown=true;R()
 if(skip.length)T(skip.join('，'))
}
function finish(s,j,n){
j.progress=100;j.status='done';j.stage='归档完成'
// A design switch can leave this job attached to a hidden workspace. A new CAD
// snapshot leaves only the immutable record as a destination for its output.
const current=!!n,orphan=j.vtSnap&&V.vt?.jobTarget(s,j)===null
const latest=orphan&&V.caeVersionAt?.(j.node,j.vtSnap,s)
const first=orphan&&(!latest||latest===j.input.configVersion)&&!s.runs.some(r=>r.accepted&&V.vtSameInput(r,j))
const accepted=!!(!j.trial&&!j.counterpart&&!n?.counterpart&&!j.rev?.startsWith('草稿-')&&(current?!n.value:first))
if(j.kind){
const r={id:U('RUN-').toUpperCase(),node:j.node,caseId:j.caseId,rev:j.rev,vtSnap:j.vtSnap,submittedAt:j.submittedAt,solver:j.solver,mesh:j.input.mesh,value:j.output,time:D(),input:structuredClone(j.input),accepted,key:j.key}
s.runs.unshift(r);j.run=r.id
if(accepted&&n)n.vtRun=r.id
if(j.trial||j.rev?.startsWith('草稿-'))j.stage='草稿试算 · 仅归档'
else if(!current)j.stage='已有新输入 · 仅归档'
else if(!accepted)j.stage='对照运行 · 未替换'
}
if(current&&!j.trial){if(accepted||n.counterpart)n.value=n.type==='doc'?'已更新':n.type==='req'?'已检查':j.output
if(n.cases?.[0]&&accepted)Object.assign(n.cases[0],{rev:n.rev,value:n.value})
n.status=j.rev?.startsWith('草稿-')?'试算完成':'已完成';if(n.kind)n.mesh=j.input.mesh}
s.log.push(D()+'　'+j.name+' · '+j.stage)
}
function tick(){
let config=S().jobsConfig,free=Math.min(config.max,config.cpu,Math.floor(config.mem/2))-all().filter(x=>x.j.status==='running').length,refresh=false,done=[]
let arr=activeJobs().sort((a,b)=>(b.j.priority||0)-(a.j.priority||0)||a.j.id.localeCompare(b.j.id))
if(!arr.length)return
for(let {j,s} of arr){
let n=target(s,j)
if(!n&&!j.trial&&!j.vtSnap){
 j.status='blocked';j.stage='输入变化，请复核';j.output=''
 refresh=refresh||s===S()
 continue
}
if(j.status==='queued'){
const missing=missingDependency(s,j)
if(missing){
 j.status='blocked';j.stage='缺少上游有效输出 · '+missing;j.output=''
 if(n&&!n.value)n.status='待复核'
 refresh=refresh||s===S()
 continue
}
if(s.paused||free<=0)continue
let up=j.deps.map(id=>s.jobs.find(t=>t.id===id))
if(up.some(enabled))continue
if(up.length)j.received=up.map(x=>({node:x.node,job:x.id,run:x.run,rev:x.rev,caseId:x.caseId,value:x.output}))
j.status='running';free--;if(n&&!n.value&&!j.trial)n.status='运行中'
}
j.progress+=j.extract?9:12
j.stage=j.progress<21?'冻结输入':j.progress<40?'检查 / 划分网格':j.progress<80?'求解 · 第 '+Math.floor(j.progress/12)+' 步':'提取指标'
if(!j.kind)j.stage=j.progress<80?'处理数据':'写入输出'
if(j.fail&&j.progress>=80){j.status='failed';j.stage='提取失败 · 示例';if(n&&!n.value&&!j.trial)n.status='提取失败';done.push(j);refresh=true}
else if(j.progress>=100){finish(s,j,n);done.push(j);refresh=refresh||s===S()}
}
V.save()
if(refresh&&!$('vedlg').open&&!document.activeElement.matches('input,textarea,[contenteditable=true]')&&!document.getElementById('pquery'))R()
else{jobRender();V.views().forEach(el=>el._tick?.())}
if(done.length&&config.notify)T('本机作业 · '+done.length+' 项结束'+(done.some(j=>j.status==='failed')?'，含失败项':'，可查看输出'))
}
function jobs(){C();V.jobsShown=!V.jobsShown;jobRender();if(V.jobsShown)V.tickets?.refresh()}
function jobRender(){
const layer=$('jlayer'),s=S(),arr=all(),run=arr.filter(x=>x.j.status==='running').length,wait=arr.filter(x=>x.j.status==='queued').length
const real=V.tickets,dispatch=V.scheduler?.status
const count=key=>real?.count(key)||0
const failures=count('failed')+count('interrupted')+count('incomplete')
if($('vejobstatus'))$('vejobstatus').textContent=`${run+count('running')+count('starting')} 运行 · ${wait+count('queued')} 排队`+
 (s.paused?(real?' · 演示暂停派发':' · 暂停派发'):'')+(V.scheduler?(!dispatch?' · 调度待核实':dispatch.paused?' · 实算暂停派发':''):'')+(failures?' · '+failures+' 异常':'')+(real?.unavailable?' · 实机状态待核实':'')
if(!V.jobsShown){layer.innerHTML='';return}
let cfg=s.jobsConfig
layer.innerHTML=`<div class="ve-job ve-job-head"><b>本机作业</b><span class="ve-sub">${real?'实算 '+(count('running')+count('starting'))+' / '+(V.scheduler?dispatch?.max_running??'—':1)+' · 演示 '+run+' / '+cfg.max:`${run} / ${cfg.max} 并发　${cfg.cpu} 核　${cfg.mem} GB · 演示`}</span><span class="ve-fill"></span>${real?.launch()||''}${B('pause',real?(s.paused?'继续演示派发':'暂停演示派发'):(s.paused?'继续派发':'暂停派发'),s.paused?'play':'pause')}${V.scheduler?B('dispatchPrefs','实算调度','settings-2'):''}${B('prefs',V.scheduler?'演示资源':'资源','settings-2')}${B('jobs','','x')}</div>`+(real?.rows()||'')+(arr.sort((a,b)=>Number(enabled(b.j))-Number(enabled(a.j))||(b.j.priority||0)-(a.j.priority||0)).map(({j,s:t})=>`<div class="ve-job"><div class="ve-job-name ve-ellipsis"><b>${E(j.name)}</b><br><small class="ve-sub" title="${E(t.nodes[0].name)} · ${E(spec(j))}">${E(j.kind?spec(j):t.nodes[0].name)}</small></div><span class="${j.status==='done'?'ve-chip':j.status==='blocked'||j.status==='failed'?'ve-red':'ve-tag'}">${fmt(j)}</span><progress max="100" value="${j.progress}"></progress><span class="ve-sub">${E(j.stage)} ${j.progress}%</span><div class="ve-fill"></div>${B('monitor:'+j.id,'监控','chart-line')}${j.status==='queued'?B('priority:'+j.id,'置顶','arrow-up'):''}${enabled(j)?B('canceljob:'+j.id,'取消','square'):j.status==='done'?B('output:'+j.id,'查看输出','arrow-right','ve-blue'):B('retry:'+j.id,j.status==='failed'?'重试提取':'重新检查','rotate-ccw')}${t===s?B('goto:'+j.node,'定位','locate'):''}</div>`).join('')||(real?.hasRows?'':`<div class="ve-note">尚无任务。${N('modal')?btn('trial','运行自由模态演示','play'):btn('new','新建分析','plus')}</div>`))
if($('livejob'))monitorData($('livejob').dataset.id)
}
function monitorData(id){
const pair=locate(id)
if(!pair)return
const {s,j}=pair
const rows=(j.deps||[]).map(key=>{
 const up=s.jobs.find(x=>x.id===key)
 const input=j.received?.find(r=>r.job===key)
 return up?[up.name,up.id,fmt(up),up.stage,input?.run,input?.value].filter(Boolean).join(' · '):key+' · 缺失'
})
for(const r of j.reads||[])rows.push(r.missing?'缺少输入 · '+r.missing:[r.node,r.rev,r.run,r.value].filter(Boolean).join(' · '))
const dependencies=rows.length?'<h4>本次上游输入</h4><ul>'+rows.map(row=>'<li>'+E(row)+'</li>').join('')+'</ul>':''
let p=Math.min(8,Math.floor(j.progress/12)),v=$('livejob')
v.innerHTML=`<div class="ve-row"><b>${fmt(j)} · ${E(j.stage)}</b><span class="ve-fill"></span>${j.progress}%</div><svg viewBox="0 0 410 93" width="100%"><path d="M8 4V84H400 M8 45H400" stroke="#dbe4f3" fill="none"/><polyline points="${[0,1,2,3,4,5,6,7,8].slice(0,p+1).map((x,i)=>`${i*47+10},${82-72*Math.pow(.61,i)}`).join(' ')}" stroke="#315df6" stroke-width="2.3" fill="none"/></svg><div class="ve-sub">示例残差趋势 · 步 ${p} / 8 · 无真实收敛含义</div><pre class="ve-codebox">${E(j.solver)}　${E(spec(j))}\n${E(j.id)}　${E(j.input.mesh)}\n${E(j.stage)}\n${j.progress>=60?'中间场可预览，未作为判据':'等待可读场数据'}</pre>${dependencies}${j.progress>=60&&j.kind?`<img src="${V.img('result')}" style="height:135px;object-fit:contain;width:100%" alt="示例结果">`:''}<div class="ve-note">Agent · ${j.status==='failed'?'检查字段与单位后单独重试提取，原求解输出保留。':j.status==='blocked'?'请先处理上方阻塞项再重试。':'本页演示阶段、日志和预览。只有完整且匹配当前输入的运行可进入判定。'}</div>${enabled(j)&&!j.extract&&j.kind?btn('fail:'+id,j.fail?'已安排提取失败':'演练提取失败','flask-conical'):''}`
}
function prefs(){
let c=S().jobsConfig
M('本机运行偏好',`<div class="ve-note">所有工程共享演示资源上限。按每项至少 1 核、2 GB 控制派发，不中断在运行的任务。</div>`+[['max','同时运行上限',8],['cpu','CPU 核数上限',128],['mem','内存上限 / GB',512]].map(([k,t,m])=>`<label class="ve-field">${t}<input type="number" min="${k==='mem'?2:1}" max="${m}" id="p${k}" value="${c[k]}"></label>`).join('')+`<p><label><input type="checkbox" id="pnotify" ${c.notify?'checked':''}> 合并通知</label></p><p><label><input type="checkbox" id="ptray" ${c.tray?'checked':''}> 正式版关闭窗口后转入托盘</label></p><div class="ve-sub">演示任务会在浏览器关闭时暂停。本机实算由服务独立执行，关闭工作页不会停止求解。</div><div class="ve-act"><button class="primary" id="saveprefs">保存偏好</button></div>`,()=>{$('saveprefs').onclick=()=>{let x={notify:$('pnotify').checked,tray:$('ptray').checked}
for(let k of ['max','cpu','mem']){let e=$('p'+k);if(!e.reportValidity()||!e.value)return;x[k]=+e.value}
V.db().config=x;for(let s of Object.values(V.all()))s.jobsConfig=x;C();jobRender();V.save()}})
}
function samerun(j){let n=N(j.node);return !!n&&!j.trial&&j.key===finger(n,S())&&n.vtRun===j.run&&n.value}
function retry(j){
 const n=N(j.node),s=S()
 if(!n)return T('来源已移除')
 if(j.status==='failed'&&j.vtSnap){
  if(s.jobs.some(k=>enabled(k)&&k.node===j.node&&k.key===j.key&&k.caseId===j.caseId&&k.vtSnap===j.vtSnap&&same(k.input,j.input)))return T('本次输入已在执行')
  // Extraction consumes the original solver output even after switching T.
  const item={...structuredClone(j),id:U('J'),retryOf:j.id,requested:true,time:D(),plan:U('batch'),progress:82,extract:true,fail:false,status:'queued',stage:'等待重试提取',deps:[]}
  s.jobs.unshift(item);V.jobsShown=true;R();return
 }
 if(j.vtSnap&&n.vtSnap!==j.vtSnap)return T('请先切回 '+spec(j)+'，再重新检查')
 if(j.status==='failed'&&j.key!==finger(n,s))return T('输入已变化，请从当前设置重新提交')
 queue(j.node,!!j.path,j.status==='failed',j.trial)
}
function cancelDemo(id){
 const pair=locate(id)
 if(!pair)return
 const {s,j}=pair,job=key=>s.jobs.find(x=>x.id===key)
 const initial=cancellation(s.jobs,id)
 if(!initial)return
 const label=key=>{
  const task=job(key)
  return [task.name,task.input?.caseName,task.rev,task.id].filter(Boolean).join(' · ')
 }
 const apply=impact=>{
  if(locate(id)?.s!==s||!same(impact,cancellation(s.jobs,id,impact.root))){
   C();T('执行路径已变化，请重新核对取消范围。');return
  }
  const stopped=impact.stop.map(job)
  for(const task of stopped){task.status='canceled';task.stage='已取消 · 演示路径';task.output=''}
  for(const task of stopped){
   const n=target(s,task)
   if(n&&!n.value&&!s.jobs.some(x=>enabled(x)&&x.node===task.node))n.status='已取消'
  }
  job(impact.root).requested=false
  s.log.push(D()+'　取消路径 '+label(impact.root)+'　停止 '+impact.stop.join('、')+'　保留 '+impact.keep.join('、'))
  C();V.save();R()
 }
 if(!j.path&&j.status==='queued'&&!j.deps?.length&&initial.options.length===1&&!initial.keep.length)return apply(initial)
 const listing=keys=>keys.length?keys.map(k=>'<li>'+E(label(k))+'</li>').join(''):'<li>无</li>'
 M('取消演示路径','<p>'+E(s.nodes[0].name)+' · '+E(j.stage)+'</p><label class="ve-field">取消目标<select data-demo-target>'+
  initial.options.map(k=>'<option value="'+E(k)+'">'+E(label(k))+'</option>').join('')+
  '</select></label><div data-demo-impact></div><div class="ve-act">'+B('close','返回','','btn')+
  '<button class="primary" data-demo-cancel>确认取消路径</button></div>',body=>{
   const select=body.querySelector('[data-demo-target]'),button=body.querySelector('[data-demo-cancel]')
   select.value=initial.root
   const show=()=>{
    const impact=cancellation(s.jobs,id,select.value)
    const panel=body.querySelector('[data-demo-impact]')
    button.disabled=!impact
    if(!impact){panel.textContent='该路径已变化，请重新打开。';return}
    panel.innerHTML='<b>将停止</b><ul>'+listing(impact.stop)+'</ul><b>其他目标仍需，继续执行</b><ul>'+listing(impact.keep)+
     '</ul><p class="ve-sub">已完成的运行与原有读数保留。取消的路径不会生成新输出。</p>'
    button.onclick=()=>apply(impact)
   }
   select.onchange=show;show()
  },560)
}
function inSystem(id,fn){let pair=locate(id);if(!pair)return
if(pair.s!==S())V.cmd('sys:'+Object.keys(V.all()).find(k=>V.all()[k]===pair.s));fn(pair.j)}
Object.assign(V,{jobs,run:ids=>queue(ids),tryDraft:(ids,trial)=>queue(ids,false,false,trial),runTo:id=>queue(id,true),jobRender,clock:()=>setInterval(tick,930)})
Object.assign(V.actions,{jobs,prefs,dispatchPrefs:()=>V.scheduler?.open(),trial:()=>queue('modal'),pause:()=>{let p=!S().paused;for(let s of Object.values(V.all()))s.paused=p;V.save();jobRender()},
priority:id=>{locate(id).j.priority=Date.now();V.save();jobRender()},
monitor:id=>M('作业监控 · '+locate(id).j.name,`<div id="livejob" data-id="${id}"></div>`,()=>monitorData(id),560),
fail:id=>{let j=locate(id).j;j.fail=true;V.save();monitorData(id)},
canceljob:cancelDemo,
output:id=>inSystem(id,j=>{V.jobsShown=false;if(j.kind&&j.run&&!samerun(j)){jobRender();if(j.vtSnap&&V.vt?.inspectRun)V.vt.inspectRun(j.run);else V.actions.record(j.run);return}if(j.kind){S().request='result';O('cae',j.node)}else V.selectTarget(j.node)}),
retry:id=>inSystem(id,retry)
})
})();
