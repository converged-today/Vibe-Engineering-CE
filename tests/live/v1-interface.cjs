'use strict'
// VE_PERSONAL_KIT=<complete kit> V1_SHOTS=<empty external directory> python tests/live/v1-suite.py v1-interface
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {createHash} = require('node:crypto')
const {chromium} = require('../../frontend/node_modules/playwright')
const {V1_URL:url, V1_TEST_WORK:work, VE_PERSONAL_KIT} = process.env
assert.ok(work && new URL(url).hostname==='127.0.0.1', 'Use the isolated v1-suite.py runner')
const kit = fs.realpathSync(VE_PERSONAL_KIT)
const output = process.env.V1_SHOTS && fs.realpathSync(process.env.V1_SHOTS)
if (output) {
  for (const root of [path.resolve(__dirname,'../..'), kit]) {
    const rel = path.relative(root,output)
    assert.ok(rel==='..'||rel.startsWith('..'+path.sep)||path.isAbsolute(rel),'Choose external V1_SHOTS')
  }
}
const digest = bytes => createHash('sha256').update(bytes).digest('hex')
function save(name,bytes) {
  if (output) fs.writeFileSync(path.join(output,'interface-'+name),bytes,{flag:'wx'})
}
const hashes = {
  plugins:'bf31577dce87cb5a87e5801ace668806f786d6cc87ae2b27331975d656c73108',
  drawer:'86b1f43716d14e069cacf70dc3e01f030581b8293f0da7a8f38328e7583b46c0',
  caepair:'654edfa122b4255c1a7c71d1f0812a313685d460eb8100beaf7f7fe2131ab64e',
  solid:'98896b954c9bbe4693a255a49d553105c7132d41e2f4af47ece37d6473a442e8',
  cadpair:'d2d27ebc75f0a4258899e65bc04c6e3346040e155749fc982e286881f0883339',
  table:'bf77b24f6da8ee4183e18e05de189f393f2cf6c26f4113e4d5ed994a8275ae39',
  cover:'48ebb5126d0a28ba0c17d7a69e39bd60191d4095405ecebb2f82fa9688819a1c'
}
function references() {
  for (const name of ['01-交互原型.html','SolidCraft/embed.js','原型源码/capture_vt.cjs','原型源码/test_cae.cjs','原型源码/test_library.cjs']) {
    const entry = fs.statSync(path.join(kit,name))
    assert.ok(entry.isFile() && entry.size>0,name)
  }
  const guide = fs.readFileSync(path.join(kit,'05-界面核对.html'),'utf8')
  const result = {}
  for (const [name,hash] of Object.entries(hashes)) {
    const png = fs.readFileSync(path.join(kit,'原型源码','核对图',name+'.png'))
    assert.equal(digest(png),hash,'Unexpected reference version for '+name)
    result[name] = png.toString('base64')
    assert.ok(guide.includes(result[name]),'Missing in 05-界面核对.html: '+name)
  }
  return result
}
// Only the isolated blank analysis tab receives reference image bytes.
async function compare({baseline, actual, bounds, width, height}) {
  async function pixels(encoded) {
    const png = Uint8Array.from(atob(encoded), c => c.charCodeAt(0))
    const img = await createImageBitmap(new Blob([png], {type:'image/png'}))
    if (img.width !== width || img.height !== height) throw Error('Unexpected screenshot dimensions')
    const ctx = new OffscreenCanvas(width,height).getContext('2d')
    ctx.drawImage(img,0,0)
    img.close()
    return ctx.getImageData(0,0,width,height).data
  }
  const [a,b] = await Promise.all([pixels(baseline), pixels(actual)])
  const metrics = {}
  for (const [key,[x,y,w,h]] of Object.entries({viewport:[0,0,width,height], ...bounds})) {
    let changed = 0, over24 = 0, sum = 0
    for (let j=y; j<y+h; j++) for (let i=x; i<x+w; i++) {
      const k = (j*width+i)*4
      const r = Math.abs(a[k]-b[k]), g = Math.abs(a[k+1]-b[k+1]), bDiff = Math.abs(a[k+2]-b[k+2])
      sum += r+g+bDiff
      if (r+g+bDiff) changed++
      if (Math.max(r,g,bDiff)>24) over24++
    }
    const total = w*h
    const pct = n => +(100*n/total).toFixed(3)
    metrics[key] = {total, changed, changedPct:pct(changed), over24, over24Pct:pct(over24),
      meanAbsoluteRGB:+(sum/(total*3)).toFixed(3)}
  }
  return metrics
}

