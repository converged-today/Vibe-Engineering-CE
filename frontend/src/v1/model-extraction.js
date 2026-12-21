// 第 05、09 章 AC-043。只向原作业提交读取请求，不创建模型或求解任务。
import {same} from './mechanics-state.js'

const sessions=new WeakMap()
const identity=['ticket_id','request_id','model_id','run_id','input_sha256','normalized_sha256']
const fixed=[...identity,'job_id','analysis','solver_sha256','pid','exit_code','submitted_at','started_at','finished_at',
  'outputs_sha256','name','nodes','elements','element_types','modes','constrained_dofs','previous_job_id',
  'report_plan_sha256','report_targets','canceled_targets']
const readings=['frequencies_hz','max_displacement','reaction_force']
const token=(kind,value)=>typeof value==='string'&&new RegExp('^'+kind+'-[0-9a-f]{32}$').test(value)
const digest=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v)
const time=v=>typeof v==='string'&&Number.isFinite(Date.parse(v))
const equalFields=(a,b,keys)=>keys.every(k=>same(a[k],b[k]))

function original(j) {
  return !j.summary&&['frequency','static'].includes(j.analysis)&&j.exit_code===0&&
    ['job','ticket','run','model'].every(k=>token(k,j[k+'_id']))&&
    typeof j.request_id==='string'&&/^[\p{L}\p{N}_][\p{L}\p{N}_.:-]{0,127}$/u.test(j.request_id)&&
    [j.input_sha256,j.normalized_sha256,j.solver_sha256].every(digest)&&
    Number.isSafeInteger(j.pid)&&j.pid>0&&[j.submitted_at,j.started_at,j.finished_at].every(time)&&
    ['mod.dat','mod.frd','ccx.log'].every(name=>digest(j.outputs_sha256?.[name]))
}

function historyValid(j) {
  const attempts=j.extractions??[]
  if (!Array.isArray(attempts)||!attempts.length)return false
  const seen=new Set()
  let previous=null
  for (const attempt of attempts) {
    if (!token('extract',attempt?.extraction_id)||seen.has(attempt.extraction_id)||
        attempt.previous_extraction_id!==(previous?.extraction_id??null)||
        previous?.status==='completed'||!['completed','incomplete'].includes(attempt.status)||
        !time(attempt.started_at)||!time(attempt.finished_at)||typeof attempt.message!=='string')return false
    seen.add(attempt.extraction_id)
    previous=attempt
  }
  return j.extraction_id===previous.extraction_id&&(!j.can_reextract||previous.status==='incomplete')
}

function complete(j) {
  if (j.status==='incomplete')return true
  if (j.status!=='completed'||j.can_reextract!==false)return false
  if (j.analysis==='frequency')return Number.isInteger(j.modes)&&j.modes>0&&
    Array.isArray(j.frequencies_hz)&&j.frequencies_hz.length===j.modes&&j.frequencies_hz.every(v=>Number.isFinite(v)&&v>=0)
  return Number.isFinite(j.max_displacement)&&j.max_displacement>=0&&
    Array.isArray(j.reaction_force)&&j.reaction_force.length===3&&j.reaction_force.every(Number.isFinite)
}

// POST 回执只用来核对，输出由监控页重新读取。后续尝试必须保留已见过的历史。
function follows(prior,j) {
  const attempts=prior.extractions??[]
  return equalFields(prior,j,fixed)&&same(attempts,j.extractions.slice(0,attempts.length))
}

