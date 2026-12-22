// 跨刷新只留原请求的核对字段，不能凭查询记录重建授权、重新派发或切换对象。
export function pendingReceipts(view) {
  const fallback = new Map()
  const key = () => 've.pending-assistant.' + JSON.stringify([view.session.workspace, view.assist.scope()])
  function read() {
    if (!view.assist?.available() || !view.session.hasAssistantReceipts) return
    const id = key()
    if (fallback.has(id)) return fallback.get(id)
    try {
      const value = JSON.parse(sessionStorage.getItem(id))
      if (value && /^[a-f0-9-]{36}$/.test(value.request_id) && /^[a-f0-9-]{36}$/.test(value.command) &&
          typeof value.node_id === 'string' && typeof value.case_id === 'string' &&
          Number.isSafeInteger(value.before) && Number.isSafeInteger(value.after)) return value
    } catch {}
  }
  function remember(x) {
    const {command,request_id,before,after,origin:{node_id,case_id}} = x
    const row = {command,request_id,node_id,case_id,before,after}
    const id = key()
    fallback.set(id,row)
    try { sessionStorage.setItem(id, JSON.stringify(row)) } catch {}
    return row
  }
  function clear(row) {
    if (read()?.command !== row.command) return
    const id = key()
    fallback.delete(id)
    try { sessionStorage.removeItem(id) } catch {}
  }
  return {read, remember, clear}
}

export function confirmedReceipt(row, receipt) {
  return Number.isSafeInteger(receipt?.revision) && receipt.revision > 0 &&
    receipt.before === row.before && receipt.after === row.after &&
    receipt.message_id === row.request_id && receipt.node_id === row.node_id &&
    receipt.case_id === row.case_id
}
