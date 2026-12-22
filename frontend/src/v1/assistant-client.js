// 本机工作区、工程 UUID、目录项目和系统均须与当前页面一致。
export function assistantClient(view) {
  const current = () => {
    const db = view.db()
    return {system:db.index, catalog:db.systems.find(row => row[0] === db.index)?.[1]}
  }
  const scope = () => JSON.stringify([view.session.projectId, current()])
  const available = () => view.session.hasAssistant === true
  async function request(op, data = {}) {
    if (!available()) throw Error('当前服务未开放工程助手。')
    const selected = current(), session = view.session
    if (op === 'receipt') {
      const key = scope(), id = data.request_id
      if (!session.projectId || !session.hasAssistantReceipts || !/^[a-f0-9-]{36}$/.test(id))
        throw Error('当前服务无法核验助手回执。')
      const query = new URLSearchParams({...selected, request_id:id})
      const response = await fetch('/api/personal/agent/receipt?' + query, {
        cache:'no-store', signal:AbortSignal.timeout(10000),
        headers:{'X-VE-Workspace':session.workspace,'X-VE-Project-Id':session.projectId}
      })
      const result = await response.json()
      if (!response.ok || view.session !== session || key !== scope() ||
          response.headers.get('X-VE-Workspace') !== session.workspace ||
          result?.project_id !== session.projectId || result.catalog !== selected.catalog ||
          result.system !== selected.system || result.request_id !== id ||
          !['applied','unknown','not_found'].includes(result.status) ||
          (result.status === 'applied' ? !result.receipt : result.receipt !== null))
        throw Error('无法核对原助手请求。')
      return result
    }
    if ((!session.projectId || ['ask','apply','grant'].includes(op)) && !await session.flush()) {
      throw Error('工程尚未保存，请先核对保存状态。')
    }
    const key = scope()
    if (!session.projectId || key !== JSON.stringify([session.projectId, selected])) {
      throw Error('工程已切换，未发送。')
    }
    const response = await fetch('/api/personal/agent/' + encodeURIComponent(op), {
      ...(op === 'apply' ? {signal:AbortSignal.timeout(15000)} : {}),
      method:'POST', headers:{'Content-Type':'application/json','X-VE-Workspace':session.workspace,
        'X-VE-Project-Id':session.projectId},
      body:JSON.stringify({...selected,revision:session.revision,data})
    })
    const result = await response.json()
    if (key !== scope() || response.headers.get('X-VE-Workspace') !== session.workspace) {
      throw Error('工程已切换，请回原工程核对记录。')
    }
    if (!response.ok) throw Error(typeof result.detail === 'string' ? result.detail :
      result.detail?.message || '助手操作未完成，请核对最近活动。')
    return result
  }
  return {available, scope, request}
}
