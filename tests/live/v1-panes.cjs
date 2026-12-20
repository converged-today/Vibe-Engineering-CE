'use strict'
// AC-008 · 由 v1-suite.py 启动独立服务，使用全新发动机示例。
const assert = require('node:assert/strict')
const {existsSync, mkdirSync} = require('node:fs')
const {join} = require('node:path')
const {pathToFileURL} = require('node:url')
const {chromium} = require('../../frontend/node_modules/playwright')

const {V1_URL, VE_PERSONAL_KIT:kit, V1_SHOTS:shots} = process.env
const options = {locale:'zh-CN', viewport:{width:1440,height:900}}
const history = 'caeHistory:DEMO-490', follow = 'cae:modal', cad = 'cad:block'
const errors = []
function controls(page) {
  const q = selector => page.locator(selector)
  const cmd = key => q('[data-ve="'+key+'"]:visible').first().click()
  const tab = key => q('.ve-tab[data-key="'+key+'"]')
  const pane = key => q('[data-pane="'+key+'"]')
  const open = async id => {
    await page.keyboard.press('Control+k')
    await cmd('goto:'+id)
  }
  const choose = async key => {
    await cmd('tab:flow:')
    if (!await q('.fl-vt-card[data-key="'+key+'"]').count()) {
      await q('[data-fl=vtExpand][data-fi=block]').click()
    }
    await q('.fl-vt-card[data-key="'+key+'"]').click()
    await page.waitForFunction(k=>VE.vt.part('block').view===k && VE.s.rev===k,key)
  }
  const split = async key => { await cmd('split'); await cmd('left:'+key) }
  const state = () => page.evaluate(()=>[
    VE.s.active, VE.s.split, VE.s.rev, VE.vt.part('block').view, VE.node('modal').value,
  ])
  return {q,cmd,tab,pane,open,choose,split,state}
}

async function comparePanes(page, reference=false) {
  const {q,cmd,choose,open,split,tab,pane} = controls(page)
  await q('[data-fl=plus]').click()
  const camera = await page.evaluate(()=>VE.s.graph.cam)
  assert.ok(camera?.k>0)
  await choose('V8-T2')
  await open('modal')
  await cmd('vtPin:'+follow)
  const pin = await page.evaluate(()=>VE.s.active)
  assert.match(pin,/^vtPin:/)
  assert.match(await tab(pin).innerText(),/固定.*T2/)
  await choose('V8-T1')
  await open('modal')
  await split(pin)
  assert.match(await pane(pin).locator('.vt-top').innerText(),/T2.*并排只读/)
  assert.match(await pane(follow).locator('.vt-key').innerText(),/T1/)
  await page.mouse.move(0,0)
  await page.evaluate(()=>document.fonts.ready)
  const image = await q('.ve-panes').screenshot({
    animations:'disabled', path:shots?join(shots,reference?'panes-reference.png':'panes.png'):undefined,
  })
  return {pin,camera,image}
}

