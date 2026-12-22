'use strict'
// Run with tests/live/v1-suite.py v1-preview-check. Set V1_SHOTS to an existing
// external directory for evidence. Without it the comparison is memory-only.
const assert = require('node:assert/strict')
const {createHash} = require('node:crypto')
const fs = require('node:fs')
const {homedir} = require('node:os')
const path = require('node:path')
const {chromium} = require(process.env.PLAYWRIGHT_PATH || '../../frontend/node_modules/playwright')

const viewport = {width:1630, height:970}
const digest = bytes => createHash('sha256').update(bytes).digest('hex')
const refs = fs.realpathSync(process.env.VE_PREVIEW_DIR ||
  path.join(homedir(), 'code', 'vibe-engineering-docs', 'docs', 'personal-v1', '预览'))
const output = process.env.V1_SHOTS && fs.realpathSync(process.env.V1_SHOTS)
if (output) {
  for (const repo of [path.resolve(__dirname, '../..'), path.resolve(refs, '../../..')]) {
    const relative = path.relative(repo, output)
    assert.ok(relative === '..' || relative.startsWith('..'+path.sep) || path.isAbsolute(relative),
      'V1_SHOTS must be outside CE and the product documentation repository')
  }
}
function save(name, bytes) {
  if (output) fs.writeFileSync(path.join(output, name), bytes, {flag:'wx'})
}

