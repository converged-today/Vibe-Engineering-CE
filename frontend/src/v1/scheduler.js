// 调度预算属于当前服务。恢复工程、演示时钟与查看历史都不能修改预算或排序。
import {hostGuard,hostHint,startupHint} from './host-guard.js'
const endpoint = '/api/personal/scheduler'
const scope=globalThis.window?.__VE_MAC__?'同一用户的桌面服务共用资源，按活动任务和当前设置中较低的上限派发。此处仅统计当前服务。':'此服务的所有工程共用预算。'
const fields = [
  ['max_running','同时运行上限',1,8],
  ['cpu_threads','CPU 线程上限',1,1024],
  ['memory_mib','内存预算 / MiB',1,1048576],
  ['reserve_disk_mib','保留可用磁盘空间 / MiB',0,1048576],
]
const integer = (n, min=0, max=Number.MAX_SAFE_INTEGER) =>
  Number.isSafeInteger(n) && n >= min && n <= max

export function measurementHint(data) {
  const m=data.measurements
  if (!m) return '尚无受管进程实测数据。'
  if (!integer(m.sampled,0,data.running)||!integer(m.peak_rss_mib,1)||typeof m.pressure!=='boolean'||
      (m.pressure&&!data.paused)||(m.sampled?(!integer(m.threads,m.sampled)||!integer(m.rss_mib,1,m.peak_rss_mib)):
        m.threads!==null||m.rss_mib!==null)) throw Error('进程采样无效。')
  const latest=m.sampled?'已采样 '+m.sampled+' 个受管主进程 · 常驻内存 '+m.rss_mib+' MiB · '+m.threads+' 个线程。':'暂无实时样本。'
  return (m.pressure?'常驻内存持续超过预算，已暂停新派发。请核对后手动恢复。':'')+
    latest+'本次服务采样峰值 '+m.peak_rss_mib+' MiB。线程数含空闲线程，未统计子进程。'
}

function validResources(data) {
  measurementHint(data)
  if (!fields.every(([key,,min,max]) => integer(data[key],min,max)) ||
      !integer(data.used_cpu_threads) || !integer(data.used_memory_mib) ||
      !Array.isArray(data.pending) || data.pending.length !== data.queued) return false
  // 调低上限后，已领取任务的申请总量可能暂时高于新上限。
  const jobs = new Set(), tickets = new Set()
  return data.pending.every(item=>{
    if (!item || !/^job-[0-9a-f]{32}$/.test(item.job_id) || !/^ticket-[0-9a-f]{32}$/.test(item.ticket_id) ||
        jobs.has(item.job_id) || tickets.has(item.ticket_id) || typeof item.reason!=='string' ||
        !integer(item.cpu_threads,1) || !integer(item.memory_mib,1) || !integer(item.disk_mib)) return false
    jobs.add(item.job_id)
    tickets.add(item.ticket_id)
    return true
  })
}

