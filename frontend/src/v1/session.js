// 只有本地工作区持有会话版本。多个工作台不能用相同的旧版本相互覆盖。
const endpoint = '/api/personal/session'

export async function openSession(view) {
  const response = await fetch(endpoint, {cache: 'no-store'})
  if (!response.ok) throw Error('无法读取本机工作区，请检查磁盘和本机服务。')
  if (response.headers.get('X-VE-CAD-Damaged') === '1') {
    throw Error('当前保存点的 CAD 文件缺失或已损坏。原工程已保留，可导出较早的完整保存点。')
  }
  const workspace = response.headers.get('X-VE-Workspace')
  let {revision, state} = await response.json()
  if (!workspace || !Number.isSafeInteger(revision) || revision < 0 ||
      (revision === 0 ? state !== null : !state?.states?.[state.index]?.nodes)) {
    throw Error('工作台会话无效，已保留原文件。')
  }

  let stored = JSON.stringify(state)
  let latest = stored
  let writing, pending, failure = '', lastWarning = '', conflict = false

  function status() {
    const label = document.getElementById('save-state')
    if (label) {
      label.textContent = failure || (writing || latest !== stored ? '正在保存' : '本机保存')
      label.classList.toggle('ve-red', !!failure)
      label.dataset.revision = String(revision)
      if (!label.closest('.ve-foot')) label.hidden = !failure
    }
  }
  async function drain() {
    while (pending || latest !== stored) {
      // 回执丢失时先重送原字节和原命令号，再保存后来编辑的状态。
      pending ??= {snapshot:latest, id:crypto.randomUUID()}
      const {snapshot,id} = pending
      const body = '{"expected_revision":' + revision + ',"state":' + snapshot + '}'
      try {
        const result = await fetch(endpoint, {
          method: 'PUT', body, keepalive: new Blob([body]).size < 60000,
          headers: {'Content-Type': 'application/json', 'X-VE-Workspace': workspace,
            'Idempotency-Key': id},
        })
        conflict = result.status === 409
        if (result.status >= 400 && result.status < 500) pending = undefined
        if (conflict) throw Error('版本冲突，请先导出副本再重新打开')
        if (result.status === 422) {
          const data = await result.json()
          throw Error(typeof data.detail === 'string' ? data.detail : '本次保存未通过校验')
        }
        if (result.status === 413) throw Error('会话过大，未保存，请导出备份')
        if (!result.ok || (await result.json()).revision !== revision + 1) {
          throw Error('工作区未保存，请检查本机服务后按 Ctrl+S 重试')
        }
        if (lastWarning && document.getElementById('toast')?.textContent === lastWarning) view.toast('')
        lastWarning = ''
        stored = snapshot
        pending = undefined
        revision++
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
    latest = JSON.stringify(db)
    if (retry && !conflict) failure = ''
    if (!failure && !writing && (pending || latest !== stored)) {
      writing = drain().finally(() => { writing = undefined; status() })
    }
    status()
    return !failure
  }
  function beforeLeave(event) {
    if (writing || pending || latest !== stored) {
      event.preventDefault()
      event.returnValue = true
    }
  }
  window.addEventListener('beforeunload', beforeLeave)
  return {
    state, workspace, queue, status,
    hasStepEdit: response.headers.get('X-VE-Step-Edit') === '1',
    hasStepReplay: response.headers.get('X-VE-Step-Replay') === '1',
    replaySources: (response.headers.get('X-VE-Replay-Sources')||'').split(',').filter(Boolean),
    hasTopologyMapping: response.headers.get('X-VE-Topology-Mapping') === '1',
    hasMesh: response.headers.get('X-VE-Mesh') === '1',
    hasMechanicsV3: response.headers.get('X-VE-Mechanics-V3') === '1',
    hasMeshQuality: response.headers.get('X-VE-Mesh-Quality') === '1',
    hasBalancedMesh: response.headers.get('X-VE-Balanced-Mesh') === '1',
    hasGradedMesh: response.headers.get('X-VE-Graded-Mesh') === '1',
    hasMaterialLibrary: response.headers.get('X-VE-Material-Library') === '1',
    hasMechanicsV4: response.headers.get('X-VE-Mechanics-V4') === '1',
    hasMechanicsV2: response.headers.get('X-VE-Mechanics-V2') === '1',
    hasMechanics: response.headers.get('X-VE-Mechanics') === '1',
    hasConnectors: response.headers.get('X-VE-Connectors') === '1',
    hasContact: response.headers.get('X-VE-Contact') === '1',
    hasModels: response.headers.get('X-VE-Models') === '1',
    deck: response.headers.get('X-VE-Deck'),
    hasRecovery: response.headers.get('X-VE-Recovery') === '1',
    get revision() { return revision },
    hasKit: response.headers.get('X-VE-Kit') === '1',
    hasArchive: response.headers.get('X-VE-Archive') === '1',
    async flush() {
      if (!queue(view.db(), true)) return false
      return await writing ?? !failure
    },
  }
}
