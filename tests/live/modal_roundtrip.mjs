// Compare visible workbench frequencies with the two original CalculiX tables.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFile, realpath, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { parseArgs } from 'node:util'

const require = createRequire(new URL('../../frontend/package.json', import.meta.url))
const { chromium } = require('playwright')
const names = ['url', 'r04', 'run04', 'r05', 'run05', 'out']
const { values: args } = parseArgs({
  options: Object.fromEntries(names.map(key => [key, { type: 'string' }])),
})
for (const key of names) assert.ok(args[key], '缺少 --' + key)
assert.match(args.url, /^http:\/\/127\.0\.0\.1:(?:8769|18771)\/?$/,
  '仅允许本机工作台 8769 或临时预览 18771')
const url = new URL(args.url)
const out = resolve(args.out)
const outputDir = await realpath(dirname(out))
const roots = await Promise.all([args.r04, args.r05].map(dir => realpath(dir)))
// Reject an unsafe destination before even an error report can be written.
for (const root of roots) {
  const rel = relative(dirname(root), outputDir)
  assert.ok(isAbsolute(rel) || rel.startsWith('..' + sep) || rel === '..', '输出须与测试包隔离')
}
const sha = bytes => createHash('sha256').update(bytes).digest('hex')

function datTable(bytes) {
  const lines = bytes.toString('ascii').split(/\r?\n/)
  const headings = lines.filter(line => line.replace(/\s/g, '') === 'EIGENVALUEOUTPUT')
  assert.equal(headings.length, 1, '需要唯一的特征值表')
  const start = lines.indexOf(headings[0])
  const header = lines.findIndex((s, i) => i > start && s.includes('CYCLES/TIME'))
  assert.ok(header > start && header < start + 10, '未找到 cycles/time 列')
  const rows = []
  for (const line of lines.slice(header + 1)) {
    if (!line.trim() && rows.length) break
    if (!line.trim()) continue
    const fields = line.trim().split(/\s+/)
    assert.equal(fields.length, 5, '异常 DAT 表行')
    assert.equal(Number(fields[0]), rows.length + 1, 'DAT 阶次缺失或重复')
    const token = fields[3]
    const match = /^(\d+)\.(\d+)[ED]([+-]?\d+)$/i.exec(token)
    assert.ok(match, '无法识别原始频率 ' + token)
    const power = Number(match[3]) - match[2].length
    assert.ok(Math.abs(power) <= 30, '指数超出公开样件范围')
    rows.push({ mode: rows.length + 1, dat_raw: token, dat_hz: Number(token.replace(/D/i, 'E')),
      precision_hz: Number('1e' + power), digits: match[1] + match[2], power })
  }
  assert.equal(rows.length, 6, '需要完整六阶')
  return rows
}

function compareValue(raw, { digits, power }) {
  assert.match(raw, /^\d+(?:\.\d+)?$/, '频率必须为可读的十进制数')
  // Compare decimal integers on a common scale, including the last printed DAT digit.
  const [integer, fraction = ''] = raw.split('.')
  const places = Math.max(-power, fraction.length)
  const unit = 10n ** BigInt(places + power)
  const actual = BigInt(integer + fraction) * 10n ** BigInt(places - fraction.length)
  const delta = actual - BigInt(digits) * unit
  const error = delta < 0n ? -delta : delta
  return { text: raw, hz: Number(raw), error_hz: Number(error + 'e-' + places), ok: error <= unit }
}

async function evidence(revision, root, run) {
  const load = file => readFile(join(root, file))
  const review = await load('review.json')
  const record = JSON.parse(review)
  const { ticket } = JSON.parse(await load('ticket.json'))
  const raw = JSON.parse(await load('raw.json'))
  assert.equal(record.revision, revision)
  assert.match(run, /^R[A-Za-z0-9_-]+$/)
  assert.equal(ticket.run_id, run, revision + ' 运行号与票据不符')
  assert.equal(raw.run_id, run)
  assert.equal(ticket.state, 'completed')
  assert.equal(ticket.idempotency_key, sha(review))
  assert.equal(ticket.job_id, record.target.job_id)
  assert.match(ticket.job_id, /^J\d{8}-\d+$/)
  assert.equal(ticket.fingerprint, record.target.fingerprint)
  const base = join('jobs', ticket.job_id, 'run', run, 'ccx')
  const dat = await load(join(base, 'model.dat'))
  const inp = await load(join(base, 'model.inp'))
  assert.equal(sha(dat), raw.sha256['model.dat'])
  assert.equal(sha(inp), raw.sha256['model.inp'])
  assert.equal(sha(inp), record.source_sha256[revision + '.inp'])
  assert.equal(sha(inp), record.target.submission.files['model.inp'])
  assert.equal(sha(inp), sha(await load(join('source', revision + '.inp'))))
  return {
    revision, run_id: run, job_id: ticket.job_id, review_sha256: sha(review),
    inp: { path: join(root, base, 'model.inp'), sha256: sha(inp) },
    dat: { path: join(root, base, 'model.dat'), sha256: sha(dat) },
    modes: datTable(dat),
  }
}

