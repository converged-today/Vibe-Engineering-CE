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
    if ((!session.projectId || ['ask','apply','grant'].includes(op)) && !await session.flush()) {
      throw Error('工程尚未保存，请先核对保存状态。')
    }
    const key = scope()
    if (!session.projectId || key !== JSON.stringify([session.projectId, selected])) {
      throw Error('工程已切换，未发送。')
    }
    const response = await fetch('/api/personal/agent/' + encodeURIComponent(op), {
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
