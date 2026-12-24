import {getCAD,putBytes,putCAD} from './portable.js'
import {loadKernel} from './native-revision-model.js'
import {checkRecord,exchange,makeEdit,metadata,parseSource,readFiles,replay} from './parametric-model.js'
import './parametric.css'

export async function openParametric(view,onStep,bracket) {
  const {ico}=view
  view.modal('打开原生模型',`
    <section class="ve-ca" data-parametric-editor tabindex="-1">
      <header class="ve-ca-tools vr-tools">
        <b>SolidCraft</b><span class="vr-sep"></span>
        <input data-param-file type="file" accept=".json" hidden>
        <button class="btn" data-param-open>${ico('folder-open')}打开 JSON</button>
        <select aria-label="原生模型" data-param-model></select>
        <div class="vr-history ve-row" aria-label="历史记录">${ico('history')}历史记录 <span data-param-revisions></span></div>
        <div class="ve-fill"></div>
        <button class="btn" data-param-return>返回工作区</button>
        <button class="btn primary" data-save-design>${ico('save')}保存设计</button>
      </header>
      <div class="vr-body">
        <aside>
          <h3>参数</h3>
          <label class="ve-field">名称<select data-param-name></select></label>
          <div class="ve-sub" data-param-info></div>
          <label class="ve-field"><span data-param-unit>试改值</span><input data-param-value type="text" inputmode="decimal" autocomplete="off"></label>
          <div class="ve-row"><button class="btn primary" data-param-apply>试改</button>
            <button class="btn" data-param-undo>撤销</button><button class="btn" data-param-redo>重做</button>
          </div>
          <h3>编辑历史</h3>
          <div data-param-edits></div>
          <button class="btn" data-param-replay>${ico('refresh-cw')}重放历史</button>
        </aside>
        <div class="vr-stage">
          <div class="vr-orbit">
            <iframe inert tabindex="-1" title="SolidCraft · 原生模型预览"></iframe>
            <div class="vr-gestures" role="img" aria-label="原生模型，拖动旋转，滚轮缩放"></div>
            <div class="vr-orbit-tools">${[['isometric','等轴测'],['front','正视'],['top','俯视'],['right','右视'],['fit','适应']].map(([k,t])=>`<button class="btn" data-dir="${k}">${t}</button>`).join('')}</div>
            <span class="vr-caption">原生模型预览 · 拖动旋转 / 滚轮缩放</span>
          </div>
          <div class="vr-load"><div class="vr-pulse"></div><b data-param-loading></b><p></p><button class="btn" data-retry>重试</button></div>
        </div>
      </div>
      <div data-param-facts></div>
      <div class="ve-act">
        <span role="status" data-param-status></span><div class="ve-fill"></div>
        <button class="btn" data-doc>${ico('download')}原生文档</button>
        <button class="btn" data-step>${ico('download')}导出 STEP</button>
        <button class="btn primary" data-use-step>${ico('file-input')}使用此 STEP</button>
      </div>
    </section>`,body=>bind(body,view,onStep,bracket),1300)
}

