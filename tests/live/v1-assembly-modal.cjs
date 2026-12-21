'use strict'
// 三个独立实体同材模态。VE_ASSEMBLY_FIXTURES 与 v1-assembly-mapping.cjs 共用 target.step。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {api,scenario,work,read,save,sha}=require('./v1-geometry.cjs')

const label='assembly-modal',surface=api+'surface-models'
const data=(...path)=>readFileSync(join(work,...path))
const jobs=async()=>(await (await fetch(api+'model-jobs')).json()).jobs
const order=ids=>[...ids].sort((a,b)=>a-b)
const near=(a,b)=>assert.ok(Number.isFinite(a)&&Math.abs(a-b)<=1e-6,JSON.stringify({a,b}))
const faces=[6,12,14]
// X、Y、Z 界限由 target.step 中 C、B、A 的尺寸和安放姿态给出。
const spans=[
  [[-29.5,-10.5],[29,41],[6,6]],
  [[-60,-36],[-2,12],[8,8]],
  [[41,55],[17,17],[0,8]],
]

function selection({info,inp,topo},ids) {
  // 从坐标独立找出平面上的全部三角形，核对拓扑记录的每个单元侧。
  const vertices=new Map(),cells=new Map(),offsets=[[0,1,2],[0,1,3],[1,2,3],[2,0,3]]
  let section
  for (const line of inp.trim().split(/\r?\n/)) {
    if (line.startsWith('*')) {section=line.startsWith('*NODE')?vertices:cells;continue}
    const [id,...values]=line.split(',').map(Number)
    section.set(id,values)
  }
  assert.equal(vertices.size,info.nodes)
  assert.equal(cells.size,info.elements)
  const parts=ids.map(id=>{
    const body=faces.indexOf(id)+1,bounds=spans[body-1]
    const nodes=order([...vertices].filter(([,xyz])=>xyz.every((x,j)=>
      x>=bounds[j][0]-1e-7&&x<=bounds[j][1]+1e-7)).map(([n])=>n))
    const group=new Set(nodes),sides=[]
    let area=0
    for (const [i,cell] of cells) for (const [side,ix] of offsets.entries()) {
      const tri=ix.map(j=>cell[j])
      if (!tri.every(n=>group.has(n))) continue
      sides.push([i,side+1])
      const [a,b,c]=tri.map(n=>vertices.get(n).filter((_,j)=>bounds[j][0]!==bounds[j][1]))
      area+=Math.abs((b[0]-a[0])*(c[1]-a[1])-(c[0]-a[0])*(b[1]-a[1]))/2
    }
    const face=topo.faces.find(f=>f.id===id)
    assert.equal(face.body,body)
    assert.equal(face.kind,'Plane')
    assert.deepEqual(face.sides.slice().sort(compareSide),sides.sort(compareSide))
    near(area,[228,336,112][body-1])
    return {body,id,nodes,sides,area_mm2:area}
  })
  const nodes=order(parts.flatMap(p=>p.nodes)),sides=parts.flatMap(p=>p.sides).sort(compareSide)
  assert.equal(new Set(nodes).size,nodes.length)
  return {ids,parts,nodes,sides,selection_sha256:sha(JSON.stringify([ids,sides,nodes]))}
}
function compareSide(a,b) {return a[0]-b[0]||a[1]-b[1]}

