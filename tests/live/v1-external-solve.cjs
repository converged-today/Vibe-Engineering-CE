'use strict'
// AC-033 / S01。外部原件只含网格，运行后从磁盘独立读回，不使用前端显示值计算误差。
const assert=require('node:assert/strict')
const {readFileSync,writeFileSync}=require('node:fs')
const {join}=require('node:path')
const {api,scenario,work,read,save,sha}=require('./v1-geometry.cjs')
const label='external-solve'
const close=(a,b,tol)=>assert.ok(Math.abs(a-b)<=tol,a+' ≠ '+b+' ± '+tol)
const mean=xs=>xs.reduce((a,b)=>a+b,0)/xs.length
const get=async path=>{
  const r=await fetch(api+path)
  assert.ok(r.ok)
  return r.json()
}

// 1 m × 0.01 m × 0.01 m。每个立方体沿同一体对角线分为 6 个正向四面体。
function bar() {
  const lines=['*HEADING','S01 - units m','*NODE']
  const cells=[[0,4,5,7],[0,4,7,6],[0,1,3,7],[0,1,7,5],[0,2,6,7],[0,2,7,3]]
  for (let i=0;i<=100;i++) for (let j=0;j<4;j++)
    lines.push([4*i+j+1,i/100,(j%2)/100,(j>>1)/100].join(','))
  lines.push('*ELEMENT,TYPE=C3D4,ELSET=SOLID')
  for (let i=0;i<100;i++) cells.forEach((cell,j)=>{
    lines.push([6*i+j+1,...cell.map(n=>4*i+n+1)].join(','))
  })
  lines.push('*NSET,NSET=LEFT,GENERATE','1,4','*ELSET,ELSET=END','595,596',
    '*SURFACE,NAME=RIGHT,TYPE=ELEMENT','END,S3')
  return lines.join('\n')+'\n'
}

function measure(job,force) {
  const root=join(work,'model-jobs',job.job_id)
  const source=readFileSync(join(root,'source.inp'))
  assert.equal(sha(source),job.input_sha256)
  const output=name=>{
    const bytes=readFileSync(join(root,'run',name))
    assert.equal(sha(bytes),name==='mod.inp'?job.normalized_sha256:job.outputs_sha256[name])
    return bytes.toString('ascii')
  }
  const inp=output('mod.inp'),dat=output('mod.dat'),frd=output('mod.frd')
  assert.match(output('ccx.log'),/Job finished/)
  const started=JSON.parse(readFileSync(join(root,'run','started.json'),'utf8'))
  for (const k of ['job_id','ticket_id','request_id','model_id','input_sha256','normalized_sha256','run_id','pid'])
    assert.equal(started[k],job[k])
  const rows=key=>inp.split(key+'\n')[1].split('*')[0].trim().split('\n').map(r=>r.split(',').map(Number))
  const points=new Map(rows('*NODE,NSET=ALL').map(([n,...p])=>[n,p]))
  const end=x=>[...points.keys()].filter(n=>points.get(n)[0]===x)
  const left=end(0),right=end(1000)
  assert.equal(left.length,4)
  assert.equal(right.length,4)
  assert.deepEqual(rows('*BOUNDARY'),left.flatMap(n=>[1,2,3].map(d=>[n,d,d])))
  assert.deepEqual(rows('*ELASTIC'),[[200000,0]])
  if (!force) {
    assert.deepEqual(rows('*DENSITY'),[[8e-9]])
    assert.ok(!inp.includes('*CLOAD'))
    const table=dat.split('(CYCLES/TIME')[1].split('P A R T I C I P A T I O N')[0]
    const hz=table.split(/\r?\n/).slice(1).filter(s=>s.trim()).map(row=>+row.trim().split(/\s+/)[3])
    assert.deepEqual(hz,job.frequencies_hz)
    const frames=frd.split(/\r?\n/).filter(l=>l.trimStart().startsWith('100CL'))
    assert.equal(frames.length,3)
    frames.forEach((l,i)=>close(+l.slice(12,24),hz[i],hz[i]*6e-6))
    assert.ok(hz.every(x=>x>0))
    return {frequencies_hz:hz}
  }
  const raw=frd.split(/ -4\s+DISP/)[1].split(/\r?\n/).filter(s=>s.startsWith(' -1'))
  const ux=new Map(raw.map(l=>[+l.slice(3,13),+l.slice(13,25)]))
  assert.equal(ux.size,404)
  const mean_ux_mm=mean(right.map(n=>ux.get(n)))
  close(mean_ux_mm,force/20000,.005*force/20000)
  close(job.max_displacement,mean_ux_mm,mean_ux_mm*.005)
  const vectors=dat.split('forces (fx,fy,fz)')[1].trim().split(/\r?\n/).slice(1).filter(s=>s.trim())
  const reaction_n=[0,0,0]
  for (const row of vectors) {
    const [id,...xyz]=row.trim().split(/\s+/).map(Number)
    if (left.includes(id)) xyz.forEach((v,i)=>{reaction_n[i]+=v})
  }
  reaction_n.forEach((v,i)=>{
    close(v,job.reaction_force[i],force*1e-10)
    close(v,i?0:-force,force*.001)
  })
  // 各单元含一条平行 X 的边。线性四面体的该边斜率即单元内 ∂ux/∂x，ν=0 时 σxx=E·∂ux/∂x。
  const middle=[]
  for (const [, ...cell] of rows('*ELEMENT,TYPE=C3D4,ELSET=EM1')) {
    if (!cell.every(n=>Math.abs(points.get(n)[0]-500)<=10)) continue
    const pair=cell.flatMap(a=>cell.map(b=>[a,b])).find(([a,b])=>{
      const [x,y,z]=points.get(a),[u,v,w]=points.get(b)
      return u>x && v===y && w===z
    })
    const [a,b]=pair
    const stress=200000*(ux.get(b)-ux.get(a))/(points.get(b)[0]-points.get(a)[0])
    close(stress,force/100,force/100*.005)
    middle.push(stress)
  }
  assert.equal(middle.length,12)
  // 两片等面积三角形，公共对角线两端各分得 P/3，其余两点各得 P/6。
  const loads=rows('*CLOAD')
  assert.deepEqual(loads.map(r=>r[0]),right)
  let energy_j=0
  for (const [n,dof,f] of loads) {
    const [,y,z]=points.get(n)
    assert.equal(dof,1)
    close(f,force/(y===z?3:6),force*1e-10)
    energy_j+=.5*f*ux.get(n)/1000
  }
  close(energy_j,force**2/4e7,force**2/4e9)
  return {force_n:force,mean_ux_mm,reaction_n,mid_stress_mpa:mean(middle),energy_j}
}