async function check(page,browser) {
  page.setDefaultTimeout(12000)
  page.on('pageerror',e=>errors.push(e.message))
  const {q,cmd,tab,pane,open,choose,split,state} = controls(page)
  const flush = async () => assert.equal(await page.evaluate(()=>VE.session.flush()),true)
  const note = q('.ce-shell [data-f=notes]')
  const zoom = q('.ce-shell [data-zoom27]')
  const order = () => q('.ve-view').evaluateAll(els=>els.map(el=>el.dataset.pane))
  const flow = tab('flow:')
  await page.goto(V1_URL)
  await flow.waitFor()
  assert.equal(await q('.ve-tab').count(),1,'请使用全新临时工作区')
  assert.equal(await flow.locator('.ve-close').count(),0)
  await page.evaluate(()=>VE.cmd('remove:flow:'))
  assert.equal(await flow.count(),1)

  const {pin,camera,image} = await comparePanes(page)
  if (kit && existsSync(join(kit,'01-交互原型.html'))) {
    const ref = await browser.newPage({...options,offline:true})
    await ref.goto(pathToFileURL(join(kit,'01-交互原型.html')).href)
    const original = await comparePanes(ref,true)
    await ref.close()
    assert.ok(image.equals(original.image),'分屏工作区与同视口 V1 原型截图不符')
    console.log('AC-008 · 1440 × 900 分屏工作区与原型截图一致')
  }
  assert.deepEqual(await state(),[follow,pin,'V8-T1','V8-T1',''])
  await q('.s-bar [data-s=panel]').click()
  await note.fill('T1 临时备注')
  await pane(pin).getByText('激活编辑').click()
  assert.deepEqual(await state(),[pin,follow,'V8-T2','V8-T1','651.5 Hz'])
  assert.deepEqual(await order(),[pin,follow])
  assert.equal(await q('.ve-pane-label.on + .ve-view').getAttribute('data-pane'),pin)
  assert.equal(await q('.ce-shell').count(),1)
  assert.notEqual(await note.inputValue(),'T1 临时备注')
  await q('.s-bar [data-s=panel]').click()
  await note.fill('T2 临时备注')
  await q('[data-tool=pose]').selectOption('top')
  await q('[data-s=in]').click()
  await cmd('tab:'+follow)
  assert.equal(await note.inputValue(),'T1 临时备注')
  assert.equal(await zoom.innerText(),'100%')
  await cmd('tab:'+pin)
  assert.equal(await note.inputValue(),'T2 临时备注')
  assert.equal(await q('[data-tool=pose]').inputValue(),'top')
  assert.equal(await zoom.innerText(),'120%')
  await cmd('unsplit:'+pin)
  await split('flow:')
  assert.match(await pane('flow:').locator('[data-nd=block] .fl-vt-pick').innerText(),/T1/)
  assert.match(await pane('flow:').locator('[data-nd=modal] .fl-vt-input').innerText(),/T1/)
  assert.deepEqual(await state(),[pin,'flow:','V8-T2','V8-T1','651.5 Hz'])
  await cmd('split')
  await q('.ce-top [data-ce=versions]').click()
  await q('[data-vt-all]').click()
  await cmd(history)
  await q('.ceh [data-ceh=geometry]').first().click()
  assert.match(await q('.ceh article').innerText(),/3\.5 mm/)
  await open('block')
  assert.match(await pane(cad).locator('.vt-key').innerText(),/T1/)
  await choose('V8')
  assert.deepEqual(await page.evaluate(()=>VE.s.graph.cam),camera)
  assert.doesNotMatch(await tab(cad).innerText(),/T1/)
  assert.match(await tab(pin).innerText(),/T2/)
  assert.match(await tab(history).innerText(),/V7.*DEMO-490/)
  await choose('V8-T1')
  assert.match(await tab(cad).innerText(),/T1/)
  await open('modal')
  await open('modal')
  assert.equal(await tab(follow).count(),1)
  assert.equal(await note.inputValue(),'T1 临时备注')
  await split(history)
  await q('.ceh header b').click()
  assert.deepEqual(await order(),[history,follow])
  assert.equal((await state())[0],history)
  assert.match(await q('.ceh article').innerText(),/3\.5 mm/)
  assert.match(await q('.ceh-banner').innerText(),/609 Hz/)
  assert.equal(await pane(history).locator('textarea,[data-s=apply],[data-s=submit]').count(),0)
  await page.keyboard.press('Control+s')
  assert.match(await q('#toast').innerText(),/历史只读/)
  await q('.ce-shell .ce-top>b').click()
  await cmd('agent')
  await cmd('allow')
  await q('#vallow').click()
  await q('.ceh header b').click()
  assert.match(await q('#veagent').innerText(),/V7.*DEMO-490/)
  await cmd('remove:'+history)
  assert.deepEqual(await state(),[follow,null,'V8-T1','V8-T1',''])
  assert.equal(await q('[data-ve=allow]').innerText(),'只读')
  assert.equal(await note.inputValue(),'T1 临时备注')
  await cmd('remove:'+follow)
  await cmd('close')
  assert.equal(await note.inputValue(),'T1 临时备注')
  await cmd('remove:'+follow)
  await q('[data-keep]').click()
  await open('modal')
  assert.equal(await note.inputValue(),'T1 临时备注')
  await cmd('remove:'+follow)
  await q('[data-discard]').click()
  await choose('V8-T2')
  await open('modal')
  assert.equal((await state())[0],pin,'同一可写目标优先激活已有固定页')
  assert.equal(await note.inputValue(),'T2 临时备注')
  await choose('V8-T1')
  await open('modal')
  assert.notEqual(await note.inputValue(),'T1 临时备注')
  await split(pin)
  await cmd('tab:'+pin)
  const keys = await page.evaluate(()=>VE.s.tabs.map(t=>t.key))
  await flush()
  await page.reload()
  await pane(pin).waitFor()
  assert.deepEqual(await page.evaluate(()=>VE.s.tabs.map(t=>t.key)),keys)
  assert.deepEqual(await order(),[pin,follow])
  assert.deepEqual(await state(),[pin,follow,'V8-T2','V8-T1','651.5 Hz'])
  assert.equal(await zoom.innerText(),'120%')
  assert.notEqual(await note.inputValue(),'T2 临时备注','未应用的 CAE 表单仅保留在当前会话')
  await cmd('vtPin:'+pin)
  assert.deepEqual(await state(),[follow,null,'V8-T1','V8-T1',''])
  assert.equal(await tab(follow).count(),1)
  assert.equal(await tab(pin).count(),0)
  console.log('AC-008 PASS · 常驻、复用、跟随、固定、历史、分屏焦点、关闭与恢复',keys)

  await cmd('tab:'+cad)
  if (await page.evaluate(()=>VE.session.hasKit)) {
    const ready = async () => {
      await page.waitForFunction(()=>document.querySelector('.vr-editor')?.style.visibility==='visible' ||
        document.querySelector('[data-again]'),null,{timeout:85000})
      if (await q('[data-again]').count()) throw Error(await q('.vr-load').innerText())
    }
    const rib = () => page.evaluate(()=>getSCRib(document.querySelector('.vr-editor').contentWindow.solidcraft))
    await ready()
    assert.equal(await rib(),5.5)
    await q('[data-mm="6"]').click()
    await cmd('remove:'+cad)
    await tab(cad).waitFor({state:'detached'})
    await flush()
    await page.reload()
    await flow.waitFor()
    await open('block')
    await ready()
    assert.equal(await rib(),6)
    assert.deepEqual(await page.evaluate(()=>[VE.s.rev,VE.s.rib,VE.s.assembly,VE.node('modal').value]),
      ['V8-T1',6,'V8',''])
    console.log('AC-008 PASS · SolidCraft 原生草稿 6 mm 关页并重开，装配仍采用 V8')
  } else {
    await q('[data-again]').waitFor()
    assert.match(await q('.vr-load').innerText(),/未挂载 SolidCraft/)
    console.log('AC-008 · 未挂载 SolidCraft，已验证缺失提示，原生草稿待测')
  }
  assert.deepEqual(await page.evaluate(()=>[VE.s.jobs.length,VE.s.tabs[0].key]),[0,'flow:'])
  assert.deepEqual(errors,[])
}

;(async()=>{
  assert.ok(V1_URL,'使用 v1-suite.py v1-panes 或设置 V1_URL 指向临时工作区')
  if(shots)mkdirSync(shots,{recursive:true})
  const browser = await chromium.launch({args:['--enable-unsafe-swiftshader']})
  try { await check(await browser.newPage(options),browser) }
  finally { await browser.close() }
})().catch(error=>{console.error(error);process.exitCode=1})