function bind(body,view,onStep,bracket) {
  const {s:owner,session}=view,{workspace}=session
  const $=selector=>body.querySelector(selector)
  const root=$('[data-parametric-editor]'),file=$('[data-param-file]'),picker=$('[data-param-model]')
  const name=$('[data-param-name]'),value=$('[data-param-value]'),status=$('[data-param-status]')
  const apply=$('[data-param-apply]'),undo=$('[data-param-undo]'),redo=$('[data-param-redo]')
  const save=$('[data-save-design]'),back=$('[data-param-return]'),retry=$('[data-retry]')
  const use=$('[data-use-step]'),doc=$('[data-doc]'),step=$('[data-step]'),facts=$('[data-param-facts]')
  let current=owner.parametric,api,busy=false,preview,saved,failed,historyIndex=-1
  const models=()=>current?.models??[]
  const active=()=>models().find(m=>m.source.blob_sha256===current.active)
  const alive=()=>root.isConnected && owner===view.s && current===owner.parametric && session===view.session
  const camera=bindCamera(root,()=>alive() && preview && !busy ? api : null,view)
  const params=()=>preview?.params??failed?.params??[]
  const selected=()=>params().find(p=>p.name===name.value)
  const history=()=>historyIndex>=0
  function guard() {
    if (!alive()) throw Error('设计或工作区已切换，请重新打开。')
  }

  async function persist(next) {
    guard()
    const previous=current
    current=owner.parametric=next
    try {
      if (!await session.flush()) throw Error('本机保存未确认，请检查工作区并重试。')
    } catch (error) {
      if (owner.parametric===next) {
        if (previous===undefined) delete owner.parametric
        else owner.parametric=previous
        current=previous
        view.save()
      }
      throw error
    }
    guard()
  }

  function update(model) {
    return persist({...current,models:models().map(m=>m===active()?model:m)})
  }

  function input() {
    const p=selected(),bad=active()?.draft.edits[failed?.failedIndex]
    const canEdit=p && !p.reason && !history() && (!failed || bad)
    value.disabled=apply.disabled=busy || !canEdit
    value.value=p ? bad?.name===p.name ? bad.expression : String(p.value) : ''
    $('[data-param-info]').textContent=p ? [p.feature,p.input,p.expression,p.reason && p.reason+' · 只读'].filter(Boolean).join(' · ') : ''
    $('[data-param-unit]').textContent=p?.unit?'试改值 · '+p.unit:'试改值'
    apply.textContent=bad?'修复并重放':'试改'
    blockPending()
  }

  // 尚未按「试改」的输入不能冒充已重建的预览或已保存的修订。
  function blockPending() {
    const pending=!!preview && !value.disabled && value.value.trim()!==String(selected().value)
    save.disabled=busy || pending || !preview || !!saved || history()
    for (const b of [doc,step,use]) b.disabled=busy || pending || !preview || !saved
    if (preview) status.textContent=pending?'参数尚未应用，请先试改或按 Esc 取消输入。':
      saved ? saved.metadata.rev+(history()?' · 历史只读':' · 已保存') : '工作草稿 · 重建成功，待保存设计'
  }

  function controls() {
    const model=active(),draft=model?.draft,readonly=history()
    const rows=model?.records??[],edits=readonly?rows[historyIndex]?.metadata.edits:draft?.edits
    root.setAttribute('aria-busy',String(busy))
    $('[data-param-open]').disabled=file.disabled=picker.disabled=busy
    picker.hidden=!models().length
    picker.replaceChildren(...models().map(m=>new Option(m.name+' · '+m.source.blob_sha256.slice(0,8),m.source.blob_sha256,false,m===model)))
    $('.vr-history').hidden=!rows.length
    $('[data-param-revisions]').replaceChildren(...rows.map((row,i)=>{
      const b=document.createElement('button')
      b.dataset.rev=b.textContent=row.metadata.rev
      b.className='btn'+(saved===row?' ve-on':'')
      b.disabled=busy || (historyIndex===i && !!preview)
      b.title=row.time
      b.onclick=()=>run('正在重开 '+row.metadata.rev,()=>load(i))
      return b
    }))
    back.hidden=!readonly
    back.disabled=busy
    undo.disabled=busy || readonly || !draft?.edits.length
    redo.disabled=busy || readonly || !draft?.redo?.length
    $('[data-param-replay]').disabled=busy || !model
    if (busy) for (const b of [doc,step,use,save,name,value,apply]) b.disabled=true
    $('aside').hidden=!model
    $('.vr-load').hidden=!!preview
    $('.vr-orbit').style.visibility=preview?'visible':'hidden'
    $('.vr-pulse').hidden=!busy
    retry.hidden=!failed || !model
    $('[data-param-loading]').textContent=busy ? status.textContent : failed?'未通过核对':'选择 SolidCraft 原生模型'
    $('.vr-load p').textContent=busy?'首次加载需要解压本机内核与字体':failed?'请核对提示，修复、撤销或重新打开文件。':'打开带有驱动参数的 JSON 文件。源件将保留在本机工程中。'
    status.classList.toggle('ve-red',!!failed)
    if (busy) return
    const prev=name.value
    name.replaceChildren(...params().map(p=>new Option(p.name+' · '+p.value+' '+p.unit+(p.reason?' · 只读':''),p.name)))
    name.disabled=!params().length
    const focus=edits?.[failed?.failedIndex]?.name??prev
    name.value=params().find(p=>p.name===focus)?.name??params().find(p=>!p.reason)?.name??params()[0]?.name??''
    input()
    const list=$('[data-param-edits]')
    list.replaceChildren()
    if (!edits?.length) list.textContent='源件 · 未修改'
    for (const [i,e] of (edits??[]).entries()) {
      const line=document.createElement('div')
      line.className='vr-field'
      const paused=i>failed?.failedIndex
      if (i===failed?.failedIndex) line.classList.add('ve-red')
      line.textContent=(i+1)+'　'+e.name+' = '+e.expression+(paused?' · 暂停':i===failed?.failedIndex?' · 失败':'')
      list.append(line)
    }
  }

  async function run(message,action) {
    if (busy || !alive()) return
    busy=true
    root.focus({preventScroll:true})
    preview=saved=failed=undefined
    facts.textContent=''
    status.textContent=message
    controls()
    try {await action()}
    catch (error) {
      if (!root.isConnected) return
      preview=saved=undefined
      failed=error
      status.textContent=error.message || String(error)
      if (error.failedIndex!=null) facts.textContent='草稿已保留 · 后续步骤暂停，未生成设计记录。'
    } finally {
      busy=false
      if (root.isConnected) controls()
    }
  }

  function show(result,row) {
    guard()
    preview=result
    saved=row
    const {bodies,features,size_mm,volume_mm3,stepVolume,baseVolume}=result
    facts.textContent=bodies.length+' 个闭合实体 · '+features+' 个特征 · '+size_mm.map(x=>+x.toFixed(6)).join(' × ')+
      ' mm　体积 '+volume_mm3.toFixed(6)+' mm³　较源件 '+(volume_mm3-baseVolume).toFixed(6)+' mm³'+
      (row?'　STEP '+stepVolume.toFixed(6)+' mm³':'')+'　质量待补'
  }

  async function verify(model,index,result) {
    const row=model.records[index]
    const files=await readFiles(workspace,row)
    guard()
    if (files.text!==result.text) throw Error('保存的原生件与重放结果不一致。')
    const checked={...result,...await exchange(api,{...result,text:files.text})}
    checkRecord(model,index,checked)
    return checked
  }

  async function load(index=-1,imported) {
    historyIndex=index
    const model=imported??active()
    const raw=await getCAD(workspace,model.source.blob_sha256)
    guard()
    api??=await loadKernel(view,$('iframe'))
    guard()
    const edits=history()?model.records[index].metadata.edits:model.draft.edits
    let result=await replay(api,raw,edits,guard)
    if (!history()) index=model.records.findIndex(row=>row.metadata.native_sha256===result.native_sha256)
    if (index>=0) result=await verify(model,index,result)
    await camera(api)
    if (imported) await persist({active:model.source.blob_sha256,models:[...models(),model]})
    show(result,model.records[index])
  }

  async function choose(key) {
    await persist({...current,active:key})
    await load()
  }
  $('[data-param-open]').onclick=()=>file.click()
  async function importSource(bytes,name) {
    parseSource(new TextDecoder('utf-8',{fatal:true}).decode(bytes))
    guard()
    const source=await putBytes(workspace,bytes)
    guard()
    if (models().some(m=>m.source.blob_sha256===source.blob_sha256)) return choose(source.blob_sha256)
    await load(-1,{name,source,records:[],draft:{edits:[],redo:[]}})
  }
  file.onchange=()=>{
    const picked=file.files[0]
    file.value=''
    if (!picked) return
    run('正在打开 SolidCraft',async()=>{
      const bytes=await picked.arrayBuffer()
      const name=picked.name.replace(/(?:\.native)?\.json$/i,'') || 'SolidCraft'
      await importSource(bytes,name)
    })
  }
  picker.onchange=()=>{const key=picker.value;run('正在打开工作草稿',()=>choose(key))}
  name.onchange=input
  value.oninput=blockPending
  back.onclick=()=>run('正在恢复工作草稿',()=>load())
  retry.onclick=$('[data-param-replay]').onclick=()=>run('正在按顺序重放',()=>load(historyIndex))

  function editDraft(edits,redo) {
    run('正在重建工作草稿',async()=>{
      await update({...active(),draft:{edits,redo}})
      await load()
    })
  }
  apply.onclick=()=>{
    if (apply.disabled) return
    const p=selected(),edit=makeEdit(p,value.value)
    if (!failed && ((Number(value.value.trim())===p.value && value.value.trim()) || edit.expression===p.expression)) return input()
    const edits=active().draft.edits.slice()
    edits[failed?.failedIndex??edits.length]=edit
    editDraft(edits,[])
  }
  undo.onclick=()=>{
    const draft=active().draft
    editDraft(draft.edits.slice(0,-1),[draft.edits.at(-1),...draft.redo])
  }
  redo.onclick=()=>{
    const draft=active().draft
    editDraft([...draft.edits,draft.redo[0]],draft.redo.slice(1))
  }
  save.onclick=()=>{
    if (save.disabled) return
    const model=active(),draft=preview
    run('正在保存并核对 STEP',async()=>{
      const {edits}=model.draft,index=model.records.length
      const raw=await getCAD(workspace,model.source.blob_sha256)
      guard()
      const result=await replay(api,raw,edits,guard)
      if (result.text!==draft.text) throw Error('草稿重放与当前预览不一致。')
      const checked={...result,...await exchange(api,result)}
      guard()
      const native=await putCAD(workspace,checked.text),step=await putBytes(workspace,checked.step)
      guard()
      const row={native,step,metadata:metadata(model,checked,edits,index),time:view.date()}
      const next={...model,records:[...model.records,row]}
      const reopened=await verify(next,index,result)
      await camera(api)
      await getCAD(workspace,model.source.blob_sha256)
      await update(next)
      show(reopened,row)
    })
  }
  for (const b of [doc,step,use]) b.onclick=()=>{
    if (b.disabled) return
    const row=saved,result=preview
    run('正在读取设计文件',async()=>{
      const files=await readFiles(workspace,row)
      guard()
      checkRecord(active(),active().records.indexOf(row),result)
      const label=row.metadata.name+'-'+row.metadata.rev
      if (b===use) {
        view.close()
        try {await onStep(new File([files.step],label+'.step',{type:'model/step'}),structuredClone(row.metadata))}
        catch (error) {view.toast(error.message)}
        return
      }
      if (b===doc) view.download(files.text,label+'.native.json')
      else view.download(files.step,label+'.step','model/step')
      show(result,row)
    })
  }
  root.onkeydown=e=>{
    if (e.key==='Escape' && e.target===value && preview && value.value!==String(selected().value)) {
      e.preventDefault()
      e.stopPropagation()
      return input()
    }
    if (e.key==='Enter' && e.target===value) {e.preventDefault();apply.click()}
    if (!(e.ctrlKey || e.metaKey)) return
    const key=e.key.toLowerCase()
    if (key==='s') {
      e.preventDefault()
      if (!busy && !history() && active()) session.flush().then(ok=>{if (ok && alive()) view.toast('草稿已保存，未生成设计记录')})
    } else if (e.target!==value && ['y','z'].includes(key)) {
      e.preventDefault()
      if (key==='y' || e.shiftKey) redo.click()
      else undo.click()
    }
  }
  if (bracket?.edit) run('正在核对原生参数…',async()=>{
    await load()
    const p=preview.params.find(p=>p.name===bracket.edit)
    if(saved?.metadata!==bracket.target || !p || p.reason || p.unit!=='mm' || p.value!==bracket.before)
      throw Error('筋宽已变化或不是可驱动参数，请重新核对。')
  }).then(()=>{
    if (!alive() || !preview || failed || busy) return
    name.value=bracket.edit
    input()
    value.value=String(bracket.after)
    blockPending()
  })
  else if (bracket) run('正在创建四个通孔与两条加强筋…',async()=>{
    const {buildBracket}=await import('./bracket.js')
    guard()
    api=await loadKernel(view,$('iframe'))
    guard()
    const text=await buildBracket(api,bracket,guard)
    await importSource(new TextEncoder().encode(text).buffer,'双筋安装支架')
  })
  else if (current) run('正在打开工作草稿',()=>load())
  else controls()
}

