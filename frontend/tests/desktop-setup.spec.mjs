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