// The references are PNGs, not DOM captures. The sampled visible bounds below
// are approximate [x,y,width,height] in pixels. Report differences, never align
// or rescale the images to compensate for different rendering.
const reference = {
  vtflow:{
    sha256:'6ca6841fcfe4909e0863bcf89e386604a4cffdf525921552edca33f2960d2045',
    bounds:{
      '.ve-nav':[0,0,1630,55], '.ve-side':[0,55,275,882], '.ve-agent':[1294,55,336,882],
      '.fl-vt-rail':[275,109,1019,36], '.fl-vt-dock':[275,145,1019,188],
      '.fl-plot':[275,333,1019,604], '.ve-foot':[0,937,1630,33],
      '.fl-vt-card[data-key="V8"]':[288,155,266,167],
      '.fl-vt-card[data-key="V8-T1"]':[563,155,266,167],
      '.fl-vt-card[data-key="V8-T2"]':[838,155,266,167],
      '[data-nd="block"]':[800,427,113,78]
    }
  },
  vtdrawer:{
    sha256:'6d072b0d784ca8bb9492f4f0aafb765cba23bd511fdbe06e3f1112cb499608a8',
    bounds:{'#vedlg':[1195,0,435,970]}
  },
  vtmatrix:{
    sha256:'5c938ac08f4c5174db7c7f3f9be54ecaaa0618bcdd14f6c34f05bcfdbbce298b',
    bounds:{'#vedlg':[275,141,1080,688], '.vt-matrix':[296,255,1038,490]}
  }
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

async function check(browser) {
  const {V1_URL:url, V1_TEST_WORK:work} = process.env
  assert.ok(work && new URL(url).hostname==='127.0.0.1', 'Use the isolated v1-suite.py runner')
  const page = await browser.newPage({viewport, deviceScaleFactor:1, locale:'zh-CN', colorScheme:'light'})
  const analysis = await browser.newPage()
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.setDefaultTimeout(10000)
  const fresh = await page.request.get(url+'api/personal/session')
  assert.ok(fresh.ok() && (await fresh.json()).state == null, 'Expected an empty disposable workspace')
  const report = {
    baseline:'personal-v1 / 8660ff18ce56a11f8e9ebd0d5feab4fa1e3a838f', viewport,
    browser:browser.version(), platform:process.platform,
    method:'Unscaled sRGB. changed = any RGB difference. over24 = max absolute RGB channel difference > 24. Sampled reference bounds are approximate. No pixel parity threshold.',
    screens:{}
  }
  async function capture(name) {
    const {sha256,bounds} = reference[name]
    const baseline = fs.readFileSync(path.join(refs,name+'.png'))
    assert.equal(digest(baseline),sha256, 'Check upstream revision for '+name)
    await page.mouse.move(0,0)
    await page.evaluate(async () => {
      await document.fonts.ready
      await Promise.all([...document.images].filter(i => i.currentSrc && i.offsetWidth).map(i => i.decode()))
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    })
    const actual = await page.screenshot({animations:'disabled',caret:'hide'})
    save(name+'-ce.png',actual)
    const state = await page.evaluate(bounds => {
      const q = selector => document.querySelector(selector)
      const all = selector => [...document.querySelectorAll(selector)]
      const geometry = {}
      for (const [selector,ref] of Object.entries(bounds)) {
        const rect = q(selector)?.getBoundingClientRect()
        const ce = rect && [rect.x,rect.y,rect.width,rect.height].map(Math.round)
        geometry[selector] = {ref,ce,delta:ce?.map((n,i) => n-ref[i])}
      }
      return {
        geometry, view:VE.vt.current('block').key, revision:VE.s.rev, adopted:VE.s.assembly,
        engine:VE.node('engmode').value, engineRequirement:VE.requirementStatus('engmodeReq'),
        rib:VE.s.rib, modal:VE.node('modal').value, stress:VE.node('stress').value,
        jobs:VE.s.jobs.map(j => j.id), zoom:q('.fl-ratio')?.textContent, nodes:all('[data-nd]').length,
        wireLabels:all('.fl-tag[data-wire]').length, font:getComputedStyle(document.body).fontFamily,
        cards:all('.fl-vt-card').map(c=>({key:c.dataset.key,selected:c.ariaPressed,text:c.innerText})),
        dialog:q('#vedlg[open]')?.innerText,
        chosenHistory:q('.vt-matrix select[aria-label="V8 · T1 历史设计"]')?.selectedOptions[0]?.textContent
      }
    },bounds)
    const metrics = await analysis.evaluate(compare,{
      baseline:baseline.toString('base64'), actual:actual.toString('base64'), bounds, ...viewport
    })
    report.screens[name] = {refSha256:sha256, ceSha256:digest(actual), state, metrics}
    console.log(name, state.view, state.zoom, metrics.viewport, state.geometry)
    return state
  }
  await page.goto(url+'#projects')
  await page.locator('[data-ve="sys:ice"]:visible').first().click()
  await page.waitForFunction(() => window.VE?.vt?.current('block')?.key==='V8')
  await page.locator('.fl-vt-rail [data-fl="vtExpand"][data-fi="block"]').click()
  await page.locator('.fl-vt-card[data-key="V8-T1"]').waitFor()
  const flow = await capture('vtflow')
  assert.deepEqual([flow.engine,flow.engineRequirement],['318 Hz','达标'])
  await page.locator('.fl-vt-card[data-key="V8-T1"]').click()
  await page.waitForFunction(() => VE.vt.current('block').key==='V8-T1' && VE.s.rev==='V8-T1')
  await page.locator('.fl-vt-rail [data-fl="vtHistory"][data-fi="block"]').click()
  await page.locator('#vedlg.vt-drawer[open] .vt-stream').waitFor()
  const drawer = await capture('vtdrawer')
  await page.locator('#vedlg .vt-bottom [data-ve="vtCompare:block"]').click()
  const matrix = page.locator('.vt-matrix')
  const initialMatrix = await matrix.innerText()
  await matrix.locator('select[aria-label="V8 · T1 历史设计"]').selectOption({index:1})
  const history = await capture('vtmatrix')
  report.initialMatrix = initialMatrix
  report.errors = errors
  save('preview-check.json',JSON.stringify(report,null,2)+'\n')
  assert.deepEqual(errors,[])
  assert.deepEqual(flow.cards.map(c=>c.key),['V8','V8-T1','V8-T2'])
  assert.deepEqual(flow.cards.filter(c=>c.selected==='true').map(c=>c.key),['V8'])
  const values = s => [s.view,s.revision,s.rib,s.modal,s.stress,s.adopted]
  assert.deepEqual(values(flow),['V8','V8',4,'638 Hz','174 MPa','V8'])
  for (const state of [drawer,history]) {
    assert.deepEqual(values(state),['V8-T1','V8-T1',5.5,'','','V8'])
    assert.deepEqual(state.jobs,flow.jobs)
    assert.match(state.dialog,/665 Hz[\s\S]*163 MPa/)
  }
  assert.doesNotMatch(initialMatrix,/665 Hz|163 MPa/)
  assert.match(history.dialog,/只读回看/)
  console.log('V/T state sequence verified. Pixel differences are measurements only.',output || 'No files written.')
}

;(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || undefined})
  try { await check(browser) } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode=1 })
