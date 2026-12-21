// 对象序号只对应保存点内的业务变更，查询不触发自动保存、版本采用或运行。
const labels = {created:'新增', updated:'修改', deleted:'删除', baseline:'建立索引'}

export async function historyPage(session, system, id, after, revision = 0) {
  const {workspace, projectId} = session
  const invalid = () => Error('无法核对对象变更，请重新打开工程。')
  if (!projectId) throw Error('请先保存工程，再查看对象变更。')
  const params = new URLSearchParams({system_id:system, object_id:id, after, limit:30})
  const response = await fetch('/api/personal/objects/history?' + params, {
    cache:'no-store', headers:{'X-VE-Workspace':workspace, 'X-VE-Project-Id':projectId},
  })
  if (!response.ok || response.headers.get('X-VE-Workspace') !== workspace) throw invalid()
  const page = await response.json()
  if (page.project_id !== projectId || session.projectId !== projectId || page.system_id !== system ||
      page.object_id !== id || !Number.isSafeInteger(page.revision) || page.revision < revision ||
      !Array.isArray(page.history) || page.history.length > 30 || page.cursor !== after + page.history.length ||
      typeof page.has_more !== 'boolean' || (page.has_more && !page.history.length)) throw invalid()
  for (const row of page.history) {
    if (!Object.hasOwn(labels,row.change) || row.version !== ++after || !Number.isSafeInteger(row.revision) ||
        row.revision <= revision || row.revision > page.revision ||
        (row.change === 'deleted' ? row.sha256 !== null : !/^[a-f0-9]{64}$/.test(row.sha256))) throw invalid()
    revision = row.revision
  }
  return page
}

export function openObjectHistory(view, id) {
  const system = view.sys(), node = view.node(id)
  if (!node || !view.session.hasObjectHistory) return
  view.modal(node.name + ' · 对象变更', '<div class="ve-note">仅列出已保存的业务变更。对象序号与设计版本分别记录，旧工程从建立索引时开始。</div>' +
    '<div data-history></div><p role="status"></p><div class="ve-act"><button class="btn">加载更多</button></div>', body => {
    const list = body.querySelector('[data-history]')
    const message = body.querySelector('[role=status]')
    const more = body.querySelector('button')
    let cursor = 0, revision = 0
    async function load() {
      more.disabled = true
      message.textContent = '读取中…'
      try {
        const page = await historyPage(view.session, system, id, cursor, revision)
        if (!body.isConnected || view.sys() !== system) return
        for (const row of page.history) {
          const item = document.createElement('p')
          item.textContent = '序号 ' + row.version + ' · ' + labels[row.change] + ' · 保存点 ' + row.revision
          if (row.sha256) item.title = 'SHA-256 ' + row.sha256
          list.append(item)
          revision = row.revision
        }
        cursor = page.cursor
        message.textContent = cursor ? '' : '暂无已保存的对象变更。'
        more.hidden = !page.has_more
        more.disabled = false
      } catch (error) {
        message.textContent = error.message
        more.hidden = true
      }
    }
    more.onclick = load
    void load()
  }, 520)
}
