// AC-007、018、063。浏览器仅使用隔离会话，不连真实外部程序。
import {test,expect} from '@playwright/test'
import {randomUUID} from 'node:crypto'

async function setup(page,options={}) {
 const headers={'X-VE-Workspace':randomUUID(),'X-VE-Project-Id':randomUUID(),'X-VE-Capabilities':'1'}
 const events=[],errors=[]
 let state=null,revision=0
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/api/**',async route=>{
  const req=route.request(),path=new URL(req.url()).pathname,reply=json=>route.fulfill({headers,json})
  if(path==='/api/personal/session'){
   if(req.method()==='GET')return reply({state,revision})
   const body=req.postDataJSON()
   if(req.method()==='PUT'&&body.expected_revision===revision){
    state=body.state
    return reply({revision:++revision})
   }
  }
  if(path==='/api/personal/capabilities')return reply({schema_version:1,replay_sources:[],deck:null,
    features:{assistant:{available:true}},desktop:true,platform:'darwin',...options})
  if(path.startsWith('/api/personal/agent/')){
   const op=path.split('/').at(-1)
   events.push(op)
   if(op==='list')return reply({plugins:[],activity:[]})
   if(op==='rsi_tick')return reply({pending:0})
   if(op==='codex-status')return reply({state:'signed-out',message:'请登录'})
  }
  errors.push(path)
  return route.fulfill({headers,status:404,json:{}})
 })
 await page.goto('/')
 const dialog=page.locator('#vedlg[open]')
 const click=k=>dialog.locator('[data-ve="'+k+'"]').click()
 const check=()=>{
   expect(events.filter(k=>!['list','codex-status','rsi_tick'].includes(k))).toEqual([])
   expect(errors).toEqual([])
 }
 return {dialog,click,check,read:()=>state,events}
}

test('桌面首启创建空白工程，检查工具不自动连接或派发，刷新回到原系统',async({page})=>{
 await page.setViewportSize({width:720,height:800})
 const {dialog,click,read,events,check}=await setup(page)
 await expect(dialog).toContainText('从自己的项目开始')
 await expect(dialog.locator('[data-state]')).toHaveText(['按项目连接','未配置','需 Windows','需 Windows'])
 await dialog.locator('[data-guide=solid]').click()
 await expect(dialog.locator('#tool-solid')).toContainText('Vibe-Engineering-Personal-V1.zip')
 expect(events).not.toContain('codex-status')
 await click('quickProject')
 await dialog.locator('[name=project]').fill('夹具设计')
 await dialog.locator('[name=system]').fill('底板')
 await dialog.locator('summary').click()
 await dialog.locator('[name=projectCode]').fill('ice')
 await dialog.locator('[type=submit]').click()
 await expect(dialog.locator('[role=alert]')).toContainText('唯一')
 await dialog.locator('[name=projectCode]').fill('Z-001')
 await dialog.locator('[type=submit]').dblclick()
 await expect(dialog).toContainText('Z-001 · 底板')
 await expect(dialog).toContainText('codex login')
 expect(read().systems.filter(r=>r[1]==='Z-001')).toHaveLength(1)
 const own=read().index
 expect(read().states[own].runs).toEqual([])
 expect(read().states[own].nodes.map(n=>n.name)).toEqual(['底板'])
 await page.keyboard.press('Escape')
 await page.reload()
 await expect(page.locator('.ve-nav')).toBeVisible()
 await expect(dialog).toHaveCount(0)
 await expect(page.locator('.fl-vt-rail')).toContainText('尚无模型')
 await page.locator('.ve-foot [data-ve=jobs]').click()
 await expect(page.locator('#jlayer')).toContainText('尚未接入本机求解器')
 await expect(page.locator('#jlayer')).not.toContainText('演示')
 await page.locator('#jlayer [data-ve=setup]').click()
 await expect(dialog).toContainText('Z-001 · 底板')
 await page.keyboard.press('Escape')
 await page.evaluate(()=>VE.actions.import())
 await expect(dialog).toContainText('仅记录来源')
 await expect(dialog.locator('#step-generate')).toHaveCount(0)
 expect(read().index).toBe(own)
 check()
})

test('工具校验失败与未安装分开，入口可在帮助中重开，不影响示例工作流',async({page})=>{
 const {dialog,click,check}=await setup(page,{platform:'win32',unavailable:['gmsh','kit']})
 await expect(dialog.locator('[data-state]')).toHaveText(['按项目连接','需修复','需修复','未配置','未配置'])
 await dialog.locator('[data-guide=aba]').click()
 await expect(dialog.locator('#tool-aba')).toContainText('abaqus.json')
 await dialog.locator('[data-guide=gmsh]').click()
 await expect(dialog.locator('#tool-gmsh')).toContainText('启动校验未通过')
 await dialog.getByRole('button',{name:'查看内置示例'}).click()
 await page.reload()
 await expect(page.locator('.ve-nav')).toBeVisible()
 await expect(dialog).toHaveCount(0)
 await page.locator('.ve-foot [data-ve=help]').click()
 await click('setup')
 await expect(dialog).toContainText('本机工具')
 await page.keyboard.press('Escape')
 await page.evaluate(()=>VE.open('plugins'))
 await page.locator('[data-a="pgDetail:ccx"]').click()
 await expect(dialog).toContainText('未配置')
 await dialog.locator('[data-a=pgSetup]').click()
 await expect(dialog).toContainText('本机工具')
 check()
})

// AC-007、009、012。模拟相同物理像素在不同缩放下的可用宽度，不替代原生屏幕实测。
for(const scale of [1,1.25,1.5,2])test.describe('桌面缩放 '+scale,()=>{
 test.use({deviceScaleFactor:scale,viewport:{width:1440/scale,height:900/scale}})
 test('中英文字体从本机加载，首启与助手键盘操作可达',async({page})=>{
  const requests=[]
  page.on('request',req=>{if(req.resourceType()==='font')requests.push(new URL(req.url()))})
  const {dialog,check}=await setup(page,{platform:scale===2?'darwin':'win32',
    features:{kit:{available:true}},unavailable:['ccx']})
  await expect(dialog.locator('[data-local-tool=solid] [data-state]')).toHaveAttribute('data-state','ready')
  const fonts=await page.evaluate(async()=>{
    await document.fonts.ready
    return [...new Set([...document.fonts].filter(f=>f.status==='loaded').map(f=>f.family.replace(/['"]/g,'')))]
  })
  for(const family of ['Inter Variable','Noto Sans SC Variable'])expect(fonts).toContain(family)
  expect(requests.length).toBeGreaterThan(0)
  for(const req of requests)expect(req.origin).toBe(new URL(page.url()).origin)
  const overflow=()=>page.evaluate(()=>[...document.querySelectorAll(
    '.ve-nav, .ve-foot, .ve-setup, .ve-setup-tool, .ve-setup-tool .btn, .ve-prompt, .fl-top'
  )].filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>el.className))
  expect(await overflow()).toEqual([])
  const quick=dialog.locator('[data-ve=quickProject]')
  await quick.focus()
  await quick.press('Enter')
  await expect(dialog.locator('[name=project]')).toBeFocused()
  await dialog.locator('[name=project]').fill('工装')
  await dialog.locator('[name=system]').fill('夹紧机构')
  await dialog.locator('[type=submit]').click()
  await expect(dialog).toContainText('夹紧机构')
  await page.keyboard.press('Escape')
  await expect(page.locator('.fl-plot')).toBeVisible()
  if(scale===2)await page.locator('.ve-nav [data-ve=agent]').click()
  await expect(page.locator('.ve-thread strong').first()).toBeInViewport({ratio:1})
  if(scale<2)await expect(page.locator('.ve-thread [data-ve=setup]')).toBeInViewport({ratio:1})
  await page.locator('#vask').focus()
  await expect(page.locator('.ve-prompt')).toHaveCSS('border-top-color','rgb(56, 99, 223)')
  expect(await overflow()).toEqual([])
  check()
 })
})

test('网页保持原型排版，不请求桌面字体',async({page})=>{
 const fonts=[]
 page.on('request',r=>{if(r.resourceType()==='font')fonts.push(r.url())})
 const {dialog,check}=await setup(page,{desktop:false})
 await expect(page.locator('.fl-plot')).toBeVisible()
 await expect(dialog).toHaveCount(0)
 await page.evaluate(()=>document.fonts.ready)
 await expect(page.locator('html')).not.toHaveClass(/ve-desktop/)
 expect(fonts).toEqual([])
 check()
})

test('Tauri 切换系统前回读 CAD，失败不建项目，等待时不接受第二次切换',async({page})=>{
 await page.addInitScript(()=>{window.__VE_TAURI__=true})
 const {dialog,click,check}=await setup(page)
 await click('quickProject')
 await dialog.locator('[name=project]').fill('新建工装')
 await dialog.locator('[name=system]').fill('工装系统')
 const original=await page.evaluate(()=>{
   const node=VE.s.nodes.find(n=>n.type==='part')
   VE.hasCAD=id=>id===node.id
   VE.flushCAD=async()=>{throw Error('写入失败')}
   return [VE.sys(),VE.db().systems.length,VE.db().catalog.length]
 })
 const submit=dialog.locator('button[type=submit]')
 await submit.click()
 await expect(dialog.locator('[name=project]')).toHaveValue('新建工装')
 expect(await page.evaluate(()=>[VE.sys(),VE.db().systems.length,VE.db().catalog.length])).toEqual(original)
 await page.evaluate(()=>{VE.flushCAD=()=>new Promise(resolve=>{window.resumeCAD=resolve})})
 await submit.click()
 await page.waitForFunction(()=>VE.switchingSystem===true)
 expect(await page.evaluate(async()=>{
   const before=VE.sys()
   const ok=await VE.cmd('sys:'+VE.db().systems.find(([id])=>id!==before)[0])
   return [ok,before===VE.sys(),document.body.inert]
 })).toEqual([false,true,true])
 await page.evaluate(()=>window.resumeCAD(true))
 await expect(dialog.locator('.ve-setup-saved')).toBeVisible()
 expect(await page.evaluate(()=>[VE.db().systems.length,VE.db().catalog.length,document.body.inert])).toEqual([original[1]+1,original[2]+1,false])
 check()
})
