'use strict'
// AC-020 · 从已登记网格定位带孔端面，检查独立副本、参数重放和原件。加入 Flow 另验。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {scenario,api,work,read,save,sha,sample}=require('./v1-geometry.cjs')
const file=sample('plate-hole')
const area=40*20-16*Math.PI
const close=(n,expected)=>assert.ok(Math.abs(n-expected)<1e-4,n+' ≠ '+expected)
const checkVector=(values,expected)=>{
  assert.equal(values.length,expected.length)
  values.forEach((n,i)=>close(n,expected[i]))
}

// 按 C3D10 单元侧重新找顶面，不沿用原网格的面号。圆柱半径检查角点，直边中点位于弦上。
function plate(info,height) {
  const bytes=(name,digest)=>{
    const data=readFileSync(join(work,'step-mesh',info.mesh_id,name))
    assert.equal(sha(data),digest)
    return data
  }
  bytes('input.step',info.input_sha256)
  const inp=bytes('mesh.inp',info.mesh_sha256).toString()
  const topo=JSON.parse(bytes('topology.json',info.topology_sha256))
  assert.equal(topo.mesh_sha256,info.mesh_sha256)
  assert.equal(info.element_type,'C3D10')
  assert.equal(info.solids,1)
  close(info.volume_mm3,area*height)
  const nodes=new Map(),elements=new Map()
  let table
  for(const line of inp.trim().split(/\r?\n/)) {
    if(line.startsWith('*')) {table=line.startsWith('*NODE')?nodes:elements;continue}
    const [id,...row]=line.split(',').map(Number)
    table.set(id,row)
  }
  const sides=[[0,1,2,4,5,6],[0,1,3,4,8,7],[1,2,3,5,9,8],[0,2,3,6,9,7]]
  const points=(face,count)=>face.sides.flatMap(([id,s])=>
    sides[s-1].slice(0,count).map(k=>nodes.get(elements.get(id)[k])))
  const top=topo.faces.filter(f=>f.kind==='Plane' && f.sides.length &&
    points(f,6).every(p=>Math.abs(p[2]-height)<1e-6))
  assert.equal(top.length,1)
  const walls=topo.faces.filter(f=>f.kind==='Cylinder')
  const hole=walls.flatMap(f=>points(f,3))
  assert.ok(hole.length)
  for(const [x,y] of hole) close(Math.hypot(x-20,y-10),4)
  const z=hole.map(p=>p[2])
  close(Math.min(...z),0)
  close(Math.max(...z),height)
  return {face:top[0].id,wall:walls[0].id}
}

function checkPreview(data,source,face,outward) {
  assert.equal(data.status,'completed')
  for (const key of ['mesh_id','input_sha256','mesh_sha256','topology_sha256'])
    assert.equal(data[key],source[key])
  const metrics=(m,z)=>{
    assert.equal(m.solids,1)
    checkVector(m.bounds_mm,[0,0,0,40,20,z])
    close(m.volume_mm3,area*z)
  }
  metrics(data.before,6)
  let previous=data.before,hash=source.input_sha256,z=6
  assert.deepEqual(data.steps.map(s=>s.offset_mm),[outward,-1])
  for(const step of data.steps) {
    assert.equal(step.operation,'offset')
    assert.equal(step.face_id,face)
    assert.equal(step.status,'done')
    assert.deepEqual(step.before,previous)
    assert.equal(step.input_sha256,hash)
    assert.equal(step.selection.body,1)
    checkVector(step.selection.normal,[0,0,1])
    checkVector(step.selection.center_mm,[20,10,z])
    close(step.selection.area_mm2,area)
    z+=step.offset_mm
    metrics(step.after,z)
    previous=step.after
    hash=step.output_sha256
    assert.match(hash,/^[a-f0-9]{64}$/)
  }
  assert.deepEqual(data.after,previous)
  assert.equal(data.step_sha256,hash)
  assert.equal(sha(Buffer.from(data.step_base64,'base64')),hash)
  assert.notEqual(hash,source.input_sha256)
}

