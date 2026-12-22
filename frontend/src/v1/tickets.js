// 本机作业只读服务端票据。演示队列的计时器、工程备份和 Agent 均不接触这些记录。
import {openExternalHistory} from './external-mesh-binding.js'
import {belongsToAnalysis,checkReceipt} from './external-analysis.js'
import {comparisonScope} from './step-cases.js'
import {showConvergence} from './convergence.js'
import {selectModel,describeModel,analysisName} from './models.js'
import {mountExtraction} from './model-extraction.js'
import {logIdentity,mountJobLog} from './job-log.js'
import {jobBrowser} from './job-browser.js'
import {modelBatches} from './model-batches.js'
import {jobInbox} from './job-inbox.js'
import {restartDrill,restartLimit} from './restart-drill.js'
import {hostGuard,hostHint,isolatedHint,live} from './host-guard.js'
import {liveLogIdentity,mountLiveLog} from './job-live-log.js'
import {mountJobStop,stopped,stopRequested} from './job-stop.js'
import {prepareReport,showReport} from './model-reports.js'
import {contactItem,contactReport,completeContact,isContact} from './contact-results.js'

import {kinds,isMechanics,mechanicsItem,completeMechanics,mechanicsReport,mechanicsFields} from './mechanics-results.js'
import {availableKind,checkConnectors,mechanicsName,same} from './mechanics-state.js'

const contactJob=j=>isContact(j)||isMechanics(j)
const prefix=j=>isMechanics(j)?'/'+j.analysis:isContact(j)?'/contact':''
const normalize=(item,raw)=>isMechanics(item)?mechanicsItem(item.analysis,raw):isContact(item)?contactItem(raw):raw
const endpoint = '/api/personal'
const disabledHint='当前工程已停用 CalculiX。已提交的作业继续执行，可按原票据查看。'
const labels = {
  queued: '排队', running: '运行中', completed: '执行完成', failed: '失败',
  incomplete: '输出不完整', interrupted: '已中断', canceled: '已取消',
  starting: '正在启动', unknown: '待核实',
}
const finished = job => ['completed','failed','incomplete','interrupted'].includes(job.status) ||
  job.status==='canceled'&&(!job.run_id&&!job.stop_requested_at||stopped(job))
const pendingCheck = job => job.summary && job.status==='completed'
const validModes = job => job.status === 'completed' && !!job.run_id &&
  (job.model_id ? job.frequencies_hz?.length > 0 && job.frequencies_hz.length === job.modes :
    job.frequencies_hz?.length === 6) && job.frequencies_hz.every(v=>Number.isFinite(v) && (job.model_id ? v >= 0 : v > 0))

const validOutput = job => isMechanics(job)?completeMechanics(job):isContact(job)?completeContact(job):validModes(job) || (job.model_id && job.analysis === 'static' &&
  job.status === 'completed' && job.run_id && Number.isFinite(job.max_displacement) && job.max_displacement >= 0)
const modelInfo = j => ({
  model_id:j.model_id, name:j.name, input_sha256:j.input_sha256, normalized_sha256:j.normalized_sha256,
  nodes:j.nodes,elements:j.elements,analysis:j.analysis,modes:j.modes,
  element_types:j.element_types,constrained_dofs:j.constrained_dofs,
})

// 摘要只允许列表身份与执行状态进入本地记录，详情单独向完整校验接口读取。
function ticketSummary({job_id,ticket_id,request_id,input_sha256,run_id,submitted_at,status,stop_requested_at}) {
  if (!/^job-[a-f0-9]{32}$/.test(job_id) || !/^ticket-[a-f0-9]{32}$/.test(ticket_id) ||
      !/^[a-f0-9]{64}$/.test(input_sha256) || !request_id || !submitted_at ||
      !Object.hasOwn(labels,status)) throw Error('作业摘要缺少有效票据。')
  return {summary:true,job_id,ticket_id,request_id,input_sha256,run_id,submitted_at,status,stop_requested_at}
}

function modelSummary(j) {
  const {model_id,normalized_sha256,analysis,name}=j
  if (!/^model-[a-f0-9]{32}$/.test(model_id) || !/^[a-f0-9]{64}$/.test(normalized_sha256) ||
      !['frequency','static'].includes(analysis) || typeof name!=='string') throw Error('作业摘要与输入模型不匹配。')
  const report_plan_sha256=j.report_plan_sha256
  if (report_plan_sha256!=null&&!/^[a-f0-9]{64}$/.test(report_plan_sha256)) throw Error('报告计划摘要无效。')
  return {...ticketSummary(j),model_id,normalized_sha256,analysis,name,report_plan_sha256}
}

