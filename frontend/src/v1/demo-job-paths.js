// 演示队列只读取当前系统的节点、运行和作业。真实票据由独立服务管理。
import {same} from './mechanics-state.js'
import {enabled,planPaths,sharedPreparation,retryPlan} from './job-path-plan.js'
export {enabled,cancellation} from './job-path-plan.js'
const executable=n=>['analysis','plugin','doc','req'].includes(n?.type)
export const selectedCase=(s,n)=>n.cases?.find(c=>c.id===s.activeCase?.[n.id])||n.cases?.[0]
const data=(s,id)=>s.edges.filter(e=>e.kind==='data'&&e.b===id)
const find=(s,id)=>s.nodes.find(n=>n.id===id)
const snapshot=value=>JSON.parse(JSON.stringify(value))
const configVersion=(s,n)=>s.ceData?.configs?.[n.vtCaeKey||s.cae?.[n.id]?.key]?.version||1
const caseVersion=(s,n)=>{
  const c=selectedCase(s,n)
  return c&&[c.id,c.rev,c.version,c.inputVersion,c.strategyId,c.solver,c.mesh,c.historic]
}
const effectiveMesh=n=>n.kind?(n.mesh==='待重划'?'M6':n.mesh||'M5'):n.mesh

// 设置和依赖分别核对。作业 ID 只在原系统内解析，名称不参与匹配。
export function inputVersion(s,n) {
  const doc=s.lib?.docs?.[n.id],req=s.lib?.req?.[n.id]
  return snapshot({
    system:s.systemKey,project:s.projectId,id:n.id,type:n.type,object:n.input||n.parent,kind:n.kind,rev:n.rev,snap:n.vtSnap,
    caseId:selectedCase(s,n)?.id,condition:caseVersion(s,n),strategy:n.strategyId,version:n.inputVersion,solver:n.solver,mesh:effectiveMesh(n),
    plugin:n.plugin,config:n.vtCaeKey||s.cae?.[n.id]?.key,
    doc:doc&&[doc.version,doc.kind,doc.sha256],requirements:req?.list,
    threshold:n.id==='req1'?s.threshold:undefined,
    edges:data(s,n.id).map(e=>{
      const src=find(s,e.a)
      return [e.a,e.port,e.sourceRev,e.sourcePort,e.targetPort,e.caseId,e.sourceCaseId,e.targetCaseId,src&&[src.rev,src.vtSnap,src.inputVersion,src.solver,
        caseVersion(s,src),configVersion(s,src),effectiveMesh(src),src.mappingIssue]]
    })
  })
}

// 同一上游在排队时以作业号引用，完成并采信后可按原运行引用。
function dependencyIds(job,jobs) {
  const ids=new Set(job.deps),reads=[]
  for(const read of job.reads||[]) {
    const source=read.run&&jobs.find(x=>x.node===read.node&&x.status==='done'&&x.run===read.run&&
      x.output===read.value&&x.rev===read.rev&&x.caseId===read.caseId&&x.vtSnap===read.snap)
    if(source)ids.add(source.id)
    else reads.push(read)
  }
  return [[...ids].sort(),reads]
}

export function sameSubmission(previous,next,jobs=[]) {
  return previous.node===next.node&&previous.key===next.key&&previous.caseId===next.caseId&&
    previous.rev===next.rev&&previous.vtSnap===next.vtSnap&&same(previous.preparationInput,next.preparationInput)&&
    same(previous.trial,next.trial)&&same(dependencyIds(previous,jobs),dependencyIds(next,jobs))&&
    same(previous.version,next.version)&&same(previous.input,next.input)
}

export function accepted(view,s,n) {
  if (!demoNode(s,n)||!n.kind||!n.value||n.mappingIssue||n.counterpart||n.rev?.startsWith('草稿-'))return
  const c=selectedCase(s,n)
  if (c?.historic||c&&c!==n.cases[0]||s.activeCase?.[n.id]&&s.activeCase[n.id]!==(c?.id||'default'))return
  const latest=s.jobs.find(j=>j.node===n.id&&!j.trial&&j.rev===n.rev&&j.vtSnap===n.vtSnap&&j.caseId===c?.id)
  // 失败、排队或取消后保留界面上的历史读数，但它不能作为本次路径的结果。
  if (latest&&latest.status!=='done')return
  const r=s.runs.find(r=>r.node===n.id&&r.accepted&&!r.trial&&!r.frozen&&!r.input?.trial&&
    (!n.vtRun||n.vtRun===r.id)&&r.rev===n.rev&&r.vtSnap===n.vtSnap&&r.caseId===c?.id&&
    r.solver===n.solver&&r.value===n.value&&(!r.input?.analysisId||r.input.analysisId===n.id)&&
    (!r.input?.object||r.input.object===(n.input||n.parent))&&(!r.input?.caseId||r.input.caseId===c?.id)&&
    (!view.vtCompatible||view.vtCompatible(r)))
  if (!r||n.mesh&&n.mesh!==r.mesh||!r.sourceRun&&configVersion(s,n)!==(r.input?.configVersion||1))return
  const origin=s.jobs.find(j=>j.run===r.id)
  if (origin?.version&&(!same(origin.version,inputVersion(s,n))||
      !same(origin.preparationInput,preparationInput(s,origin))))return
  if (r.key&&!r.sourceRun&&r.key!==view.fingerprint(n,s))return
  if (!r.key&&!r.sourceRun&&!r.demo&&(n.inputVersion||0)>0)return
  return {node:n.id,run:r.id,caseId:r.caseId,rev:r.rev,snap:r.vtSnap,value:r.value}
}

