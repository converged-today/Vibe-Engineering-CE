// 恢复点由本机服务核验。只读出选定系统，不回滚整个工作区，也不接手历史作业。
import {exportBackup,verifyCheckpoint} from './portable.js'
import {offerMedia} from './archive-media.js'

const endpoint = '/api/personal/recovery'

async function read(workspace, revision) {
  const response = await fetch(revision ? endpoint + '/' + revision : endpoint, {
    cache:'no-store', headers:workspace ? {'X-VE-Workspace': workspace} : {},
  })
  if (!response.ok) throw Error(response.status === 409
    ? '工作区已切换，请重新打开。' : '无法校验保存点，请检查工程目录或使用独立备份。')
  if (response.headers.get('X-VE-CAD-Damaged') === '1') {
    const error=Error('该保存点的 CAD 文件或资料附件缺失、离线或已损坏，请核对原件或选择其他保存点。')
    error.mediaUnavailable=true
    throw error
  }
  const data = await response.json()
  if (revision && (data.revision !== revision || !data.state?.states)) {
    throw Error('保存点与所选版本不一致。')
  }
  return {...data, workspace:response.headers.get('X-VE-Workspace')}
}

function describe(point) {
  const time = new Date(point.created_at)
  const date = Number.isNaN(time.valueOf()) ? '' : time.toLocaleString('zh-CN',{hour12:false})
  return '保存点 ' + point.revision + ' · ' + date
}

export async function recoveryDialog(view, chooseFile, restore) {
  const {session,esc} = view
  const system = view.sys()
  const active = view.active()
  view.modal('恢复为副本',`
    <label class="ve-field">工程保存点<select id="recovery-point" disabled></select></label>
    <div class="ve-note" id="recovery-info" role="status">正在读取本机保存点…</div>
    <div class="ve-act">
      <button class="btn" id="recovery-file">选择备份文件</button>
      <button class="primary" id="recovery-apply" disabled>恢复到新副本</button>
    </div>`, async body => {
    const select = body.querySelector('select')
    const confirm = body.querySelector('#recovery-apply')
    const info = body.querySelector('#recovery-info')
    const input = body.querySelector('#recovery-file')
    input.onclick = () => { view.close(); chooseFile() }
    let candidate, generation = 0
    try {
      if (!await session.flush()) throw Error('当前更改未保存。请先导出备份。')
      const {checkpoints,damaged=[]} = await read(session.workspace)
      if (!body.isConnected) return
      if (damaged.length) {
        const warning = document.createElement('p')
        warning.className = 've-red'
        warning.textContent = '以下保存点未通过校验，无法恢复。修订 ' + damaged.join('、')
        info.before(warning)
      }
      for (const item of checkpoints) select.add(new Option(describe(item),item.revision))
      if (!checkpoints.length) throw Error('本机尚无可用保存点。可以选择备份文件。')
      select.disabled = false
      select.onchange = async () => {
        const request = ++generation
        const revision = Number(select.value)
        confirm.disabled = true
        candidate = undefined
        info.textContent = '正在核验保存点…'
        try {
          const {state} = await read(session.workspace, revision)
          if (!body.isConnected || request !== generation) return
          const source = state.states[system]
          if (!source) throw Error('此保存点尚无当前系统，请选择其他记录。')
          const sha256 = checkpoints.find(p=>p.revision===revision).sha256
          info.innerHTML = `<b>${esc(source.nodes[0].name)}</b> · ${source.nodes.length} 个对象 · ${source.runs.length} 条运行记录
            <p>生成独立副本，保留原工程。副本不继承作业或执行授权。</p>
            <small class="ve-sub" style="overflow-wrap:anywhere">SHA-256　${esc(sha256)}</small>`
          candidate = {source, revision, sha256}
          confirm.disabled = false
        } catch (error) {
          if (request !== generation) return
          info.textContent = error.message
          if (error.mediaUnavailable) {
            const {workspace,projectId}=session
            const current=()=>request===generation&&session===view.session&&session.workspace===workspace&&
              session.projectId===projectId&&select.value===String(revision)&&view.sys()===system&&active===view.active()
            await offerMedia(info,{workspace,projectId,revision},current,()=>select.onchange())
          }
        }
      }
      confirm.onclick = async () => {
        if (!candidate || view.sys() !== system || active !== view.active()) return
        select.disabled = confirm.disabled = input.disabled = true
        try {
          const {source,revision,sha256} = candidate
          await verifyCheckpoint(view,source)
          await restore(source,source.nodes[0].name,{system,revision,sha256})
        } catch (error) {
          info.textContent = error.message
          select.disabled = confirm.disabled = input.disabled = false
        }
      }
      await select.onchange()
    } catch (error) {
      info.textContent = error.message
    }
  })
}

// 工作台仍保持关闭。只能补回原附件或导出已验证的早期副本。
export async function offerExport(container,scope) {
  if (scope) {
    container.style.overflow='auto'
    void offerMedia(container,scope)
  }
  try {
    const {workspace, checkpoints} = await read(scope?.workspace)
    if (!checkpoints.length) return
    const select = document.createElement('select')
    select.setAttribute('aria-label','可恢复的保存点')
    for (const item of checkpoints) select.add(new Option(describe(item),item.revision))
    const button = document.createElement('button')
    button.className = 'btn'
    button.textContent = '导出备份'
    const status = document.createElement('span')
    button.onclick = async () => {
      try {
        const {state} = await read(workspace,Number(select.value))
        const source = state.states[state.index]
        await exportBackup(window.VE,workspace,source,'VE-恢复-'+select.value)
        status.textContent = '已导出所选保存点的当前系统。'
      } catch (error) {status.textContent = error.message}
    }
    container.append(' ',select,' ',button,' ',status)
  } catch { /* 无可读的工程清单时保留启动错误。 */ }
}
