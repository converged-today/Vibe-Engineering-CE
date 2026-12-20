'use strict'
// AC-029/031/037 · 在同一网格修改连接器，取消第一次冻结，只运行第二份输入。
const assert=require('node:assert/strict')
const {existsSync,readFileSync,readdirSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,sample,api,work,sha,read,save}=require('./v1-geometry.cjs')

const variant=process.env.VE_V1_JOINT||'pin'
assert.ok(['pin','pin2','bolt'].includes(variant))
const quadratic=variant==='pin2'
const type=quadratic?'pin':variant
const bolt=type==='bolt'
const label=variant==='pin'?'joint':'joint-'+variant
const elementType=quadratic?'C3D10':'C3D4'
const endpoint=api+'joint/'
const folder=join(work,'joint-jobs')
const models=()=>existsSync(folder)?readdirSync(folder).filter(s=>/^joint-[0-9a-f]{64}$/.test(s)).sort():[]
const file=model=>readFileSync(join(folder,model.model_id,'input.inp'))
const closeTo=(actual,expected,delta)=>assert.ok(Number.isFinite(actual)&&Math.abs(actual-expected)<=delta,
  '实测 '+actual+'，预期 '+expected+' ± '+delta)

async function request(path,body,expected=200) {
  const response=await fetch(endpoint+path,body?{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)
  }:{})
  const text=await response.text()
  assert.equal(response.status,expected,text.slice(0,240))
  return {data:JSON.parse(text),digest:sha(text)}
}

// 独立从原始单元和侧号重建作用区。销使用完整孔壁，螺栓只用孔壁与端面的交线。
function selection(inp,topo) {
  const sides=[[0,1,2,4,5,6],[0,1,3,4,8,7],[1,2,3,5,9,8],[2,0,3,6,7,9]]
  const [coordinates,connectivity]=inp.trim().split(/^\*ELEMENT,TYPE=C3D(?:4|10),.*\r?\n/im)
  const table=(rows,size)=>new Map(rows.map(row=>{
    const [id,...values]=row.split(',').map(Number)
    assert.equal(values.length,size)
    return [id,values]
  }))
  const points=table(coordinates.trim().split(/\r?\n/).slice(1),3)
  const cells=table(connectivity.split(/\r?\n/),quadratic?10:4)
  const triangles=id=>topo.faces.find(f=>f.id===id).sides.map(([element,side])=>{
    const tri=sides[side-1].slice(0,quadratic?6:3).map(i=>cells.get(element)[i])
    assert.equal(new Set(tri).size,tri.length)
    if (quadratic) for (let i=0;i<3;i++) {
      const a=points.get(tri[i]),b=points.get(tri[(i+1)%3]),mid=points.get(tri[i+3])
      mid.forEach((v,k)=>closeTo(v,(a[k]+b[k])/2,1e-6))
    }
    return tri
  })
  const nodes=id=>new Set(triangles(id).flat())
  const endpoint=(hole,plane)=>{
    const wall=nodes(hole),surface=bolt?nodes(plane):null
    return [...wall].filter(n=>!bolt||surface.has(n)).sort((a,b)=>a-b)
  }
  // 用海伦公式独立核算均布力。直边六节点三角形的角点积分为零，三个中间节点各分得 1/3。
  const weights=new Map(),corners=new Set()
  let area=0
  for (const tri of triangles(14)) {
    const [a,b,c]=tri.slice(0,3).map((n,i)=>{
      corners.add(n)
      return Math.hypot(...points.get(n).map((v,k)=>v-points.get(tri[(i+1)%3])[k]))
    })
    const s=(a+b+c)/2,f=Math.sqrt(s*(s-a)*(s-b)*(s-c))
    assert.ok(f>0)
    area+=f
    for (const n of tri.slice(-3)) weights.set(n,(weights.get(n)||0)+f/3)
  }
  if (quadratic) for (const n of corners) assert.ok(!weights.has(n))
  return {left:endpoint(7,5),right:endpoint(15,11),support:nodes(1),weights,area,cells}
}

