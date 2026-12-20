// M1 AC-012. Use a fresh disposable engine demo workspace for each run.
// $env:V1_URL='http://127.0.0.1:5173/'; node tests/live/v1-flow.cjs
// Or set only V1_PROTOTYPE_SRC to 原型源码 for a fully offline module test.
'use strict'
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(process.env.PLAYWRIGHT_PATH || '../../frontend/node_modules/playwright')

async function offlinePage(page, prototype) {
  const source = path.resolve(__dirname, '../../frontend/src/v1')
  const read = name => fs.readFileSync(path.join(['flow.js', 'directory.js'].includes(name) ? source : prototype, name), 'utf8')
  const css = 'base directory flow cae library revisions trial_ui'.split(' ')
  const scripts = 'assets icons parts shell catalog directory work records jobs agent library cae flow revisions sc_sample native sc_view viewer trials trial_ui trial_panels trial_workspace'.split(' ')
  const body = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>' +
    css.map(name => read(name + '.css')).join('\n') +
    '</style><body><div id="shell"></div><div id="jlayer"></div><dialog id="vedlg"></dialog><div id="toast"></div>' +
    scripts.map(name => '<script>' + read(name + '.js').replaceAll('</script>', '<\\/script>') + '</script>').join('\n') +
    '<script>VE.start()</script></body></html>'
  await page.route('http://v1.test/', route => route.fulfill({ contentType: 'text/html', body }))
  return 'http://v1.test/'
}

