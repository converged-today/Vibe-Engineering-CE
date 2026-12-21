// 第 04、10、12 章 AC-044～051。合成回读仅验证传输与比较，不是实算证据。
import {expect,test} from '@playwright/test'
import {readFile} from 'node:fs/promises'

test('八类分析的解析算例与工程隔离，回读核对输入摘要和采样点',async({page})=>{
  test.setTimeout(90000)
  const errors=[],jobs=[]
  page.on('pageerror',error=>errors.push(error.message))
  page.on('request',r=>{if(r.method()==='POST'&&/jobs/.test(r.url()))jobs.push(r.url())})
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  await page.evaluate(()=>VE.newAnalysis('engine',[2,3,4,5,6,7,8,9]))
  const ids=await page.evaluate(()=>VE.s.nodes.map(n=>n.id))
  await page.locator('#amake').click()
  await expect(page.locator('[data-ce=bench]')).toBeVisible()
  const cases=await page.evaluate(ids=>VE.s.nodes.filter(n=>!ids.includes(n.id)&&n.type==='analysis').map(n=>n.id),ids)
  expect(cases).toHaveLength(8)
  const box=page.locator('[data-bench]')
  const button=box.locator('[type=submit]')
  const chart=box.locator('svg[role=img]')
  for(const [index,id] of cases.entries()){
    if(index)await page.evaluate(id=>VE.open('cae',id),id)
    await page.locator('[data-ce=bench]').click()
    await expect(button).toBeVisible()
    await button.click()
    await expect(chart).toBeVisible()
    const pending=page.waitForEvent('download')
    await box.locator('[data-download]').click()
    const file=JSON.parse(await readFile(await (await pending).path(),'utf8'))
    const {reference,...input}=file
    expect(input.input_sha256).toMatch(/^[0-9a-f]{64}$/)
    const upload=async data=>box.locator('[type=file]').setInputFiles({
      name:'sample.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))
    })
    const report=box.locator('[data-comparison]')
    await upload({...input,observed:reference})
    await expect(report).toContainText('读数在算例容差内')
    if(!index){
      await upload(file)
      await expect(report).toContainText('检查 JSON')
      reference.curve.pop()
      await upload({...input,observed:reference})
      await expect(report).toContainText('核对未通过')
      await upload({...input,observed:reference,input_sha256:'0'.repeat(64)})
      await expect(report).toContainText('当前冻结输入不符')
      await box.locator('[name=mass_kg]').fill('-1')
      await expect(chart).toHaveCount(0)
      await button.click()
      await expect(box.locator('[role=alert]')).not.toBeEmpty()
    }
    await box.locator('select').selectOption('chapter12')
    await expect(chart).toHaveCount(0)
    await button.click()
    await expect(chart).toBeVisible()
    if(input.kind==='fatigue'){
      await box.locator('select').selectOption('history')
      await button.click()
      await expect(box.locator('[data-reference]')).toContainText('0.5 次 / 允许 1000000 次')
      await box.locator('[name=history]').fill('[[0,100000000],[1,100000000]]')
      await button.click()
      await expect(box.locator('[data-reference]')).toContainText('零损伤')
      await expect(chart).toHaveCount(0)
    }
    await page.keyboard.press('Escape')
    await expect(box).toHaveCount(0)
  }
  expect(await page.evaluate(cases=>cases.some(id=>VE.node(id).value||VE.s.runs.some(r=>r.node===id)),cases)).toBe(false)
  expect(jobs).toEqual([])
  expect(errors).toEqual([])
})
