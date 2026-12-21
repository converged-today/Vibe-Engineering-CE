'use strict'
// AC-004、025。只生成网格和复核支承，不发起预检查或求解。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync,writeFileSync}=require('node:fs')
const {scenario,api,work,read,save,sha}=require('./v1-geometry.cjs')
const route=api+'topology-mapping'
const front=process.env.VE_V1_A_STEP
const fixtures=process.env.VE_MAPPING_FIXTURES
const original=[45,46,47,48,49,50,51,52]

function swapped() {
  const bytes=readFileSync(front)
  assert.equal(sha(bytes),'14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804')
  // 保持两套真实曲面、边环和实体，只互换 R05 中 H02 与 H08 的壳枚举顺序。
  const text=bytes.toString('latin1').replace(/#(2115|2199)=ADVANCED_FACE\(''/g,"#$1=ADVANCED_FACE('Mount'")
    .replace(/CLOSED_SHELL\([^;]+;/,s=>s.replace(/#2115|#2199/g,id=>id==='#2115'?'#2199':'#2115'))
  assert.equal(text.match(/ADVANCED_FACE\('Mount'/g).length,2)
  assert.match(text,/CLOSED_SHELL\([^;]*#2102,#2199,[^;]*#2186,#2115/)
  const file=join(work,'R05-same-name.step')
  writeFileSync(file,text,'latin1')
  return file
}

scenario('topology',async({page,mesh,act,shot,flush,restart,waitMesh})=>{
  page.setDefaultTimeout(35000)
  const posts=[]
  page.on('request',r=>{
    if(r.method()==='POST' && r.url().startsWith(api)) posts.push(r.url().slice(api.length))
  })
  const assertNoJobs=async()=>{
    assert.deepEqual(posts.filter(path=>/jobs|models|preflight/.test(path)),[])
    assert.deepEqual((await (await fetch(api+'model-jobs')).json()).jobs,[])
  }
  const open=async name=>{
    await act('plus');await act('import')
    await page.locator('.vm-recent button').filter({hasText:name}).first().click()
  }
  const begin=async name=>{
    await page.click('[data-map-support]')
    await page.selectOption('[data-mapping-source]','0')
    const pending=page.waitForResponse(r=>r.url()===route)
    await page.click('[data-mapping-start]')
    const response=await pending, result=await response.json()
    save(name+'.json',{request:response.request().postDataJSON(),result})
    assert.ok(response.ok(),result.detail)
    await page.locator('[data-mapping-coverage]').waitFor()
    await page.locator('.tm-stage canvas').first().waitFor()
    assert.equal(await page.locator('.tm-stage canvas').count(),2)
    assert.ok(await page.isDisabled('[data-mapping-apply]'))
    assert.ok(!await page.isChecked('[data-mapping-confirm]'))
    assert.equal(await page.locator('[data-mapping-reselect][aria-pressed=true]').count(),0)
    return result
  }
  const choose=async()=>{
    for(const btn of await page.locator('[data-mapping-reselect]').all()) await btn.click()
    assert.ok(await page.isDisabled('[data-mapping-apply]'))
    await page.check('[data-mapping-confirm]')
    assert.ok(await page.isEnabled('[data-mapping-apply]'))
  }
  const apply=async name=>{
    const pending=page.waitForResponse(r=>r.url()===route)
    await page.click('[data-mapping-apply]')
    const response=await pending, result=await response.json()
    save(name+'.json',{request:response.request().postDataJSON(),result})
    assert.equal(result.reviewed,true)
    await page.locator('[data-topology-mapping]').waitFor({state:'detached'})
    await flush()
    return result
  }
  if(restart) {
    const {result}=read('applied.json')
    await open('R05-split-H01.step')
    await waitMesh(result.target.mesh_sha256)
    assert.equal(await page.locator('.s-chips > div').count(),9)
    await begin('reopen')
    await page.keyboard.press('Escape')
    await assertNoJobs()
    console.log('PASS · 重开保留目标面，不保留复核授权')
    return
  }

  const control=text=>page.locator('[data-face-picker]').getByText(text,{exact:true}).click()
  const src=await mesh(front,8,2)
  assert.equal(src.info.mesh_id,'322504d7ce38190559ea32f1ddf0a4913e45819a4e1dd4b552fba2f11feb231b')
  await control('从列表选')
  for(const id of original) await page.click('.s-pool [data-face-id="'+id+'"]')
  await page.locator('.s-side').getByText('完成',{exact:true}).click()
  await control('应用')
  await flush()

  const bad=await mesh(join(fixtures,'R05-split-H01-missing-H04.step'),10,2)
  assert.ok(Math.abs(bad.info.volume_mm3-src.info.volume_mm3-96*Math.PI)<1e-4)
  const blocked=await begin('blocked')
  assert.equal(blocked.coverage,'7/8')
  assert.deepEqual(blocked.missing,['H04'])
  assert.equal(blocked.target.support.ids.length,8)
  assert.equal(blocked.positions[0].target.ids.length,2)
  assert.equal(blocked.positions[3].target,null)
  assert.match(await page.innerText('[data-mapping-coverage]'),/7\/8.*H04/)
  assert.ok(await page.isDisabled('[data-mapping-confirm]'))
  await shot('blocked')
  await page.click('[data-mapping-row=H01] [data-locate]')
  await shot('split')
  await page.click('.tm-info summary')
  await page.locator('.tm-info pre').nth(1).waitFor()
  assert.ok((await page.innerText('.tm-info pre:nth-of-type(2)')).includes(blocked.positions[0].target.dof_sha256))
  await page.setViewportSize({width:720,height:860})
  await shot('narrow')
  assert.ok(await page.evaluate(()=>{
    const el=document.querySelector('[data-topology-mapping]')
    return el.scrollWidth<=el.clientWidth+1
  }))
  await page.setViewportSize({width:1440,height:900})
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('.s-chips > div').count(),0)
  await assertNoJobs()

  await mesh(swapped(),8,2)
  const sym=await begin('same-name')
  assert.equal(sym.coverage,'8/8')
  assert.equal(sym.positions[1].status,'歧义')
  assert.deepEqual(sym.positions[1].target.ids,[52])
  assert.deepEqual(sym.positions[7].target.ids,[46])
  assert.ok(await page.isDisabled('[data-mapping-confirm]'))
  await page.click('[data-mapping-row=H02] [data-locate]')
  await shot('same-name')
  await page.click('[data-mapping-row=H02] [data-mapping-reselect]')
  assert.ok(await page.isDisabled('[data-mapping-confirm]'))
  await page.click('[data-mapping-row=H02] [data-mapping-reselect]')
  await choose()
  const applied=await apply('sym-applied')
  assert.deepEqual(applied.ids,original)
  await mesh(null,6,1)
  const next=await begin('remesh')
  assert.notEqual(next.review_sha256,applied.review_sha256)
  assert.equal(next.target.support.mids,0)
  const replay=read('remesh.json').request
  replay.review=read('sym-applied.json').request.review
  const response=await fetch(route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(replay)})
  const rejection=await response.json()
  assert.equal(response.status,422)
  assert.match(rejection.detail,/旧确认失效/)
  save('stale.json',{replay,rejection})
  await page.keyboard.press('Escape')
  assert.equal(await page.locator('.s-chips > div').count(),0)

  await mesh(join(fixtures,'R05-split-H01.step'),10,2)
  const good=await begin('split')
  assert.equal(good.coverage,'8/8')
  assert.equal(good.positions[0].status,'拆分')
  assert.equal(good.source.support.mids,2535)
  assert.equal(good.target.support.ids.length,9)
  const seal=()=>page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh).map(n=>n.stepMesh))
  const before=await seal()
  // 模拟已打开的面板在确认后收到结构版本变更，不应保存到新目标。
  await choose()
  await page.evaluate(()=>{
    const node=VE.s.nodes.filter(n=>n.stepMesh).at(-1)
    window.oldRev=node.rev
    node.rev='TEST-NEW'
  })
  await page.click('[data-mapping-apply]')
  await page.locator('[data-topology-mapping] [role=alert]').filter({hasText:'变化'}).waitFor()
  await page.evaluate(()=>{VE.s.nodes.filter(n=>n.stepMesh).at(-1).rev=window.oldRev})
  await page.keyboard.press('Escape')
  assert.deepEqual(await seal(),before)
  await begin('retry')
  // 仅在隔离页面注入保存失败，确保 await onApply 报错可见、原支承不变。
  await choose()
  await page.evaluate(()=>{window.oldFlush=VE.session.flush;VE.session.flush=async()=>false})
  await page.click('[data-mapping-apply]')
  await page.locator('[data-topology-mapping] [role=alert]').filter({hasText:'保存映射失败'}).waitFor()
  await shot('save-failed')
  await page.evaluate(()=>{VE.session.flush=window.oldFlush})
  assert.deepEqual(await seal(),before)
  assert.ok(await page.isDisabled('[data-mapping-apply]'))
  await page.keyboard.press('Escape')
  await begin('retry-again')
  await choose()
  await shot('review')
  const confirmed=await apply('applied')
  assert.deepEqual(confirmed.ids,good.target.support.ids)
  await page.locator('.s-chips > div').first().waitFor()
  assert.equal(await page.locator('.s-chips > div').count(),9)
  await shot('applied')
  await assertNoJobs()
  save('post-log.json',posts)
  console.log('PASS · H01 拆分与 H04 填平 7/8，同名面互换重选、换版拒绝，正例 8/8 共 9 面，零求解')
},0)
