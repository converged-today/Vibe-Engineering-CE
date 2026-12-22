'use strict'
const assert = require('node:assert/strict')
const {chromium} = require('../../frontend/node_modules/playwright')
const {existsSync, mkdirSync} = require('node:fs')
const {join} = require('node:path')
const {pathToFileURL} = require('node:url')

const url = process.env.V1_URL
const kit = process.env.VE_PERSONAL_KIT
const shots = process.env.V1_SHOTS
const errors = []
const options = {locale:'zh-CN', viewport:{width:1440,height:900}}
async function load(browser) {
  const page = await browser.newPage(options)
  page.setDefaultTimeout(12000)
  page.on('pageerror', err=>errors.push(err.message))
  page.on('console', m=>{
    if(m.type()==='error' && !m.text().includes('409')) errors.push(m.text().slice(0,220))
  })
  await page.goto(url)
  await page.waitForSelector('.ve-nav')
  await flush(page)
  return page
}
async function flush(page) {
  assert.equal(await page.evaluate(()=>VE.session.flush()),true)
}
async function screenshot(page, name) {
  await page.mouse.move(0,0)
  await page.evaluate(()=>document.fonts.ready)
  await page.waitForTimeout(300)
  return page.screenshot({animations:'disabled',path:shots?join(shots,name+'.png'):undefined})
}
async function compare(browser,page) {
  const differences=[]
  const reference = await browser.newPage({...options, offline:true})
  await reference.goto(pathToFileURL(join(kit,'01-交互原型.html')).href)
  const reader = await browser.newPage()
  for (const [name, action] of [['flow',null],['plans','[data-fl="vtExpand"][data-fi="block"]'],['table','[data-fl=table]'],['projects','[data-ve=projects]']]) {
    if (action) for (const target of [page,reference]) await target.locator(action).first().click()
    await flush(page)
    const images = await Promise.all([screenshot(page,name),screenshot(reference,name+'-reference')])
    const pixels = await reader.evaluate(async sources=>{
      const canvas=document.createElement('canvas')
      canvas.width=1440;canvas.height=900
      const ctx=canvas.getContext('2d',{willReadFrequently:true})
      const [a,b]=await Promise.all(sources.map(async src=>{
        const img=new Image()
        img.src='data:image/png;base64,'+src
        await img.decode()
        ctx.drawImage(img,0,0)
        return ctx.getImageData(0,0,1440,900).data
      }))
      let changes=0, maxDelta=0
      for(let i=0;i<a.length;i+=4) {
        let delta=0
        for(let j=0;j<4;j++)delta=Math.max(delta,Math.abs(a[i+j]-b[i+j]))
        if(delta) changes++
        maxDelta=Math.max(maxDelta,delta)
      }
      return {changes,maxDelta}
    },images.map(img=>img.toString('base64')))
    console.log(name, pixels)
    // 本机 Chromium 的原生下拉框圆角存在极小的抗锯齿差异。
    if(pixels.maxDelta > 2 || pixels.changes > (name==='table'? 40:0))differences.push({name,...pixels})
  }
  await page.locator('[data-ve=back]').click()
  await reference.close()
  await reader.close()
  return differences
}
async function main() {
  const args=['--enable-unsafe-swiftshader']
  // 同一进程中的原型和工作台都重绘整帧，避免分块重绘带来的边缘差异。
  if(process.env.V1_RASTER==='software') {
    args.push('--disable-partial-raster','--disable-partial-swap','--run-all-compositor-stages-before-draw','--disable-gpu')
  }
  const browser = await chromium.launch({...(process.env.V1_CHROME==='1'?{channel:'chrome'}:{}),args})
  try {
    const page = await load(browser)
    if(shots) mkdirSync(shots,{recursive:true})
    const differences=kit&&existsSync(join(kit,'01-交互原型.html'))?await compare(browser,page):[]
    assert.doesNotMatch(await page.locator('body').innerText(),/提案|审批|合入|优化试验|独立看板/)
    await page.evaluate(()=>VE.vt.select('block','V8-T2'))
    await flush(page)
    const second = await load(browser)
    assert.equal(await second.evaluate(()=>VE.vt.current('block').key),'V8-T2')
    await second.evaluate(()=>VE.vt.select('block','V8-T1'))
    await flush(second)
    await page.evaluate(()=>VE.vt.select('block','V8'))
    await page.waitForFunction(()=>document.querySelector('#save-state').textContent.includes('版本冲突'))
    const fresh = await load(browser)
    assert.deepEqual(await fresh.evaluate(()=>[VE.vt.current('block').key,VE.vt.current('block').adopted]),['V8-T1','V8'])
    console.log('PASS · 独立浏览器重开、旧窗口冲突阻断、采用版不变')
    if(process.env.VE_CE_MODAL_ARCHIVE) {
      await fresh.locator('[data-ve=plus]').click()
      await fresh.locator('[data-ve=evidence]').click()
      await fresh.locator('[data-evidence]').waitFor({timeout:30000})
      const first = await fresh.locator('[data-evidence]').getAttribute('data-evidence')
      await fresh.getByRole('button',{name:'R05',exact:true}).click()
      await fresh.locator('.ce-field button').filter({hasText:'第 3 阶'}).click()
      await fresh.locator('.ce-field aside button').filter({hasText:'H04'}).click()
      const info=fresh.locator('[data-evidence]')
      assert.notEqual(await info.getAttribute('data-evidence'),first)
      assert.match(await info.innerText(),/未采信/)
      assert.match(await info.innerText(),/第 3 阶[\s\S]+H04[\s\S]+支承节点/)
      await screenshot(fresh,'evidence')
      console.log('PASS · R04 / R05 归档校验、第三阶、H04 安装面及支承节点')
    }
    if(kit && existsSync(join(kit,'SolidCraft/embed.js'))) {
      await fresh.evaluate(()=>VE.open('cad','block'))
      await fresh.waitForFunction(()=>document.querySelector('.vr-editor')?.style.visibility==='visible'||document.querySelector('[data-again]'),null,{timeout:95000})
      if(await fresh.locator('[data-again]').count()) throw Error(await fresh.locator('.vr-load').innerText())
      const cad = await fresh.evaluate(async()=>{
        const api=document.querySelector('.vr-editor').contentWindow.solidcraft
        const item=await api.inspect({measure:true,timeline:'summary'})
        return [await getSCRib(api),item.bodies.length,item.timeline.length]
      })
      console.log('SolidCraft',cad)
      assert.equal(cad[0],5.5)
      assert.ok(cad[1]>0 && cad[2]>0)
      await screenshot(fresh,'cad')
      await fresh.evaluate(async()=>{
        await setSCRib(document.querySelector('.vr-editor').contentWindow.solidcraft, 6)
        await VE.persistCAD('block')
      })
      await flush(fresh)
      await fresh.reload()
      await fresh.waitForFunction(()=>document.querySelector('.vr-editor')?.style.visibility==='visible',null,{timeout:90000})
      const reopened = await fresh.evaluate(async()=>[
        await getSCRib(document.querySelector('.vr-editor').contentWindow.solidcraft),
        VE.vt.current('block').key, VE.vt.current('block').adopted, VE.node('modal').value,
      ])
      assert.deepEqual(reopened,[6,'V8-T1','V8',''])
      console.log('PASS · 修改 6 mm 原生草稿，重开回读，未串用历史模态')
    }
    // 两个窗口使用同一基版。先保存其他系统，再保存原系统，均不得覆盖对方。
    const left = await load(browser)
    const right = await load(browser)
    await right.evaluate(()=>VE.cmd('sys:edu'))
    await flush(right)
    await right.evaluate(()=>{ VE.s.memory = 'education' })
    await flush(right)
    const snapshot = await left.request.get(url+'api/personal/session')
    const remoteCursor = Number(snapshot.headers()['x-ve-event-cursor'])
    const seen = await left.evaluate(async()=>{
      const base=VE.session.revision
      VE.s.memory='engine'
      await VE.session.refreshEvents()
      await VE.session.refreshEvents()
      return [VE.session.eventCursor, VE.session.revision===base, VE.s.memory,VE.sys()]
    })
    assert.ok(remoteCursor > 0)
    assert.deepEqual(seen,[remoteCursor,true,'engine','ice'])
    await flush(left)
    const {state} = await (await left.request.get(url+'api/personal/session')).json()
    assert.equal(state.states.ice.memory,'engine')
    assert.equal(state.states.edu.memory,'education')
    assert.equal(state.index,'edu')
    console.log('PASS · 跨系统保存保留另一窗口的修改和最新选择')
    // AC-016 同一系统下并发编辑不同节点。整系统再保存时不能覆盖尚未读到的改动。
    const one=await load(browser),two=await load(browser)
    const ids=await one.evaluate(()=>VE.s.nodes.slice(0,2).map(n=>n.id))
    assert.equal(ids.length,2)
    const rename=async(tab,id,name)=>{
      await tab.evaluate(([id,name])=>{VE.node(id).name=name},[id,name])
      await flush(tab)
    }
    await rename(one,ids[0],'夹具')
    await rename(two,ids[1],'顶板')
    await rename(two,ids[1],'新顶板')
    assert.equal(await two.evaluate(()=>{VE.s.memory='old';return VE.session.flush()}),false)
    assert.match(await two.locator('#save-state').textContent(),/版本冲突/)
    const now=await (await one.request.get(url+'api/personal/session')).json()
    assert.deepEqual(now.state.states.edu.nodes.slice(0,2).map(n=>n.name),['夹具','新顶板'])
    assert.equal(now.state.states.edu.memory,'education')
    assert.equal(await one.evaluate(id=>{VE.node(id).name='old';return VE.session.flush()},ids[1]),false)
    console.log('PASS · 同系统不同对象独立保存，拒绝过期对象和整系统覆盖')
    assert.deepEqual(errors,[])
    // 汇总四屏差异，保留原阈值，避免首屏失败让后续 CAD 和会话验证失去证据。
    assert.deepEqual(differences,[],'存在与 V1 核对图不符的界面')
  } finally {
    if(errors.length)console.log(errors.slice(0,6))
    await browser.close()
  }
}
main().catch(err=>{console.error(err);process.exitCode=1})
