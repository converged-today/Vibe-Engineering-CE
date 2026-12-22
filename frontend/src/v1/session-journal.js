// 游标只跟踪已读事件。别的窗口保存后，本地编辑仍使用原来的系统基版。
const endpoint = '/api/personal/session'
const projectPattern = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/

export function sessionJournal(headers, workspace, capabilities, notify) {
  const {hasSessionEvents, hasSessionReceipts} = capabilities
  let project = headers.get('X-VE-Project-Id')
  let cursor = Number(headers.get('X-VE-Event-Cursor'))
  if (hasSessionEvents && (!headers.has('X-VE-Event-Cursor') || !Number.isSafeInteger(cursor) ||
      cursor < 0 || (cursor && !project) || (project && !projectPattern.test(project)))) {
    throw Error('工程身份或事件游标无效，请重新打开工作台。')
  }
  const own = new Set()
  let refreshing

  function scope() {
    return {'X-VE-Workspace': workspace, ...(project ? {'X-VE-Project-Id': project} : {})}
  }
  function checkIdentity(response, id) {
    if (response.headers.get('X-VE-Workspace') !== workspace || !projectPattern.test(id) ||
        (project && project !== id)) throw Error('工程已切换，请保留本地编辑后重新打开。')
  }

  async function write(command) {
    const {id, method, body} = command
    const headers = {...scope(), 'Content-Type':'application/json', 'Idempotency-Key': id}
    if (command.attempted && hasSessionReceipts) {
      // 查询时校验原方法和规范化载荷。仅明确未登记时才重发。
      const response = await fetch(endpoint + '/receipt', {
        method: 'POST', cache: 'no-store', body, headers: {...headers, 'X-VE-Method': method},
      })
      if (response.status === 409) return response
      const receipt = await response.json()
      if (response.ok) {
        checkIdentity(response, receipt.project_id)
        if (receipt.method !== method || receipt.request_id !== id) throw Error('保存回执与请求不符。')
        project = receipt.project_id
        return Response.json({revision: receipt.revision})
      }
      if (response.status !== 404 || receipt.detail?.code !== 'RECEIPT_NOT_FOUND' ||
          response.headers.get('X-VE-Workspace') !== workspace) {
        throw Error('暂时无法核验保存回执，请稍后按 Ctrl+S 重试。')
      }
    }
    command.attempted = true
    if (hasSessionEvents) own.add(id)
    const result = await fetch(endpoint, {
      method, body, headers, keepalive: new Blob([body]).size < 60000,
    })
    if (result.ok && hasSessionEvents) {
      const id = result.headers.get('X-VE-Project-Id')
      checkIdentity(result, id)
      project = id
    }
    if (result.status >= 400 && result.status < 500) own.delete(id)
    return result
  }

  // 主动查阅历史使用独立游标，不消费其他窗口的未读事件。
  async function readEvents(after,limit=100) {
    if (!hasSessionEvents || !project) throw Error('请先保存工程后再查阅记录。')
    const response = await fetch('/api/personal/events?after=' + after + '&limit=' + limit, {
      cache: 'no-store', headers: scope(),
    })
    if (response.status === 409) throw Error('工程或事件游标已变更，请先导出副本再重开。')
    if (!response.ok) throw Error('工程更新检查失败，切回窗口后重试。')
    const page = await response.json()
    checkIdentity(response, page.project_id)
    const events = page.events
    if (!Array.isArray(events) || events.length > limit || typeof page.has_more !== 'boolean' ||
        !Number.isSafeInteger(page.cursor) || page.cursor !== after + events.length ||
        (page.has_more && !events.length) || events.some((e,i) => e?.seq !== after+i+1 ||
        e.kind !== 'session.saved' || !Array.isArray(e.systems) || typeof e.metadata_changed !== 'boolean')) {
      throw Error('工程事件不连续，请保留本地编辑后重开。')
    }
    return page
  }

  async function replay() {
    let external = false
    let links = 0, moves = 0, actions = 0
    do {
      const page = await readEvents(cursor)
      const events = page.events
      for (const event of events) {
        if (!own.delete(event.request_id) && (event.metadata_changed || event.systems.length)) {
          external = true
          if (Array.isArray(event.relation_changes))links+=event.relation_changes.length
          if (Array.isArray(event.domain_changes))actions+=event.domain_changes.length
          if (Array.isArray(event.movements))moves+=event.movements.length
        }
      }
      cursor = page.cursor
      if (!page.has_more) break
    } while (true)
    if (external) notify('其他窗口已更新工程'+(links?'，关联变更 '+links+' 项':'')+
      (moves?'，移动 '+moves+' 项':'')+(actions?'，工程操作 '+actions+' 项':'')+'，当前编辑已保留。保存后重新打开可查看更新。')
  }

  function refresh() {
    if (!hasSessionEvents || !project) return Promise.resolve()
    refreshing ??= replay().catch(error => notify(error instanceof TypeError
      ? '本机服务暂时不可用，切回窗口后重试。' : error.message)).finally(() => { refreshing = undefined })
    return refreshing
  }
  if (hasSessionEvents) {
    window.addEventListener('focus', refresh)
    window.addEventListener('online', refresh)
  }
  return {write, refresh, readEvents, get projectId() { return project }, get cursor() { return cursor },
    afterSave() { if (own.size >= 32) void refresh() }}
}