async function main() {
  const { V1_URL, V1_PROTOTYPE_SRC } = process.env
  assert.ok(V1_URL || V1_PROTOTYPE_SRC, 'Set V1_URL to a fresh demo workspace or set V1_PROTOTYPE_SRC')
  const browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {})
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, offline: !V1_URL || V1_URL.startsWith('file:') })
    const url = new URL(V1_URL || await offlinePage(page, V1_PROTOTYPE_SRC))
    url.hash = 'flow'
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    page.setDefaultTimeout(8000)
    const q = selector => page.locator(selector)
    const click = selector => q(selector).click()
    const flow = (action, id) => click(`[data-fl="${action}"]${id ? `[data-fi="${id}"]` : ''}`)
    const row = id => `[data-row="${id}"]`
    const rows = (selector = '') => q('[data-row]' + selector).evaluateAll(list => list.map(el => el.dataset.row))
    const search = text => q('.fl-search input').fill(text)
    const choose = (id, key) => click(`${id} [data-ve="vtSwitch:block:${key}"]`)
    const invariants = () => page.evaluate(() => ({
      placements: VE.s.nodes.filter(n => n.type === 'part' && !n.standalone).map(n => [n.id, n.parent, VE.vt.current(n.id).adopted]),
      assembly: VE.s.assembly, mass: VE.vt.adoptedMass('block'), total: VE.node('engine').mass,
      edges: VE.s.edges, groups: VE.s.graph.groups.map(g => [g.id, g.ids]),
      runs: VE.s.runs.map(r => [r.id, r.node, r.caseId, r.rev, r.vtSnap, r.accepted]),
      jobs: VE.s.jobs.map(j => j.id)
    }))
    async function verifyDesign(key, view) {
      const label = key.replace('-', ' · ')
      await page.waitForFunction(k => VE.vt.current('block').key === k, key)
      assert.equal(await q('.ve-tree [data-ve="vtPick:block"]').innerText(), label)
      assert.equal(await q(`.ve-tree [data-ve="vtSwitch:block:${key}"]`).getAttribute('aria-current'), 'true')
      const node = id => view === 'graph' ? `[data-nd="${id}"]` : row(id)
      assert.equal(await q(node('block')).count(), 1)
      assert.equal(await q(node('block') + ' .fl-vt-pick').innerText(), label)
      for (const id of ['modal', 'stress', 'buckling']) {
        assert.equal(await q(node(id) + ' .fl-vt-input').innerText(), label)
        assert.equal(await q(node(id) + ' [data-fl="vtPick"]').count(), 0)
        assert.equal(await q(`[data-dir="${id}"] > .ve-leaf .ve-rev`).innerText(), label)
      }
      const modal = await q(node('modal')).innerText()
      if (key === 'V8-T1') {
        assert.match(modal, /待复算/)
        assert.doesNotMatch(modal, /665|638|651\.5/)
      } else assert.ok(modal.includes(key === 'V8' ? '638 Hz' : '651.5 Hz'), modal)
      assert.deepEqual(await invariants(), before)
    }

    await page.goto(url.href)
    await q('.fl-main').waitFor()
    await flow('graph')
    const before = await invariants()
    assert.equal(before.placements.length, 30)
    assert.equal(before.assembly, 'V8')
    assert.equal(before.mass, 28.4)
    // Synthetic references stay in a copy. Two placements of one definition must remain distinct.
    const refs = await page.evaluate(() => {
      const copy = structuredClone(VE.s)
      const part = copy.nodes.find(n => n.id === 'block')
      copy.nodes.push(part, { ...part, id: 'block-position-2' })
      copy.graph.groups.find(g => g.id === 'first').ids.push('modal')
      const flatten = nodes => nodes.flatMap(n => [n, ...flatten(n.sub)])
      const ids = flatten(VE.structure(copy)).map(n => n.id)
      return ['block', 'block-position-2', 'modal'].map(id => ids.filter(k => k === id).length)
    })
    assert.deepEqual(refs, [1, 1, 1])
    for (const id of ['engine', 'blockGroup', 'block', 'grp_first', 'vt-dir-block', 'vt-choice-block-V8']) {
      const branch = q(`[data-dir="${id}"]`)
      if (await branch.getAttribute('aria-expanded') === 'false') await branch.locator(':scope > .ve-leaf .ve-tog').click()
    }
    await choose('.ve-tree', 'V8-T1')
    await verifyDesign('V8-T1', 'graph')
    await flow('table')
    await verifyDesign('V8-T1', 'table')
    await flow('twist', 'modal')
    await flow('columns')
    for (const col of ['src', 'mass']) await q(`.fl-cols-menu input[value="${col}"]`).check()
    await page.keyboard.press('Escape')
    assert.equal(await q(row('modal') + ' .fl-cell-src').innerText(), '—')
    assert.equal(await q(row('block') + ' .fl-cell-mass').innerText(), '28.775 kg')
    await click(row('block') + ' [data-fl="vtPick"]')
    await choose('#vedlg', 'V8-T2')
    await verifyDesign('V8-T2', 'table')
    assert.match(await q(row('block') + ' .fl-cell-rev').innerText(), /采用 V8/)
    assert.equal(await q(row('modal') + ' .fl-cell-src').innerText(), 'DEMO-2-modal-M6')
    assert.equal(await q(row('@case/modal/0') + ' .fl-cell-value').innerText(), '651.5 Hz')
    await flow('graph')
    await verifyDesign('V8-T2', 'graph')
    await flow('fold', 'first')
    await flow('collapseAll')
    await flow('table')
    await flow('collapseAll')
    await search('螺栓预紧')
    assert.deepEqual(await rows(), ['engine', 'blockGroup', 'block', 'grp_first', 'stress', '@case/stress/1'])
    assert.deepEqual(await rows(':not(.fl-context)'), ['@case/stress/1'])
    await flow('reset')
    assert.deepEqual(await rows(), ['engine'])
    await flow('expandAll')
    const expanded = await rows()
    assert.equal(new Set(expanded).size, expanded.length)
    await flow('flat')
    const flat = await rows()
    assert.deepEqual(flat.sort(), expanded.filter(id => !id.startsWith('grp_')).sort())
    await q('[data-filter="kind"]').selectOption('part')
    const placements = before.placements.map(([id]) => id)
    assert.deepEqual(await rows(), placements)
    const versions = () => q('[data-row] .fl-cell-rev .fl-vt-pick').allInnerTexts()
    const collator = new Intl.Collator('zh-CN', { numeric: true })
    const original = await versions()
    for (const order of [1, -1, 0]) {
      await flow('sort', 'rev')
      assert.deepEqual(await versions(), [...original].sort((a, b) => order * collator.compare(a, b)))
    }
    await flow('tree')
    await q('[data-filter="kind"]').selectOption('analysis')
    await q('[data-filter="filter"]').selectOption('ok')
    for (const text of ['V8-T2', 'V8 · T2', 'v8 t2']) {
      await search(text)
      assert.deepEqual(await rows(':not(.fl-context)'), ['modal'])
    }
    await flow('sort', 'name')
    await click(row('modal') + ' [data-fl="find"]')
    assert.equal(await q('[data-nd="modal"].fl-picked').count(), 1)
    assert.equal(await q('[data-box="first"].fl-closed').count(), 0)
    assert.equal(await q('[data-nd="crank"]').count(), 0)
    await flow('table')
    assert.equal(await q('.fl-search input').inputValue(), 'v8 t2')
    assert.equal(await q('[data-fl="sort"][data-fi="name"]').locator('..').getAttribute('aria-sort'), 'ascending')
    await flow('reset')
    await flow('graph')
    await flow('fold', 'first')
    await flow('collapseAll')
    const closed = await page.evaluate(() => VE.s.graph.branchFold)
    await flow('table')
    await search('裸缸体自由模态')
    await click(row('@case/modal/0') + ' [data-fl="find"]')
    const state = await page.evaluate(() => ({
      selected: VE.s.selected, caseId: VE.s.activeCase.modal, folds: VE.s.graph.branchFold,
      open: VE.s.graph.groups.filter(g => !g.fold).map(g => g.id)
    }))
    assert.deepEqual(state.folds, closed.filter(id => !['engine', 'blockGroup', 'block', 'modal'].includes(id)))
    assert.deepEqual(state.open, ['first'])
    assert.equal(state.selected, 'modal')
    assert.equal(state.caseId, 'bare')
    assert.equal(await q('[data-case="bare"].fl-picked').count(), 1)
    assert.equal(await q('[data-dir="case_modal_bare"] > .ve-on').count(), 1)
    await verifyDesign('V8-T2', 'graph')
    await flow('vtReset')
    await verifyDesign('V8', 'graph')
    assert.ok(await page.evaluate(async () => VE.session ? await VE.session.flush() : VE.save()))
    assert.deepEqual(errors, [])
    console.log('AC-012 PASS', JSON.stringify({ mode: V1_URL ? 'URL' : 'offline', browser: browser.version(), placements, state, adopted: before.assembly, mass: before.mass }))
  } finally {
    await browser.close()
  }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
