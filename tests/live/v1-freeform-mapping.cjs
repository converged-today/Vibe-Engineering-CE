'use strict'
// AC-025。VE_FREEFORM_FIXTURES 指向 v1-freeform-fixtures.py 输出。只复核映射，实算另行确认。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {api,scenario,read,save,sha}=require('./v1-geometry.cjs')

const file=name=>join(process.env.VE_FREEFORM_FIXTURES,name)
const manifest=JSON.parse(readFileSync(file('manifest.json'),'utf8'))
const {source,target,wrong,pairs}=manifest
const route=api+'topology-mapping'
const sorted=ids=>[...ids].sort((a,b)=>a-b)
const digest=data=>sha(JSON.stringify(data))
const near=(a,b)=>a.length===b.length && a.every((v,i)=>Math.abs(v-b[i])<=1e-5)
const byBody=(list,id)=>list.find(item=>item.source_body===id)

// 按 INP 的 CalculiX S1–S4 和六条棱重建选区。独立复算固定节点和三向约束摘要。
function inspect({info,inp,topo}) {
  const nodes=new Map(),cells=new Map()
  let section
  for(const line of inp.trim().split(/\r?\n/)) {
    if(line.startsWith('*')) {
      section=line==='*NODE'?nodes:cells
      continue
    }
    const [id,...values]=line.split(',').map(Number)
    section.set(id,values)
  }
  assert.equal(nodes.size,info.nodes)
  assert.equal(cells.size,info.elements)
  const offsets=[[0,1,2],[0,1,3],[1,2,3],[0,2,3]]
  const edges=[[0,1],[1,2],[2,0],[0,3],[1,3],[2,3]]
  return (group,ids)=>{
    assert.deepEqual(group.ids,sorted(ids))
    const faces=ids.map(id=>topo.faces.find(face=>face.id===id))
    for(const face of faces) {
      assert.match(face.kind,/BSpline/i)
      if(group.body) assert.equal(face.body,group.body)
    }
    const sides=faces.flatMap(f=>f.sides).sort((a,b)=>a[0]-b[0]||a[1]-b[1])
    const corners=new Set(),mids=new Set()
    for(const [e,s] of sides) {
      const cell=cells.get(e),indices=offsets[s-1]
      for(const i of indices) corners.add(cell[i])
      if(info.order===2) edges.forEach(([a,b],i)=>{
        if(!indices.includes(a)||!indices.includes(b)) return
        const mid=cell[i+4]
        assert.ok(near(nodes.get(mid),nodes.get(cell[a]).map((v,k)=>(v+nodes.get(cell[b])[k])/2)))
        mids.add(mid)
      })
    }
    const all=sorted(new Set([...corners,...mids]))
    assert.equal(all.length,corners.size+mids.size)
    assert.equal(mids.size>0,info.order===2)
    assert.equal(group.nodes,all.length)
    assert.equal(group.corners,corners.size)
    assert.equal(group.mids,mids.size)
    assert.equal(group.sides,sides.length)
    assert.equal(group.dofs,3*all.length)
    assert.equal(group.corner_sha256,digest(sorted(corners)))
    assert.equal(group.mid_sha256,digest(sorted(mids)))
    assert.equal(group.selection_sha256,digest([sorted(ids),sides,all]))
    assert.equal(group.dof_sha256,digest(all.map(n=>[n,1,3])))
  }
}

