'use strict'
// 接续 v1-freeform-mapping 和其重启复查，使用已应用的支承，不再选面或生成网格。
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const {api,scenario,work,read,save,sha}=require('./v1-geometry.cjs')

const label='freeform-modal'
const fixture=JSON.parse(readFileSync(join(process.env.VE_FREEFORM_FIXTURES,'manifest.json')))
const bytes=(...p)=>readFileSync(join(work,...p))
const digest=x=>sha(JSON.stringify(x))
const ordered=xs=>[...xs].sort((a,b)=>a-b)
const sideOrder=([a,i],[b,j])=>a-b||i-j
const sideNodes=[[0,1,2,4,5,6],[0,1,3,4,8,7],[1,2,3,5,9,8],[2,0,3,6,7,9]]
const sub=(a,b)=>a.map((x,i)=>x-b[i])
const dot=(a,b)=>a.reduce((sum,x,i)=>sum+x*b[i],0)
const cross=([x,y,z],[a,b,c])=>[y*c-z*b,z*a-x*c,x*b-y*a]

// 样件三片顶面均为矩形边界的样条，控制点相对边界平面的高度在 ±3 mm 内。
// 由四角确定各自局部坐标，排除四片侧壁和底面，独立找出所有外侧三角片。
function byPosition(part,outer,xyz) {
  const [origin,a,b]=part.corners_mm
  const u=sub(a,origin),v=sub(b,origin),n=cross(u,v)
  assert.ok(Math.abs(dot(u,v))<1e-6)
  const found=[]
  for(const [side,tri] of outer){
    const points=tri.slice(0,3).map(id=>sub(xyz.get(id),origin))
    if(points.some(p=>Math.abs(dot(n,p))>3.000001*Math.hypot(...n)))continue
    const center=points[0].map((_,i)=>points.reduce((s,p)=>s+p[i],0)/3)
    if([u,v].every(edge=>{
      const q=dot(center,edge)/dot(edge,edge)
      return q>1e-7&&q<1-1e-7
    }))found.push(side.split(',').map(Number))
  }
  return found.sort(sideOrder)
}

