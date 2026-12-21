'use strict'
// AC-032 · 同源拉杆，独立工作页与静力票据。网格只在导入与 B 加密时生成。
const assert=require('node:assert/strict')
const {readFileSync,readdirSync,statSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,api,work,read,save,sample,sha}=require('./v1-geometry.cjs')

const label='mesh-reuse',endpoint=api+'statics/',dir=join(work,'step-mesh')
const close=(x,y,tol)=>assert.ok(Number.isFinite(x)&&Math.abs(x-y)<=tol,x+' ≠ '+y+' ± '+tol)
const json=x=>JSON.parse(JSON.stringify(x))
const file=name=>sha(readFileSync(name))
const get=async path=>{
  const r=await fetch(endpoint+path)
  assert.equal(r.status,200)
  return r.json()
}
function receipt(id) {
  return Object.fromEntries(['input.step','mesh.inp','topology.json','summary.json','summary.sha256'].map(name=>{
    const p=join(dir,id,name)
    return [name,{sha256:file(p),mtime_ns:String(statSync(p,{bigint:true}).mtimeNs)}]
  }))
}

async function measure(job,force) {
  const run=join(work,'statics-jobs',job.job_id,'run')
  assert.equal(job.status,'completed',job.message)
  assert.equal(file(join(run,'mod.inp')),job.input_sha256)
  const raw=readFileSync(join(run,'mod.frd')),envelope=await get('jobs/'+job.job_id+'/field'),f=envelope.field
  for (const k of ['job_id','run_id','model_id','mesh_id','input_sha256']) assert.equal(envelope[k],job[k])
  for (const hash of [job.outputs_sha256['mod.frd'],job.results.frd_sha256,f.frd_sha256,envelope.frd_sha256])
    assert.equal(hash,sha(raw))
  // 从原始 FRD 的固定宽度 DISP 列读取 X 位移，端面按 X=1000 mm 定位。
  let active=false
  const ux=new Map()
  for (const line of raw.toString('ascii').split(/\r?\n/)) {
    if (line.startsWith(' -4')) active=line.split(/\s+/)[2]==='DISP'
    if (line.startsWith(' -3')) active=false
    if (active&&line.startsWith(' -1')) {
      const node=Number(line.slice(3,13))
      assert.ok(!ux.has(node))
      ux.set(node,Number(line.slice(13,25)))
    }
  }
  assert.equal(ux.size,job.model.nodes)
  const end=f.points.filter(p=>Math.abs(p[1]-1000)<1e-6).map(p=>p[0])
  assert.ok(end.length>=3)
  for (const [id] of f.points) assert.equal(f.displacement_mm[id-1][0],ux.get(id))
  const displacement=end.reduce((sum,id)=>sum+ux.get(id),0)/end.length
  close(displacement,force/20000,.005*force/20000)
  close(job.results.reaction_n[0],-force,force*.001)
  close(job.results.strain_energy_j,force**2/4e7,force**2/4e9)
  assert.ok(job.results.balance_error<=.001)
  return {force_n:force,mean_ux_mm:displacement,end_nodes:end,reaction_x_n:job.results.reaction_n[0],
    energy_j:job.results.strain_energy_j,frd_sha256:sha(raw)}
}

