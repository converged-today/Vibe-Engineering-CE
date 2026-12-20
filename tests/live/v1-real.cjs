'use strict'
const {chromium} = require('../../frontend/node_modules/playwright')
const assert = require('node:assert/strict')
const {readFileSync,mkdirSync,writeFileSync} = require('node:fs')
const {join} = require('node:path')
const {createHash} = require('node:crypto')
const {V1_URL:url, V1_TEST_WORK:work, V1_RESTART:restart, V1_SHOTS:shots} = process.env
const endpoint = url + 'api/personal/jobs'
const digest = file => createHash('sha256').update(readFileSync(file)).digest('hex')
const deck = digest(process.env.VE_V1_DECK)

async function list() {
  const response = await fetch(endpoint)
  assert.equal(response.status,200)
  return (await response.json()).jobs
}

async function submit(request_id,headers={}) {
  return fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json',...headers},body:JSON.stringify({request_id})})
}

function check(job) {
  assert.equal(job.status,'completed',job.message)
  assert.equal(job.input_sha256,deck)
  assert.equal(job.exit_code,0)
  assert.ok(job.pid>0 && job.started_at && job.finished_at && job.run_id)
  assert.equal(job.frequencies_hz.length,6)
  const base = join(work,'jobs',job.job_id)
  const run = join(base,'run')
  assert.equal(digest(join(base,'R05.inp')),deck)
  assert.equal(digest(join(run,'R05.inp')),deck)
  assert.equal(JSON.parse(readFileSync(join(run,'started.json'))).run_id,job.run_id)
  for (const file of ['ccx.log','R05.dat','R05.frd']) {
    assert.equal(digest(join(run,file)),job.outputs_sha256[file])
  }
  assert.match(readFileSync(join(run,'ccx.log'),'utf8'),/Job finished/)
}