function checkDeck(model,{left,right,support,weights,area,cells}) {
  const raw=file(model)
  assert.equal(sha(raw),model.input_sha256)
  const inp=raw.toString('ascii').replaceAll('\r','')
  assert.doesNotMatch(inp,/^\*(?:TIE|CONTACT PAIR)\b/im)
  const values=keyword=>inp.split('\n*'+keyword+'\n')[1].split('\n*')[0].split('\n').map(s=>s.split(',').map(Number))
  const solids=values('ELEMENT,TYPE='+elementType+',ELSET=SOLID')
  assert.equal(solids.length,cells.size)
  for (const [id,...nodes] of solids) assert.deepEqual(nodes,cells.get(id))
  const xyz=nodes=>[...nodes].flatMap(n=>[1,2,3].map(i=>n+','+i)).sort()
  const fixed=values('BOUNDARY')
  assert.ok(fixed.every(([,a,b])=>a===b))
  // SPRING1 标量节点只使用第一个分量，另两个分量应受约束，且不允许额外固定实体节点。
  const scalar=model.links[0].spring_nodes.flatMap(n=>[n+',2',n+',3'])
  assert.deepEqual(fixed.map(([n,d])=>n+','+d).sort(),xyz(support).concat(scalar).sort())
  assert.equal(fixed.length,model.constrained_dofs)
  assert.ok(inp.includes('** SELECTION '+model.active[0].selection_sha256+'\n'))
  const loads=values('CLOAD')
  assert.ok(loads.every(([,d,f])=>d===3 && f>0))
  closeTo(model.faces.find(f=>f.id===14).area_mm2,area,1e-6)
  assert.equal(loads.length,weights.size)
  assert.deepEqual(new Set(loads.map(([n])=>n)),new Set(weights.keys()))
  for (const [n,,f] of loads) closeTo(f,100*weights.get(n)/area,1e-8)
  closeTo(loads.reduce((sum,[,,f])=>sum+f,0),100,1e-8)
  // 每个 RBE2 从属节点的三个自由度都须出现在方程中。弹簧卡片亦须与冻结的有效刚度一一匹配。
  const eq=[...inp.matchAll(/^\*EQUATION\n\d+\n(\d+,[123]),/gm)]
  assert.equal(eq.length,model.equations)
  assert.deepEqual(eq.map(m=>m[1]).sort(),xyz([...left,...right]))
  const springs=[...inp.matchAll(/^\*SPRING,[^\n]+\n1\n([^\n]+)/gm)].map(m=>Number(m[1]))
  const expected=model.links[0].stiffness.filter(k=>k>0)
  const springNodes=[...inp.matchAll(/^\*ELEMENT,TYPE=SPRING1,[^\n]+\n\d+,(\d+)$/gm)].map(m=>Number(m[1]))
  assert.deepEqual(springNodes,model.links[0].spring_nodes)
  assert.equal(springs.length,model.spring_elements)
  assert.equal(springs.length,expected.length)
  springs.forEach((k,i)=>closeTo(k,expected[i],k*1e-10))
}

// 试件只有一根连接器传力。两板相背侧的合力和支承反力应抵消。
// 螺杆按所选头部、螺母圆边之间的实际距离独立计算 EA/L。销轴向弹簧从 N/m 换算到 N/mm。
function checkRun(job,model) {
  assert.equal(job.status,'completed',job.message)
  assert.ok(job.run_id && job.ticket_id && job.pid>0 && job.exit_code===0)
  assert.deepEqual(job.model,model)
  assert.equal(job.model_id,model.model_id)
  assert.equal(job.input_sha256,model.input_sha256)
  assert.equal(job.candidate_sha256,model.candidate_sha256)
  const run=join(folder,job.job_id,'run')
  const bytes=readFileSync(join(run,'mod.inp'))
  assert.equal(sha(bytes),model.input_sha256)
  assert.ok(bytes.equals(file(model)))
  for (const name of ['ccx.log','mod.dat','mod.frd']) {
    assert.equal(sha(readFileSync(join(run,name))),job.outputs_sha256[name])
  }
  const r=job.results
  assert.ok(r.balance_error>=0 && r.balance_error<=.001 && r.max_displacement_mm>0)
  assert.equal(r.reaction_n.length,3)
  r.reaction_n.forEach((v,j)=>closeTo(v,-model.settings.force_n[j],.1))
  assert.equal(r.connectors.length,1)
  const [c]=model.settings.connectors,[result]=r.connectors
  for (const k of ['id','type','behavior']) assert.equal(result[k],c[k])
  const z=id=>model.faces.find(f=>f.id===id).center_mm[2]
  const stiffness=bolt?c.young/1e6*Math.PI*(c.diameter*1000)**2/4/Math.abs(z(c.head)-z(c.nut)):c.stiffness/1000
  closeTo(model.links[0].stiffness[2],stiffness,stiffness*1e-5)
  closeTo(result.axial_stiffness_n_mm,stiffness,stiffness*1e-5)
  closeTo(result.axial_force_n,100,.1)
  closeTo(result.axial_displacement_mm*stiffness,100,.1)
}

