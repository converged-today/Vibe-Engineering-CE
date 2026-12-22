// AC-059/061。通过实际需求和资料工作页登记合成装配的质量来源，不触发 CAD 或分析。
import {test,expect} from '@playwright/test'

test('同名实例按位置登记密度，附加集中质量不计入设计，锁定报告保留原依据',async({page})=>{
 const errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.goto('/')
 await expect(page.locator('.ve-nav')).toBeVisible()
 await page.locator('[data-ve=projects]').first().click()
 await page.locator('[data-ve=newsys]').click()
 await page.locator('#vname').fill('质量测试')
 await page.locator('#vcode').fill('SPEC-MASS')
 await page.locator('#vcreate').click()
 await expect(page.locator('.fl-vt-rail')).toContainText('尚无模型')
 await page.evaluate(()=>{
  const s=VE.s
  s.nodes.push({type:'part',name:'支架',code:'T',id:'left',parent:'engine',rev:'V1',mass:21.54},
   {type:'part',name:'支架',code:'T',id:'right',parent:'engine',rev:'V1'},
   {type:'analysis',kind:'模态分析',name:'校核',id:'massA',parent:'right',input:'right',rev:'V1',
    cases:[{id:'C1',name:'四孔'},{id:'C2',name:'八孔'}]},
   {type:'req',name:'装配质量',id:'massReq',parent:'engine',rev:'V1'},
   {type:'doc',name:'质量报告',id:'massDoc',parent:'engine',rev:'D1'})
  s.lib.req={massReq:{desc:'总成不高于 23.1 kg',list:[{id:'massGoal',name:'质量上限',lo:23.1,
   mode:'上限',unit:'kg',sources:[]}]}}
  s.lib.docs={massDoc:{kind:'md',version:1,parent:'engine',changes:[],body:'{{验证报告}}'}}
  VE.vt.init()
  VE.open('req','massReq')
 })
 const act=k=>page.locator('[data-lib="'+k+'"]').first().click()
 const dialog=page.locator('dialog[open]')
 const field=name=>dialog.locator('[name="'+name+'"]')
 const submit=()=>dialog.locator('[type=submit]').click()
 const close=()=>dialog.locator('[data-ve=close]').click()
 const metric=page.locator('[data-mid=massGoal]')
 await act('bind')
 await field('kind').selectOption('CAD')
 await field('cad').selectOption('engine')
 await submit()
 await expect(metric).toContainText('待验证')
 await act('massLedger')
 await expect(dialog).toContainText('2 个装配位置')
 await expect(dialog).toContainText('已知小计 21.54 kg')
 await dialog.locator('[data-mass-part]').click()
 await field('material').fill('合金')
 await field('volume_mm3').fill('200000')
 await field('source').fill('质量表 Q1')
 await submit()
 await expect(dialog).toContainText('缺少材料密度')
 await dialog.locator('[data-mass-extra="1"]').click()
 await expect(dialog).toContainText('八孔')
 await field('extra_kg').fill('4')
 await field('source').fill('等效附件')
 await submit()
 await expect(dialog).toContainText('数据不全')
 await close()
 await expect(metric).toContainText('待验证')
 await act('massLedger')
 await dialog.locator('[data-mass-part]').click()
 await expect(field('source')).toHaveValue('质量表 Q1')
 await field('density_kg_m3').fill('7090')
 await submit()
 await expect(dialog).toContainText('设计质量 22.958 kg')
 await close()
 await expect(metric).toContainText('达标')
 await expect(metric).toContainText('余量 +0.142 kg')
 await act('report')
 await act('lock')
 await submit()
 const paper=page.locator('.lib-paper')
 await expect(paper).toContainText('固定报告 · 只读')
 const locked=await page.evaluate(()=>{
  const id=VE.active().id
  VE.open('req','massReq')
  return id
 })
 await act('massLedger')
 await dialog.locator('[data-mass-part]').click()
 await field('density_kg_m3').fill('8000')
 await submit()
 await close()
 await expect(metric).toContainText('未达标')
 await page.evaluate(key=>VE.open('docs',key),locked)
 expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
 await page.reload()
 for(const part of ['固定报告 · 只读','22.958 kg','7090 kg/m³','质量表 Q1','八孔','集中质量 4 kg'])await expect(paper).toContainText(part)
 await expect(paper).not.toContainText('8000 kg/m³')
 expect(await page.evaluate(()=>VE.s.jobs)).toEqual([])
 expect(errors).toEqual([])
})
