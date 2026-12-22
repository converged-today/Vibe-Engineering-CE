// 第 05、09 章。停止请求只针对本次受管运行。进程退出和请求登记分别核对。
import {same} from './mechanics-state.js'
import {analysisName} from './models.js'
import {belongsToAnalysis,checkReceipt,verifyRequest} from './external-analysis.js'

const stamp=value=>typeof value==='string'&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(value)&&Number.isFinite(Date.parse(value))
const token=(kind,id)=>typeof id==='string'&&new RegExp('^'+kind+'-[0-9a-f]{32}$').test(id)
const digest=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value)
const known=new WeakMap()

export const stopRequested=job=>token('run',job.run_id)&&stamp(job.stop_requested_at)
export const stopped=job=>job.status==='canceled'&&stopRequested(job)

function writable(view) {
  const tab=view.active?.()
  return view.session.hasJobStop===true&&!tab?.vtLook&&
    !['archive','cadHistory','caeHistory','evidence','staticResult'].includes(tab?.k)&&
    !view.s?.recoveredFrom&&view.db?.().systems?.find(row=>row[0]===view.sys?.())?.[6]!=='restored'
}

function independent(job) {
  return job.report_plan_sha256==null&&[job.report_targets,job.canceled_targets].every(v=>v==null||Array.isArray(v)&&!v.length)
}

function controlled(job) {
  return !job.summary&&job.status==='running'&&
    job.finished_at==null&&job.exit_code==null&&independent(job)&&stamp(job.started_at)&&
    Number.isSafeInteger(job.pid)&&job.pid>0&&['job','ticket','run'].every(k=>token(k,job[k+'_id']))&&
    typeof job.request_id==='string'&&/^[\p{L}\p{N}_][\p{L}\p{N}_.:-]{0,127}$/u.test(job.request_id)&&
    digest(job.input_sha256)&&digest(job.solver_sha256)
}

export const canStop=job=>controlled(job)&&job.can_stop===true&&job.stop_requested_at==null&&
  job.force_requested_at==null&&job.force_token==null

export const canForceStop=job=>controlled(job)&&job.can_stop!==true&&stopRequested(job)&&
  job.stop_state==='timeout'&&token('force',job.force_token)&&job.force_requested_at==null

const fixed=['job_id','ticket_id','request_id','run_id','input_sha256','solver_sha256','pid','started_at',
  'submitted_at','previous_job_id','name','model_id','analysis','normalized_sha256','condition','revision',
  'kind','model','version','mesh_id','mesh_sha256','topology_sha256','candidate_sha256',
  'master_face','slave_face','master_body','slave_body','support_face','load_face','guide','guide_x_faces',
  'guide_y_faces','young_mpa','poisson','force_n','penalty_n_mm3','confirmed','nodes','elements','modes','element_types']
const sameRun=(a,b)=>fixed.every(k=>same(a[k],b[k]))

export function verifyStop(job,result) {
  const force=canForceStop(job)
  if ((!force&&!canStop(job))||!result||result.summary||!sameRun(job,result)||!independent(result)||
      (force&&(job.stop_requested_at!==result.stop_requested_at||!stamp(result.force_requested_at)||
        result.force_token!=null||result.status==='running'&&result.stop_state!=='requested'))||
      result.can_stop===true||!stopRequested(result)||
      (result.status==='running'?result.finished_at!=null||result.exit_code!=null:
        !['completed','failed','incomplete','canceled'].includes(result.status)||!stamp(result.finished_at)))
    throw Error('停止回执与本次确认的运行不匹配。')
}

function context(view,job) {
  if (!job.model_id)return job.revision==='R05'&&job.condition==='eight'&&job.input_sha256===view.session.deck?
    {name:'前端盖 · R05 · 八孔固定 · 六阶模态'}:null
  const name=job.name+' · '+analysisName(job)
  if (!job.request_id.startsWith('inp.'))return {name}
  // 只从原分析的请求记录定位提交时的设计和工况，禁止用当前选择或同名模型代替。
  const refs=[]
  for (const node of view.s?.nodes||[])for (const entry of node.externalSubmissions||[]) {
    if (entry.request_id===job.request_id&&belongsToAnalysis(view,node,entry))refs.push(entry)
  }
  if (refs.length!==1)return null
  const ref=refs[0]
  try {checkReceipt(ref,job)} catch {return null}
  const {analysis_id,revision,case_id,system_id}=ref.scope
  return {name:name+' · 系统 '+system_id+' · 分析 '+analysis_id+' · 工况 '+case_id+' · 设计 '+revision,ref}
}

function duration(start) {
  const seconds=Math.floor((Date.now()-Date.parse(start))/1000)
  if (seconds<0)return '时间待核对'
  return Math.floor(seconds/3600)+' 小时 '+Math.floor(seconds/60)%60+' 分 '+seconds%60+' 秒'
}