scenario(label,async({page,mesh,shot,flush,backup,act,submits,restart})=>{
  const output=async job=>{
    await act('ccxResult:'+job.job_id)
    const scope=page.locator('#ticket-monitor')
    const row=scope.locator('[data-mechanics-output] [data-connector-output]')
    await row.waitFor()
    assert.equal(await row.getAttribute('data-joint-id'),job.results.connectors[0].id)
    const text=await row.innerText()
    assert.ok(text.includes(job.model.active[0].selection_sha256))
    assert.ok(text.includes(job.model.settings.connectors[0].name))
    assert.match(text,/轴力\s*100(?:\.0+)?\s*N/)
    assert.ok((await scope.innerText()).includes(job.run_id))
    await shot(restart?'reopened':'results')
    await scope.locator('#ccx-log summary').click()
    await page.waitForFunction(()=>document.querySelector('#ccx-log pre')?.textContent.includes('Job finished'))
    await act('close')
  }
  if (restart) {
    const {job,receipt}=read(label+'.json')
    assert.equal((await request('jobs')).digest,receipt)
    await act('jobs')
    await output(job)
    console.log('PASS ·',label,'原票据与日志重启回读，未派发新作业')
    return
  }
  const {info,inp,topo}=await mesh(sample('connector-pins'),0,quadratic?2:1)
  assert.equal(info.element_type,elementType)
  assert.equal(info.order,quadratic?2:1)
  assert.equal(info.solids,2)
  const regions=selection(inp,topo),{left,right}=regions
  assert.ok(left.length>2 && right.length>2)
  const root=page.locator('[data-connectors]')
  const panel=page.locator('[data-joint-editor]')
  const check=panel.locator('[data-check-joint]'),apply=panel.locator('[data-apply-joint]')
  const field=k=>root.locator('[data-f="'+k+'"]')
  const press=k=>root.locator('[data-s="'+k+'"]').first().click()
  const pick=async(key,...ids)=>{
    const pool=page.locator('.vm-connector-pool')
    await press('pool:'+key)
    for (const id of ids) await pool.locator('[data-s="select:'+id+'"]').click()
    await pool.locator('[aria-label="完成"]').click()
  }
  const post=async(url,action)=>{
    const pending=page.waitForResponse(r=>r.url()===url && r.request().method()==='POST')
    await action()
    const response=await pending,data=await response.json()
    assert.ok(response.ok(),data.detail)
    return data
  }
  const version=()=>page.evaluate(()=>{
    const s=VE.s.nodes.find(n=>n.stepMesh).stepMesh
    return s.versions[s.selected]
  })
  const edit=async(initial)=>{
    if (initial) {
      await press('plus:connectors')
      await press('add:'+type)
      await field('behavior').selectOption('RBE2')
      if (bolt) {
        await field('headMode').selectOption('edge')
        await pick('headEdge','7:5')
        await field('nutMode').selectOption('edge')
        await pick('nutEdge','15:11')
        await root.locator('[data-unit=diameter]').selectOption('mm')
      } else {
        await field('rotation').selectOption('spring')
        await field('axial').selectOption('spring')
        await field('torsion').fill('80')
        await root.locator('[data-unit=stiffness]').selectOption('N/mm')
        await pick('faces','7:0','15:0')
      }
    } else await press('open:0')
    const value=bolt?(initial?4:5):(initial?20000:10000)
    await field(bolt?'diameter':'stiffness').fill(String(value))
    const data=await post(api+'connectors/validate',()=>press('apply'))
    await root.locator('.s-editor').waitFor({state:'detached'})
    await flush()
    assert.equal(data.active.length,1)
    const [c]=data.connectors
    assert.ok(c.enabled && c.type===type && c.behavior==='RBE2')
    if (bolt) assert.equal(c.diameter,value/1000)
    else assert.equal(c.stiffness,value*1000)
    assert.deepEqual((await version()).connectors,data.connectors)
    return data
  }

  const freeze=async(initial)=>{
    const saved=await edit(initial)
    assert.ok(!(await version()).joint)
    assert.equal(await check.count(),0)
    const candidate=await post(endpoint+'candidates',()=>page.click('[data-inspect-joint]'))
    assert.equal(candidate.mesh_id,info.mesh_id)
    assert.equal(candidate.mesh_sha256,info.mesh_sha256)
    assert.equal(candidate.topology_sha256,info.topology_sha256)
    await page.click('[data-ce=joint0]')
    assert.ok(await check.isDisabled() && await apply.isDisabled())
    const input=name=>panel.locator('[name="'+name+'"]')
    assert.equal(await input('support_face').inputValue(),'')
    assert.equal(await input('load_face').inputValue(),'')
    await input('support_face').selectOption('1')
    await panel.locator('[data-highlight=support_face]').click()
    await input('load_face').selectOption('14')
    await panel.locator('[data-highlight=load_face]').click()
    for (const [k,v] of Object.entries({young_mpa:210000,poisson:.3,force_x:0,force_y:0,force_z:100})) {
      await input(k).fill(String(v))
    }
    const spec={mesh_id:info.mesh_id,candidate_sha256:candidate.candidate_sha256,
      connectors:saved.connectors,young_mpa:210000,poisson:.3,support_face:1,load_face:14,force_n:[0,0,100],confirmed:true}
    const reviewed=panel.locator('[data-reviewed]')
    await reviewed.check()
    await input('force_z').fill('101')
    assert.ok(!await reviewed.isChecked() && await apply.isDisabled() && await check.isDisabled())
    await input('force_z').fill('100')
    await reviewed.check()
    const before=models()
    const applied=await post(endpoint+'validate',()=>apply.click())
    assert.deepEqual(applied,spec)
    await page.waitForFunction(()=>document.querySelector('[data-check-joint]')?.disabled===false)
    assert.deepEqual(models(),before)
    await flush()
    const v=await version()
    const {connectors,confirmed,...conditions}=spec
    assert.deepEqual(v.joint,conditions)
    if (!initial) await shot('applied')
    const model=await post(endpoint+'preflight',()=>check.click())
    assert.deepEqual(model.settings,spec)
    assert.deepEqual(model.active,saved.active)
    assert.equal(model.links.length,1)
    assert.equal(model.links[0].id,spec.connectors[0].id)
    assert.deepEqual(model.links[0].first,left)
    assert.deepEqual(model.links[0].second,right)
    assert.equal(model.active[0].node_count,left.length+right.length)
    for (const k of Object.keys(candidate)) assert.deepEqual(model[k],candidate[k],k)
    assert.equal(model.nodes,info.nodes)
    assert.equal(model.elements,info.elements)
    assert.ok(model.auxiliary_nodes>0 && model.spring_elements>0 && model.equations>0)
    checkDeck(model,regions)
    await page.locator('#ccx-confirm').waitFor()
    assert.deepEqual((await request('jobs')).data.jobs,[])
    assert.equal(submits.length,0)
    return model
  }

  const first=await freeze(true)
  await act('close')
  const model=await freeze(false)
  assert.equal(first.settings.connectors[0].id,model.settings.connectors[0].id)
  assert.notEqual(first.links[0].stiffness[2],model.links[0].stiffness[2])
  assert.notEqual(first.model_id,model.model_id)
  assert.notEqual(first.input_sha256,model.input_sha256)
  assert.equal(sha(file(first)),first.input_sha256)
  assert.deepEqual((await request('models/'+first.model_id)).data,first)
  const spec=model.settings
  for (const bad of [{confirmed:false},{load_face:spec.support_face},
    {connectors:spec.connectors.map(c=>({...c,enabled:false}))}]) {
    await request('preflight',{...spec,...bad},422)
  }
  assert.deepEqual(models(),[first.model_id,model.model_id].sort())
  assert.equal(submits.length,0)
  await shot('freeze')
  await page.click('#ccx-confirm')
  await page.waitForFunction(()=>document.querySelector('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])'),null,{timeout:85000})
  const {data:{jobs},digest:receipt}=await request('jobs')
  assert.equal(jobs.length,1)
  const [job]=jobs
  checkRun(job,model)
  const path='models/'+model.model_id+'/jobs'
  assert.deepEqual(submits,[endpoint+path])
  assert.deepEqual((await request(path,{request_id:job.request_id})).data,job)
  assert.equal((await request('jobs')).digest,receipt)
  await output(job)
  await act('jobs')
  await backup()
  save(label+'.json',{info,first,model,job,receipt})
  console.log('PASS ·',label,job.run_id,job.results.connectors[0].axial_force_n,'N',job.results.connectors[0].axial_displacement_mm,'mm')
}).catch(error=>{console.error(error);process.exitCode=1})
