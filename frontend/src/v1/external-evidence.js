// 第 06 章 Q41。工程只保存采信依据。每次重开须经本机服务复核原件，缓存不随工程迁移。
import {analysisIdentity, archivedInput, belongsToAnalysis, checkReceipt, matchingSubmissions, verifyRequest} from './external-analysis.js'
import {same} from './mechanics-state.js'

const verified=new WeakMap()
const sha=x=>typeof x==='string' && /^[a-f0-9]{64}$/.test(x)
const formal=rev=>/^V[1-9]\d*$/.test(rev)
const proofFields=['job_id','request_id','ticket_id','run_id','extraction_id','solver_sha256','outputs_sha256']

export function extractReading(record,job) {
  checkReceipt(record,job)
  const last=job.extractions?.at(-1)
  if(job.status!=='completed'||job.exit_code!==0||!job.finished_at||job.pending_extraction||
      job.report_plan_sha256||!sha(job.solver_sha256)||
      !['mod.dat','mod.frd','ccx.log'].every(name=>sha(job.outputs_sha256?.[name]))||
      !/^extract-[0-9a-f]{32}$/.test(job.extraction_id)||last?.extraction_id!==job.extraction_id||
      last.status!=='completed'||!last.finished_at)
    throw Error('缺少完整运行、输出摘要或成功提取记录。')
  const modal=job.analysis==='frequency'
  const value=modal?job.frequencies_hz?.[0]:job.max_displacement
  if(!Number.isFinite(value)||value<0||(modal
    ?job.modes!==job.frequencies_hz.length||!job.frequencies_hz.every(x=>Number.isFinite(x)&&x>=0)
    :job.analysis!=='static'||job.reaction_force?.length!==3||!job.reaction_force.every(Number.isFinite)))
    throw Error('读数不完整，请检查首阶频率或最大位移及支承反力。')
  const proof=Object.fromEntries(proofFields.map(k=>[k,structuredClone(job[k])]))
  return {...proof,scope:structuredClone(record.scope),value,unit:modal?'Hz':'mm',
    quantity:modal?'第一阶频率':'最大位移',finished_at:job.finished_at,extracted_at:last.finished_at,
    retry:!!job.previous_job_id}
}

function context(view,n,caseId) {
  const cases=view.flowCases(n),c=cases.find(x=>x.id===caseId)
  if(!c||c.historic||c!==cases[0]&&!c.externalCase)return null
  const target=c===cases[0]?n:c,binding=target.externalBinding
  if(!binding&&!target.externalMesh&&!n.externalSubmissions?.some(r=>r.scope?.case_id===caseId))return null
  const part=view.node(n.input)
  if(!binding?.model||binding.analysis!==binding.model.analysis||view.node(n.id)!==n||!part||n.input!==n.parent||n.rev!==part.rev||
     n.mappingIssue||target.mappingIssue||n.counterpart||n.standalone||view.s.systemKey||
     (target.solver||n.solver)!=='CalculiX'||(part.vtSnap||'')!==(n.vtSnap||'')||
     (binding.analysis==='static'?'静力分析':'模态分析')!==n.kind||
     target.externalMesh?.unit!==binding.unit||target.externalMesh?.source?.blob_sha256!==binding.source_sha256||
     view.flowInputIssue?.(view.s,n,caseId))return {}
  const {model_id,input_sha256,normalized_sha256}=binding.model
  const scope={project_id:view.session.projectId,system_id:view.sys(),object_id:part.id,analysis_id:n.id,
    case_id:caseId,revision:n.rev,snapshot_id:n.vtSnap||'',analysis:binding.analysis,
    source_sha256:binding.source_sha256,unit:binding.unit,model_id,input_sha256,normalized_sha256}
  const refs=(n.externalSubmissions||[]).filter(r=>same(scope,r.scope))
  return {target,binding,scope,refs}
}

function currentProof(ref,proof) {
  return proof && same(ref.scope,proof.scope) &&
    ['request_id','job_id','ticket_id','run_id'].every(k=>ref[k]===proof[k])
}

function reading(proof,history,accepted) {
  const {scope,value,unit}=proof
  const run={...structuredClone(proof),id:proof.run_id,node:scope.analysis_id,caseId:scope.case_id,
    rev:scope.revision,vtSnap:scope.snapshot_id,solver:'CalculiX',accepted,
    time:proof.finished_at,value:value+' '+unit,reason:accepted?history.at(-1).reason:'候选',
    history:structuredClone(history)}
  return {value,unit,run}
}

export function caseEvidence(view,n,caseId) {
  const ctx=context(view,n,caseId)
  if(ctx===null)return null
  const missing=reason=>({value:null,unit:n.kind==='静力分析'?'mm':'Hz',run:null,reason})
  if(!ctx.scope)return missing('输入已变更或绑定待复核')
  if(!formal(n.rev))return missing('试算仅供对照')
  const cache=verified.get(ctx.target)
  if(!cache||!same(ctx.binding,cache.binding)||!same(ctx.scope,cache.scope)||
      !cache.refs.every((ref,i)=>same(ref,ctx.refs[i])))return missing('请在分析页核对结果')
  const history=ctx.refs[0]?.decisions||[],last=history.at(-1)
  const proof=cache.items.find(p=>p.run_id===last?.proof?.run_id)
  if(!proof||!same(last.proof,proof))return missing('当前工况无已核验的采信记录')
  const accepted=reading(proof,history,true)
  const reviewed=new Set(last.reviewed)
  accepted.candidates=cache.items.filter(p=>!reviewed.has(p.run_id)).map(p=>({...reading(p,[],false),comparable:true}))
  return accepted
}