function verifySurface(result,which) {
  const ref=result[which],root=join('step-mesh',ref.mesh_id)
  const meta=bytes(root,'summary.json'),info=JSON.parse(meta)
  assert.equal(sha(meta),bytes(root,'summary.sha256').toString('hex'))
  for (const [key,value] of Object.entries(ref)) if (key!=='support') assert.deepEqual(info[key],value,key)
  const raw=bytes(root,'mesh.inp'),source=bytes(root,'input.step'),topology=bytes(root,'topology.json')
  assert.equal(sha(raw),ref.mesh_sha256)
  assert.equal(sha(topology),ref.topology_sha256)
  assert.equal(sha(source),ref.input_sha256)
  assert.deepEqual(source,readFileSync(join(process.env.VE_FREEFORM_FIXTURES,which+'.step')))
  const topo=JSON.parse(topology)
  assert.equal(topo.mesh_sha256,ref.mesh_sha256)
  const sample=fixture[which]
  assert.equal(info.input_sha256,sample.sha256)
  assert.equal(info.solids,sample.parts.length)
  assert.equal(info.order,sample.order)
  assert.equal(info.size_mm,sample.size)
  assert.deepEqual(ref.support.ids,ordered(sample.ids))
  const xyz=new Map(),tet=new Map()
  let section
  for(const line of raw.toString('ascii').trim().split(/\r?\n/)){
    if(line.startsWith('*')){section=line.startsWith('*NODE')?xyz:tet;continue}
    const [n,...values]=line.split(',').map(Number)
    assert.equal(n,section.size+1)
    assert.equal(values.length,section===xyz?3:info.order===2?10:4)
    assert.ok(values.every(Number.isFinite))
    section.set(n,values)
  }
  assert.equal(xyz.size,info.nodes)
  assert.equal(tet.size,info.elements)
  // 从 INP 的四面体重建外表面。内部共享面出现两次，二次节点必须属于同一条棱。
  const outer=new Map(),incidence=new Map(),parent=new Map()
  const component=n=>{
    while(parent.has(n))n=parent.get(n)
    return n
  }
  for(const [e,cell] of tet) for(const [s,indices] of sideNodes.entries()){
    const tri=indices.slice(0,cell.length===4?3:6).map(i=>cell[i])
    const side=[e,s+1].join(),key=ordered(tri.slice(0,3)).join()
    if (incidence.has(key)){
      const other=incidence.get(key)
      assert.ok(outer.has(other),'同一面关联超过两个单元')
      assert.deepEqual(ordered(tri),ordered(outer.get(other)))
      const a=component(e),b=component(Number(other.split(',')[0]))
      if(a!==b)parent.set(Math.max(a,b),Math.min(a,b))
      outer.delete(other)
    }else{
      incidence.set(key,side)
      outer.set(side,tri)
    }
  }
  assert.equal(new Set([...tet.keys()].map(component)).size,info.solids)
  for (const part of sample.parts){
    const f=topo.faces.find(f=>f.id===part.face)
    assert.equal(f.body,part.body)
    assert.equal(f.kind,part.kind)
    assert.deepEqual(byPosition(part,outer,xyz),f.sides.slice().sort(sideOrder))
  }
  const owners=new Map(),faces=new Map()
  for(const f of topo.faces){
    assert.ok(f.sides.length&&!faces.has(f.id))
    const corners=new Set(),mids=new Set()
    for(const pair of f.sides){
      const [e]=pair,tri=outer.get(pair.join())
      assert.ok(tri,'单元侧必须是外表面且只登记一次')
      outer.delete(pair.join())
      if(!owners.has(f.body))owners.set(f.body,component(e))
      assert.equal(owners.get(f.body),component(e))
      for(let i=0;i<3;i++){
        corners.add(tri[i])
        if(tri.length===3)continue
        const a=xyz.get(tri[i]),b=xyz.get(tri[(i+1)%3]),mid=tri[3+i]
        assert.ok(Math.hypot(...sub(xyz.get(mid),a.map((x,j)=>(x+b[j])/2)))<1e-7)
        mids.add(mid)
      }
    }
    faces.set(f.id,{...f,corners,mids})
  }
  assert.equal(outer.size,0)
  assert.equal(new Set(owners.values()).size,info.solids)
  function check(group){
    const ids=ordered(group.ids),patches=ids.map(id=>faces.get(id))
    assert.ok(patches.length&&patches.every(Boolean))
    const sides=patches.flatMap(f=>f.sides).sort(sideOrder)
    const corners=ordered(new Set(patches.flatMap(f=>[...f.corners])))
    const mids=ordered(new Set(patches.flatMap(f=>[...f.mids])))
    const nodes=ordered(new Set([...corners,...mids]))
    assert.equal(nodes.length,corners.length+mids.length)
    const selection_sha256=digest([ids,sides,nodes])
    for (const [k,v] of Object.entries({nodes:nodes.length,sides:sides.length,corners:corners.length,
      mids:mids.length,dofs:nodes.length*3,corner_sha256:digest(corners),mid_sha256:digest(mids),
      selection_sha256,dof_sha256:digest(nodes.map(n=>[n,1,3]))}))assert.equal(group[k],v,k)
    return {ids,sides,nodes,corners,mids,selection_sha256}
  }
  const fixed=check(ref.support)
  const parts=result.positions.map(row=>{
    const region=row[which],{ids,corners,mids}=check(region)
    const selected=ids.map(id=>faces.get(id))
    assert.ok(selected.every(f=>f.body===region.body))
    const [e,s]=selected[0].sides[0]
    const [a,b,c]=sideNodes[s-1].slice(0,3).map(i=>xyz.get(tet.get(e)[i]))
    const n=cross(sub(b,a),sub(c,a))
    const depth=Math.max(...corners.map(k=>Math.abs(dot(n,sub(xyz.get(k),a)))/Math.hypot(...n)))
    return {body:region.body,ids,kinds:selected.map(f=>f.kind),depth_mm:depth,corners:corners.length,mids:mids.length}
  })
  assert.deepEqual(ordered(parts.flatMap(p=>p.ids)),fixed.ids)
  assert.deepEqual(ordered(new Set(parts.map(p=>p.body))),Array.from({length:info.solids},(_,i)=>i+1))
  assert.ok(parts.every(p=>p.depth_mm>1e-4&&p.kinds.every(k=>/spline|bezier/i.test(k))),
    '固定面必须含非共面的真实样条曲面')
  return {info,fixed,parts}
}

