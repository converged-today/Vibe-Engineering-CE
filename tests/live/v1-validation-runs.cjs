'use strict'
// AC-037、044–052。显式配置本机求解器，重启后只回读，不触发新作业。
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const {api,scenario,read,save,work,sha}=require('./v1-geometry.cjs')

scenario('validation-runs',async({page,act,restart,shot,flush})=>{
  const submissions=[]
  page.on('request',r=>{
    if(r.url()===api+'validation-runs/submit')submissions.push(r.postDataJSON())
  })
  const previous=restart?read('validation-receipts.json'):{}
  if(!restart){
    await act('projects')
    await act('newsys')
    await page.fill('#vname','独立算例复验')
    await page.fill('#vcode','V1-VALIDATION')
    await page.click('#vcreate')
    await page.locator('.fl-vt-rail').filter({hasText:'尚无模型'}).waitFor()
    await page.evaluate(()=>VE.newAnalysis('engine',[2,3,4,5,6,7,8,9]))
    await page.click('#amake')
    await flush()
  }
  const cases=await page.evaluate(()=>VE.s.nodes.filter(n=>n.type==='analysis').map(n=>[n.id,VE.benchKind(n.kind)]))
  assert.equal(cases.length,8)
  const box=page.locator('[data-simulation]')
  const download=async selector=>{
    const pending=page.waitForEvent('download')
    await box.locator(selector).click()
    return readFileSync(await (await pending).path(),'utf8')
  }
  const submit=async()=>{
    const count=submissions.length
    await box.locator('[type=submit]').click()
    await box.locator('[data-next]').filter({hasText:'冻结输入'}).click()
    await box.locator('[data-next]').filter({hasText:'确认运行'}).waitFor()
    assert.equal(submissions.length,count)
    await box.locator('[data-next]').click()
  }
  for(const [id,kind] of cases){
    await page.evaluate(id=>VE.open('cae',id),id)
    await page.click('[data-ce=validateRun]')
    await box.locator('[data-refresh]').waitFor()
    await box.locator('[data-tickets]').filter({hasText:/票据|已完成/}).waitFor()
    if(!restart){
      if(kind==='thermal_stress')await box.locator('[data-heat-source]').selectOption({index:1})
      if(kind==='fatigue'){
        await box.locator('[data-spectrum]').setInputFiles({
          name:'axial.csv',mimeType:'text/csv',buffer:Buffer.from('time_s,stress_pa\n0,100000000\n1,-100000000\n2,100000000')
        })
        await box.locator('[name=history]').waitFor()
      }
      await submit()
    }
    // 重启后先指定较早的一次谐响应，不能默认读取最近结果。
    const original=box.locator('[data-extract]').last()
    await original.waitFor({timeout:60000})
    await original.click()
    await box.locator('[data-output]').filter({hasText:'读数在算例容差内'}).waitFor()
    const result=JSON.parse(await download('[data-export]'))
    assert.equal(result.source,'validation')
    assert.equal(result.adoptable,false)
    assert.equal(result.scope.analysis,kind)
    assert.equal(result.comparison.passed,true)
    for(const [name,hash] of Object.entries(result.files)){
      assert.equal(sha(readFileSync(join(work,'validation-runs',result.job_id,'run',name))),hash)
    }
    if(kind==='fatigue')assert.deepEqual(result.observed.cycles.map(x=>x.count),[0.5,0.5])
    if(kind==='thermal_stress')assert.equal(result.params.upstream.run_id,previous.steady_heat.run_id)
    const csv=await download('[data-csv]')
    assert.ok(csv.includes('validation,'+result.run_id+','+result.input_sha256+','+result.output_sha256))
    const probe=box.locator('[data-curves] [aria-label="原始采样点"]')
    await probe.press('End')
    const sample=Number(await probe.getAttribute('max'))
    assert.ok(sample>=2)
    assert.ok((await box.locator('[data-sample]').innerText()).includes('第 '+sample+' 点'))
    const svg=await download('[data-curves] [data-svg]')
    const meta=JSON.parse(svg.match(/<metadata>(.*?)<\/metadata>/)[1])
    assert.equal(meta.source,'validation')
    assert.equal(meta.sample,sample)
    assert.equal(meta.runs[0].run_id,result.run_id)
    assert.equal(meta.runs[0].output_sha256,result.output_sha256)
    if(restart)assert.deepEqual(result,previous[kind])
    else previous[kind]=result
    if(kind==='harmonic'){
      if(!restart){
        await box.locator('[data-load]').click()
        const mass=box.locator('[name=mass_kg]')
        await mass.fill(String(1.1*Number(await mass.inputValue())))
        await submit()
      }
      await box.locator('[data-extract="1"]').waitFor({timeout:60000})
      await box.locator('[data-extract="0"]').click()
      await box.locator('[data-diff]').click()
      const pair=JSON.parse(await download('[data-pair-json]'))
      assert.equal(pair.source,'validation')
      assert.ok(pair.comparable)
      assert.deepEqual(pair.runs[1],result)
      assert.notEqual(pair.runs[0].input_sha256,result.input_sha256)
      assert.notEqual(pair.runs[0].run_id,result.run_id)
      const delta=await download('[data-delta-csv]')
      assert.ok(pair.runs.every(r=>delta.includes(r.run_id)))
      assert.equal(delta.trim().split('\n').length,result.observed.curve.length+1)
      if(restart)assert.deepEqual(pair,read('validation-pair.json'))
      else save('validation-pair.json',pair)
      await shot(restart?'compare-read':'compare')
    }
    console.log(kind,result.run_id,result.message)
    if(kind==='steady_heat')await shot(restart?'read':'solve')
    await page.keyboard.press('Escape')
    await flush()
  }
  assert.equal(submissions.length,restart?0:9)
  if(!restart)save('validation-receipts.json',previous)
  assert.deepEqual(await page.evaluate(()=>[VE.s.jobs,VE.s.runs]),[[],[]])
},0)
