// 第 02 章 §1.2，AC-008。每个工作区使用独立的内存会话，不启动真实作业。
import {expect,test} from '@playwright/test'
import {createHash} from 'node:crypto'
import {part,sample} from './statics-fixture.js'

async function setup(page,mesh){
 let state=null,revision=0
 const errors=[],writes=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/api/**',route=>{
  const req=route.request(),path=new URL(req.url()).pathname,headers={'X-VE-Workspace':'tabs-local'}
  if(mesh){
   Object.assign(headers,{'X-VE-Mechanics-V3':'1','X-VE-Models':'1'})
   if(path==='/api/personal/statics/candidates')return route.fulfill({headers,json:mesh.candidate})
   if(req.method()==='GET'&&path.endsWith('jobs'))return route.fulfill({headers,json:{jobs:[]}})
   const bytes=mesh.files.get(path.split('/').at(-1))
   if(req.method()==='GET'&&bytes)return route.fulfill({headers,body:bytes})
  }
  if(path==='/api/personal/session'){
   if(req.method()==='GET')return route.fulfill({headers,json:{revision,state}})
   if(req.method()==='PUT'&&req.postDataJSON().expected_revision===revision){
    state=req.postDataJSON().state
    return route.fulfill({headers,json:{revision:++revision}})
   }
  }
  if(req.method()!=='GET')writes.push(path)
  return route.fulfill({status:404,headers,json:{}})
 })
 await page.goto('/')
 await expect(page.locator('.fl-plot')).toBeVisible()
 const click=key=>page.locator('[data-ve="'+key+'"]:visible').first().click()
 const tab=key=>page.locator('.ve-tab[data-key="'+key+'"]')
 const operation=key=>page.locator('[data-tab-action="'+key+'"]').click()
 const menu=key=>tab(key).click({button:'right'})
 const recent=async()=>{
  await click('plus')
  await click('closedTabs')
  await expect(page.locator('.ve-tab-list')).toBeVisible()
 }
 const keys=()=>page.evaluate(()=>VE.s.tabs.map(t=>t.key))
 const history=()=>page.evaluate(()=>[VE.s.jobs.map(j=>j.id),VE.s.runs.map(r=>[r.id,r.accepted]),VE.s.assembly])
 const check=async()=>{
  expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
  expect(errors).toEqual([])
  expect(writes).toEqual([])
 }
 return {tab,menu,click,operation,keys,check,recent,history}
}

test('常驻 Flow、窄屏溢出、拖动后的关闭范围与最近关闭按系统独立',async({page})=>{
 const {tab,menu,keys,operation,check,click,recent,history}=await setup(page)
 const original=await history()
 await expect(page.locator('.ve-nav [data-ve=openTabs]')).toBeHidden()
 await page.evaluate(()=>{VE.open('docs','doc1');VE.open('req','req1');VE.open('caeHistory','DEMO-490')})
 const docs='docs:doc1',req='req:req1',past='caeHistory:DEMO-490'
 await tab(req).dragTo(tab(docs))
 expect(await keys()).toEqual(['flow:',req,docs,past])
 await page.setViewportSize({width:680,height:800})
 await expect(page.locator('#veagent')).toBeHidden()
 await page.locator('.ve-nav [data-ve=openTabs]').click()
 const filter=page.locator('.ve-tab-list input')
 await filter.fill('DEMO-490')
 await expect(page.locator('.ve-tab-list [data-open]:visible')).toHaveCount(1)
 await filter.press('Enter')
 await expect(page.locator('.ceh-banner')).toContainText('609 Hz')
 await menu(docs)
 await operation('right')
 expect(await keys()).toEqual(['flow:',req,docs])
 await recent()
 await page.locator('[data-open]').filter({hasText:'DEMO-490'}).click()
 await expect(page.locator('.ve-tab.ve-on')).toContainText('只读')
 await expect(page.locator('.ceh-banner')).toContainText('609 Hz')
 await expect(page.locator('.ceh [data-s=submit]')).toHaveCount(0)
 await page.setViewportSize({width:1440,height:900})
 // matchMedia 会重绘工具栏，等待宽屏面板挂回后再定位键盘目标。
 await expect(page.locator('#veagent')).toBeVisible()
 const target=tab(req).locator('[data-ve^="tab:"]')
 await target.focus()
 await expect(target).toBeFocused()
 await page.keyboard.press('Shift+F10')
 await expect(page.locator('.ve-tab-options')).toBeVisible()
 await operation('others')
 expect(await keys()).toEqual(['flow:',req])
 await menu('flow:')
 await expect(page.locator('[data-tab-action=page]')).toBeDisabled()
 await operation('right')
 expect(await keys()).toEqual(['flow:'])
 await click('projects')
 await click('sys:edu')
 await recent()
 await expect(page.locator('[data-empty]')).toContainText('暂无最近关闭')
 await click('close')
 await click('projects')
 await click('sys:ice')
 await recent()
 await expect(page.locator('.ve-tab-list [data-open]')).toHaveCount(3)
 await page.locator('[data-open]').filter({hasText:'DEMO-490'}).click()
 expect(await history()).toEqual(original)
 await check()
 await page.reload()
 await expect(page.locator('.ceh-banner')).toContainText('609 Hz')
 await recent()
 await expect(page.locator('[data-empty]')).toContainText('暂无最近关闭')
 await check()
})

test('窄屏工具页、插件页和分屏下可用鼠标和键盘交替打开目录与助手',async({page})=>{
 await page.setViewportSize({width:720,height:840})
 const {click,check,history}=await setup(page)
 const original=await history()
 const panels=async target=>{
  for(const name of ['side','agent']){
   const panel=page.locator('#ve'+name)
   if(target===name)await expect(panel).toBeVisible()
   else await expect(panel).toHaveCount(0)
  }
 }
 const toggle=async(name,key)=>{
  const button=page.locator('.ve-nav [data-ve="'+name+'"]')
  await button.press(key)
  await expect(button).toBeFocused()
  await panels(name)
 }
 await panels()
 await page.evaluate(()=>VE.open('cae','modal'))
 await click('side')
 await panels('side')
 await toggle('agent','Enter')
 await toggle('side','Space')
 await page.evaluate(()=>VE.refreshAgent())
 await panels('agent')
 await page.evaluate(()=>VE.open('plugins'))
 await expect(page.locator('.ve-view[data-pane="plugins:"]')).toBeVisible()
 await panels()
 await click('agent')
 await panels('agent')
 await click('side')
 await panels('side')
 await toggle('agent','Space')
 await click('agent')
 await panels()
 await page.evaluate(()=>VE.refreshAgent())
 await panels('agent')
 await page.evaluate(()=>{VE.open('docs','doc1');VE.open('cae','modal')})
 await click('split')
 await click('left:docs:doc1')
 await expect(page.locator('.ve-pane')).toHaveCount(2)
 await click('side')
 await panels('side')
 await toggle('agent','Enter')
 await toggle('side','Enter')
 await click('split')
 await panels()
 expect(await history()).toEqual(original)
 await check()
})

test('批量关闭在取消时保留所有标签，重开草稿与只读回看各自独立',async({page})=>{
 const {tab,menu,keys,operation,check,click,recent,history}=await setup(page)
 const original=await history()
 await page.evaluate(()=>{VE.open('docs','doc1');VE.open('cae','modal')})
 const note=page.locator('.ce-shell [data-f=notes]')
 // 宽屏可能已展开设置，点根节点会确定打开，避免切换按钮反而收起。
 await page.locator('.ce-shell [data-s="open:root"]').click()
 await expect(note).toBeVisible()
 await note.fill('标签草稿')
 await click('split')
 await click('left:docs:doc1')
 const initial=await keys()
 await menu('flow:')
 await operation('others')
 await expect(page.locator('[data-keep]')).toBeVisible()
 await click('close')
 expect(await keys()).toEqual(initial)
 await expect(page.locator('.ve-pane')).toHaveCount(2)
 await expect(note).toHaveValue('标签草稿')
 await menu('flow:')
 await operation('others')
 await page.locator('[data-keep]').click()
 expect(await keys()).toEqual(['flow:'])
 await recent()
 await page.locator('[data-open]').filter({hasText:'自由模态分析'}).click()
 await expect(note).toHaveValue('标签草稿')
 await page.evaluate(()=>VE.vt.inspectRun('DEMO-1-modal-M6'))
 await expect(tab('cae:modal')).toContainText('只读')
 await click('remove:cae:modal')
 await page.evaluate(()=>VE.open('cae','modal'))
 await recent()
 await page.locator('[data-open]').filter({hasText:'DEMO-1-modal-M6'}).click()
 await expect(page.locator('.ceh-banner')).toContainText('665 Hz')
 await expect(page.locator('.ve-tab.ve-on')).toContainText('只读')
 await click('tab:cae:modal')
 await expect(note).toHaveValue('标签草稿')
 await expect(page.locator('.ce-shell')).toHaveCount(1)
 expect(await history()).toEqual(original)
 await check()
})

// 同一份合成四面体的两个独立工况。只模拟读取网格原件和候选，不提交任务。
async function meshExample(){
 const node=part(),v=node.stepMesh.versions[0],files=new Map()
 node.stepMesh.selected=0
 node.stepMesh.versions=[v]
 v.solids=1
 const {field,job:{model}}=await sample({session:{workspace:'tabs-local'},s:{systemKey:'fixture'}},node,1)
 function store(bytes){
  const blob_sha256=createHash('sha256').update(bytes).digest('hex')
  files.set(blob_sha256,bytes)
  return {blob_sha256}
 }
 v.mesh=store(['*NODE',...field.points.map(p=>p.join(',')),'*ELEMENT,TYPE=C3D4','1,1,2,3,4'].join('\n'))
 v.topology=store(JSON.stringify({schema:1,mesh_sha256:v.mesh.blob_sha256,
   faces:model.faces.map(({id,body,kind})=>({id,body,kind,sides:[[1,id]]}))}))
 const {mesh_id,candidate_sha256,bodies,element_type,faces}=model
 const candidate={mesh_id,candidate_sha256,bodies,element_type,faces,
  mesh_sha256:v.mesh.blob_sha256,topology_sha256:v.topology.blob_sha256}
 return {node,files,candidate}
}

test('静力草稿的关闭只确认一次，批量关闭后续页取消时两侧编辑均保留',async({page})=>{
 const mesh=await meshExample()
 const {keys,check,menu,operation,click,recent}=await setup(page,mesh)
 const prompts=[]
 page.on('dialog',async dialog=>{prompts.push(dialog.message());await dialog.dismiss()})
 const first='statics:fixture-part',second='statics:other'
 const editor=key=>page.locator('.ve-view[data-pane="'+key+'"] .vs-statics')
 const value=key=>editor(key).locator('[name=young_mpa]')
 async function material(key){
  await expect(editor(key).locator('[data-edit-status]')).toBeAttached()
  await editor(key).locator('.s-bar [data-s=material]').click()
 }
 await page.evaluate(node=>{
  VE.s.nodes.push(node,{...structuredClone(node),id:'other',name:'另一个工况',meshCaseId:'other-load'})
  VE.open('statics',node.id)
 },mesh.node)
 await material(first)
 await value(first).fill('207001')
 await click('remove:'+first)
 await click('close')
 await expect(value(first)).toHaveValue('207001')
 await click('remove:'+first)
 await page.locator('[data-keep]').click()
 await recent()
 await page.locator('[data-open]').filter({hasText:'试件'}).click()
 await expect(value(first)).toHaveValue('207001')
 await page.evaluate(()=>VE.open('statics','other'))
 await material(second)
 await value(second).fill('207002')
 await click('split')
 await click('left:'+first)
 await expect(value(first)).toHaveValue('207001')
 await expect(value(second)).toHaveValue('207002')
 await menu('flow:')
 await operation('others')
 await page.locator('[data-discard]').click()
 await expect(page.locator('[data-keep]')).toBeVisible()
 await click('close')
 expect(await keys()).toEqual(['flow:',first,second])
 await expect(value(first)).toHaveValue('207001')
 await expect(value(second)).toHaveValue('207002')
 await click('remove:'+first)
 await page.locator('[data-discard]').click()
 expect(await keys()).toEqual(['flow:',second])
 await expect(value(second)).toHaveValue('207002')
 await recent()
 await page.locator('[data-open]').filter({hasText:'试件'}).click()
 await material(first)
 await expect(value(first)).toHaveValue('210000')
 expect(prompts).toEqual([])
 await check()
})