// 同一拉杆的两个验收场景共用真实工作页、冻结票据和 FRD 读回。
function barWorkspace({page,act,waitMesh,shot,flush},name) {
  const root=page.locator('.vs-statics')
  const click=k=>root.locator('[data-s="'+k+'"]').click()
  const field=k=>root.locator('[name="'+k+'"]')
  const fill=(k,v)=>field(k).fill(String(v))
  const cases=async()=>json(await page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh).map(({id,name,meshCaseOf,stepMesh})=>({id,name,meshCaseOf,stepMesh}))))
  const current=async id=>(await cases()).find(n=>n.id===id)
  const pageName=()=>page.evaluate(()=>VE.s.active)
  const post=async(path,action)=>{
    const pending=page.waitForResponse(r=>r.url()===endpoint+path&&r.request().method()==='POST',{timeout:90000})
    await action()
    const r=await pending,data=await r.json()
    assert.equal(r.status(),200,data.detail)
    return data
  }
  const showMesh=async(id,info)=>{
    await act('tab:stepMesh:'+id)
    await waitMesh(info.mesh_sha256)
    assert.equal(await pageName(),'stepMesh:'+id)
    assert.equal(await page.textContent('[data-topology-hash]'),info.topology_sha256)
  }
  const showStatics=async(id,info)=>{
    const candidate=await post('candidates',()=>page.click('[data-open-statics]'))
    await root.locator('.s-tree [data-item=root]').waitFor()
    assert.equal(await pageName(),'statics:'+id)
    assert.equal(candidate.mesh_sha256,info.mesh_sha256)
    return candidate
  }
  const results=async(job,title)=>{
    await click('results')
    await root.locator('[data-s="refresh"]').waitFor()
    if (job) await root.locator('[data-result-job="'+job.job_id+'"]').waitFor()
    const ids=await root.locator('[data-result-job]').evaluateAll(rows=>rows.map(b=>b.dataset.resultJob))
    assert.deepEqual(ids,job?[job.job_id]:[],title+' 的记录必须与生效工况一致')
    await shot(title)
  }
  async function configure(force,steel=false) {
    await click('material')
    if (steel) {
      await click('library')
      await page.fill('[aria-label="搜索材料"]','结构钢')
      await page.locator('[name=elastic_only]').uncheck()
      await page.click('[data-lib-use]')
      assert.equal(await field('young_mpa').inputValue(),'205000')
    }
    await fill('young_mpa',200000)
    await fill('poisson',0)
    await click('apply')
    await click('support')
    await field('face').selectOption('1')
    await click('apply')
    await click('add-load')
    await field('kind').selectOption('force')
    await field('face').selectOption('2')
    for (const axis of ['x','y','z']) await fill('force_'+axis,axis==='x'?force:0)
    await click('apply')
    await click('run')
  }
  async function submit({id,info,force,key,candidate,index=0,material}) {
    assert.equal(candidate.mesh_sha256,info.mesh_sha256)
    assert.equal(await pageName(),'statics:'+id)
    assert.equal(await field('reviewed').isChecked(),false)
    assert.ok(await root.locator('[data-preflight-statics]').isDisabled())
    assert.equal(await root.locator('.s-issue').count(),0)
    await field('reviewed').check()
    const spec=await post('validate',()=>root.locator('[data-validate-statics]').click())
    await root.locator('[data-preflight-statics]:enabled').waitFor()
    await flush()
    const settings=(await current(id)).stepMesh.versions[index].statics
    const properties=material?{materials:[material]}:{young_mpa:200000,poisson:0}
    assert.deepEqual(settings,{mesh_id:info.mesh_id,candidate_sha256:candidate.candidate_sha256,...properties,
      support_faces:[1],loads:[{kind:'force',faces:[2],force_n:[force,0,0]}]})
    assert.deepEqual(spec,{...settings,confirmed:true})
    const model=await post('preflight',()=>root.locator('[data-preflight-statics]').click())
    assert.deepEqual(model.settings,spec)
    assert.equal(model.mesh_id,info.mesh_id)
    assert.equal(model.mesh_sha256,info.mesh_sha256)
    await page.locator('#ccx-confirm').waitFor()
    await shot('freeze-'+key)
    const ticket=await post('models/'+model.model_id+'/jobs',()=>page.click('#ccx-confirm'))
    const row=page.locator('[data-real-job="'+ticket.job_id+'"]')
    await row.and(page.locator(':is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])')).waitFor({timeout:85000})
    const job=await get('jobs/'+ticket.job_id)
    assert.deepEqual(job.model,model)
    assert.equal(job.ticket_id,ticket.ticket_id)
    if (await page.evaluate(()=>VE.jobsShown)) await act('jobs')
    const measured=await measure(job,force)
    await results(job,'result-'+key)
    console.log('PASS',name,key,job.run_id,force,'N',measured.mean_ux_mm,'mm')
    return json({id,job,measured})
  }
  return {root,click,field,cases,current,pageName,post,showMesh,showStatics,results,configure,submit}
}

