// 演示队列只读取当前系统的节点、运行和作业。真实票据由独立服务管理。
import {same} from './mechanics-state.js'

export const enabled=j=>['running','queued'].includes(j.status)
const executable=n=>['analysis','plugin','doc','req'].includes(n?.type)
export const selectedCase=(s,n)=>n.cases?.find(c=>c.id===s.activeCase?.[n.id])||n.cases?.[0]
const data=(s,id)=>s.edges.filter(e=>e.kind==='data'&&e.b===id)
const find=(s,id)=>s.nodes.find(n=>n.id===id)
const snapshot=value=>JSON.parse(JSON.stringify(value))
const configVersion=(s,n)=>s.ceData?.configs?.[n.vtCaeKey||s.cae?.[n.id]?.key]?.version||1
const effectiveMesh=n=>n.kind?(n.mesh==='待重划'?'M6':n.mesh||'M5'):n.mesh

// 设置和依赖分别核对。作业 ID 只在原系统内解析，名称不参与匹配。
export function inputVersion(s,n) {
  const doc=s.lib?.docs?.[n.id],req=s.lib?.req?.[n.id]
  return snapshot({
    id:n.id,type:n.type,object:n.input||n.parent,kind:n.kind,rev:n.rev,snap:n.vtSnap,
    caseId:selectedCase(s,n)?.id,version:n.inputVersion,solver:n.solver,mesh:effectiveMesh(n),
    plugin:n.plugin,config:n.vtCaeKey||s.cae?.[n.id]?.key,
    doc:doc&&[doc.version,doc.kind,doc.sha256],requirements:req?.list,
    threshold:n.id==='req1'?s.threshold:undefined,
    edges:data(s,n.id).map(e=>{
      const src=find(s,e.a)
      return [e.a,e.port,e.sourceRev,src&&[src.rev,src.vtSnap,src.inputVersion,src.solver,
        selectedCase(s,src)?.id,configVersion(s,src),effectiveMesh(src),src.mappingIssue]]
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
    previous.rev===next.rev&&previous.vtSnap===next.vtSnap&&previous.extract===next.extract&&
    same(previous.trial,next.trial)&&same(dependencyIds(previous,jobs),dependencyIds(next,jobs))&&
    same(previous.version,next.version)&&same(previous.input,next.input)
}

function accepted(view,s,n) {
  if (!n.kind||!n.value||n.mappingIssue||n.counterpart||n.rev?.startsWith('草稿-'))return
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
  if (origin?.version&&!same(origin.version,inputVersion(s,n)))return
  if (r.key&&!r.sourceRun&&r.key!==view.fingerprint(n,s))return
  if (!r.key&&!r.sourceRun&&!r.demo&&(n.inputVersion||0)>0)return
  return {node:n.id,run:r.id,caseId:r.caseId,rev:r.rev,snap:r.vtSnap,value:r.value}
}

export function planDemo(view,s,ids,path) {
  const ordered=[],visiting=new Set(),visited=new Set(),reads=new Map()
  function visit(id) {
    if (visiting.has(id))throw Error('数据依赖存在循环，未提交')
    const n=find(s,id)
    if (visited.has(id)||!executable(n))return
    visiting.add(id)
    const inputs=[]
    for (const edge of data(s,id)) {
      const src=find(s,edge.a)
      if (!src)inputs.push({missing:edge.a})
      else if (!executable(src))inputs.push({node:src.id,rev:src.rev,snap:src.vtSnap})
      else {
        // 有上游连接的步骤须核对整条依赖链，单看它自己的值不足以证明输入有效。
        const saved=!ids.includes(src.id)&&!data(s,src.id).length&&accepted(view,s,src)
        if (saved)inputs.push(saved)
        else if (path||ids.includes(src.id))visit(src.id)
        else inputs.push({missing:src.name})
      }
    }
    visiting.delete(id)
    visited.add(id)
    reads.set(id,snapshot(inputs))
    ordered.push(n)
  }
  ids.forEach(visit)
  return {ordered,reads}
}

export function missingDependency(s,j) {
  for(const read of j.reads||[]) {
    if (read.run&&!s.runs.some(r=>r.id===read.run&&r.node===read.node&&r.accepted&&
        r.rev===read.rev&&r.vtSnap===read.snap&&r.caseId===read.caseId&&r.value===read.value))return read.node
  }
  for (const id of j.deps||[]) {
    const dep=s.jobs.find(x=>x.id===id)
    if (!dep)return id
    if (enabled(dep))continue
    if (dep.status!=='done'||!dep.output||dep.stage?.includes('仅归档'))return dep.name
    if (dep.kind&&!s.runs.some(r=>r.id===dep.run&&r.node===dep.node&&r.accepted&&
        r.rev===dep.rev&&r.vtSnap===dep.vtSnap&&r.caseId===dep.caseId&&r.key===dep.key&&r.value===dep.output))
      return dep.name+'（未采信）'
  }
}

// 反向查找仍在排队或执行的目标，未标记的旧作业按独立提交保留。
export function cancellation(jobs,clicked,selected) {
  const active=new Map(jobs.filter(enabled).map(j=>[j.id,j]))
  if (!active.has(clicked))return
  function ancestors(id,into=new Set()) {
    const job=active.get(id)
    if (!job||into.has(id))return into
    into.add(id)
    for (const dep of job.deps||[])ancestors(dep,into)
    return into
  }
  const roots=[...active.values()].filter(j=>j.requested!==false)
  const options=roots.filter(j=>ancestors(j.id).has(clicked))
  if (!options.length)options.push(active.get(clicked))
  const root=selected?options.find(j=>j.id===selected):options.find(j=>j.id===clicked)||options[0]
  if (!root)return
  const needed=new Set()
  for (const other of roots)if (other!==root)ancestors(other.id,needed)
  const stop=[],keep=[]
  for (const id of ancestors(root.id))(needed.has(id)?keep:stop).push(id)
  return {root:root.id,options:options.map(j=>j.id),stop,keep}
}
