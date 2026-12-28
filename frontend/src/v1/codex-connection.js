// 第 07 章。连接只需本机服务检测，不传入命令、路径、凭据或咨询内容。
export const codexId = 'ce.codex.bracket'
const digest = s => typeof s === 'string' && /^[0-9a-f]{64}$/.test(s)
const states = {
  missing:'未找到 Codex CLI。请先在本机安装，再重新检测。',
  'signed-out':'Codex 未登录。请在本机完成登录后重试，勿在此输入密钥。',
  configured:'本机已有手动配置。请到插件与集成测试、启用并选择该服务。',
  error:'检测失败。请核对本机配置后重试。'
}
function project(V) {
  const db = V.db(), row = db.systems.find(r=>r[0]===db.index)
  const catalog = row && db.catalog.find(c=>c[0]===row[1])
  if (!catalog) return ''
  return catalog[1]+'（'+catalog[0]+'） · '+row[2]
}

function selectedDefault(result) {
  if (!Array.isArray(result?.plugins)) throw Error('未能读取项目默认 CLI。')
  const defaults = result.plugins.filter(p=>p.manifest?.kind==='cli' && p.default===true)
  if (defaults.length>1 || defaults.some(p=>p.id!==codexId))
    throw Error('本项目已有其他默认 CLI。请在插件与集成核对并手动切换。')
  return defaults[0]
}

function compatible(p) {
  return p?.enabled===true && digest(p.digest) &&
    p.manifest.id===codexId && p.manifest.network===true &&
    p.manifest.capabilities?.length===1 && p.manifest.capabilities[0]==='ask' &&
    p.manifest.permissions?.length===1 && p.manifest.permissions[0]==='read.selectedInputs'
}
const verified = p => compatible(p) && p.tested===true
export const builtinDefault = p => compatible(p) && p.default===true && p.id===codexId &&
  p.builtin_codex===true && p.manifest.kind==='cli' && p.manifest.version==='1.0.0'

export function connectCodex(V, {current, select, recheck, expected}) {
  const {assist,session,s,esc:E,button:B,modal:M,toast} = V
  const setup = B('setup','本机配置','','btn')
  const plugins = B('plugins','插件与集成','puzzle','btn')
  const note = text => '<p class="ve-note" style="overflow-wrap:anywhere">'+E(text)+'</p>'
  const issue = (text,retry=true) => M('Codex · 未连接',note(text)+
    '<div class="ve-act">'+setup+plugins+(retry?B('connectCodex','重新检测','rotate-ccw','btn'):'')+'</div>')
  if (!assist?.available()) return issue('当前本机服务未开放工程助手，请检查配置。')
  const owner = project(V)
  if (!owner) return issue('请先打开要连接的项目。',false)
  const {workspace} = session
  let scope = assist.scope()
  const active = () => V.session===session && V.s===s && V.assist===assist && session.workspace===workspace &&
    assist.available() && current() && owner===project(V)
  const same = body => body.isConnected && active() && scope===assist.scope()
  const finish = record => {
    select(record)
    V.close()
    if (!document.querySelector('#veagent') && V.refreshAgent) V.refreshAgent()
    else if (V.active()?.k==='plugins') V.render()
    toast('已连接 Codex · 仅本项目。发送问题前请另行确认外发。')
  }
  M('连接 Codex',note(owner)+'<p role="status">正在核对本机 CLI 和项目连接…</p>',async body=>{
    try {
      if (!session.projectId) {
        if (!await session.flush()) throw Error('请先保存工程后再连接。')
        if (!body.isConnected || !active()) return
        scope = assist.scope()
      }
      const p = selectedDefault(await assist.request('list'))
      if (!same(body)) return
      if (expected && (!builtinDefault(p) || p.digest!==expected))
        return issue('项目默认 Codex 已变更，请在插件与集成核对。',false)
      // 已测试且仍启用的项目默认项无需重复探测、安装或授权。
      if (verified(p) && !recheck) return finish(p)
      if (builtinDefault(p)) {
        const result = await assist.request('probe',{id:p.id,digest:p.digest},()=>same(body))
        if (!same(body)) return
        if (result?.logged_in!==true || result.version!==p.manifest.version ||
            !Array.isArray(result.capabilities) || result.capabilities.length!==1 || result.capabilities[0]!=='ask')
          throw Error('Codex 测试未通过，请核对登录状态和版本。')
        const record = selectedDefault(await assist.request('list'))
        if (!same(body)) return
        if (!builtinDefault(record) || record.tested!==true || record.digest!==p.digest)
          return issue('测试后未能确认同一默认连接，请在插件与集成核对。',false)
        return finish(record)
      }
      const status = await assist.request('codex-status',{})
      if (!same(body)) return
      if (Object.hasOwn(states,status?.state))
        return issue(states[status.state]+(typeof status.message==='string'?' '+status.message:''),status.state!=='configured')
      if (status?.state!=='available' || status.id!==codexId || !digest(status.digest) ||
          !digest(status.fingerprint) || p && status.digest!==p.digest)
        throw Error('检测结果与本机 Codex 版本不一致，请重新核对。')
      M('连接 Codex 到本项目',note(owner)+
        '<p>将在本机登记并测试 Codex CLI，启用为此项目各系统的默认 CLI。其他项目不变。</p>'+
        '<p>仅用于联网只读咨询。连接不会发送工程内容。每次另行确认后，只向 Codex 发送本次问题和固定咨询提示。未授权修改、执行脚本或求解。</p>'+
        note(status.message || '已检测到本机 Codex CLI。')+
        '<details><summary>核对连接版本</summary>'+note('插件 SHA-256 · '+status.digest)+
        note('本机指纹 · '+status.fingerprint)+'</details>'+
        '<div class="ve-act">'+B('close','取消','','btn')+
        '<button id="codexConfirm" class="primary">确认连接并设为默认</button></div>',panel=>{
          const button = panel.querySelector('#codexConfirm')
          button.onclick = async () => {
            if (button.disabled || !same(panel)) return
            button.disabled = true
            button.textContent = '正在测试并连接…'
            try {
              const result = await assist.request('codex-connect',{confirmed:true,fingerprint:status.fingerprint},()=>same(panel))
              if (!same(panel)) return
              const record = selectedDefault(result)
              if (!verified(record) || record.digest!==status.digest) throw Error('连接回执与已确认版本不符。')
              finish(record)
            } catch (error) {
              if (same(panel)) issue('连接未核实，请先核对插件状态。'+error.message)
            }
          }
        })
    } catch (error) {
      if (same(body)) issue(error.message)
    }
  })
}
