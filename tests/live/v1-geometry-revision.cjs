'use strict'
// AC-002 / AC-026 · 原生文档、导出的 STEP、实际网格三方核对。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {api,scenario,work,save,read,sha}=require('./v1-geometry.cjs')
scenario('revision',async({page,act,waitMesh,shot,flush,backup,restart})=>{
  page.setDefaultTimeout(65000)
  const state=()=>page.evaluate(()=>VE.s.nativeCover)
  const open=async()=>{
    await act('plus')
    await act('import')
    await page.click('[data-native-cover]')
    await page.locator('[data-native-revision]').waitFor()
  }
  const inspect=async(rev,saved)=>{
    await page.locator(saved?'[data-use-step]:enabled':'[data-save-design]:enabled').waitFor()
    assert.match(await page.innerText('[data-native-status]'),new RegExp(rev))
    const rib=Number(rev.slice(-1))
    await shot(rev+(saved?'-saved':'-draft'))
    if (!saved) return
    const record=(await state()).records.find(r=>r.metadata.rev===rev)
    const m=record.metadata
    assert.equal(m.rib,rib)
    assert.equal(m.units,'mm')
    assert.equal(m.solids,1)
    assert.deepEqual(m.size_mm.map(Math.round),[120,120,12])
    for (const [selector,key] of [['data-doc','native'],['data-step','step']]) {
      const pending=page.waitForEvent('download')
      await page.click('['+selector+']')
      const download=await pending,bytes=readFileSync(await download.path())
      assert.equal(sha(bytes),m[key+'_sha256'])
      assert.equal(sha(bytes),record[key].blob_sha256)
      if (key==='native') {
        const doc=JSON.parse(bytes.toString())
        assert.equal(doc.units,'mm')
        assert.ok(JSON.stringify(doc).includes('ribThickness'))
      } else assert.ok(bytes.toString().includes('ISO-10303-21'))
      await download.saveAs(join(work,rev+(key==='native'?'.native.json':'.step')))
      await page.locator('[data-use-step]:enabled').waitFor()
    }
    return m
  }
  const calls=[]
  page.on('request',r=>{if (r.url().startsWith(api+'step-mesh?')) calls.push(r.url())})
  if (restart) {
    const data=read('revision.json')
    assert.deepEqual(await state(),data.cover)
    await open()
    await inspect('R05',true)
    await page.click('[data-rev=R04]')
    await inspect('R04',true)
    await act('close')
    assert.deepEqual(await state(),data.cover)
    assert.equal(calls.length,0)
    console.log('PASS · R04、R05 重启重开，原生和 STEP 摘要相符，零划分与零求解')
    return
  }
  const records=[]
  for (const rev of ['R04','R05']) {
    await open()
    if (rev==='R05') {
      await page.locator('[data-mm="5"]:enabled').click()
    }
    await inspect(rev,false)
    await page.click('[data-save-design]')
    const meta=await inspect(rev,true)
    await flush()
    await page.click('[data-use-step]')
    await page.locator('#stepfile').waitFor()
    assert.equal(await page.locator('#stepfile').evaluate(el=>el.files[0].name),'A-'+rev+'.step')
    await page.selectOption('[name=sizing]','manual')
    await page.fill('[name=length]','0.008')
    await page.selectOption('[name=order]','2')
    const reply=page.waitForResponse(r=>r.url().startsWith(api+'step-mesh?'))
    await page.click('#step-generate')
    const response=await reply,info=await response.json()
    assert.ok(response.ok(),info.detail)
    assert.equal(info.input_sha256,meta.step_sha256)
    assert.equal(info.solids,1)
    assert.equal(info.source_unit,meta.units)
    assert.ok(Math.abs(info.volume_mm3/meta.volume_mm3-1)<1e-5)
    await waitMesh(info.mesh_sha256)
    const nodes=await page.evaluate(()=>VE.s.nodes.filter(n=>n.nativeRevision))
    assert.equal(nodes.length,records.length+1)
    assert.deepEqual(nodes.at(-1).nativeRevision,meta)
    assert.equal(nodes.at(-1).stepMesh.source.blob_sha256,meta.step_sha256)
    assert.ok(!nodes.at(-1).stepMesh.versions[0].support)
    if (records.length) assert.deepEqual(nodes[0].stepMesh,records[0].node.stepMesh)
    await shot(rev+'-mesh')
    records.push({meta,info,node:nodes.at(-1)})
    console.log('PASS',rev,meta.rib,meta.volume_mm3,info.volume_mm3,info.mesh_id)
  }
  assert.notEqual(records[0].info.mesh_id,records[1].info.mesh_id)
  assert.ok(records[1].meta.volume_mm3>records[0].meta.volume_mm3)
  assert.equal(calls.length,2)
  save('revision.json',{records,cover:await state()})
  await backup()
},0).catch(e=>{console.error(e);process.exitCode=1})
