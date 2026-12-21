'use strict'
// AC-025。VE_ASSEMBLY_FIXTURES 指向三份自建 STEP，VE_ASSEMBLY_HOLES=1 另加两份偏心孔件。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {api,scenario,read,save,sha}=require('./v1-geometry.cjs')

const route=api+'topology-mapping'
const file=name=>join(process.env.VE_ASSEMBLY_FIXTURES,name+'.step')
const identity=[[1,0,0],[0,1,0],[0,0,1]]
const rz90=[[0,-1,0],[1,0,0],[0,0,1]]
// A 与 B 同形。A 从左移到右，+X 侧转为 +Y。B 右移左。C 与 A 交换实体枚举次序。
const cases=[
  {body:1,to:3,rotation:rz90,from:2,id:14,before:[-28,0,4],after:[48,17,4]},
  {body:2,to:2,rotation:identity,from:12,id:12,before:[40,0,8],after:[-48,5,8]},
  {body:3,to:1,rotation:identity,from:18,id:6,before:[0,35,6],after:[-20,35,6]},
]
const bores=[
  {body:1,to:3,rotation:rz90,from:7,id:20,before:[-37,0,4],after:[48,8,4]},
  {body:2,to:2,rotation:identity,from:14,id:13,before:[43,0,4],after:[-45,5,4]},
  {...cases[2],from:20},
]
const near=(a,b)=>a.length===b.length && a.every((x,i)=>Math.abs(x-b[i])<1e-6)
const ordered=ids=>[...ids].sort((a,b)=>a-b)
const digest=value=>sha(JSON.stringify(value))

// 从实际 INP 与面拓扑重建选区，不复用工作台的节点索引或服务生成的选区摘要。
function inspect({info,inp,topo}) {
  const nodes=new Map(),tet=new Map()
  let section
  for (const line of inp.trim().split(/\r?\n/)) {
    if (line.startsWith('*')) {section=line.startsWith('*NODE')?nodes:tet;continue}
    const [id,...values]=line.split(',').map(Number)
    section.set(id,values)
  }
  assert.equal(tet.size,info.elements)
  assert.equal(nodes.size,info.nodes)
  const offsets=[[1,2,3,5,6,7],[1,2,4,5,9,8],[2,3,4,6,10,9],[3,1,4,7,8,10]]
  return (group,ids)=>{
    assert.deepEqual(group.ids,ordered(ids))
    const sides=ids.flatMap(id=>topo.faces.find(f=>f.id===id).sides)
      .sort((a,b)=>a[0]-b[0]||a[1]-b[1])
    const corners=new Set(),mids=new Set()
    for (const [element,side] of sides) {
      const cell=tet.get(element)
      const face=offsets[side-1].map(n=>cell[n-1])
      for (let i=0;i<3;i++) {
        corners.add(face[i])
        if (info.order===1) continue
        const a=nodes.get(face[i]),b=nodes.get(face[(i+1)%3]),mid=face[i+3]
        assert.ok(near(nodes.get(mid),a.map((x,j)=>(x+b[j])/2)))
        mids.add(mid)
      }
    }
    const all=ordered(new Set([...corners,...mids]))
    assert.equal(all.length,corners.size+mids.size)
    assert.equal(group.nodes,all.length)
    assert.equal(group.corners,corners.size)
    assert.equal(group.mids,mids.size)
    assert.equal(group.corner_sha256,digest(ordered(corners)))
    assert.equal(group.mid_sha256,digest(ordered(mids)))
    assert.equal(group.sides,sides.length)
    assert.equal(group.dofs,3*all.length)
    assert.equal(group.selection_sha256,digest([ordered(ids),sides,all]))
    assert.equal(group.dof_sha256,digest(all.map(n=>[n,1,3])))
  }
}

