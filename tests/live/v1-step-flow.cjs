'use strict'
// AC-020 · 仅挂接改型副本一次。源件、票据、运行和装配采用维持原值。
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,api,work,read,save,sha,sample}=require('./v1-geometry.cjs')

scenario('step-flow',async({page,act,shot,waitMesh,mesh,backup,flush,restart})=>{
  const requests=[]
  page.on('request',r=>{
    if(r.method()==='POST' && r.url().startsWith(api+'step-')) requests.push(r.url().split('?')[0].slice(api.length))
  })
  const nodes=()=>page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh))
  const flow=()=>page.evaluate(()=>VE.flowNodes(VE.s).filter(n=>n.stepMesh).map(n=>n.id))
  const untouched=()=>page.evaluate(()=>({
    edges:VE.s.edges,jobs:VE.s.jobs,runs:VE.s.runs,assembly:VE.s.assembly
  }))
  const reopen=async child=>{
    await act('tab:flow:')
    await page.click('[data-fl="graph"]')
    const item=page.locator('[data-nd="'+child.id+'"]')
    assert.equal(await item.count(),1)
    assert.ok((await item.textContent()).includes(child.name))
    await item.press('Enter')
    await waitMesh(child.stepMesh.versions[0].mesh.blob_sha256)
    assert.equal(await page.locator('[data-ve="join:'+child.id+'"]').count(),0)
    await page.click('[data-edit-history] summary')
    assert.match(await page.innerText('[data-edit-history]'),/偏移 2\.5 mm/)
  }
  if(restart){
    const saved=read('step-flow.json')
    assert.deepEqual(await nodes(),saved.nodes)
    const [original,child]=saved.nodes
    assert.deepEqual(await flow(),[child.id])
    await reopen(child)
    await shot('reopened')
    await page.locator('[data-edit-history] button').click()
    await waitMesh(original.stepMesh.versions[0].mesh.blob_sha256)
    assert.deepEqual(requests,[])
    assert.deepEqual(await nodes(),saved.nodes)
    console.log('PASS · Flow 重开改型件、返回原件，无重放、重划或运行')
    return
  }

  const {info,topo}=await mesh(sample('cube'),3)
  assert.ok(Math.abs(info.volume_mm3-1000)<1e-5)
  const [original]=await nodes(),prior=await untouched()
  await page.click('[data-step-edit]')
  // 以实际法向选中 +X 端面，面号随导入版本变化。
  const pick=page.locator('[data-edit-face]')
  await pick.waitFor()
  for(const face of topo.faces){
    await pick.selectOption(String(face.id))
    if((await page.innerText('[data-edit-measure]')).includes('外法线 (1, 0, 0)')) break
  }
  assert.match(await page.innerText('[data-edit-measure]'),/外法线 \(1, 0, 0\)/)
  await page.fill('[data-edit-offset]','2.5')
  const edited=page.waitForResponse(api+'step-edit')
  await page.click('[data-edit-run]')
  const receipt=await (await edited).json()
  assert.equal(receipt.status,'completed')
  assert.ok(Math.abs(receipt.after.volume_mm3-1250)<1e-5)
  await page.click('[data-edit-use]')
  const meshed=page.waitForResponse(r=>r.url().startsWith(api+'step-mesh?'))
  await page.click('#step-generate')
  const updated=await (await meshed).json()
  await waitMesh(updated.mesh_sha256)
  assert.equal(updated.input_sha256,receipt.step_sha256)
  assert.ok(Math.abs(updated.volume_mm3-1250)<1e-5)
  const [,copy]=await nodes()
  assert.ok(copy.standalone && copy.id!==original.id)
  assert.equal(copy.stepEdit.source_id,original.id)
  assert.deepEqual(await flow(),[])

  await act('join:'+copy.id)
  await page.selectOption('#vobj','engine')
  await flush()
  await shot('attach')
  // 模拟服务明确拒绝，然后对同一工作页再次提交，不能遗留半挂接或重复实例。
  await page.route(api+'session',route=>route.fulfill({status:422,json:{detail:'模拟保存失败'}}),{times:1})
  await page.click('#vattach')
  await page.waitForSelector('#vattach:enabled')
  assert.deepEqual(await nodes(),[original,copy])
  assert.deepEqual(await flow(),[])
  await page.evaluate(()=>{const b=document.getElementById('vattach');b.click();b.click()})
  await page.waitForSelector('#vattach',{state:'detached'})
  await flush()
  await page.evaluate(id=>VE.actions.join(id),copy.id)
  assert.equal(await page.locator('#vattach').count(),0)
  assert.deepEqual(await flow(),[copy.id])
  const child={...copy,parent:'engine',standalone:false}
  assert.deepEqual(await nodes(),[original,child])
  assert.deepEqual(await untouched(),prior)
  await reopen(child)
  assert.equal(sha(readFileSync(join(work,'step-mesh',info.mesh_id,'input.step'))),info.input_sha256)
  assert.deepEqual(requests,['step-mesh','step-edit','step-mesh'])
  save('step-flow.json',{nodes:await nodes(),requests})
  await backup()
  console.log('PASS · +X 偏移 2.5 mm，体积 1000 → 1250 mm³，保存拒绝回滚、连击只挂接一次')
},0).catch(e=>{console.error(e);process.exitCode=1})
