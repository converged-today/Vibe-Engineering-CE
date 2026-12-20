// Read a single public Workbench.html export. No API, server or sibling data files.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { join, resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const require = createRequire(new URL('../../frontend/package.json', import.meta.url))
const { chromium, expect } = require('@playwright/test')
const file = resolve(process.argv[2] ?? '../outputs/Vibe-Engineering-CE/Workbench-R04-R05/Workbench.html')
const parent = resolve(process.argv[3] ?? '../tmp/ce-r05/view03')
const url = pathToFileURL(file).href
const digest = async () => createHash('sha256').update(await readFile(file)).digest('hex')
const htmlSha = await digest()
await mkdir(parent, { recursive: true })
const output = await mkdtemp(join(parent, 'workbench-'))
process.env.TEMP = process.env.TMP = process.env.TMPDIR = output
console.log('回归目录', output)

// Expected values from the two archived CalculiX DAT tables, independent of the HTML.
const runs = [
  {
    revision: 'R04', run: 'Rztnykz9i', nodes: 10650, rib: 4,
    reviewSha: 'b62c51b08ceca5a8a807c636885c21bbf4ea96c78ee2635d51d0fb8a563fd05e',
    vtuSha: '8d96207994a377d838fe377a3e3d75248f8ebd3c9e9f838830f17443269f8c40',
    hz: [5778.733, 10408.07, 10409.34, 16889.87, 16892.49, 19494.90],
  },
  {
    revision: 'R05', run: 'Rc5fj00ri', nodes: 10647, rib: 5,
    reviewSha: 'a4192d47831ce52f4cc537c2518cf8d97ef0329f571c7c8976ecb39d89ac2f41',
    vtuSha: 'afbb36e85715f3fe304909337517c8894477c491e2cfd245e6b72d74b75f386d',
    hz: [5723.87, 10373.79, 10383.07, 16827.91, 16834.20, 19483.16],
  },
]
// 指定新提案时从独立的双运行回读报告获取运行标识。原公开端盖的频率保持独立断言。
if (process.argv[4]) {
  const proof = JSON.parse(await readFile(resolve(process.argv[4]), "utf8"))
  for (const item of runs) {
    const source = proof[item.revision.toLowerCase()]
    assert.equal(source.revision, item.revision)
    assert.equal(source.simulated, true)
    assert.deepEqual(source.frequencies_hz, item.hz)
    assert.equal(source.nodes, item.nodes)
    assert.match(source.review_sha256, /^[a-f0-9]{64}$/)
    assert.match(source.vtu_sha256, /^[a-f0-9]{64}$/)
    Object.assign(item, {run:source.run_id,reviewSha:source.review_sha256,vtuSha:source.vtu_sha256})
  }
}
const browser = await chromium.launch()
try {
  const context = await browser.newContext({
    offline: true, serviceWorkers: 'block', viewport: { width: 1440, height: 880 },
  })
  const requests = [], errors = []
  context.on('request', request => requests.push([request.method(), request.url()]))
  context.on('page', page => {
    page.on('pageerror', error => errors.push(error.message))
    page.on('websocket', socket => errors.push('WebSocket ' + socket.url()))
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
  })
  const page = await context.newPage()
  page.setDefaultTimeout(6000)
  const button = (root, name) => root.getByRole('button', { name, exact: true })
  const tab = name => page.getByRole('tab', { name, exact: true })
  const tabs = page.getByRole('tab')
  const shell = page.locator('.mc-shell:visible')
  const capture = name => page.screenshot({ path: join(output, name + '.png') })
  const readOnly = async () => {
    await expect(page.getByText(/离线快照 · 只读/)).toBeVisible()
    await expect(button(page, '验证')).toHaveCount(0)
    await expect(tab('验证')).toHaveCount(0)
  }
  await page.goto(url)
  assert.equal(await page.evaluate(() => navigator.onLine), false)
  await expect(tabs).toHaveText(['Flow'])
  await expect(tab('Flow')).toHaveAttribute('aria-selected', 'true')
  await readOnly()
  const agent = page.getByRole('complementary', { name: 'Agent 工程助手' })
  for (const run of runs) await expect(agent).toContainText(run.run)
  await expect(agent).toContainText('尚无工程师签署')
  await button(page, '打开工作页').click()
  const menu = page.locator('.ve-menu')
  await expect(menu.getByRole('button')).toHaveText([
    'Flow', '版本对比', '前端盖设计 · R04', '前端盖设计 · R05', '安装模态 · R04', '安装模态 · R05',
  ])
  await capture('menu')
  await page.keyboard.press('Escape')
  await button(page, '项目中心').click()
  const center = page.getByRole('dialog', { name: '项目中心' })
  await expect(center).toBeVisible()
  await expect(center).not.toContainText('合成验证')
  await expect(button(center, '进入合成验证')).toHaveCount(0)
  for (const run of runs) await expect(center).toContainText(run.run)
  await button(center, '返回工程').click()

  for (const [i, item] of runs.entries()) {
    const rev = item.revision
    const analysis = '安装模态 · ' + rev
    await button(page, '打开工作页').click()
    await button(menu, analysis).click()
    await expect(tab(analysis)).toHaveAttribute('aria-selected', 'true')
    await expect(tabs).toHaveCount(2 + i * 2)
    await readOnly()
    await expect(shell).toHaveAttribute('data-view', rev)
    const modes = shell.locator('.mc-freq button')
    await expect(modes).toHaveCount(6)
    await expect(shell).toContainText('模拟复核')
    for (const mode of [2, 3, 5, 6, 1, 4]) {
      await modes.nth(mode - 1).click()
      await expect(shell.locator('.mc-overlay')).toContainText(item.run)
      await expect(shell.locator('.mc-overlay strong')).toHaveText(
        '第 ' + mode + ' 阶 ' + item.hz[mode - 1].toFixed(3) + ' Hz')
      await expect(shell.locator('.mc-results')).toContainText(
        item.run + ' · ' + rev + ' · ' + item.nodes.toLocaleString('en-US') + ' 节点')
      await expect(shell.getByLabel('第 ' + mode + ' 阶归一化振型')).toBeVisible()
    }
    await capture(rev + '-mode4')
    await button(shell, '运行证据').click()
    const details = shell.locator('.mc-record details')
    await details.locator('summary').click()
    for (const hash of [item.reviewSha, item.vtuSha]) await expect(details).toContainText(hash)
    await button(shell, '查看振型').click()
    await button(shell, '打开 CAD').click()
    await expect(tab('前端盖设计 · ' + rev)).toHaveAttribute('aria-selected', 'true')
    await expect(shell).toHaveAttribute('data-view', 'CAD-' + rev)
    await expect(shell.locator('.mc-overlay')).toContainText('加强筋 ' + item.rib + ' mm')
    await button(shell, '进入 CAE').click()
    await expect(tabs).toHaveCount(3 + i * 2)
    await expect(modes.nth(3)).toHaveAttribute('aria-pressed', 'true')
    await button(shell, '返回关系图').click()
    await expect(page.getByRole('treeitem', { selected: true })).toContainText('安装模态 ' + rev)
  }
  await button(page.getByRole('navigation'), '版本对比').click()
  await expect(tabs).toHaveCount(6)
  await expect(shell.getByRole('table', { name: '振型配对与频差' })).toBeVisible()
  for (const run of runs) await expect(shell).toContainText(run.run)
  await capture('comparison')
  await tab('安装模态 · R05').click()
  await expect(shell.locator('.mc-overlay strong')).toContainText('16827.910 Hz')
  await button(page, '关闭安装模态 · R05').click()
  await expect(tab('安装模态 · R05')).toHaveCount(0)
  await tab('安装模态 · R04').click()
  await expect(shell.locator('.mc-overlay strong')).toContainText('16889.870 Hz')
  await readOnly()
  assert.equal(context.pages().length, 1)
  await context.close()
  assert.deepEqual(errors, [])
  assert.deepEqual(requests, [['GET', url]])
  assert.equal(await digest(), htmlSha)
  const report = {
    htmlSha, chromium: browser.version(), requests, errors, runs,
    scope: '单文件离线查看。仅验证公开自动回归记录，未经工程师签署。',
    initialTabs: ['Flow'], peakTabs: 6, syntheticEntry: false,
  }
  await writeFile(join(output, 'report.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx' })
  console.log('双版本断网查看通过', htmlSha, requests)
} finally {
  await browser.close()
}
