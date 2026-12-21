'use strict'
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {scenario,api,work,read,save,sha,sample}=require('./v1-geometry.cjs')
const jobs=async()=> (await (await fetch(api+'model-jobs')).json()).jobs

// 独立按输入文件定位完整孔壁。角点检查圆柱，直边二次节点取弦中点。
function holes({inp,topo},front) {
  const nodes=new Map(),tet=new Map()
  let data
  for (const line of inp.trim().split(/\r?\n/)) {
    if(line.startsWith('*')){data=line.startsWith('*NODE')?nodes:tet;continue}
    const [id,...row]=line.split(',').map(Number)
    data.set(id,row)
  }
  const faces=[[1,2,3,5,6,7],[1,2,4,5,9,8],[2,3,4,6,10,9],[3,1,4,7,8,10]]
  const regions=[]
  for (let i=0;i<(front?8:1);i++){
    const x=front?50*Math.sin(i*Math.PI/4):20,y=front?50*Math.cos(i*Math.PI/4):10
    const matches=topo.faces.filter(f=>f.kind==='Cylinder'&&f.sides.every(([el,s])=>
      faces[s-1].slice(0,3).every(n=>{
        const [u,v]=nodes.get(tet.get(el)[n-1])
        return Math.abs(Math.hypot(u-x,v-y)-4)<1e-5
      })))
    assert.ok(matches.length,'缺少孔位 '+(i+1))
    const corners=new Set(),mids=new Set(),sides=matches.flatMap(m=>m.sides)
    for(const [el,s] of sides) {
      const row=faces[s-1].map(n=>tet.get(el)[n-1])
      for(let j=0;j<3;j++){
        const a=nodes.get(row[j]),b=nodes.get(row[(j+1)%3]),c=nodes.get(row[j+3])
        assert.ok(a.every((v,k)=>Math.abs((v+b[k])/2-c[k])<1e-6))
        corners.add(row[j]);mids.add(row[j+3])
      }
    }
    const z=[...corners].map(i=>nodes.get(i)[2])
    assert.ok(Math.abs(Math.min(...z))<1e-6 && Math.abs(Math.max(...z)-6)<1e-6)
    regions.push({position:i+1,x,y,ids:matches.map(f=>f.id),sides,corners:[...corners],mids:[...mids]})
  }
  assert.equal(new Set(regions.flatMap(h=>h.ids)).size,regions.flatMap(h=>h.ids).length)
  return regions
}

