'use strict'
const assert=require('node:assert/strict')
const {readFileSync,existsSync,readdirSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,api,work,read,save,sample,sha}=require('./v1-geometry.cjs')

module.exports=kind=>{
  const spatial=kind==='spatial'
  const variant=spatial?process.env.VE_V1_SPATIAL||'saddle':process.env.VE_V1_MULTI||'stack'
  assert.ok((spatial?['saddle','seat','seat-tilted','stack','freeform']:['stack','swap','reverse']).includes(variant))
  const label=kind+'-'+variant,endpoint=api+kind+'/'
  const root=join(work,kind+'-jobs')
  const jobs=async()=>await (await fetch(endpoint+'jobs')).json()
  const receipt=async()=>sha(await (await fetch(endpoint+'jobs')).text())
  const seat=spatial && ['seat','seat-tilted','stack'].includes(variant)
  const load=variant==='seat-tilted'?[-441.9798451590328,270.98992257951636,-856.9383165278264]:
    seat?[50,25,-1000]:[.0001,.0002,-.001]
  const params=variant==='swap'?[[.6,80000],[.1,100000]]:[[.1,100000],[.6,80000]]
  const post=async (suffix,body,status)=>{
    const response=await fetch(endpoint+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
    const data=await response.json()
    assert.equal(response.status,status,data.detail)
    return data
  }
  return scenario(label,async({page,act,shot,mesh,backup,flush,submits,restart})=>{
    const output=async job=>{
      await act('ccxResult:'+job.job_id)
      const panel=page.locator('#ticket-monitor')
      await panel.locator('[data-mechanics-output]').waitFor()
      assert.ok((await panel.innerText()).includes(job.run_id))
      const panels=panel.locator('[data-interface]')
      assert.equal(await panels.count(),job.results.pairs.length)
      if (!spatial) {
        assert.match(await panel.innerText(),/滑移/)
        assert.match(await panel.innerText(),/黏着/)
        assert.equal(await panel.locator('[data-increment]').count(),job.results.increments)
      }
      await panels.first().locator('summary').click()
      await shot('results')
      await panel.locator('#ccx-log summary').click()
      await page.waitForFunction(()=>document.querySelector('#ccx-log pre')?.textContent.includes('Job finished'))
      await act('close')
    }
    if (restart) {
      const before=read(label+'.json')
      assert.equal(await receipt(),before.digest)
      await act('jobs')
      await output(before.job)
      console.log('PASS ·',label,'重启原票据、日志、零重发')
      return
    }
    const {info}=await mesh(sample(spatial?label:'multifriction-stack'),2.5)
    const send=async (suffix,click)=>{
      const wait=page.waitForResponse(endpoint+suffix)
      await click()
      const response=await wait,body=await response.json()
      assert.ok(response.ok(),body.detail)
      return body
    }
    await page.selectOption('[data-contact-kind]',kind)
    const c=await send('candidates',()=>page.click('[data-inspect-contact]'))
    assert.equal(c.mesh_id,info.mesh_id)
    assert.equal(c.topology_sha256,info.topology_sha256)
    assert.equal(c.pairs.length,spatial?variant==='stack'?5:seat?4:1:2)
    assert.equal(c.bodies.length,info.solids)
    if (spatial) assert.equal(c.pairs.some(p=>p.curved),!seat||variant==='stack')
    await page.locator('[data-ce="contact0"]').waitFor()
    await shot('candidates')
    await page.click('[data-ce="contact0"]')
    const editor=page.locator('[data-contact-editor]')
    const input=k=>editor.locator('[name="'+k+'"]')
    const fill=(k,v)=>input(k).fill(String(v))
    const apply=editor.locator('[data-apply-contact]'),check=editor.locator('[data-check-contact]')
    const reviewed=editor.locator('[data-reviewed]')
    assert.ok(await apply.isDisabled() && await check.isDisabled())
    for (const [i,p] of c.pairs.entries()) {
      const area=editor.locator('[data-interface="'+i+'"]')
      assert.ok(p.area_mm2>0 && p.master_body!==p.slave_body)
      assert.ok(await reviewed.isDisabled())
      await area.locator('[data-side=master]').click()
      assert.ok(await input('pair'+i).isDisabled())
      await page.waitForTimeout(180)
      const first=sha(await page.locator('.vm-stage canvas').screenshot())
      await area.locator('[data-side=slave]').click()
      await page.waitForTimeout(180)
      assert.notEqual(first,sha(await page.locator('.vm-stage canvas').screenshot()))
      await input('pair'+i).check()
      if (!spatial) {
        await input('use_friction'+i).uncheck()
        assert.ok(await input('mu'+i).isHidden() && await reviewed.isDisabled())
        await input('use_friction'+i).check()
        await fill('mu'+i,params[i][0])
        await fill('t_penalty_n_mm3'+i,params[i][1])
      }
      await shot('pair'+i)
    }
    await editor.locator('[data-all]').click()
    await fill('young_mpa',210000)
    await fill('poisson',.3)
    if (spatial) {
      for (const k of ['support_face','load_face']) {
        assert.equal(await input(k).inputValue(),'')
        await input(k).selectOption(String(c[k]))
        await editor.locator('[data-highlight='+k+']').click()
      }
      await fill('vector_x',50)
      await input('mode').selectOption('force')
      assert.equal(await input('vector_x').inputValue(),'')
      if (!seat) await input('mode').selectOption('displacement')
      for (const [i,k] of ['x','y','z'].entries()) await fill('vector_'+k,load[i])
    } else {
      await input('friction').uncheck()
      assert.ok(await reviewed.isDisabled())
      await input('friction').check()
      await fill('compression_mm',.001)
      await fill('tangential_mm',variant==='reverse'?-.002:.002)
    }
    await reviewed.check()
    await fill('young_mpa',210000)
    assert.ok(await check.isDisabled()&&!await reviewed.isChecked())
    await reviewed.check()
    const spec=await send('validate',()=>apply.click())
    await page.waitForFunction(()=>document.querySelector('[data-check-contact]')?.disabled===false)
    await flush()
    const settings=await page.evaluate(k=>VE.s.nodes.find(n=>n.stepMesh).stepMesh.versions[0][k],kind)
    assert.ok(!JSON.stringify(settings).includes('"confirmed"'))
    assert.equal(settings.candidate_sha256,c.candidate_sha256)
    if (spatial) assert.deepEqual(settings.vector,load)
    else assert.deepEqual(settings.pairs.map(p=>[p.mu,p.t_penalty_n_mm3]),params)
    await shot('settings')
    const bad=structuredClone(spec)
    bad.pairs.at(-1).confirmed=false
    await post('preflight',bad,422)
    if (!spatial) await post('validate',{...spec,friction:false},422)
    else await post('validate',{...spec,load_face:spec.support_face},422)
    assert.ok(!existsSync(root)||!readdirSync(root).some(s=>s.startsWith(kind+'-')))
    const model=await send('preflight',()=>check.click())
    assert.deepEqual(model.settings,spec)
    await page.locator('#ccx-confirm').waitFor()
    assert.deepEqual((await jobs()).jobs,[])
    assert.equal(submits.length,0)
    await shot('freeze')
    await page.click('#ccx-confirm')
    await page.waitForFunction(()=>document.querySelector('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])'),null,{timeout:85000})
    const list=(await jobs()).jobs
    assert.equal(list.length,1)
    const [job]=list
    assert.equal(job.status,'completed',job.message)
    assert.deepEqual(job.model,model)
    const r=job.results
    assert.ok(job.run_id && r.balance_error<=.001 && r.max_displacement_mm>0 && r.iterations>0)
    assert.equal(r.pairs.length,c.pairs.length)
    const inp=readFileSync(join(root,job.job_id,'run','mod.inp'))
    assert.equal(sha(inp),model.input_sha256)
    const text=inp.toString()
    assert.equal(text.match(/^\*CONTACT PAIR/gmi).length,c.pairs.length)
    assert.doesNotMatch(text,/^\*TIE/im)
    if (spatial) {
      assert.doesNotMatch(text,/^\*FRICTION/im)
      const magnitude=Math.hypot(...r.applied_n)
      assert.ok(magnitude>0)
      r.applied_n.forEach((f,i)=>{
        assert.ok(Math.abs(f+r.reaction_n[i])<=magnitude*.001)
        if (seat) assert.ok(Math.abs(f-load[i])<=.01)
      })
      for (const p of r.pairs) assert.ok(Math.abs(Math.hypot(...p.force_n)-p.contact_force_n)<.001)
      if (variant==='stack') {
        const groups=[r.pairs.slice(0,4),r.pairs.slice(4)]
        for (const group of groups) load.forEach((force,i)=>{
          const component=group.reduce((sum,p)=>sum+p.force_n[i],0)
          assert.ok(Math.abs(component+force)<1)
        })
      }
    } else {
      assert.deepEqual([...text.matchAll(/^\*FRICTION\s*\r?\n([^\n]+)/gmi)].map(m=>m[1].split(',').map(Number)),params)
      assert.equal(r.increments,r.history.length)
      assert.deepEqual(r.pairs.map(p=>p.state),variant==='swap'?['stick','slip']:['slip','stick'])
      assert.ok(r.reaction_x_n*settings.tangential_mm<0)
      assert.ok(r.history.every(h=>h.pairs.length===2 && h.balance_error<=.001))
    }
    const replay=await post('models/'+model.model_id+'/jobs',{request_id:job.request_id},200)
    assert.deepEqual(replay,job)
    await output(job)
    await act('jobs')
    await backup()
    save(label+'.json',{info,candidate:c,model,job,digest:await receipt()})
    console.log('PASS ·',label,job.run_id,JSON.stringify(r.reaction_n||[r.reaction_x_n,r.reaction_z_n]),r.balance_error,r.pairs.map(p=>p.state||p.contact_force_n))
  })
}
