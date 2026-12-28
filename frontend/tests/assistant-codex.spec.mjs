// 第 07 章 AC-063。会话与助手服务均在测试内存中模拟，不访问任何真实工程、CLI 或模型。
import {randomUUID} from 'node:crypto'
import {expect,test} from '@playwright/test'

test('自建项目须先连接 Codex，再逐次确认外发，重开只复用本项目默认连接',async({page,baseURL})=>{
  const errors=[],calls=[],workspace=randomUUID(),project=randomUUID()
  const headers={'X-VE-Workspace':workspace,'X-VE-Project-Id':project,'X-VE-Capabilities':'1'}
  const id='ce.codex.bracket',digest='a'.repeat(64),fingerprint='b'.repeat(64)
  const cli={id,digest,enabled:true,tested:true,default:true,builtin_codex:true,
    manifest:{id,version:'1.0.0',name:'Codex · 支架设计',kind:'cli',network:true,
      capabilities:['ask'],permissions:['read.selectedInputs'],inputs:[],outputs:[]},
    source:{kind:'directory',name:'ce-codex'},files:[{name:'manifest.json',sha256:'c'.repeat(64),size:512}]}
  let revision=0,state=null,connected=false,availability='missing'
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/*',route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname
    const reply=json=>route.fulfill({headers,json})
    const refuse=()=>{errors.push(req.method()+' '+path);return route.abort()}
    if(url.origin!==new URL(baseURL).origin)return refuse()
    if(!path.startsWith('/api/'))return route.continue()
    if(path==='/api/personal/capabilities')return reply({
      schema_version:1,features:{assistant:{available:true}},replay_sources:[],deck:null
    })
    if(path==='/api/personal/session'){
      if(req.method()==='GET')return reply({revision,state})
      if(req.method()!=='PUT')return refuse()
      const body=req.postDataJSON()
      if(body.expected_revision!==revision||!body.state)return refuse()
      state=body.state
      return reply({revision:++revision})
    }
    if(!path.startsWith('/api/personal/agent/')||req.method()!=='POST'||
        req.headers()['x-ve-project-id']!==project||req.headers()['x-ve-workspace']!==workspace)return refuse()
    const op=path.split('/').at(-1),{catalog,system,data}=req.postDataJSON()
    if(op==='rsi_tick')return reply({pending:0})
    calls.push({op,catalog,system,data})
    const list=()=>reply({plugins:connected&&catalog==='LAB'?[cli]:[],activity:[]})
    if(op==='list')return list()
    if(catalog!=='LAB'||system!==state.index)return refuse()
    if(op==='codex-status')return reply({
      state:availability,id,digest,enabled:false,tested:false,default:false,
      message:'合成检测',...(availability==='available'?{fingerprint}:{})
    })
    if(op==='codex-connect'&&availability==='available'&&data.confirmed===true&&data.fingerprint===fingerprint){
      connected=true
      return list()
    }
    if(op==='ask'&&connected&&data.id===id&&data.digest===digest&&data.confirmed===true)
      return reply({text:'合成回执 · 请核对孔边距。',reference:{
        node_id:data.node_id,case_id:data.case_id,system_id:system,rev:'',revision
      }})
    return refuse()
  })

  const pane=page.locator('#veagent'),dialog=page.locator('#vedlg[open]'),draft=page.locator('#vask')
  const action=k=>page.locator('[data-ve="'+k+'"]').first().click()
  const flush=async()=>expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
  const sent=()=>calls.filter(c=>c.op!=='list'&&c.op!=='codex-status')
  await page.goto('/')
  await expect(pane).toContainText('离线规则演示')
  await flush()
  await action('projects')
  await action('newproj')
  await page.locator('#vname').fill('夹具验证')
  await page.locator('#vcode').fill('LAB')
  await page.locator('#vcreate').click()
  await action('newsys')
  await page.locator('#vowner').selectOption('LAB')
  await page.locator('#vname').fill('安装支架')
  await page.locator('#vcode').fill('LAB-A')
  await page.locator('#vcreate').click()
  await expect(pane).toContainText('CLI · 未连接')
  await expect(pane).not.toContainText('演示')
  await expect(pane.locator('[data-ve=allow]')).toHaveCount(0)
  await flush()
  const system=state.index,question='支架安装孔需要检查哪些尺寸？'
  await draft.fill(question)
  await draft.press('Enter')
  await expect(dialog).toContainText('选择助手服务')
  await expect(dialog).not.toContainText('演示')
  await page.keyboard.press('Escape')
  await expect(draft).toHaveValue(question)
  await expect(pane.locator('.ve-msg')).toHaveCount(0)

  for(const [status,hint] of [['missing','未找到 Codex CLI'],['signed-out','未登录']]){
    availability=status
    await pane.locator('[data-ve=connectCodex]').click()
    await expect(dialog).toContainText(hint)
    await expect(dialog.locator('[data-ve=setup]')).toBeVisible()
    await expect(dialog.locator('#codexConfirm')).toHaveCount(0)
    await page.keyboard.press('Escape')
  }
  availability='available'
  await pane.locator('[data-ve=connectCodex]').click()
  await expect(dialog).toContainText('夹具验证（LAB） · 安装支架')
  await expect(dialog).toContainText('联网只读')
  await page.keyboard.press('Escape')
  expect(sent()).toEqual([])
  await pane.locator('[data-ve=connectCodex]').click()
  await dialog.locator('#codexConfirm').click()
  await expect(pane).toContainText('已连接 · Codex')
  expect(sent()).toEqual([{op:'codex-connect',catalog:'LAB',system,data:{confirmed:true,fingerprint}}])
  expect(calls.filter(c=>c.op==='codex-status').every(c=>Object.keys(c.data).length===0)).toBe(true)
  await expect(draft).toHaveValue(question)
  await draft.press('Enter')
  await expect(dialog).toContainText(question)
  await expect(dialog).toContainText('对象信息仅在本机核对')
  await page.keyboard.press('Escape')
  expect(sent()).toHaveLength(1)
  await draft.press('Enter')
  await dialog.locator('#cliConfirm').click()
  await expect(pane).toContainText('合成回执 · 请核对孔边距。')
  expect(sent()[1]).toEqual({op:'ask',catalog:'LAB',system,data:{
    id,digest,question,confirmed:true,node_id:'engine',case_id:'default',request_id:expect.stringMatching(/^[a-f0-9-]{36}$/)
  }})
  await flush()
  expect(JSON.stringify(state)).not.toContain(fingerprint)
  const count=calls.length
  await page.reload()
  await expect(pane).toContainText('已连接 · Codex')
  await expect(pane).toContainText('合成回执')
  expect(calls.slice(count).map(x=>x.op)).toEqual(['list'])
  await action('projects')
  await action('sys:ice')
  await expect(pane).toContainText('离线规则演示')
  await expect(pane).not.toContainText('合成回执')
  expect(sent()).toHaveLength(2)
  expect(errors).toEqual([])
})