function verify(job,info,fixed) {
  assert.equal(job.status,'completed',job.message)
  assert.ok(job.pid>0&&job.run_id&&job.ticket_id&&job.request_id&&job.exit_code===0)
  const folder=join('model-jobs',job.job_id)
  const raw=data(folder,'source.inp').toString()
  const run=name=>data(folder,'run',name)
  assert.equal(sha(raw),job.input_sha256)
  assert.equal(sha(run('mod.inp')),job.normalized_sha256)
  for (const k of ['mod.frd','mod.dat','ccx.log']) assert.equal(sha(run(k)),job.outputs_sha256[k])
  const identity=JSON.parse(run('started.json'))
  for (const k of ['run_id','job_id','model_id','request_id','ticket_id','input_sha256','normalized_sha256'])
    assert.equal(identity[k],job[k])
  for (const value of [info.input_sha256,info.mesh_sha256,info.mesh_id,info.topology_sha256,
    fixed.selection_sha256,'** FACE IDS 6,12,14','3 INDEPENDENT BODIES, NO CONTACT, UNIFORM MATERIAL'])
    assert.ok(raw.includes(value),value)
  const values=(text,card)=>text.split('*'+card+'\n')[1].split('\n*')[0].split(/[\n,]/).map(Number)
  assert.deepEqual(values(raw,'NSET,NSET=FIXED'),fixed.nodes)
  assert.ok(raw.includes(data('step-mesh',info.mesh_id,'mesh.inp').toString().trim()))
  assert.match(raw,/\*BOUNDARY\nFIXED,1,3\n/)
  const normalized=run('mod.inp').toString()
  assert.deepEqual(values(normalized,'BOUNDARY'),fixed.nodes.flatMap(n=>[n,1,1,n,2,2,n,3,3]))
  assert.deepEqual(values(normalized,'ELASTIC'),[210000,.3])
  assert.deepEqual(values(normalized,'DENSITY'),[7.8e-9])
  assert.deepEqual(values(normalized,'FREQUENCY'),[6])
  const frequencies=run('mod.dat').toString().split('(CYCLES/TIME')[1].split('P A R T I C I P A T I O N')[0]
    .trim().split(/\r?\n/).slice(1).filter(row=>row.trim()).map(row=>row.trim().split(/\s+/).map(Number))
  const frames=run('mod.frd').toString().split('    1PSTEP').slice(1)
  assert.equal(frequencies.length,6)
  assert.equal(frames.length,6)
  assert.equal(job.frequencies_hz.length,6)
  const held=new Set(fixed.nodes)
  return frequencies.map(([mode,eigen,omega,hz,imag],i)=>{
    assert.equal(mode,i+1)
    assert.equal(imag,0)
    assert.ok(hz>0&&(!i||hz>=frequencies[i-1][3]))
    assert.equal(hz,job.frequencies_hz[i])
    assert.ok(Math.abs(omega/(2*Math.PI*hz)-1)<2e-6&&Math.abs(eigen/omega**2-1)<2e-6)
    const lines=frames[i].split(/\r?\n/)
    assert.equal(Number(lines[5].trim().split(/\s+/)[1]),mode)
    assert.ok(Math.abs(Number(lines[6].slice(12,24))/hz-1)<6e-6)
    const rows=lines.filter(s=>s.startsWith(' -1'))
    assert.equal(rows.length,info.nodes)
    let peak=0
    for (const [index,line] of rows.entries()) {
      const n=Number(line.slice(3,13)),u=Math.hypot(...[13,25,37].map(j=>Number(line.slice(j,j+12))))
      assert.equal(n,index+1)
      if (held.has(n)) assert.equal(u,0)
      peak=Math.max(peak,u)
    }
    assert.ok(peak>0&&Number.isFinite(peak))
    return {mode,hz,peak}
  })
}