scenario('assembly-mapping',async({page,mesh,waitMesh,act,flush,shot,restart})=>{
  page.setDefaultTimeout(20000)
  const posts=[]
  page.on('request',r=>{
    if(r.method()==='POST' && r.url().startsWith(api)) posts.push(r.url().slice(api.length))
  })
  const noJobs=async()=>{
    assert.deepEqual(posts.filter(path=>/jobs|models|preflight/.test(path)),[])
    assert.deepEqual((await (await fetch(api+'model-jobs')).json()).jobs,[])
    save(restart?'restart-posts.json':'posts.json',posts)
  }
  const snapshot=()=>page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh).map(n=>n.stepMesh))
  const openSupport=async()=>{
    if (!await page.isVisible('[data-map-support]')) await page.click('[data-assembly-support]')
    await page.locator('[data-map-support]').waitFor()
  }
  const exchange=async(name,selector)=>{
    const pending=page.waitForResponse(r=>r.url()===route)
    await page.click(selector)
    const response=await pending,result=await response.json(),request=response.request().postDataJSON()
    save(name+'.json',{request,result})
    assert.ok(response.ok(),result.detail)
    assert.equal(result.algorithm,'step-assembly-support-v1')
    return {result,request}
  }
  const pair=body=>page.locator('[data-instance-pair="'+body+'"]')
  const begin=async(name,coverage='3/3',holes=false)=>{
    await openSupport()
    await page.click('[data-map-support]')
    const source=page.locator('[data-mapping-source] option').filter({hasText:holes?/^holes-source\.step/:/^source\.step/})
    await page.selectOption('[data-mapping-source]',await source.getAttribute('value'))
    const {result}=await exchange(name,'[data-mapping-start]')
    assert.equal(result.instance_coverage,coverage)
    assert.equal(result.instances.length,3)
    assert.deepEqual(result.pairs,[])
    assert.ok(result.positions.every(row=>row.target===null))
    assert.ok((await page.innerText('[data-instance-coverage]')).includes(coverage))
    assert.ok(await page.isDisabled('[data-instance-check]'))
    assert.equal(await page.locator('[data-mapping-apply]:enabled').count(),0)
    if (coverage==='3/3') for (const c of cases) assert.equal(await pair(c.body).inputValue(),'')
    return result
  }
  if (restart) {
    assert.deepEqual(await snapshot(),read('state.json'))
    await act('plus')
    await act('import')
    await page.locator('.vm-recent button').filter({hasText:/^\s*target\.step/}).first().click()
    await waitMesh(read('applied.json').result.target.mesh_sha256)
    assert.equal(await page.locator('[data-face-picker] .s-chips > div').count(),3)
    await begin('reopen')
    await page.keyboard.press('Escape')
    await noJobs()
    console.log('PASS · 两次启动之间保留固定支承，未继承配对或确认')
    return
  }
  const sourceMesh=async(name,items)=>{
    const src=await mesh(file(name),4,2)
    await openSupport()
    const control=text=>page.locator('[data-face-picker]').getByText(text,{exact:true}).click()
    await control('从列表选')
    for (const {from} of items) await page.click('.s-pool [data-face-id="'+from+'"]')
    await page.locator('.s-side').getByText('完成',{exact:true}).click()
    await control('应用')
    await flush()
    assert.deepEqual((await snapshot()).at(-1).versions[0].support.ids,items.map(c=>c.from))
    await shot(name)
    return inspect(src)
  }
  const verifySource=await sourceMesh('source',cases)
  const [original]=await snapshot()
  const bad=await mesh(file('missing'),3,1)
  assert.equal(bad.info.solids,2)
  const blocked=await begin('blocked','2/3')
  for (const item of blocked.instances) {
    assert.deepEqual([...new Set(item.options.map(o=>o.target_body))],item.source_body===3?[1]:[2])
  }
  await shot('blocked')
  await page.keyboard.press('Escape')
  assert.ok(!(await snapshot())[1].versions[0].support?.ids.length)
  await noJobs()
  console.log('PASS · 缺少一个重复实例，最多 2/3，禁止进入面复核')

  const select=async(name,target,verify=verifySource,items=cases)=>{
    const holes=items===bores
    const initial=await begin(name+'-instances','3/3',holes)
    const verifyTarget=inspect(target)
    const pairs=[]
    for (const c of items) {
      const item=initial.instances.find(row=>row.source_body===c.body)
      if (c.body!==3) assert.deepEqual(ordered(new Set(item.options.map(o=>o.target_body))),[2,3])
      const choices=item.options.filter(o=>o.target_body===c.to && near(o.rotation.flat(),c.rotation.flat()))
      assert.equal(choices.length,1)
      const chosen=choices[0]
      assert.deepEqual(chosen.ids,[c.id])
      assert.ok(near(c.rotation.map((row,k)=>row.reduce((s,v,i)=>s+v*c.before[i],chosen.translation_mm[k])),c.after))
      await pair(c.body).selectOption(chosen.transform_sha256)
      pairs.push({source_body:c.body,target_body:c.to,transform_sha256:chosen.transform_sha256})
      if (pairs.length<3) assert.ok(await page.isDisabled('[data-instance-check]'))
    }
    if (name==='cancel') {
      const other=initial.instances.find(r=>r.source_body===1).options.find(o=>o.target_body===2)
      await pair(1).selectOption(other.transform_sha256)
      assert.ok(await page.isDisabled('[data-instance-check]'))
      assert.match(await page.innerText('[data-topology-mapping] [role=alert]'),/重复/)
      await shot('duplicate')
      await pair(1).selectOption(pairs[0].transform_sha256)
    }
    await page.click('[data-instance-locate="0"]')
    assert.match(await page.innerText('.tm-info'),/旋转矩阵/)
    const markers=page.locator('.tm-stage .tm-mark span')
    await markers.nth(1).filter({hasText:'实例 3'}).waitFor()
    assert.deepEqual(await markers.allTextContents(),['实例 1','实例 3'])
    await shot(name+'-pairs')
    const {result,request}=await exchange(name,'[data-instance-check]')
    assert.deepEqual(request.pairs,pairs)
    assert.deepEqual(result.pairs,pairs)
    assert.equal(result.coverage,'3/3')
    assert.equal(result.reviewed,false)
    verify(result.source.support,items.map(c=>c.from))
    verifyTarget(result.target.support,items.map(c=>c.id))
    for (const c of items) {
      const row=result.positions.find(r=>r.source.ids.includes(c.from))
      assert.equal(row.source.body,c.body)
      assert.equal(row.target.body,c.to)
      verify(row.source,[c.from])
      verifyTarget(row.target,[c.id])
      assert.ok(near(row.source.center_mm,c.before))
      assert.ok(near(row.target.center_mm,c.after))
      if (holes && c.body!==3) for (const wall of [row.source,row.target]) {
        assert.equal(wall.kind,'Cylinder')
        assert.ok(near(wall.axis,[0,0,1]))
        assert.ok(near([wall.radius_mm,wall.length_mm],[3,8]))
      }
    }
    if (!holes) assert.ok(near(result.positions.find(r=>r.source.ids[0]===2).target.axis,[0,1,0]))
    await page.locator('[data-mapping-row]').first().waitFor()
    assert.equal(await page.locator('[data-mapping-reselect]').count(),3)
    assert.ok(await page.isDisabled('[data-mapping-confirm]'))
    assert.ok(!await page.isChecked('[data-mapping-confirm]'))
    assert.equal(await page.locator('[data-mapping-reselect][aria-pressed=true]').count(),0)
    return {request,result}
  }
  const confirm=async()=>{
    const buttons=await page.locator('[data-mapping-reselect]').all()
    for (const button of buttons) {
      assert.ok(await page.isDisabled('[data-mapping-confirm]'))
      await button.click()
    }
    assert.ok(await page.isDisabled('[data-mapping-apply]'))
    await page.check('[data-mapping-confirm]')
    assert.ok(await page.isEnabled('[data-mapping-apply]'))
  }
  const positive=await mesh(file('target'),3,1)
  await select('cancel',positive)
  await confirm()
  await page.setViewportSize({width:720,height:860})
  await page.locator('[data-instance-back]').scrollIntoViewIfNeeded()
  await shot('narrow')
  assert.ok(await page.locator('[data-topology-mapping]').evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await page.setViewportSize({width:1440,height:900})
  await page.click('[data-instance-back]')
  assert.ok(await page.isDisabled('[data-instance-check]'))
  for (const c of cases) assert.equal(await pair(c.body).inputValue(),'')
  await page.keyboard.press('Escape')
  assert.ok(!(await snapshot())[2].versions[0].support?.ids.length)
  const proposal=await select('proposal',positive)
  await page.locator('[data-mapping-row] [data-locate]').first().click()
  await page.locator('.tm-stage canvas').nth(1).waitFor()
  assert.equal(await page.locator('.tm-stage .tm-mark span').nth(1).textContent(),'B3·F14')
  await shot('locate')
  await page.click('.tm-info summary')
  const evidence=page.locator('.tm-info pre')
  await evidence.nth(1).waitFor()
  for (const [i,key] of ['source','target'].entries()) {
    assert.ok((await evidence.nth(i).textContent()).includes(proposal.result.positions[0][key].dof_sha256))
  }
  await shot('evidence')
  await page.click('.tm-info summary')
  await confirm()
  await shot('review')
  // 穿越工作页重绘断点，未改动的来源与目标仍可应用，旧网格继续拒绝。
  await page.setViewportSize({width:720,height:860})
  await page.locator('[data-mapping-apply]:enabled').waitFor()
  await page.setViewportSize({width:1440,height:900})
  const applied=await exchange('applied','[data-mapping-apply]')
  assert.equal(applied.result.reviewed,true)
  assert.equal(applied.result.review_sha256,proposal.result.review_sha256)
  assert.deepEqual(applied.result.positions,proposal.result.positions)
  assert.deepEqual(applied.result.ids,[6,12,14])
  await page.locator('[data-topology-mapping]').waitFor({state:'detached'})
  await waitMesh(positive.info.mesh_sha256)
  const support=(await snapshot())[2].versions[0].support
  assert.deepEqual(support,{mesh_id:positive.info.mesh_id,ids:[6,12,14],sets:[]})
  assert.equal(await page.inputValue('[name=support]'),'faces')
  assert.match(await page.innerText('[data-region]'),/206 个单元面 · 138 节点/)
  assert.deepEqual((await snapshot())[0],original)
  await shot('applied')
  console.log('PASS · 逐体配对、逐面重选、取消复核、应用，旋转 +X 到 +Y，C3D10 → C3D4')

  const reject=async(name,request,reason)=>{
    const response=await page.request.post(route,{data:request,headers:{'X-VE-Workspace':await page.evaluate(()=>VE.session.workspace)}})
    const result=await response.json()
    save(name+'.json',{request,result,status:response.status()})
    assert.equal(response.status(),422)
    assert.match(result.detail,reason)
  }
  const wrong=structuredClone(applied.request)
  const selections=wrong.review.selections
  const firstIds=selections[0].ids
  selections[0].ids=selections[1].ids
  selections[1].ids=firstIds
  await reject('wrong-faces',wrong,/位置|重选|面/)
  await reject('missing-body',{...read('blocked.json').request,review:applied.request.review},/2\/3/)
  const duplicate=structuredClone(applied.request)
  const first=proposal.result.instances.find(i=>i.source_body===1)
  const clash=first.options.find(o=>o.target_body===2)
  duplicate.pairs[0]={source_body:1,target_body:2,transform_sha256:clash.transform_sha256}
  await reject('duplicate-body',duplicate,/重复/)
  // B 关于 Z 轴转 180° 后仍是顶面，不能以面并集相同为由复用确认。
  const changed=structuredClone(applied.request)
  const second=proposal.result.instances.find(i=>i.source_body===2)
  changed.pairs[1].transform_sha256=second.options.find(o=>o.target_body===2 && o.ids[0]===12 &&
    o.transform_sha256!==changed.pairs[1].transform_sha256).transform_sha256
  await reject('stale-orientation',changed,/旧确认失效/)
  const next=await mesh(null,5,2)
  const remesh=await select('remesh',next)
  assert.notEqual(remesh.result.review_sha256,applied.result.review_sha256)
  await reject('stale',{...remesh.request,review:applied.request.review},/旧确认失效/)
  await page.keyboard.press('Escape')
  assert.ok(!(await snapshot())[2].versions[1].support)
  await page.click('[data-mesh-index="0"]')
  await waitMesh(positive.info.mesh_sha256)
  assert.deepEqual((await snapshot())[2].versions[0].support,support)
  if (process.env.VE_ASSEMBLY_HOLES==='1') {
    const verifyWalls=await sourceMesh('holes-source',bores)
    const goal=await mesh(file('holes-target'),3,1)
    await select('holes',goal,verifyWalls,bores)
    await confirm()
    await shot('holes-review')
    const receipt=await exchange('holes-applied','[data-mapping-apply]')
    assert.equal(receipt.result.reviewed,true)
    assert.deepEqual(receipt.result.ids,[6,13,20])
    await page.locator('[data-topology-mapping]').waitFor({state:'detached'})
    await waitMesh(goal.info.mesh_sha256)
    assert.deepEqual((await snapshot()).at(-1).versions[0].support.ids,[6,13,20])
    assert.deepEqual((await snapshot())[2].versions[0].support,support)
    console.log('PASS · 两个偏心孔与一个平面，核对孔心、轴、半径、深度及节点集合')
  }
  save('state.json',await snapshot())
  await noJobs()
  console.log('PASS · 同一并集错位拒绝，新网格全新配对后拒绝旧确认。未提交求解')
},0).catch(error=>{console.error(error);process.exitCode=1})
