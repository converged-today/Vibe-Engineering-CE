// 本机工作区、工程 UUID、目录项目和系统均须与当前页面一致。
export function assistantClient(view) {
  const current = () => {
    const db = view.db()
    return {system:db.index, catalog:db.systems.find(row => row[0] === db.index)?.[1]}
  }
  // 与历史待核对回执的存储键一致，工作区与工程分别绑定。
  const identity = (workspace, project, selected) => JSON.stringify([workspace, JSON.stringify([project,selected])])
  const scope = () => identity(view.session?.workspace,view.session?.projectId,current())
  const available = () => view.session?.hasAssistant === true
  async function request(op, data = {}, beforeSend) {
    if (!available()) throw Error('当前服务未开放工程助手。')
    const selected = current(), session = view.session
    const {workspace,projectId} = session
    const active = project => view.session===session && available() &&
      session.workspace===workspace && identity(workspace,project,selected)===scope()
    if (!workspace || !active(projectId)) throw Error('工程已切换，未发送。')
    if (op === 'receipt') {
      const id = data.request_id
      if (!projectId || !session.hasAssistantReceipts || !/^[a-f0-9-]{36}$/.test(id))
        throw Error('当前服务无法核验助手回执。')
      const query = new URLSearchParams({...selected, request_id:id})
      const response = await fetch('/api/personal/agent/receipt?' + query, {
        cache:'no-store', signal:AbortSignal.timeout(10000),
        headers:{'X-VE-Workspace':workspace,'X-VE-Project-Id':projectId}
      })
      const result = await response.json()
      if (!response.ok || !active(projectId) || !session.hasAssistantReceipts ||
          response.headers.get('X-VE-Workspace') !== workspace ||
          result?.project_id !== projectId || result.catalog !== selected.catalog ||
          result.system !== selected.system || result.request_id !== id ||
          !['applied','unknown','not_found'].includes(result.status) ||
          (result.status === 'applied' ? !result.receipt : result.receipt !== null))
        throw Error('无法核对原助手请求。')
      return result
    }
    if ((!projectId || ['ask','apply','grant','codex-connect'].includes(op)) && !await session.flush()) {
      throw Error('工程尚未保存，请先核对保存状态。')
    }
    // 仅初次保存可以取得新 UUID，已有工程的 UUID 不能随 flush 转移。
    const project = projectId || session.projectId
    if (!project || !active(project)) {
      throw Error('工程已切换，未发送。')
    }
    // 保存展示消息也可能等待另一份编辑。最后一次保存完成后再核对用户确认的外发范围。
    if (beforeSend && !beforeSend()) throw Error('网格、选区或提问来源已变化，未发送。')
    const timeout = op==='apply' ? 15000 : ['codex-connect','codex-status'].includes(op) ? 35000 : 0
    const response = await fetch('/api/personal/agent/' + encodeURIComponent(op), {
      ...(timeout ? {signal:AbortSignal.timeout(timeout)} : {}),
      method:'POST', headers:{'Content-Type':'application/json','X-VE-Workspace':workspace,
        'X-VE-Project-Id':project},
      body:JSON.stringify({...selected,revision:session.revision,data})
    })
    const result = await response.json()
    if (!active(project) || response.headers.get('X-VE-Workspace') !== workspace) {
      throw Error('工程已切换，请回原工程核对记录。')
    }
    if (!response.ok) throw Error(typeof result.detail === 'string' ? result.detail :
      result.detail?.message || '助手操作未完成，请核对最近活动。')
    return result
  }
  return {available, scope, request}
}
