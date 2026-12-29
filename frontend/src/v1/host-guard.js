// 第 05 章 §7。浏览器没有系统托盘，关闭提示只保护本窗口观察到的本机作业。
// 不把运行状态写入工程或浏览器存储。重新打开后只接受本机服务的原票据。
const guards=new WeakMap()
export const live=job=>['queued','starting','running'].includes(job.status)
export const hostHint=globalThis.window?.__VE_TAURI__?'可收起至托盘继续运行。退出前请先核对本机作业。':globalThis.window?.__VE_MAC__?'可收起至菜单栏继续运行。退出前请先核对本机作业。':'浏览器无系统托盘，请保持本机服务运行。关闭页面不会停止实算，重新打开后按原票据核对。'
export const isolatedHint='原作业待核实。请先核对本机执行记录，不能接管、停止或重派该作业。'

export function startupHint(status) {
  if (status?.measurements?.pressure)return '受管进程常驻内存持续超过预算，已暂停新派发。请打开实算调度核对。'
  const hold=status?.startup_hold
  if (!hold)return ''
  return (hold==='unreadable'?'服务启动时无法读取旧票据。':'服务启动时发现旧作业待核实。')+
    '恢复派发仅对本次服务新入队的作业生效，不会重启或接管旧进程。'
}

const identity=job=>JSON.stringify([job.ticket_id,job.request_id,job.input_sha256,job.submitted_at,
  job.model_id,job.analysis,job.mesh_id,job.candidate_sha256,job.normalized_sha256,job.report_plan_sha256])

export function hostGuard(view) {
  const prior=guards.get(view)
  if (prior?.current())return prior
  const session=view.session,workspace=session.workspace
  const current=()=>session===view.session&&workspace===session.workspace
  const active=new Map(),isolated=new Map()
  let dispatch=false, submitting=false, missing=false, listening=false
  const protect=()=>current()&&(dispatch||submitting||active.size>0)
  function beforeLeave(event) {
    if (!protect())return
    event.preventDefault()
    event.returnValue=true
  }
  function sync() {
    const next=protect()
    if (listening===next)return
    listening=next
    if (next)globalThis.window?.addEventListener('beforeunload',beforeLeave)
    else globalThis.window?.removeEventListener?.('beforeunload',beforeLeave)
  }
  const guard={
    current,
    get active(){return protect()},
    get hint(){
      if (!current())return ''
      return [protect()?hostHint:'',missing?'部分原票据暂不可核实。':'',isolated.size?isolatedHint:'',
        startupHint(view.scheduler?.status)].filter(Boolean).join(' ')
    },
    scheduling(status) {
      // 调度查询失败不能当成已全部退出。
      if (status)dispatch=status.running+status.queued>0
      sync()
    },
    submitting(value){submitting=value;sync()},
    reconcile(rows) {
      // 只保留身份，不缓存原始结果。迟到的列表、缺件或同号异票不能解除关闭保护。
      const counts=new Map()
      for (const j of rows)counts.set(j.job_id,(counts.get(j.job_id)||0)+1)
      const unseen=new Set([...active.keys(),...isolated.keys()])
      const checked=rows.filter(j=>{
        const id=j.job_id,prev=active.get(id)||isolated.get(id)
        if (counts.get(id)!==1||prev&&(prev.key!==identity(j)||prev.run&&j.run_id!==prev.run))return false
        const stamp={key:identity(j),run:j.run_id}
        if (j.status==='running'&&!/^run-[a-f0-9]{32}$/.test(j.run_id)) {
          // 旧服务缺少运行号时仍占用单任务额度，不能据此操作原进程。
          if (!prev)active.set(id,{key:stamp.key,run:null})
          return false
        }
        unseen.delete(id)
        if (live(j))active.set(id,stamp)
        else active.delete(id)
        if (j.status==='unknown')isolated.set(id,stamp)
        else isolated.delete(id)
        return true
      })
      missing=unseen.size>0||checked.length!==rows.length
      sync()
      return {jobs:checked,missing}
    },
  }
  guards.set(view,guard)
  return guard
}
