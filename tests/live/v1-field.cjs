'use strict'
// AC-006、AC-035、AC-052 · 同网格三次不同载荷。在浏览器对照 FRD 原始列，串档须停止显示。
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,api,work,read,save,sample,sha}=require('./v1-geometry.cjs')
const endpoint=api+'statics/'
const close=(a,b,tol=1e-8)=>assert.ok(Number.isFinite(a)&&Math.abs(a-b)<=tol,`${a} ≠ ${b} ± ${tol}`)
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms))

async function request(path,body) {
  const response=await fetch(endpoint+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
  const json=await response.json()
  assert.ok(response.ok,JSON.stringify(json.detail))
  return json
}

function rawRows(file,section,count) {
  const rows=new Map()
  let active=false
  for (const line of file.split(/\r?\n/)) {
    if (line.startsWith(' -4')) active=line.split(/\s+/)[2]===section
    if (line.startsWith(' -3')) active=false
    if (!active||!line.startsWith(' -1')) continue
    const n=Number(line.slice(3,13))
    assert.ok(n>0&&!rows.has(n))
    const values=Array.from({length:count},(_,j)=>Number(line.slice(13+12*j,25+12*j)))
    assert.ok(values.every(Number.isFinite))
    rows.set(n,values)
  }
  return rows
}

async function verify(job,force) {
  const run=join(work,'statics-jobs',job.job_id,'run')
  const model=job.model
  assert.equal(job.status,'completed',job.message)
  assert.equal(sha(readFileSync(join(run,'mod.inp'))),job.input_sha256)
  const raw=readFileSync(join(run,'mod.frd'))
  const disp=rawRows(raw.toString('ascii'),'DISP',3),stress=rawRows(raw.toString('ascii'),'STRESS',6)
  const envelope=await request('jobs/'+job.job_id+'/field')
  const f=envelope.field
  assert.equal(f.nodes,model.nodes)
  assert.equal(disp.size,f.nodes)
  assert.equal(stress.size,f.nodes)
  for (const key of ['run_id','job_id','mesh_id','input_sha256','model_id']) assert.equal(envelope[key],job[key])
  for (const h of [envelope.frd_sha256,f.frd_sha256,job.results.frd_sha256,job.outputs_sha256['mod.frd']]) assert.equal(h,sha(raw))
  for (let i=0;i<f.nodes;i++) {
    const n=f.points[i][0]
    assert.equal(n,i+1)
    assert.deepEqual(f.displacement_mm[i],disp.get(n))
    assert.deepEqual(f.stress_mpa[i],stress.get(n))
    const [x,y,z,xy,yz,zx]=stress.get(n)
    const vm=Math.sqrt(((x-y)**2+(y-z)**2+(z-x)**2)/2+3*(xy**2+yz**2+zx**2))
    close(f.mises_mpa[i],vm)
  }
  const reaction=job.results.reaction_n
  close(reaction[0],-force,.25)
  close(job.results.strain_energy_j,force**2/4e7,.001)
  const ends=f.points.filter(p=>Math.abs(p[1]-1000)<1e-6)
  assert.ok(ends.length>2)
  for (const [n] of ends) close(disp.get(n)[0],force/20000,.0001)
  // 由远离约束与加载端的原始张量核对轴应力。
  const probe=f.points.find(p=>Math.abs(p[1]-500)<15)
  close(stress.get(probe[0])[0],force/100,.02)
  return {job,force,probe:probe[0],end:ends[0][0],envelope}
}

async function launch(meshId,c,force) {
  const spec={mesh_id:meshId,candidate_sha256:c.candidate_sha256,young_mpa:200000,poisson:0,
    support_faces:[1],confirmed:true,loads:[force<0?{kind:'pressure',faces:[2],pressure_mpa:-force/100}:
      {kind:'force',faces:[2],force_n:[force,0,0]}]}
  assert.deepEqual(await request('validate',spec),spec)
  const model=await request('preflight',spec)
  assert.deepEqual(model.settings,spec)
  const path='models/'+model.model_id+'/jobs'
  const sent=await request(path,{request_id:crypto.randomUUID()})
  let job=sent
  for (let i=0;i<160&&['running','queued'].includes(job.status);i++) {
    await delay(350)
    job=await request('jobs/'+sent.job_id)
  }
  assert.deepEqual(job.model,model)
  assert.deepEqual(await request(path,{request_id:sent.request_id}),job)
  return verify(job,force)
}

scenario('field',async({mesh,page,act,shot,restart,flush})=>{
  const cases=[]
  if (!restart) {
    const {info}=await mesh(sample('statics-bar'),10,2)
    const c=await request('candidates',{mesh_id:info.mesh_id})
    for (const force of [10000,5000,-10000]) cases.push(await launch(info.mesh_id,c,force))
    assert.equal(new Set(cases.map(x=>x.job.input_sha256)).size,3)
    save('field.json',cases.map(({job,force})=>({job,force})))
  } else {
    for (const {job,force} of read('field.json')) {
      assert.deepEqual(await request('jobs/'+job.job_id),job)
      cases.push(await verify(job,force))
    }
  }
  const data=await request('jobs')
  assert.equal(data.jobs.length,3)
  const key=job=>'staticResult:'+job.job_id+'~'+job.run_id
  const navigate=async job=>{
    await page.goto(process.env.V1_URL+'#'+key(job).replace(':','/'))
    return page.locator('.vs-result')
  }
  const readValue=async (root,field,n,expected,unit)=>{
    await root.locator('[name=field]').selectOption(field)
    await root.locator('[name=node]').fill(String(n))
    await root.locator('[data-probe]').click()
    const summary=await root.locator('[data-probe-value] > [title]').innerText()
    assert.ok(summary.includes(' = '+Number(expected.toPrecision(6))+' '+unit),summary)
    const value=await root.locator('[data-probe-raw]').textContent()
    assert.ok(value.startsWith('N'+n+' · '+field+' = ')&&value.endsWith(' '+unit),value)
    close(Number(value.split(' = ')[1].split(' ')[0]),expected)
  }
  for (const [i,{job,probe,end,envelope}] of cases.entries()) {
    const root=await navigate(job)
    await root.locator('.vs-run').filter({hasText:job.run_id}).waitFor()
    await root.locator('canvas').first().waitFor()
    await readValue(root,'Ux',end,envelope.field.displacement_mm[end-1][0],'mm')
    await readValue(root,'Sxx',probe,envelope.field.stress_mpa[probe-1][0],'MPa')
    await readValue(root,'Mises',probe,envelope.field.mises_mpa[probe-1],'MPa')
    assert.match(await root.locator('[data-legend]').innerText(),/均匀/)
    if (!restart) await shot('run-'+i)
  }
  // 将另一张有效票据的场响应返回给第一张票据，确认只读页不借用它。
  const first=cases[0].job
  const target=endpoint+'jobs/'+first.job_id+'/field'
  const workspace=await page.evaluate(()=>VE.session.workspace)
  await page.route(target,route=>route.fulfill({json:cases[1].envelope,
    headers:{'X-VE-Workspace':workspace}}))
  await navigate(first)
  await page.locator('.ve-view[role=alert]').filter({hasText:'原始场与本次运行'}).waitFor()
  assert.equal(await page.locator('.vs-result').count(),0)
  await page.unroute(target)
  await act('tab:flow:')
  await flush()
  assert.deepEqual(await request('jobs'),data)
  console.log('PASS ·',restart?'重启':'实算','同版三工况，逐节点位移、应力、Mises、探针及串档阻断',cases.map(x=>x.job.run_id))
},0).catch(error=>{console.error(error);process.exitCode=1})
