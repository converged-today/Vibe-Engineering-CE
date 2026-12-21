'use strict'
// AC-028/029/030/035/037/052 · 使用独立工作区真实 STEP 网格、票据和 FRD，重启后只读。
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,api,work,read,save,sample,sha}=require('./v1-geometry.cjs')
const variant=process.env.VE_V1_STATICS||'beam'
assert.ok(['beam','bar','pressure','mixed'].includes(variant))
const beam=variant==='beam',mixed=variant==='mixed',bar=variant==='bar'||mixed
const label='statics-'+variant,endpoint=api+'statics/'
const list=async()=>(await (await fetch(endpoint+'jobs')).json()).jobs
const close=(x,y,tol)=>assert.ok(Math.abs(x-y)<=tol,x+' ≠ '+y+' ± '+tol)

scenario(label,async({page,act,mesh,shot,flush,submits,restart,backup})=>{
  const root=page.locator('.vs-statics'),result=page.locator('.vs-result')
  const click=k=>root.locator('[data-s="'+k+'"]').click()
  const fill=(name,n)=>root.locator('[name='+name+']').fill(String(n))
  const send=async(path,action)=>{
    const wait=page.waitForResponse(endpoint+path)
    await action()
    const res=await wait,json=await res.json()
    assert.equal(res.status(),200,json.detail)
    return json
  }
  async function output(job) {
    await act('ccxResult:'+job.job_id)
    const data=await send('jobs/'+job.job_id+'/field',()=>page.click('[data-static-field]'))
    assert.equal(data.run_id,job.run_id)
    assert.equal(data.input_sha256,job.input_sha256)
    const f=data.field,r=job.results
    const path=join(work,'statics-jobs',job.job_id,'run')
    assert.equal(sha(readFileSync(join(path,'mod.inp'))),job.input_sha256)
    assert.equal(sha(readFileSync(join(path,'mod.frd'))),f.frd_sha256)
    assert.equal(f.frd_sha256,r.frd_sha256)
    await result.locator('canvas').waitFor()
    assert.ok((await result.locator('[data-source]').textContent()).includes(job.run_id))
    assert.equal(await result.locator('[data-preflight-statics],[data-s=apply],#ccx-confirm').count(),0)
    const set=(name,key)=>result.locator('[name='+name+']').selectOption(key)
    const readNode=async(i,value)=>{
      await result.locator('[name=node]').fill(String(i+1))
      await result.locator('[data-probe]').click()
      assert.ok((await result.locator('[data-probe-raw]').textContent()).includes(' = '+value+' '))
    }
    const end=f.points.filter(p=>p[1]===(bar?1000:200))
    const u=end.reduce((sum,p)=>sum+f.displacement_mm[p[0]-1][beam?2:0],0)/end.length
    const distance=p=>Math.hypot(p[1]-(bar?500:100),p[2],p[3]-5)
    const i=f.points.reduce((a,b)=>distance(a)<=distance(b)?a:b)[0]-1
    const stress=f.stress_mpa[i][0]
    close(u,beam ? -.16 : bar ? .5 : -.001,beam ? .0016 : bar ? .0025 : .00001)
    close(stress,beam ? 6 : bar ? 100 : -1,beam ? .12 : bar ? .5 : .025)
    close(r.reaction_n[beam?2:0],beam ? 10 : bar ? -10000 : 100,beam ? .01 : bar ? 10 : .1)
    assert.ok(r.balance_error<=.001)
    if (bar) close(r.strain_energy_j,2.5,.025)
    await set('field','Sxx')
    await readNode(i,stress)
    await shot(restart?'reopened':'stress')
    if (!restart) {
      await set('field','U')
      await readNode(i,Math.hypot(...f.displacement_mm[i]))
      await set('shape','deformed')
      await result.locator('[data-action=auto]').click()
      assert.ok(Number(await result.locator('[name=scale]').inputValue())>1)
      await shot('deformed')
      await set('field','Mises')
      await result.locator('[data-action=max]').click()
      assert.equal(await result.locator('[name=node]').inputValue(),String(r.max_mises_node))
      assert.match(await result.locator('[data-legend]').innerText(),/Mises · MPa/)
      assert.equal((await result.locator('[data-legend]').innerText()).includes('近似均匀'),bar)
      if (bar) await shot('uniform')
      await result.locator('[data-tool=cut]').click()
      await set('axis','Y')
      assert.ok((await result.locator('[name=position]').boundingBox()).width>40)
      await result.locator('[data-tool=flip]').click()
      await shot('section')
      await result.locator('[data-tool=close]').click()
      await set('shape','original')
      for (const [key,val] of ['Ux','Uy','Uz','Sxx','Syy','Szz','Sxy','Syz','Szx','Mises'].map((k,j)=>
        [k,[...f.displacement_mm[i],...f.stress_mpa[i],f.mises_mpa[i]][j]])) {
        await set('field',key)
        await readNode(i,val)
      }
      await readNode(0,f.mises_mpa[0])
      const box=await result.locator('canvas').boundingBox()
      await page.mouse.click(box.x+box.width/2,box.y+box.height/2)
      const selected=Number(await result.locator('[name=node]').inputValue())-1
      assert.ok(Math.abs(f.points[selected][1]-(bar?500:100))<=15)
      assert.ok((await result.locator('[data-probe-raw]').textContent()).includes(' = '+f.mises_mpa[selected]+' '))
      const download=page.waitForEvent('download')
      await result.locator('[data-action=csv]').click()
      const output=join(work,label+'.csv')
      await (await download).saveAs(output)
      const csv=readFileSync(output,'utf8').split(/\r?\n/)
      assert.equal(csv.length,f.nodes+1)
      assert.equal(+csv[i+1].split(',')[11],stress)
      await page.setViewportSize({width:690,height:790})
      await page.waitForFunction(()=>document.querySelector('.vs-result canvas')?.clientWidth>550)
      await shot('narrow')
      await page.setViewportSize({width:1440,height:900})
      await page.waitForFunction(()=>document.querySelector('.vs-result canvas')?.clientWidth>720)
      save(label+'.json',{job,u,probe:f.points[i],stress})
    }
    console.log('PASS',label,restart?'重启只读':'实算',job.run_id,'u',u,'node',i+1,'Sxx',stress,'balance',r.balance_error)
  }
  if (restart) {
    const {job}=read(label+'.json')
    assert.deepEqual(await list(),[job])
    await act('jobs')
    await output(job)
    return
  }
  const {info}=await mesh(sample(bar?'statics-bar':'statics-beam'),bar?10:5,bar&&!mixed?1:2)
  const c=await send('candidates',()=>page.click('[data-open-statics]'))
  assert.equal(c.mesh_sha256,info.mesh_sha256)
  await root.locator('.s-tree [data-item=root]').waitFor()
  await shot('tree')
  await click('run')
  assert.equal(await root.locator('.s-issue').count(),3)
  await root.locator('.s-issue').first().click()
  assert.equal(await root.locator('[name=young_mpa]').inputValue(),'')
  await click('library')
  await page.fill('[aria-label="搜索材料"]','结构钢')
  await shot('library')
  await page.click('[data-lib-use]')
  assert.equal(await root.locator('[name=young_mpa]').inputValue(),'205000')
  await fill('young_mpa',200000)
  await fill('poisson',.6)
  await click('apply')
  assert.match(await root.locator('.s-error').innerText(),/泊松比/)
  await fill('poisson',bar?0:.3)
  await shot('material')
  await root.locator('[name=poisson]').press('Control+Enter')
  await click('support')
  await click('objects')
  await root.locator('[data-face="1"]').click()
  await shot('support')
  await click('close-pool')
  if (beam) {
    await root.locator('[aria-label=标准视图]').selectOption('4')
    const canvas=root.locator('canvas')
    await canvas.click()
    assert.equal(await root.locator('[data-s=remove-1]').count(),0)
    await canvas.click()
    assert.equal(await root.locator('[data-s=remove-1]').count(),1)
    await root.locator('[data-tool=fit]').click()
  }
  await click('apply')
  await click('add-load')
  await root.locator('[name=kind]').selectOption('force')
  await root.locator('[name=face]').selectOption('1')
  await fill('force_x',mixed?12000:bar?10000:0)
  await fill('force_y',0)
  await click('apply')
  assert.match(await root.locator('.s-error').innerText(),/分量/)
  await fill('force_z',-10)
  await click('apply')
  await click('run')
  assert.equal(await root.locator('[name=reviewed]').isDisabled(),true)
  await shot('conflict')
  await root.locator('.s-issue').click()
  await click('remove-1')
  await root.locator('[name=face]').selectOption('2')
  if (bar) await fill('force_z',0)
  if (!bar && !beam) {
    await root.locator('[name=kind]').selectOption('pressure')
    await fill('pressure_mpa',1)
  }
  await shot('load')
  await click('apply')
  if (mixed) {
    await click('add-load')
    await root.locator('[name=kind]').selectOption('pressure')
    await root.locator('[name=face]').selectOption('2')
    await fill('pressure_mpa',20)
    await click('apply')
  }
  await click('run')
  if (mixed) assert.match(await root.locator('.s-note.warn').innerText(),/叠加/)
  const verify=async()=>{
    await root.locator('[name=reviewed]').check()
    const spec=await send('validate',()=>root.locator('[data-validate-statics]').click())
    await flush()
    const saved=await page.evaluate(()=>VE.s.nodes.find(n=>n.stepMesh).stepMesh.versions[0].statics)
    assert.deepEqual({...saved,confirmed:true},spec)
    assert.ok(!Object.hasOwn(saved,'confirmed'))
    return spec
  }
  const spec=await verify()
  assert.deepEqual(spec.loads,mixed?[{kind:'force',faces:[2],force_n:[12000,0,0]},{kind:'pressure',faces:[2],pressure_mpa:20}]:
    [beam||bar?{kind:'force',faces:[2],force_n:beam?[0,0,-10]:[10000,0,0]}:
    {kind:'pressure',faces:[2],pressure_mpa:1}])
  if (beam) {
    // 删除条件需显式确认。取消保留，确认只移除本版静力输入。
    const clear=root.locator('[data-clear-statics]')
    page.once('dialog',dlg=>dlg.dismiss())
    await clear.click()
    await clear.waitFor()
    page.once('dialog',dlg=>dlg.accept())
    await clear.click()
    await flush()
    assert.equal(await page.evaluate(()=>VE.s.nodes.find(n=>n.stepMesh).stepMesh.versions[0].statics),undefined)
    await click('material')
    await fill('young_mpa',200000)
    await fill('poisson',.3)
    await click('apply')
    await click('support')
    await root.locator('[name=face]').selectOption('1')
    await click('apply')
    await click('add-load')
    await root.locator('[name=kind]').selectOption('force')
    await root.locator('[name=face]').selectOption('2')
    for (const [k,n] of [['x',0],['y',0],['z',-10]]) await fill('force_'+k,n)
    await click('apply')
    await click('run')
    assert.deepEqual(await verify(),spec)
  }
  await shot('review')
  const freeze=()=>send('preflight',()=>root.locator('[data-preflight-statics]').click())
  const model=await freeze()
  assert.deepEqual(model.settings,spec)
  await page.waitForSelector('#ccx-confirm')
  await shot('confirmed-input')
  if (beam) {
    // 隔离页面中模拟另一编辑面板在运行确认期间改动，随即还原，不写入工作区。
    const mutate=async mode=>page.evaluate(mode=>{
      const v=VE.s.nodes.find(n=>n.stepMesh).stepMesh.versions[0]
      if (mode==='reset') {
        delete v.connectors
        delete v.support
        v.statics.young_mpa=200000
      } else if (mode==='support') v.support={ids:[1]}
      else if (mode==='connector') v.connectors=[{enabled:true}]
      else v.statics.young_mpa=100000
    },mode)
    for (const [mode,match] of [['connector',/连接器/],['support',/模态支承/],['edit',/变化|失效/]]) {
      await mutate(mode)
      await page.click('#ccx-confirm')
      assert.match(await page.locator('#vedlg [role=alert]').innerText(),match)
      assert.equal(submits.length,0)
      await shot('block-'+mode)
      await mutate('reset')
    }
  }
  await act('close')
  assert.deepEqual(await list(),[])
  await page.reload()
  await root.locator('.s-tree [data-item=root]').waitFor()
  await click('run')
  assert.ok(await root.locator('[data-preflight-statics]').isDisabled())
  assert.equal(submits.length,0)
  assert.deepEqual(await verify(),spec)
  assert.deepEqual(await freeze(),model)
  await page.click('#ccx-confirm')
  await page.waitForFunction(()=>document.querySelector('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])'),null,{timeout:85000})
  const jobs=await list()
  assert.equal(jobs.length,1)
  assert.equal(jobs[0].status,'completed',jobs[0].message)
  assert.deepEqual(jobs[0].model,model)
  await output(jobs[0])
  if (await page.evaluate(()=>VE.jobsShown)) await act('jobs')
  if (beam) {
    await page.locator('.ve-tab[data-key^="statics:"] button').first().click()
    await root.locator('.s-tree [data-item=root]').waitFor()
    await click('results')
    await root.locator('[data-result-job="'+jobs[0].job_id+'"]').click()
    await result.locator('canvas').waitFor()
    assert.ok((await result.locator('.vs-run').innerText()).includes(jobs[0].run_id))
  }
  await backup()
}).catch(error=>{console.error(error);process.exitCode=1})
