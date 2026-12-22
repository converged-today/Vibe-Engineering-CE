// 第 06 章 AC-055–058、061。使用隔离工作区中的合成读数，无计算服务。
import {expect,test} from '@playwright/test'
import {readFile} from 'node:fs/promises'

test('自建系统按独立工况绑定、复核候选，归档重开与导出保留原值和运行',async({page})=>{
 const errors=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.goto('/')
 await expect(page.locator('.ve-nav')).toBeVisible()
 await page.locator('[data-ve=projects]').first().click()
 await page.locator('[data-ve=newsys]').click()
 await page.locator('#vname').fill('支架验证')
 await page.locator('#vcode').fill('SPEC-REQ')
 await page.locator('#vcreate').click()
 await expect(page.locator('.fl-vt-rail')).toContainText('尚无模型')
 await page.evaluate(()=>{
  const s=VE.s
  const n={id:'analysisX',name:'安装模态',parent:'plate',input:'plate',type:'analysis',kind:'模态分析',rev:'V1',
   solver:'CalculiX',value:'512.4 Hz',cases:[{id:'eight',name:'八孔固定',rev:'V1',value:'512.4 Hz'},
    {id:'four',name:'四孔固定',rev:'V1',value:'486.2 Hz',externalCase:true}]}
  s.nodes.push({id:'plate',name:'顶板',type:'part',parent:'engine',rev:'V1'},n,
   {id:'bound',type:'req',name:'强度验证',parent:'plate',rev:'V1'},
   {id:'report',type:'doc',name:'验证报告',parent:'plate',rev:'D1'})
  s.runs.push(...n.cases.map(c=>({id:'run-'+c.id,node:n.id,caseId:c.id,rev:n.rev,solver:n.solver,value:c.value,
   accepted:true,input:{object:'plate',revision:n.rev,analysisId:n.id,caseId:c.id,material:'钢',boundary:c.id}})))
  s.lib.req={bound:{desc:'一阶频率至少 500 Hz',list:[{id:'limit',name:'一阶频率',unit:'Hz',mode:'下限',lo:500,sources:[]}]}}
  s.lib.docs={report:{kind:'md',body:'{{验证报告}}',version:1,parent:'plate',changes:[]}}
  VE.open('req','bound')
 })
 const metric=page.locator('[data-mid=limit]'),row=i=>metric.locator('[data-sid]').nth(i)
 const form=page.locator('.lib-dialog'),field=k=>form.locator('[name="'+k+'"]')
 const submit=()=>form.locator('[type=submit]').click()
 const lib=k=>page.locator('[data-lib="'+k+'"]').first().click()
 for(const [key,role] of [['analysisX','必验'],['analysisX#four','参考']]){
  await lib('bind')
  await field('key').selectOption(key)
  await field('role').selectOption(role)
  await submit()
 }
 await expect(metric).toContainText('余量 +12.4 Hz')
 await expect(row(1)).toContainText('四孔固定')
 await row(1).locator('select').selectOption('必验')
 await expect(metric).toContainText('余量 -13.8 Hz')
 await row(1).locator('select').selectOption('参考')
 const limit=async value=>{
  await lib('editRule')
  await field('lo').fill(value)
  await submit()
 }
 await limit('520')
 await expect(metric).toContainText('余量 -7.6 Hz')
 await limit('500')
 await page.evaluate(()=>{
  const run=structuredClone(VE.s.runs.find(r=>r.id==='run-eight'))
  VE.s.runs.unshift({...run,id:'run-retry',value:'498.6 Hz',accepted:false})
  VE.render()
 })
 await expect(row(0)).toContainText('结果冲突')
 await lib('review')
 await field('decision').selectOption('replace')
 await field('reason').fill('已核对同一输入和阶次')
 await submit()
 await expect(row(0)).toContainText('run-retry')
 await expect(row(0).locator('td').nth(2)).toHaveText('498.6 Hz')
 await expect(row(0).locator('td').nth(4)).toHaveText('未达标')
 await lib('report')
 await lib('lock')
 await submit()
 await expect(page.locator('.lib-paper')).toContainText('固定报告 · 只读')
 const locked=await page.evaluate(()=>{
  const id=VE.active().id
  const snapshot=VE.requirementSnapshot(id)
  VE.open('req','bound')
  return {id,snapshot}
 })
 expect(locked.snapshot.evidence.runs.map(r=>r.id).sort()).toEqual(['run-eight','run-four','run-retry'])
 await limit('490')
 await page.evaluate(id=>{
  VE.node('analysisX').rev='V2'
  VE.node('plate').rev='V2'
  VE.open('docs',id)
 },locked.id)
 expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
 await page.reload()
 await expect(page.locator('.lib-paper')).toContainText('固定报告 · 只读')
 expect(await page.evaluate(id=>VE.requirementSnapshot(id),locked.id)).toEqual(locked.snapshot)
 await lib('evidence')
 await expect(form).toContainText('已核对同一输入和阶次')
 await page.locator('dialog[open] [data-ve=close]').click()
 const pdf=await page.evaluate(()=>VE.session.hasDocumentPdf)
 for(const format of ['md','html',...(pdf?['pdf']:[]),'print']){
  await lib('export')
  await field('format').selectOption(format)
  const downloaded=format!=='print'&&page.waitForEvent('download')
  await submit()
  let output
  if(format==='print')output=await page.locator('iframe[srcdoc]').getAttribute('srcdoc')
  else{
   const file=await downloaded,bytes=await readFile(await file.path())
   if(format==='pdf'){
    expect(bytes.subarray(0,5).toString()).toBe('%PDF-')
    output=await page.evaluate(async payload=>{
     const {putBytes}=await import('/src/v1/portable.js')
     const workspace=VE.session.workspace
     const source=await putBytes(workspace,Uint8Array.from(atob(payload),c=>c.charCodeAt(0)))
     const response=await fetch('/api/personal/docs/text',{method:'POST',headers:{'Content-Type':'application/json',
      'X-VE-Workspace':workspace},body:JSON.stringify(source)})
     return (await response.json()).pages.map(p=>p.text).join('')
    },bytes.toString('base64'))
   }else output=bytes.toString()
  }
  for(const part of ['验证报告','498.6 Hz','未达标','run-retry','run-four','500 Hz','V1'])
   expect(output.replace(/\s/g,'')).toContain(part.replace(/\s/g,''))
 }
 expect(await page.evaluate(()=>VE.s.jobs)).toEqual([])
 expect(errors).toEqual([])
})
