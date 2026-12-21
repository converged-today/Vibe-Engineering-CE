// 本机票据与单次确认关联。这里只保留身份，不把运行写入示例队列或采用值。
import {fingerprint} from './portable.js'
import {same} from './mechanics-state.js'

const analyses={'静力分析':'static','模态分析':'frequency'}
const validId=(id,prefix)=>new RegExp('^'+prefix+'-[0-9a-f]{32}$').test(id)

export function activeInput(view,node) {
  const cases=view.flowCases(node)
  const selected=view.s.activeCase?.[node.id]||cases[0]?.id
  const item=cases.find(c=>c.id===selected)
  if (!item||item.historic) return null
  return item===cases[0]?node:item.externalCase?item:null
}

// 只有主动修改过的分析才切换版本。旧工程仅打开或只读核验时保持原来的指纹。
export function markExternalSchema(node) {
  if (!node||node.externalCaseSchema===1)return ()=>{}
  const prior=node.externalCaseSchema
  node.externalCaseSchema=1
  return ()=>{
    if (prior===undefined)delete node.externalCaseSchema
    else node.externalCaseSchema=prior
  }
}

export async function addExternalCase(view,node,name,duplicate=false) {
  name=name.trim()
  const cases=view.flowCases(node),source=activeInput(view,node)
  if (!source||!name||cases.some(c=>c.name===name))throw Error('请填写不重复的工况名称。')
  const item={id:view.uid('case'),name,externalCase:true,rev:node.rev,status:'待配置',value:'',
    solver:duplicate?source.solver||node.solver:'CalculiX'}
  const template=duplicate&&view.caeTemplate(node.id)
  if (duplicate&&source.externalMesh)item.externalMesh=structuredClone(source.externalMesh)
  // 仅复制设置与兼容原件。旧冻结模型、确认、票据、结果和原厂回传均不进入新工况。
  const state=view.s
  const previous=node.cases,selected=state.activeCase?.[node.id],cache=state.cae?.[node.id]
  const rollback=markExternalSchema(node)
  const first={...cases[0],rev:node.rev,status:node.status,value:node.value||''}
  node.cases=[...(previous?.length?previous:[first]),item]
  view.s.activeCase??={}
  view.s.cae??={}
  view.s.activeCase[node.id]=item.id
  view.s.cae[node.id]=template?.nodes?{template:{nodes:template.nodes,sets:template.sets,scope:template.scope}}:{}
  try {
    if (!await view.session.flush())throw Error('工况保存失败，请检查本机工作区。')
    return item
  } catch (error) {
    if (node.cases?.at(-1)===item&&state.activeCase[node.id]===item.id) {
      rollback()
      if (previous===undefined)delete node.cases
      else node.cases=previous
      if (selected===undefined)delete state.activeCase[node.id]
      else state.activeCase[node.id]=selected
      if (cache===undefined)delete state.cae[node.id]
      else state.cae[node.id]=cache
      view.save?.()
    }
    throw error
  }
}

export function analysisIdentity(view,node) {
  const part=view.node(node.input||node.parent)
  const active=view.active()
  const first=view.flowCases(node)[0]
  const current=view.s.activeCase?.[node.id]||first?.id
  if (active?.k!=='cae'||active.id!==node.id||active.vtLook||view.node(node.id)!==node||
      node.type!=='analysis'||node.standalone||node.counterpart||node.input!==node.parent||
      !['part','assembly'].includes(part?.type)||part.standalone||
      !activeInput(view,node))
    throw Error('请先打开当前分析的可编辑工况。')
  const issue=view.flowInputIssue?.(view.s,node)
  if(issue)throw Error(issue)
  const analysis=analyses[node.kind]
  if (!analysis||(activeInput(view,node).solver||node.solver)!=='CalculiX') throw Error('外部网格绑定仅支持 CalculiX 静力或模态分析。')
  if (!view.session.projectId) throw Error('工程标识尚未确认，请先保存工作区。')
  if (!node.rev||node.rev!==part.rev||(node.vtSnap||'')!==(part.vtSnap||''))
    throw Error('请先核对分析引用的设计版本与当前对象。')
  return {project_id:view.session.projectId,system_id:view.sys(),object_id:part.id,
    analysis_id:node.id,case_id:current,revision:node.rev,snapshot_id:node.vtSnap||'',analysis}
}

export function analysisSummary(view,node,identity) {
  const part=view.node(identity.object_id)
  return [view.s.nodes[0].name+'（'+identity.system_id+'）',part.name+'（'+part.id+'）',
    node.name+'（'+node.id+'）',view.flowCases(node).find(c=>c.id===identity.case_id).name+'（'+identity.case_id+'）',
    '设计 '+identity.revision,identity.snapshot_id].filter(Boolean).join(' · ')
}

function scopeOf(view,node,binding) {
  const context=analysisIdentity(view,node),target=activeInput(view,node)
  const {analysis,source_sha256,unit,model}=binding
  if (context.analysis!==analysis||analysis!==model.analysis||
      target.externalMesh?.source?.blob_sha256!==source_sha256||target.externalMesh.unit!==unit||
      target.externalBinding!==binding) throw Error('分析、原件或单位与冻结输入不符。')
  const {model_id,input_sha256,normalized_sha256}=model
  return {...context,source_sha256,unit,model_id,input_sha256,normalized_sha256}
}

export function matchingSubmissions(view,node,binding) {
  const scope=scopeOf(view,node,binding)
  return (node.externalSubmissions||[]).filter(entry=>same(entry?.scope,scope))
}