export function mountExtraction({view,target,job,request,refresh,monitor}) {
  const {session,esc}=view
  if (session.hasModelExtraction!==true)return
  if (!sessions.has(session))sessions.set(session,{busy:new Set(),verified:new Map()})
  const {busy,verified}=sessions.get(session)
  const id=target.dataset.id,last=verified.get(id)
  if (!last&&!job.extraction_id&&!job.extractions?.length&&!job.can_reextract)return
  // 文件缺失时保留服务端给出的故障原因与票据，不能重读或显示结果。
  if (!last&&job.status==='incomplete'&&job.can_reextract===false&&!original(job))return
  const attempts=job.extractions
  if (id!==job.job_id||!original(job)||!Array.isArray(attempts)||!historyValid(job)||!complete(job)||
      job.status==='completed'&&attempts.at(-1)?.status!=='completed'||
      last&&(!follows(last,job)||last.extraction_id===job.extraction_id&&
        (last.status!==job.status||!equalFields(last,job,readings)))) {
    target.textContent='无法核实原始运行、输出或提取记录，请重新核对作业。'
    return
  }
  verified.set(id,structuredClone(job))
  const actions=target.querySelector('.ve-act')
  if (attempts.length) {
    const rows=attempts.map((item,i)=>[
      '第 '+(i+1)+' 次 · '+(item.status==='completed'?'提取完成':'输出不完整'),
      '提取号　'+item.extraction_id,item.started_at+' 至 '+item.finished_at,item.message,
    ].join('\n')).join('\n\n')
    actions.insertAdjacentHTML('beforebegin','<p class="ve-sub">最近提取号　'+esc(job.extraction_id)+'</p><details data-extraction-history><summary>提取记录 · '+attempts.length+
      ' 次</summary><pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(rows)+'</pre></details>')
  }
  if (job.status!=='incomplete'||job.can_reextract!==true||attempts.at(-1)?.status==='completed')return
  const captured=structuredClone(job),workspace=session.workspace
  const current=()=>view.session===session&&workspace===session.workspace&&session.hasModelExtraction===true&&same(job,captured)
  const button=document.createElement('button')
  button.type='button'
  button.className='btn'
  button.dataset.modelExtract=''
  button.textContent='重新提取'
  actions.prepend(button)
  button.onclick=()=>{
    if (!button.isConnected||!current()||busy.has(id)||target.dataset.id!==id)return
    // 本次失败号就是幂等键。只有服务端可在原票据上登记下一次提取号。
    const payload=Object.fromEntries([...identity,'extraction_id'].map(k=>[k,captured[k]]))
    const fields=['作业　'+id,'票据　'+captured.ticket_id,'运行号　'+captured.run_id,'请求号　'+captured.request_id,'失败提取号　'+captured.extraction_id]
    view.modal('重新提取原始结果','<p>'+esc(captured.name)+'</p>'+
      '<div class="ve-note">仅重读本次运行的原始结果，不启动求解，不自动采信。原票据、运行号和历史尝试保留。</div>'+
      '<pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(fields.join('\n'))+'</pre>'+
      '<p role="alert" class="ve-red"></p><div class="ve-act"><button class="btn" data-extract-back>返回作业</button>'+
      '<button class="btn primary" data-extract-confirm>确认重新提取</button></div>',body=>{
      const confirm=body.querySelector('[data-extract-confirm]')
      const back=body.querySelector('[data-extract-back]')
      const alert=body.querySelector('[role=alert]')
      back.onclick=()=>{if(body.isConnected&&current())monitor(id)}
      confirm.onclick=async()=>{
        if (confirm.disabled||busy.has(id)||!body.isConnected)return
        if (!current()) {alert.textContent='工作区或作业已变化，请重新打开。';return}
        confirm.disabled=back.disabled=true
        busy.add(id)
        try {
          const result=await request('/model-jobs/'+id+'/extract',payload)
          if (!result||!original(result)||!historyValid(result)||result.extraction_id===captured.extraction_id||
              !follows(captured,result)||result.extractions.length<=captured.extractions.length||
              result.extractions.at(-1).status!==result.status||!complete(result))
            throw Error('提取号、原始运行或输出与本次确认不匹配。')
          verified.set(id,structuredClone(result))
          await refresh()
          if (body.isConnected&&current())monitor(id)
        } catch (error) {
          if (body.isConnected)alert.textContent='未核实提取回执。'+error.message+' 请返回作业核对。'
        } finally {
          busy.delete(id)
          back.disabled=false
        }
      }
    },560)
  }
}