function verifyRun(job,{info,fixed}) {
  assert.equal(job.status,'completed',job.message)
  assert.ok(job.pid>0&&job.exit_code===0)
  assert.equal(job.solver_sha256,sha(readFileSync(process.env.VE_V1_CCX)))
  assert.equal(job.constrained_dofs,fixed.nodes.length*3)
  assert.equal(job.nodes,info.nodes)
  assert.equal(job.elements,info.elements)
  const root=join('model-jobs',job.job_id)
  const run=file=>bytes(root,'run',file)
  const identity=JSON.parse(run('started.json'))
  for(const key of ['job_id','model_id','ticket_id','request_id','run_id','input_sha256','normalized_sha256']){
    assert.ok(identity[key])
    assert.equal(identity[key],job[key])
  }
  const raw=bytes(root,'source.inp').toString('ascii'),normalized=run('mod.inp').toString('ascii')
  assert.equal(sha(raw),job.input_sha256)
  assert.equal(sha(normalized),job.normalized_sha256)
  for(const file of ['mod.frd','mod.dat','ccx.log']) assert.equal(sha(run(file)),job.outputs_sha256[file])
  const mesh=bytes('step-mesh',info.mesh_id,'mesh.inp').toString('ascii').trim()
  for(const line of [mesh,'** STEP SHA256 '+info.input_sha256,'** MESH SHA256 '+info.mesh_sha256,
    '** MESH ID '+info.mesh_id,'** TOPOLOGY SHA256 '+info.topology_sha256,
    '** SUPPORT SHA256 '+fixed.selection_sha256,'** FACE IDS '+fixed.ids.join(','),
    '** '+info.solids+' INDEPENDENT BODIES, NO CONTACT, UNIFORM MATERIAL','*BOUNDARY\nFIXED,1,3'])
    assert.ok(raw.includes(line),line.slice(0,95))
  const values=(text,card)=>{
    const rows=text.split('*'+card+'\n')
    assert.equal(rows.length,2,card)
    return rows[1].split('\n*')[0].trim().split(/[\n,]/).map(Number)
  }
  assert.deepEqual(values(raw,'NSET,NSET=FIXED'),fixed.nodes)
  assert.deepEqual(values(normalized,'BOUNDARY'),fixed.nodes.flatMap(n=>[n,1,1,n,2,2,n,3,3]))
  assert.deepEqual(values(normalized,'NODE,NSET=ALL'),values(raw,'NODE'))
  assert.deepEqual(values(normalized,'ELEMENT,TYPE='+info.element_type+',ELSET=EM1'),
    values(raw,'ELEMENT,TYPE='+info.element_type+',ELSET=SOLID'))
  assert.deepEqual(values(normalized,'ELASTIC'),[210000,.3])
  assert.deepEqual(values(normalized,'DENSITY'),[7.8e-9])
  assert.deepEqual(values(normalized,'FREQUENCY'),[6])
  const frequencies=run('mod.dat').toString().split('(CYCLES/TIME')[1].split('P A R T I C I P A T I O N')[0]
    .trim().split(/\r?\n/).slice(1).filter(row=>row.trim()).map(row=>row.trim().split(/\s+/).map(Number))
  const frames=run('mod.frd').toString().split('    1PSTEP').slice(1)
  assert.equal(frequencies.length,6)
  assert.equal(frames.length,6)
  assert.equal(job.frequencies_hz.length,6)
  const fixedNodes=new Set(fixed.nodes)
  return frequencies.map(([mode,eigen,omega,hz,imag],i)=>{
    assert.equal(mode,i+1)
    assert.equal(imag,0)
    assert.ok(Number.isFinite(hz)&&hz>0&&(!i||hz>=frequencies[i-1][3]))
    assert.equal(hz,job.frequencies_hz[i])
    assert.ok(Math.abs(omega/(2*Math.PI*hz)-1)<2e-6&&Math.abs(eigen/omega**2-1)<2e-6)
    const frame=frames[i]
    assert.equal(Number(frame.match(/1PMODE\s+(\d+)/)[1]),mode)
    assert.ok(Math.abs(Number(frame.match(/^\s*100CL.*$/m)[0].trimStart().slice(10,22))/hz-1)<6e-6)
    const vectors=frame.split(' -4  DISP')[1].split(/\r?\n/).filter(r=>r.startsWith(' -1'))
    assert.equal(vectors.length,info.nodes)
    let peak=0
    for(const [i,row] of vectors.entries()){
      const node=Number(row.slice(3,13))
      assert.equal(node,i+1)
      const displacement=Math.hypot(...[13,25,37].map(j=>Number(row.slice(j,j+12))))
      if(fixedNodes.has(node))assert.equal(displacement,0)
      peak=Math.max(peak,displacement)
    }
    assert.ok(peak>0&&Number.isFinite(peak))
    return {mode,hz,peak}
  })
}