scenario(label,async({page,act,shot,flush,submits,restart})=>{
  const dialog=page.locator('#vedlg')
  const button=k=>dialog.locator('[data-ce="'+k+'"]')
  const field=k=>dialog.locator('[name="'+k+'"]')
  const fill=(k,x)=>field(k).fill(String(x))
  const state=()=>page.evaluate(()=>JSON.parse(JSON.stringify({
    mesh:VE.s.externalMesh,binding:VE.s.externalBinding
  })))
  const source=bar(),digest=sha(source),frozen=[]
  page.on('request',r=>{
    if (r.method()==='POST' && r.url()===api+'models') frozen.push(sha(r.postDataJSON().content))
  })
  async function open() {
    await act('plus')
    await act('import')
    await page.click('[data-external-import]')
    await button('register').waitFor()
  }
  async function register(name,text,unit) {
    await open()
    const path=join(work,name)
    writeFileSync(path,text)
    await dialog.getByLabel('选择 INP 网格').setInputFiles(path)
    await field('unit').selectOption(unit)
    await button('register').click()
    await dialog.waitFor({state:'hidden'})
    await flush()
    const saved=await state()
    assert.equal(saved.mesh.source.blob_sha256,sha(text))
    assert.equal(saved.mesh.unit,unit)
    assert.equal(saved.mesh.mapped,false)
    assert.equal(saved.mesh.bound,false)
    assert.ok(!saved.binding)
    return saved.mesh
  }
  async function post(path,action) {
    const pending=page.waitForResponse(r=>r.url()===api+path && r.request().method()==='POST')
    await action()
    const response=await pending,data=await response.json()
    assert.ok(response.ok(),data.detail)
    return data
  }
  async function inspect(job,key) {
    await act('ccxResult:'+job.job_id)
    const monitor=dialog.locator('#ticket-monitor')
    await monitor.locator(job.modes?'[data-mode="3"]':'[data-reaction]').waitFor()
    const text=await monitor.textContent()
    for (const k of ['model_id','job_id','ticket_id','run_id','input_sha256','normalized_sha256'])
      assert.ok(text.includes(job[k]),k)
    if (job.modes) {
      for (const f of job.frequencies_hz) assert.ok(text.includes(f.toFixed(3)+' Hz'))
    } else {
      assert.ok(text.includes(job.max_displacement.toPrecision(7)))
      assert.ok(text.includes(job.reaction_force.map(f=>f.toPrecision(5)).join(' / ')))
    }
    await shot(key+'-result')
    await page.keyboard.press('Escape')
    if (await page.evaluate(()=>VE.jobsShown)) await act('jobs')
  }
  if (restart) {
    const {runs,saved}=read(label+'.json')
    assert.deepEqual(await state(),saved)
    assert.equal((await get('model-jobs')).jobs.length,3)
    for (const {job,measured} of runs) {
      assert.deepEqual(await get('model-jobs/'+job.job_id),job)
      assert.deepEqual(measure(job,measured.force_n),measured)
    }
    await open()
    const prior=dialog.locator('[data-binding]')
    await prior.filter({hasText:runs[2].job.job_id}).waitFor()
    await prior.locator('button').scrollIntoViewIfNeeded()
    assert.match(await prior.innerText(),/0\.5 mm .*支承反力 -10000/)
    assert.ok((await prior.textContent()).includes(saved.binding.model.model_id))
    assert.equal(await dialog.locator('[name=review]:checked,#ccx-confirm').count(),0)
    await shot('restart')
    await button('bind').click()
    assert.equal(await field('fixed').inputValue(),'')
    assert.ok(await button('freeze').isDisabled())
    await page.keyboard.press('Escape')
    assert.deepEqual(await state(),saved)
    assert.deepEqual(frozen,[])
    save(label+'-restart.json',{frozen,submits,saved})
    console.log('PASS',label,'三次真实运行重启回看，未重冻、未重派')
    return
  }
  const mesh=await register('S01.inp',source,'m')
  assert.deepEqual(mesh.bounds_mm,[0,0,0,1000,10,10])
  async function run(force) {
    const analysis=force?'static':'frequency',key=String(force||'modal')
    const prior=submits.length
    await open()
    await button('bind').click()
    await field('analysis').selectOption(analysis)
    for (const k of ['elset','fixed',...(force?['load']:[])]) assert.equal(await field(k).inputValue(),'')
    await field('elset').selectOption('SOLID')
    await fill('young_mpa',200000)
    await fill('poisson',0)
    await field('fixed').selectOption('NSET:LEFT')
    if (force) {
      await field('load').selectOption('SURFACE:RIGHT')
      await fill('fx',force)
      await fill('fy',0)
      await fill('fz',0)
    } else {
      await fill('density_kg_m3',8000)
      await fill('modes',3)
    }
    await button('check-binding').click()
    await field('review').waitFor()
    assert.ok(!await field('review').isChecked())
    assert.ok(await button('freeze').isDisabled())
    await shot(key+'-check')
    await field('review').check()
    assert.equal(frozen.length,prior)
    const model=await post('models',()=>button('freeze').click())
    await button('run').waitFor()
    await flush()
    const expected={schema:1,source_sha256:digest,unit:'m',analysis,elset:'SOLID',fixed:'NSET:LEFT',
      young_mpa:200000,poisson:0,model,...force?{load:'SURFACE:RIGHT',force_n:[force,0,0]}:{density_kg_m3:8000,modes:3}}
    assert.deepEqual(await state(),{mesh,binding:expected})
    assert.equal(model.input_sha256,frozen[prior])
    assert.equal(model.nodes,404)
    assert.equal(model.elements,600)
    assert.equal(model.constrained_dofs,12)
    await shot(key+'-frozen')
    await button('run').click()
    await page.locator('#ccx-confirm').waitFor()
    assert.equal(submits.length,prior)
    const ticket=await post('models/'+model.model_id+'/jobs',()=>page.click('#ccx-confirm'))
    const row=page.locator('[data-real-job="'+ticket.job_id+'"]')
    await row.and(page.locator(':is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])')).waitFor({timeout:85000})
    const job=await get('model-jobs/'+ticket.job_id)
    assert.equal(job.status,'completed',job.message)
    for (const [k,v] of Object.entries(model)) assert.deepEqual(job[k],v)
    for (const k of ['request_id','ticket_id','job_id']) assert.equal(job[k],ticket[k])
    assert.ok(job.run_id)
    const measured=measure(job,force)
    await inspect(job,key)
    console.log('PASS',label,key,job.run_id,measured)
    return {job,measured}
  }
  const modal=await run(0)
  // 用不同原件替换已绑定的网格，再换回同名文件，均不得沿用旧绑定。
  await register('S01-revision.inp',source.replace('1,0,0,0','1,0.0001,0,0'),'m')
  assert.deepEqual(await register('S01.inp',source,'m'),mesh)
  const half=await run(5000),full=await run(10000)
  for (const key of ['mean_ux_mm','mid_stress_mpa','energy_j'])
    close(half.measured[key]/full.measured[key],key==='energy_j'?.25:.5,.005)
  const runs=[modal,half,full]
  for (const k of ['job_id','ticket_id','run_id','request_id','model_id','input_sha256','normalized_sha256'])
    assert.equal(new Set(runs.map(x=>x.job[k])).size,3)
  assert.equal(frozen.length,3)
  const original=await fetch(api+'blobs/'+digest)
  assert.equal(sha(Buffer.from(await original.arrayBuffer())),digest)
  await flush()
  save(label+'.json',{runs,saved:await state(),frozen,submits})
},3).catch(e=>{console.error(e);process.exitCode=1})