module.exports={barWorkspace,get,measure,receipt}
if (require.main===module) scenario(label,async ctx=>{
  const {page,mesh,waitMesh,shot,flush,submits,restart,backup}=ctx
  const {root,click,cases,current,pageName,showMesh,showStatics,results,configure,submit}=barWorkspace(ctx,label)
  const generate=[],checks=[]
  const nameB='工况 B · 5000 N'
  page.on('request',r=>{
    const url=new URL(r.url())
    if (r.method()==='POST'&&url.origin+url.pathname===api+'step-mesh')
      generate.push({settings:Object.fromEntries(url.searchParams),input_sha256:sha(r.postDataBuffer())})
  })
  function count(phase,total) {
    const ids=readdirSync(dir).filter(k=>/^[a-f0-9]{64}$/.test(k)).sort()
    checks.push({phase,generation_requests:generate.length,directories:ids,job_requests:submits.length})
    assert.equal(generate.length,restart?0:total,phase)
    assert.equal(ids.length,total,phase)
  }
  async function solve(id,info,force,key) {
    const candidate=await showStatics(id,info)
    if (key==='B') await results(null,'B-unassigned')
    await configure(force)
    return submit({id,info,force,key,candidate})
  }
  async function inspect(log) {
    const {a,b,original,refined,nodes}=log
    assert.deepEqual(await cases(),nodes)
    for (const {id,job,measured} of [a,b]) {
      assert.deepEqual(json(await get('jobs/'+job.job_id)),job)
      assert.deepEqual(json(await measure(job,measured.force_n)),measured)
      await showMesh(id,id===a.id?original:refined)
      if (id===b.id) {
        await showStatics(id,refined)
        await results(null,'refined-empty')
        await showMesh(id,refined)
        await page.click('[data-mesh-index="0"]')
        await waitMesh(original.mesh_sha256)
      }
      await showStatics(id,original)
      await click('run')
      assert.ok(await root.locator('[data-preflight-statics]').isDisabled())
      await results(job,'restart-'+id)
      await root.locator('[data-result-job="'+job.job_id+'"]').click()
      const result=page.locator('.vs-result')
      await result.locator('.vs-run').filter({hasText:job.run_id}).waitFor()
      await result.locator('canvas').waitFor()
      assert.equal(await result.locator('[data-preflight-statics],#ccx-confirm').count(),0)
      await shot('field-'+id)
    }
    await showMesh(b.id,original)
    await page.click('[data-mesh-index="1"]')
    await waitMesh(refined.mesh_sha256)
    await flush()
    assert.deepEqual(await cases(),nodes)
    assert.deepEqual(receipt(original.mesh_id),log.original_receipt)
    assert.deepEqual(receipt(refined.mesh_id),log.refined_receipt)
    assert.equal((await get('jobs')).jobs.length,2)
  }
  if (restart) {
    const log=read(label+'.json')
    count('重启',2)
    await inspect(log)
    count('重启后原版与加密版核对',2)
    assert.equal(file(join(work,label+'.zip')),log.backup_sha256)
    save(label+'-restart.json',{checks,generate,submits})
    console.log('PASS',label,'重启后两工作页与票据隔离，无重新划分、无重派')
    return
  }

  const {info:original}=await mesh(sample('statics-bar'),10,1)
  const original_receipt=receipt(original.mesh_id)
  count('首次划分',1)
  const [first]=await cases()
  const a=await solve(first.id,original,10000,'A')
  const before=await current(a.id)
  await showMesh(a.id,original)
  await page.click('[data-reuse-mesh]')
  await page.fill('#mesh-case-name',first.name)
  await page.click('[data-create-mesh-case]')
  await page.locator('form:has(#mesh-case-name) [role=alert]').filter({hasText:'未使用的工况名称'}).waitFor()
  assert.deepEqual(await cases(),[before])
  await page.fill('#mesh-case-name',nameB)
  await shot('create')
  await page.click('[data-create-mesh-case]')
  await page.waitForFunction(id=>VE.s.active.startsWith('stepMesh:')&&VE.s.active!=='stepMesh:'+id,a.id)
  await waitMesh(original.mesh_sha256)
  const copies=await cases()
  assert.equal(copies.length,2)
  const second=copies.find(n=>n.id!==a.id)
  assert.equal(second.name,nameB)
  assert.equal(second.meshCaseOf,a.id)
  assert.equal(await pageName(),'stepMesh:'+second.id)
  assert.deepEqual(second.stepMesh.source,before.stepMesh.source)
  assert.equal(second.stepMesh.versions.length,1)
  const initial=second.stepMesh.versions[0]
  assert.equal(initial.mesh_id,original.mesh_id)
  assert.equal(initial.mesh.blob_sha256,original.mesh_sha256)
  assert.equal(initial.topology.blob_sha256,original.topology_sha256)
  assert.ok(!Object.hasOwn(initial,'statics'))
  await shot('reuse')
  count('B 复用 A 网格',1)
  const b=await solve(second.id,original,5000,'B')
  for (const k of ['job_id','ticket_id','request_id','run_id','input_sha256','model_id'])
    assert.notEqual(a.job[k],b.job[k],k)
  assert.deepEqual(b.measured.end_nodes,a.measured.end_nodes)
  close(a.measured.mean_ux_mm/b.measured.mean_ux_mm,2,.0001)
  assert.deepEqual(await current(a.id),before)
  const oldB=await current(b.id)
  count('载荷变更与两次独立实算',1)
  await showMesh(b.id,original)
  await page.click('[data-settings]')
  await page.click('#step-generate')
  await page.locator('#step-generate').waitFor({state:'hidden'})
  await waitMesh(original.mesh_sha256)
  assert.deepEqual(await current(b.id),oldB)
  count('B 原样设置',1)
  const {info:refined}=await mesh(null,8,1)
  assert.equal(refined.input_sha256,original.input_sha256)
  for (const k of ['mesh_id','mesh_sha256','topology_sha256']) assert.notEqual(refined[k],original[k],k)
  assert.ok(refined.elements>original.elements&&refined.nodes>original.nodes)
  assert.deepEqual(generate.map(r=>Number(r.settings.size_mm)),[10,8])
  assert.ok(generate.every(r=>r.input_sha256===original.input_sha256))
  count('B 加密',2)
  const updated=await current(b.id)
  assert.equal(updated.stepMesh.selected,1)
  assert.equal(updated.stepMesh.versions.length,2)
  assert.deepEqual(updated.stepMesh.versions[0],oldB.stepMesh.versions[0])
  assert.equal(updated.stepMesh.versions[1].mesh_id,refined.mesh_id)
  assert.ok(!Object.hasOwn(updated.stepMesh.versions[1],'statics'))
  await shot('refined')
  // 两个已有尺寸来回切换时，直接打开相应版本，保留各版本自己的工况。
  for (const [index,info] of [original,refined].entries()) {
    await page.click('[data-settings]')
    await page.fill('[name=length]',String(info.size_mm/1000))
    await page.click('#step-generate')
    await page.locator('#step-generate').waitFor({state:'hidden'})
    await waitMesh(info.mesh_sha256)
    assert.deepEqual(await current(b.id),{...updated,stepMesh:{...updated.stepMesh,selected:index}})
    count('B 按尺寸打开已有版本 '+info.size_mm+' mm',2)
  }
  await showMesh(a.id,original)
  await showStatics(a.id,original)
  await results(a.job,'A-after-B')
  assert.deepEqual(await current(a.id),before)
  assert.deepEqual(receipt(original.mesh_id),original_receipt)
  assert.equal((await get('jobs')).jobs.length,2)
  const nodes=await cases()
  await backup()
  count('备份',2)
  save(label+'.json',{a,b,nodes,original,refined,original_receipt,refined_receipt:receipt(refined.mesh_id),checks,
    generate,submits,backup_sha256:file(join(work,label+'.zip'))})
  console.log('PASS',label,'一次划分，两种载荷，位移比',a.measured.mean_ux_mm/b.measured.mean_ux_mm,
    '加密后新版本',refined.elements,'单元，旧版本',original.elements)
},2).catch(error=>{console.error(error);process.exitCode=1})