scenario('freeform-mapping',async({page,mesh,waitMesh,act,flush,shot,restart})=>{
  page.setDefaultTimeout(30000)
  const posts=[]
  page.on('request',r=>{
    if(r.method()==='POST' && r.url().startsWith(api)) posts.push(r.url().slice(api.length))
  })
  const noJobs=async()=>{
    save(restart?'restart-posts.json':'posts.json',posts)
    assert.deepEqual(posts.filter(path=>/models|jobs|preflight/.test(path)),[])
    assert.deepEqual((await (await fetch(api+'model-jobs')).json()).jobs,[])
  }
  const state=()=>page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh).map(n=>n.stepMesh))
  const openSupport=async()=>{
    if(!await page.isVisible('[data-map-support]')) await page.click('[data-assembly-support]')
    await page.locator('[data-map-support]').waitFor()
  }
  const build=async item=>{
    const data=await mesh(file(item.file),item.size,item.order)
    assert.equal(data.info.input_sha256,item.sha256)
    assert.equal(data.info.solids,pairs.length)
    assert.equal(data.info.order,item.order)
    return data
  }
  const exchange=async(name,selector)=>{
    const pending=page.waitForResponse(r=>r.url()===route,{timeout:75000})
    await page.click(selector)
    const response=await pending,result=await response.json(),request=response.request().postDataJSON()
    save(name+'.json',{request,result})
    assert.ok(response.ok(),result.detail)
    assert.equal(result.algorithm,'step-assembly-support-v1')
    return {request,result}
  }
  const reject=async(name,request,pattern)=>{
    const headers={'X-VE-Workspace':await page.evaluate(()=>VE.session.workspace)}
    const response=await page.request.post(route,{data:request,headers,timeout:75000})
    const result=await response.json()
    save(name+'.json',{request,result,status:response.status()})
    assert.equal(response.status(),422)
    assert.match(result.detail,pattern)
  }
  const select=body=>page.locator('[data-instance-pair="'+body+'"]')
  const begin=async(name,coverage='3/3')=>{
    await openSupport()
    await page.click('[data-map-support]')
    const option=page.locator('[data-mapping-source] option').filter({hasText:source.file})
    await page.selectOption('[data-mapping-source]',await option.getAttribute('value'))
    const initial=await exchange(name,'[data-mapping-start]')
    const {result}=initial
    assert.equal(result.reviewed,false)
    assert.equal(result.instance_coverage,coverage)
    assert.deepEqual(result.pairs,[])
    assert.equal(result.instances.length,pairs.length)
    assert.ok(result.positions.every(row=>!row.target))
    assert.ok((await page.innerText('[data-instance-coverage]')).includes(coverage))
    for(const p of pairs) assert.equal(await select(p.source_body).inputValue(),'')
    assert.ok(await page.isDisabled('[data-instance-check]'))
    assert.equal(await page.locator('[data-mapping-apply]:enabled').count(),0)
    return initial
  }
  if(restart) {
    assert.deepEqual(await state(),read('state.json'))
    await act('plus')
    await act('import')
    await page.locator('.vm-recent button').filter({hasText:/^\s*target\.step/}).first().click()
    await waitMesh(read('applied.json').result.target.mesh_sha256)
    assert.equal(await page.locator('[data-face-picker] .s-chips > div').count(),pairs.length)
    await begin('reopen')
    await shot('reopen')
    await page.keyboard.press('Escape')
    await noJobs()
    console.log('PASS · 已应用目标支承保留，重开须重新配对，无运行授权')
    return
  }
  save('fixtures.json',manifest)
  const verifySource=inspect(await build(source))
  await openSupport()
  const control=text=>page.locator('[data-face-picker]').getByText(text,{exact:true}).click()
  await control('从列表选')
  for(const id of source.ids) await page.click('.s-pool [data-face-id="'+id+'"]')
  await page.locator('.s-side').getByText('完成',{exact:true}).click()
  await control('应用')
  await flush()
  const [original]=await state()
  assert.deepEqual(original.versions[0].support.ids,sorted(source.ids))
  await shot('source')

  await build(wrong)
  const blocked=await begin('blocked','2/3')
  const altered=pairs.find(p=>p.name==='C')
  const before=target.parts.find(p=>p.name===altered.name)
  const after=wrong.parts.find(p=>p.name===altered.name)
  for(const field of ['bounds_mm','center_mm','corners_mm']) assert.ok(near(before[field].flat(),after[field].flat()))
  assert.ok(near([before.volume_mm3,before.area_mm2],[after.volume_mm3,after.area_mm2]))
  assert.ok(!near(before.interior_mm,after.interior_mm))
  assert.deepEqual(byBody(blocked.result.instances,altered.source_body).options,[])
  await shot('blocked')
  await page.keyboard.press('Escape')
  assert.ok(!(await state())[1].versions[0].support?.ids.length)
  console.log('PASS · 同包围盒、同边界的曲面改型仅 2/3，禁止应用')

  const propose=async(name,data)=>{
    const {result:initial}=await begin(name+'-instances')
    const verifyTarget=inspect(data)
    const choices=[]
    for(const p of pairs) {
      const {source_body,target_body}=p
      const {options}=byBody(initial.instances,source_body)
      if(p.name!=='C') assert.deepEqual(sorted(new Set(options.map(o=>o.target_body))),
        sorted(pairs.filter(c=>c.name!=='C').map(c=>c.target_body)))
      const candidates=options.filter(o=>o.target_body===target_body &&
        near(o.rotation.flat(),p.rotation.flat()) && near(o.translation_mm,p.translation_mm))
      assert.equal(candidates.length,1)
      const [{transform_sha256,ids}]=candidates
      assert.deepEqual(ids,[p.target_face])
      await select(source_body).selectOption(transform_sha256)
      choices.push({source_body,target_body,transform_sha256})
      if(choices.length<pairs.length) assert.ok(await page.isDisabled('[data-instance-check]'))
    }
    if(name==='proposal') {
      const [a,b]=choices
      const conflict=byBody(initial.instances,a.source_body).options.find(o=>o.target_body===b.target_body)
      await select(a.source_body).selectOption(conflict.transform_sha256)
      assert.ok(await page.isDisabled('[data-instance-check]'))
      assert.match(await page.innerText('[data-topology-mapping] [role=alert]'),/重复/)
      await shot('duplicate')
      await select(a.source_body).selectOption(a.transform_sha256)
      await page.click('[data-instance-locate="0"]')
      await page.locator('.tm-stage .tm-mark span').nth(1).filter({hasText:'实例 '+a.target_body}).waitFor()
      assert.match(await page.innerText('.tm-info'),/旋转矩阵/)
      await shot('pairs')
      // 单次合成坏回执，验证浏览器独立阻断。后续预览与应用均重新取得完整服务响应。
      await page.route(route,async intercepted=>{
        const response=await intercepted.fetch({timeout:75000})
        const json=await response.json()
        if(!response.ok()) return intercepted.fulfill({response})
        delete json.positions[0].occ
        await intercepted.fulfill({response,json})
      },{times:1})
      await page.click('[data-instance-check]')
      const warning=page.locator('[data-topology-mapping] [role=alert]').filter({hasText:'曲面或边界证据'})
      await warning.waitFor({timeout:75000})
      assert.equal(await page.locator('[data-mapping-apply]').count(),0)
      save('synthetic-missing-evidence.json',{removed:'positions[0].occ',warning:await warning.innerText()})
      await shot('synthetic-missing-evidence')
    }
    const proposal=await exchange(name,'[data-instance-check]')
    const {result}=proposal
    assert.deepEqual(proposal.request.pairs,choices)
    assert.deepEqual(result.pairs,choices)
    assert.equal(result.coverage,'3/3')
    assert.equal(result.reviewed,false)
    verifySource(result.source.support,source.ids)
    verifyTarget(result.target.support,target.ids)
    await page.locator('[data-mapping-row]').first().waitFor()
    assert.equal(await page.locator('[data-mapping-reselect]').count(),pairs.length)
    assert.equal(await page.locator('[data-mapping-reselect][aria-pressed=true]').count(),0)
    assert.ok(await page.isDisabled('[data-mapping-confirm]'))
    for(const [i,row] of result.positions.entries()) {
      const p=byBody(pairs,row.source.body)
      assert.equal(row.target.body,p.target_body)
      verifySource(row.source,[p.source_face])
      verifyTarget(row.target,[p.target_face])
      const occ=row.occ
      assert.ok(occ.surface_samples>=6 && occ.loops>0 && occ.edges>=occ.loops)
      assert.equal(occ.boundary_samples,17*occ.edges)
      assert.ok(occ.tolerance_mm>0 && occ.tolerance_mm<=1e-5)
      assert.ok(occ.max_normal_error>=0 && occ.max_normal_error<=1e-5)
      for(const d of [occ.max_surface_mm,occ.max_boundary_mm,row.source.max_corner_mm,row.target.max_corner_mm])
        assert.ok(d>=0 && d<=occ.tolerance_mm)
      for(const face of [row.source,row.target]) assert.ok(Math.abs(face.area_mm2/occ.common_area_mm2-1)<1e-7)
      const moved=p.rotation.map((r,k)=>r.reduce((s,x,j)=>s+x*row.source.point_mm[j],p.translation_mm[k]))
      assert.ok(near(moved,row.target.point_mm))
      if(name!=='proposal') continue
      await page.click('[data-locate="'+i+'"]')
      const label='B'+p.target_body+'·F'+p.target_face
      const marks=page.locator('.tm-stage .tm-mark span')
      await marks.nth(1).filter({hasText:label}).waitFor()
      assert.deepEqual(await marks.allTextContents(),[row.label,label])
      const evidence=await page.innerText('[data-freeform-evidence]')
      assert.ok(evidence.includes(occ.surface_samples+' 点') && evidence.includes(occ.boundary_samples+' 点'))
      if(i===0) {
        await page.locator('.tm-tools').getByText('网格线').click()
        await shot('locate')
        await page.locator('.tm-info summary').filter({hasText:'单元侧'}).click()
        const details=page.locator('.tm-info pre')
        await details.nth(1).waitFor()
        for(const [j,group] of [row.source,row.target].entries()) {
          const text=await details.nth(j).textContent()
          assert.ok(text.includes(group.dof_sha256) && text.includes(group.selection_sha256))
        }
        await shot('evidence')
      }
    }
    return proposal
  }

  const goal=await build(target)
  assert.notEqual(goal.info.input_sha256,blocked.result.target.input_sha256)
  const proposal=await propose('proposal',goal)
  for(const button of await page.locator('[data-mapping-reselect]').all()) {
    assert.ok(await page.isDisabled('[data-mapping-confirm]'))
    await button.click()
  }
  assert.ok(await page.isDisabled('[data-mapping-apply]'))
  await page.check('[data-mapping-confirm]')
  await shot('review')
  await page.setViewportSize({width:720,height:860})
  await page.locator('[data-mapping-apply]:enabled').scrollIntoViewIfNeeded()
  assert.ok(await page.locator('[data-topology-mapping]').evaluate(el=>el.scrollWidth<=el.clientWidth+1))
  await shot('narrow')
  await page.setViewportSize({width:1440,height:900})
  const applied=await exchange('applied','[data-mapping-apply]')
  assert.equal(applied.result.reviewed,true)
  assert.equal(applied.result.review_sha256,proposal.result.review_sha256)
  assert.deepEqual(applied.result.positions,proposal.result.positions)
  assert.deepEqual(applied.result.ids,sorted(target.ids))
  await page.locator('[data-topology-mapping]').waitFor({state:'detached'})
  await waitMesh(goal.info.mesh_sha256)
  const support={mesh_id:goal.info.mesh_id,ids:sorted(target.ids),sets:[]}
  assert.deepEqual((await state())[2].versions[0].support,support)
  assert.equal(await page.inputValue('[data-modal-setup] [name=support]'),'faces')
  const {sides,nodes}=applied.result.target.support
  assert.ok((await page.innerText('[data-region]')).includes(sides+' 个单元面 · '+nodes+' 节点'))
  await shot('applied')
  console.log('PASS · 样条面逐体变换与逐面复核、双视图定位、换序和异阶网格',applied.result.target.support)

  const swapped=structuredClone(applied.request)
  const [one,two]=swapped.review.selections
  const first=one.ids
  one.ids=two.ids
  two.ids=first
  await reject('wrong-faces',swapped,/位置|重选/)
  await reject('wrong-surface',{...blocked.request,review:applied.request.review},/2\/3/)
  const changed=structuredClone(applied.request)
  for(const p of changed.pairs.slice(0,2)) {
    const other=byBody(proposal.result.instances,p.source_body).options.find(o=>o.target_body!==p.target_body)
    p.target_body=other.target_body
    p.transform_sha256=other.transform_sha256
  }
  await reject('swapped-instances',changed,/旧确认失效/)
  const next=await mesh(null,source.size,source.order)
  const remesh=await propose('remesh',next)
  assert.notEqual(remesh.result.review_sha256,applied.result.review_sha256)
  await reject('stale',{...remesh.request,review:applied.request.review},/旧确认失效/)
  await page.keyboard.press('Escape')
  assert.ok(!(await state())[2].versions[1].support)
  await page.click('[data-mesh-index="0"]')
  await waitMesh(goal.info.mesh_sha256)
  const records=await state()
  assert.deepEqual(records[0],original)
  assert.equal(records[2].selected,0)
  assert.deepEqual(records[2].versions[0].support,support)
  save('state.json',records)
  await noJobs()
  console.log('PASS · 总选区相同但面错位、重复件互换和换网格复用旧确认均被拒绝，无求解')
},0).catch(e=>{console.error(e);process.exitCode=1})
