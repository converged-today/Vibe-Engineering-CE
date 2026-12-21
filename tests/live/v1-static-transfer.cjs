'use strict'
// 单体拉杆跨网格迁移。复核映射只生成草稿，重新应用、冻结和提交均由用户逐次触发。
const assert=require('node:assert/strict')
const {api,scenario,read,save,sample}=require('./v1-geometry.cjs')
const {barWorkspace,get,measure,receipt}=require('./v1-mesh-reuse.cjs')
const label='static-transfer',force=10000
const material={body:1,name:'结构钢',source:'内置参考 · V1 · 结构钢 · 已编辑',young_mpa:200000,poisson:0,density_kg_m3:7870}

async function persisted(id) {
  const response=await fetch(api+'session')
  assert.ok(response.ok)
  const {state}=await response.json()
  return state.states[state.index].nodes.find(n=>n.id===id).stepMesh
}

function verifyFaces(model) {
  assert.deepEqual(model.bodies,[1])
  for (const face of [1,2]) {
    const {body,kind,area_mm2,center_mm}=model.faces.find(f=>f.id===face)
    assert.equal(body,1)
    assert.equal(kind,'Plane')
    assert.ok(Math.abs(area_mm2-100)<1e-6)
    assert.ok(Math.hypot(center_mm[0]-(face-1)*1000,...center_mm.slice(1))<1e-6)
  }
  assert.ok(Math.hypot(model.applied_n[0]-force,...model.applied_n.slice(1))<1e-6)
}

