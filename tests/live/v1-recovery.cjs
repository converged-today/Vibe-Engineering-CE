'use strict'
const assert = require('node:assert/strict')
const {chromium} = require('../../frontend/node_modules/playwright')
const {existsSync, readdirSync, mkdirSync, readFileSync} = require('node:fs')
const {join} = require('node:path')

const {V1_URL:url, V1_TEST_WORK:work, V1_RESTART:restart, V1_SHOTS:shots} = process.env
const endpoint = url+'api/personal/'
async function json(path) {
  const result = await fetch(endpoint+path)
  assert.equal(result.status,200)
  return result.json()
}
async function main() {
  const browser = await chromium.launch()
  const errors = []
  try {
    const page = await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})
    page.on('pageerror',e=>errors.push(e.message))
    page.setDefaultTimeout(10000)
    const action = key => page.locator('[data-ve="'+key+'"]').first().click()
    const flush = async () => assert.equal(await page.evaluate(()=>VE.session.flush()),true)
    await page.goto(url)
    await page.waitForSelector('.ve-nav')
    await flush()
    if(restart === '0') {
      const before = await json('session')
      const keys = [], receipts = []
      const check = request => {
        if(request.url()===endpoint+'session/receipt')receipts.push(request.headers()['idempotency-key'])
      }
      page.on('request',check)
      const loseResponse = async route => {
        if (!['PUT','PATCH'].includes(route.request().method())) return route.continue()
        keys.push(route.request().headers()['idempotency-key'])
        if (keys.length === 1) {
          assert.equal((await route.fetch()).status(),200)
          return route.abort('failed')
        }
        return route.continue()
      }
      await page.route('**/api/personal/session',loseResponse)
      assert.equal(await page.evaluate(()=>{VE.s.memory='first';return VE.session.flush()}),false)
      await page.evaluate(()=>{VE.s.memory='second'})
      await flush()
      await page.unroute('**/api/personal/session',loseResponse)
      const after=await json('session')
      page.off('request',check)
      assert.equal(keys.length,2)
      assert.ok(keys[0] && keys[0]!==keys[1])
      assert.deepEqual(receipts,[keys[0]])
      assert.equal(after.revision,before.revision+2)
      assert.equal(after.state.states.ice.memory,'second')
      console.log('PASS · 已提交但回执丢失，核对回执后不重复写入，后续编辑保留')
      await page.evaluate(async()=>{
        await VE.vt.select('block','V8-T2')
        VE.s.enabled.CLI=true
        VE.s.mode='执行'
        VE.s.memory='private-marker'
        VE.s.jobs.push({id:'prior-job',status:'canceled',name:'来源任务'})
      })
      await flush()
      const origin = await json('session')
      await page.evaluate(()=>VE.vt.select('block','V8-T1'))
      await flush()
      await action('storage')
      await flush()
      const source = await json('session')
      const index = await json('recovery')
      assert.equal(index.revision,source.revision)
      const point = index.checkpoints.find(d=>d.revision===origin.revision)
      assert.match(point.sha256,/^[0-9a-f]{64}$/)
      assert.deepEqual(await json('recovery/'+point.revision),origin)
      assert.deepEqual(await json('session'),source)
      assert.ok(readdirSync(work).some(file=>file.endsWith('.vibe')))
      assert.ok(existsSync(join(work,'data','project.sqlite')))
      await page.locator('#impbk').click()
      await page.locator('#recovery-point').selectOption(String(point.revision))
      await page.locator('#recovery-info').getByText(point.sha256,{exact:false}).waitFor()
      if(shots) {
        mkdirSync(shots,{recursive:true})
        await page.screenshot({path:join(shots,'recovery.png')})
      }
      await page.locator('#recovery-apply').click()
      await page.waitForFunction(()=>VE.sys()!=='ice')
      await flush()
      console.log('PASS · 选择校验保存点',point.revision,'恢复为独立副本')
    }

    const {state} = await json('session')
    const copy=state.states[state.index]
    const original=state.states.ice
    assert.notEqual(state.index,'ice')
    assert.equal(copy.recoveredFrom.system,'ice')
    assert.equal(original.vt.parts.block.view,'V8-T1')
    assert.equal(copy.vt.parts.block.view,'V8-T2')
    assert.equal(copy.mode,'只读')
    assert.equal(copy.enabled.CLI,false)
    assert.equal(copy.memory,'')
    assert.deepEqual(copy.jobs,[])
    assert.equal(original.memory,'private-marker')
    assert.equal(original.jobs[0].id,'prior-job')
    assert.equal(await page.evaluate(()=>VE.vt.current('block').key),'V8-T2')
    if (restart === '1') {
      // 最近一次保存无法读取时，前端只提供早期副本导出，不自动创建空工程。
      const stored=await json('session')
      const recoveryPage=await browser.newPage()
      let writes=0
      await recoveryPage.route('**/api/personal/session',route=>{
        if(route.request().method()!=='GET')writes++
        return route.fulfill({status:503,json:{detail:'模拟头修订不可读'}})
      })
      await recoveryPage.goto(url)
      await recoveryPage.getByLabel('可恢复的保存点').selectOption(String(copy.recoveredFrom.revision))
      const download=recoveryPage.waitForEvent('download')
      await recoveryPage.getByRole('button',{name:'导出备份'}).click()
      const backup=JSON.parse(readFileSync(await (await download).path(),'utf8'))
      assert.equal(backup.format,'VE-P1')
      assert.equal(backup.state.vt.parts.block.view,'V8-T2')
      assert.equal(backup.state.enabled.CLI,false)
      assert.ok(!backup.state.jobs && !backup.state.memory)
      assert.deepEqual(await json('session'),stored)
      assert.equal(writes,0)
      console.log('PASS · 模拟最新状态不可读时，旧保存点可单独导出，零写入')
    }
    assert.deepEqual(errors,[])
    console.log('PASS ·',restart==='1'?'主机重启':'首次恢复','来源完整、查看选择独立、无接管任务或授权')
  } finally {await browser.close()}
}
main().catch(err=>{console.error(err); process.exitCode=1})