// 服务端接口仅接受 request_id。随机数区分主动重算，摘要让同模型跨工程误关联可被发现。
async function requestId(scope,nonce) {
  // 本机会按键名排序后写盘。按原协议的字段顺序核验旧票据。
  const keys=['project_id','system_id','object_id','analysis_id','case_id','revision','snapshot_id',
    'analysis','source_sha256','unit','model_id','input_sha256','normalized_sha256']
  const ordered=Object.fromEntries(keys.map(k=>[k,scope[k]]))
  const bytes=new TextEncoder().encode(JSON.stringify([nonce,ordered]))
  return 'inp.'+nonce+'.'+await fingerprint(bytes)
}

export function checkReceipt(record,job) {
  if (!validId(job.job_id,'job')||!validId(job.ticket_id,'ticket')||
      (job.run_id!=null&&!validId(job.run_id,'run'))||
      (job.status==='completed'&&!job.run_id)||
      ['request_id','job_id','ticket_id','run_id'].some(k=>record[k]!=null&&record[k]!==job[k])||
      ['model_id','input_sha256','normalized_sha256','analysis'].some(k=>record.scope[k]!==job[k]))
    throw Error('请求、票据、运行或冻结输入不匹配。')
}

export async function verifyRequest(record) {
  const nonce=record.request_id?.split('.')[1]
  if (!nonce||record.request_id!==await requestId(record.scope,nonce))
    throw Error('请求号与确认范围不匹配。')
}

export function belongsToAnalysis(view,node,record) {
  const scope=record?.scope
  return !!scope&&!!view.session.projectId&&view.session.projectId===scope.project_id&&
    scope.system_id===view.sys()&&scope.analysis_id===node.id&&scope.object_id===node.input&&
    node.input===node.parent&&scope.analysis===analyses[node.kind]&&node.type==='analysis'&&
    !node.standalone&&!node.counterpart&&view.node(node.id)===node
}

export async function archivedInput(view,node,record) {
  if (!belongsToAnalysis(view,node,record)||!node.externalSubmissions?.includes(record))
    throw Error('请求不属于原工程与分析。')
  await verifyRequest(record)
  const scope=record.scope
  const archive=node.externalSubmissions.find(r=>r.archive&&belongsToAnalysis(view,node,r)&&r.scope.model_id===scope.model_id)?.archive
  if (!archive) throw Error('旧请求未附冻结输入，请在原工况复核。')
  const {binding,source}=archive
  if (source?.blob_sha256!==scope.source_sha256||binding?.source_sha256!==scope.source_sha256||
      binding.unit!==scope.unit||binding.analysis!==scope.analysis||
      ['model_id','input_sha256','normalized_sha256','analysis'].some(k=>binding.model?.[k]!==scope[k]))
    throw Error('原件、单位或归档输入与请求不匹配。')
  return structuredClone(archive)
}

export async function externalSubmission(view,node,binding,guard,prior) {
  const scope=scopeOf(view,node,binding)
  const nonce=prior?prior.request_id?.split('.')[1]:crypto.randomUUID()
  if (!nonce||prior&&!same(prior.scope,scope)) throw Error('该请求不属于当前工程、对象或设计工况。')
  const request_id=await requestId(scope,nonce)
  if (prior&&prior.request_id!==request_id) throw Error('请求号与确认范围不匹配。')
  const record=prior||{scope:structuredClone(scope),request_id}
  const origin=view.s,session=view.session,target=activeInput(view,node)
  let sent=false
  const current=()=>{
    guard()
    if (!same(scope,scopeOf(view,node,binding))||!same(record.scope,scope)||record.request_id!==request_id||
        prior&&!node.externalSubmissions?.includes(record)) throw Error('提交对象或工况已变化，请重新核对。')
  }
  current()
  return {
    requestId:request_id, current,
    summary:analysisSummary(view,node,scope)+' · '+target.externalMesh.name+' · '+scope.unit+' · 原件 SHA-256 '+scope.source_sha256,
    async prepare() {
      current()
      if (prior) throw Error('历史确认不可再次派发。')
      if (record.job_id||record.ticket_id) throw Error('本次请求已有回执，请查看作业。')
      const entries=node.externalSubmissions??=[]
      if (!entries.includes(record)) {
        if (!entries.some(r=>r.scope?.model_id===scope.model_id&&r.archive))
          record.archive={source:{blob_sha256:scope.source_sha256},name:target.externalMesh.name,binding:structuredClone(binding)}
        entries.push(record)
      }
      if (!await view.session.flush()) throw Error('无法保存本次确认，未派发求解。')
      current()
      if (!node.externalSubmissions?.includes(record)) throw Error('保存的请求已变化，未派发求解。')
      sent=true
    },
    async receipt(job) {
      // 迟到回执只更新派发前登记的那一行。禁用当前页的选择、方案缓存和快照作为写入目标。
      if (!sent)current()
      const live=view.db?view.db().states[scope.system_id]:view.s
      if (live!==origin||session!==view.session||session.projectId!==scope.project_id||
          !origin.nodes.includes(node)||node.id!==scope.analysis_id||!node.externalSubmissions?.includes(record)||
          !same(record.scope,scope)||record.request_id!==request_id) throw Error('未找到原工程的请求。')
      checkReceipt(record,job)
      if (record.ticket_id&&(!job.run_id||record.run_id))return
      record.job_id=job.job_id
      record.ticket_id=job.ticket_id
      if (job.run_id)record.run_id=job.run_id
      if (!await view.session.flush()) throw Error('本机已接收请求，回执尚未保存，请到作业监控核对。')
    },
  }
}