scenario(label,async({page,act,mesh,shot,flush,backup,restart,waitMesh,submits})=>{
  const requests=[]
  page.on('request',r=>{
    if (r.method()==='POST'&&r.url().startsWith(api)) requests.push(r.url().slice(api.length).split('?')[0])
  })
  const state=()=>page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh).map(n=>n.stepMesh))
  const picker=page.locator('[data-face-picker]'),form=page.locator('[data-modal-setup]')
  const output=async(job,title)=>{
    await act('ccxResult:'+job.job_id)
    await page.locator('[data-mode="6"]').waitFor()
    for (const [i,hz] of job.frequencies_hz.entries())
      assert.ok((await page.innerText('[data-mode="'+(i+1)+'"]')).includes(hz.toFixed(3)+' Hz'))
    const text=await page.innerText('#ticket-monitor')
    for (const k of ['run_id','input_sha256','normalized_sha256','ticket_id']) assert.ok(text.includes(job[k]))
    await shot(title)
    await act('close')
    await act('jobs')
  }
  if (restart) {
    const log=read(label+'.json')
    assert.deepEqual(await jobs(),[log.job])
    assert.deepEqual(await state(),log.state)
    await act('plus')
    await act('import')
    await page.locator('.vm-recent button').filter({hasText:/^\s*target\.step/}).first().click()
    await waitMesh(log.info.mesh_sha256)
    assert.equal(await picker.locator('.s-chips > div').count(),3)
    assert.equal(await form.locator('[name=support]').inputValue(),'faces')
    assert.equal(await page.locator('#ccx-confirm').count(),0)
    assert.deepEqual(verify(log.job,log.info,log.fixed),log.modes)
    assert.equal(sha(data(label+'.zip')),log.backup_sha256)
    await shot('reopened')
    await act('jobs')
    await output(log.job,'readback')
    assert.deepEqual(requests.filter(p=>/step-mesh|models|jobs/.test(p)),[])
    save(label+'-restart.json',{requests,submits})
    console.log('PASS',label,'重启读回三处支承与六阶频率，无重派')
    return
  }

  const target=await mesh(join(process.env.VE_ASSEMBLY_FIXTURES,'target.step'),3,1)
  const {info}=target
  assert.equal(info.solids,3)
  assert.equal(info.element_type,'C3D4')
  assert.equal(info.size_mm,3)
  await page.click('[data-assembly-support]')
  const choose=async ids=>{
    await picker.getByText('从列表选',{exact:true}).click()
    for (const id of ids) await page.click('.s-pool [data-face-id="'+id+'"]')
    await page.locator('.s-side').getByText('完成',{exact:true}).click()
    await picker.getByText('应用',{exact:true}).click()
    await flush()
  }
  const spec=fixed=>({name:'target-M1.inp',ids:fixed.ids,mesh_id:info.mesh_id,input_sha256:info.input_sha256,
    mesh_sha256:info.mesh_sha256,topology_sha256:info.topology_sha256,selection_sha256:fixed.selection_sha256,
    young_mpa:210000,poisson:.3,density_kg_m3:7800,modes:6})
  const partial=selection(target,[6,12])
  await choose(partial.ids)
  for (const [name,value] of Object.entries({young:210000,poisson:.3,density:7800,modes:6}))
    await form.locator('[name='+name+']').fill(String(value))
  await form.locator('[data-preflight]').click()
  const error=form.locator('[role=alert]')
  await error.filter({hasText:'每个独立实体'}).waitFor()
  const message=await error.innerText()
  assert.ok(!requests.includes('surface-models'))
  assert.equal(await page.locator('#ccx-confirm').count(),0)
  await shot('missing')
  const denied=await page.request.post(surface,{data:spec(partial),
    headers:{'X-VE-Workspace':await page.evaluate(()=>VE.session.workspace)}})
  assert.equal(denied.status(),422)
  const blocked=await denied.json()
  assert.match(blocked.detail,/实体 3.*固定面/)
  assert.deepEqual(await jobs(),[])
  save(label+'-missing.json',{partial,message,blocked})
  console.log('PASS',label,'未覆盖实体 3，前端拒绝且服务端独立拒绝')

  const fixed=selection(target,faces)
  await choose([14])
  const saved=await state()
  assert.deepEqual(saved[0].versions[0].support,{mesh_id:info.mesh_id,ids:faces,sets:[]})
  await shot('support')
  const preflight=page.waitForResponse(surface)
  await form.locator('[data-preflight]').click()
  const response=await preflight,model=await response.json()
  assert.ok(response.ok(),model.detail)
  assert.deepEqual(response.request().postDataJSON(),spec(fixed))
  assert.equal(model.constrained_dofs,3*fixed.nodes.length)
  assert.equal(model.analysis,'frequency')
  assert.equal(model.modes,6)
  const confirm=page.locator('#ccx-confirm')
  await confirm.waitFor()
  assert.deepEqual(await jobs(),[])
  assert.equal(submits.length,0)
  await shot('frozen')
  const start=page.waitForResponse(api+'models/'+model.model_id+'/jobs')
  await confirm.click()
  const receipt=await start,ticket=await receipt.json()
  assert.ok(receipt.ok(),ticket.detail)
  assert.equal(ticket.request_id,receipt.request().postDataJSON().request_id)
  await page.locator('[data-real-job="'+ticket.job_id+'"]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])').waitFor({timeout:95000})
  const list=await jobs(),[job]=list
  assert.equal(list.length,1)
  for (const [k,v] of Object.entries(model)) assert.deepEqual(job[k],v)
  for (const k of ['job_id','ticket_id','request_id']) assert.equal(job[k],ticket[k])
  const modes=verify(job,info,fixed)
  await output(job,'result')
  await backup()
  assert.deepEqual(await state(),saved)
  assert.deepEqual(requests.filter(path=>/step-mesh|models|jobs/.test(path)),
    ['step-mesh','surface-models','models/'+model.model_id+'/jobs'])
  save(label+'.json',{info,fixed,model,job,modes,state:saved,requests,backup_sha256:sha(data(label+'.zip'))})
  console.log('PASS',label,fixed.sides.length,'个单元侧',fixed.nodes.length,'节点，频率 Hz',job.frequencies_hz)
},1).catch(error=>{console.error(error);process.exitCode=1})