export function mountJobStop({view,target,job,path,current,request,readTicket,verifyTicket,refresh,monitor}) {
  const {session,esc}=view
  if (!session.hasJobStop)return
  if (!known.has(session))known.set(session,new Map())
  const runs=known.get(session)
  const id=job.job_id,run=id+'/'+job.run_id
  const force=canForceStop(job),key=force?run+'/force':run
  if (stopRequested(job))runs.set(run,job.stop_requested_at)
  if (stamp(job.force_requested_at))runs.set(run+'/force',job.force_requested_at)
  const actions=target.querySelector('.ve-act')
  if (!actions)return
  if (stopRequested(job)&&(job.status==='running'||stamp(job.force_requested_at))) {
    const note=document.createElement('p')
    note.className='ve-sub'
    note.dataset.stopState=''
    note.textContent=stamp(job.force_requested_at)?'强制终止请求已登记　'+job.force_requested_at:
      force?'正常停止已超时。可以继续等待，或单独确认强制终止。':
      job.stop_state==='waiting'?'正常停止仍在等待，超时后可再次确认。':
      '当前执行器不支持强制终止或无法核实原进程，请继续等待并核对状态。'
    if (job.model_id&&job.status==='running')note.textContent+=' 求解器原有的最长运行时间保护仍然生效。'
    actions.before?.(note)
  } else if(job.status==='running'&&!job.summary&&independent(job)&&!canStop(job)) {
    const note=document.createElement('p')
    note.className='ve-sub'
    note.textContent='当前执行器不支持停止或未持有本次运行的控制句柄，请继续等待。'
    actions.before?.(note)
  }
  if (runs.has(key)||!force&&!canStop(job)||!writable(view)||!current())return
  const scope=context(view,job)
  if (!scope)return
  const captured=structuredClone(job),origin=structuredClone(scope.ref?.scope)
  const {workspace,projectId}=session,system=view.sys?.(),state=view.s
  const active=()=>view.session===session&&session.workspace===workspace&&session.projectId===projectId&&
    state===view.s&&system===view.sys?.()&&writable(view)
  const valid=()=>{
    if (!active()||!current()||!same(job,captured))return false
    const latest=context(view,captured)
    return latest&&latest.ref===scope.ref&&same(latest.ref?.scope,origin)
  }
  const stop=document.createElement('button')
  stop.type='button'
  stop.className='btn ve-red'
  stop.dataset[force?'jobForceStop':'jobStop']=''
  stop.textContent=force?'强制终止':'请求停止'
  actions.prepend(stop)
  stop.onclick=()=>{
    if (!stop.isConnected||target.dataset.id!==id||runs.has(key)||!valid())return
    const {ticket_id,request_id,input_sha256,run_id}=captured
    const fields=['作业　'+id,'票据　'+ticket_id,'运行号　'+run_id,'请求号　'+request_id,
      '开始时间　'+captured.started_at,'输入 SHA-256　'+input_sha256]
    if (force)fields.push('普通停止请求时间　'+captured.stop_requested_at)
    view.modal(force?'强制终止本次求解':'请求停止本次求解','<p>工况　'+esc(scope.name)+'</p>'+
      '<p>阶段　'+(force?'正常停止已超时':'求解中')+' · 已运行 '+duration(captured.started_at)+'</p>'+
      (force?'<div class="ve-note warn">强制终止无法撤销，未写完的结果和日志可能丢失。只针对本次受管进程，其他作业继续。依赖本次输出的报告和判定可能缺少数据。实际状态以退出回执为准。</div>':
      '<div class="ve-note warn">仅请求停止这一次运行，其他作业继续。若未产出完整结果，依赖本次输出的报告和判定将缺少数据。原票据、已有日志和历史结果保留。实际状态以进程退出回执为准。</div>')+
      '<pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(fields.join('\n'))+'</pre>'+
      '<p role="alert" class="ve-red"></p><div class="ve-act"><button class="btn" data-stop-back>'+(force?'继续等待':'返回作业')+'</button>'+
      '<button class="primary" data-stop-confirm>'+(force?'确认强制终止':'确认请求停止')+'</button></div>',body=>{
      const confirm=body.querySelector('[data-stop-confirm]'),back=body.querySelector('[data-stop-back]')
      const alert=body.querySelector('[role=alert]')
      back.onclick=()=>{if(body.isConnected&&active())monitor(id)}
      confirm.onclick=async()=>{
        if (confirm.disabled||runs.has(key)||!body.isConnected)return
        confirm.disabled=back.disabled=true
        runs.set(key,null)
        try {
          if (!valid())throw Error('运行状态或工作区已变化。')
          if (scope.ref)await verifyRequest(scope.ref)
          const latest=await readTicket(captured)
          if (!body.isConnected)return
          const allowed=force?canForceStop(latest)&&latest.stop_requested_at===captured.stop_requested_at&&
            latest.force_token===captured.force_token:canStop(latest)
          if (!valid()||!allowed||!sameRun(captured,latest))throw Error('本次运行已变化或不可停止。')
          const payload={ticket_id,request_id,input_sha256,run_id}
          if(force)Object.assign(payload,{stop_requested_at:captured.stop_requested_at,force_token:captured.force_token,confirmed:true})
          const result=verifyTicket(captured,await request(path+(force?'/force-stop':'/stop'),payload))
          verifyStop(captured,result)
          runs.set(key,result.stop_requested_at)
          if (!active())return
          await refresh()
          if (body.isConnected&&active())monitor(id)
        } catch (error) {
          if (body.isConnected)alert.textContent='未核实停止请求。'+error.message+' 请返回作业核对。'
        } finally {
          if (!runs.get(key))runs.delete(key)
          back.disabled=false
        }
      }
    },560)
  }
}