scenario('step-edit',async({page,act,mesh,waitMesh,shot,restart,backup})=>{
  page.setDefaultTimeout(75000)
  const state=()=>page.evaluate(()=>JSON.parse(JSON.stringify(VE.s.nodes.filter(n=>n.stepMesh))))
  const calls=[]
  page.on('request',r=>{
    if(r.method()==='POST' && r.url().startsWith(api) && /^(step-|models|surface-models)/.test(r.url().slice(api.length)))
      calls.push(r.url().slice(api.length).split('?')[0])
  })
  const face=i=>page.locator('[data-edit-face]').nth(i)
  const offset=i=>page.locator('[data-edit-offset]').nth(i)
  const use=page.locator('[data-edit-use]')
  const run=async()=>{
    const waiting=page.waitForResponse(api+'step-edit')
    await page.click('[data-edit-run]')
    const response=await waiting,data=await response.json()
    assert.ok(response.ok(),data.detail)
    await page.locator('[data-edit-run]:enabled').waitFor()
    return data
  }
  const open=async()=>{
    await page.click('[data-step-edit]')
    await page.locator('[data-edit-stage] canvas').waitFor()
    assert.ok(await use.isDisabled())
  }
  if(restart) {
    const {nodes,source,derived}=read('step-edit.json')
    assert.deepEqual(await state(),nodes)
    await act('plus')
    await act('import')
    await page.locator('.vm-recent [data-ve="stepMesh:'+nodes[0].id+'"]').click()
    await waitMesh(source.mesh_sha256)
    const original=plate(source,6)
    await open()
    await page.selectOption('[data-edit-plan]','0')
    for(const [i,value] of ['3','-1'].entries()) {
      assert.equal(await face(i).inputValue(),String(original.face))
      assert.equal(await offset(i).inputValue(),value)
    }
    assert.ok(await use.isDisabled())
    assert.deepEqual(calls,[])
    await shot('history')
    await page.setViewportSize({width:720,height:900})
    await page.locator('[data-edit-stage] canvas').waitFor()
    await shot('narrow')
    await page.setViewportSize({width:1440,height:900})
    await offset(0).fill('4')
    const changed=await run()
    checkPreview(changed,source,original.face,4)
    assert.notEqual(changed.step_sha256,derived.input_sha256)
    assert.deepEqual(calls,['step-edit'])
    assert.deepEqual(await state(),nodes)
    await shot('modified')
    save('step-edit-modified.json',{calls,changed})
    console.log('PASS · 重启保留历史，无自动重放。显式修改首步后从原件重放至 9 mm，未登记预览')
    return
  }

  const {info:source}=await mesh(file,3,2)
  const original=plate(source,6)
  const initial=await state()
  await open()
  await face(0).selectOption(String(original.wall))
  assert.ok(await page.isDisabled('[data-edit-run]'))
  assert.match(await page.innerText('[data-edit-error]'),/平面|曲面|孔壁/)
  // 从俯视图点在孔口左侧的材料上，用 INP 单元侧核对实际拾取的 CAD 面号。
  const stage=page.locator('[data-edit-stage]')
  await stage.getByRole('button',{name:'俯视'}).click()
  const canvas=stage.locator('canvas')
  const {width,height}=await canvas.boundingBox()
  await canvas.click({position:{x:width/2-.2*Math.min(width,height),y:height/2}})
  assert.equal(await face(0).inputValue(),String(original.face))
  const measure=page.locator('[data-edit-measure]')
  assert.match(await measure.innerText(),/测量值.*只读/)
  assert.ok((await measure.innerText()).includes('F'+original.face))
  assert.equal(await measure.evaluate(el=>el.matches(':read-write') || !!el.querySelector(':read-write')),false)
  await shot('picked')
  await offset(0).fill('0')
  if(await page.isEnabled('[data-edit-run]')) await page.click('[data-edit-run]')
  assert.match(await page.innerText('[data-edit-error]'),/偏移距离|非零/)
  assert.ok(await use.isDisabled())
  assert.deepEqual(calls,['step-mesh'])
  await offset(0).fill('3')
  await page.click('[data-edit-add]')
  await face(1).selectOption(String(original.face))
  await offset(1).fill('-10')
  const blocked=await run()
  assert.equal(blocked.status,'blocked')
  assert.deepEqual(blocked.steps.map(s=>s.status),['done','failed'])
  for(const key of ['after','step_base64','step_sha256']) assert.equal(blocked[key],null)
  assert.ok(await use.isDisabled())
  assert.match(await page.innerText('[data-edit-error]'),/第\s*2\s*步失败/)
  assert.deepEqual(await state(),initial)
  await shot('blocked')
  await offset(1).fill('-1')
  const good=await run()
  checkPreview(good,source,original.face,3)
  assert.ok(await use.isEnabled())
  const summary=await page.innerText('[data-edit-summary]')
  assert.match(summary,/mm³/)
  const sizes=Array.from(summary.matchAll(/([\d.]+) × ([\d.]+) × ([\d.]+) mm/g),m=>m.slice(1).map(Number))
  checkVector(sizes[0],[40,20,6])
  checkVector(sizes[1],[40,20,8])
  await shot('preview')
  await offset(0).fill('4')
  assert.ok(await use.isDisabled())
  await page.click('[data-edit-undo]')
  assert.equal(await offset(0).inputValue(),'3')
  assert.ok(await use.isDisabled())
  assert.equal((await run()).step_sha256,good.step_sha256)
  await use.click()
  await page.selectOption('[name=sizing]','manual')
  await page.fill('[name=length]','0.003')
  await page.selectOption('[name=order]','2')
  const waiting=page.waitForResponse(r=>r.url().startsWith(api+'step-mesh?'))
  await page.click('#step-generate')
  const response=await waiting,derived=await response.json()
  assert.ok(response.ok(),derived.detail)
  await waitMesh(derived.mesh_sha256)
  assert.equal(derived.input_sha256,good.step_sha256)
  const result=plate(derived,8)
  assert.equal(sha(readFileSync(file)),source.input_sha256)
  assert.deepEqual(plate(source,6),original)
  const nodes=await state()
  assert.deepEqual(nodes.slice(0,-1),initial)
  const child=nodes.at(-1)
  assert.equal(child.stepEdit.source_id,initial[0].id)
  assert.equal(child.stepEdit.step_sha256,derived.input_sha256)
  assert.deepEqual(child.stepEdit.steps,good.steps)
  assert.ok(!child.stepEdit.step_base64 && !child.stepMesh.versions[0].support)
  assert.deepEqual(calls,['step-mesh','step-edit','step-edit','step-edit','step-mesh'])
  await shot('derived')
  save('step-edit.json',{source,derived,original,result,blocked,nodes,calls})
  await backup()
  console.log('PASS · 带孔板 6 → 9 → 8 mm，压穿阻断，回读与重划后孔径 8 mm、通高 8 mm，源件及网格未改')
},0).catch(e=>{console.error(e);process.exitCode=1})
