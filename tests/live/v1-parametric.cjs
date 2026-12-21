'use strict'
// v1-suite.py 分两轮启动，第二轮必须沿用同一隔离工作区。只交接 STEP，不派发求解。
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {mkdirSync,readFileSync,writeFileSync}=require('node:fs')
const {join}=require('node:path')
const {chromium}=require('../../frontend/node_modules/playwright')
const {V1_URL:url,V1_TEST_WORK:work,V1_RESTART:phase,V1_SHOTS:shots}=process.env
const digest=bytes=>createHash('sha256').update(bytes).digest('hex')
const box={
  format:'solidcraft/91',name:'Block',units:'mm',
  params:[['span','40 mm'],['depth','30 mm'],['thickness','span / 2']].map(([name,expr])=>({name,expr,unit:'mm',model:false})),
  features:[{id:1,name:'Block',type:'box',suppressed:false,body_names:['Block'],requested_body_names:['Block'],
    param_names:['d1','d2','d3'],corner:[0,0,0],length:'span',width:'depth',height:'thickness',operation:'new_body'}],
  next_id:2,next_component_color_index:0,
}
const inputs={
  A:readFileSync(join(__dirname,'../../frontend/src/v1/native-revision-A.json')),
  B:Buffer.from(JSON.stringify(box)),
}
async function main() {
  assert.ok(/^http:\/\/127\.0\.0\.1:\d+\/$/.test(url) && work && ['0','1'].includes(phase))
  const out=shots||join(work,'parametric',phase)
  mkdirSync(out,{recursive:true})
  const write=(name,obj)=>writeFileSync(join(out,name+'.json'),JSON.stringify(obj,null,2))
  const browser=await chromium.launch({args:['--enable-unsafe-swiftshader']})
  const page=await browser.newPage({locale:'zh-CN',viewport:{width:1630,height:970}})
  page.setDefaultTimeout(60000)
  const errors=[],commands=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',r=>{if (r.method()==='POST') commands.push(r.url())})
  const root=page.locator('[data-parametric-editor]')
  const field=key=>root.locator('[data-'+key+']')
  const state=()=>page.evaluate(()=>VE.s.parametric)
  const stored=async()=>{
    const response=await fetch(url+'api/personal/session')
    assert.ok(response.ok && !response.headers.has('X-VE-CAD-Damaged'))
    const {state}=await response.json()
    return state.states[state.index].parametric
  }
  const shot=label=>page.screenshot({path:join(out,label+'.png')})
  const wait=async expected=>{
    await page.locator('[data-parametric-editor][aria-busy=false]').waitFor()
    const status=await field('param-status').innerText()
    console.log(status)
    assert.match(status,expected)
  }
  const click=async(key,expected)=>{await field(key).click();await wait(expected)}
  const upload=async(name,buffer=inputs[name],expected=/重建成功/)=>{
    await field('param-file').setInputFiles({name:name+'.native.json',mimeType:'application/json',buffer})
    await wait(expected)
  }
  const edit=async(name,n,expected=/重建成功/)=>{
    await field('param-name').selectOption(name)
    await field('param-value').fill(String(n))
    await click('param-apply',expected)
  }
  const inspect=async(label,params,volume)=>{
    const data=await root.locator('iframe').evaluate(async frame=>{
      const api=frame.contentWindow.solidcraft
      const {units,bodies,timeline,params}=await api.inspect({measure:true,timeline:'summary'})
      const {bbox,closed,volume_mm3,faces}=bodies[0]
      return {units,bbox,closed,volume_mm3,faces,timeline,params,solids:bodies.length,
        text:(await api.request('document.export')).text}
    })
    assert.equal(data.units,'mm')
    assert.equal(data.closed,true)
    assert.equal(data.solids,1)
    assert.ok(Math.abs(data.volume_mm3-volume)<1e-5)
    for (const [key,v] of Object.entries(params)) {
      const p=data.params.find(p=>p.name===key)
      assert.equal(p.unit,'mm')
      assert.equal(p.value,v)
    }
    const {text,...facts}=data
    const native_sha256=digest(text)
    write(label+'-readback',{...facts,native_sha256})
    await shot(label)
    return native_sha256
  }
  const blocked=async label=>{
    for (const key of ['save-design','doc','step','use-step']) assert.ok(await field(key).isDisabled())
    assert.equal(await root.locator('iframe').isVisible(),false)
    assert.deepEqual(await state(),await stored())
    write(label,{state:await state(),error:await field('param-status').innerText()})
    await shot(label)
  }
  const model=async name=>(await state()).models.find(m=>m.name===name)
  const download=async(name,rev,params,volume)=>{
    const label=name+'-'+rev
    await root.locator('[data-rev="'+rev+'"]').click()
    await wait(/历史只读/)
    assert.ok(await field('param-apply').isDisabled())
    assert.ok(await field('param-undo').isDisabled())
    const {metadata:m}= (await model(name)).records.find(r=>r.metadata.rev===rev)
    assert.equal(m.source_sha256,digest(inputs[name]))
    assert.equal(await inspect(label,params,volume),m.native_sha256)
    write(label+'.metadata',m)
    for (const [button,suffix,sha] of [['doc','.native.json',m.native_sha256],['step','.step',m.step_sha256]]) {
      const event=page.waitForEvent('download')
      await field(button).click()
      const file=await event
      assert.equal(file.suggestedFilename(),label+suffix)
      await file.saveAs(join(out,label+suffix))
      assert.equal(digest(readFileSync(join(out,label+suffix))),sha)
      await wait(/历史只读/)
    }
  }
  const volume=rib=>19968*Math.PI+1056*rib
  const before=()=>page.evaluate(()=>JSON.stringify([VE.s.rib,VE.s.nativeCover,VE.s.cadVersions,VE.s.nodes,VE.s.runs]))
  try {
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    assert.ok(await page.evaluate(()=>VE.session.flush()))
    const other=await before(),initial=await state()
    await page.locator('[data-ve=plus]').first().click()
    await page.locator('[data-ve=import]').first().click()
    await shot('entry')
    await page.locator('[data-parametric]').click()
    if (phase==='0') {
      assert.equal(initial,undefined)
      await upload('A')
      assert.equal(await field('param-name').locator('option').count(),30)
      await inspect('A-source',{ribThickness:4},volume(4))
      await click('save-design',/R01.*已保存/)
      await edit('ribThickness',6.25)
      await inspect('A-draft',{ribThickness:6.25},volume(6.25))
      await click('param-undo',/R01.*已保存/)
      await click('param-redo',/重建成功/)
      await click('save-design',/R02.*已保存/)
      await upload('B')
      await field('param-name').selectOption('thickness')
      assert.ok(await field('param-apply').isDisabled())
      assert.match(await field('param-info').innerText(),/公式派生/)
      await click('save-design',/R01.*已保存/)
      await edit('span',43)
      await edit('depth',27)
      await edit('span',42.5)
      await click('param-replay',/重建成功/)
      await inspect('B-replay',{span:42.5,depth:27,thickness:21.25},24384.375)
      await page.keyboard.press('Control+s')
      assert.equal((await model('B')).records.length,1)
      await click('save-design',/R02.*已保存/)
      await edit('depth',0,/第 4 步.*重建失败/)
      await blocked('B-failure')
      const draft=(await model('B')).draft
      assert.deepEqual(draft.edits.map(e=>e.expression),['43 mm','27 mm','42.5 mm','0 mm'])
      assert.equal((await model('B')).records.length,2)
    } else {
      await wait(/第 4 步.*重建失败/)
      await blocked('B-recovered')
      await download('B','R01',{span:40,depth:30,thickness:20},24000)
      await download('B','R02',{span:42.5,depth:27,thickness:21.25},24384.375)
      await click('param-return',/第 4 步.*重建失败/)
      assert.deepEqual(await state(),initial)
      await click('param-undo',/R02.*已保存/)
      await field('param-value').fill('42')
      assert.ok(await field('use-step').isDisabled())
      await field('param-value').press('Escape')
      assert.ok(await field('use-step').isEnabled())
      await edit('span',45)
      const source=(await model('B')).source.blob_sha256
      await page.route('**/blobs/'+source,async route=>{
        const response=await route.fetch()
        await route.fulfill({response,body:(await response.text()).replace('40 mm','50 mm')})
      },{times:1})
      await click('save-design',/摘要不匹配/)
      await blocked('B-source-changed')
      await click('retry',/重建成功/)
      await page.route('**/api/personal/session',r=>r.fulfill({status:422,json:{detail:'模拟登记失败'}}),{times:1})
      await click('save-design',/保存未确认/)
      await blocked('B-write-rejected')
      assert.ok(await page.evaluate(()=>VE.session.flush()))
      await click('param-undo',/R02.*已保存/)
      await upload('bad-unit',Buffer.from(JSON.stringify({...box,units:'?'})),/单位未知/)
      await blocked('bad-unit')
      await upload('A',inputs.A,/R02.*已保存/)
      await download('A','R01',{ribThickness:4},volume(4))
      await download('A','R02',{ribThickness:6.25},volume(6.25))
      const row=(await model('A')).records[1]
      await page.route('**/blobs/'+row.metadata.step_sha256,async route=>{
        const response=await route.fetch()
        await route.fulfill({response,body:(await response.body()).subarray(0,90)})
      },{times:1})
      await click('step',/摘要不匹配/)
      await blocked('A-truncated')
      await click('retry',/R02.*历史只读/)
      await page.setViewportSize({width:720,height:700})
      await root.locator('[data-dir=top]').click()
      await shot('narrow')
      await page.setViewportSize({width:1630,height:970})
      assert.deepEqual((await state()).models.map(m=>m.records),initial.models.map(m=>m.records))
      await field('use-step').click()
      await page.locator('#stepfile').waitFor()
      const sha=await page.locator('#stepfile').evaluate(async input=>{
        const result=await crypto.subtle.digest('SHA-256',await input.files[0].arrayBuffer())
        return Array.from(new Uint8Array(result),b=>b.toString(16).padStart(2,'0')).join('')
      })
      assert.equal(sha,row.metadata.step_sha256)
      await shot('handoff')
    }
    assert.equal(await before(),other)
    assert.deepEqual(await state(),await stored())
    assert.deepEqual(commands,[])
    assert.deepEqual(errors,[])
    write('report',{phase,browser:browser.version(),state:await state(),commands,errors})
    console.log('parametric OK',phase)
  } catch (error) {
    console.log(errors)
    await shot('failed')
    throw error
  } finally {await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1})
