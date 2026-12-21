// 计划只处理调用方提供的冻结引用，不读取工作台、不领取票据或派发任务。
import {same} from './mechanics-state.js'

// resolve 返回已有输入（含明确的缺项），或返回 undefined 表示必须执行来源步骤。
export function planPaths(targets,edges,resolve) {
  const incoming=new Map(),ordered=[],visiting=new Set(),planned=new Map()
  for(const edge of edges)if(edge.kind==='data'){
    if(!incoming.has(edge.b))incoming.set(edge.b,[])
    incoming.get(edge.b).push(edge)
  }
  function visit(id) {
    if(visiting.has(id))throw Error('数据依赖存在循环，未提交')
    if(planned.has(id))return
    visiting.add(id)
    const deps=new Set(),reads=[]
    for(const edge of incoming.get(id)||[]){
      const input=resolve(edge)
      if(input!==undefined)reads.push(input)
      else {visit(edge.a);deps.add(edge.a)}
    }
    visiting.delete(id)
    const step={id,deps:[...deps],reads}
    planned.set(id,step)
    ordered.push(step)
  }
  targets.forEach(visit)
  return ordered
}

// 网格引用与离散配方属于准备步骤，载荷、求解策略和提取配置属于各消费者。
export function sharedPreparation(steps,identity) {
  if(!identity?.system||!identity.object||!identity.revision||!identity.mesh||!identity.recipe)return
  return steps.find(step=>['queued','done'].includes(step.status)&&same(step.identity,identity))
}

export const enabled=j=>['running','queued'].includes(j.status)
export const pending=j=>enabled(j)||j.status==='blocked'&&j.waiting===true

// 反向查找目标，未标记的旧作业按独立提交保留。等待重试的消费者仍持有依赖。
export function cancellation(jobs,clicked,selected) {
  const active=new Map(jobs.filter(pending).map(j=>[j.id,j]))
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
  const preparations=[...new Set(stop.map(id=>active.get(id).preparation).filter(Boolean))]
    .map(id=>({id,remaining:[...active.values()].filter(j=>j.preparation===id&&!stop.includes(j.id)).map(j=>j.id)}))
  return {root:root.id,options:options.map(j=>j.id),stop,keep,preparations}
}

// 一次显式重试预算分别应用于求解和读取。读取失败不能降级为重算。
export function retryCommand(job) {
  if(job.status!=='failed'||job.failure?.retryable!==true||!job.run||!job.ticket||!job.inputId)return
  const {stage,code}=job.failure
  if(stage==='solve'&&code==='TEMPORARY_RESOURCE'&&job.attemptNo===1&&!job.raw&&!job.extractionId)
    return 'job.retry'
  if(stage==='extract'&&code==='READER_FAILED'&&job.extractNo===1&&job.extractionId&&
     job.raw?.run===job.run&&job.raw.ticket===job.ticket&&job.raw.attemptNo===job.attemptNo&&
     job.raw.inputId===job.inputId&&job.raw.artifactId)return 'result.extract'
}

// 仅重新检查尚未启动、因该失败而等待的步骤。无关、取消及预检失败的步骤不进入计划。
export function retryPlan(jobs,id) {
  const source=jobs.find(j=>j.id===id)
  if(!source||jobs.some(j=>j.retryOf===id))return
  const command=retryCommand(source)
  if(!command)return
  const affected=new Set([id]),resume=[]
  for(const key of affected)for(const job of jobs){
    if(affected.has(job.id)||!job.deps?.includes(key))continue
    if(job.status!=='queued'&&!(job.status==='blocked'&&job.waiting))continue
    affected.add(job.id)
    resume.push(job.id)
  }
  return {command,resume}
}
