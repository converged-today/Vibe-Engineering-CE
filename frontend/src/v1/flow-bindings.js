// Flow 数据关系只定义输入依赖。确认时不触发工具、采信结果或更改归属。
import {demoNode,inputVersion,planDemo,selectedCase} from './demo-job-paths.js'
import {pending} from './job-path-plan.js'

const find=(s,id)=>s.nodes.find(n=>n.id===id&&!n.standalone)
const reject=message=>{throw Error(message)}
const stale='对象、版本、工况或连接已变化，请重新预览'
const geometric=n=>['assembly','part'].includes(n?.type)
const active=(s,n)=>s.jobs.some(j=>j.node===n.id&&pending(j))
const purpose={geometry:'参与几何',prestress:'预应力',stress:'应力结果',temperature:'温度场',
  modes:'模态基',metric:'结果指标',evidence:'分析依据'}
const multi=input=>['metric','evidence'].includes(input)
const port=(type,unit,name=type)=>({name,type,unit})

function outputs(n){
  if(n.type==='plugin')return n.manifest?.outputs||[]
  if(n.type==='req')return [port('verdict','1')]
  if(geometric(n))return [port('geometry',n.unit||'mm')]
  if(n.type!=='analysis')return []
  const fields=[]
  if(/静力|热应力/.test(n.kind))fields.push(port('stress','MPa'))
  if(/传热/.test(n.kind))fields.push(port('temperature','°C'))
  if(/模态/.test(n.kind))fields.push(port('modes','Hz'))
  const unit=n.metricUnit||n.unit||String(n.value||'').match(/[\d.]\s*([^\s\d.].*)$/)?.[1]||fields[0]?.unit
  if(unit)fields.push(port('metric',unit))
  return fields
}
function inputs(s,n){
  if(n.type==='plugin')return n.manifest?.inputs||(/疲劳/.test(n.name)?[port('stress','MPa')]:[])
  if(n.type==='req'){
    const rows=s.lib?.req?.[n.id]?.list
    if(rows?.length!==1||!rows[0].unit)reject('请在需求页明确目标指标和单位')
    return [port('metric',rows[0].unit)]
  }
  if(n.type!=='analysis')return []
  const fields=[port('geometry','mm')]
  if(/屈曲/.test(n.kind))fields.push(port('stress','MPa','prestress'))
  if(/疲劳/.test(n.kind))fields.push(port('stress','MPa'))
  if(/热应力/.test(n.kind))fields.push(port('temperature','°C'))
  if(/谐响应|瞬态/.test(n.kind))fields.push(port('modes','Hz'))
  return fields
}
function contract(s,a,b){
  const pairs=[]
  let error='端口类型不兼容，仅可建立普通关联'
  const targets=b.type==='doc'?null:inputs(s,b)
  for(const out of outputs(a)){
    for(const into of targets||[port(out.type,out.unit,'evidence')]){
      if(!out.name||!into.name||!out.type||out.type!==into.type)continue
      if(!out.unit||!into.unit||out.unit!==into.unit){
        error='量纲或单位不匹配 · '+(out.unit||'未知')+' → '+(into.unit||'未知')+'，不自动换算'
        continue
      }
      if(['frame','coordinate','format','scope'].some(k=>out[k]!==into[k])){
        error='坐标系、格式或作用域不匹配'
        continue
      }
      pairs.push({output:out.name,input:into.name,port:purpose[into.name]||into.name,dataType:out.type,unit:out.unit})
    }
  }
  if(!pairs.length)reject(error)
  if(pairs.length>1&&targets)reject('匹配到多个端口，请明确唯一输入')
  return pairs.find(p=>p.output==='metric')||pairs[0]
}
function check(s,n){
  if(!n)reject(stale)
  const c=selectedCase(s,n)
  if(n.readOnly||n.historic||c?.historic||c?.readOnly||
    s.activeCase?.[n.id]&&s.activeCase[n.id]!== (c?.id||'default'))reject(n.name+' · 工况只读或已变化')
  if(!demoNode(s,n))reject('外部网格须在所属工况独立绑定')
}
function downstream(s,b,edges,source){
  const parent=new Map([[b,null]])
  for(const id of parent.keys()){
    if(id===source){
      const path=[source]
      for(let i=id;i!=null;i=parent.get(i))path.splice(1,0,i)
      reject('循环依赖 · '+path.map(k=>find(s,k)?.name||k).join(' → '))
    }
    for(const edge of edges)if(edge.kind==='data'&&edge.a===id&&!parent.has(edge.b))parent.set(edge.b,id)
  }
  return [...parent.keys()].map(id=>find(s,id))
}
const inputKey=(s,e)=>e.input||(geometric(find(s,e.a))&&find(s,e.b)?.type==='analysis'?'geometry':'')
const properties=['input','rev','vtSnap','mesh','inputVersion','flowMissing','status','value','vtRun','exampleValue','cases']
const snapshot=n=>structuredClone(Object.fromEntries(properties.filter(k=>Object.hasOwn(n,k)).map(k=>[k,n[k]])))
function context(s,n){
  check(s,n)
  return [n.name,n.parent,n.counterpart,n.manifest,n.unit,n.metricUnit,n.mappingIssue,snapshot(n),inputVersion(s,n),
    s.ceData?.configs?.[n.vtCaeKey||s.cae?.[n.id]?.key]?.version,s.vt?.parts?.[n.id]?.active,
    n.type==='plugin'?s.enabled?.[n.plugin||n.name]:undefined,s.activeCase?.[n.id]]
}
export function previewBinding(s,request){
  const {a,b,kind,index=-1,remove=false}=request
  const from=find(s,a),to=find(s,b),old=s.edges[index]
  if(a===b)reject('不能连接自身')
  if(!['data','reference'].includes(kind)||old&&!['data','reference'].includes(old.kind))reject('归属线受保护')
  if(index>=0&&(!old||old.a!==a||old.b!==b)||remove&&!old)reject(stale)
  if(!from||!to)reject(stale)
  if(!remove&&s.edges.some((e,i)=>i!==index&&e.a===a&&e.b===b&&e.kind===kind))reject('两端已有同类连接')
  const binding=!remove&&kind==='data'?contract(s,from,to):null
  if(binding&&[from,to].some(n=>n.type==='plugin'&&s.enabled?.[n.plugin||n.name]===false))
    reject('插件未启用，请先核对授权')
  const input=binding?.input||(old?.kind==='data'?inputKey(s,old):'')
  const geometry=input==='geometry'&&to.type==='analysis'
  const removed=old?[index]:[]
  const occupied=binding&&!multi(input)?s.edges.filter((e,i)=>i!==index&&e.kind==='data'&&e.b===b&&inputKey(s,e)===input):[]
  if(occupied.length>1)reject('存在多个旧输入，请逐项复核')
  if(occupied.length)removed.push(s.edges.indexOf(occupied[0]))
  const previous=occupied[0]?.a||(geometry&&to.input)||null
  if(geometry&&binding&&previous===a&&old?.kind!=='data')reject('此几何已绑定，无需重复连接')
  const oldSource=previous&&find(s,previous)
  if(previous&&!oldSource)reject(stale)
  const remaining=s.edges.filter((_,i)=>!removed.includes(i))
  const disconnect=!binding&&old?.kind==='data'
  const affected=binding||disconnect?downstream(s,b,remaining,binding?a:null):[]
  for(const n of affected){
    check(s,n)
    if(active(s,n))reject(n.name+' · 仍有队列任务，请结束后调整输入')
  }
  const endpoints=[...new Set([from,to,...affected,oldSource].filter(Boolean))]
  const stamp=JSON.stringify([s.edges,request,binding,endpoints.map(n=>context(s,n))])
  return {state:s,request:{...request},stamp,from,to,binding,geometry,input,oldSource,remaining,affected,disconnect}
}

