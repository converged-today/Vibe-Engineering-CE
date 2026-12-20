'use strict'
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {scenario,api,work,read,save,sha,sample}=require('./v1-geometry.cjs')

const variant=process.env.VE_V1_ASSEMBLY||'rings'
assert.ok(['rings','tilted','bridge','wedges'].includes(variant))
module.exports=kind=>scenario(kind==='assembly'&&variant!=='rings'?'assembly-'+variant:kind,async({page,act,shot,mesh,backup,flush,submits,restart})=>{
  const endpoint=api+kind+'/'
  const assembly=kind==='assembly'
  const jobs=async()=> (await (await fetch(endpoint+'jobs')).json()).jobs
  const output=async job=>{
    await act('ccxResult:'+job.job_id)
    await page.locator('[data-mechanics-output]').waitFor()
    const text=await page.innerText('#ticket-monitor')
    assert.ok(text.includes(job.run_id))
    if (assembly) assert.equal(await page.locator('[data-mechanics-output] [data-interface]').count(),job.results.pairs.length)
    else {
      assert.match(text,/滑移/)
      await page.locator('[data-mechanics-output] > details > summary').click()
      assert.equal(await page.locator('[data-increment]').count(),job.results.increments)
      await page.locator('[data-mechanics-output] > details > summary').click()
    }
    await shot('results')
    await page.click('#ccx-log summary')
    await page.waitForFunction(()=>document.querySelector('#ccx-log pre')?.textContent.includes('Job finished'))
    await act('close')
  }
  if (restart) {
    const {job,receipt}=read(kind+'.json')
    // JSON.stringify 将旋转矩阵的 -0 变成 0，直接逐字节核对重启前后的原始票据响应。
    assert.equal(sha(await (await fetch(endpoint+'jobs')).text()),receipt)
    await act('jobs')
    await output(job)
    console.log('PASS ·',kind,'重启、原票据、原始日志、零重发')
    return
  }
  const {info}=assembly?await mesh(sample('assembly-'+variant),2.5):await mesh(sample('contact-stack'))
  assert.equal(info.solids,assembly?(variant==='bridge'?4:3):2)
  const mode=page.locator('[data-contact-kind]')
  assert.equal(await mode.inputValue(),assembly?'assembly':'contact')
  if (!assembly) await mode.selectOption(kind)
  const detected=page.waitForResponse(endpoint+'candidates')
  await page.click('[data-inspect-contact]')
  const c=await (await detected).json()
  assert.equal(c.mesh_id,info.mesh_id,c.detail)
  assert.equal(c.topology_sha256,info.topology_sha256)
  const pairs=c.pairs||[c]
  assert.equal(pairs.length,assembly?(variant==='bridge'?4:2):1)
  await page.locator('[data-ce="contact0"]').waitFor()
  await shot('candidates')
  await page.click('[data-ce="contact0"]')
  const check=page.locator('[data-check-contact]'),apply=page.locator('[data-apply-contact]')
  assert.ok(await check.isDisabled() && await apply.isDisabled())
  if (!assembly) {
    await page.uncheck('[name=friction]')
    assert.ok(await page.isHidden('[data-friction-method]'))
    await page.check('[name=friction]')
    await page.uncheck('[name=use_friction]')
    assert.ok(await page.isHidden('[name=mu]'))
    await page.check('[name=use_friction]')
    assert.equal(await page.inputValue('[name=mu]'),'0.1')
  }
  await page.fill('[name=young_mpa]','175000')
  if (!assembly) {
    for (const width of [720,1440]) {
      const previous=await page.locator('[data-contact-editor] form').elementHandle()
      await page.setViewportSize({width,height:900})
      await previous.waitForElementState('hidden')
      assert.equal(await page.inputValue('[name=young_mpa]'),'175000')
      assert.ok(await check.isDisabled())
    }
  }
  await page.click('[data-reset]')
  assert.equal(await page.inputValue('[name=young_mpa]'),'')
  for (const [i,p] of pairs.entries()) {
    assert.ok(p.area_mm2>0 && p.normal_dot<-.99999 && Math.abs(p.gap_mm)<1e-5)
    const pair=page.locator('[data-contact-editor] [data-interface="'+i+'"]')
    const confirm=pair.locator('input')
    assert.ok(await confirm.isDisabled() && await page.isDisabled('[data-reviewed]'))
    await pair.locator('[data-side=master]').click()
    assert.ok(await confirm.isDisabled())
    await page.waitForTimeout(240)
    const first=sha(await page.locator('.vm-stage canvas').screenshot())
    await pair.locator('[data-side=slave]').click()
    await page.waitForTimeout(240)
    assert.notEqual(first,sha(await page.locator('.vm-stage canvas').screenshot()))
    await shot('slave'+i)
    await confirm.check()
  }
  await page.click('[data-all]')
  const fill=(k,v)=>page.fill('[name='+k+']',String(v))
  await fill('young_mpa',210000)
  await fill('poisson',.3)
  if (assembly) await fill('force_n',900)
  else {
    await fill('compression_mm',.001)
    await fill('tangential_mm',.002)
    await fill('mu',.2)
  }
  await page.check('[data-reviewed]')
  await page.locator('[data-reviewed]').press('Control+Enter')
  assert.ok(await check.isEnabled())
  await fill(assembly?'force_n':'mu',assembly?1000:.1)
  assert.ok(await check.isDisabled() && !await page.isChecked('[data-reviewed]'))
  await page.check('[data-reviewed]')
  await apply.click()
  await flush()
  const saved=await page.evaluate(k=>VE.s.nodes.find(n=>n.stepMesh).stepMesh.versions[0][k],kind)
  assert.ok(!JSON.stringify(saved).includes('"confirmed"'))
  assert.equal(saved.candidate_sha256,c.candidate_sha256)
  await shot('settings')
  const frozen=page.waitForResponse(endpoint+'preflight')
  await check.click()
  const model=await (await frozen).json()
  assert.equal(model.topology_sha256,info.topology_sha256,model.detail)
  assert.equal(model.candidate_sha256,c.candidate_sha256)
  assert.ok(model.settings.confirmed)
  if (assembly) assert.ok(model.settings.pairs.every(p=>p.confirmed))
  await page.locator('#ccx-confirm').waitFor()
  const invalid=structuredClone(model.settings)
  if (assembly) invalid.pairs[1].confirmed=false
  else invalid.friction=false
  const rejected=await fetch(endpoint+'preflight',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(invalid)})
  assert.equal(rejected.status,422)
  assert.deepEqual(await jobs(),[])
  assert.equal(submits.length,0)
  await shot('freeze')
  await page.click('#ccx-confirm')
  await page.waitForFunction(()=>document.querySelector('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])'),null,{timeout:85000})
  const list=await jobs()
  assert.equal(list.length,1)
  const [job]=list
  assert.equal(job.status,'completed',job.message)
  assert.deepEqual(job.model,model)
  assert.equal(job.input_sha256,model.input_sha256)
  const r=job.results
  assert.ok(job.run_id && r.contact_points>0 && r.iterations>0 && r.balance_error<=.001 && r.max_displacement_mm>0)
  const inp=readFileSync(join(work,kind+'-jobs',job.job_id,'run','mod.inp'))
  assert.equal(sha(inp),model.input_sha256)
  assert.equal(inp.toString().match(/^\*CONTACT PAIR/gmi).length,pairs.length)
  assert.doesNotMatch(inp.toString(),/\*TIE/i)
  if (assembly) {
    assert.ok(Math.abs(r.reaction_n-1000)<=1)
    if (variant==='bridge') {
      const masters=new Set(pairs.map(p=>p.master_face))
      assert.equal(masters.size,2)
      for (const id of masters) {
        const forces=r.pairs.filter(p=>p.master_face===id).map(p=>p.contact_force_n)
        assert.ok(forces.every(n=>n>450 && n<550))
        assert.ok(Math.abs(forces.reduce((a,b)=>a+b,0)-1000)<=1)
      }
    } else {
      for (const [i,p] of pairs.entries()) {
        const cosine=Math.abs(p.normal.reduce((dot,x,k)=>dot+x*c.axis[k],0))
        assert.ok(Math.abs(r.pairs[i].contact_force_n*cosine-1000)<=1)
      }
    }
    assert.doesNotMatch(inp.toString(),/^\*FRICTION/im)
  } else {
    assert.match(inp.toString(),/^\*FRICTION/im)
    assert.equal(r.state,'slip')
    assert.ok(r.history.length>=2 && Math.abs(r.shear_force_n/r.contact_force_n-.1)<.0001)
  }
  const replay=await fetch(endpoint+'models/'+model.model_id+'/jobs',{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({request_id:job.request_id})
  })
  assert.ok(replay.ok)
  assert.deepEqual(await replay.json(),job)
  assert.deepEqual(await jobs(),[job])
  await output(job)
  await act('jobs')
  await backup()
  const receipt=sha(await (await fetch(endpoint+'jobs')).text())
  save(kind+'.json',{info,candidate:c,model,job,receipt})
  console.log('PASS ·',kind,job.run_id,r.reaction_n||r.reaction_z_n,r.shear_force_n||r.pairs.map(p=>p.contact_force_n),r.balance_error)
}).catch(e=>{console.error(e);process.exitCode=1})
