// 跨刷新只留原请求的核对字段，不能凭查询记录重建授权、重新派发或切换对象。
export const validHz = x => Number.isFinite(x) && x > 0 && x <= Number.MAX_SAFE_INTEGER
function validSetting(row) {
  if (row.field === 'frequency_hz')
    return row.unit === 'Hz' && validHz(row.before) && validHz(row.after) && row.before !== row.after &&
      Number.isSafeInteger(row.version) && row.version > 0 && typeof row.mesh === 'string'
  return row.field === undefined && row.unit === undefined &&
    Number.isSafeInteger(row.before) && Number.isSafeInteger(row.after)
}

export function pendingReceipts(view) {
  const fallback = new Map()
  const key = () => 've.pending-assistant.' + view.assist.scope()
  function read() {
    if (!view.assist?.available() || !view.session.hasAssistantReceipts) return
    const id = key()
    if (fallback.has(id)) return fallback.get(id)
    try {
      const value = JSON.parse(sessionStorage.getItem(id))
      if (value && /^[a-f0-9-]{36}$/.test(value.request_id) && /^[a-f0-9-]{36}$/.test(value.command) &&
          typeof value.node_id === 'string' && typeof value.case_id === 'string' &&
          validSetting(value)) return value
    } catch {}
  }
  function remember(x) {
    const {command,request_id,before,after,origin:{node_id,case_id}} = x
    const row = {command,request_id,node_id,case_id,before,after}
    if (x.field === 'frequency_hz')
      Object.assign(row,{field:x.field,unit:'Hz',version:x.origin.configVersion,mesh:x.origin.mesh})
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
    validSetting(row) && row.field === receipt.field && row.unit === receipt.unit &&
    (!row.field || receipt.version === row.version && receipt.applied_version === row.version + 1 &&
      receipt.mesh === row.mesh) &&
    receipt.before === row.before && receipt.after === row.after &&
    receipt.message_id === row.request_id && receipt.node_id === row.node_id &&
    receipt.case_id === row.case_id
}
