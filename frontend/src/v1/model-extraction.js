// 第 05、09 章 AC-043。只向原作业提交读取请求，不创建模型或求解任务。
import {same} from './mechanics-state.js'
import {contactItem,isContact,completeContact} from './contact-results.js'
import {mechanicsItem,isMechanics,completeMechanics} from './mechanics-results.js'

const sessions=new WeakMap()
const deckIdentity=['ticket_id','request_id','run_id','input_sha256']
const identity=[...deckIdentity,'model_id','normalized_sha256']
const meshIdentity=[...deckIdentity,'model_id','mesh_id','candidate_sha256']
const deckFiles=['ccx.log','R05.dat','R05.frd']
const modelFiles=['ccx.log','mod.dat','mod.frd']
const meshFiles=[...modelFiles,'mod.sta','mod.cvg']
const isMesh=j=>isContact(j)||isMechanics(j)
const isDeck=j=>!isMesh(j)&&!Object.hasOwn(j,'model_id')
const contactInputs=['mesh_sha256','topology_sha256','master_body','slave_body','master_face','slave_face',
  'support_face','load_face','gap_mm','area_mm2','normal_dot','guide_x_faces','guide_y_faces',
  'confirmed','guide','young_mpa','poisson','force_n','penalty_n_mm3']
const contactOutputs=['reaction_z_n','balance_error','max_displacement_mm','contact_force_n','shear_force_n',
  'contact_area_mm2','max_overclosure_mm','contact_points','iterations']
const fixed=[...identity,'job_id','revision','condition','analysis','solver_sha256','pid','exit_code','submitted_at','started_at','finished_at',
  'outputs_sha256','name','nodes','elements','element_types','modes','constrained_dofs','previous_job_id',
  'report_plan_sha256','report_targets','canceled_targets','mesh_id','candidate_sha256',
  'kind','version','model',...contactInputs]
const readings=['frequencies_hz','max_displacement','reaction_force','results',...contactOutputs]
const token=(kind,value)=>typeof value==='string'&&new RegExp('^'+kind+'-[0-9a-f]{32}$').test(value)
const digest=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v)
const time=v=>typeof v==='string'&&Number.isFinite(Date.parse(v))
const equalFields=(a,b,keys)=>keys.every(k=>same(a[k],b[k]))

// 接触票据平铺冻结条件。力学票据的模型和工况嵌套保存，均须与顶层身份一致。
function meshOriginal(j) {
  const m=isContact(j)?j:j.model
  if (!m||!new RegExp('^'+j.analysis+'-[a-f0-9]{64}$').test(j.model_id)||
      ![j.mesh_id,j.candidate_sha256,m.mesh_sha256,m.topology_sha256].every(digest)||
      ['revision','condition','normalized_sha256'].some(k=>Object.hasOwn(j,k)))return false
  if (isContact(j)) {
    const positive=n=>Number.isSafeInteger(n)&&n>0
    return j.confirmed===true&&j.guide==='xmin-ymin'&&
      [j.master_body,j.slave_body,j.master_face,j.slave_face,j.support_face,j.load_face].every(positive)&&
      [j.guide_x_faces,j.guide_y_faces].every(v=>Array.isArray(v)&&v.length===2&&v.every(positive))&&
      [j.young_mpa,j.poisson,j.force_n,j.penalty_n_mm3].every(Number.isFinite)
  }
  return j.kind===j.analysis&&j.version===1&&m.settings?.confirmed===true&&
    equalFields(m,j,['mesh_id','candidate_sha256','model_id','input_sha256'])&&
    equalFields(m.settings,j,['mesh_id','candidate_sha256'])
}

function original(j) {
  const files=isMesh(j)?meshFiles:isDeck(j)?deckFiles:modelFiles
  if (isMesh(j)) {
    if (!meshOriginal(j))return false
  } else if (isDeck(j)) {
    if (j.revision!=='R05'||j.condition!=='eight'||
        ['analysis','normalized_sha256','max_displacement','reaction_force','modes'].some(k=>Object.hasOwn(j,k)))return false
  } else if (!['frequency','static'].includes(j.analysis)||!token('model',j.model_id)||!digest(j.normalized_sha256)||
      Object.hasOwn(j,'revision')||Object.hasOwn(j,'condition'))return false
  return !j.summary&&j.exit_code===0&&
    ['job','ticket','run'].every(k=>token(k,j[k+'_id']))&&
    typeof j.request_id==='string'&&/^[\p{L}\p{N}_][\p{L}\p{N}_.:-]{0,127}$/u.test(j.request_id)&&
    [j.input_sha256,j.solver_sha256].every(digest)&&
    Number.isSafeInteger(j.pid)&&j.pid>0&&[j.submitted_at,j.started_at,j.finished_at].every(time)&&
    Object.keys(j.outputs_sha256??{}).length===files.length&&files.every(name=>digest(j.outputs_sha256?.[name]))
}

