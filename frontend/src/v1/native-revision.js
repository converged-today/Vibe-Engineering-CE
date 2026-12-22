import {putBytes,putCAD} from './portable.js'
import {checkIndex,drive,loadKernel,preview,readSource,requireSource,savedFiles,verify} from './native-revision-model.js'
import './native-revision.css'

export function openNativeRevision(view,useStep) {
  const {ico}=view
  view.modal('原生端盖 · 参数换版',`
    <section class="ve-ca" data-native-revision tabindex="-1">
      <header class="ve-ca-tools vr-tools">
        <b>SolidCraft</b><span class="vr-sep"></span><span>A 前端盖</span>
        <div class="ve-row vr-history" aria-label="历史记录">${ico('history')}历史记录
          <button class="btn" data-rev="R04">R04</button><button class="btn" data-rev="R05">R05</button>
        </div>
        <div class="ve-fill"></div>
        <span class="ve-sub" title="ribThickness">加强筋</span>
        <div class="vr-presets"><button data-mm="4">4 mm</button><button data-mm="5">5 mm</button></div>
        <button class="btn primary" data-save-design>${ico('save')}保存设计</button>
      </header>
      <div class="vr-stage">
        <div class="vr-orbit">
          <iframe inert tabindex="-1" title="SolidCraft · 端盖预览"></iframe>
          <div class="vr-gestures" role="img" aria-label="端盖三维模型，拖动旋转，滚轮缩放"></div>
          <div class="vr-orbit-tools">${[['isometric','等轴测'],['front','正视'],['top','俯视'],['right','右视'],['fit','适应']].map(([k,t])=>`<button class="btn" data-dir="${k}">${t}</button>`).join('')}</div>
          <span class="vr-caption">原生模型预览 · 拖动旋转 / 滚轮缩放</span>
        </div>
        <div class="vr-load"><div class="vr-pulse"></div><b data-loading>正在打开 SolidCraft</b>
          <p></p>
          <button class="btn" data-retry hidden>重试</button>
        </div>
      </div>
      <div data-native-facts></div>
      <div class="ve-act">
        <span role="status" data-native-status></span><div class="ve-fill"></div>
        <button class="btn" data-doc>${ico('download')}原生文档</button>
        <button class="btn" data-step>${ico('download')}导出 STEP</button>
        <button class="btn primary" data-use-step>${ico('file-input')}使用此 STEP</button>
      </div>
    </section>`,body=>bind(body,view,useStep),1300)
}

