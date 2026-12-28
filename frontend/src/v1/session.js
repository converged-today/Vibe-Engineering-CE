// 只有本地工作区持有会话版本。多个工作台不能用相同的旧版本相互覆盖。
import {readCapabilities} from './capabilities.js'
import {nodeChanges,objectTransaction,verifySystemBases} from './object-patch.js'
import {sessionJournal} from './session-journal.js'

const endpoint = '/api/personal/session'

// 逐系统捕获不可变快照。重送期间即使界面继续编辑，原请求也不会被修改。
function capture(db) {
  if (!db) return null
  const {index, states, ...metadata} = db
  // 引用只用来区分原地编辑和整套示例重置。请求始终由捕获时的不可变字符串生成。
  return {index, metadata: JSON.stringify(metadata), instances:new Map(Object.entries(states)),
    states: new Map(Object.entries(states).map(([id, state]) => [id, JSON.stringify(state)]))}
}

function changes(previous, next) {
  const ids = new Set([...previous.states.keys(), ...next.states.keys()])
  return [...ids].filter(id => previous.states.get(id) !== next.states.get(id))
}

function changed(previous, next) {
  return previous !== next && (!previous || !next || previous.index !== next.index ||
    previous.metadata !== next.metadata || changes(previous, next).length > 0)
}