export function connectScheduler(view) {
  const {workspace, hasScheduler, hasSchedulerResources} = view.session
  if (!hasScheduler) return null
  const host=hostGuard(view)
  let status = null, generation = 0, saving = false

  async function request(command, priority=false) {
    if (!host.current())throw Error('工作区已切换，请重新打开工作台。')
    const headers = {'X-VE-Workspace': workspace}
    const options = {cache:'no-store', headers}
    if (command) {
      headers['Content-Type'] = 'application/json'
      Object.assign(options, {method:priority?'POST':'PATCH', body:JSON.stringify(command)})
    }
    const response = await fetch(endpoint+(priority?'/priority':''), options)
    if (response.headers.get('X-VE-Workspace') !== workspace) throw Error('工作区已切换，请重新打开工作台。')
    if (response.status === 409) throw Error('调度设置或排队状态已变化，请重新核对。')
    if (!response.ok) throw Error('无法核对实算调度，请检查本机服务。')
    const data = await response.json()
    if (!host.current())throw Error('工作区已切换，请重新打开工作台。')
    if (!data || !integer(data.max_running,1,8) || typeof data.paused !== 'boolean' ||
        (data.startup_hold!=null&&!['unverified','unreadable'].includes(data.startup_hold)) ||
        !/^[a-f0-9]{32}$/.test(data.token) || !integer(data.running) || !integer(data.queued) ||
        (hasSchedulerResources && !validResources(data))) throw Error('实算调度状态无效。')
    return data
  }

  function publish(data) {
    const changed = JSON.stringify(data)!==JSON.stringify(status)
    status = data
    host.scheduling(data)
    if (view.s && changed) view.jobRender()
  }
  async function refresh() {
    if (saving) return
    const seq = ++generation
    const data = await request().catch(() => null)
    if (seq!==generation||!host.current())return null
    publish(data)
    return data
  }
  async function apply(settings, priority=false) {
    if (saving || !status || status.token !== settings.token) throw Error('请重新打开核对最新设置。')
    saving = true
    generation++
    try {
      publish(await request(settings,priority))
    } catch (error) {
      if (host.current())publish(null)
      throw error
    } finally {
      saving = false
    }
  }

  async function prioritize(job,action) {
    if (!hasSchedulerResources || !['top','up'].includes(action) || job?.status!=='queued' ||
        !status?.pending.some(p=>p.job_id===job.job_id && p.ticket_id===job.ticket_id)) {
      throw Error('该作业已不在等待队列，请刷新后核对。')
    }
    await apply({action, job_id:job.job_id, ticket_id:job.ticket_id, token:status.token},true)
  }

  function open() {
    view.modal('实算调度', '<p>正在核对本机队列…</p>', async body => {
      const current = await refresh()
      if (!body.isConnected) return
      if (!current) {
        body.textContent = '无法核对调度状态，请稍后重新打开。'
        return
      }
      const inputs = hasSchedulerResources?fields:fields.slice(0,1)
      body.innerHTML = '<p>本机服务 · ' + current.running + ' 运行 · ' + current.queued + ' 排队</p>' +
        (current.startup_hold?'<div class="ve-note" data-startup-hold>'+startupHint(current)+'</div>':'') +
        '<p class="ve-sub">'+hostHint+'</p>' +
        (hasSchedulerResources?'<p class="ve-sub">已领取任务申请了 '+current.used_cpu_threads+' 个线程、'+
          current.used_memory_mib+' MiB 内存。预算用于派发，外部程序没有硬限制。</p><p class="ve-sub" data-measurements>'+measurementHint(current)+'</p>':'') +
        inputs.map(([key,label,min,max])=>'<label class="ve-field">'+label+
          '<input required type="number" name="'+key+'" min="'+min+'" max="'+max+'" value="'+current[key]+'"></label>').join('') +
        '<p><label><input type="checkbox" ' + (current.paused ? 'checked' : '') + '> 暂停派发新作业</label></p>' +
        '<div class="ve-note">'+scope+'暂停或调低预算不会中断运行。恢复派发或放宽预算可能立即启动排队作业。服务重启后恢复默认串行，旧票据不会自动重派。</div>' +
        '<p role="alert"></p><div class="ve-act"><button class="btn primary">确认应用</button></div>'
      const pause = body.querySelector('[type=checkbox]')
      const button = body.querySelector('button')
      button.onclick = async () => {
        if (button.disabled || !body.isConnected) return
        const settings={token:current.token,paused:pause.checked}
        for (const [key] of inputs) {
          const input=body.querySelector('[name="'+key+'"]')
          if (!input.reportValidity()) return
          settings[key]=input.valueAsNumber
        }
        button.disabled = true
        try {
          await apply(settings)
          if (body.isConnected) view.close()
          view.tickets?.refresh()
        } catch (error) {
          if (body.isConnected) body.querySelector('[role=alert]').textContent = error.message + ' 请重新核对调度状态。'
          void refresh()
        }
      }
    })
  }
  return {refresh, apply, prioritize, open, host, get status() { return host.current()?status:null }}
}
