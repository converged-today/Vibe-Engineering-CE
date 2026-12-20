'use strict'
// Run V1_URL against a disposable workspace with the fresh engine example.
// Alternatively V1_PROTOTYPE_SRC points at 原型源码 for an in-memory UI regression.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {chromium} = require(process.env.PLAYWRIGHT_PATH || '../../frontend/node_modules/playwright')

async function fixture(page, dir) {
  const read = (root, name) => fs.readFileSync(path.join(root, name), 'utf8')
  const src = path.resolve(__dirname, '../../frontend/src/v1')
  const css = 'base directory flow cae library revisions trial_ui'.split(' ')
  const scripts = 'assets icons parts shell catalog directory work records jobs agent library cae flow revisions sc_sample native sc_view viewer trials trial_ui trial_panels trial_workspace'.split(' ')
  const html = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>' +
    css.map(k => read(dir, k+'.css')).join('\n') +
    '</style><body><div id="shell"></div><div id="jlayer"></div><dialog id="vedlg"></dialog><div id="toast"></div>' +
    scripts.map(k => '<script>'+read(k.startsWith('trial') ? src : dir, k+'.js').replaceAll('</script>', '<\\/script>')+'</script>').join('\n') +
    '<script>VE.start()</script></body></html>'
  await page.route('http://v1.test/**', r => r.fulfill({contentType:'text/html', body:html}))
  return 'http://v1.test/'
}