scenario('surfaces',async({page,mesh,act,waitMesh,shot,flush,backup,restart,submits})=>{
  const front=process.env.VE_V1_A_STEP
  const controls=page.locator('[data-face-picker]')
  const click=text=>controls.locator('button').filter({hasText:text}).first().click()
  if(restart) {
    const {job,ids,info,name}=read('surfaces.json')
    assert.deepEqual((await jobs()).map(j=>j.run_id),[job.run_id])
    await act('plus');await act('import')
    await page.locator('.vm-recent button').filter({hasText:name}).first().click()
    await waitMesh(info.mesh_sha256)
    await controls.locator('select[aria-label="使用命名选集"]').waitFor()
    assert.equal(await page.inputValue('[name=support]'),'faces')
    assert.equal(await controls.locator('.s-chips > div').count(),ids.length)
    await shot('reopen')
    console.log('PASS · 重启后同版选集、应用支承与记录，零重发')
    return
  }
  const blind=await mesh(sample('complex-blind'))
  assert.equal(blind.info.strategy,'cone-rings')
  assert.ok(blind.topo.faces.some(f=>f.kind==='Cone' && f.sides.length>0))
  await page.locator('[data-adapted]').waitFor()
  await shot('blind')
  const flange=await mesh(sample('complex-flange'))
  assert.ok(flange.topo.faces.some(f=>f.kind==='Cone'))
  assert.ok(flange.topo.faces.filter(f=>f.kind==='Cylinder').length>=8)
  await shot('flange')
  const canvas=page.locator('.vm-stage canvas')
  const box=await canvas.boundingBox()
  let picked=false
  for(const t of [.36,.43,.6,.68,.31,.54]) {
    await page.mouse.click(box.x+box.width*t,box.y+box.height*.51)
    await page.waitForTimeout(100)
    if(await controls.locator('.s-chips > div').count()) {picked=true;break}
  }
  assert.ok(picked,'三维点击未拾取')
  await click('取消')
  assert.equal(await controls.locator('.s-chips > div').count(),0)

  const file=front||sample('plate-hole')
  const first=await mesh(file)
  const {info,topo,inp}=await mesh(null,front?8:3,2)
  const regions=holes({topo,inp},!!front)
  const ids=regions.flatMap(h=>h.ids)
  const labels=[...new Set(regions.flatMap(h=>h.corners.concat(h.mids)))].sort((a,b)=>a-b)
  const sides=regions.flatMap(h=>h.sides)
  const mids=regions.reduce((s,h)=>s+h.mids.length,0)
  await click('从列表选')
  for (const id of ids) await page.click('.s-pool [data-face-id="'+id+'"]')
  await page.locator('.s-side').getByText('完成',{exact:true}).click()
  await click('保存选集')
  await page.locator('dialog input').fill('安装孔壁')
  await page.locator('dialog button[type=submit]').click()
  await click('清空')
  await controls.locator('select[aria-label="使用命名选集"]').selectOption('0')
  await click('应用')
  await flush()
  assert.equal(await page.inputValue('[name=support]'),'faces')
  assert.ok((await page.innerText('[data-region]')).includes(sides.length+' 个单元面 · '+labels.length+' 节点'))
  await shot('selection')
  await page.click('[data-mesh-index="0"]')
  await waitMesh(first.info.mesh_sha256)
  await controls.locator('.s-chips').waitFor()
  assert.equal(await controls.locator('.s-chips > div').count(),0)
  assert.equal(await page.inputValue('[name=support]'),'')
  await page.click('[data-mesh-index="1"]')
  await waitMesh(info.mesh_sha256)
  assert.equal(await page.inputValue('[name=support]'),'faces')
  // AC-030 · 选择个人库常量副本，切换材料和移除密度均不能沿用旧值求解。
  const saveMaterial=async material=>{
    const reply=await fetch(api+'materials',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({material})})
    const item=await reply.json()
    assert.ok(reply.ok,item.detail)
    return item
  }
  const constant={name:'铝板试样',source:'回归试样',young_mpa:70000,poisson:.33}
  await saveMaterial(constant)
  const pick=async name=>{
    await page.locator('.vs-library [data-material]').filter({hasText:name}).click()
    await page.click('[data-lib-use]')
  }
  const entry=await saveMaterial({...constant,name:'铝板含密度',density_kg_m3:2700})
  await page.click('[data-modal-library]')
  await pick('铝板试样')
  await page.locator('[data-lib-status]').filter({hasText:'需要密度'}).waitFor()
  assert.equal(await page.inputValue('[name=young]'),'')
  await shot('missing-property')
  await pick('铝板含密度')
  for(const [k,v] of Object.entries({young:70000,poisson:.33,density:2700,modes:6}))
    assert.equal(await page.inputValue('[name='+k+']'),String(v))
  assert.ok((await page.innerText('[data-modal-material]')).includes(entry.id))
  const preflights=[]
  page.on('request',req=>{if(req.url()===api+'surface-models')preflights.push(req.url())})
  await page.fill('[name=density]','')
  await page.click('[data-preflight]')
  assert.match(await page.innerText('[data-modal-setup] [role=alert]'),/实体 1.*密度/)
  assert.equal(await page.innerText('[data-modal-material]'),'')
  assert.deepEqual(preflights,[])
  assert.deepEqual(await jobs(),[])
  await shot('removed-density')
  await page.click('[data-modal-library]')
  await pick('铝板含密度')
  await click('清空')
  await page.click('[data-preflight]')
  assert.match(await page.innerText('[data-modal-setup] [role=alert]'),/尚未应用/)
  await click('取消')
  const response=page.waitForResponse(api+'surface-models')
  await page.click('[data-preflight]')
  const result=await response,model=await result.json()
  assert.ok(result.ok(),model.detail)
  assert.equal(model.constrained_dofs,labels.length*3)
  await page.locator('[data-modal-source]').filter({hasText:entry.id}).waitFor()
  assert.equal(preflights.length,1)
  await shot('material-source')
  assert.deepEqual(await jobs(),[])
  assert.equal(submits.length,0)
  await page.click('#ccx-confirm')
  await page.waitForFunction(()=>document.querySelector('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete])'),null,{timeout:90000})
  const [job]=await jobs()
  assert.equal(job.status,'completed',job.message)
  assert.equal(job.frequencies_hz.length,6)
  const raw=readFileSync(join(work,'model-jobs',job.job_id,'source.inp'),'utf8')
  assert.equal(sha(raw),job.input_sha256)
  assert.ok(raw.includes(info.mesh_id)&&raw.includes(info.topology_sha256))
  assert.match(raw,/\*BOUNDARY\nFIXED,1,3/)
  const actual=raw.split('*NSET,NSET=FIXED\n')[1].split('\n*')[0].split(/[\n,]/).map(Number)
  assert.deepEqual(actual,labels)
  await act('ccxResult:'+job.job_id)
  await page.locator('[data-mode="6"]').waitFor()
  await shot('results')
  await act('close');await act('jobs')
  await backup()
  const name=file.split(/[\\/]/).pop()
  save('surfaces.json',{name,ids,info,regions,mids,labels,job,flange:flange.info,blind:blind.info})
  console.log('PASS · 实物选面、版本隔离及六阶模态',name,ids,sides.length,labels.length,mids,job.run_id,job.frequencies_hz)
}).catch(e=>{console.error(e);process.exitCode=1})