function bind(body,view,useStep) {
  const {s:owner,session}=view, {workspace}=session
  const $=selector=>body.querySelector(selector)
  const root=$('[data-native-revision]'),frame=$('iframe'),status=$('[data-native-status]')
  const facts=$('[data-native-facts]'),load=$('.vr-load'),retry=$('[data-retry]')
  const save=$('[data-save-design]'),use=$('[data-use-step]'),doc=$('[data-doc]'),step=$('[data-step]')
  const four=$('[data-mm="4"]'),five=$('[data-mm="5"]')
  let current=owner.nativeCover, api, ready, busy=false, failed=false
  const cover=()=>current===undefined?{records:[],draft:null}:current
  const active=()=>root.isConnected && owner===view.s && current===owner.nativeCover && session===view.session
  const camera=bindCamera(root,()=>ready && active()?api:null,view)
  function guard() {
    if (!active()) throw Error('工作区或设计已切换，请重新打开。')
    checkIndex(cover())
  }
  const record=rev=>cover().records.find(r=>r.metadata.rev===rev)
  let rev='R04'
  function controls() {
    const rows=Array.isArray(current?.records)?current.records:[]
    const stored=!!ready && !!rows.find(r=>r?.metadata?.rev===rev)
    root.setAttribute('aria-busy',String(busy))
    for (const b of root.querySelectorAll('[data-rev]')) {
      b.hidden=!rows.some(r=>r?.metadata?.rev===b.dataset.rev)
      b.disabled=busy || (stored && b.dataset.rev===rev)
      b.classList.toggle('ve-on',stored && b.dataset.rev===rev)
    }
    $('.vr-history').hidden=!rows.length
    four.disabled=busy || (rev==='R04' && !failed)
    five.disabled=busy || !rows.length || (rev==='R05' && !failed)
    five.title=rows.length?'':'请先保存 4 mm 的 R04 基准设计'
    for (const b of [four,five]) {
      const on=rev==='R0'+b.dataset.mm
      b.classList.toggle('ve-on',on)
      b.setAttribute('aria-pressed',String(on))
    }
    save.disabled=busy || !ready || stored
    for (const b of [doc,step,use]) b.disabled=busy || !stored
    retry.hidden=!failed
    $('.vr-pulse').hidden=failed
    $('.vr-load p').hidden=!failed && !!api
    load.hidden=!!ready
    $('.vr-orbit').style.visibility=ready?'visible':'hidden'
    status.classList.toggle('ve-red',failed)
  }

  async function persist(next) {
    guard()
    checkIndex(next)
    const previous=current
    current=owner.nativeCover=next
    try {
      if (!await session.flush()) throw Error('保存未确认，请检查工作区并重试。')
    } catch (error) {
      if (owner.nativeCover===next) {
        if (previous===undefined) delete owner.nativeCover
        else owner.nativeCover=previous
        current=previous
        view.save()
      }
      throw error
    }
  }

  function show(result) {
    ready=result
    const {rib,size_mm,volume_mm3}=result.metadata
    const saved=record(rev)
    const delta=rib===5?' · 增加 '+(volume_mm3-record('R04').metadata.volume_mm3).toFixed(3)+' mm³':''
    facts.textContent='单一闭合实体 · 13 个特征 · '+size_mm.join(' × ')+' mm　原生 '+volume_mm3.toFixed(6)+
      ' mm³　STEP '+result.stepVolume.toFixed(6)+' mm³'+delta
    status.textContent=rev+' · '+rib+' mm · '+(saved?'已保存 · 只读':rib===4?'先保存基准设计，再改为 5 mm':'草稿已保存 · 待保存设计')
    if (saved && cover().draft) status.textContent+='　5 mm 草稿已保留'
  }

  async function run(message,action) {
    if (busy) return
    busy=true
    root.focus({preventScroll:true})
    ready=null
    failed=false
    status.textContent=message
    $('[data-loading]').textContent=message
    $('.vr-load p').textContent='首次启动需要解压本地建模内核和字体'
    facts.textContent=''
    controls()
    try {
      guard()
      await action()
    } catch (e) {
      if (!root.isConnected) return
      ready=null
      failed=true
      $('[data-loading]').textContent=rev+' 未通过核对'
      $('.vr-load p').textContent='未更改设计记录。请检查下方提示，修复后重试。'
      status.textContent=e.message || String(e)
      if (current?.draft?.expression===drive.expression) facts.textContent='已保留草稿 · ribThickness = '+drive.expression
    } finally {
      busy=false
      if (root.isConnected) controls()
    }
  }

  async function select(target) {
    if (busy) return
    rev=target
    await run(api?'正在重建并核对 '+rev:'正在打开 SolidCraft',async()=>{
      const saved=record(rev)
      if (!saved) requireSource()
      if (!saved && rev==='R05' && !cover().draft) await persist({...cover(),draft:{...drive}})
      guard()
      api??=await loadKernel(view,frame)
      guard()
      let text
      if (saved) {
        // 重开只用该记录的两份受管文件。缺失时拒绝用内置源件补建。
        text=(await savedFiles(workspace,saved)).text
      } else {
        let base=await readSource()
        if (rev==='R05') base=(await savedFiles(workspace,record('R04'))).text
        text=await preview(api,base,rev)
      }
      const result=await verify(api,text,rev)
      await camera(api)
      guard()
      show({...result,text})
    })
  }

  save.onclick=()=>{
    if (!ready || busy) return
    const draft=ready
    run('正在保存并重开 '+rev,async()=>{
      if (record(rev)) throw Error('当前设计已保存。')
      await readSource()
      guard()
      const native=await putCAD(workspace,draft.text)
      guard()
      const step=await putBytes(workspace,draft.step)
      guard()
      const row={native,step,metadata:draft.metadata,time:view.date()}
      const next={records:[...cover().records,row],draft:null}
      checkIndex(next)
      const {text}=await savedFiles(workspace,row)
      const result=await verify(api,text,rev)
      await camera(api)
      if (rev==='R05') await savedFiles(workspace,record('R04'))
      await readSource()
      await persist(next)
      guard()
      show({...result,text})
    })
  }
  for (const button of [use,doc,step]) button.onclick=()=>{
    if (!ready || busy) return
    const selected=ready
    run('正在读取 '+rev,async()=>{
      const {text,step:bytes}=await savedFiles(workspace,record(rev))
      guard()
      const name='A-'+rev
      if (button===use) {
        view.close()
        try {await useStep(new File([bytes],name+'.step',{type:'model/step'}),structuredClone(selected.metadata))}
        catch (error) {view.toast(error.message)}
        return
      }
      if (button===doc) view.download(text,name+'.native.json')
      else view.download(bytes,name+'.step','model/step')
      show(selected)
    })
  }
  for (const button of root.querySelectorAll('[data-rev]')) button.onclick=()=>select(button.dataset.rev)
  four.onclick=()=>select('R04')
  five.onclick=()=>select('R05')
  retry.onclick=()=>select(rev)
  body.onkeydown=e=>{
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==='s') {
      e.preventDefault()
      if (!busy && current?.draft) session.flush().then(ok=>{if (ok && active()) view.toast('工作草稿已保存，未生成设计记录')})
    }
  }
  select(current?.draft || current?.records?.length===2?'R05':'R04')
}

// 使用 V1 历史查看器的相机操作。原生工具在只读窗口隐藏，只有顶部快捷值能写入副本。
function bindCamera(root,editor,view) {
  const drag=root.querySelector('.vr-gestures')
  let point,camera,base,scheduled=false,running=false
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
      if (!api || !camera) return
      if (running) return move(0,0)
      running=true
      const {yaw,pitch,distance,target}=camera
      try {await api.request('ui.camera',{yaw,pitch,distance,target})}
      catch (error) {if (editor()) view.toast(error.message)}
      finally {running=false}
    })
  }
  function aim(direction) {
    const api=editor()
    if (api) orient(api,direction).catch(error=>{if (editor()) view.toast(error.message)})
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
