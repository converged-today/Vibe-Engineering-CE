// Active, saved systems only. No timers survive teardown or carry authorization.
export function scheduleReviews(V) {
  let timer, reading = false, again = false
  const tick = async () => {
    if (reading) { again = true; return }
    if (document.hidden || !V.session?.projectId || !V.assist?.available() || V.isExample()) return
    reading = true
    try {
      const scope = V.assist.scope()
      await V.session.pendingSave
      if (scope !== V.assist.scope()) return
      const data = await V.assist.request('rsi_tick')
      if (scope === V.assist.scope()) showProgress(data)
    } catch { /* A failed index must not interrupt saving. Opening the panel retries with diagnostics. */ }
    finally {
      reading = false
      if (again) { again = false; afterSave() }
    }
  }
  function afterSave() {
    clearTimeout(timer)
    timer = setTimeout(tick, 1200)
  }
  V.afterScriptSave = afterSave
  const interval = setInterval(tick, 60000)
  document.addEventListener('visibilitychange', afterSave)
  window.addEventListener('pagehide', event => {
    if (event.persisted) return
    clearInterval(interval)
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', afterSave)
    delete V.afterScriptSave
  })
  afterSave()
}

function showProgress(data) {
  const button=document.querySelector('#veagent [data-ve="scriptReviews"]')
  if (!button) return
  const latest=data.latest ?? data.reports?.[0]?.id
  button.textContent='脚本复盘'+(data.pending?' · '+data.pending:latest?' #'+latest:'')
  button.title='脚本复盘 · '+data.pending+' 条待总结'+(latest?' · 最新 #'+latest:'')+
    (data.warnings?.length?' · '+data.warnings[0]:'')
}

const kinds = {reference:'项目引用',script:'目录脚本',snapshot:'手动导入',artifact:'工具读取',consultation:'CLI 咨询'}
const statuses = {indexed:'已盘点',linked:'已关联',completed:'已完成',warning:'需复核',failed:'未完成'}
const date = value => new Date(value).toLocaleString('zh-CN',{hour12:false})

export function addReviewDraft(V,title,excerpt) {
  const input=document.getElementById('vask')
  if(!input) return V.toast('请先打开工程助手')
  const draft=input.value.trim()
  const question=(draft?draft+'\n':'')+'参考'+title+'，请先核对适用条件与本次输入差异，给出可验证的改进建议。\n'
  const room=1600-question.length
  if(room<Math.min(excerpt.length,300)) return V.toast('请先缩短现有提问草稿')
  const shortened=excerpt.length>room
  const text=question+(shortened?excerpt.slice(0,room-1)+'…':excerpt)
  V.close()
  input.value=text
  V.s.chatDraft=text
  input.focus()
  V.toast(shortened?'已截取部分内容带入草稿，尚未发送':'已带入草稿，尚未发送')
}