// 先重新读取当前绑定、重建输入并逐份核验票据。失败项不能被静默替换。
export async function reviewCase(view,n,active,load) {
  const {case_id}=analysisIdentity(view,n)
  const ctx=context(view,n,case_id)
  if(!ctx?.binding||!ctx.refs.length)throw Error('当前工况没有可核对的已冻结运行。')
  const {target,binding,scope,refs}=ctx
  const snapshot=structuredClone(binding), items=[],warnings=[]
  const before=structuredClone(refs)
  verified.delete(target)
  const guard=()=>{
    if(!active()||!same(snapshot,binding)||!same(before,refs)||!same(scope,context(view,n,case_id)?.scope)||
      !same(refs,matchingSubmissions(view,n,binding))||analysisIdentity(view,n).case_id!==case_id)
      throw Error('设计、工况或输入已变化，请重新核对。')
  }
  async function read(ref,job){
    const proof=extractReading(ref,job)
    // 服务按模型串起上一张票据。同模型在另一个已确认工况中的首算不能算作本工况重试。
    if(proof.retry){
      const prior=n.externalSubmissions.find(r=>r.job_id===job.previous_job_id)
      if(prior&&belongsToAnalysis(view,n,prior)&&prior.scope.model_id===scope.model_id&&prior.scope.case_id!==case_id){
        await verifyRequest(prior)
        guard()
        proof.retry=false
      }
    }
    return proof
  }
  guard()
  for(const ref of refs){
    try{
      await verifyRequest(ref)
      const archive=await archivedInput(view,n,ref)
      if(!same(archive.binding,binding))throw Error('归档输入与当前冻结设置不一致。')
      guard()
      const job=await load(ref,binding,guard)
      guard()
      if(!job)throw Error('本机没有对应票据。')
      const proof=await read(ref,job)
      if(items.some(p=>p.run_id===proof.run_id))throw Error('运行号重复。')
      items.push(proof)
    }catch(error){
      guard()
      warnings.push({request:ref.request_id,reason:error.message})
    }
  }
  guard()
  const anchor=refs[0]
  let history=anchor.decisions??[]
  if(!Array.isArray(history)||history.some(entry=>!entry?.proof||!same(entry.proof.scope,scope)||
      !refs.some(r=>currentProof(r,entry.proof))||!Array.isArray(entry.reviewed)||
      !entry.reviewed.includes(entry.proof.run_id)||typeof entry.reason!=='string'||!entry.reason.trim()))
    throw Error('采信记录与当前工况不符。')
  const original=history.at(-1)?.proof
  let chosen=items.find(p=>same(p,original))
  const canUse=formal(n.rev)
  async function decide(proof,reason,initial=false) {
    guard()
    if(!canUse||!items.includes(proof)||!reason.trim()||reason.length>320||
        (initial&&(proof.retry||history.length||proof.request_id!==anchor.request_id)))
      throw Error('请核对正式工况、原运行并填写选用理由。')
    if(!initial){
      const ref=refs.find(r=>r.request_id===proof.request_id)
      const job=await load(ref,binding,guard)
      guard()
      if(!job||!same(proof,await read(ref,job)))throw Error('候选证据已变化。')
    }
    guard()
    const previous=structuredClone(refs)
    for(const ref of refs){
      const item=items.find(p=>p.request_id===ref.request_id)
      if(item)for(const k of ['job_id','ticket_id','run_id'])ref[k]=item[k]
    }
    const decision={proof:structuredClone(proof),reason:reason.trim(),time:new Date().toISOString(),
      reviewed:initial?[proof.run_id]:items.map(p=>p.run_id),automatic:initial}
    anchor.decisions=[...history,decision]
    try{
      if(!await view.session.flush())throw Error('采信依据保存失败。')
    }catch(error){
      if(anchor.decisions?.at(-1)===decision){
        for(const [i,r] of refs.entries())for(const key of ['job_id','ticket_id','run_id','decisions']){
          if(Object.hasOwn(previous[i],key))r[key]=previous[i][key]
          else delete r[key]
        }
        view.save?.()
      }
      throw error
    }
    verified.delete(target)
    before.splice(0,before.length,...structuredClone(refs))
    guard()
    chosen=proof
    history=anchor.decisions
    publish()
  }
  function publish(){
    if(chosen)verified.set(target,{binding:snapshot,scope,items:structuredClone(items),refs:structuredClone(refs)})
  }
  // 只有用户在当前正式工况发起核对时才登记第一份合格结果。历史、重开和迟到回执不会进入此路径。
  const first=items.find(p=>p.request_id===anchor.request_id&&!p.retry)
  if(canUse&&!history.length&&first)await decide(first,'首份已通过核验的正式结果',true)
  else publish()
  return {items,warnings,canUse,history,selected:chosen,decide:(proof,reason)=>decide(proof,reason)}
}