export function planDemo(view,s,ids,path) {
  const targets=ids.filter(id=>executable(find(s,id)))
  const steps=planPaths(targets,s.edges,edge=>{
    const src=find(s,edge.a),dst=find(s,edge.b)
    if(!src)return {missing:edge.a}
    if(edge.sourceRev&&edge.sourceRev!==src.rev||
       edge.sourceCaseId&&edge.sourceCaseId!==selectedCase(s,src)?.id||
       edge.targetCaseId&&edge.targetCaseId!==selectedCase(s,dst)?.id)
      return {missing:src.name+'（绑定版本或工况已变化）'}
    if(!executable(src))return {node:src.id,rev:src.rev,snap:src.vtSnap}
    // 有上游连接的步骤须检查整条依赖链，不能仅凭屏幕读数判断已完成。
    const saved=!ids.includes(src.id)&&!data(s,src.id).length&&accepted(view,s,src)
    if(saved)return saved
    if(!path&&!ids.includes(src.id))return {missing:src.name}
  })
  return {ordered:steps.map(step=>find(s,step.id)),
    reads:new Map(steps.map(step=>[step.id,snapshot(step.reads)])),
    deps:new Map(steps.map(step=>[step.id,step.deps]))}
}

export function missingDependency(s,j) {
  for(const read of j.reads||[]) {
    if(read.missing)return read.missing
    if(read.run&&!demoNode(s,find(s,read.node)))return read.node
    if (read.run&&!s.runs.some(r=>r.id===read.run&&r.node===read.node&&r.accepted&&
        r.rev===read.rev&&r.vtSnap===read.snap&&r.caseId===read.caseId&&r.value===read.value))return read.node
  }
  for (const id of j.deps||[]) {
    const dep=s.jobs.find(x=>x.id===id)
    if (!dep)return id
    if (!demoJob(s,dep))return dep.name+'（来源不符）'
    if (enabled(dep))continue
    if (dep.status!=='done'||!dep.output||dep.stage?.includes('仅归档'))return dep.name
    if (dep.kind&&!s.runs.some(r=>r.id===dep.run&&r.node===dep.node&&r.accepted&&
        r.rev===dep.rev&&r.vtSnap===dep.vtSnap&&r.caseId===dep.caseId&&r.key===dep.key&&r.value===dep.output))
      return dep.name+'（未采信）'
  }
}

// 目录身份和提交时的来源均须匹配。恢复副本、外部网格及其工况不能进入示例时钟。
export function demoSystem(view,s) {
  const key=s.systemKey
  if(!key||s.recoveredFrom||view.all()[key]!==s)return false
  return view.isExample?view.isExample(key):!!window.VE_PARTS?.[key]
}

export function demoNode(s,n) {
  const c=n&&selectedCase(s,n)
  return !!n&&![n,c].some(x=>x?.externalMesh||x?.externalBinding||x?.externalCase||x?.externalSubmissions?.length)
}

export function demoJob(s,j) {
  return j.demo===true&&!!j.version&&j.version.system===s.systemKey&&j.version.project===s.projectId&&
    demoNode(s,find(s,j.node))
}

export function preparationInput(s,j) {
  const mesh=s.ceData?.meshes?.find(m=>m.id===j.input.mesh)
  if(!mesh?.input||!j.input.meshInfo||j.input.meshInfo.id!==mesh.id||j.trial)return
  const {object,revision,geometry}=j.input
  return snapshot({system:s.systemKey,project:s.projectId,object,revision,snap:j.vtSnap,
    instance:geometry?.instancePath,bodies:geometry?.bodies,mesh:mesh.id,recipe:mesh.input,
    bindings:j.version.edges.filter(([id])=>!find(s,id)?.kind),
    tools:j.deps.filter(id=>!s.jobs.find(x=>x.id===id)?.kind)})
}

export function attachPreparation(s,j,uid) {
  const identity=j.preparationInput
  if(!identity)return
  const steps=s.demoPreparations??=[]
  let step=sharedPreparation(steps,identity)
  if(!step){
    step={id:uid('PREP-'),identity:structuredClone(identity),status:'queued',starts:0}
    steps.push(step)
  }
  j.preparation=step.id
}

export function waitingForRetry(s,j) {
  return j.deps.some(id=>s.jobs.some(x=>x.id===id&&(x.status==='failed'||x.status==='blocked'&&x.waiting)))
}

export function rawMatches(j) {
  const raw=j.raw
  return !!raw?.artifactId&&raw.artifactId===j.artifactId&&raw.run===j.run&&raw.ticket===j.ticket&&
    raw.attemptNo===j.attemptNo&&raw.inputId===j.inputId&&same(raw.input,j.input)&&same(raw.version,j.version)&&
    raw.key===j.key&&raw.node===j.node&&raw.caseId===j.caseId&&raw.snap===j.vtSnap
}

export function demoRetry(s,j) {
  if(!demoJob(s,j))return
  const plan=retryPlan(s.jobs,j.id)
  if(!plan)return
  if(plan.command==='result.extract'&&!rawMatches(j))return
  if(plan.command==='job.retry'&&j.trial)return
  return plan
}

export function appendRetry(s,j,plan,uid,time) {
  const extract=plan.command==='result.extract'
  const item={...structuredClone(j),id:uid('J'),retryOf:j.id,time,command:plan.command,
    progress:extract?82:0,extract,status:'queued',stage:extract?'等待重试提取':'等待重试求解'}
  for(const key of ['failure','fail','failSolve','extractionId'])delete item[key]
  if(!extract){
    delete item.run
    item.attemptNo++
  }
  s.jobs.unshift(item)
  for(const id of plan.resume){
    const child=s.jobs.find(x=>x.id===id)
    if(!demoJob(s,child))continue
    child.deps=child.deps.map(dep=>dep===j.id?item.id:dep)
    child.status='queued'
    child.stage='等待上游重试'
    delete child.waiting
  }
  return item
}