async function table(page, evidence) {
  const content = page.locator('.mc-content:visible')
  const frequencies = content.locator('table[aria-label="振型配对与频差"]')
  await frequencies.waitFor()
  assert.equal(await content.locator('h3:has-text("固有频率") small').innerText(), 'Hz')
  const headers = await frequencies.locator('th').allInnerTexts()
  const col = headers.indexOf(evidence.revision)
  assert.ok(col === 1 || col === 2)
  const input = content.locator('table:has(th:text-is("运行号")) tbody tr')
    .filter({ has: page.getByText(evidence.revision, { exact: true }) })
  assert.equal(await input.locator('td').nth(1).innerText(), evidence.run_id)
  assert.equal(await input.locator('td[title]').getAttribute('title'), evidence.inp.sha256)
  const values = new Map()
  for (const row of await frequencies.locator('tbody tr').all()) {
    const cells = await row.locator('td').allInnerTexts()
    const sides = cells[0].split('→')
    const modes = (sides[col - 1] ?? sides[0]).match(/\d+/g).map(Number)
    const shown = cells[col].split('/').map(s => s.trim())
    assert.equal(shown.length, modes.length)
    modes.forEach((mode, i) => {
      assert.ok(!values.has(mode), '对比表阶次重复')
      values.set(mode, shown[i])
    })
  }
  assert.equal(values.size, 6)
  return values
}

async function selectedTab(page, name) {
  const tabs = page.locator('.ve-tabs [role="tab"]')
  const active = await page.locator('.ve-tabs [role="tab"][aria-selected="true"]').innerText()
  assert.equal(active.trim(), name)
  const opened = (await tabs.allInnerTexts()).map(text => text.trim())
  assert.equal(new Set(opened).size, opened.length, '工作页标签重复')
  return { active, opened }
}

async function inspect(page, run) {
  await page.locator('.ve-nav [aria-label="版本对比"]:visible').click()
  const values = await table(page, run)
  run.comparison_tab = await selectedTab(page, '版本对比')
  await page.getByRole('button', { name: '查看 ' + run.revision, exact: true }).click()
  const shell = page.locator('.mc-shell:visible')
  const buttons = shell.locator('.mc-freq button')
  await buttons.first().waitFor()
  run.analysis_tab = await selectedTab(page, '安装模态 · ' + run.revision)
  assert.equal(await buttons.count(), 6)
  assert.equal(await shell.locator('.mc-results .mc-flex small').first().innerText(), 'Hz')
  for (const row of run.modes) {
    const button = buttons.nth(row.mode - 1)
    assert.equal(await button.locator('small').innerText(), '第 ' + row.mode + ' 阶')
    await button.click()
    assert.equal(await button.getAttribute('aria-pressed'), 'true')
    const overlay = shell.locator('.mc-overlay')
    const id = (await overlay.locator('span').innerText()).split('·')[0].trim()
    assert.equal(id, run.run_id, '视口运行号错配')
    const overlayValue = /^第\s*(\d+)\s*阶\s*([\d.]+)\s*Hz$/.exec(await overlay.locator('strong').innerText())
    assert.equal(Number(overlayValue?.[1]), row.mode)
    row.run_id = id
    row.button = compareValue(await button.locator('strong').innerText(), row)
    row.overlay = compareValue(overlayValue[2], row)
    row.comparison = compareValue(values.get(row.mode), row)
    row.max_error_hz = Math.max(row.button.error_hz, row.overlay.error_hz, row.comparison.error_hz)
    row.ok = row.button.ok && row.overlay.ok && row.comparison.ok
    delete row.digits
    delete row.power
  }
}

const report = {
  ok: false, url: url.href, node: process.version, playwright: require('playwright/package.json').version,
  scope: '同次 DAT 与工作台显示精度回归，仅供测试，无独立工程参照或工程师签署。',
  runs: [], errors: [],
}
let browser
try {
  report.runs.push(await evidence('R04', roots[0], args.run04), await evidence('R05', roots[1], args.run05))
  browser = await chromium.launch({ headless: true })
  report.chromium = browser.version()
  const page = await browser.newPage({ viewport: { width: 1600, height: 960 }, serviceWorkers: 'block' })
  page.setDefaultTimeout(12000)
  page.on('pageerror', err => report.errors.push(err.message))
  await page.route('**/*', route => {
    const req = route.request()
    if (new URL(req.url()).origin === url.origin && req.method() === 'GET') return route.continue()
    report.errors.push('拦截非本地只读请求 ' + req.url())
    return route.abort()
  })
  await page.goto(url.href)
  report.initial_tab = await selectedTab(page, 'Flow')
  const opened = new Set(report.initial_tab.opened)
  for (const run of report.runs) {
    await inspect(page, run)
    for (const tab of [run.comparison_tab, run.analysis_tab]) {
      opened.add(tab.active)
      assert.deepEqual(tab.opened, [...opened], '工作页标签未按需打开或复用')
    }
  }
  for (const run of report.runs) {
    for (const file of [run.inp, run.dat]) assert.equal(sha(await readFile(file.path)), file.sha256)
  }
  report.ok = !report.errors.length && report.runs.every(run => run.modes.every(row => row.ok))
} catch (error) {
  report.errors.push(error.message)
} finally {
  await browser?.close()
}
await writeFile(out, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' })
console.log(JSON.stringify({ ok: report.ok, out, errors: report.errors }))
if (!report.ok) process.exitCode = 1
