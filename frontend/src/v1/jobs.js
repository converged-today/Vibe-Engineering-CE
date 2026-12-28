import {same} from './mechanics-state.js'
import {hostHint} from './host-guard.js'
import {accepted,enabled,selectedCase,inputVersion,planDemo,sameSubmission,missingDependency,cancellation,
 demoSystem,demoJob,demoNode,preparationInput,attachPreparation,demoRetry,appendRetry,waitingForRetry,rawMatches} from './demo-job-paths.js'
import {pending} from './job-path-plan.js'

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
const fmt=j=>j.waiting&&j.status==='blocked'?'等待上游':({running:'运行中',queued:'排队',failed:'失败',canceled:'已取消',blocked:'待处理',done:'完成',stopped:'已中断'})[j.status]
const runnable=(s,j)=>demoSystem(V,s)&&demoJob(s,j)
const activeJobs=()=>all().filter(({s,j})=>enabled(j)&&runnable(s,j))
V.fingerprint=finger
const sim=(n,s)=>{if(n.exampleValue)return n.exampleValue
if(n.kind&&!s.systemKey)return ''
let rib=s.cadVersions.find(x=>x.rev===n.rev)?.rib??s.rib,d=rib-4
return ({模态分析: n.id==='engmode'?'318 Hz':(638+d*27+(n.solver==='Abaqus'?2:0))+' Hz',静力分析:(174-12*d)+' MPa',屈曲分析:'3.8 倍',谐响应分析:'0.12 mm',瞬态动力学:'0.26 mm',非线性力学:'0.63 mm',稳态传热:'65 °C',瞬态传热:'84 °C',热应力分析:'132 MPa',疲劳分析:'1580000 次'})[n.kind]||'演示输出'}
function queue(list,path=false,trial=null){
 const s=S(),plan=U('batch'),ids=[...new Set([list].flat())],skip=[],used=new Map()
 let graph
 try{graph=planDemo(V,s,ids,path)}catch(error){return T(error.message)}
 if(!graph.ordered.length)return T('请运行分析、工具或下游资料节点')
 if(!demoSystem(V,s)||graph.ordered.some(n=>!demoNode(s,n))){
  const message=V.session?.hasModels?'请在分析工作页核对输入、冻结并确认运行。':'尚未配置求解器。请在本机配置中查看接入步骤。'
  // 自建系统保留不可执行的提示行，禁止冻结、模拟或传递外部输入。
  if(!s.systemKey&&!s.recoveredFrom)for(const n of graph.ordered.filter(n=>ids.includes(n.id)&&demoNode(s,n))){
   s.jobs.unshift({id:U('J'),node:n.id,name:n.name,status:'blocked',stage:message,progress:0,output:'',input:{},demo:false})
  }
  V.jobsShown=true;R();return T?.(message)
 }
 for(const n of graph.ordered){
  const part=n.kind&&V.vt?.owner(n)
  if(!trial&&part&&V.vt.part(part)&&!V.vt.checkpoint(part))return T(n.name+' · 无法保存本次 CAD 输入')
 }
 for(const n of graph.ordered){
  const id=n.id,condition=selectedCase(s,n),reads=graph.reads.get(id)
  const reasons=[...(V.check?.(id)||[])]
  const issue=V.flowInputIssue?.(s,n)
  if(issue)reasons.push(issue)
  if(condition?.historic||condition?.readOnly||condition&&condition!==n.cases[0]||s.activeCase?.[id]&&s.activeCase[id] !== (condition?.id||'default'))
   reasons.push('工况只读或已变化，请切回可编辑工况')
  if(n.mappingIssue||trial?.missing&&id==='stress')reasons.push('请重新指定 H04 支承')
  if(n.kind&&s.enabled.Gmsh===false&&n.mesh==='待重划')reasons.push('需启用 Gmsh 重新网格化')
  if(n.type==='plugin'&&s.enabled[n.plugin||n.name]===false)reasons.push('请启用插件')
  for(const read of reads)if(read.missing)reasons.push('缺少上游有效输入 · '+read.missing)
  const deps=graph.deps.get(id).map(source=>used.get(source))
  const job={id:U('J'),demo:true,command:'job.submit',node:id,name:n.name,plan,requested:ids.includes(id),path,reads,deps,
   caseId:condition?.id,rev:n.rev,kind:n.kind,solver:condition?.solver||n.solver||n.type,
   output:'',demoValue:n.type==='doc'?'已更新':n.type==='req'?'已检查':sim(n,s),
   progress:0,extract:false,time:D(),input:{caseName:condition?.name,object:n.input,revision:n.rev,
    kind:n.kind,solver:n.solver,mesh:n.mesh==='待重划'?'M6':n.mesh||'M5',config:n.kind?V.caeTemplate?.(id):undefined}}
  if(n.kind){
   const f=V.freezeAnalysis?.(id)
   if(f){f.mesh=job.input.mesh;f.caseId??=job.caseId;job.input=f;job.caseId=f.caseId}
  }
  job.key=finger(n,s)
  job.version=inputVersion(s,n)
  job.ticket=job.id
  job.inputId=U('INPUT-')
  job.attemptNo=1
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
   job.demoValue=sim({...n,rev:trial.rev},{...s,rib:trial.rib})
  }
  job.input=JSON.parse(JSON.stringify(job.input))
  if(n.kind)job.preparationInput=preparationInput(s,job)
  const missing=missingDependency(s,job)
  if(missing){
   job.waiting=!reasons.length&&waitingForRetry(s,job)
   reasons.push('缺少上游有效输出 · '+missing)
  }
  const matches=j=>demoJob(s,j)&&sameSubmission(j,job,s.jobs)
  let existing=(!reasons.length||job.waiting)&&s.jobs.find(j=>matches(j)&&(
   pending(j)||!job.requested&&!j.kind&&j.status==='done'&&s.jobs.some(x=>enabled(x)&&x.deps?.includes(j.id))))
  // 补齐上游时优先读取这次已成功求解的产物，不为失败的读取另开求解。
  if(!existing&&!job.requested&&!reasons.length){
   const previous=s.jobs.find(matches)
   // 非叶分析须在上游票据或原运行逐一匹配之后才能复用。
   if(previous?.status==='done'&&previous.kind&&previous.run&&accepted(V,s,n)?.run===previous.run)
    existing=previous
   if(previous?.status==='failed'){
    const retry=demoRetry(s,previous)
    if(retry?.command==='result.extract')existing=appendRetry(s,previous,retry,U,D())
    else {used.set(id,previous.id);continue}
   }
  }
  if(existing){
   if(job.requested)existing.requested=true
   if(path&&pending(existing))existing.path=true
   skip.push(n.name+' 已共享原任务')
   used.set(id,existing.id)
   continue
  }
  job.stage=reasons[0]||'等待调度'
  job.status=reasons.length?'blocked':'queued'
  if((!reasons.length||job.waiting)&&n.kind)attachPreparation(s,job,U)
  s.jobs.unshift(job);used.set(id,job.id)
  if(!trial&&!n.value)n.status=reasons.length?'待复核':'已排队'
 }
 s.log.push(D()+'　提交演示任务 '+used.size+' 项，复用 '+skip.length+' 项');C();V.jobsShown=true;R()
 if(skip.length)T(skip.join('，'))
}
function finish(s,j,n){
j.progress=100;j.status='done';j.stage='归档完成';j.output=j.demoValue
// A design switch can leave this job attached to a hidden workspace. A new CAD
// snapshot leaves only the immutable record as a destination for its output.
const current=!!n,orphan=j.vtSnap&&V.vt?.jobTarget(s,j)===null
const latest=orphan&&V.caeVersionAt?.(j.node,j.vtSnap,s)
const first=orphan&&(!latest||latest===j.input.configVersion)&&!s.runs.some(r=>r.accepted&&V.vtSameInput(r,j))
const accepted=!!(!j.trial&&!j.counterpart&&!n?.counterpart&&!j.rev?.startsWith('草稿-')&&(current?!n.value:first))
if(j.kind){
const r={id:j.run,ticket:j.ticket,attemptNo:j.attemptNo,extractionId:j.extractionId,source:'demo',node:j.node,caseId:j.caseId,rev:j.rev,vtSnap:j.vtSnap,submittedAt:j.submittedAt,solver:j.solver,mesh:j.input.mesh,value:j.output,time:D(),input:structuredClone(j.input),accepted,key:j.key}
s.runs.unshift(r)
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
function failStep(s,j,n,stage,code){
 const solve=stage==='solve'
 j.status='failed'
 j.failure={stage,code,retryable:code==='TEMPORARY_RESOURCE'||code==='READER_FAILED'}
 j.stage=(solve?'求解失败':'提取失败')+' · 演示 · '+(solve?(code==='TEMPORARY_RESOURCE'?'临时资源不足':'未收敛'):'求解已完成')
 if(n&&!n.value&&!j.trial)n.status=solve?'求解失败':'提取失败'
 s.log.push(D()+'　'+j.id+' · '+j.run+' · '+j.stage)
}
function tick(){
const arr=activeJobs().sort((a,b)=>(b.j.priority||0)-(a.j.priority||0)||a.j.id.localeCompare(b.j.id))
if(!arr.length)return
const config=S().jobsConfig,done=[]
let free=Math.min(config.max,config.cpu,Math.floor(config.mem/2))-arr.filter(x=>x.j.status==='running').length,refresh=false
for(let {j,s} of arr){
let n=target(s,j)
if(j.extract&&(!rawMatches(j)||!s.jobs.some(x=>x.id===j.retryOf&&x.status==='failed'&&
   rawMatches(x)&&same(x.raw,j.raw)))){
 j.status='blocked';j.stage='原始输出缺失或身份不符，无法重试提取';refresh=true;continue
}
if(!n&&!j.trial&&!j.vtSnap&&!j.extract){
 j.status='blocked';j.stage='输入变化，请复核';j.output=''
 refresh=refresh||s===S()
 continue
}
if(j.status==='queued'){
const missing=!j.extract&&missingDependency(s,j)
if(missing){
 j.status='blocked';j.stage='缺少上游有效输出 · '+missing;j.output=''
 j.waiting=waitingForRetry(s,j)
 if(n&&!n.value)n.status='待复核'
 refresh=refresh||s===S()
 continue
}
if(s.paused||free<=0)continue
let up=j.extract?[]:j.deps.map(id=>s.jobs.find(t=>t.id===id))
if(up.some(enabled))continue
if(up.length)j.received=up.map(x=>({node:x.node,job:x.id,run:x.run,rev:x.rev,caseId:x.caseId,value:x.output}))
if(j.preparation&&!j.extract){
 const step=s.demoPreparations?.find(x=>x.id===j.preparation)
 if(!step||!same(step.identity,j.preparationInput)||!same(step.identity,preparationInput(s,j))||!['queued','done'].includes(step.status)){
  j.status='blocked';j.stage='网格准备身份不符';refresh=true;continue
 }
 if(step.status==='queued'){
  step.status='done';step.starts++;step.time=D()
  s.log.push(step.time+'　演示网格准备 '+step.id+' · '+step.identity.mesh)
 }
}
j.status='running';free--;if(n&&!n.value&&!j.trial)n.status='运行中'
}
j.progress+=j.extract?9:12
j.stage=j.progress<40?(j.preparation?'已复用网格 · 核对输入':'核对冻结输入'):j.progress<80?'求解 · 第 '+Math.floor(j.progress/12)+' 步':'提取指标'
if(j.kind&&!j.extract&&j.progress>=40&&!j.run){
 j.run=U('RUN-').toUpperCase()
 s.log.push(D()+'　演示求解 '+j.ticket+' · '+j.attemptNo+' · '+j.run)
}
if(j.kind&&j.progress>=80&&!j.extractionId){
 if(j.failSolve&&!j.extract){
  failStep(s,j,n,'solve',j.failSolve===true?'TEMPORARY_RESOURCE':j.failSolve)
  done.push(j);refresh=true;continue
 }
 if(!j.extract){
  j.artifactId=U('DEMO-RAW-')
  j.raw={run:j.run,ticket:j.ticket,inputId:j.inputId,attemptNo:j.attemptNo,
   artifactId:j.artifactId,input:structuredClone(j.input),version:structuredClone(j.version),
   key:j.key,node:j.node,caseId:j.caseId,snap:j.vtSnap}
 }
 j.extractionId=U('EXT-')
 j.extractNo=(j.extractNo||0)+1
 s.log.push(D()+'　演示提取 '+j.run+' · '+j.extractionId)
}
if(!j.kind)j.stage=j.progress<80?'处理数据':'写入输出'
if(j.kind&&j.fail&&j.progress>=80){failStep(s,j,n,'extract','READER_FAILED');done.push(j);refresh=true}
else if(j.progress>=100){finish(s,j,n);done.push(j);refresh=refresh||s===S()}
}
V.save()
if(refresh&&!$('vedlg').open&&!document.activeElement.matches('input,textarea,[contenteditable=true]')&&!document.getElementById('pquery'))R()
else{jobRender();V.views().forEach(el=>el._tick?.())}
if(done.length&&config.notify)T('演示作业 · '+done.length+' 项结束'+(done.some(j=>j.status==='failed')?'，含失败项':'，可查看输出'))
}
if(typeof document!=='undefined')$('jlayer')?.addEventListener?.('dblclick',event=>{
 if(event.target.closest('button, input, select, a, [data-ve]'))return
 const row=event.target.closest('[data-real-job],[data-demo-job]')
 if(row?.dataset.realJob)V.tickets?.original(row.dataset.realJob)
 else if(row?.dataset.demoJob&&locate(row.dataset.demoJob))V.actions.monitor(row.dataset.demoJob)
})
function jobs(){C();V.jobsShown=!V.jobsShown;jobRender();if(V.jobsShown)V.tickets?.refresh()}
function jobAction(s,j){
 if(!runnable(s,j))return ''
 if(pending(j))return B('canceljob:'+j.id,'取消','square')
 if(j.status==='done')return B('output:'+j.id,'查看输出','arrow-right','ve-blue')
 if(j.status==='blocked'&&!j.extract)return B('retry:'+j.id,'重新检查','rotate-ccw')
 const plan=j.status==='failed'&&demoRetry(s,j)
 return plan?B('retry:'+j.id,plan.command==='job.retry'?'重试求解':'重试提取','rotate-ccw'):''
}
function jobRender(){
const layer=$('jlayer'),s=S(),arr=all(),run=arr.filter(x=>x.j.status==='running').length,wait=arr.filter(x=>x.j.status==='queued').length
const real=V.tickets,dispatch=V.scheduler?.status
const count=key=>real?.count(key)||0
const failures=arr.filter(x=>x.j.status==='failed'&&!x.s.jobs.some(y=>y.retryOf===x.j.id)).length+count('failed')+count('interrupted')+count('incomplete')
const footer=$('vejobstatus'),host=real?.host||V.scheduler?.host
if(footer){
 footer.title=host?.hint||''
 footer.textContent=(real?'实算 '+(count('running')+count('starting'))+' 运行 · '+count('queued')+' 排队'+
   (run+wait?' · 演示 '+run+' 运行 · '+wait+' 排队':''):`${run} 运行 · ${wait} 排队`)+
 (host?.active?' · 请保持本机服务运行':'')+(count('unknown')?' · '+count('unknown')+' 待核实':'')+
 (s.paused?(real?' · 演示暂停派发':' · 暂停派发'):'')+(V.scheduler?(!dispatch?' · 调度待核实':dispatch.paused?' · 实算暂停派发':''):'')+(failures?' · '+failures+' 异常':'')+(real?.unavailable?' · 实机状态待核实':'')+(dispatch?.startup_hold?' · 旧票据待核实':'')
}
if(!demoSystem(V,s)){
 if(footer&&!real)footer.textContent='未配置求解器'
 if(!V.jobsShown){layer.innerHTML='';return}
 const hint=real?'完成预检查并冻结输入后，在分析工作页确认运行。':'尚未接入本机求解器。可继续准备设计、资料和分析条件。'
 const status=real?('实算 '+(count('running')+count('starting'))+' 运行 · '+count('queued')+' 排队'):''
 layer.innerHTML=`<div class="ve-job ve-job-head"><b>本机作业</b><span class="ve-sub">${status}</span><span class="ve-fill"></span>${real?.launch()||''}${V.scheduler?B('dispatchPrefs','实算调度','settings-2'):''}${B('setup','本机配置','settings-2')}${B('jobs','','x')}</div>`+
  (real?.rows()||'')+(real?.hasRows?'':`<div class="ve-note">${hint}</div>`)
 return
}
if(!V.jobsShown){layer.innerHTML='';return}
let cfg=s.jobsConfig
layer.innerHTML=`<div class="ve-job ve-job-head"><b>本机作业</b><span class="ve-sub">${real?'实算 '+(count('running')+count('starting'))+' / '+(V.scheduler?dispatch?.max_running??'—':1)+' · 演示 '+run+' / '+cfg.max:`${run} / ${cfg.max} 并发　${cfg.cpu} 核　${cfg.mem} GB · 演示`}</span><span class="ve-fill"></span>${real?.launch()||''}${B('pause',real?(s.paused?'继续演示派发':'暂停演示派发'):(s.paused?'继续派发':'暂停派发'),s.paused?'play':'pause')}${V.scheduler?B('dispatchPrefs','实算调度','settings-2'):''}${B('prefs',V.scheduler?'演示资源':'资源','settings-2')}${B('jobs','','x')}</div>`+(real?.rows()||'')+(arr.sort((a,b)=>Number(enabled(b.j))-Number(enabled(a.j))||(b.j.priority||0)-(a.j.priority||0)).map(({j,s:t})=>`<div class="ve-job" data-demo-job="${E(j.id)}"><div class="ve-job-name ve-ellipsis"><b>${j.demo?'演示 · ':''}${E(j.name)}</b><br><small class="ve-sub" title="${E(t.nodes[0].name)} · ${E(spec(j))}">${E(j.kind?spec(j):t.nodes[0].name)}</small></div><span class="${j.status==='done'?'ve-chip':j.status==='blocked'||j.status==='failed'?'ve-red':'ve-tag'}">${fmt(j)}</span><progress max="100" value="${j.progress}"></progress><span class="ve-sub">${E(j.stage)} ${j.progress}%</span><div class="ve-fill"></div>${B('monitor:'+j.id,'监控','chart-line')}${j.status==='queued'?B('priority:'+j.id,'置顶','arrow-up'):''}${jobAction(t,j)}${t===s?B('goto:'+j.node,'定位','locate'):''}</div>`).join('')||(real?.hasRows?'':`<div class="ve-note">尚无任务。${N('modal')?btn('trial','运行自由模态演示','play'):btn('new','新建分析','plus')}</div>`))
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
if(j.preparation){
 const prep=s.demoPreparations?.find(x=>x.id===j.preparation)
 rows.unshift('网格准备 '+j.preparation+' · '+(prep?fmt(prep)+' · 执行 '+prep.starts+' 次':'缺失'))
}
const identity=[j.ticket&&'演示票据 '+j.ticket,j.run&&'求解尝试 '+j.attemptNo+' · '+j.run,
 j.extractionId&&'提取 '+j.extractNo+' · '+j.extractionId,j.retryOf&&'重试来源 '+j.retryOf].filter(Boolean).join('\n')
const plan=j.status==='failed'&&demoRetry(s,j)
const note=j.status==='failed'?(plan?.command==='result.extract'?'原求解输出保留，可单独重试提取。':
 plan?'仅重试本次求解，保留已完成项。':'请核对失败记录，当前步骤不可重试。'):
 j.waiting?'等待上游重试，缺失结果不计入报告。':j.status==='blocked'?'请先处理上方阻塞项。':'本页为演示数据，不用于工程判定。'
const inject=runnable(s,j)&&enabled(j)&&j.kind&&!j.extract&&!j.extractionId
const dependencies=rows.length?'<h4>本次上游输入</h4><ul>'+rows.map(row=>'<li>'+E(row)+'</li>').join('')+'</ul>':''
let p=Math.min(8,Math.floor(j.progress/12)),v=$('livejob')
v.innerHTML=`<div class="ve-row"><b>${fmt(j)} · ${E(j.stage)}</b><span class="ve-fill"></span>${j.progress}%</div><svg viewBox="0 0 410 93" width="100%"><path d="M8 4V84H400 M8 45H400" stroke="#dbe4f3" fill="none"/><polyline points="${[0,1,2,3,4,5,6,7,8].slice(0,p+1).map((x,i)=>`${i*47+10},${82-72*Math.pow(.61,i)}`).join(' ')}" stroke="#315df6" stroke-width="2.3" fill="none"/></svg><div class="ve-sub">示例残差趋势 · 步 ${p} / 8 · 无真实收敛含义</div><pre class="ve-codebox">${E(j.solver)}　${E(spec(j))}\n${E(j.id)}　${E(j.input?.mesh||'')}\n${E(identity)}\n${E(j.stage)}\n${j.progress>=60?'中间场可预览，未作为判据':'等待可读场数据'}</pre>${dependencies}${j.progress>=60&&j.kind?`<img src="${V.img('result')}" style="height:135px;object-fit:contain;width:100%" alt="示例结果">`:''}<div class="ve-note">演示 · ${note}</div>${inject?btn('fail:'+id,j.fail?'已安排提取失败':'演练提取失败','flask-conical')+btn('failSolve:'+id,j.failSolve?'已安排求解失败':'演练求解失败','flask-conical'):''}`
}
function injectFailure(id,solve){
 const pair=locate(id)
 if(!pair||!runnable(pair.s,pair.j))return
 const j=pair.j
 if(!enabled(j)||!j.kind||j.extract||j.extractionId)return
 j.failSolve=solve;j.fail=!solve;V.save()
 if($('livejob'))monitorData(id)
}
function prefs(){
let c=S().jobsConfig
M('本机运行偏好',`<div class="ve-note">所有工程共享演示资源上限。按每项至少 1 核、2 GB 控制派发，不中断在运行的任务。</div>`+[['max','同时运行上限',8],['cpu','CPU 核数上限',128],['mem','内存上限 / GB',512]].map(([k,t,m])=>`<label class="ve-field">${t}<input type="number" min="${k==='mem'?2:1}" max="${m}" id="p${k}" value="${c[k]}"></label>`).join('')+`<p><label><input type="checkbox" id="pnotify" ${c.notify?'checked':''}> 合并通知</label></p><div class="ve-sub">演示任务会在浏览器关闭时暂停。${hostHint}</div><div class="ve-act"><button class="primary" id="saveprefs">保存偏好</button></div>`,()=>{$('saveprefs').onclick=()=>{let x={notify:$('pnotify').checked,tray:c.tray}
for(let k of ['max','cpu','mem']){let e=$('p'+k);if(!e.reportValidity()||!e.value)return;x[k]=+e.value}
V.db().config=x;for(let s of Object.values(V.all()))s.jobsConfig=x;C();jobRender();V.save()}})
}
function samerun(j){let n=N(j.node);return !!n&&!j.trial&&j.key===finger(n,S())&&n.vtRun===j.run&&n.value}
function retry(j){
 const s=S(),n=N(j.node)
 if(!n||!runnable(s,j))return T('来源已移除或不属于当前演示系统')
 if(j.status==='blocked'&&!j.waiting&&!j.extract)return queue(j.node,!!j.path,j.trial)
 const plan=demoRetry(s,j)
 if(!plan)return T('本步骤不可重试，请核对失败原因、原始输出及重试次数')
 if(plan.command==='job.retry'&&(target(s,j)!==n||V.flowInputIssue?.(s,n)||missingDependency(s,j)||V.check?.(n.id)?.length||
    j.input.schema&&V.freezeAnalysis&&!same(V.freezeAnalysis(n.id),j.input)||
    !same(j.preparationInput,preparationInput(s,j))||s.enabled[j.solver]===false))
  return T('冻结输入、上游或环境已变化，请重新检查后提交')
 if(s.jobs.some(k=>enabled(k)&&sameSubmission(k,j,s.jobs)))return T('本次输入已在执行')
 appendRetry(s,j,plan,U,D())
 V.jobsShown=true;V.save();R()
}
function cancelDemo(id){
 const pair=locate(id)
 if(!pair)return
 const {s,j}=pair,job=key=>s.jobs.find(x=>x.id===key)
 if(!runnable(s,j))return
 const impactFor=root=>cancellation(s.jobs.filter(x=>demoJob(s,x)),id,root)
 const initial=impactFor()
 if(!initial)return
 const label=key=>{
  const task=job(key)
  return [task.name,task.input?.caseName,task.rev,task.id].filter(Boolean).join(' · ')
 }
 const apply=impact=>{
  if(locate(id)?.s!==s||!runnable(s,j)||!same(impact,impactFor(impact.root))){
   C();T('执行路径已变化，请重新核对取消范围。');return
  }
  const stopped=impact.stop.map(job)
  for(const task of stopped){task.status='canceled';task.stage='已取消 · 演示路径'+(task.version?.type==='doc'?' · 报告结果缺失':'');task.output=''}
  for(const task of stopped){
   const n=target(s,task)
   if(n&&!n.value&&!s.jobs.some(x=>enabled(x)&&x.node===task.node))n.status='已取消'
  }
  for(const {id,remaining} of impact.preparations){
   const step=s.demoPreparations?.find(x=>x.id===id)
   if(!remaining.length&&step?.status==='queued')step.status='canceled'
  }
  job(impact.root).requested=false
  s.log.push(D()+'　取消路径 '+label(impact.root)+'　停止 '+impact.stop.join('、')+'　保留 '+impact.keep.join('、'))
  C();V.save();R()
 }
 if(!j.path&&j.status==='queued'&&!j.deps?.length&&initial.options.length===1&&!initial.keep.length&&!initial.preparations.some(p=>p.remaining.length))return apply(initial)
 const listing=keys=>keys.length?keys.map(k=>'<li>'+E(label(k))+'</li>').join(''):'<li>无</li>'
 M('取消演示路径','<p>'+E(s.nodes[0].name)+' · '+E(j.stage)+'</p><label class="ve-field">取消目标<select data-demo-target>'+
  initial.options.map(k=>'<option value="'+E(k)+'">'+E(label(k))+'</option>').join('')+
  '</select></label><div data-demo-impact></div><div class="ve-act">'+B('close','返回','','btn')+
  '<button class="primary" data-demo-cancel>确认取消路径</button></div>',body=>{
   const select=body.querySelector('[data-demo-target]'),button=body.querySelector('[data-demo-cancel]')
   select.value=initial.root
   const show=()=>{
    const impact=impactFor(select.value)
    const panel=body.querySelector('[data-demo-impact]')
    button.disabled=!impact
    if(!impact){panel.textContent='该路径已变化，请重新打开。';return}
    panel.innerHTML='<b>将停止</b><ul>'+listing(impact.stop)+'</ul><b>其他目标仍需，继续执行</b><ul>'+listing(impact.keep)+
     '</ul>'+impact.preparations.filter(p=>p.remaining.length).map(p=>'<p>共享网格准备 '+E(p.id)+' 仍由以下作业使用</p><ul>'+listing(p.remaining)+'</ul>').join('')+
     '<p class="ve-sub">已完成的运行与原有读数保留。取消的路径不会生成新输出。</p>'
    button.onclick=()=>apply(impact)
   }
   select.onchange=show;show()
  },560)
}
function inSystem(id,fn){let pair=locate(id);if(!pair)return
if(pair.s!==S())V.cmd('sys:'+Object.keys(V.all()).find(k=>V.all()[k]===pair.s))
if(pair.s===S())fn(pair.j)}
Object.assign(V,{jobs,run:ids=>queue(ids),tryDraft:(ids,trial)=>queue(ids,false,trial),runTo:id=>queue(id,true),jobRender,clock:()=>setInterval(tick,930)})
Object.assign(V.actions,{jobs,prefs,dispatchPrefs:()=>V.scheduler?.open(),trial:()=>queue('modal'),pause:()=>{let p=!S().paused;for(let s of Object.values(V.all()))s.paused=p;V.save();jobRender()},
priority:id=>{locate(id).j.priority=Date.now();V.save();jobRender()},
monitor:id=>M('作业监控 · '+locate(id).j.name,`<div id="livejob" data-id="${id}"></div>`,()=>monitorData(id),560),
fail:id=>injectFailure(id,false),failSolve:id=>injectFailure(id,true),
canceljob:cancelDemo,
output:id=>inSystem(id,j=>{V.jobsShown=false;if(j.kind&&j.run&&!samerun(j)){jobRender();if(j.vtSnap&&V.vt?.inspectRun)V.vt.inspectRun(j.run);else V.actions.record(j.run);return}if(j.kind){S().request='result';O('cae',j.node)}else V.selectTarget(j.node)}),
retry:id=>inSystem(id,retry)
})
})();
