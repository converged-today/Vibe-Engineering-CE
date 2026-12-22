// 只读对比不创建请求或写入工况。原票据可能来自未选中的旧网格，不能借用当前工作页。
import {caseIdentity} from './step-cases.js'
import {same} from './mechanics-state.js'

const digest=x=>typeof x==='string'&&/^[0-9a-f]{64}$/.test(x)
const identifiers=['job_id','ticket_id','request_id','run_id']
const frozen=['model_id','mesh_id','input_sha256','candidate_sha256']
const evidence=[...identifiers,...frozen,'solver_sha256','model','outputs_sha256','results',
  'extraction_id','submitted_at','started_at','finished_at','pid','exit_code']
function formal(job){
  return job?.kind==='statics'&&job.analysis==='statics'&&job.status==='completed'&&job.exit_code===0&&
    /^job-[0-9a-f]{32}$/.test(job.job_id)&&/^ticket-[0-9a-f]{32}$/.test(job.ticket_id)&&
    /^run-[0-9a-f]{32}$/.test(job.run_id)&&/^step\.[a-f0-9-]{36}\.[a-f0-9]{64}$/.test(job.request_id)&&
    /^statics-[0-9a-f]{64}$/.test(job.model_id)&&job.model?.settings?.confirmed===true&&
    frozen.every(k=>job[k]===job.model[k])&&[job.input_sha256,job.candidate_sha256,job.mesh_id,job.solver_sha256,
      job.model.mesh_sha256,job.model.topology_sha256,job.outputs_sha256?.['mod.dat'],job.results?.frd_sha256].every(digest)&&
    job.outputs_sha256?.['mod.frd']===job.results.frd_sha256
}
function exact(expected,actual){
  if(!formal(actual)||!evidence.every(k=>same(expected[k],actual[k])))
    throw Error('原票据、输入或结果来源已变化，请重新打开原运行。')
}

export async function staticComparison(view,primary,visible){
  if(!formal(primary))throw Error('缺少完整的工况请求或运行来源，仅可单独查看。')
  const {session,s,tickets}=view
  const matches=[]
  for(const node of s.nodes){
    const record=node.stepMesh
    if(!record?.source?.blob_sha256||!Array.isArray(record.versions))continue
    for(const v of record.versions){
      if(v?.mesh_id!==primary.mesh_id||v.mesh?.blob_sha256!==primary.model.mesh_sha256||
         v.topology?.blob_sha256!==primary.model.topology_sha256||!v.statics||
         !same({...v.statics,confirmed:true},primary.model.settings))continue
      const identity=caseIdentity(view,node,record,v)
      if(await identity.matches(primary))matches.push(identity)
    }
  }
  if(matches.length!==1)throw Error('无法在本系统核对唯一原工况、网格版本及设置，仅可单独查看。')
  const [identity]=matches
  const active=()=>visible()&&session===view.session&&s===view.s&&tickets===view.tickets&&identity.current()
  function check(){
    if(!active())throw Error('工程或原工况已变化，请重新打开原运行。')
  }
  check()
  const jobs=await tickets.staticJobs(primary.mesh_id,active)
  check()
  // 一条请求、作业、票据或运行出现多次时无法唯一追溯，不能从中任选一条。
  const counts=new Map()
  for(const job of jobs)for(const k of identifiers)counts.set(job[k],(counts.get(job[k])||0)+1)
  const unique=j=>identifiers.every(k=>counts.get(j[k])===1)
  exact(primary,jobs.find(j=>j.job_id===primary.job_id))
  if(!unique(primary))throw Error('原票据存在重复身份，无法核对。')
  const choices=[]
  for(const job of jobs){
    if(job.job_id===primary.job_id||!formal(job)||!unique(job)||!same(primary.model,job.model)||
       primary.solver_sha256!==job.solver_sha256||!await identity.matches(job))continue
    choices.push(structuredClone(job))
  }
  check()
  return {scope:identity.scope,choices,async read(runId){
    check()
    const expected=choices.find(job=>job.run_id===runId)
    if(!expected)throw Error('请选择已核对的同工况运行。')
    const result=await tickets.staticField(expected.job_id,expected.run_id)
    check()
    exact(expected,result.job)
    if(result.field?.frd_sha256!==expected.results.frd_sha256)throw Error('原始场与所选运行的 FRD 摘要不符。')
    // 渲染前两个视口分别交给 readField 重建各自冻结网格并复核节点值。
    return result
  }}
}
