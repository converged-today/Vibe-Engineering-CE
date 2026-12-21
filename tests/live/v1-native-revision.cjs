'use strict'
// AC-002 / AC-026。三次启动独立服务，分别留草稿、恢复并保存、只读重开。
// 仅使用隔离工作区和个人版 V1 包，服务不配置求解器。
const assert = require('node:assert/strict')
const {createHash} = require('node:crypto')
const {readFileSync,writeFileSync} = require('node:fs')
const {join} = require('node:path')
const {chromium} = require('../../frontend/node_modules/playwright')
const {V1_URL:url,V1_RESTART:phase,V1_SHOTS:folder} = process.env
const digest = bytes=>createHash('sha256').update(bytes).digest('hex')
const save = (name,value)=>writeFileSync(join(folder,name+'.json'),JSON.stringify(value,null,2))
const source = /\/assets\/native-revision-A-[\w-]+\.json$/
const baseline = '78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429'

async function main() {
  assert.ok(folder && /^http:\/\/127\.0\.0\.1:\d+\/$/.test(url) && ['0','1','2'].includes(phase))
  const browser=await chromium.launch({args:['--enable-unsafe-swiftshader']})
  const page=await browser.newPage({locale:'zh-CN',viewport:{width:1630,height:970}})
  page.setDefaultTimeout(90000)
  const errors=[],commands=[]
  const click=selector=>page.locator(selector).first().click()
  const root=page.locator('[data-native-revision]')
  const status=()=>root.locator('[data-native-status]').innerText()
  const shot=name=>page.screenshot({path:join(folder,name+'.png')})
  const state=()=>page.evaluate(()=>VE.s.nativeCover)
  const stored=async()=>{
    const r=await fetch(url+'api/personal/session')
    assert.ok(r.ok && !r.headers.has('X-VE-CAD-Damaged'))
    const {state}=await r.json()
    return state.states[state.index].nativeCover
  }
  const wait=async(selector,expected)=>{
    await click(selector)
    await page.locator('[data-native-revision][aria-busy=false]').waitFor()
    console.log(await status())
    assert.match(await status(),expected)
  }
  const inspect=async(rev,label)=>{
    const rib=Number(rev.at(-1))
    assert.equal(await root.locator('iframe').isVisible(),true)
    const data=await root.locator('iframe').evaluate(async frame=>{
      const api=frame.contentWindow.solidcraft
      const {name,units,timeline,params,bodies}=await api.inspect({measure:true,timeline:'summary'})
      const {bbox,closed,volume_mm3,faces}=bodies[0]
      return {name,units,timeline,param:params.find(p=>p.name==='ribThickness'),
        solids:bodies.length,bbox,closed,volume_mm3,faces,text:(await api.request('document.export')).text}
    })
    const {text,...result}=data
    const native=JSON.parse(text)
    assert.equal(data.name,rev)
    assert.equal(data.units,'mm')
    assert.equal(data.param.unit,'mm')
    assert.equal(data.param.value,rib)
    assert.equal(data.param.expression,rib+' mm')
    assert.equal(data.param.error,null)
    assert.equal(native.features[1].width,'ribThickness')
    assert.equal(data.timeline.length,13)
    assert.equal(data.solids,1)
    assert.equal(data.closed,true)
    assert.equal(data.faces,52)
    assert.ok(Math.abs(data.volume_mm3-(19968*Math.PI+1056*rib))<1e-5)
    for (const [j,value] of [...data.bbox.min,...data.bbox.max].entries()) {
      assert.ok(Math.abs(value-[-60,-60,0,60,60,12][j])<1e-5)
    }
    const facts=await root.locator('[data-native-facts]').innerText()
    assert.ok(facts.includes('STEP '+data.volume_mm3.toFixed(6)+' mm³'))
    save(label,{...result,facts,native_sha256:digest(text)})
    await shot(label)
    return digest(text)
  }
  const failed=async(label)=>{
    assert.equal(await root.locator('iframe').isVisible(),false)
    for (const button of ['data-save-design','data-doc','data-step','data-use-step']) {
      assert.equal(await root.locator('['+button+']').isDisabled(),true)
    }
    assert.equal(await root.locator('[data-retry]').isVisible(),true)
    const cover=await state()
    assert.deepEqual(cover,await stored())
    assert.deepEqual(cover.records.map(r=>r.metadata.rev),['R04'])
    assert.equal(cover.records[0].native.blob_sha256,baseline)
    assert.deepEqual(cover.draft,{name:'ribThickness',expression:'5 mm',unit:'mm',source_sha256:baseline})
    save(label,{message:await status(),cover})
    await shot(label)
  }
  const download=async rev=>{
    const row=(await state()).records.find(r=>r.metadata.rev===rev)
    const hash=await inspect(rev,rev+'-reopened')
    assert.equal(hash,row.metadata.native_sha256)
    for (const [button,key,ext] of [['data-doc','native','.native.json'],['data-step','step','.step']]) {
      const event=page.waitForEvent('download')
      await click('['+button+']')
      const file=await event
      assert.equal(file.suggestedFilename(),'A-'+rev+ext)
      const path=join(folder,rev+ext)
      await file.saveAs(path)
      const bytes=readFileSync(path)
      assert.equal(digest(bytes),row[key].blob_sha256)
      assert.equal(digest(bytes),row.metadata[key+'_sha256'])
      await page.locator('[data-use-step]:enabled').waitFor()
    }
  }
  page.on('pageerror',e=>errors.push(e.message))
  page.on('request',r=>{
    if (r.method()==='POST' || r.url().includes('/step-mesh')) commands.push(r.url())
  })
  try {
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    assert.equal(await page.evaluate(()=>VE.session.flush()),true)
    const before=await page.evaluate(()=>JSON.stringify([VE.s.rib,VE.s.cadVersions,VE.s.nodes,VE.s.runs]))
    const initial=await state()
    if (phase==='0') {
      assert.equal(initial,undefined,'需要空白测试工作区')
      // 仅本测试将第一次 5 mm 命令的表达式替换为非法输入，让真实内核拒绝。
      await page.evaluate(async()=>{
        await VE.loadSC()
        const mount=window.mountSolidCraft
        window.mountSolidCraft=async frame=>{
          const api=await mount(frame)
          return {
            request:(...args)=>api.request(...args),
            inspect:(...args)=>api.inspect(...args),
            execute:(command,args)=>{
              if (command==='parameters.change' && !window.failedDrive) {
                window.failedDrive={...args}
                return api.execute(command,{...args,expression:'5 mm + '})
              }
              return api.execute(command,args)
            },
          }
        }
      })
    }
    await click('[data-ve=plus]')
    await click('[data-ve=import]')
    await shot('entry')
    await wait('[data-native-cover]',phase==='0'?/先保存基准/:phase==='1'?/草稿已保存/:/R05.*只读/)
    if (phase==='0') {
      assert.equal(await inspect('R04','R04-source'),baseline)
      await wait('[data-save-design]',/R04.*只读/)
      await inspect('R04','R04-saved')
      await wait('[data-mm="5"]',/重建失败/)
      assert.equal(await page.evaluate(()=>window.failedDrive.expression),'5 mm')
      await failed('rebuild')
      await page.route(source,async route=>{
        const response=await route.fetch()
        await route.fulfill({response,body:(await response.text()).replace('"units": "mm"','"units": "?"')})
      },{times:1})
      await wait('[data-retry]',/单位未知/)
      await failed('unit')
      await wait('[data-retry]',/草稿已保存/)
      await inspect('R05','R05-preview')
      await page.keyboard.press('Control+s')
      // 首次取源正确，第二次在提交前模拟同名文件改变。
      let reads=0
      await page.route(source,async route=>{
        if (++reads===1) return route.continue()
        const response=await route.fetch()
        await route.fulfill({response,body:(await response.text()).replace('"radius": "60"','"radius": "61"')})
      },{times:2})
      await wait('[data-save-design]',/外部源件已修改/)
      assert.equal(reads,2)
      await failed('source')
      await wait('[data-retry]',/草稿已保存/)
      await page.route('**/api/personal/session',route=>route.fulfill({status:422,json:{detail:'模拟登记失败'}}),{times:1})
      await wait('[data-save-design]',/保存未确认/)
      await failed('session')
      assert.equal(await page.evaluate(()=>VE.session.flush()),true)
      await wait('[data-retry]',/草稿已保存/)
      const draft=await stored()
      // 保存还在等待源件时关闭弹窗。迟到响应不得写入原系统，也不得打开导入页。
      const request=Promise.withResolvers()
      await page.route(source,route=>request.resolve(route),{times:1})
      await click('[data-save-design]')
      const route=await request.promise
      await page.keyboard.press('Escape')
      await root.waitFor({state:'detached'})
      const arrived=page.waitForResponse(source)
      await route.continue()
      await (await arrived).finished()
      await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))))
      assert.deepEqual(await state(),draft)
      assert.deepEqual(await stored(),draft)
      assert.equal(await page.locator('#stepfile').count(),0)
      save('closed',{cover:draft})
    } else if (phase==='1') {
      assert.equal(initial.records.length,1)
      const draft=await inspect('R05','R05-recovered')
      await wait('[data-save-design]',/R05.*只读/)
      assert.equal(await inspect('R05','R05-saved'),draft)
      const cover=await stored()
      assert.equal(cover.records.length,2)
      assert.deepEqual(cover.records[0],initial.records[0])
      assert.equal(cover.draft,null)
      await download('R05')
      await wait('[data-rev=R04]',/R04.*只读/)
      await download('R04')
    } else {
      assert.equal(initial.records.length,2)
      await download('R05')
      await page.setViewportSize({width:720,height:700})
      await click('[data-dir=top]')
      await page.waitForFunction(async()=>{
        const api=document.querySelector('[data-native-revision] iframe').contentWindow.solidcraft
        return Math.abs((await api.request('ui.camera')).pitch)>1.5
      },null,{timeout:8000})
      assert.ok(await root.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
      await shot('narrow')
      await page.setViewportSize({width:1630,height:970})
      await wait('[data-rev=R04]',/R04.*只读/)
      await download('R04')
      const step=initial.records[1].step.blob_sha256
      await page.route('**/blobs/'+step,async route=>{
        const response=await route.fetch()
        await route.fulfill({response,body:'truncated'})
      },{times:1})
      await wait('[data-rev=R05]',/摘要不匹配/)
      assert.equal(await root.locator('[data-use-step]').isDisabled(),true)
      assert.equal(await root.locator('iframe').isVisible(),false)
      assert.deepEqual(await stored(),initial)
      await shot('bad-step')
      await wait('[data-retry]',/R05.*只读/)
      const stage=root.locator('.vr-gestures')
      const camera=()=>root.locator('iframe').evaluate(frame=>frame.contentWindow.solidcraft.request('ui.camera'))
      const first=await camera()
      await stage.hover()
      await page.mouse.down()
      await page.mouse.move(890,420,{steps:4})
      await page.mouse.up()
      await page.mouse.wheel(0,-120)
      await page.waitForFunction(async saved=>{
        const api=document.querySelector('[data-native-revision] iframe').contentWindow.solidcraft
        const pose=await api.request('ui.camera')
        return saved.yaw!==pose.yaw && saved.distance>pose.distance
      },first,{timeout:8000})
      await shot('orbit')
      await click('[data-use-step]')
      await page.waitForFunction(()=>document.querySelector('#stepfile')?.files.length)
      const file=await page.locator('#stepfile').evaluate(async input=>({name:input.files[0].name,text:await input.files[0].text()}))
      assert.equal(file.name,'A-R05.step')
      assert.equal(digest(file.text),step)
      assert.match(await page.locator('.vm-settings').innerText(),/R05.*筋厚 5 mm/)
      await shot('handoff')
      assert.deepEqual(await state(),initial)
    }
    assert.equal(await page.evaluate(()=>JSON.stringify([VE.s.rib,VE.s.cadVersions,VE.s.nodes,VE.s.runs])),before)
    assert.deepEqual(await stored(),await state())
    assert.deepEqual(commands,[])
    assert.deepEqual(errors,[])
    save('report',{time:new Date().toISOString(),browser:browser.version(),phase,commands,errors,cover:await state()})
    console.log('PASS',phase,'零划分、零求解，示例和其他节点不变')
  } catch (error) {
    console.error(await page.locator('body').innerText().then(t=>t.slice(-460)))
    await shot('failed')
    throw error
  } finally {await browser.close()}
}

main().catch(error=>{console.error(error);process.exitCode=1})
