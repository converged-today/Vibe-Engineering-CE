'use strict'
// AC-070。生产服务的资源策略、手册查阅、案例与独立练习。
const assert=require('node:assert/strict')
const {scenario}=require('./v1-geometry.cjs')
const {existsSync}=require('node:fs')
const {join}=require('node:path')
const slim=existsSync(join(__dirname,'../../SOURCE-MANIFEST.json'))

scenario('handbook',async({page,act,flush})=>{
  await act('projects')
  await act('sys:ice')
  await page.evaluate(()=>VE.open('cae','modal'))
  const guide=page.locator('.ce-shell:visible [data-s=guide]')
  const dialog=page.locator('#vedlg')
  const errors=[]
  page.on('console',msg=>{if(msg.type()==='error'&&/security policy|integrity/i.test(msg.text()))errors.push(msg.text())})
  const state=()=>page.evaluate(()=>[VE.s.jobs.length,VE.s.runs.length,VE.node('modal').value,VE.s.assembly])
  const before=await state()
  for(const item of ['manual','cases','lab']){
    await guide.click()
    await page.locator('[data-s="'+item+'"]:visible').click()
    const iframe=dialog.locator('iframe')
    if(slim){
      await dialog.getByText(/此构建未附参数手册、案例实查与独立八孔练习/).waitFor()
      assert.equal(await iframe.count(),0)
      await page.keyboard.press('Escape')
      await dialog.waitFor({state:'hidden'})
      continue
    }
    await iframe.waitFor()
    const frame=await (await iframe.elementHandle()).contentFrame()
    assert.ok(frame)
    await frame.waitForFunction(()=>typeof window.present25==='function',null,{timeout:4000}).catch(e=>{
      throw errors.length?Error(errors[0]):e
    })
    assert.equal(await frame.evaluate(()=>self.origin),'null')
    if(item==='manual'){
      await frame.locator('body.reading #catalog').waitFor()
      await frame.locator('#query').fill('频率')
    }else if(item==='cases')await frame.getByText('首批案例 · 五个现场样本',{exact:true}).waitFor()
    else assert.equal(await frame.locator('dialog[open]').count(),0)
    await dialog.locator('[data-ce=back]').click()
  }
  assert.deepEqual(errors,[])
  await flush()
  assert.deepEqual(await state(),before)
  console.log(slim?'PASS · AC-070 精简包三处缺件提示，返回原分析且零派发':
    'PASS · AC-070 参考手册、案例与独立八孔练习，未修改原分析或派发作业')
},0)