export async function openSession(view) {
  const response = await fetch(endpoint, {cache: 'no-store'})
  if (!response.ok) throw Error('无法读取本机工作区，请检查磁盘和本机服务。')
  if (response.headers.get('X-VE-CAD-Damaged') === '1') {
    const error=Error('当前保存点的 CAD 文件缺失、资料附件离线或原件已损坏。原工程已保留，可导出较早的完整保存点。')
    error.archiveScope={workspace:response.headers.get('X-VE-Workspace'),
      projectId:response.headers.get('X-VE-Project-Id'),revision:(await response.json().catch(()=>null))?.revision}
    throw error
  }
  const workspace = response.headers.get('X-VE-Workspace')
  let {revision, state} = await response.json()
  if (!workspace || !Number.isSafeInteger(revision) || revision < 0 ||
      (revision === 0 ? state !== null : !state?.states?.[state.index]?.nodes)) {
    throw Error('工作台会话无效，已保留原文件。')
  }

  const capabilities = await readCapabilities(response.headers, workspace)
  const {supportsPatch} = capabilities
  const systemBases = new Map(), nodeBases = new Map()
  let lastGap = 0
  let initialBase = revision, metadataBase = revision
  let stored = capture(state)
  let latest = stored
  let writing, pending, failure = '', lastWarning = '', conflict = false
  const journal = sessionJournal(response.headers, workspace, capabilities, message => {
    if (!failure) view.toast(message)
  })

  async function prepare(snapshot) {
    const partial = supportsPatch && stored !== null
    const ids = partial ? changes(stored, snapshot) : [...snapshot.states.keys()]
    const states = Object.fromEntries(ids.map(id => [id, JSON.parse(snapshot.states.get(id) ?? 'null')]))
    const objects = Object.create(null), transactions = Object.create(null), verify = []
    const payload = {expected_revision: revision}
    if (partial) {
      payload.states = states
      payload.bases = {states:Object.create(null)}
      for (const id of ids) {
        const base = systemBases.get(id) ?? initialBase
        const replaced = stored.instances.get(id)!==snapshot.instances.get(id)
        const delta = !replaced && capabilities.hasObjectPatch &&
          nodeChanges(stored.states.get(id), states[id], base, nodeBases.get(id))
        if (delta) {
          objects[id] = delta
          delete states[id]
        } else {
          const tx = !replaced && capabilities.hasObjectTransactions && objectTransaction(stored.states.get(id),states[id],base)
          if (tx) {
            transactions[id] = tx
            delete states[id]
          } else payload.bases.states[id] = base
          if (nodeBases.has(id)) verify.push(id)
        }
      }
      if (Object.keys(objects).length) payload.objects = objects
      if (Object.keys(transactions).length) payload.transactions = transactions
      if (verify.length) await verifySystemBases(payload, verify, stored, workspace, journal.projectId)
      if (stored.metadata !== snapshot.metadata) {
        payload.metadata = JSON.parse(snapshot.metadata)
        payload.bases.metadata = metadataBase
      }
      if (stored.index !== snapshot.index) payload.index = snapshot.index
    } else {
      payload.state = {...JSON.parse(snapshot.metadata), index: snapshot.index, states}
    }
    return {snapshot, ids, objects, transactions, id: crypto.randomUUID(), method: partial ? 'PATCH' : 'PUT',
      body: JSON.stringify(payload)}
  }

  function status() {
    const label = document.getElementById('save-state')
    if (label) {
      label.textContent = failure || (writing || changed(stored, latest) ? '正在保存' : '本机保存')
      label.classList.toggle('ve-red', !!failure)
      label.dataset.revision = String(revision)
      if (!label.closest('.ve-foot')) label.hidden = !failure
    }
  }
  async function drain() {
    while (pending || changed(stored, latest)) {
      try {
        pending ??= await prepare(latest)
        const {snapshot, method, ids, objects, transactions} = pending
        const result = await journal.write(pending)
        conflict = result.status === 409
        if (result.status >= 400 && result.status < 500) pending = undefined
        if (conflict) {
          const detail = (await result.json().catch(()=>null))?.detail
          if (detail?.code === 'REQUEST_ID_REUSED') throw Error('保存请求号已用于其他内容，请先导出副本再重新打开')
          if (detail?.code === 'RESYNC_REQUIRED') throw Error('工程已切换，请先导出副本再重新打开')
          if (detail?.code==='VERSION_CONFLICT'&&Array.isArray(detail.object_ids)&&detail.object_ids.length)
            throw Error('对象版本冲突（'+detail.object_ids.length+' 项），请先导出副本再重新打开')
          throw Error('版本冲突，请先导出副本再重新打开')
        }
        if (result.status === 422) {
          const data = await result.json()
          throw Error(typeof data.detail === 'string' ? data.detail : '本次保存未通过校验')
        }
        if (result.status === 413) throw Error('会话过大，未保存，请导出备份')
        const saved = result.ok && (await result.json()).revision
        if (!Number.isSafeInteger(saved) || saved <= revision || (method === 'PUT' && saved !== revision + 1)) {
          throw Error('工作区未保存，请检查本机服务后按 Ctrl+S 重试')
        }
        if (lastWarning && document.getElementById('toast')?.textContent === lastWarning) view.toast('')
        lastWarning = ''
        // 其他窗口可能已更新未提交的系统。只推进本次确实写入的基版。
        if (method === 'PUT') initialBase = saved
        else {
          if (saved > revision + 1) lastGap = saved
          for (const key of ids) {
            const edits = objects[key] ?? transactions[key]?.upserts
            if (edits && (systemBases.get(key) ?? initialBase) < lastGap) {
              const versions = nodeBases.get(key) ?? new Map()
              for (const id of Object.keys(edits)) versions.set(id,saved)
              for (const id of transactions[key]?.remove ?? []) versions.delete(id)
              nodeBases.set(key, versions)
            } else {
              systemBases.set(key, saved)
              nodeBases.delete(key)
            }
          }
        }
        if (stored?.metadata !== snapshot.metadata) metadataBase = saved
        stored = snapshot
        pending = undefined
        revision = saved
        journal.afterSave()
        view.afterScriptSave?.()
      } catch (error) {
        failure = error instanceof TypeError ? '保存失败，请检查本机服务后按 Ctrl+S 重试' : error.message
        lastWarning = failure
        view.toast(failure)
        return false
      }
    }
    return true
  }
  function queue(db, retry = false) {
    latest = capture(db)
    if (retry && !conflict) failure = ''
    if (!failure && !writing && (pending || changed(stored, latest))) {
      writing = drain().finally(() => { writing = undefined; status() })
    }
    status()
    return !failure
  }
  function beforeLeave(event) {
    if (writing || pending || changed(stored, latest)) {
      event.preventDefault()
      event.returnValue = true
    }
  }
  window.addEventListener('beforeunload', beforeLeave)
  return {
    state, workspace, queue, status, ...capabilities,
    get revision() { return revision },
    get projectId() { return journal.projectId },
    // 新系统首次打开时，等已有保存完成再读取它的项目插件，不触发保存或重试。
    get pendingSave() { return writing },
    get eventCursor() { return journal.cursor },
    refreshEvents: journal.refresh,
    readEvents: journal.readEvents,
    async flush() {
      if (!queue(view.db(), true)) return false
      return await writing ?? !failure
    },
  }
}