scenario(label,async ctx=>{
  const {page,act,mesh,waitMesh,shot,flush,submits,restart,backup}=ctx
  const {root,click,field,cases,current,pageName,post,showMesh,showStatics,results,configure,submit}=barWorkspace(ctx,label)
  const steps=[],requests=[]
  page.on('request',r=>{
    if (r.method()!=='POST'||!r.url().startsWith(api)) return
    const path=new URL(r.url()).pathname.slice(new URL(api).pathname.length)
    if (path==='step-mesh'||/^statics\/(preflight|validate|models\/[^/]+\/jobs)$/.test(path))
      requests.push(path.split('/').at(-1))
  })
  const first=['step-mesh','validate','preflight','jobs','step-mesh']
  const both=[...first,'validate','preflight','jobs']
  async function unchanged(phase,id,expected) {
    await flush()
    assert.deepEqual((await current(id)).stepMesh,expected)
    assert.deepEqual(await persisted(id),expected)
    assert.deepEqual(requests,first,phase)
    assert.equal(submits.length,1)
    assert.equal((await get('jobs')).jobs.length,1)
    assert.equal(await page.locator('#ccx-confirm').count(),0)
    steps.push({phase,requests:[...requests],target_applied:Object.hasOwn(expected.versions[1],'statics')})
  }

  if (restart) {
    const {id,state,source,target,old,fresh,files}=read(label+'.json')
    assert.deepEqual(await persisted(id),state)
    assert.deepEqual((await current(id)).stepMesh,state)
    assert.equal((await get('jobs')).jobs.length,2)
    for (const [i,run] of [fresh,old].entries()) {
      const info=i?source:target
      await showMesh(id,target)
      if (i) {
        await page.click('[data-mesh-index="0"]')
        await waitMesh(source.mesh_sha256)
      }
      await showStatics(id,info)
      await click('run')
      assert.ok(await root.locator('[data-preflight-statics]').isDisabled())
      assert.equal(await field('reviewed').isChecked(),false)
      await results(run.job,i?'restart-old':'restart-new')
      assert.deepEqual(await get('jobs/'+run.job.job_id),run.job)
      assert.deepEqual(await measure(run.job,force),run.measured)
      assert.deepEqual(receipt(info.mesh_id),files[info.mesh_id])
    }
    await showMesh(id,source)
    await page.click('[data-mesh-index="1"]')
    await waitMesh(target.mesh_sha256)
    assert.deepEqual(await persisted(id),state)
    assert.deepEqual(requests,[])
    save(label+'-restart.json',{requests,submits})
    console.log('PASS',label,'重启分版读取，两份真实结果均未重派，未恢复运行确认')
    return
  }

  const {info:source}=await mesh(sample('statics-bar'),10,1)
  const [{id}]=await cases()
  const initial=await showStatics(id,source)
  await configure(force,true)
  const old=await submit({id,info:source,force,key:'old',candidate:initial,material})
  const original=(await persisted(id)).versions[0],files={[source.mesh_id]:receipt(source.mesh_id)}
  await showMesh(id,source)
  const {info:target}=await mesh(null,8,1)
  assert.equal(source.input_sha256,target.input_sha256)
  assert.equal(source.element_type,'C3D4')
  assert.equal(target.element_type,'C3D4')
  for (const k of ['mesh_id','mesh_sha256','topology_sha256']) assert.notEqual(source[k],target[k])
  files[target.mesh_id]=receipt(target.mesh_id)
  const before=await persisted(id)
  assert.equal(before.selected,1)
  assert.equal(before.versions.length,2)
  assert.deepEqual(before.versions[0],original)
  assert.ok(!Object.hasOwn(before.versions[1],'statics'))
  await unchanged('加密后',id,before)

  const ready=page.locator('[data-transfer-ready]'),apply=page.locator('[data-transfer-apply]')
  const confirm=page.locator('[data-transfer-confirm]')
  const mappingResponse=async()=>{
    const response=await page.waitForResponse(api+'topology-mapping')
    const report=await response.json()
    assert.ok(response.ok(),report.detail)
    return report
  }
  async function preview() {
    await page.click('[data-transfer-statics]')
    await page.selectOption('[data-transfer-source]','0')
    const pending=mappingResponse()
    await page.click('[data-transfer-start]')
    const mapping=await pending
    assert.equal(mapping.reviewed,false)
    assert.equal(mapping.coverage,'2/2')
    assert.deepEqual(mapping.missing,[])
    for (const [entry,info] of [[mapping.source,source],[mapping.target,target]]) {
      for (const k of ['mesh_id','input_sha256','mesh_sha256','topology_sha256'])
        assert.equal(entry[k],info[k])
      assert.deepEqual(entry.support.ids,[1,2])
    }
    for (const pair of mapping.positions) {
      assert.equal(pair.status,'唯一匹配')
      assert.equal(pair.source.ids.length,1)
      assert.deepEqual(pair.target.ids,pair.source.ids)
    }
    await ready.waitFor()
    const text=await ready.innerText()
    for (const item of ['固定支承','合力','10000','结构钢','200000','F1','F2'])
      assert.ok(text.includes(item),item+' 缺失\n'+text)
    assert.ok(text.includes(source.mesh_id)&&text.includes(target.mesh_id))
    const rows=await ready.locator('tbody tr').evaluateAll(rs=>rs.map(r=>Array.from(r.cells,c=>c.innerText)))
    assert.deepEqual(rows.map(r=>r.slice(1,3)),[['F1','F1'],['F2','F2']])
    assert.equal(await confirm.isChecked(),false)
    assert.ok(await apply.isDisabled())
    return {text,mapping}
  }
  const proposed=await preview()
  await shot('preview')
  await act('close')
  await ready.waitFor({state:'hidden'})
  assert.equal(await pageName(),'stepMesh:'+id)
  await unchanged('取消映射复核',id,before)
  assert.deepEqual(await preview(),proposed)
  await confirm.check()
  assert.ok(await apply.isEnabled())
  await unchanged('映射确认但未带入',id,before)
  const [approved,candidate]=await Promise.all([mappingResponse(),post('candidates',()=>apply.click())])
  assert.deepEqual(approved,{...proposed.mapping,reviewed:true,ids:[1,2]})
  await field('reviewed').waitFor()
  assert.equal(await pageName(),'statics:'+id)
  assert.equal(candidate.mesh_sha256,target.mesh_sha256)
  assert.ok(await root.locator('[data-validate-statics]').isDisabled())
  assert.ok(await root.locator('[data-preflight-statics]').isDisabled())
  assert.equal(await field('reviewed').isChecked(),false)
  assert.match(await root.locator('[data-edit-status]').innerText(),/草稿/)
  await unchanged('仅带入草稿',id,before)
  await shot('draft')
  await results(null,'draft-no-results')
  await click('run')
  const fresh=await submit({id,info:target,force,key:'new',candidate,index:1,material})
  const state=await persisted(id)
  assert.deepEqual(state.versions[0],original)
  const migrated={...original.statics,mesh_id:target.mesh_id,candidate_sha256:candidate.candidate_sha256}
  assert.deepEqual(state.versions[1],{...before.versions[1],statics:migrated})
  for (const k of ['mesh_id','candidate_sha256','model_id','input_sha256','job_id','ticket_id','run_id','request_id'])
    assert.notEqual(old.job[k],fresh.job[k],k)
  for (const {job} of [old,fresh]) {
    verifyFaces(job.model)
    assert.deepEqual(receipt(job.mesh_id),files[job.mesh_id])
  }
  const delta_mm=Math.abs(old.measured.mean_ux_mm-fresh.measured.mean_ux_mm)
  assert.ok(delta_mm<.0025)
  assert.equal((await get('jobs')).jobs.length,2)
  await backup()
  assert.deepEqual(requests,both)
  save(label+'.json',{id,state,source,target,old,fresh,delta_mm,proposed,approved,steps,requests,files})
  console.log('PASS',label,'两版独立复核与冻结，端面平均位移差',delta_mm,'mm')
},2).catch(error=>{console.error(error);process.exitCode=1})