function historyValid(j) {
  const attempts=j.extractions??[]
  if (!Array.isArray(attempts)||!attempts.length)return false
  const seen=new Set()
  let previous=null
  for (const attempt of attempts) {
    if (!token('extract',attempt?.extraction_id)||seen.has(attempt.extraction_id)||
        attempt.previous_extraction_id!==(previous?.extraction_id??null)||
        attempt.interrupted!==undefined&&typeof attempt.interrupted!=='boolean'||
        attempt.interrupted&&(!previous||attempt.status!=='incomplete')||
        previous?.status==='completed'||!['completed','incomplete'].includes(attempt.status)||
        !time(attempt.started_at)||!time(attempt.finished_at)||typeof attempt.message!=='string')return false
    seen.add(attempt.extraction_id)
    previous=attempt
  }
  const pending=j.pending_extraction
  if (pending!=null&&(j.status!=='incomplete'||previous.status!=='incomplete'||j.can_reextract!==false||
      !token('extract',pending.extraction_id)||seen.has(pending.extraction_id)||
      !time(pending.started_at)||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(pending.started_at)))return false
  return j.extraction_id===previous.extraction_id&&(!j.can_reextract||previous.status==='incomplete')
}

function complete(j) {
  if (j.status==='incomplete')return j.results==null&&contactOutputs.every(k=>j[k]==null)&&
    j.max_displacement==null&&[j.frequencies_hz,j.reaction_force].every(v=>v==null||Array.isArray(v)&&!v.length)
  if (j.status!=='completed'||j.can_reextract!==false)return false
  if (isContact(j))return completeContact(j)&&contactOutputs.every(k=>Number.isFinite(j[k]))
  if (isMechanics(j))return completeMechanics(j)
  if (isDeck(j))return Array.isArray(j.frequencies_hz)&&j.frequencies_hz.length===6&&
    j.frequencies_hz.every((v,i,values)=>Number.isFinite(v)&&v>0&&(!i||v>=values[i-1]))
  if (j.analysis==='frequency')return Number.isInteger(j.modes)&&j.modes>0&&
    Array.isArray(j.frequencies_hz)&&j.frequencies_hz.length===j.modes&&j.frequencies_hz.every(v=>Number.isFinite(v)&&v>=0)
  return Number.isFinite(j.max_displacement)&&j.max_displacement>=0&&
    Array.isArray(j.reaction_force)&&j.reaction_force.length===3&&j.reaction_force.every(Number.isFinite)
}

// POST 回执只用来核对，输出由监控页重新读取。后续尝试必须保留已见过的历史。
function follows(prior,j) {
  const attempts=prior.extractions??[]
  // 已看见领取号后，只接受同一笔待核实状态或这笔尝试的最终记录。
  const pending=prior.pending_extraction
  const next=j.extractions[attempts.length]??j.pending_extraction
  if (pending&&(!next||!equalFields(pending,next,['extraction_id','started_at'])))return false
  return equalFields(prior,j,fixed)&&same(attempts,j.extractions.slice(0,attempts.length))
}

function receiptValid(prior,result) {
  if (!result||!original(result)||!historyValid(result)||!follows(prior,result)||
      result.extractions.length<=prior.extractions.length||!complete(result))return false
  const latest=result.extractions.at(-1)
  if (latest.status!==result.status)return false
  if (!prior.pending_extraction)return true
  return result.extractions.length===prior.extractions.length+1&&latest.interrupted===true&&
    result.pending_extraction==null&&result.can_reextract===true
}

function receipt(prior,raw) {
  if (!raw||!isMesh(prior))return raw
  if (raw.analysis!==undefined&&raw.analysis!==prior.analysis)throw Error('分析类型与原票据不匹配。')
  return isContact(prior)?contactItem(raw):mechanicsItem(prior.analysis,raw)
}

