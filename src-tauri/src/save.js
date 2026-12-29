// 只允许宿主主动发起的保存。先从各编辑器回读，否则 flush 只能得到上次轮询的快照。
(() => {
  const v = window.VE, session = v?.session, state = v?.s
  const attempt = { status: "saving" }
  window.__veSaveAttempt = attempt
  const finish = status => { if (window.__veSaveAttempt === attempt) attempt.status = status }
  if (document.querySelector('dialog[open] [data-workbench-setup]')) v.close()
  const safe = () => window.__veSaveAttempt === attempt && state && v.s === state && v.session === session &&
    session?.workspace === window.__veOriginalWorkspace && !state.cadDirty &&
    !v.switchingSystem && !v.hasCaeEdits?.() && !v.caeEditLocation?.() && !v.hasStaticEdits?.() &&
    !document.querySelector('dialog[open],.s-eh [data-s=apply].pending')
  if (!safe()) {
    finish(!state && document.querySelector('#shell>[role=alert]') ? 'empty' :
      v?.hasStaticEdits?.() ? 'statics' : v?.caeEditLocation?.() ? 'cae' : 'dirty')
    return
  }
  document.body.inert = true
  void (async () => {
    for (const node of state.nodes) {
      if (!v.hasCAD(node.id)) continue
      if (await v.flushCAD(node.id) !== true) return finish('cad')
      if (!safe()) return finish('dirty')
    }
    finish(await session.flush() && safe() ? 'saved' : 'dirty')
  })().catch(() => finish('error'))
})()