function change(s,plan,id,label){
  const {request:{a,b,kind,remove},binding,geometry,input,from,to,remaining,affected,disconnect}=plan
  if(!remove){
    const edge={id,a,b,kind,label}
    if(binding){
      Object.assign(edge,binding,{sourceRev:from.rev||'',targetRev:to.rev||'',
        sourceVersion:from.inputVersion||0,targetVersion:to.inputVersion||0})
      if(from.vtSnap)edge.sourceSnap=from.vtSnap
      if(selectedCase(s,from)?.id)edge.sourceCaseId=selectedCase(s,from).id
      if(selectedCase(s,to)?.id)edge.targetCaseId=selectedCase(s,to).id
      if(plan.oldSource&&plan.oldSource!==from)edge.replaces=plan.oldSource.id
    }
    remaining.push(edge)
  }
  s.edges=remaining
  if(input&&!multi(input)){
    const missing=new Set(to.flowMissing||[])
    if(disconnect)missing.add(input)
    else missing.delete(input)
    if(missing.size)to.flowMissing=[...missing]
    else delete to.flowMissing
  }
  if(geometry){
    to.input=binding?a:''
    to.mesh='待重划'
    if(binding)to.rev=from.rev
    if(binding&&from.vtSnap)to.vtSnap=from.vtSnap
    else delete to.vtSnap
  }
  for(const n of affected){
    n.inputVersion=(n.inputVersion||0)+1
    n.status=n.flowMissing?.length?'待补输入':'待复核'
    n.value=''
    delete n.exampleValue
    delete n.vtRun
    const c=selectedCase(s,n)
    if(c)n.cases=n.cases.map(item=>item===c?{...c,rev:n.rev,value:'',status:n.status}:item)
  }
}
function take(s,nodes){
  return {edges:structuredClone(s.edges),fields:nodes.map(n=>[n.id,snapshot(n)])}
}
function restore(s,record,expected){
  if(!expected||JSON.stringify(s.edges)===JSON.stringify(expected.edges))s.edges=structuredClone(record.edges)
  for(const [id,values] of record.fields){
    const n=find(s,id)
    if(!n)continue
    const applied=expected?.fields.find(([key])=>key===id)?.[1]
    for(const key of properties){
      if(applied&&JSON.stringify(n[key])!==JSON.stringify(applied[key]))continue
      if(Object.hasOwn(values,key))n[key]=structuredClone(values[key])
      else delete n[key]
    }
  }
}
const writing=new WeakSet()
async function save(s,nodes,before,action,write,persist){
  if(writing.has(s))reject('正在保存连接')
  writing.add(s)
  const entry=new Date().toISOString()+'　'+action
  let after
  try{
    write()
    s.log.push(entry)
    after=take(s,nodes)
    if(!await persist())reject('连接保存失败，已还原')
    return {state:s,before,after,action}
  }catch(error){
    restore(s,before,after)
    const i=s.log.lastIndexOf(entry)
    if(i>=0)s.log.splice(i,1)
    throw error
  }finally{writing.delete(s)}
}
export function commitBinding(s,preview,{id,label,persist}){
  if(s!==preview.state)reject(stale)
  const plan=previewBinding(s,preview.request)
  if(plan.stamp!==preview.stamp)reject(stale)
  const action=(plan.request.remove?'断开':'保存')+'「'+plan.from.name+' → '+plan.to.name+'」'+label+
    (plan.oldSource&&plan.binding?' · 原输入 '+plan.oldSource.name+' '+plan.oldSource.rev:'')+
    (plan.affected.length?' · 待复核 '+plan.affected.map(n=>n.name).join('、'):'')
  const sources=[...new Set([plan.from,plan.oldSource].filter(Boolean))].map(n=>[n.id,JSON.stringify(context(s,n))])
  return save(s,plan.affected,take(s,plan.affected),action,()=>change(s,plan,id,label),persist)
    .then(record=>({...record,sources}))
}
export function undoBinding(s,record,persist){
  if(s!==record.state)reject(stale)
  const nodes=record.after.fields.map(([id])=>find(s,id))
  for(const [id,source] of record.sources)if(JSON.stringify(context(s,find(s,id)))!==source)reject(stale)
  for(const n of nodes){
    check(s,n)
    if(active(s,n))reject(n.name+' · 任务尚未结束')
  }
  if(record.before.edges.some(e=>!find(s,e.a)||!find(s,e.b))||
     JSON.stringify(take(s,nodes))!==JSON.stringify(record.after))reject(stale)
  return save(s,nodes,record.after,'撤销'+record.action,()=>restore(s,record.before),persist)
}
export function flowInputIssue(s,n,caseId=selectedCase(s,n)?.id){
  if(n.flowMissing?.length)return '待补输入 · '+n.flowMissing.map(key=>purpose[key]||key).join('、')
  for(const edge of s.edges.filter(e=>e.kind==='data'&&e.input&&e.b===n.id)){
    const a=find(s,edge.a)
    if(!a||edge.sourceRev!==(a.rev||'')||edge.sourceSnap!==a.vtSnap||
      edge.sourceVersion!==(a.inputVersion||0)||edge.sourceCaseId!==selectedCase(s,a)?.id||
      (edge.targetCaseId||'default')!==(caseId||'default')||edge.input==='geometry'&&n.type==='analysis'&&n.input!==a.id)
      return '上游版本或工况已变化，请重新绑定 '+edge.port
    try{
      const expected=contract(s,a,n)
      if(Object.keys(expected).some(key=>expected[key]!==edge[key]))return '端口已变化，请重新绑定 '+edge.port
    }catch(e){return e.message}
  }
  return ''
}