export function reviewDialog(V, {request, active, remember}) {
  const {esc:E, toast, modal} = V
  const scope = V.assist.scope(), session = V.session
  const current = () => scope === V.assist.scope() && V.session === session && active()
  const target = V.db().systems.find(row=>row[0]===V.db().index)
  const label = target[1]+' / '+target[3]
  const renderFact = row =>
    '<li><div class="rsi-row"><b>'+E(row.tool)+'</b><span>'+E(kinds[row.kind])+'</span>'+
    '<span class="rsi-state '+E(row.status)+'">'+E(statuses[row.status])+'</span></div>'+
    '<div class="rsi-key">'+E(row.key)+'</div><div class="rsi-detail">'+E(row.detail)+'</div>'+
    '<small>'+E(date(row.date))+' · '+(row.previous ? E(row.previous.slice(0,12))+' → ' : '')+E(row.version.slice(0,12))+'</small></li>'

  modal('脚本复盘 · RSI','<section class="rsi" aria-live="polite">正在核对本机脚本和保存记录…</section>',body=>{
    const root = body.querySelector('.rsi')
    const live = () => current() && root.isConnected
    let busy = false
    const run = async (op='rsi', args={}) => {
      if (busy || !live()) return
      busy = true
      root.setAttribute('aria-busy','true')
      try {
        if (!await session.flush() || !live()) throw Error('请先核对工程保存状态。')
        const data = await request(op,args)
        if (!live()) return
        if (op==='rsi_export') {
          const href = URL.createObjectURL(new Blob([data.markdown],{type:'text/markdown;charset=utf-8'}))
          const a = Object.assign(document.createElement('a'),{href,download:'RSI-'+target[3]+'-'+args.report+'.md'})
          a.click()
          setTimeout(()=>URL.revokeObjectURL(href),1000)
        } else {
          draw(data)
          if (op==='rsi_settings') toast('复盘周期已保存')
          if (op==='rsi_import') toast('已核对脚本，相同版本不会重复计入')
        }
      } catch(error) {
        if (!live()) return
        if (!root.querySelector('button')) root.textContent=error.message
        else toast(error.message)
      } finally {
        root.removeAttribute('aria-busy')
        busy = false
      }
    }
    function draw(data) {
      showProgress(data)
      const {reports,events,inbox,settings:s,folder,pending,due}=data
      const selected=reports.find(row=>row.id===data.selected)
      const scripts=folder+(folder.includes('\\')?'\\':'/')+'scripts'
      root.innerHTML =
        '<div class="rsi-row"><b>'+E(label)+'</b><span>仅当前系统</span><button class="btn" id="rsiRefresh">刷新</button></div>'+
        '<div class="rsi-count"><div><strong>'+pending+'</strong> 条待总结<div>'+
        (s.enabled?'满 '+s.batch+' 条或 '+s.days+' 天自动总结'+(due?' · 最迟 '+E(date(due))+' 后首次检查':''):'已暂停自动总结，继续记录变更')+
        '</div></div><button id="rsiNow" class="primary" '+(pending?'':'disabled')+'>立即总结</button></div>'+
        '<details class="rsi-config"><summary>脚本目录与周期设置</summary>'+
        '<p>工作台打开时检查当前系统，切回时补查。将脚本放在以下目录，可自动跟踪版本。</p>'+
        '<div class="rsi-path"><code>'+E(scripts)+'</code><button class="btn" id="rsiCopy">复制目录</button></div>'+
        '<div class="rsi-row"><button class="btn" id="rsiProject">复制 CLI 项目路径</button><span>供 vibe-tools --project 使用</span></div>'+
        '<p>只扫描本层最多 64 个文件，单个不超过 512 KiB。Python 识别工程调用，JS、MJS 和 PowerShell 记录版本。脚本不会被执行。</p>'+
        '<form class="rsi-row" id="rsiConfig"><label><input type="checkbox" name="enabled" '+(s.enabled?'checked':'')+'> 自动总结</label>'+
        '<label>每 <input type="number" name="batch" min="1" max="100" required value="'+s.batch+'"> 条</label>'+
        '<label>或 <input type="number" name="days" min="1" max="90" required value="'+s.days+'"> 天</label>'+
        '<button class="btn" type="submit">保存设置</button></form></details>'+
        '<div class="rsi-row"><button class="btn" id="rsiImport">导入脚本快照</button><input hidden type="file" id="rsiFile" accept=".py,.mjs,.js,.ps1">'+
        '<span>仅在本机解析，保留名称、摘要与版本，不保存源码。</span></div>'+
        (data.warnings?.length?'<p role="alert">'+E(data.warnings[0])+'</p>':'')+
        (inbox.length?'<details '+(!selected?'open':'')+'><summary>待总结记录 · '+pending+'</summary><ul>'+inbox.map(renderFact).join('')+'</ul></details>':'')+
        (selected?'<div class="rsi-row"><b>复盘历史</b><select aria-label="复盘历史" id="rsiHistory">'+
          reports.map(r=>'<option value="'+r.id+'" '+(r.id===selected.id?'selected':'')+'>#'+r.id+' · '+E(date(r.date))+' · '+E(r.reason)+'</option>').join('')+
          '</select></div><p class="rsi-summary">'+E(selected.summary)+'</p>'+
          (selected.highlights?.length?'<h3>本批要点</h3><ol>'+selected.highlights.map(t=>'<li>'+E(t)+'</li>').join('')+'</ol>':'')+
          '<h3>下次检查</h3><ol>'+selected.tips.map(t=>'<li>'+E(t)+'</li>').join('')+'</ol>'+
          '<div class="rsi-row"><button class="btn" id="rsiMemory">整理为工程记忆</button>'+
          '<button class="btn" id="rsiPrompt">带入提问草稿</button><button class="btn" id="rsiExport">导出 Markdown</button></div>'+
          '<details open><summary>来源记录 · '+selected.count+'</summary><ul>'+events.map(renderFact).join('')+'</ul></details>':
          '<p>暂无历史。保存建模、网格和静力结果引用，或导入脚本后即可总结。</p>')+
        '<p class="rsi-foot">项目引用仅说明保存了关联，计算结论以原作业为准。页面最多展示最近 30 份总结、每组最新 100 条来源。复用经验不会沿用执行授权。</p>'
      const get = id=>root.querySelector('#'+id)
      get('rsiRefresh').onclick=()=>run()
      get('rsiNow').onclick=()=>run('rsi_review')
      const copy=async(path,title)=>{
        try { await navigator.clipboard.writeText(path); toast('已复制'+title) }
        catch { toast('请选中目录文本复制') }
      }
      get('rsiCopy').onclick=()=>copy(scripts,'脚本目录')
      get('rsiProject').onclick=()=>copy(folder,'CLI 项目路径')
      get('rsiConfig').onsubmit=e=>{
        e.preventDefault()
        const fields=e.currentTarget.elements
        run('rsi_settings',{enabled:fields.enabled.checked,batch:fields.batch.valueAsNumber,days:fields.days.valueAsNumber})
      }
      get('rsiImport').onclick=()=>get('rsiFile').click()
      get('rsiFile').onchange=async e=>{
        const file=e.target.files[0]
        if(!file) return
        e.target.value=''
        if(file.size>512*1024) return toast('脚本不能超过 512 KiB')
        try {
          const source=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer())
          if(live()) await run('rsi_import',{name:file.name,source})
        } catch { toast('请选择 UTF-8 编码的脚本') }
      }
      if(!selected) return
      get('rsiHistory').onchange=e=>run('rsi_history',{report:Number(e.target.value)})
      get('rsiExport').onclick=()=>run('rsi_export',{report:selected.id})
      const highlights=selected.highlights?.length?selected.highlights:events.slice(0,4).map(x=>x.tool+' · '+x.detail.split('\n')[0])
      const excerpt = [selected.summary,...highlights,...selected.tips].join('\n')
      const title='脚本复盘 #'+selected.id+' · '+label
      get('rsiMemory').onclick=()=>{
        if(live()) remember({
          title:title.slice(0,160),content:excerpt.slice(0,4000),revision:0,
          evidence:(title+' · '+date(selected.date)+'\n'+events.slice(0,8).map(x=>x.key+' · '+x.version.slice(0,12)).join('\n')).slice(0,2000)
        })
      }
      get('rsiPrompt').onclick=()=>{
        if(!live()) return
        addReviewDraft(V,'复盘 #'+selected.id,excerpt)
      }
    }
    run()
  },720)
}
