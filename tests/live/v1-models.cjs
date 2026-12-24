'use strict'
const assert = require('node:assert/strict')
const {chromium} = require(process.env.PLAYWRIGHT_PATH || '../../frontend/node_modules/playwright')
const {readFileSync,writeFileSync,mkdirSync} = require('node:fs')
const {join} = require('node:path')
const {createHash} = require('node:crypto')
const {V1_URL:url,V1_TEST_WORK:work,V1_RESTART:restart,V1_SHOTS:shots} = process.env
const api=url+'api/personal/'
const sha=data=>createHash('sha256').update(data).digest('hex')
const example = name=>readFileSync(join(__dirname,'../../examples/personal-v1',name+'.inp'),'utf8')
const modal=example('cantilever')
// 轴向拉伸，泊松比为零。四个节点各承受 100 N，位移可用 FL/EA 独立校核。
const axial=example('axial')

const list=async()=> (await (await fetch(api+'model-jobs')).json()).jobs
const file=join(work,'model-receipts.json')
function verify(job,source){
  assert.equal(job.status,'completed',job.message)
  assert.ok(job.pid>0 && job.run_id && job.ticket_id && job.exit_code===0)
  assert.equal(job.input_sha256,sha(source))
  const dir=join(work,'model-jobs',job.job_id)
  assert.equal(sha(readFileSync(join(dir,'source.inp'))),sha(source))
  assert.equal(sha(readFileSync(join(dir,'run','mod.inp'))),job.normalized_sha256)
  for(const name of ['mod.dat','mod.frd','ccx.log']){
    assert.equal(sha(readFileSync(join(dir,'run',name))),job.outputs_sha256[name])
  }
  if(source===modal){
    assert.equal(job.frequencies_hz.length,4)
    assert.ok(Math.abs(job.frequencies_hz[0]-1332.291)<0.01)
  }else{
    const expected=400*0.1/(2.1e11*0.01)
    assert.ok(Math.abs(job.max_displacement/expected-1)<1e-5)
    assert.ok(Math.abs(job.reaction_force[0]+400)<0.001)
  }
}
async function main(){
  const browser=await chromium.launch(process.env.V1_CHROME==='1'?{channel:'chrome'}:{})
  const errors=[]
  try{
    const page=await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})
    page.on('pageerror',err=>errors.push(err.message))
    page.setDefaultTimeout(12000)
    const action=k=>page.locator('[data-ve="'+k+'"]').first().click()
    const shot=async name=>{
      if(!shots)return
      mkdirSync(shots,{recursive:true})
      await page.screenshot({path:join(shots,name+'.png')})
    }
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    await action('jobs')
    await page.locator('[data-ve=modelOpen]').waitFor()
    assert.equal(await page.locator('[data-ve=ccxSubmit]').count(),0)
    const start=async(name,source)=>{
      await action('modelOpen')
      await page.locator('#model-file').setInputFiles({name,mimeType:'text/plain',buffer:Buffer.from(source)})
      const freeze=page.waitForResponse(r=>r.url()===api+'models')
      await page.locator('#model-check').click()
      const result=await freeze
      const data=await result.json()
      if(result.ok()){
        assert.equal(data.input_sha256,sha(source))
        await page.locator('#ccx-confirm').waitFor()
        assert.ok((await page.locator('.ve-dbody').innerText()).includes(data.normalized_sha256))
      } else {
        await page.locator('.ve-dbody [role=alert]').filter({hasText:data.detail}).waitFor()
      }
      return data
    }
    const submit=async model=>{
      const path=api+'models/'+model.model_id+'/jobs'
      const done=page.waitForResponse(r=>r.url()===path)
      await page.locator('#ccx-confirm').click()
      const ticket=await (await done).json()
      assert.equal(ticket.model_id,model.model_id,ticket.detail)
      const retry=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:ticket.request_id})})
      assert.equal((await retry.json()).ticket_id,ticket.ticket_id)
      return ticket
    }
    const read=async(ticket,source)=>{
      await page.locator('[data-real-job="'+ticket.job_id+'"][data-status]:not([data-status="running"],[data-status="queued"])')
        .waitFor({state:'attached',timeout:50000})
      const job=(await list()).find(j=>j.job_id===ticket.job_id)
      verify(job,source)
      await action('ccxResult:'+ticket.job_id)
      const monitor=page.locator('#ticket-monitor')
      await monitor.locator(source===modal?'[data-mode="4"]':'[data-displacement]').waitFor()
      if(source===axial) assert.match(await monitor.locator('[data-reaction]').innerText(),/-400/)
      const text=await monitor.innerText()
      for(const value of [job.input_sha256,job.normalized_sha256,job.run_id,job.ticket_id,'未采信']) assert.ok(text.includes(value),value)
      assert.doesNotMatch(text,/八孔固定|R05 ·/)
      return job
    }
    if(restart==='1'){
      const saved=JSON.parse(readFileSync(file))
      assert.deepEqual(await list(),saved)
      await read(saved.find(j=>j.analysis==='static'),axial)
      assert.equal((await list()).length,3)
      console.log('PASS · 服务重启后回读原票据，未重派')
      return
    }
    const refused=await start('unsafe.inp','*INCLUDE,INPUT=external.inp\n'+modal)
    assert.ok(refused.detail)
    await action('close')
    const missing=await start('missing.inp',modal.replace(/\*DENSITY\r?\n[^\n]*\n/,''))
    assert.match(missing.detail,/STEEL.*密度/)
    await action('close')
    const extra=modal.replace('*STEP','*MATERIAL,NAME=UNUSED\n*ELASTIC\n210000,0.3\n*STEP')
    const reviewed=await start('unused.inp',extra)
    assert.deepEqual(reviewed.ignored_materials,['UNUSED'])
    assert.match(await page.innerText('[data-unassigned]'),/UNUSED.*不参与/)
    await shot('models-unused')
    await action('close')
    const beam=await start('cantilever.inp',modal)
    assert.equal(beam.ignored_materials,undefined)
    assert.equal(beam.normalized_sha256,reviewed.normalized_sha256)
    assert.equal(beam.nodes,12,beam.detail)
    assert.equal(beam.elements,2)
    assert.deepEqual(await list(),[])
    await shot('models-freeze')
    const first=await read(await submit(beam),modal)
    await shot('models-frequency')
    await action('modelRerun:'+first.job_id)
    const second=await read(await submit(beam),modal)
    assert.notEqual(first.run_id,second.run_id)
    assert.equal(first.job_id,second.previous_job_id)
    await action('close')
    const cube=await start('axial.inp',axial)
    assert.equal(cube.analysis,'static',cube.detail)
    const third=await read(await submit(cube),axial)
    await shot('models-static')
    const jobs=await list()
    assert.equal(jobs.length,3)
    assert.equal(new Set(jobs.map(j=>j.ticket_id)).size,3)
    assert.deepEqual(await page.evaluate(()=>[VE.node('block').rev,VE.s.rib,VE.s.jobs.length]),['V8',4,0])
    assert.deepEqual(errors,[])
    writeFileSync(file,JSON.stringify(jobs,null,2))
    console.log('PASS · 自带 INP 预检拒绝、独立冻结、重送、重算，模态 Hz',first.frequencies_hz,'轴向位移 m',third.max_displacement,'支承反力 N',third.reaction_force)
  } finally {await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
