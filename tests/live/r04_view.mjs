// Only inspect the public R04 and R05 test fixtures. No server, solver or project writes.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const require = createRequire(new URL('../../frontend/package.json', import.meta.url))
const { chromium, expect } = require('@playwright/test')
const root = resolve(process.argv[2] ?? '../outputs/Vibe-Engineering-CE/M0-20261219-Rztnykz9i')
const parent = resolve(process.argv[3] ?? '../tmp/ce-r05/view03')
const fixtures = {
  R04: {
    run: 'Rztnykz9i', nodes: 10650, elements: 5258,
    reviewSha: 'b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e',
    datSha: '96899bb4e63c33a7ca6a12d107936153f8f2f90f946458c5e0e678d7a3a50af6',
    vtuSha: '8d96207994a377d838fe377a3e3d75248f8ebd3c9e9f838830f17443269f8c40',
  },
  R05: {
    run: 'Rc5fj00ri', nodes: 10647, elements: 5264,
    reviewSha: 'a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41',
    datSha: '08a53eaea67f6ab34c6c23f21040638f95faff67c507252ee82d4e9e86462fbd',
    vtuSha: 'afbb36e85715f3fe304909337517c8894477c491e2cfd245e6b72d74b75f386d',
  },
}
const sha = data => createHash('sha256').update(data).digest('hex')
const html = join(root, 'modes.html')
const source = pathToFileURL(html).href
const review = join(root, 'review')
const result = JSON.parse(await readFile(join(review, 'result.json'), 'utf8'))
const revision = process.argv[4] ?? result.input.revision
assert.ok(Object.hasOwn(fixtures, revision), '仅支持已登记的 R04 和 R05 回归包')
const fixture = fixtures[revision]
const { reviewSha, datSha, vtuSha } = fixture
assert.equal(result.input.revision, revision)
assert.equal(result.run_id, fixture.run)
assert.equal(result.job_id, 'J20261219-001')
assert.equal(result.ticket_id, 'Q000001-J20261219-001')
assert.equal(result.review_sha256, reviewSha)
assert.equal(result.signoff.review_sha256, reviewSha)
assert.equal(result.signoff.confirmation.reviewer, 'PYTEST-SIMULATION-ONLY (no engineer sign-off)')
const frozen = await readFile(join(review, 'review.json'))
assert.equal(sha(frozen), reviewSha)
assert.deepEqual(JSON.parse(frozen), result.input)
const job = join(review, 'jobs', result.job_id)
const datPath = 'run/' + fixture.run + '/ccx/model.dat'
const dat = await readFile(join(job, datPath))
assert.equal(result.sha256[datPath], datSha)
assert.equal(sha(dat), datSha)
const vtuPath = 'results/' + vtuSha.slice(0, 24) + '.vtu'
assert.equal(result.sha256[vtuPath], vtuSha)
assert.equal(sha(await readFile(join(job, vtuPath))), vtuSha)
// CalculiX 2.24 eigenvalue table, column 4 is cycles/time, not rad/time.
const rows = dat.toString('ascii').split('CYCLES/TIME')[1].trim().split(/\r?\n/).filter(line => line.trim())
const frequencies = rows.slice(1, 7).map(row => row.trim().split(/\s+/))
assert.equal(frequencies.length, 6)
assert.equal(result.fields.length, 6)
const mesh = result.input.mesh
assert.equal(mesh.nodes, fixture.nodes)
assert.equal(mesh.elements, fixture.elements)
const report = { revision, run: result.run_id, reviewSha, htmlSha: sha(await readFile(html)), datSha, vtuSha, modes: [], widths: [] }
await mkdir(parent, { recursive: true })
const output = await mkdtemp(join(parent, revision + '-'))
process.env.TEMP = process.env.TMP = process.env.TMPDIR = output
console.log('回归目录', output)
const browser = await chromium.launch({ headless: true })
try {
  report.chromium = browser.version()
  const page = await browser.newPage({ offline: true, viewport: { width: 1440, height: 960 } })
  page.setDefaultTimeout(5000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('request', request => {
    if (request.url() !== source) errors.push(request.url())
  })
  await page.goto(source)
  const button = name => page.getByRole('button', { name, exact: true })
  const mode = page.getByRole('combobox', { name: '浏览阶次' })
  const canvas = page.locator('canvas')
  const capture = name => page.screenshot({ path: join(output, name + '.png'), fullPage: true })
  // Sample only visible canvas output after the page has repainted.
  const frame = async () => canvas.evaluate(async element => {
    await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))
    const pixels = element.getContext('2d').getImageData(0, 0, element.width, element.height).data
    let count = 0
    for (let i = 3; i < pixels.length; i += 4) if (pixels[i]) count++
    const bytes = await crypto.subtle.digest('SHA-256', pixels)
    return { count, hash: Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('') }
  })
  await expect(page.locator('#stage')).toContainText('模拟复核 · 不作工程放行')
  await expect(page.locator('#identity')).toHaveText([result.job_id, result.ticket_id, result.run_id].join(' / '))
  await expect(page.locator('h1')).toHaveText('前端盖 ' + revision + ' · 八孔安装模态')
  await expect(page.locator('#origin')).toContainText('筋宽 ' + result.input.rib_mm + ' mm · 设计质量 ' +
    (result.input.design_mass_kg * 1000).toFixed(3) + ' g')
  await expect(page.locator('#stats')).toContainText(mesh.elements.toLocaleString('en-US'))
  await expect(page.getByRole('heading', { name: /安装约束\s*8\s*\/\s*8/ })).toBeVisible()
  await expect(page.locator('#pick')).toContainText('1,408 个支承节点')
  await page.locator('summary').click()
  for (const digest of [reviewSha, vtuSha, ...Object.values(result.input.source_sha256)]) {
    await expect(page.getByText(digest, { exact: true })).toBeVisible()
  }
  await expect(mode.locator('option')).toHaveCount(6)
  const images = new Set()
  for (const n of [2, 3, 4, 5, 6, 1]) {
    const field = result.fields.find(f => f.mode === n)
    const [index, , , hz] = frequencies[n - 1]
    assert.equal(Number(index), n)
    assert.equal(Number(field.dat_hz), Number(hz))
    assert.equal(field.covered_nodes, mesh.nodes)
    await mode.selectOption(String(n))
    const selected = (await mode.locator('option:checked').innerText()).replaceAll(',', '')
    const match = /^第\s*(\d+)\s*阶\s*([\d.]+)\s*Hz$/.exec(selected)
    assert.ok(match, selected)
    assert.equal(Number(match[1]), n)
    assert.equal(Number(match[2]), Number(hz))
    await expect(page.locator('#caption')).toHaveText(
      '第 ' + n + ' 阶 · ' + mesh.nodes.toLocaleString('en-US') + ' 节点 · 归一化相对振幅，无量纲')
    const image = await frame()
    assert.ok(image.count > 10000, '空白画布')
    images.add(image.hash)
    report.modes[n - 1] = { mode: n, hz: Number(hz), covered: field.covered_nodes, canvas: image.hash }
  }
  assert.equal(images.size, 6, '六阶画面未全部变化')
  await mode.selectOption('4')
  await button('H04').click()
  await expect(button('H04')).toHaveAttribute('aria-pressed', 'true')
  const hole = mesh.holes.H04
  await expect(page.locator('#pick')).toHaveText(
    'H04 · CAD 面 ' + hole.cad_faces.join('、') + ' · ' + hole.side_count + ' 个单元侧 · ' + hole.node_count + ' 个节点（含中间节点）')
  report.h04 = await page.locator('#pick').innerText()
  const iso = await frame()
  assert.notEqual(iso.hash, report.modes[3].canvas)
  await capture('mode4-h04')
  await button('俯视').click()
  const top = await frame()
  assert.notEqual(top.hash, iso.hash)
  const wire = page.getByRole('checkbox', { name: '单元边' })
  await wire.check()
  assert.notEqual((await frame()).hash, top.hash)
  await capture('top-wire')
  await wire.uncheck()
  assert.equal((await frame()).hash, top.hash)
  await button('轴测').click()
  assert.equal((await frame()).hash, iso.hash)
  await canvas.hover()
  await page.mouse.wheel(0, -120)
  await expect.poll(async () => (await frame()).count).toBeGreaterThan(iso.count)
  report.zoomPixels = [iso.count, (await frame()).count]
  await page.mouse.wheel(0, 120)
  await expect.poll(async () => (await frame()).count).toBeCloseTo(iso.count, -2)
  await button('轴测').click()
  for (const width of [390, 360, 320]) {
    await page.setViewportSize({ width, height: 844 })
    await frame()
    const overflow = await page.evaluate(() => [...document.querySelectorAll('*')]
      .filter(node => node.clientWidth && node.scrollWidth > node.clientWidth + 1)
      .map(node => node.id || node.tagName))
    assert.deepEqual(overflow, [], '横向溢出，宽度 ' + width)
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width)
    report.widths.push(width)
    if (width === 320) await capture('mobile-320')
  }
  assert.deepEqual(errors, [])
  assert.equal(sha(await readFile(html)), report.htmlSha)
  await writeFile(join(output, 'report.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx' })
  console.log('通过', report)
} finally {
  await browser.close()
}