// 和历史预览一样，只向内核发送相机变化。编辑只能来自有序、可恢复的参数操作。
function bindCamera(root,editor,view) {
  const drag=root.querySelector('.vr-gestures')
  let point,camera,base,scheduled=false
  async function orient(api,direction) {
    if (direction!=='fit') await api.execute('view.'+direction)
    await api.execute('view.fit')
    camera=await api.request('ui.camera')
    base=camera.distance
  }
  function move(dx,dy,zoom=1) {
    if (!editor() || !camera) return
    camera.yaw-=dx*.008
    camera.pitch=Math.max(-1.57,Math.min(1.57,camera.pitch+dy*.008))
    camera.distance=Math.max(base/25,Math.min(base*12,camera.distance*zoom))
    if (scheduled) return
    scheduled=true
    requestAnimationFrame(async()=>{
      scheduled=false
      const api=editor()
      if (!api) return
      const {yaw,pitch,distance,target}=camera
      try {await api.request('ui.camera',{yaw,pitch,distance,target})}
      catch (error) {if (editor()) view.toast(error.message)}
    })
  }
  function aim(dir) {
    const api=editor()
    if (api) orient(api,dir).catch(error=>{if (editor()) view.toast(error.message)})
  }
  for (const button of root.querySelectorAll('[data-dir]')) button.onclick=()=>aim(button.dataset.dir)
  drag.onpointerdown=e=>{drag.setPointerCapture(e.pointerId);point=e}
  drag.onlostpointercapture=()=>{point=null}
  drag.onpointermove=e=>{
    if (point?.pointerId!==e.pointerId) return
    move(e.clientX-point.clientX,e.clientY-point.clientY)
    point=e
  }
  drag.onwheel=e=>{e.preventDefault();move(0,0,Math.exp(e.deltaY*.001))}
  drag.ondblclick=()=>aim('fit')
  return async api=>{
    await api.execute('tab.window.clean',{on:true})
    await orient(api,'isometric')
  }
}