async function test(page) {
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.setDefaultTimeout(10000)
  // Drive only the prototype's simulated queue, leaving UI and storage clocks alone.
  await page.addInitScript(() => {
    const interval = window.setInterval
    window.setInterval = (fn, ms, ...args) => {
      if (ms !== 930) return interval(fn, ms, ...args)
      window.finishDemoJobs = () => { for (let i=0; i<12; i++) fn() }
      return 0
    }
  })
  const url = process.env.V1_URL || await fixture(page, process.env.V1_PROTOTYPE_SRC)
  const ev = (fn, arg) => page.evaluate(fn, arg)
  const click = selector => page.locator(selector).first().click()
  const command = key => click('[data-ve="'+key+'"]:visible')
  const flow = key => click('[data-fl="'+key+'"]:visible')
  const wait = key => page.waitForFunction(k => window.VE?.vt?.current('block')?.key === k, key)
  const state = () => ev(() => [VE.s.rev, VE.vt.part('block').view, VE.s.rib, VE.node('modal').value,
    VE.node('stress').value, VE.s.assembly, VE.node('engine').rev])
  const flush = async () => assert.ok(await ev(async () => VE.session ? await VE.session.flush() : VE.save()))
  const reopen = async key => { await flush(); await page.reload(); await wait(key) }
  const baseline = ['V8','V8',4,'638 Hz','174 MPa','V8','V3']
  await page.goto(url.split('#')[0]+'#projects')
  await command('sys:ice')
  await wait('V8')
  assert.deepEqual(await state(), baseline)
  assert.equal(await ev(() => VE.vt.list('block').length), 3, 'Use an isolated fresh demo workspace')
  assert.doesNotMatch(await page.locator('#shell').innerText(), /分支管理|优化试验|提案|审批|合入/)
  await flow('vtExpand')
  await click('.fl-vt-card[data-key="V8-T1"]')
  await wait('V8-T1')
  assert.deepEqual(await state(), ['V8-T1','V8-T1',5.5,'','','V8','V3'])
  await flow('vtCompare')
  const matrix = page.locator('.vt-matrix')
  assert.doesNotMatch(await matrix.innerText(), /665 Hz|163 MPa/)
  await matrix.locator('select[aria-label="V8 · T1 历史设计"]').selectOption({index:1})
  assert.match(await matrix.innerText(), /665 Hz[\s\S]*163 MPa/)
  await command('close')
  await ev(() => VE.vt.select('block','V8-T2'))
  await ev(() => VE.open('flow'))
  await page.evaluate(() => history.replaceState(null,'',location.pathname+location.search+'#flow'))
  await reopen('V8-T2')
  assert.deepEqual(await state(), ['V8-T2','V8-T2',4.5,'651.5 Hz','','V8','V3'])
  await flow('vtReset')
  await wait('V8')
  assert.deepEqual(await state(), baseline)
  console.log('AC-009 PASS · 选择、比较、重开与恢复采用版')

  const saved = await ev(() => {
    const t=VE.vt
    t.ensureTrial('block')
    VE.s.rib=5
    t.changed('block')
    const first=t.checkpoint('block',{note:'第一版'})
    if (!first || t.checkpoint('block').id!==first.id) throw Error('重复保存产生新记录')
    VE.run('modal')
    window.finishDemoJobs()
    const used=VE.node('modal').vtRun
    VE.run('modal')
    window.finishDemoJobs()
    const candidate=VE.s.jobs[0].run
    VE.s.rib=5.5
    t.changed('block')
    const second=t.checkpoint('block')
    VE.run('stress')
    VE.s.rib=6
    t.changed('block')
    const draft=t.current('block').snap
    window.finishDemoJobs()
    VE.jobsShown=false
    VE.render()
    return {first:first.id,second:second.id,draft,used,candidate,
      stale:t.jobMatches({node:'modal',rev:'V8-T3'}),hits:t.results('block').filter(x=>x.value)}
  })
  assert.ok(saved.used && saved.candidate && saved.used!==saved.candidate)
  assert.deepEqual(await ev(({first,second,used,candidate}) => [
    VE.vt.selected('block',first,'modal')?.id, VE.historyRecord(candidate).accepted,
    VE.vt.selected('block',second,'stress')?.vtSnap, VE.vt.runMatches(VE.historyRecord(used))
  ],saved), [saved.used,false,saved.second,false])
  assert.equal(saved.stale,false)
  assert.deepEqual(saved.hits,[])
  await flow('vtReset')
  await wait('V8')
  await ev(() => VE.vt.select('block','V8-T3'))
  await reopen('V8-T3')
  const draft = await state()
  assert.deepEqual(draft,['V8-T3','V8-T3',6,'','','V8','V3'])
  assert.equal(await ev(() => VE.vt.current('block').snap),saved.draft)
  await flow('vtHistory')
  await click('[data-snap="'+saved.first+'"]')
  await page.locator('[data-vt-inspect]').waitFor()
  assert.equal(await ev(() => VE.vt.checkpoint('block',{note:'禁止写入'})),false)
  assert.equal(await ev(id => VE.vt.snapshot('block',id).note,saved.first),'第一版')
  await command('vtResume:block')
  assert.deepEqual(await state(),draft)
  await flow('vtHistory')
  await click('[data-record="'+saved.used+'"]')
  assert.equal(await page.locator('[data-vt-inspect] [data-s=submit],[data-vt-inspect] [data-s=apply]').count(),0)
  await command('vtUpgrade:block:'+saved.first)
  await click('[data-vt=final]')
  await wait('V9')
  assert.deepEqual(await state(),['V9','V9',5,'665 Hz','','V8','V3'])
  assert.deepEqual(await ev(() => VE.s.runs.filter(x=>x.rev==='V9').map(r=>[r.node,r.sourceRun,r.sourceSnap,r.input.vtSnap])),
    [['modal',saved.used,saved.first,saved.first]])
  await ev(() => VE.vt.create('block','V9 的首个方案'))
  await wait('V9-T1')
  assert.deepEqual(await ev(() => ['V8-T1','V8-T3','V9-T1'].map(key=>VE.vt.current('block',key).rib)), [5.5,6,5])
  await flow('vtReset')
  await wait('V8')
  await ev(() => VE.vt.select('block','V9'))
  await ev(() => VE.vt.adopt('block'))
  await click('#adoptconfirm')
  await reopen('V9')
  assert.deepEqual(await state(),['V9','V9',5,'665 Hz','','V9','V4'])
  assert.deepEqual(await ev(() => [VE.node('engmode').rev,VE.s.jobs.length,VE.vt.current('block','V8-T3').snap]), ['V3',3,saved.draft])
  assert.deepEqual(errors,[])
  console.log('AC-017 PASS · 只读历史、选用来源、草稿隔离、独立编号和装配确认',saved)
}

;(async () => {
  assert.ok(process.env.V1_URL || process.env.V1_PROTOTYPE_SRC,'Set V1_URL or V1_PROTOTYPE_SRC')
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || undefined})
  try { await test(await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})) }
  finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode=1 })