export function groupMembers(s,ids){
  return [...new Set(ids)].map(id=>{
    const n=find(s,id)
    if(!n)reject(stale)
    const c=selectedCase(s,n)
    return {id,caseId:c?.id||'default',strategyId:c?.strategyId||n.strategyId||id}
  })
}

// 只规划选中的成员。组外依赖允许只读复用，缺失时不得把组外任务加入计划。
export function groupPlan(view,s,group,retry=false){
  const members=groupMembers(s,group.ids)
  const rows=members.map(member=>{
    const {id,caseId,strategyId}=member
    const n=find(s,id),c=selectedCase(s,n)
    const pinned=group.members?.find(m=>m.id===id)
    let reason=''
    if(!['analysis','plugin'].includes(n.type))reason='仅归组'
    else if(group.members&&(pinned?.caseId!==caseId||pinned?.strategyId!==strategyId))reason='工况或方案已切换'
    else if(active(s,n))reason='已在队列'
    else if(retry&&n.value&&!/失败|异常|复核|待/.test(n.status))reason='已有结果'
    else {
      try{check(s,n);reason=flowInputIssue(s,n)}
      catch(e){reason=e.message}
    }
    return {...member,name:n.name,condition:c?.name||caseId,solver:c?.solver||n.solver,rev:n.rev,reason}
  })
  const ready=rows.filter(row=>!row.reason)
  const {ordered,reads,deps}=planDemo(view,s,ready.map(row=>row.id),false)
  const ids=[]
  for(const n of ordered){
    const row=ready.find(row=>row.id===n.id)
    const missing=reads.get(n.id).find(read=>read.missing)
    if(missing)row.reason='缺少组外输入 · '+missing.missing
    else if(deps.get(n.id).some(id=>!ids.includes(id)))row.reason='上游未就绪'
    else ids.push(n.id)
  }
  const stamp=JSON.stringify([group.id,rows,ids,ordered.map(n=>[inputVersion(s,n),reads.get(n.id)])])
  return {rows,ids,stamp}
}