function mapping() {
  const {request,result}=read('applied.json')
  for(const file of ['posts.json','restart-posts.json'])
    assert.deepEqual(read(file).filter(path=>/jobs|models/.test(path)),[])
  assert.equal(result.algorithm,'step-assembly-support-v1')
  assert.equal(result.reviewed,true)
  assert.equal(request.review.review_sha256,result.review_sha256)
  assert.equal(request.review.target_selection_sha256,result.target.support.selection_sha256)
  assert.equal(request.selection_sha256,result.source.support.selection_sha256)
  assert.notEqual(request.selection_sha256,request.review.target_selection_sha256)
  assert.deepEqual(result.ids,ordered(fixture.target.ids))
  assert.equal(result.positions.length,fixture.pairs.length)
  assert.deepEqual(result.pairs,request.pairs)
  for(const p of fixture.pairs){
    const pair=request.pairs.find(r=>r.source_body===p.source_body)
    assert.equal(pair.target_body,p.target_body)
    const instance=result.instances.find(r=>r.source_body===p.source_body)
    const transform=instance.options.find(o=>o.transform_sha256===pair.transform_sha256)
    assert.equal(transform.target_body,p.target_body)
    assert.ok(Math.hypot(...sub(transform.rotation.flat(),p.rotation.flat()))<1e-5)
    assert.ok(Math.hypot(...sub(transform.translation_mm,p.translation_mm))<1e-5)
    const row=result.positions.find(r=>r.source.body===p.source_body)
    const occ=row.occ
    assert.ok(occ.surface_samples>0&&occ.boundary_samples>0&&occ.tolerance_mm<=1e-5)
    assert.ok([occ.max_surface_mm,occ.max_boundary_mm].every(d=>d>=0&&d<=occ.tolerance_mm))
    assert.equal(row.target.body,p.target_body)
    assert.deepEqual(row.source.ids,[p.source_face])
    assert.deepEqual(row.target.ids,[p.target_face])
    assert.deepEqual(request.review.selections.find(s=>s.label===row.label).ids,row.target.ids)
  }
  return {review_sha256:result.review_sha256,source:verifySurface(result,'source'),target:verifySurface(result,'target')}
}