export function mountExtraction({view,target,job,request,refresh,monitor}) {
  const {session,esc}=view
  const mesh=isMesh(job),deck=isDeck(job)
  const feature=mesh?'hasMeshExtraction':deck?'hasDeckExtraction':'hasModelExtraction'
  if (session[feature]!==true)return
  if (!sessions.has(session))sessions.set(session,{busy:new Set(),verified:new Map()})
  const {busy,verified}=sessions.get(session)
  const id=target.dataset.id,last=verified.get(id)
  if (!last&&!job.extraction_id&&!job.extractions?.length&&!job.can_reextract&&job.pending_extraction==null)return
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
      '第 '+(i+1)+' 次 · '+(item.interrupted?'提取中断，未完成':item.status==='completed'?'提取完成':'输出不完整'),
      '提取号　'+item.extraction_id,item.started_at+' 至 '+item.finished_at,item.message,
    ].join('\n')).join('\n\n')
    actions.insertAdjacentHTML('beforebegin','<p class="ve-sub">最近提取号　'+esc(job.extraction_id)+'</p><details data-extraction-history><summary>提取记录 · '+attempts.length+
      ' 次</summary><pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(rows)+'</pre></details>')
  }
  if (job.pending_extraction) {
    actions.insertAdjacentHTML('beforebegin','<p class="ve-note" data-extraction-pending>已领取，尚无完成记录，可能仍在提取。<br>待核实提取号　'+
      esc(job.pending_extraction.extraction_id)+'<br>领取时间　'+esc(job.pending_extraction.started_at)+'</p>')
  } else if (attempts.at(-1).interrupted) {
    actions.insertAdjacentHTML('beforebegin','<p class="ve-note" data-extraction-interrupted>已核实上次提取中断，已记录为未完成。未自动重新提取。</p>')
  }
  if (deck&&job.input_sha256!==session.deck) {
    actions.insertAdjacentHTML('beforebegin','<p class="ve-sub">输入与当前八孔模型不一致，仅可回看原票据。</p>')
    return
  }
  if (job.status!=='incomplete'||!job.pending_extraction&&job.can_reextract!==true||attempts.at(-1).status==='completed')return
  const captured=structuredClone(job),workspace=session.workspace
  const pending=captured.pending_extraction
  const current=()=>view.session===session&&workspace===session.workspace&&session[feature]===true&&
    (!deck||session.deck===captured.input_sha256)&&same(job,captured)
  const action=pending?'核实中断':'重新提取'
  const button=document.createElement('button')
  button.type='button'
  button.className='btn'
  button.dataset[pending?'extractInterruption':'modelExtract']=''
  button.textContent=action
  actions.prepend(button)
  button.onclick=()=>{
    if (!button.isConnected||!current()||busy.has(id)||target.dataset.id!==id)return
    // 本次失败号就是幂等键。只有服务端可在原票据上登记下一次提取号。
    const keys=mesh?meshIdentity:deck?deckIdentity:identity
    const payload=Object.fromEntries([...keys,'extraction_id'].map(k=>[k,captured[k]]))
    const fields=['作业　'+id,'票据　'+captured.ticket_id,'运行号　'+captured.run_id,'请求号　'+captured.request_id,'失败提取号　'+captured.extraction_id]
    if (pending) {
      payload.interrupted_extraction_id=pending.extraction_id
      fields.push('待核实提取号　'+pending.extraction_id,'领取时间　'+pending.started_at)
    }
    const name=deck?'前端盖 · R05 · 八孔固定 · 六阶模态':captured.name
    if (mesh)fields.push('模型　'+captured.model_id,'网格版本　'+captured.mesh_id,'候选 SHA-256　'+captured.candidate_sha256)
    fields.push('输入 SHA-256　'+captured.input_sha256)
    const note=pending?'本机服务将核对原始文件和提取状态。仅在确认无人提取且原件完整后补记一次未完成尝试。不会重新提取、启动求解或自动采信。':
      '仅重读本次运行的原始结果，不启动求解，不自动采信。原票据、运行号和历史尝试保留。'
    view.modal(pending?'核实提取是否中断':'重新提取原始结果','<p>'+esc(name)+'</p>'+
      '<div class="ve-note">'+note+'</div>'+
      '<pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(fields.join('\n'))+'</pre>'+
      '<p role="alert" class="ve-red"></p><div class="ve-act"><button class="btn" data-extract-back>返回作业</button>'+
      '<button class="btn primary" data-extract-confirm>确认'+action+'</button></div>',body=>{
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
          const path=mesh?'/'+captured.analysis+'/jobs/':deck?'/jobs/':'/model-jobs/'
          const result=receipt(captured,await request(path+id+'/extract',payload))
          if (!receiptValid(captured,result))
            throw Error('提取号、原始运行或输出与本次确认不匹配。')
          verified.set(id,structuredClone(result))
          await refresh()
          if (body.isConnected&&current())monitor(id)
        } catch (error) {
          if (body.isConnected)alert.textContent=(pending?'无法确认提取是否中断。':'未核实提取回执。')+error.message+' 请返回作业核对。'
        } finally {
          busy.delete(id)
          back.disabled=false
        }
      }
    },560)
  }
}