async function run(browser,refs,report) {
  const small = {width:1450,height:970}
  const page = await browser.newPage({viewport:small, locale:'zh-CN',deviceScaleFactor:1,colorScheme:'light'})
  const analysis = await browser.newPage()
  page.on('pageerror',e=>report.errors.push(e.message))
  page.setDefaultTimeout(16000)
  const fresh = await page.request.get(url+'api/personal/session')
  assert.ok(fresh.ok() && (await fresh.json()).state==null,'Expected empty disposable workspace')
  const q = selector => page.locator(selector).first()
  const click = selector => q(selector).click()
  const to = name => page.goto(url+'#'+name)
  async function take(name, reference=name) {
    await page.mouse.move(2,5)
    await page.evaluate(async()=>{ await document.fonts.ready })
    await page.waitForTimeout(580)
    const caption = () => page.locator('.vr-orbit .vr-caption').allTextContents()
    const before = await caption()
    const image = await page.screenshot()
    const after = await caption()
    save(name+'.png',image)
    const viewport = page.viewportSize()
    const state = await page.evaluate(()=>({
      active:VE.s.active,split:VE.s.split,panes:[...document.querySelectorAll('.ve-view')].map(v=>v.dataset.pane)
    }))
    const metrics = await analysis.evaluate(compare,{
      baseline:refs[reference], actual:image.toString('base64'), bounds:{}, ...viewport
    })
    if (before.length || after.length) state.historyCaption = {before,after}
    report.screens[name] = {viewport,state,reference:hashes[reference],actual:digest(image),...metrics.viewport}
    console.log(name,JSON.stringify(report.screens[name]))
  }
  const reload = async () => {
    assert.equal(await page.evaluate(()=>VE.session.flush()),true)
    await page.reload()
    await page.waitForTimeout(650)
  }
  async function pair(kind,node,key) {
    await page.evaluate(([kind,node,key])=>VE.pairVersion(kind,node,key),[kind,node,key])
    const split = kind+'History:'+key
    await page.waitForFunction(split=>VE.s.split===split && document.querySelectorAll('.ve-view').length===2,split)
    for (const pane of [kind+':'+node,split]) await q('[data-pane="'+pane+'"]').waitFor()
    assert.match(await q('.ve-tab[data-key="'+split+'"]').innerText(),/V7/)
  }
  async function nativeReady(history=false) {
    const ready = await page.waitForFunction(history=>{
      if (document.querySelector('[data-again]')) return {error:true}
      const frame = document.querySelector(history?'.vr-orbit iframe':'.vr-editor')
      if (!frame?.checkVisibility({opacityProperty:true,visibilityProperty:true}) || frame.clientHeight<=200) return false
      if (history && (!frame.inert || frame.style.opacity!=='1')) return false
      const doc = frame.contentDocument
      const canvas = doc.querySelector('#solidcraft_canvas')
      const splash = doc.querySelector('#solidcraft_loading')
      if (splash?.checkVisibility({opacityProperty:true,visibilityProperty:true})) return false
      if (!canvas?.checkVisibility() || canvas.width<300 || canvas.height<200) return false
      return {width:canvas.width,height:canvas.height,splashVisible:false}
    },history,{timeout:85000})
    const state = await ready.jsonValue()
    if (state.error) throw Error(await q('.vr-load').innerText())
    if (history) {
      await q('.vr-orbit-tools').waitFor()
      assert.match(await q('[data-sc-readonly]').innerText(),/只读/)
    } else await q('.vr-tools [data-mm="4"]').waitFor()
    // SolidCraft draws the native toolbar inside its canvas. Check the composited
    // frame because the WebGL drawing buffer may be discarded after each paint.
    const frame = q(history?'.vr-orbit iframe':'.vr-editor')
    for (let i=0;i<30;i++) {
      const painted = await analysis.evaluate(async ({encoded,history})=>{
        const bytes = Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))
        const img = await createImageBitmap(new Blob([bytes],{type:'image/png'}))
        const w = img.width, h = history ? Math.floor(img.height/2) : 80
        const ctx = new OffscreenCanvas(w,h).getContext('2d')
        ctx.drawImage(img,0,history ? -Math.floor(img.height/4) : 0)
        img.close()
        const data = ctx.getImageData(0,0,w,h).data
        const colors = new Set()
        let dark = 0
        for (let j=0;j<data.length;j+=4) {
          colors.add((data[j]<<16)|(data[j+1]<<8)|data[j+2])
          if (Math.max(data[j],data[j+1],data[j+2])<150) dark++
        }
        return {colors:colors.size,darkFraction:dark/(w*h)}
      },{encoded:(await frame.screenshot()).toString('base64'),history})
      // The read-only frame can expose its controls while the light splash is still on screen.
      if (painted.colors>16 && (!history || painted.darkFraction>0.5)) return {...state,painted}
      await page.waitForTimeout(200)
    }
    throw Error(history?'SolidCraft history did not paint':'SolidCraft toolbar did not paint')
  }

  await to('plugins')
  const ccx = '[data-a="pgDetail:ccx"]'
  await q(ccx).waitFor()
  assert.match(await q(ccx).innerText(),/CalculiX/)
  report.plugins = await page.locator('.pg-card').allTextContents()
  assert.match(report.plugins.join(' '),/Gmsh/i)
  report.catalog = await page.evaluate(()=>({
    builtins:document.querySelectorAll('.pg-card:not(.pg-plan)').length,
    plans:document.querySelectorAll('.pg-card.pg-plan').length,
    columns:getComputedStyle(document.querySelector('.pg-grid')).gridTemplateColumns.split(' ').length
  }))
  assert.deepEqual(report.catalog,{builtins:9,plans:13,columns:3})
  await take('plugins')
  await click(ccx)
  await q('dialog[open] .pg-id').waitFor()
  report.drawer = await q('dialog[open]').innerText()
  assert.match(report.drawer,/CalculiX/)
  await take('drawer')
  report.drawerBounds = await q('#vedlg').boundingBox()
  assert.equal(report.drawerBounds.width,458)
  assert.equal(report.drawerBounds.x+report.drawerBounds.width,small.width)
  await click('dialog[open] [data-a="close"]')
  await page.evaluate(()=>VE.cmd('remove:'+VE.s.active))

  await page.setViewportSize({width:1630,height:970})
  await to('flow')
  await reload()
  await to('cae/modal')
  await page.waitForFunction(()=>VE.s.active==='cae:modal')
  await pair('cae','modal','DEMO-490')
  await take('caepair')
  await to('cad/block')
  report.solid = await nativeReady()
  report.rib = await page.evaluate(()=>getSCRib(document.querySelector('.vr-editor').contentWindow.solidcraft))
  assert.equal(report.rib,4)
  await take('solid')
  await pair('cad','block','block@V7')
  report.cadpair = await nativeReady()
  // capture_vt waits for the active editor only. Record whether the history pane
  // was still loading, then verify it actually becomes a read-only 3D view.
  await take('cadpair')
  report.history = await nativeReady(true)
  await take('cadpair-ready','cadpair')

  await to('table')
  await page.waitForFunction(()=>VE.s.graph.m==='table')
  await page.setViewportSize(small)
  await reload()
  for (const id of ['block','grp_first','stress']) await click('[data-ve="fold:'+id+'"]')
  await click('[data-fl="twist"][data-fi="stress"]')
  await q('[data-row="@case/stress/1"]').waitFor()
  await take('table')
  const search = q('.fl-search input')
  await search.fill('螺栓预紧')
  await page.waitForFunction(()=>document.querySelectorAll('[data-row]').length===6)
  report.rows = await page.locator('[data-row]').evaluateAll(rows=>rows.map(r=>r.dataset.row))
  assert.deepEqual(report.rows,['engine','blockGroup','block','grp_first','stress','@case/stress/1'])
  await search.fill('')

  await to('cap')
  await q('.ce-case').waitFor()
  assert.equal(await page.evaluate(()=>VE.s.active),'cae:capModal')
  await take('cover')
  const check = () => page.evaluate(()=>VE.check('capModal'))
  assert.deepEqual(await check(),[])
  const ref = await page.evaluate(()=>{
    const setup = VE.caeTemplate('capModal'), fixed = setup.nodes.find(n=>n.id==='fixed')
    return {uid:fixed.uid,set:setup.sets[0].id,count:fixed.v.faces.length,
      hole:VEView27.list('cap','face').find(f=>f.name.startsWith('H04')).id}
  })
  assert.equal(ref.count,8)
  await click('[data-s="open:'+ref.uid+'"]')
  await click('[data-s="remove:faces:'+ref.hole+'"]')
  await click('[data-s=apply]')
  report.missingSupport = await check()
  assert.match(report.missingSupport.join('/'),/7\/8.*H04/)
  await page.selectOption('[data-set=faces]',ref.set)
  await click('[data-s=apply]')
  assert.deepEqual(await check(),[])
  report.historical = await page.evaluate(()=>VE.s.runs.find(r=>r.id==='CAP-04-8').value)
  assert.equal(report.historical,'512.4 Hz')
  assert.deepEqual(report.errors,[])
}
async function main() {
  const refs = references()
  const browser = await chromium.launch({...(process.env.V1_CHROME==='1'?{channel:'chrome'}:{}),args:['--enable-unsafe-swiftshader']})
  const report = {browser:browser.version(),platform:process.platform,baseline:'personal-v1 / 8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f',
    method:'Full viewport RGB. changed = any channel difference. over24 = max channel difference > 24. No visual pass threshold.',
    screens:{},errors:[],stateChecksPassed:false}
  try {
    await run(browser,refs,report)
    report.stateChecksPassed = true
    console.log('Interface state checks passed. See measured screenshot differences above.')
  } finally {
    await browser.close()
    save('check.json',JSON.stringify(report,null,2))
  }
}
main().catch(e=>{console.error(e);process.exitCode=1})
