'use strict'
const assert=require('node:assert/strict')
const {chromium}=require('../../frontend/node_modules/playwright')
const {join}=require('node:path')
const {writeFileSync,readFileSync}=require('node:fs')
const {createHash}=require('node:crypto')
const {V1_URL:url,V1_TEST_WORK:out}=process.env
const meshCase=process.env.V1_TEST_MESH==='1'
async function readMeshes(page) {
  const records=await page.evaluate(()=>VE.s.nodes.filter(n=>n.stepMesh).map(n=>({id:n.id,...n.stepMesh})))
  assert.deepEqual(records.map(r=>[r.versions.length,r.selected]),[[2,1],[3,2]])
  const report=[]
  const act=key=>page.locator('[data-ve="'+key+'"]').first().click()
  for(const record of records) {
    await act('plus')
    await act('import')
    await act('stepMesh:'+record.id)
    const current=record.versions[record.selected]
    await page.waitForFunction(hash=>document.querySelector('[data-mesh-hash]')?.textContent===hash,current.mesh.blob_sha256)
    assert.equal(await page.locator('[data-settings],[data-preflight]').count(),0)
    assert.equal(await page.locator('[data-mesh-index]').count(),record.versions.length)
    await page.locator('.vm-stage canvas').waitFor()
    await page.screenshot({path:join(out,'restored-'+record.id+'.png')})
    for(const [index,version] of record.versions.entries()){
      await page.locator('[data-mesh-index="'+index+'"]').click()
      const hash=version.mesh.blob_sha256
      await page.waitForFunction(h=>document.querySelector('[data-mesh-hash]')?.textContent===h,hash)
      for(const which of index===0?['step','inp']:['inp']){
        const pending=page.waitForEvent('download')
        await page.locator('[data-file="'+which+'"]').click()
        const file=await pending,bytes=readFileSync(await file.path())
        const actual=createHash('sha256').update(bytes).digest('hex')
        assert.equal(actual,which==='step'?record.source.blob_sha256:hash)
        report.push({file:file.suggestedFilename(),sha256:actual})
      }
    }
  }
  return report
}
async function main(){
  const browser=await chromium.launch({args:['--enable-unsafe-swiftshader']})
  const errors=[],outside=[],dispatch=[]
  try{
    const ctx=await browser.newContext({locale:'zh-CN',viewport:{width:1440,height:900},serviceWorkers:'block'})
    await ctx.route('**/*',route=>{
      const r=route.request()
      if (/^https?:/.test(r.url()) && !r.url().startsWith(url)) {
        outside.push(r.url())
        return route.abort()
      }
      if (r.method()==='POST' && /\/(jobs|models|step-mesh)/.test(r.url())) dispatch.push(r.url())
      return route.continue()
    })
    const page=await ctx.newPage()
    page.on('pageerror',e=>errors.push(e.message))
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    const initial=await page.evaluate(()=>({
      systems:VE.db().systems.length,active:VE.sys(),nodes:VE.s.nodes.length,runs:VE.s.runs.length,
      jobs:VE.s.jobs.length,enabled:Object.values(VE.s.enabled).some(Boolean),kit:VE.session.hasKit,
      hasModels:VE.session.hasModels,hasMesh:VE.session.hasMesh,mode:VE.s.mode,
    }))
    assert.equal(initial.systems,1)
    assert.notEqual(initial.active,'ice')
    assert.equal(initial.nodes,meshCase?58:56)
    assert.equal(initial.runs,11)
    assert.equal(initial.jobs,0)
    assert.equal(initial.enabled,false)
    assert.equal(initial.kit,true)
    assert.equal(initial.hasModels || initial.hasMesh,false)
    assert.equal(initial.mode,'只读')
    await page.screenshot({path:join(out,'restored-flow.png')})
    if(meshCase) {
      const files=await readMeshes(page)
      assert.deepEqual(outside,[])
      assert.deepEqual(dispatch,[])
      assert.deepEqual(errors,[])
      writeFileSync(join(out,'browser.json'),JSON.stringify({initial,files,outside,dispatch,physical_verified:false},null,2))
      console.log('PASS · 无 Gmsh 环境回读和导出两份 STEP、五版网格，零外部 HTTP、零派发')
      return
    }
    await page.evaluate(()=>VE.open('cad','block'))
    await page.waitForFunction(()=>document.querySelector('.vr-editor')?.style.visibility==='visible'||document.querySelector('[data-again]'),null,{timeout:80000})
    if (await page.locator('[data-again]').count()) throw Error(await page.locator('.vr-load').innerText())
    const geometry=await page.evaluate(async()=>{
      const api=document.querySelector('.vr-editor').contentWindow.solidcraft
      const m=await api.inspect({measure:true,timeline:'summary'})
      const row=VE.s.vt.parts.block.entries['V8-T1'].records.at(-1)
      const preview=await VE.readSC(row.preview)
      return {rib:await getSCRib(api),features:m.timeline.length,volumes:m.bodies.map(b=>b.volume_mm3),
        image:preview.startsWith('data:image/'),source:row.ref.blob_sha256}
    })
    assert.equal(geometry.rib,6)
    assert.equal(geometry.features,16)
    assert.equal(geometry.volumes.length,2)
    assert.ok(geometry.volumes.every(v=>Math.abs(v-4888278.635446415)<0.0001))
    assert.ok(geometry.image)
    assert.equal(geometry.source,'7b432ace7ef54a844b9f13da33f32e6108bb7cac64c3952e2368309c03fe7046')
    await page.screenshot({path:join(out,'restored-cad.png')})
    assert.deepEqual(outside,[])
    assert.deepEqual(dispatch,[])
    assert.deepEqual(errors,[])
    writeFileSync(join(out,'browser.json'),JSON.stringify({initial,geometry,outside,dispatch,physical_verified:false},null,2))
    console.log('PASS · 离线包独立服务、原生 CAD、历史预览、零外部 HTTP、零派发',initial,geometry)
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