export function connectTickets(view) {
  const {deck,workspace,hasModels,hasContact,hasJobSummaries,hasDeckSummaries,hasModelSummaries} = view.session
  if (!deck && !hasModels) return null
  const host=hostGuard(view)
  const disabled=()=>view.s?.enabled?.CalculiX===false
  const available=kinds.filter(k=>availableKind(view.session,k))
  const {esc,button} = view
  const key = 've.ccx.' + workspace + '.' + deck
  const headers = {'X-VE-Workspace':workspace, ...(deck ? {'X-VE-Deck':deck} : {})}
  let pending = ''
  try { pending = sessionStorage.getItem(key) || '' } catch {}
  const modelKey = 've.models.' + workspace
  let retry = null
  try {retry = JSON.parse(sessionStorage.getItem(modelKey))} catch {}
  function rememberModel(value) {
    retry = value
    try {
      if (value) sessionStorage.setItem(modelKey,JSON.stringify(value))
      else sessionStorage.removeItem(modelKey)
    } catch {}
  }
  let jobs = [], sending = false, unavailable = false, generation = 0, timeout
  const notices=new WeakMap(),contexts=new WeakMap()
  const browser=jobBrowser(view,item=>monitor(item.job_id,item))
  const batches=modelBatches(view,item=>monitor(item.job_id,item),refresh,describe)
  const inbox=jobInbox(view,()=>jobs,describe,item=>monitor(item.job_id,item))
  const drill=restartDrill(view)
  const busy = () => sending || jobs.some(live)
  const launchState=previous=>disabled()?'disabled title="'+disabledHint+'"':blocked(previous)?'disabled':''
  const blocked = previous => {
    if (sending) return true
    if (!view.session.hasScheduler) return !previous && (busy()||host.active)
    if (previous && (previous===retry?.requestId || previous===pending)) return false
    return !!(retry || pending)
  }
  const associated=j=>j.request_id?.startsWith('inp.')||j.request_id?.startsWith('step.')
  function remember(id) {
    pending = id
    try {
      if (id) sessionStorage.setItem(key,id)
      else sessionStorage.removeItem(key)
    } catch {}
  }

  async function request(suffix, json, timeoutMs=15000) {
    if (!host.current())throw Error('工作区已切换，请重新打开。')
    const commandHeaders=json?{...headers,'Content-Type':'application/json'}:headers
    // 仅新登记附加派发范围。冻结、读票、撤销和停止均按原作业身份办理。
    if (json&&/\/(?:report-)?jobs$/.test(suffix)) {
      if (disabled())throw Error(disabledHint)
      const project=view.session.projectId,system=view.sys?.()
      if (project&&system) {
        commandHeaders['X-VE-Project-Id']=project
        commandHeaders['X-VE-System-Id']=encodeURIComponent(system)
      }
    }
    const response = await fetch(endpoint+suffix, {
      cache:'no-store', signal:AbortSignal.timeout(timeoutMs),
      ...(json ? {method:'POST', body:JSON.stringify(json)} : {}),
      headers:commandHeaders,
    })
    const data = await response.json()
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '本机作业请求失败，请核对输入和求解程序。')
    if (!host.current() || response.headers.get('X-VE-Workspace') !== workspace) throw Error('工作区已切换，请重新打开。')
    return data
  }

  async function summaryList(path,project) {
    const list=await request(path)
    return {jobs:list.jobs.map(project)}
  }

  async function summaries(analysis) {
    if (!hasJobSummaries) {
      return summaryList('/'+analysis+'/jobs',j=>normalize({analysis},j))
    }
    return summaryList('/'+analysis+'/job-summaries',j=>{
      const {model_id,candidate_sha256,mesh_id}=j
      if (!new RegExp('^'+analysis+'-[a-f0-9]{64}$').test(model_id) ||
          ![candidate_sha256,mesh_id].every(v=>/^[a-f0-9]{64}$/.test(v))) throw Error('作业摘要与模型不匹配。')
      return {...ticketSummary(j),analysis,name:mechanicsName(analysis)+' · '+model_id.slice(-8),
        model_id,candidate_sha256,mesh_id}
    })
  }

  async function refresh() {
    clearTimeout(timeout)
    if (!host.current())return
    const sequence = ++generation
    if (view.scheduler) void Promise.resolve(view.scheduler.refresh()).catch(()=>{})
    try {
      const lists = await Promise.allSettled([
        deck ? (hasDeckSummaries ? summaryList('/job-summaries',ticketSummary) : request('/jobs')) : null,
        hasModels ? (hasModelSummaries ? summaryList('/model-job-summaries',modelSummary) : request('/model-jobs')) : null,
        ...available.map(summaries),
        hasContact ? summaries('contact'):null,
      ])
      if (sequence !== generation||!host.current()) return
      const prior=host.hint
      const {jobs:updated,missing:unverified}=host.reconcile(lists.flatMap(r=>r.status==='fulfilled'?r.value?.jobs||[]:[]))
      updated.sort((a,b)=>String(b.submitted_at).localeCompare(String(a.submitted_at)))
      const missing=unverified||lists.some(r=>r.status==='rejected')
      const changed = prior!==host.hint || unavailable!==missing || JSON.stringify(updated) !== JSON.stringify(jobs)
      jobs = updated
      unavailable = missing
      inbox.update(updated)
      if (pending && jobs.some(j=>!j.model_id && j.request_id === pending)) remember('')
      if (retry && jobs.some(j=>j.model_id === retry.model.model_id && j.request_id === retry.requestId &&
          j.input_sha256===retry.model.input_sha256&&(j.report_plan_sha256??null)===(retry.plan?.plan_sha256??null))) rememberModel(null)
      if (changed) view.jobRender()
      const monitor = document.getElementById('ticket-monitor')
      if (monitor && (changed || monitor.dataset.live === 'true')) await inspect(monitor)
    } catch {
      if (sequence === generation&&host.current()) {
        host.reconcile([])
        unavailable = true
        jobs = []
        view.jobRender()
      }
    } finally {
      if (sequence === generation&&host.current()) timeout = setTimeout(refresh, busy()?800:view.jobsShown?3500:10000)
    }
  }

  function describe(j) {
    if (j.status==='running'&&stopRequested(j))return '终止中'
    if (stopped(j))return '已停止'
    if (j.status==='canceled')return j.run_id||j.stop_requested_at?'待核实':'已取消排队'
    if (pendingCheck(j)) return '已执行 · 输出待核验'
    if (j.status === 'completed' && !validOutput(j)) return '输出不完整'
    return labels[j.status] || '待核实'
  }

  function rows() {
    const warning = unavailable ? '<div class="ve-note ve-red">部分本机票据暂不可读，请检查服务。仅显示本次核对成功的记录。</div>' : ''
    const pending=view.session.hasSchedulerResources&&view.scheduler?.status?.pending
    const queue=new Map(pending?pending.map((p,index)=>[p.ticket_id,{...p,index}]):[])
    const position=j=>j.status==='queued' && queue.get(j.ticket_id)?.job_id===j.job_id ? queue.get(j.ticket_id):null
    const rank=j=>position(j)?.index ?? (live(j)?-1:queue.size)
    const ordered=queue.size?[...jobs].sort((a,b)=>rank(a)-rank(b)):jobs
    return (host.hint?'<div class="ve-note" role="status" data-host-notice>'+esc(host.hint)+'</div>':'') + warning + (ordered.map(j=>{
      const item=position(j)
      const resources=item?'排队第 '+(item.index+1)+' 项 · 申请 '+item.cpu_threads+' 线程 · 内存 '+item.memory_mib+
        ' MiB · 磁盘 '+item.disk_mib+' MiB'+(item.reason?' · '+esc(item.reason):''):''
      const name = j.model_id ? esc(j.name) : '前端盖 · 八孔固定'
      const id = esc(j.job_id)
      const state = validOutput(j)?'ve-chip':live(j)||pendingCheck(j)?'ve-tag':'ve-red'
      return `<div class="ve-job" data-real-job="${id}" title="双击核对原作业" data-status="${esc(j.status)}">
        <div class="ve-job-name ve-ellipsis"><b>${name}</b><br><small class="ve-sub" title="${esc(j.ticket_id)}">${j.model_id ? analysisName(j) : 'R05'} · CalculiX · 本机实算</small></div>
        <span class="${state}">${describe(j)}</span>
        ${item?'<small class="ve-sub" data-resources>'+resources+'</small>':live(j)?'<progress aria-label="求解进度"></progress>':''}
        <small class="ve-sub ve-ellipsis">${esc(j.run_id || j.ticket_id)}</small>
        <div class="ve-fill"></div>
        ${item?.index>0?button('ccxOrder:up:'+id+':'+j.ticket_id,'上移','arrow-up')+button('ccxOrder:top:'+id+':'+j.ticket_id,'置顶','arrow-up-to-line'):''}
        ${j.report_plan_sha256?view.session.hasModelReports&&j.status!=='unknown'?button('ccxReport:'+id,'报告项','file-text'):''
          :view.session.hasJobCancel && j.status==='queued'?button('ccxCancel:'+j.job_id,'撤销排队','square'):''}
        ${button('ccxMonitor:'+j.job_id,'监控','chart-line')}
        ${validOutput(j)||pendingCheck(j)?button('ccxResult:'+j.job_id,'查看输出','arrow-right','ve-blue'):''}
      </div>`
    }).join(''))
  }

  const routeFor=j=>contactJob(j)?prefix(j)+'/jobs/':j.model_id?'/model-jobs/':'/jobs/'
  async function readTicket(expected) {
    const raw=await request(routeFor(expected)+encodeURIComponent(expected.job_id))
    return verifyTicket(expected,raw)
  }

  function verifyTicket(expected,raw) {
    const job=normalize(expected,raw)
    const keys=['job_id','ticket_id','request_id','model_id','input_sha256','submitted_at']
    if (contactJob(expected)) keys.push('candidate_sha256','mesh_id')
    else if (expected.model_id) keys.push('normalized_sha256','analysis','name')
    if ((expected.report_plan_sha256??null)!==(job.report_plan_sha256??null)) throw Error('报告计划与原票据不匹配。')
    if (expected.run_id || expected.status==='completed') keys.push('run_id')
    if (expected.stop_requested_at)keys.push('stop_requested_at')
    if (job.stop_requested_at!=null&&!stopRequested(job))throw Error('停止请求与运行记录不匹配。')
    if (keys.some(k=>expected[k]!==job[k]) ||
        (isMechanics(expected) && !expected.summary && !same(expected.model,job.model))) throw Error('票据与请求不匹配。')
    return job
  }

  // 仅在打开已存结果或选择收敛对比时读取候选作业，逐个核验以限制原始场的并发读取。
  async function checkedJobs(kind,select,active=()=>true) {
    const list=await summaries(kind)
    const checked=[]
    for (const j of list.jobs) {
      if (!active()) return []
      if (!j.run_id || j.status!=='completed' || !await select(j)) continue
      if (!active()) return []
      const job=j.summary?await readTicket(j):j
      if (validOutput(job)) checked.push(job)
    }
    return checked
  }

  const inspections=new WeakMap(),streams=new WeakMap()
  async function inspect(target) {
    const id=target.dataset.id,token=Symbol()
    inspections.set(target,token)
    const active=()=>target.isConnected&&contexts.get(target)?.()&&target.dataset.id===id&&inspections.get(target)===token
    try {
      const notice=notices.get(target)
      const expected = notice||jobs.find(j=>j.job_id === id)
      if (!expected) throw Error('未找到本机票据。')
      const job=await readTicket(expected)
      if(expected.status==='unknown'&&job.status!=='unknown')throw Error('原作业状态已变化，请刷新列表后核对原票据。')
      if(notice&&(job.run_id!==notice.run_id||job.status!==notice.status))throw Error('作业状态已变化，请刷新列表后核对原票据。')
      if (!active()) return
      target.dataset.live = String(live(job))
      const paged=view.session.hasJobLogs
      const identity=view.session.hasJobLiveLogs&&liveLogIdentity(job)
      const previous=streams.get(target)
      const retain=identity&&previous?.log.isConnected&&previous.session===view.session&&same(previous.identity,identity)
      const archive=previous?.log.open&&paged&&logIdentity(job)&&
        Object.keys(previous.identity).every(k=>previous.identity[k]===job[k])
      // 轮询只推进当前运行的日志。输入框、选区和暂停位置不随票据刷新销毁。
      if (retain&&same(previous.job,job)&&same(previous.expected,expected)) {
        void previous.stream.poll()
        return
      }
      if (!retain)streams.delete(target)
      const showLog=paged?logIdentity(job):(!job.model_id&&validModes(job))||(contactJob(job)&&validOutput(job))
      const fields = [
        ['票据',job.ticket_id],['作业',job.job_id],['运行号',job.run_id || '尚未启动'],
        ['请求号',job.request_id],['输入 SHA-256',job.input_sha256],
        ...(isMechanics(job)?mechanicsFields(job.model):isContact(job)?[['模型',job.model_id],['网格 SHA-256',job.mesh_sha256],
          ['面映射 SHA-256',job.topology_sha256],['接触候选 SHA-256',job.candidate_sha256],
          ['支承面',job.support_face],['载荷面',job.load_face],['弹性模量 · MPa',job.young_mpa],['泊松比',job.poisson]]:
          job.model_id?[['模型',job.model_id],['求解文件 SHA-256',job.normalized_sha256]]:[]),
      ]
      const info = `<div class="ve-row"><b class="ve-ellipsis">${job.model_id?esc(job.name):'前端盖 · R05 · 八孔固定'}</b><div class="ve-fill"></div>
        <span class="ve-tag">${describe(job)}</span></div>
        <p class="ve-sub">CalculiX 2.24 · ${job.model_id?analysisName(job):'六阶模态'} · 本机实算 · 未采信</p>
        ${contactJob(job)?(isMechanics(job)?mechanicsReport(job,esc):contactReport(job,esc))+'<p class="ve-sub">运行号　'+esc(job.run_id || '尚未启动')+'</p><details><summary>冻结输入与票据</summary>':''}
        <pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">${fields.map(([k,v])=>k+'　'+esc(String(v))).join('\n')}</pre>
        ${contactJob(job)?'</details>':''}
        ${validModes(job)?job.frequencies_hz.map((hz,i)=>`<div class="ve-job" data-mode="${i+1}">第 ${i+1} 阶<span class="ve-fill"></span>${hz.toFixed(3)} Hz</div>`).join(''):''}
        ${validOutput(job) && job.analysis==='static'?`<div class="ve-job" data-displacement>最大位移<span class="ve-fill"></span>${job.max_displacement.toPrecision(7)} · 输入长度单位</div>`:''}
        ${validOutput(job) && job.analysis==='static' && job.reaction_force?.length===3
          ? `<div class="ve-job" data-reaction>支承反力合计 · X / Y / Z<span class="ve-fill"></span>${job.reaction_force.map(v=>v.toPrecision(5)).join(' / ')} · 输入力单位</div>` : ''}
        <details id="ccx-files"><summary>执行记录与文件摘要</summary><pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">${[
          ['提交',job.submitted_at],['启动',job.started_at],['请求停止',job.stop_requested_at],['结束',job.finished_at],
          ['进程号',job.pid],['退出码',job.exit_code],['前次作业',job.previous_job_id],
          ['求解器 SHA-256',job.solver_sha256],...Object.entries(job.outputs_sha256 || {}),
          ['日志 SHA-256',job.log_sha256],
        ].filter(([,value])=>value!=null).map(([k,value])=>esc(k)+'　'+esc(value)).join('\n')}</pre></details>`
      const actions = `${paged&&!showLog&&job.run_id&&(['completed','failed','incomplete'].includes(job.status)||stopped(job))?'<p class="ve-sub">缺少可核实的运行信息或日志摘要，无法读取求解日志。</p>':''}
        ${stopRequested(job)?'<p class="ve-sub" data-stop-time>停止请求已登记　'+esc(job.stop_requested_at)+(job.status==='running'?' · 等待进程退出':'')+'</p>':''}
        ${live(job)||job.status==='unknown'?'<p class="ve-note" data-host-notice>'+esc(live(job)?hostHint:isolatedHint)+'</p>':''}
        ${restartLimit(job)?'<p class="ve-sub" data-restart-limit>'+esc(restartLimit(job))+'</p>':''}
        ${job.message?`<p class="ve-note">${esc(job.message)}</p>`:''}
        <div class="ve-act">${button('ccxMonitor:'+job.job_id,'刷新','refresh-cw','btn')}
        ${finished(job) && !disabled() && !blocked() && !associated(job) && !contactJob(job) && (job.model_id || job.input_sha256===deck) ? button(job.model_id?'modelRerun:'+job.job_id:'ccxSubmit','主动重算','play','primary'):''}</div>`
      if (retain) {
        target.querySelector('[data-running-info]').innerHTML=info
        target.querySelector('[data-running-actions]').innerHTML=actions
      } else if (identity) {
        target.innerHTML='<div data-running-info>'+info+'</div><details id="ccx-log" data-live-log><summary>实时求解日志</summary></details><div data-running-actions>'+actions+'</div>'
      } else {
        const archived=showLog?'<details id="ccx-log"><summary>求解日志</summary><pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere"></pre></details>':''
        target.innerHTML=info+archived+actions
      }
      if(notice){
        target.querySelector('.ve-act')?.remove()
        const log=target.querySelector('#ccx-log')
        if(paged&&log){
          mountJobLog({view,target,job,log,path:routeFor(job)+encodeURIComponent(id),request,firstError:true})
          log.open=true
        }else log?.remove()
        return
      }
      if (job.analysis==='statics' && validOutput(job)) {
        const open=document.createElement('button')
        open.type='button'
        open.className='btn'
        open.dataset.staticField=''
        open.textContent='查看结果云图'
        open.onclick=()=>{
          view.close()
          view.open('staticResult',job.job_id+'~'+job.run_id)
        }
        target.querySelector('.ve-act').prepend(open)
      }
      if (view.session.hasMechanicsV4 && job.request_id?.startsWith('step.') &&
        ['gap','clamp'].includes(job.analysis) && validOutput(job)) {
        const compare=document.createElement('button')
        compare.type='button'
        compare.className='btn'
        compare.dataset.convergence=''
        compare.textContent='网格收敛对比'
        compare.onclick=async ()=>{
          compare.disabled=true
          try {
            const accepts=await comparisonScope(view,job)
            const other=await checkedJobs(job.analysis,j=>j.mesh_id!==job.mesh_id&&accepts(j),()=>compare.isConnected)
            const scoped=async(...args)=>{
              const ids=args[1]?.job_ids
              const verify=async()=>{
                if(!ids?.length)throw Error('请核对所选运行。')
                for(const key of ids){
                  const item=[job,...other].find(j=>j.job_id===key)
                  if(!item||!await accepts(item))throw Error('运行与原工况不匹配。')
                }
              }
              await verify()
              const data=await request(...args)
              await verify()
              return data
            }
            if (compare.isConnected) showConvergence(view,job,other,scoped,()=>monitor(id))
          } catch (e) {view.toast(e.message)}
          finally {compare.disabled=false}
        }
        target.querySelector('.ve-act').prepend(compare)
      }
      if (job.status==='unknown')return
      mountExtraction({view,target,job,request,refresh,monitor})
      const path=routeFor(job)+encodeURIComponent(id)
      const current=()=>{
        const items=jobs.filter(item=>item.job_id===id)
        return expected.status==='running'&&items.length===1&&same(items[0],expected)
      }
      mountJobStop({view,target,job,path,current,request,readTicket,verifyTicket,refresh,monitor})
      const log = target.querySelector('#ccx-log')
      if (!log)return
      if (identity) {
        const stream=retain?previous.stream:mountLiveLog({view,target,identity,log,path,request})
        streams.set(target,{identity,job,expected,log,stream,session:view.session})
        if (retain)void stream.poll()
        return
      }
      if (paged) {
        mountJobLog({view,target,job,log,path,request})
        if (archive)log.open=true
        return
      }
      log.ontoggle = async () => {
        if (!log.open) return
        const text = log.querySelector('pre')
        text.textContent = '正在核对本次运行…'
        try {
          const record = await request(path+'/log')
          if (!active()||!log.isConnected||!log.open)return
          if (record.job_id !== id || record.run_id !== job.run_id || typeof record.text !== 'string') {
            throw Error('日志与所选运行不匹配。')
          }
          text.textContent = record.text
        } catch (error) { if (active()&&log.isConnected&&log.open)text.textContent = error.message }
      }
    } catch (error) {
      if (active()) {
        const previous=streams.get(target)
        if (previous?.log.isConnected&&previous.identity.job_id===id) {
          previous.stream.suspend()
          previous.expected=null
          target.querySelector('[data-running-info]').textContent='无法读取指定作业。'+error.message
          target.querySelector('[data-running-actions]').textContent=''
          return
        }
        streams.delete(target)
        target.textContent = '无法读取指定作业。' + error.message
      }
    }
  }
  async function orderQueued(command) {
    const [action,id,ticket]=command.split(':')
    const item=jobs.find(j=>j.job_id===id && j.ticket_id===ticket && j.status==='queued')
    if (!view.scheduler || !item) return view.toast('排队状态已变化，请重新核对。')
    try {
      await view.scheduler.prioritize(item,action)
    } catch (error) {
      view.toast(error.message)
      void refresh()
    }
  }

  function openReport(id) {
    const job=jobs.find(j=>j.job_id===id)
    if (view.session.hasModelReports&&job?.report_plan_sha256&&job.status!=='unknown') showReport(view,job,readTicket,request,refresh)
  }

  function cancelQueued(id,canCancel=null) {
    const queued = jobs.find(j=>j.job_id===id)
    if (!view.session.hasJobCancel || queued?.status!=='queued'||queued.report_plan_sha256) return
    view.modal('撤销排队',`<p>${esc(queued.name || '前端盖 · 八孔固定')}</p>
      <p class="ve-sub">票据　${esc(queued.ticket_id)}</p>
      <div class="ve-note">只撤销这项尚未领取的作业。已启动的求解会继续运行，原票据保留。</div>
      <p class="ve-red" role="alert"></p>
      <div class="ve-act">${button('close','返回','','btn')}<button class="btn primary" data-cancel-queued>确认撤销</button></div>`,body=>{
      const confirm=body.querySelector('[data-cancel-queued]')
      confirm.onclick=async()=>{
        if (confirm.disabled || !body.isConnected) return
        confirm.disabled=true
        try {
          if(typeof canCancel==='function'&&!canCancel())throw Error('请返回原可编辑工作页核对。')
          const current=jobs.find(j=>j.job_id===id)
          if (current?.status!=='queued' || !same(queued,current)) throw Error('排队状态已变化，请重新核对。')
          const {ticket_id,request_id,input_sha256}=queued
          const raw=await request(routeFor(queued)+encodeURIComponent(id)+'/cancel',{ticket_id,request_id,input_sha256})
          const result=verifyTicket(queued,raw)
          if (result.status!=='canceled' || result.run_id) throw Error('未核实撤销回执，请检查作业状态。')
          if (body.isConnected) {view.close();view.toast('已撤销排队，原票据保留。')}
        } catch (error) {
          if (body.isConnected) body.querySelector('[role=alert]').textContent=error.message
        } finally {
          void refresh()
        }
      }
    })
  }
  function monitor(id,notice=null) {
    const {session,s}=view,{projectId}=session,system=view.sys?.()
    const item = notice||jobs.find(j=>j.job_id===id)
    view.modal('作业监控 · '+(item?.model_id?analysisName(item):'安装模态分析'),
      `<div id="ticket-monitor" data-id="${esc(id)}">正在核对本机票据…</div>`,
      body=>{
        const target=body.querySelector('#ticket-monitor')
        contexts.set(target,()=>view.session===session&&session.workspace===workspace&&session.projectId===projectId&&view.s===s&&view.sys?.()===system)
        if(notice)notices.set(target,notice)
        return inspect(target)
      },560)
  }

  function confirm() {
    if (deck) submit(null,pending)
  }

  function input() {
    if (!hasModels) return
    if (disabled())return view.toast(disabledHint)
    if (retry) submit(retry.model,retry.requestId,null,null,retry.plan)
    else selectModel(view,request,model=>submit(model))
  }

  async function rerun(id) {
    const expected = jobs.find(j=>j.job_id===id && j.model_id)
    if (!expected) return view.toast('未找到本机票据。')
    if (!finished(expected))return view.toast('原作业尚未确认结束，请先核对原票据。')
    if (associated(expected)) return view.toast('请回到原分析重新核对绑定与冻结输入。')
    if (retry) return view.toast('请先核对上次 INP 请求的回执。')
    try {
      const item=expected.summary||contactJob(expected)?await readTicket(expected):expected
      if (!finished(item))return view.toast('原作业尚未确认结束，请先核对原票据。')
      if(contactJob(item)){
        const fields=isMechanics(item)?mechanicsFields(item.model):[
          ['主面 / 从面',item.master_face+' / '+item.slave_face],
          ['支承面 / 加载面',item.support_face+' / '+item.load_face],
          ['压紧合力',item.force_n+' N'],['弹性模量',item.young_mpa+' MPa'],['泊松比',item.poisson]]
        return view.modal('原作业冻结输入 · 只读',
          '<p class="ve-note">旧票据缺少工况身份。请回原网格重新复核后运行。</p>'+
          fields.map(([key,value])=>'<p>'+esc(key)+'　'+esc(String(value))+'</p>').join('')+
          button('close','关闭','','btn'))
      }
      if (!retry) submit(modelInfo(item))
    } catch (e) {view.toast(e.message)}
  }

  function checkMesh(model,source) {
    // 已有具体工况时只复核该工况。共用同一网格的其他工况有独立条件。
    if (source) {source();return}
    if (model?.analysis==='joint'||model?.analysis==='clamp') return
    if (!model?.mesh_id) return
    for (const node of view.s.nodes) {
      for (const version of node.stepMesh?.versions||[]) {
        if (version.mesh_id===model.mesh_id) checkConnectors(version)
      }
    }
  }

  function submit(model,previous,source,link,savedPlan) {
    if (disabled())return view.toast(disabledHint)
    const {s}=view,project=view.session.projectId,system=view.sys?.()
    const issue=()=>disabled()||s?.enabled?.CalculiX===false?disabledHint:
      !host.current()||s!==view.s||project!==view.session.projectId||system!==view.sys?.()
        ?'工程或系统已变化，请重新确认。':''
    if (savedPlan&&!view.session.hasModelReports) return view.toast('本机服务暂不支持重送报告计划。')
    try {checkMesh(model,source)} catch (error) {view.toast(error.message);return}
    if (blocked(previous)) {
      view.toast('当前已有求解任务，请在本机作业中查看。')
      return
    }
    const action = previous || link?.retry ? '重送原请求' : '运行'
    // 对话框从首次提交至确认回执始终使用同一请求号。轮询可能先于 POST 回执到达。
    const requestId = previous || link?.requestId || crypto.randomUUID()
    view.modal('运行 · '+(model?analysisName(model):'安装模态分析'),(model?describeModel(model,esc):`
      <div class="ve-row"><b>前端盖 · R05</b><span class="ve-tag">本机实算</span></div>
      <p>八孔固定 · 六阶模态 · CalculiX 2.24</p>
      <div class="ve-note">使用已冻结的 R05 输入，启动本机求解。新结果独立保存，不更改示例、历史振型或采用值。</div>
      <p class="ve-sub" style="overflow-wrap:anywhere">输入 SHA-256　${esc(deck)}</p>`)+`
      ${link?`<p class="ve-sub" data-analysis-scope style="overflow-wrap:anywhere">${esc(link.summary)}<br>请求号　${esc(requestId)}</p>`:''}
      <div role="alert" class="ve-red"></div>
      <div class="ve-act">${button('close','取消','','btn')}<button id="ccx-confirm" class="primary">${action}</button></div>`,body=>{
      const go = body.querySelector('#ccx-confirm')
      const selectPlan=view.session.hasModelReports&&model&&!contactJob(model)&&!source&&!link&&(!previous||savedPlan)
        ? prepareReport(body,model,request,previous,savedPlan):null
      go.onclick = async () => {
        if (sending || go.disabled || body.isConnected===false) return
        const reason=issue()
        if (reason) {
          go.disabled=true
          body.querySelector('[role=alert]').textContent=reason
          return
        }
        if (blocked(requestId))return view.toast('请先到本机作业核对当前请求。')
        try {checkMesh(model,source)} catch (error) {body.querySelector('[role=alert]').textContent=error.message;return}
        sending = go.disabled = true
        host.submitting(true)
        try {
          const plan=selectPlan?.()
          if (link) {
            await link.prepare()
            if (!body.isConnected) return
            checkMesh(model,source)
          }
          const problem=issue()
          if (problem)throw Error(problem)
          if (link)link.sending?.()
          else if (model) rememberModel({requestId,model,plan})
          else remember(requestId)
          const path = model ? prefix(model)+'/models/'+encodeURIComponent(model.model_id)+(plan?'/report-jobs':'/jobs') : '/jobs'
          const data={request_id:requestId}
          if (plan) Object.assign(data,{input_sha256:model.input_sha256,normalized_sha256:model.normalized_sha256,
            plan_sha256:plan.plan_sha256,targets:plan.targets})
          const raw = await request(path,data,model&&isMechanics(model)?90000:15000)
          const job = normalize(model,raw)
          if ((job.report_plan_sha256??null)!==(plan?.plan_sha256??null)||plan&&!same(job.report_targets,plan.targets))
            throw Error('报告计划与提交不符，请核对原作业。')
          if (isMechanics(model) && !same(job.model,model.model)) throw Error('冻结设置已变化，请核对票据。')
          if (job.request_id!==requestId || job.input_sha256!==(model?.input_sha256 || deck) ||
              (model && (job.model_id!==model.model_id || (contactJob(model)?job.candidate_sha256!==model.candidate_sha256||job.mesh_id!==model.mesh_id:job.normalized_sha256!==model.normalized_sha256))) || !job.ticket_id) throw Error('返回的票据与请求不匹配。')
          if (link) await link.receipt(job)
          else if (model) rememberModel(null)
          else remember('')
          jobs = host.reconcile([job, ...jobs.filter(j=>j.job_id!==job.job_id)]).jobs
          if (body.isConnected && (!link?.visible||link.visible())) {view.close();view.jobsShown=true}
        } catch (error) {
          const reason=issue()
          body.querySelector('[role=alert]').textContent = reason||error.message
          go.disabled=!!reason
          if (!reason)go.textContent='重送原请求'
        } finally {
          sending = false
          host.submitting(false)
          view.jobRender()
          void refresh()
        }
      }
    })
  }

  function original(id) {
    const ticket=jobs.find(j=>j.job_id===id)
    if(!ticket)return view.toast('未找到原票据。')
    if(!ticket.request_id.startsWith('inp.'))return monitor(id,ticket)
    const {session,s}=view,{projectId}=session,system=view.sys()
    const nodes=s.nodes.filter(n=>n.externalSubmissions?.some(r=>
      r.request_id===ticket.request_id&&belongsToAnalysis(view,n,r)))
    if(nodes.length!==1)return view.toast('请回到原系统核对分析与票据，当前没有唯一的原请求。')
    const current=()=>session===view.session&&session.workspace===workspace&&session.projectId===projectId&&
      s===view.s&&system===view.sys()&&view.node(nodes[0].id)===nodes[0]
    try{openExternalHistory(view,nodes[0],current,ticket)}
    catch(e){view.toast(e.message)}
  }

  Object.assign(view.actions,{jobInbox:inbox.show,modelOpen:input,modelRerun:rerun,ccxReport:openReport,ccxOrder:orderQueued,ccxCancel:cancelQueued,ccxMonitor:id=>monitor(id),ccxResult:id=>monitor(id),ccxSubmit:confirm})
  window.addEventListener('focus', refresh)
  window.addEventListener('pageshow',event=>{if(event.persisted)void refresh()})
  void refresh()
  return {
    deck, confirm, rows, refresh, original, host,
    async freezeModel(name,content) {
      if (!hasModels) throw Error('请用 --ccx 配置 CalculiX。')
      if (retry || blocked()) throw Error('请先到本机作业核对当前请求。')
      return request('/models',{name,content})
    },
    freezeSurface(spec) {
      if (!hasModels || retry || blocked()) throw Error('请先到本机作业核对当前请求。')
      return request('/surface-models',spec)
    },
    materials(data) {
      if (!view.session.hasMaterialLibrary) throw Error('本机未配置个人材料库。')
      return request('/materials',data)
    },
    contact(path,data) {
      if (!hasContact) throw Error('本机未配置接触求解。')
      if (path==='/preflight' && (retry || blocked())) throw Error('请先到本机作业核对当前请求。')
      return request('/contact'+path,data)
    },
    async staticField(id,run) {
      if (!available.includes('statics') || !/^job-[a-f0-9]{32}$/.test(id)) throw Error('未找到该静力作业。')
      const path='/statics/jobs/'+id
      const job=mechanicsItem('statics',await request(path))
      if (!validOutput(job) || job.job_id!==id || job.run_id!==run) throw Error('运行身份不符或结果不完整。')
      const envelope=await request(path+'/field')
      const {field,frd_sha256:sha}=envelope
      if (['job_id','run_id','model_id','mesh_id','input_sha256'].some(k=>job[k]!==envelope[k]) ||
          sha!==job.outputs_sha256?.['mod.frd'] || sha!==job.results.frd_sha256 || sha!==field?.frd_sha256 ||
          field.nodes!==job.model.nodes || field.elements!==job.model.elements || field.element_type!==job.model.element_type)
        throw Error('原始场与本次运行的输入、网格或输出摘要不符。')
      return {job,field}
    },
    // 显式关联只按当次请求查找，模型相同的其他作业不得作为候选。
    async modelTicket(ref,active=()=>true) {
      if (!active())return
      if (ref.job_id) {
        if (!/^job-[a-f0-9]{32}$/.test(ref.job_id)) throw Error('无效的本机作业编号。')
        const job=await request('/model-jobs/'+ref.job_id)
        checkReceipt(ref,job)
        return job
      }
      const list=await request(hasModelSummaries?'/model-job-summaries':'/model-jobs')
      const matches=list.jobs.filter(j=>j.request_id===ref.request_id)
      if (!active()||!matches.length)return
      if (matches.length!==1)throw Error('本次请求没有唯一票据。')
      const expected=modelSummary(matches[0])
      checkReceipt(ref,expected)
      const job=await readTicket(expected)
      checkReceipt(ref,job)
      return job
    },
    async modelJobs(modelId,active=()=>true) {
      const matches=[]
      for (const j of jobs) {
        if (!active()) return []
        if (j.model_id===modelId&&!associated(j)) matches.push(j.summary?await readTicket(j):j)
      }
      return matches
    },
    staticJobs:(meshId,active)=>checkedJobs('statics',j=>j.mesh_id===meshId,active),
    async stepHistory(matches,active){
      await refresh()
      const rows=[]
      for(const item of jobs){
        if(!active())return []
        if(!item.request_id?.startsWith('step.')||!await matches(item))continue
        rows.push({name:item.name,status:describe(item),ticket:item.ticket_id,run:item.run_id,
          open:async()=>{
            const row=jobs.find(j=>j.job_id===item.job_id)
            if(!row||row.ticket_id!==item.ticket_id||row.request_id!==item.request_id||
              item.run_id&&row.run_id!==item.run_id||!await matches(row)||!active())
              throw Error('当前工况或票据已变化，请重新核对。')
            monitor(item.job_id)
          }})
      }
      if(unavailable)throw Error('部分票据暂不可读，请到本机作业查看。')
      return rows
    },
    mechanics(kind,path,data) {
      if (!available.includes(kind)) throw Error('本机未配置该类型的求解。')
      if (path==='/preflight' && (retry || blocked())) throw Error('请先到本机作业核对当前请求。')
      return request('/'+kind+path,data,['gap','clamp','statics'].includes(kind)?90000:15000)
    },
    confirmMechanics:(kind,frozen,source,link)=>submit(mechanicsItem(kind,frozen),null,source,link),
    confirmContact:(frozen,source,link)=>submit(contactItem(frozen),null,source,link),
    confirmModel:(model,source,link)=>submit(model,null,source,link),
    launch:()=>browser.launch()+batches.launch()+drill.launch()+button('jobInbox','通知','bell')+(hasModels?button('modelOpen',retry?(contactJob(retry.model)?'重送实算请求':'重送 INP 请求'):'打开 INP','file-input','btn',launchState(retry?.requestId)):'')+
      (deck?button('ccxSubmit',pending?'重送原请求':'运行八孔模态','play','btn',launchState(pending)):''),
    count:status=>jobs.filter(j=>j.status===status).length,
    get unavailable(){return unavailable},
    get hasRows(){return unavailable || jobs.length>0},
  }
}
