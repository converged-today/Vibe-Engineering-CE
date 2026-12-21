// 第 07 章 AC-018、067–069。仅模拟本机助手协议，不启动工具。
import {expect,test} from '@playwright/test'

const sha='a'.repeat(64)
const pkg=(kind,capability)=>({
  id:'fixture.'+kind,digest:({skill:'1',mcp:'2',engineering:'3'}[kind]).repeat(64),
  manifest:{id:'fixture.'+kind,kind,version:'1.2.3',name:'同名插件',capabilities:[capability],
    permissions:kind==='skill'?[]:['read.selectedInputs'],network:false,inputs:[],outputs:[],
    ...(kind==='mcp'?{tools:[{name:capability,unit:'mm'}]}:{})},
  source:{kind:'directory',name:'fixture'},files:[{name:'manifest.json',size:8,sha256:sha}],
  enabled:true,tested:true,default:false,
})

async function fixture(page,plugins=[]){
  const calls=[],errors=[],activity=[]
  const skill={...pkg('skill','read.method'),enabled:false,tested:false}
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    catalog.features.assistant={available:true}
    await route.fulfill({response,json:catalog})
  })
  await page.route('**/api/personal/agent/*',async route=>{
    const request=route.request(),op=request.url().split('/').at(-1)
    const {catalog,data}=request.postDataJSON(),headers={'X-VE-Workspace':request.headers()['x-ve-workspace']}
    const reply=(json,status=200)=>route.fulfill({headers,json,status})
    const item=plugins.find(p=>data.id===p.id&&data.digest===p.digest)
    calls.push({op,catalog,data})
    if(op==='list')return reply({plugins,activity})
    if(op==='preview')return reply({...skill,previous_digest:null,added_permissions:[],removed_permissions:[],changed_files:['manifest.json']})
    activity.unshift({id:data.id||skill.id,action:op,status:'成功',time:'2026-12-22T06:00:00.000Z'})
    if(op==='install'&&data.digest===skill.digest){plugins.push(skill);return reply(skill)}
    if(!item)return reply({detail:'版本不一致'},409)
    if(op==='probe'){
      item.tested=true
      return reply({logged_in:true,version:item.manifest.version,capabilities:item.manifest.capabilities})
    }
    if(op==='enable')item.enabled=true
    if(op==='disable')item.enabled=item.tested=item.default=false
    if(op==='default')item.default=true
    if(op==='uninstall')plugins.splice(plugins.indexOf(item),1)
    if(op==='invoke'){
      if(item===skill)return reply({text:'仅读取 <img src=x onerror="alert(1)"> 方法文本'})
      if(item.manifest.kind==='mcp')return reply({value:35,unit:data.arguments.query==='错配'?'MPa':'mm'})
      return reply({detail:'网格与约束摘要不一致'},409)
    }
    return reply(item)
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  await page.evaluate(async()=>{await VE.session.flush();VE.open('plugins')})
  await expect(page.locator('.pg-sub')).toContainText('已安装')
  const dialog=page.locator('#vedlg[open]'),button=k=>dialog.locator('[data-a="'+k+'"]:not(.pg-close)')
  const card=k=>page.locator('.pg-card[data-id="fixture.'+k+'"]')
  const go=async(...keys)=>{for(const key of keys)await button(key).click()}
  return {calls,errors,dialog,button,card,go,plugins}
}

test('安装、测试、项目连接、单次授权和卸载彼此独立，Skill 只显示文本',async({page})=>{
  const {calls,errors,dialog,button,card,go,plugins}=await fixture(page)
  await page.locator('[data-a="pgDetail:skill"]').click()
  await expect(dialog).toContainText('内置样例')
  await go('pgInstall')
  await dialog.locator('input[name=path]').fill('fixture')
  await go('preview')
  await expect(dialog).toContainText('安装差异')
  expect(calls.filter(x=>x.op!=='list').map(x=>x.op)).toEqual(['preview'])
  await go('install')
  await expect(button('enable')).toBeDisabled()
  await go('probe')
  await expect(dialog).toContainText('测试通过')
  await expect(card('skill')).toContainText('未连接')
  await go('enable','confirm')
  await expect(card('skill')).toContainText('已连接')
  await go('default','confirm')
  await expect(card('skill')).toContainText('默认')
  await go('use')
  await expect(dialog).toContainText('本次读取')
  expect(calls.some(x=>x.op==='invoke')).toBe(false)
  await go('invoke')
  await expect(dialog).toContainText('<img src=x')
  await expect(dialog.locator('img')).toHaveCount(0)
  const [call]=calls.filter(x=>x.op==='invoke')
  expect(call.data).toEqual({id:'fixture.skill',digest:'1'.repeat(64),tool:'read.method',arguments:{},confirmed:true,request_id:expect.stringMatching(/^[0-9a-f-]{36}$/)})
  await go('close')
  plugins[0].tested=false
  await page.evaluate(()=>VE.open('plugins'))
  await expect(card('skill')).toContainText('待修复')
  await card('skill').click()
  await expect(dialog).toContainText('需重新测试')
  await expect(button('use')).toBeDisabled()
  await go('probe')
  await expect(button('use')).toBeEnabled()
  await go('disable','confirm')
  await expect(card('skill')).toContainText('未连接')
  await go('uninstall','confirm')
  await expect(card('skill')).toHaveCount(0)
  await go('close')
  await page.locator('[data-a=pgLog]').click()
  await expect(dialog).toContainText('当前项目')
  await expect(dialog).toContainText('fixture.skill')
  expect(new Set(calls.map(x=>x.catalog)).size).toBe(1)
  expect(errors).toEqual([])
})

test('同名 MCP 与工程检查按版本确认，错配和失败不显示有效值',async({page})=>{
  const {calls,errors,dialog,card,go}=await fixture(page,[pkg('mcp','find'),pkg('engineering','inspect.supportCoverage')])
  await card('mcp').click()
  for(const query of ['支架','错配']){
    await go('use')
    await dialog.locator('[name=query]').fill(query)
    await go('prepare')
    await expect(dialog).toContainText(query)
    await go('invoke')
    if(query==='错配'){
      await expect(dialog).toContainText('不展示结果')
      await expect(dialog).not.toContainText('返回值')
    }else await expect(dialog).toContainText('返回值35')
    await go('back')
  }
  await go('close')
  await card('engineering').click()
  await go('use')
  const inputs={expected:{object_id:'底板'},mesh:{mesh_revision:'R2'},constraints:{case_id:'八孔固定'}}
  await dialog.locator('[name=coverage]').setInputFiles({name:'input.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(inputs))})
  await go('prepare')
  await expect(dialog).toContainText('八孔固定')
  await go('invoke')
  await expect(dialog).toContainText('网格与约束摘要不一致')
  const callsMade=calls.filter(x=>x.op==='invoke').map(x=>x.data)
  expect(callsMade.map(x=>x.arguments)).toEqual([{query:'支架'},{query:'错配'},inputs])
  expect(new Set(callsMade.map(x=>x.request_id)).size).toBe(3)
  expect(errors).toEqual([])
})