scenario(label,async({page,act,waitMesh,shot,flush,backup,restart,submits})=>{
  const {source,target,review_sha256}=mapping()
  const {fixed,info}=target
  const expectedState=read('state.json')
  const state=()=>page.evaluate(()=>JSON.parse(JSON.stringify(VE.s.nodes.filter(n=>n.stepMesh).map(n=>n.stepMesh))))
  assert.deepEqual(await state(),expectedState)
  const record=expectedState.find(r=>r.versions[r.selected].mesh_id===info.mesh_id)
  assert.deepEqual(record.versions[record.selected].support,{mesh_id:info.mesh_id,ids:fixed.ids,sets:[]})
  const requests=[]
  page.on('request',r=>{
    if (r.method()==='POST'&&r.url().startsWith(api))requests.push(r.url().slice(api.length).split('?')[0])
  })
  const jobs=async()=>(await (await fetch(api+'model-jobs')).json()).jobs
  const inspectResult=async(job,title)=>{
    await act('ccxResult:'+job.job_id)
    await page.locator('[data-mode="6"]').waitFor()
    const details=await page.innerText('#ticket-monitor')
    for(const k of ['ticket_id','run_id','input_sha256','normalized_sha256'])assert.ok(details.includes(job[k]))
    for(const [i,hz] of job.frequencies_hz.entries())
      assert.ok((await page.innerText('[data-mode="'+(i+1)+'"]')).includes(hz.toFixed(3)+' Hz'))
    await shot(title)
    await act('close')
    await act('jobs')
  }
  await act('plus')
  await act('import')
  await page.locator('.vm-recent button').filter({hasText:/^\s*target\.step/}).first().click()
  await waitMesh(info.mesh_sha256)
  const form=page.locator('[data-modal-setup]')
  assert.equal(await form.locator('[name=support]').inputValue(),'faces')
  assert.equal(await page.locator('[data-face-picker] .s-chips > div').count(),fixed.ids.length)
  assert.equal(await page.locator('#ccx-confirm').count(),0)
  await shot(restart?'reopened':'mapped')
  if (restart) {
    const saved=read(label+'.json')
    assert.deepEqual({source,target,review_sha256},{source:saved.source,target:saved.target,review_sha256:saved.review_sha256})
    assert.deepEqual(await jobs(),[saved.job])
    assert.deepEqual(verifyRun(saved.job,target),saved.modes)
    assert.equal(sha(bytes(label+'.zip')),saved.backup_sha256)
    await act('jobs')
    await inspectResult(saved.job,'readback')
    await flush()
    assert.deepEqual(await state(),expectedState)
    assert.deepEqual(requests,[])
    assert.deepEqual(submits,[])
    save(label+'-restart.json',{job_id:saved.job.job_id,requests,submits,review_sha256})
    console.log('PASS',label,'重启后复查自由曲面固定集合、票据及六阶结果，未重派')
    return
  }
  assert.deepEqual(await jobs(),[])
  for(const [name,value] of Object.entries({young:210000,poisson:.3,density:7800,modes:6}))
    await form.locator('[name='+name+']').fill(String(value))
  const check=page.waitForResponse(api+'surface-models')
  await form.locator('[data-preflight]').click()
  const response=await check,model=await response.json()
  assert.ok(response.ok(),model.detail)
  const submitted=response.request().postDataJSON()
  for(const k of ['input_sha256','mesh_id','mesh_sha256','topology_sha256'])assert.equal(submitted[k],info[k])
  assert.deepEqual(submitted.ids,fixed.ids)
  assert.equal(submitted.selection_sha256,fixed.selection_sha256)
  assert.equal(model.analysis,'frequency')
  assert.equal(model.modes,6)
  assert.equal(model.constrained_dofs,fixed.nodes.length*3)
  const confirm=page.locator('#ccx-confirm')
  await confirm.waitFor()
  assert.deepEqual(await jobs(),[])
  assert.deepEqual(submits,[])
  await shot('frozen')
  const path='models/'+model.model_id+'/jobs'
  const pending=page.waitForResponse(api+path)
  await confirm.click()
  const receipt=await pending,ticket=await receipt.json()
  assert.ok(receipt.ok(),ticket.detail)
  assert.equal(receipt.request().postDataJSON().request_id,ticket.request_id)
  await page.locator('[data-real-job="'+ticket.job_id+'"]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])').waitFor({timeout:95000})
  const list=await jobs(),[job]=list
  assert.equal(list.length,1)
  for(const [k,v] of Object.entries(model)) assert.deepEqual(job[k],v)
  for(const k of ['job_id','request_id','ticket_id']) assert.equal(job[k],ticket[k])
  const modes=verifyRun(job,target)
  await inspectResult(job,'modes')
  await backup()
  const zip=bytes(label+'.zip')
  assert.equal(zip.subarray(0,4).toString('hex'),'504b0304')
  for(const {info} of [source,target])for(const name of ['input.step','mesh.inp','topology.json'])
    assert.ok(zip.includes(bytes('step-mesh',info.mesh_id,name)),name)
  assert.deepEqual(await state(),expectedState)
  assert.deepEqual(requests,['surface-models',path,'portable/export'])
  assert.deepEqual(submits,[api+path])
  save(label+'.json',{source,target,review_sha256,submitted,model,job,modes,requests,backup_sha256:sha(zip)})
  console.log('PASS',label,fixed.sides.length,'单元侧',fixed.nodes.length,'固定节点，六阶频率 Hz',job.frequencies_hz)
},1).catch(error=>{console.error(error);process.exitCode=1})
