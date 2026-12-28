// 从本机插件目录读取项目默认 CLI。手动选择、待处理请求与授权只在当前窗口有效。
import {confirmedReceipt, pendingReceipts, validHz} from './assistant-receipts.js'
import {bracketPlan,bracketVolume,widthTarget} from './bracket.js'
import {addReviewDraft, reviewDialog} from './script-reviews.js'
import {builtinDefault, codexId, connectCodex} from './codex-connection.js'

function display(value) {
  if (typeof value === 'string') return value
  return JSON.stringify(value, (key, item) =>
    /token|grant|secret|credential|authorization|password/i.test(key) ? undefined : item) || ''
}

function source(V, n) {
  if (!n) return null
  const s = V.s, key = n.vtCaeKey || s.cae?.[n.id]?.key, cfg = s.ceData?.configs?.[key]
  const current = s.activeCase?.[n.id] || n.cases?.[0]?.id
  const c = n.cases?.find(row => row.id === current)
  const geometry = n.type === 'analysis' ? V.node(n.input || n.parent) : null
  const step = n.stepMesh || geometry?.stepMesh
  const mesh = step?.versions?.[step.selected]
  const owner = c && c !== n.cases[0] ? c : n
  const issue = [['当前工况',c],['选中对象',n],['几何来源',geometry]].find(([,row])=>
    row?.mappingIssue || row?.status === '待复核')
  const position = issue?.[1].mappingIssue
  const control = cfg?.nodes?.find(row => row.id === 'control' && !row.disabled)?.v
  const readOnly = row => row?.historic || row?.readOnly || row?.frozen
  const harmonic = n.kind === '谐响应分析'
  const frequency = harmonic && control?.scope === '单频' ? control.frequency : undefined
  return {
    node_id: n.id, name: n.name, type: n.type, kind: n.kind, revision: n.rev, snapshot: n.vtSnap,
    case_id: current || 'default', caseName: c?.name, solver: c?.solver || n.solver,
    mappingSource:issue?.[0], mappingPosition:typeof position==='string'&&/^H[0-9]{2,4}$/.test(position)?position:undefined,
    mesh: cfg?.mesh ?? mesh?.mesh_id ?? n.mesh, meshDigest: mesh?.mesh?.blob_sha256, meshId:mesh?.mesh_id,
    topologyDigest:mesh?.topology?.blob_sha256, stepDigest:step?.source?.blob_sha256,
    externalDigest:owner.externalMesh?.source?.blob_sha256,
    nodeMesh: n.mesh, caseMesh:c?.mesh, inputVersion: n.inputVersion, configVersion: cfg?.version, modes: harmonic ? undefined : control?.modes,
    frequency,
    blocked: !!(issue || readOnly(n) || readOnly(c) || readOnly(cfg) || cfg?.vendor || cfg?.remesh || harmonic && !validHz(frequency) || current && !c ||
      c && c !== n.cases[0] && !c.externalCase || control?.scope === '频率区间')
  }
}

// 同名重划也会使当前窗口的建议失效。原网格记录不进入消息或 CLI 请求。
function meshRecord(V, origin) {
  if (!origin?.mesh || !Array.isArray(V.s.ceData?.meshes)) return
  return JSON.stringify(V.s.ceData.meshes.filter(m=>m.id===origin.mesh))
}

// 保存点恢复后，JSON 属性顺序可能不同。
function sameOrigin(origin, current) {
  return !!current && Object.keys({...origin,...current}).every(k => origin[k] === current[k])
}

function summary(x) {
  const config = [x.solver, x.configVersion != null && 'D' + x.configVersion,
    x.inputVersion != null && '输入版本 ' + x.inputVersion, x.modes && x.modes + ' 阶', validHz(x.frequency) && '单频激励 ' + x.frequency + ' Hz'].filter(Boolean)
  return [
    [x.name, x.node_id, x.type, x.kind].filter(Boolean).join(' · '),
    '修订 ' + (x.revision || '未附') + (x.snapshot ? ' · ' + x.snapshot : ''),
    '工况 ' + [x.case_id, x.caseName].filter(Boolean).join(' · '),
    '网格 ' + (x.mesh || x.nodeMesh || '未附'),
    x.stepDigest && 'STEP SHA-256 ' + x.stepDigest,
    x.meshId && '网格版本 ' + x.meshId,
    x.meshDigest && '网格 SHA-256 ' + x.meshDigest,
    x.topologyDigest && '面拓扑 SHA-256 ' + x.topologyDigest,
    x.externalDigest && '外部网格 SHA-256 ' + x.externalDigest,
    x.mappingSource && '映射待人工复核 · ' + x.mappingSource + (x.mappingPosition?' · '+x.mappingPosition:''),
    '配置摘要 ' + (config.join(' · ') || '未附')
  ].filter(Boolean).join('\n')
}

