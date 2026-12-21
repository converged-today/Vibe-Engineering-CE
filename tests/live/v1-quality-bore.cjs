'use strict'
// AC-034。同一块小孔板，一次失败尝试夹在三个有效版本之间，三档取同一几何顶点。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync,readdirSync}=require('node:fs')
const {scenario,sample,api,work,read,save,sha}=require('./v1-geometry.cjs')
const name='quality-bore',endpoint=api+'statics/'
const jobs=async()=>(await (await fetch(endpoint+'jobs')).json()).jobs
const probe=[40,0,3]
const sampleHash=sha(readFileSync(sample(name)))
const close=(x,y)=>Math.abs(x-y)<1e-7
scenario(name,async({page,mesh,backup,act,restart,shot,flush,waitMesh})=>{
  const state=()=>page.evaluate(()=>VE.s.nodes.find(n=>n.stepMesh).stepMesh)
  const readField=async job=>{
    const res=await fetch(endpoint+'jobs/'+job.job_id+'/field')
    assert.ok(res.ok)
    const {run_id,field}=await res.json()
    assert.equal(run_id,job.run_id)
    assert.equal(field.frd_sha256,sha(readFileSync(join(work,'statics-jobs',job.job_id,'run/mod.frd'))))
    const nodes=field.points.filter(p=>probe.every((v,i)=>close(p[i+1],v)))
    assert.equal(nodes.length,1)
    const node=nodes[0][0],ux=field.displacement_mm[node-1][0]
    assert.ok(ux>0 && job.results.balance_error<=.001)
    return {node,ux}
  }
  if (restart) {
    const {records,versions}=read(name+'.json')
    const saved=await jobs()
    assert.equal(saved.length,3)
    for (const r of records) {
      const job=saved.find(j=>j.run_id===r.run_id)
      assert.equal(job.input_sha256,r.input_sha256)
      assert.deepEqual(await readField(job),r.probe)
    }
    await act('plus')
    await act('import')
    await page.locator('.vm-recent button').filter({hasText:name}).click()
    await waitMesh(versions[2].mesh.blob_sha256)
    assert.deepEqual((await state()).versions,versions)
    console.log('PASS · 三版小孔板重启，原工况、定点和票据一致，未重发')
    return
  }
  const records=[]
  const root=page.locator('.vs-statics')
  const click=k=>root.locator('[data-s="'+k+'"]').first().click()
  const fill=(k,v)=>root.locator('[name='+k+']').fill(String(v))
  const post=async(path,action)=>{
    const waiting=page.waitForResponse(endpoint+path)
    await action()
    const response=await waiting,data=await response.json()
    assert.ok(response.ok(),data.detail)
    return data
  }
  for (const [i,h] of [5,3,2].entries()) {
    const {info}=await mesh(i?null:sample(name),h)
    assert.equal(info.input_sha256,sampleHash)
    assert.equal(info.elements,[1643,3560,6797][i])
    assert.equal(info.strategy,'local-curvature')
    await page.click('[data-mesh-quality]')
    await page.click('[data-quality-worst]')
    await page.locator('[data-quality-trace="'+info.worst_element+'"]').waitFor()
    await page.click('[data-quality-back]')
    const c=await post('candidates',()=>page.click('[data-open-statics]'))
    const end=x=>{
      const faces=c.faces.filter(f=>close(f.center_mm[0],x))
      assert.equal(faces.length,1)
      assert.ok(close(faces[0].area_mm2,60))
      return String(faces[0].id)
    }
    await click('material')
    await fill('young_mpa',200000)
    await fill('poisson',.3)
    await click('apply')
    await click('support')
    await root.locator('[name=face]').selectOption(end(0))
    await click('apply')
    await click('add-load')
    await root.locator('[name=kind]').selectOption('force')
    await root.locator('[name=face]').selectOption(end(40))
    for (const a of 'xyz') await fill('force_'+a,a==='x'?600:0)
    await click('apply')
    await click('run')
    await root.locator('[name=reviewed]').check()
    await post('validate',()=>root.locator('[data-validate-statics]').click())
    const model=await post('preflight',()=>root.locator('[data-preflight-statics]').click())
    await page.click('#ccx-confirm')
    await page.waitForFunction(n=>document.querySelectorAll('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])').length===n,i+1,{timeout:75000})
    const job=(await jobs()).find(j=>j.model_id===model.model_id)
    assert.equal(job.status,'completed',job.message)
    const p=await readField(job)
    const changes=i?Math.abs(p.ux-records[i-1].probe.ux):null
    records.push({size_mm:h,mesh_id:info.mesh_id,elements:info.elements,min_sicn:info.min_quality,
      worst:info.worst_element,run_id:job.run_id,input_sha256:job.input_sha256,
      probe:p,change_mm:changes,percent:i?100*changes/p.ux:null,balance:job.results.balance_error})
    console.log('PASS',h,job.run_id,p)
    if (await page.evaluate(()=>VE.jobsShown)) await act('jobs')
    await page.locator('.ve-tab[data-key^="stepMesh:"]').first().click()
    await waitMesh(info.mesh_sha256)
    if (i!==0) continue
    const previous=await state()
    await page.click('[data-settings]')
    await page.fill('[name=length]','0.02')
    const reject=page.waitForResponse(r=>r.url().startsWith(api+'step-mesh?'))
    await page.click('#step-generate')
    const refused=await reject
    assert.equal(refused.status(),422)
    const report=(await refused.json()).quality
    assert.equal(report.input_sha256,sampleHash)
    assert.equal(report.mesh_id,null)
    assert.equal(report.cells.length,669)
    await page.click('[data-quality-diagnose]')
    await page.click('[data-quality-filter=failed]')
    await page.locator('[data-quality-view][data-count="189"]').waitFor()
    await page.click('[data-quality-worst]')
    await page.locator('[data-quality-trace="648"]').waitFor()
    await shot('648')
    const waiting=page.waitForEvent('download')
    await page.click('[data-quality-export]')
    await (await waiting).saveAs(join(work,'problem.json'))
    const problem=read('problem.json')
    assert.equal(problem.selected_id,648)
    assert.deepEqual(problem.failed_ids,report.cells.filter(c=>c.min_sicn<.01).map(c=>c.id))
    await page.click('[data-quality-back]')
    assert.equal(await page.inputValue('[name=length]'),'0.02')
    await page.click('[data-stop]')
    await waitMesh(info.mesh_sha256)
    assert.deepEqual(await state(),previous)
    assert.deepEqual(readdirSync(join(work,'step-mesh')),[info.mesh_id])
    assert.equal((await jobs()).length,1)
  }
  await flush()
  const {versions}=await state()
  assert.equal(versions.length,3)
  assert.deepEqual(versions.map(v=>v.mesh_id),records.map(r=>r.mesh_id))
  save(name+'.json',{input_sha256:sampleHash,point_mm:probe,component:'Ux / mm',records,versions})
  await backup()
},3).catch(e=>{console.error(e);process.exitCode=1})