async function main() {
  const browser=await chromium.launch()
  const errors=[]
  try {
    const page=await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})
    page.on('pageerror',err=>errors.push(err.message))
    page.setDefaultTimeout(20000)
    const action = k=>page.locator('[data-ve="'+k+'"]').first().click()
    const waitForRun = async(id)=>{
      const row=page.locator('[data-real-job="'+id+'"]')
      await row.waitFor({state:'visible'})
      await page.waitForFunction(key=>{
        const r = document.querySelector('[data-real-job="'+key+'"]')
        return r && !['running','queued','starting'].includes(r.dataset.status)
      },id,{timeout:70000})
      const job = (await list()).find(j=>j.job_id===id)
      check(job)
      await action('ccxResult:'+id)
      const data=page.locator('#ticket-monitor')
      await data.locator('[data-mode="6"]').waitFor()
      const text=await data.innerText()
      assert.ok(text.includes(job.run_id) && text.includes(job.ticket_id) && text.includes(job.input_sha256))
      assert.match(text,/未采信/)
      assert.doesNotMatch(text,/512\.4 Hz|486\.2 Hz/)
      for(const hz of job.frequencies_hz) assert.ok(text.includes(hz.toFixed(3)+' Hz'))
      await data.locator('#ccx-log summary').click()
      await data.locator('#ccx-log pre').filter({hasText:'Job finished'}).waitFor()
      await data.locator('#ccx-log summary').click()
      return job
    }
    const shot = async name=>{
      if(!shots)return
      mkdirSync(shots,{recursive:true})
      await page.screenshot({path:join(shots,name+'.png')})
    }
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    if(restart==='1'){
      const jobs=await list()
      assert.equal(jobs.length,2)
      await action('jobs')
      await waitForRun(jobs[1].job_id)
      const same=await (await submit(jobs[1].request_id)).json()
      assert.equal(same.run_id,jobs[1].run_id)
      assert.equal((await list()).length,2)
      console.log('PASS · 重启后按第一张票据读回并重送，仍为两次运行')
      return
    }
    assert.deepEqual(await list(),[])
    assert.equal((await submit('wrong-scope',{'X-VE-Workspace':'stale'})).status,409)
    assert.equal((await submit('wrong-deck',{'X-VE-Deck':'stale'})).status,409)
    await action('jobs')
    await action('ccxSubmit')
    await action('close')
    assert.deepEqual(await list(),[])
    await action('jobs')
    if(process.env.VE_CE_MODAL_ARCHIVE){
      await action('plus')
      await action('evidence')
      await page.getByRole('button',{name:'R05',exact:true}).click()
      const record=page.locator('[data-evidence]')
      const archive = await record.getAttribute('data-evidence')
      assert.ok(archive)
      await page.getByRole('button',{name:'运行',exact:true}).click()
    } else {
      await action('jobs')
      await action('ccxSubmit')
    }
    const submissions=[]
    page.on('request',r=>{
      if(r.method()==='POST'&&r.url()===endpoint)submissions.push(r.postDataJSON().request_id)
    })
    const response=page.waitForResponse(r=>r.url()===endpoint && r.request().method()==='POST')
    await page.locator('#ccx-confirm').evaluate(button=>{button.click();button.click()})
    const ticket=await (await response).json()
    assert.equal(ticket.status,'queued', JSON.stringify(ticket))
    assert.equal(ticket.run_id,null)
    assert.deepEqual(submissions,[ticket.request_id])
    const retries=await Promise.all([submit(ticket.request_id),submit(ticket.request_id)])
    for (const res of retries) assert.equal((await res.json()).ticket_id,ticket.ticket_id)
    await page.locator('[data-real-job]').waitFor()
    await action('jobs')
    await action('tab:flow:')
    await page.reload()
    await action('jobs')
    const first=await waitForRun(ticket.job_id)
    await shot('ticket-monitor')
    assert.equal((await list()).length,1)
    await page.locator('#ticket-monitor [data-ve=ccxSubmit]').click()
    // 服务已接受第二次求解，但浏览器未拿到回执。重送与轮询不能派发第三次。
    let dropped
    const loseReceipt = async route=>{
      if(route.request().method()!=='POST'||dropped) return route.continue()
      const response = await route.fetch()
      dropped=await response.json()
      await route.abort('failed')
    }
    await page.route(endpoint,loseReceipt)
    const observed=page.waitForResponse(r=>r.url()===endpoint && r.request().method()==='GET')
    await page.locator('#ccx-confirm').click()
    await page.locator('#ccx-confirm').filter({hasText:'重送原请求'}).waitFor()
    await observed
    await page.waitForFunction(id=>!!document.querySelector('[data-real-job="'+id+'"]'),dropped.job_id)
    const next=page.waitForResponse(r=>r.url()===endpoint && r.request().method()==='POST')
    await page.locator('#ccx-confirm').click()
    const accepted=await (await next).json()
    assert.equal(accepted.ticket_id,dropped.ticket_id)
    assert.equal(accepted.request_id,dropped.request_id)
    await page.unroute(endpoint,loseReceipt)
    const second=await waitForRun(accepted.job_id)
    assert.notEqual(second.request_id,first.request_id)
    assert.notEqual(second.ticket_id,first.ticket_id)
    assert.notEqual(second.run_id,first.run_id)
    assert.equal(second.previous_job_id,first.job_id)
    assert.equal(second.input_sha256,first.input_sha256)
    assert.ok(second.frequencies_hz.every((v,i)=>Math.abs(v-first.frequencies_hz[i])<0.01))
    await action('close')
    await shot('tickets')
    assert.equal((await list()).length,2)
    const demo=await page.evaluate(()=>({jobs:VE.s.jobs.length, value:VE.node('modal').value,runs:VE.s.runs.map(x=>x.id)}))
    assert.equal(demo.jobs,0)
    assert.equal(demo.value,'638 Hz')
    assert.ok(!demo.runs.includes(first.run_id)&&!demo.runs.includes(second.run_id))
    assert.deepEqual(errors,[])
    writeFileSync(join(work,'test-receipts.json'),JSON.stringify([first,second],null,2),{flag:'wx'})
    console.log('PASS · 连击与重发仅一次启动，主动重算新票据，冻结输入、六阶场和日志摘要一致')
    console.log(first.run_id,second.run_id,first.frequencies_hz)
  } finally {await browser.close()}
}
main().catch(err=>{console.error(err);process.exitCode=1})