export function assistantPanel(V, render, offlineMemory, dropDemo, visible = () => true) {
  const {esc: E, button: B, modal: M, close: closeDialog, toast} = V
  const available = () => !!V.assist?.available()
  const request = (op, body, beforeSend) => V.assist.request(op, body, beforeSend)
  const context = () => ({session: V.session, scope: V.assist.scope(), messages: V.s.messages, state: V.s})
  const same = x => x && V.session === x.session && V.s === x.state && V.s.messages === x.messages && x.scope === V.assist?.scope()
  const selected = () => source(V, V.node(V.s.selected))
  const matches = x => same(x) && sameOrigin(x.origin, selected()) && meshRecord(V,x.origin)===x.meshRecord
  const note = text => '<div class="ve-note" style="white-space:pre-wrap;overflow-wrap:anywhere">' + E(text) + '</div>'
  const local = () => visible() && !V.active()?.vtLook && !V.active()?.readOnly && !['archive','cadHistory','caeHistory','evidence','staticResult'].includes(V.active()?.k)
  let service, selection, pending, plan, checking
  const receipts = pendingReceipts(V)
  const online = () => available() && same(service)
  const busy = () => same(pending)
  const save = () => { V.save(); render() }

  const ready = p => p?.manifest?.kind === 'cli' && p.enabled === true &&
    p.tested === true && p.id && p.digest
  const serviceName = p => p.id===codexId?'Codex CLI':p.manifest.name || p.id
  const selectedService = (x,p) => ({...x,id:p.id,digest:p.digest,name:serviceName(p),
    network:p.manifest.network===true || p.id===codexId,
    builtin:p.id===codexId && p.builtin_codex===true})
  const status = () => same(service) && !available() ? 'unavailable' : same(selection) ? selection.status : ''
  const retestCodex = () => status()==='retest' && selection.retest

  // 每次进入系统或打开新会话只查一次。读取目录不测试、不启用、也不发送问题。
  async function restoreDefault() {
    if (!available() || !V.session.projectId || same(selection)) return
    const x = selection = {...context(),status:'loading'}
    service = undefined
    const current = () => selection === x && same(x) && available()
    try {
      // renderAgent 后 shell 才会将新系统放进保存队列。
      await Promise.resolve()
      if (!current()) return
      const saved = await x.session.pendingSave
      if (!current()) return
      if (saved === false) throw Error('工程未保存')
      const {plugins} = await request('list')
      if (!current()) return
      const defaults = plugins.filter(p=>p.default === true && p.enabled === true && p.manifest?.kind === 'cli')
      const p = defaults[0]
      if (defaults.length > 1) throw Error('项目默认 CLI 不唯一')
      x.status = p && !ready(p) ? 'retest' : ''
      if (builtinDefault(p) && !ready(p)) x.retest = p.digest
      if (ready(p)) {
        dropDemo()
        service = selectedService(x,p)
      }
    } catch {
      if (current()) x.status = 'unavailable'
    } finally {
      if (selection === x && same(x)) {
        if (x.status === 'loading') x.status = ''
        if (local()) render()
      }
    }
  }

  function choose(p) {
    reset()
    selection = {...context(),status:'',manual:true}
    if (p) {
      dropDemo()
      service = selectedService(selection,p)
    }
  }

  V.selectAssistantCLI = (p,afterProbe=false) => {
    if (!available() || !ready(p)) return
    if (afterProbe && (online() || same(selection) && selection.manual || busy() || plan)) return
    choose(p)
    if (local()) render()
  }
  V.invalidateAssistantCLI = id => {
    if (online() && service.id !== id) return
    reset()
    if (local()) render()
  }

  function services() {
    if (!available()) return V.actions.setup?.()
    const x = context()
    M('选择助手服务', note('仅在确认外发后调用 CLI。') +
      '<div id="cliList">正在读取当前工程的服务…</div>' +
      B('connectCodex',retestCodex()?'重新测试 Codex':'连接 Codex','terminal','ve-q') +
      B('plugins', '插件与集成', 'puzzle', 've-q') +
      '<button class="ve-q" id="cliOffline">'+(V.isExample?.()?'使用离线规则演示':'本次会话停用 CLI，仅手动操作')+'</button>', async body => {
      body.querySelector('#cliOffline').onclick = () => {
        if (!same(x) || !body.isConnected) return
        choose()
        closeDialog()
        render()
      }
      const list = body.querySelector('#cliList')
      try {
        const {plugins} = await request('list')
        if (!same(x) || !body.isConnected) return
        const choices = plugins.filter(ready).sort((a,b)=>Number(!!b.default)-Number(!!a.default))
        list.innerHTML = choices.map(p => '<button class="ve-q">' + E(serviceName(p)) +
          (p.default ? ' · 默认' : '') + '</button>').join('') || note('当前工程没有就绪的 CLI。请在插件中心测试并启用，服务重启后需重新测试。')
        list.querySelectorAll('button').forEach((button, i) => button.onclick = () => {
          if (!same(x) || !body.isConnected) return
          choose(choices[i])
          closeDialog()
          render()
        })
      } catch (error) {
        if (same(x)) list.textContent = error.message
      }
    })
  }

  function preview(question) {
    if (receipts.read()) return toast('请先核对上一条助手操作的回执。')
    if (busy() || plan) return toast('请先结束当前请求或撤回授权。')
    if (!online() || !local()) return toast('请返回工作区并核对 CLI 连接。')
    const origin = selected()
    if (!origin) return toast('请先选择工程对象。')
    const x = {...service, origin, question, request_id: crypto.randomUUID(), meshRecord:meshRecord(V,origin)}
    M('确认外发范围', note('CLI 服务 · ' + x.name + '（' + x.id + '）\n服务摘要 ' + x.digest + '\n问题\n' + question) +
      (x.network?'<p>本次将通过本机 CLI 联网发送至 '+E(x.id===codexId?'Codex':x.name)+'。</p>':'')+
      (x.builtin?'<p>内置适配器仅发送本次问题和固定咨询提示。下方对象信息仅在本机核对，不随问题外发。</p>':
        '<p>选中对象的 ID、类型、修订、工况、映射提示、网格与配置摘要</p>') + note(summary(origin)) +
      '<p>仅本次只读咨询。手动带入问题的内容会一并发送，不自动附加工程记忆、历史会话、模型文件或日志。写入须单独授权。</p>' +
      '<div class="ve-act">' + B('close','取消','','btn') +
      '<button class="primary" id="cliConfirm">确认发送</button></div>', body => {
        body.querySelector('#cliConfirm').onclick = () => {
          if (!body.isConnected || busy() || plan || !matches(x) || !local() ||
              service?.digest !== x.digest || service.id !== x.id) return toast('来源已变化，请重新提问。')
          closeDialog()
          return ask(x)
        }
      })
  }

  async function ask(x) {
    pending = x
    const {id, digest, request_id, question, origin} = x
    const {node_id, case_id} = origin
    const ctx = [x.name, origin.name, origin.revision, origin.caseName].filter(Boolean).join(' · ')
    try {
      if (!await V.session.flush()) throw Error('工程保存失败，未外发。')
      if (pending !== x || !same(x)) return
      if (!matches(x) || !local() || !available()) throw Error('来源已变化，未外发。')
      x.sent = true
      x.messages.push({user:true, text:question, ctx, origin, request_id})
      if (!V.s.chatDraft || V.s.chatDraft.trim() === question) V.s.chatDraft = ''
      save()
      // 从发出咨询开始计时，避免在服务的 300 秒期限后登记一个无法执行的写入请求。
      const deadline = Date.now() + 300000
      const {text, reference, proposal} = await request('ask', {
        id, digest, request_id, question, node_id, case_id, confirmed:true
      }, () => pending === x && !x.detached && local() && matches(x))
      if (pending !== x || !same(x)) return
      if (typeof text !== 'string' || !reference || reference.node_id != null && reference.node_id !== node_id ||
          reference.case_id != null && reference.case_id !== case_id ||
          reference.system_id != null && reference.system_id !== V.sys() ||
          reference.rev != null && reference.rev !== (origin.revision ?? '') ||
          reference.mapping_source != null && reference.mapping_source !== origin.mappingSource ||
          reference.mapping_position != null && reference.mapping_position !== origin.mappingPosition ||
          reference.step_digest != null && reference.step_digest !== origin.stepDigest ||
          reference.step_mesh_id != null && reference.step_mesh_id !== origin.meshId ||
          reference.step_mesh_digest != null && reference.step_mesh_digest !== origin.meshDigest ||
          reference.topology_digest != null && reference.topology_digest !== origin.topologyDigest ||
          reference.external_mesh_digest != null && reference.external_mesh_digest !== origin.externalDigest) {
        throw Error('回答引用与提问来源不符，已忽略。')
      }
      const message = {ctx, text, origin, request_id, reference:display(reference), serviceId:id, serviceDigest:digest}
      if (origin.mappingSource) {
        message.reference = [
          '系统 ' + (reference.system_id || '未附') + ' · 提问保存点 ' + (reference.revision || '未附'),
          '输入证据 SHA-256 ' + (reference.evidence || '未附'),
          reference.mesh_digest && '工作台网格记录 SHA-256 ' + reference.mesh_digest
        ].filter(Boolean).join('\n')
        message.text += '\n映射依据 · ' + origin.mappingSource + (origin.mappingPosition?' · '+origin.mappingPosition:'') +
          ' · ' + node_id + ' · ' + case_id + '。请逐项核对原网格与目标网格的选面、单元侧、节点集及自由度。计算须另行确认。'
      }
      if (proposal) {
        const {token, before, after, evidence, field, unit} = proposal
        const frequency = field === 'frequency_hz'
        const supported = frequency ?
          unit === 'Hz' && origin.kind === '谐响应分析' && reference.kind === origin.kind &&
          reference.frequency_hz === before && origin.frequency === before && validHz(before) && validHz(after) &&
          reference.node_id === node_id && reference.case_id === case_id && reference.rev === origin.revision &&
          typeof origin.revision === 'string' && origin.revision && proposal.revision === origin.revision && Number.isSafeInteger(proposal.version) && proposal.version > 0 &&
          proposal.mesh === origin.mesh && typeof proposal.mesh === 'string' && /^[a-f0-9]{64}$/.test(evidence) :
          field === undefined && unit === undefined && origin.kind === '模态分析' &&
          Number.isSafeInteger(before) && before > 0 && Number.isSafeInteger(after) && after > 0 && after <= 24 &&
          (origin.modes == null || Number(origin.modes) === before)
        const valid = matches(x) && online() && local() && !x.detached && !origin.blocked && !reference.mapping &&
          origin.type === 'analysis' && supported && proposal.node_id === node_id &&
          proposal.case_id === case_id && token && after !== before && display(evidence) &&
          (proposal.revision == null || proposal.revision === origin.revision) &&
          (proposal.version == null || proposal.version === origin.configVersion) &&
          (proposal.mesh == null || proposal.mesh === (origin.mesh || ''))
        message.evidence = display(evidence)
        if (valid && !V.hasCaeEdits?.()) {
          const diff = frequency ? '单频激励 ' + before + ' → ' + after + ' Hz' : '提取阶数 ' + before + ' → ' + after + ' 阶'
          message.text += '\n' + diff + '。原运行保留，新设置待验证。计算须另行确认。'
          plan = {...x, token, before, after, field, diff, deadline, phase:'review'}
        } else message.text += V.hasCaeEdits?.() ? '\n建议已阻断。请先处理 VibeCAE 未应用的表单与网格任务。' :
          '\n建议已阻断。请人工核对分析目标、工况、映射与版本后再提问。'
      }
      x.messages.push(message)
      V.save()
    } catch (error) {
      if (pending === x && same(x)) {
        if (!V.s.chatDraft) V.s.chatDraft = question
        if (service?.id===codexId) {
          service = undefined
          selection = {...context(),status:'unavailable'}
        }
        toast('CLI 咨询失败 · ' + error.message)
      }
    } finally {
      if (pending === x) {
        pending = undefined
        if (same(x)) render()
      }
    }
  }

  async function cancel() {
    if (!busy()) return
    const x = pending
    pending = undefined
    render()
    if (!x.sent) return
    try {
      const result = await request('cancel', {request_id:x.request_id})
      if (same(x)) toast(result?.cancelled === false ? '已忽略后续回答，执行端未确认取消。' : '已取消本次咨询，作业不受影响。')
    } catch (error) {
      if (same(x)) toast('已忽略后续回答，取消回执待核对 · ' + error.message)
    }
  }

  function bracket(i) {
    const x=context(), message=x.messages[i], recipe=bracketPlan(message)
    const target=recipe?.edit && widthTarget(x.state,recipe)
    if(recipe?.edit && !target) return toast('请先保存当前支架，并核对当前筋宽和原值是否一致。')
    const valid=()=>same(x) && x.messages[i]===message && local() && !V.isExample() &&
      !busy() && !plan && sameOrigin(message.origin,source(V,V.node(message.origin.node_id))) &&
      (!target || widthTarget(x.state,recipe)===target) &&
      JSON.stringify(bracketPlan(message))===JSON.stringify(recipe)
    if(!recipe || !valid()) return toast('原问题或工程状态已变化，请回到当前设计重新提问。')
    if(!V.session.hasKit) return M('需要 SolidCraft',note(V.toolStatus?.('solid')?.detail||'请先接入 SolidCraft。')+
      '<div class="ve-act">'+B('close','取消','','btn')+B('setup','本机配置','settings','primary')+'</div>')
    const details=target?note(target.name+' · '+target.rev+'\n原生文档 SHA-256 '+target.native_sha256+
      '\n只填入候选筋宽，仍需试改、核对并另存设计。原网格和已有计算保持不变。'):
      '<p>两条直筋沿 X 方向对称布置，孔中心到相邻两边等距。预期净体积 '+
      bracketVolume(recipe).toFixed(3)+' mm³。</p>'+
      note('将在本系统打开独立原生草稿。保存设计、生成网格和确认运行均需另行操作。')
    M('支架建模 · 核对尺寸',note(message.text.split('\n').slice(0,target?2:3).join('\n'))+details+
      '<div class="ve-act">'+B('close','取消','','btn')+
      '<button class="primary" data-build-bracket>'+(target?'带入试改值':'创建原生草稿')+'</button></div>',body=>{
        const button=body.querySelector('[data-build-bracket]')
        button.onclick=async()=>{
          if (!valid() || !body.isConnected) return toast('原引用已变化。')
          button.disabled=true
          try {await V.openBracket(target?{...recipe,target}:recipe,()=>body.isConnected && valid())}
          catch (error) {button.disabled=false;toast(error.message)}
        }
      })
  }

  function reference(i) {
    const m = V.s.messages[i], origin = m?.origin
    if (!origin) return
    const valid = () => sameOrigin(origin, source(V, V.node(origin.node_id)))
    M('提问时的引用', note(summary(origin)) +
      (m.serviceId ? note('CLI ' + m.serviceId + '\n服务摘要 ' + m.serviceDigest) : '') +
      note('请求号 ' + m.request_id) +
      (m.reference ? note(m.reference) : '') + (m.evidence ? note('证据\n' + m.evidence) : '') +
      (valid() ? '<div class="ve-act"><button id="cliLocate" class="primary">定位原对象</button></div>' :
        note('对象缺失或版本、工况已变化，仅显示当时的引用。')), body => {
        const locate = body.querySelector('#cliLocate')
        if (locate) locate.onclick = () => {
          if (V.s.messages[i] !== m || !valid()) return toast('原引用已变化。')
          closeDialog()
          V.selectTarget(origin.node_id)
        }
      })
  }

  // 切焦点时先在本地封住后续步骤。即使 grant 的回执晚到，也不再执行 apply。
  async function release(x) {
    if (!x || V.session !== x.session || V.assist?.scope() !== x.scope) return
    try {
      if (x.grant) await request('revoke', {grant:x.grant})
      else if (x.phase === 'review' && x.field) await request('reject', {token:x.token})
    } catch { if (same(x)) toast('本地建议已清除，服务撤回回执待核对。作业不受影响。') }
  }

  function deauthorize() {
    if (pending) pending.detached = true
    const x = plan
    plan = undefined
    clearTimeout(x?.timer)
    return release(x)
  }

  function reset() {
    if (busy()) void cancel()
    selection = undefined
    service = undefined
    void deauthorize()
  }

  function check(x) {
    if (!x || x !== plan) return false
    if (x.deadline <= Date.now()) {
      clearTimeout(x.timer)
      plan = undefined
      render()
      toast('建议或授权已过期，未发送下一步。请重新核对并提问。')
      return false
    }
    if (available() && local() && matches(x) && !V.hasCaeEdits?.()) return true
    void deauthorize()
    render()
    toast(V.hasCaeEdits?.() ? '请先处理 VibeCAE 未应用的表单与网格任务。' : '对象、工况、映射、网格或配置已变化。旧建议失效，请重新核对。')
    return false
  }

  async function authorize(continuous) {
    const x = plan
    if (!check(x) || x.phase !== 'review') return
    x.phase = 'granting'
    render()
    try {
      const {grant} = await request('grant', {token:x.token}, () => x === plan && x.deadline > Date.now() && local() && matches(x) && !V.hasCaeEdits?.())
      if (!grant) throw Error('未获得有效授权。')
      x.grant = grant
      if (x !== plan) return release(x)
      if (!check(x)) return
      x.phase = 'ready'
      if (continuous) x.timer = setTimeout(() => apply(x), 3000)
      render()
    } catch (error) {
      if (plan !== x) return
      plan = undefined
      render()
      toast('授权失败 · ' + error.message)
    }
  }

  function complete(x,row,receipt) {
    if (!confirmedReceipt(row,receipt)) throw Error('应用回执与原操作不匹配。')
    receipts.clear(row)
    if (x && plan === x) plan = undefined
    // 服务端已推进保存点。查询不会把旧状态送回服务，也不覆盖撤权后或其他页面的编辑。
    if (x && matches(x) && local() && !V.s.chatDraft && !V.hasCaeEdits?.()) window.location.reload()
    else {
      render()
      toast('原请求已应用于保存点 ' + receipt.revision + '。请保留当前编辑，重新打开工程核对。')
    }
  }

  async function lookup() {
    const row = receipts.read()
    if (!row || checking || plan?.phase === 'applying') return
    const x = plan?.command === row.command ? plan : null
    const scope = V.assist.scope(), session = V.session
    checking = row.command
    render()
    try {
      const result = await request('receipt',{request_id:row.command})
      if (session !== V.session || scope !== V.assist.scope() || receipts.read()?.command !== row.command) return
      const active = x && x === plan && matches(x) && local() ? x : null
      if (result.status === 'applied') return complete(active,row,result.receipt)
      if (result.status === 'not_found') {
        receipts.clear(row)
        if (active?.grant) active.phase = 'retry'
        else toast('原请求未登记，未重送。')
      } else toast('原请求待核对，未重送。')
    } catch (error) {
      if (session === V.session && scope === V.assist.scope()) toast(error.message + ' 原请求待核对，未重送。')
    } finally {
      checking = undefined
      render()
    }
  }

  async function apply(x) {
    if (!check(x) || !['ready','retry'].includes(x.phase) || receipts.read()) return
    clearTimeout(x.timer)
    x.timer = undefined
    const prior = x.phase
    x.phase = 'saving'
    render()
    try {
      if (!await V.session.flush()) throw Error('保存失败，未发送应用请求。')
      if (!check(x)) return
      x.phase = 'applying'
      x.command ??= crypto.randomUUID()
      const row = receipts.remember(x)
      render()
      const receipt = await request('apply', {grant:x.grant, request_id:x.command}, () => x === plan && x.deadline > Date.now() && local() && matches(x) && !V.hasCaeEdits?.())
      if (!same(x)) return
      complete(x === plan ? x : null,row,receipt)
    } catch (error) {
      if (plan !== x) return
      x.phase = x.phase === 'saving' ? prior : 'unknown'
      render()
      if (x.phase === 'unknown' && V.session.hasAssistantReceipts) await lookup()
      else toast(error.message)
    }
  }

  function controls() {
    if (busy()) return B('cliCancel','取消咨询','x','ve-q')
    const row = receipts.read()
    if (row && plan?.phase !== 'applying') {
      return note((checking === row.command ? '正在核对回执 · ' : '回执待核对 · ') + row.command) +
        (!checking ? B('cliReceipt','查询原回执','search','ve-q') : '') +
        (plan?.grant ? B('cliRevoke','撤回授权 · 不影响作业','x','ve-q') : '')
    }
    if (!plan || !same(plan)) return online() && !service.builtin && local() && selected()?.mappingSource ?
      B('cliMapping','解释映射歧义','search','ve-q') : ''
    const {phase, timer, command, origin, diff, field} = plan
    if (!matches(plan) && phase !== 'applying') {
      void deauthorize()
      return note('来源已变化，旧建议失效。请核对工况、网格与设置后重新提问。')
    }
    const target = [origin.name, origin.node_id, origin.case_id, origin.revision].filter(Boolean).join(' · ')
    const status = {
      review:field ? '5 分钟内仅修改本工况草稿的单频激励，不改扫频、其他工况或独立试算。请重新预检，计算须另行确认。' :
        '仅修改本工况的模态阶数，不求解，不改其他工况或总成。',
      granting:'正在请求授权…', ready:timer ? '3 秒后自动应用本次建议。' : '已授权，等待应用。',
      saving:'正在保存工程…', applying:'正在应用并回读…',
      unknown:'本机服务无法核对回执，请保留请求号并核对工程 · ' + command,
      retry:'原请求未登记 · ' + command + '。重送复用原请求号。'
    }
    return note(target + '\n' + diff + '\n' + status[phase]) +
      (phase === 'review' ? B('cliGrant','逐步授权','shield-check','ve-q') +
        B('cliContinuous','授权并连续应用','arrow-up-right','ve-q') : '') +
      (phase === 'ready' && timer ? B('cliPause','暂停后续操作','pause','ve-q') : '') +
      (phase === 'ready' && !timer || phase === 'retry' ? B('cliApply',phase === 'retry' ? '重送原请求' : field ? '应用单频设置' : '应用阶数设置','check','ve-q') : '') +
      B('cliRevoke',phase === 'review' ? '放弃建议' : '撤回授权 · 不影响作业','x','ve-q')
  }

  function memory(recall = false) {
    if (!available()) return offlineMemory()
    const x = context(), origin = selected()
    const terms = [origin?.node_id, origin?.type, origin?.name, origin?.kind, origin?.caseName,
      origin?.case_id !== 'default' && origin?.case_id].filter(Boolean)
    M(recall ? '召回工程记忆' : '工程记忆',
      note('仅在本工程查看，不会自动外发。按对象 ID、名称、类型或工况完整匹配。') +
      '<div class="ve-act">' +
      (recall ? B('memory','管理条目','notebook-pen','btn') :
        B('cliLegacy','离线约定','','btn') + B('cliRecall','按当前对象召回','history','btn') +
        (V.isExample?.() === false ? B('scriptReviews','脚本复盘','','btn') : '') +
        '<button class="primary" id="cliAdd">新增记忆</button>') +
      '</div><div id="cliItems">正在读取…</div>', async body => {
        const list = body.querySelector('#cliItems')
        if (!recall) body.querySelector('#cliAdd').onclick = () => edit(x, {condition:origin?.node_id || '', revision:0})
        try {
          const {items} = await request(recall?'recall':'memories')
          if (!body.isConnected || !same(x)) return
          const rows = recall ? items.filter(item => item.active && terms.includes(item.condition.trim())) : items
          list.innerHTML = rows.map(item =>
            '<h3>' + E(item.title) + ' · ' + (item.active ? '已确认' : '已停用') + '</h3>' +
            note('条件 ' + item.condition + ' · 修订 ' + item.revision + '\n' + item.content + '\n证据 ' + item.evidence) +
            (recall ? '<button class="ve-q">带入提问草稿</button>' : '<button class="ve-q">编辑记忆</button>')).join('') ||
            note(recall ? '没有适用于当前对象的已确认记忆。' : '暂无工程记忆。')
          list.querySelectorAll('button').forEach((button, i) => button.onclick = () => {
            if (!same(x) || !body.isConnected) return
            if (!recall) return edit(x, rows[i])
            if (!sameOrigin(origin,selected())) return toast('当前对象已变化，请重新召回')
            const item = rows[i]
            addReviewDraft(V,'工程记忆「'+item.title+'」','适用条件 · '+item.condition+'\n'+item.content)
          })
        } catch (error) {
          if (same(x)) list.textContent = error.message
        }
      })
  }

  function edit(x, item) {
    if (!same(x)) return
    const fields = {title:'标题', condition:'适用条件（对象 ID、名称、类型或工况）', evidence:'来源与证据', content:'经验内容'}
    M('编辑工程记忆', Object.entries(fields).map(([key, label]) =>
      '<label class="ve-field">' + label + '<textarea rows="' + (key === 'content' ? 4 : 1) +
      '" name="' + key + '">' + E(item[key]) + '</textarea></label>').join('') +
      '<div class="ve-act">' + B('memory','取消','','btn') +
      (item.active ? '<button class="btn" id="cliDisable">停用原条目</button>' : '') +
      '<button class="primary" id="cliSave">确认并启用</button></div>', body => {
        let saving = false
        async function submit(active) {
          if (saving || !same(x) || !body.isConnected) return
          const payload = {revision:item.revision, active}
          if (item.id) payload.id = item.id
          for (const key of Object.keys(fields)) {
            payload[key] = active ? body.querySelector('[name=' + key + ']').value.trim() : item[key]
            if (!payload[key]) return toast('请填写' + fields[key])
          }
          saving = true
          try {
            await request('remember', payload)
            if (body.isConnected && same(x)) memory()
          } catch (error) {
            if (same(x)) toast(error.message)
          } finally { saving = false }
        }
        body.querySelector('#cliSave').onclick = () => submit(true)
        if (item.active) body.querySelector('#cliDisable').onclick = () => submit(false)
      })
  }

  Object.assign(V.actions, {
    connectCodex: () => {
      if (busy() || plan || receipts.read()) return toast('请先结束当前咨询、核对回执或撤回助手授权。')
      if (online() && service.id!==codexId) return toast('已选择其他 CLI，请先在助手服务中停用本次连接。')
      const selectionAtStart = selection
      connectCodex(V,{
        recheck:status()==='unavailable',
        expected:retestCodex(),
        current:()=>selectionAtStart===selection && !(online() && service.id!==codexId) && !busy() && !plan,
        select:p=>V.selectAssistantCLI(p)
      })
    },
    scriptReviews: () => {
      if (!available() || V.isExample()) return toast('请在本机服务中打开自建系统')
      const x=context()
      reviewDialog(V,{request,active:()=>same(x),remember:item=>edit(x,{...item,condition:selected()?.node_id||''})})
    },
    cliMapping: () => preview('请引用当前选区和网格证据解释映射歧义，列出需人工复核的项目。'),
    cliServices: services, cliReference: reference, cliBracket: bracket, cliCancel: cancel,
    cliGrant: () => authorize(false), cliContinuous: () => authorize(true),
    cliReceipt: lookup, cliApply: () => apply(plan), cliRevoke: () => { void deauthorize(); render() },
    cliPause: () => {
      if (!plan?.timer) return
      clearTimeout(plan.timer)
      plan.timer = undefined
      render()
    },
    cliRecall: () => memory(true), cliLegacy: offlineMemory
  })
  return {available, online, controls, preview, deauthorize, reset, restoreDefault, status, retestCodex,
    builtinCodex:()=>online() && service.builtin,
    memory: () => memory(), name: () => service?.name, authorized: () => !!plan?.grant}
}
