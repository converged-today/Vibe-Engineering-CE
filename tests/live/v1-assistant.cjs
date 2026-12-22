'use strict'
// 第 07 章 AC-018、063–069。只启动临时工作区和仓库自带的离线协议样例。
const assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const {once}=require('node:events')
const {existsSync,mkdtempSync,cpSync,writeFileSync,rmSync}=require('node:fs')
const {resolve,join}=require('node:path')
const {tmpdir}=require('node:os')
const {chromium}=require('../../frontend/node_modules/playwright')
const root=resolve(__dirname,'../..')
const python=join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python')
const samples=join(root,'examples/agent')

async function main(){
  const dir=mkdtempSync(join(tmpdir(),'ve-assistant-'))
  const home=join(dir,'plugins')
  cpSync(samples,join(home,'imports'),{recursive:true})
  writeFileSync(join(home,'commands.json'),JSON.stringify(Object.fromEntries(
    ['cli','mcp'].map(k=>['example.'+k,[python,'-I',join(samples,k,'main.py')]]))))
  const server=spawn(python,['-B','-c',`
import sys, socket, uvicorn
from pathlib import Path
from vibe_engineering.api.app import create_app
root=Path(sys.argv[1])
app=create_app(root/"project",agent_home=root/"plugins",web_dist=Path("frontend/dist"))
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    print(sock.getsockname()[1],flush=True)
    uvicorn.Server(uvicorn.Config(app,log_level="warning")).run(sockets=[sock])
`,dir],{cwd:root,stdio:['ignore','pipe','inherit']})
  let browser,page
  try{
    const port=await Promise.race([once(server.stdout,'data').then(([buf])=>Number(buf.toString().trim())),
      once(server,'exit').then(()=>{throw Error('服务已退出')})])
    browser=await chromium.launch({...(!existsSync(chromium.executablePath())?{channel:'chrome'}:{}),
      args:['--enable-unsafe-swiftshader']})
    page=await browser.newPage({viewport:{width:1630,height:970},locale:'zh-CN'})
    const errors=[]
    page.on('pageerror',err=>errors.push(err.message))
    page.on('response',r=>{if(r.url().includes('/agent/')&&!r.ok())errors.push(r.status()+' '+r.url())})
    page.setDefaultTimeout(7500)
    await page.goto('http://127.0.0.1:'+port+'/#plugins')
    const a=k=>page.locator('[data-a="'+k+'"]').first().click()
    const ve=k=>page.locator('[data-ve="'+k+'"]').first().click()
    await page.locator('.pg-sub').filter({hasText:'已安装'}).waitFor()
    async function install(path){
      await a('pgInstall')
      await page.locator('input[name=path]').fill(path)
      for(const k of ['preview','install','probe','enable','confirm']) await a(k)
      await page.locator('[data-a=use]').waitFor()
    }
    const dialog=page.locator('#vedlg')
    for (const [path,label] of [['skill','前端盖安装孔固定支承检查'],['mcp','固定支承需核对面'],['support-coverage','7/8']]){
      await install(path)
      await a('use')
      if(path==='mcp')await dialog.locator('[name=query]').fill('支承')
      if(path==='support-coverage')await dialog.locator('[name=coverage]').setInputFiles(join(samples,'missing-h04.json'))
      if(path!=='skill')await a('prepare')
      await a('invoke')
      await dialog.filter({hasText:label}).waitFor()
      await page.keyboard.press('Escape')
    }
    await install('cli')
    await page.keyboard.press('Escape')
    await page.evaluate(()=>{VE.open('cad','block');VE.refreshAgent()})
    await ve('cliServices')
    await page.locator('#cliList button').first().click()
    await page.locator('#vask').fill('如果换材料会影响什么？')
    await ve('send')
    await page.locator('#cliConfirm').click()
    await page.locator('[data-ve^="cliReference:"]').waitFor()
    await page.evaluate(()=>{history.replaceState(null,'','#cae/modal');VE.open('cae','modal')})
    await page.locator('[data-ve^="cliReference:"]').click()
    assert.match(await dialog.innerText(),/气缸体.*block/)
    await page.keyboard.press('Escape')
    const before=await page.evaluate(()=>[VE.node('stress').value, VE.s.assembly, VE.s.runs.length, VE.s.jobs.length])
    async function ask(){
      await page.locator('#vask').fill('把模态提取改为 8 阶')
      await ve('send')
      await page.locator('#cliConfirm').click()
    }
    await ask()
    await ve('cliContinuous')
    await ve('cliPause')
    const revoked=page.waitForResponse(r=>r.url().endsWith('/agent/revoke'))
    await ve('cliRevoke')
    assert.equal((await revoked).status(),200)
    await ask()
    await ve('cliGrant')
    const writes=[],queries=[]
    // 服务端实际提交一次，浏览器丢失首份响应。只能读回原请求，不再发 apply。
    await page.route('**/agent/apply',async route=>{
      writes.push(route.request().postDataJSON().data.request_id)
      const response=await route.fetch()
      assert.equal(response.status(),200)
      await route.abort()
    })
    page.on('request',request=>{
      const url=new URL(request.url())
      if(url.pathname.endsWith('/agent/receipt')){
        assert.equal(request.method(),'GET')
        queries.push(url.searchParams.get('request_id'))
      }
    })
    await Promise.all([page.waitForEvent('load'),ve('cliApply')])
    await page.locator('#vask').waitFor()
    assert.equal(writes.length,1)
    assert.deepEqual(queries,writes)
    const result=await page.evaluate(async()=>{
      await VE.session.flush()
      const config=VE.s.ceData.configs[VE.s.cae.modal.key]
      return {value:VE.node("modal").value,modes:config.nodes.find(n=>n.uid==='control').v.modes,
        other:[VE.node('stress').value, VE.s.assembly, VE.s.runs.length, VE.s.jobs.length],
        messages:VE.s.messages,activity:(await VE.assist.request('list')).activity}
    })
    assert.equal(result.modes,8)
    assert.equal(result.value,"")
    assert.deepEqual(result.other,before)
    assert.equal(result.activity.filter(x=>x.action==='apply').length,1)
    assert.doesNotMatch(JSON.stringify(result.messages),/"(token|grant)":/)
    await page.unroute('**/agent/apply')
    // 通过设置页创建单频草稿，历史运行不作为当前读数，助手授权只写一项。
    await page.evaluate(()=>VE.newAnalysis('block',[2]))
    await page.locator('#anname').fill('单频核对')
    await page.locator('#amake').click()
    await page.locator('[data-s="open:control"]').click()
    await page.locator('select[data-f=scope]').selectOption('单频')
    await page.locator('input[data-f=frequency]').fill('10')
    await page.locator('.s-eh [data-s=apply]').click()
    const target=await page.evaluate(async()=>{
      const n=VE.s.nodes.find(x=>x.name==='单频核对')
      VE.s.selected=n.id
      VE.refreshAgent()
      await VE.session.flush()
      return {id:n.id,version:VE.s.ceData.configs[n.vtCaeKey].version}
    })
    await ve('cliServices')
    await page.locator('#cliList button').first().click()
    async function frequency(){
      await page.locator('#vask').fill('激励频率改为 12.5 Hz')
      await ve('send')
      await dialog.filter({hasText:'单频激励 10 Hz'}).waitFor()
      await page.locator('#cliConfirm').click()
      await page.locator('#veagent').filter({hasText:'单频激励 10 → 12.5 Hz'}).waitFor()
      await page.locator('[data-ve=cliGrant]').waitFor()
    }
    await frequency()
    const rejected=page.waitForResponse(r=>r.url().endsWith('/agent/reject'))
    await ve('cliRevoke')
    assert.equal((await rejected).status(),200)
    await frequency()
    await ve('cliGrant')
    await Promise.all([page.waitForEvent('load'),ve('cliApply')])
    await page.locator('#vask').waitFor()
    const updated=await page.evaluate(({id})=>{
      const n=VE.node(id), config=VE.s.ceData.configs[n.vtCaeKey]
      const control=config.nodes.find(x=>x.uid==='control').v
      return {value:n.value,frequency:control.frequency,scope:control.scope,version:config.version,
        other:[VE.node('stress').value, VE.s.assembly, VE.s.runs.length, VE.s.jobs.length]}
    },target)
    assert.deepEqual(updated,{value:'',frequency:12.5,scope:'单频',version:target.version+1,other:before})
    await ve('memory')
    await page.locator('#cliAdd').click()
    for(const [name,value] of Object.entries({title:'模态验证',content:'检查支承',evidence:'M5'}))
      await page.locator('#vedlg [name='+name+']').fill(value)
    await page.locator('#cliSave').click()
    await page.getByRole('button',{name:'编辑记忆'}).click()
    await page.locator('#cliDisable').click()
    await page.getByText('模态验证 · 已停用').waitFor()
    await ve('cliRecall')
    await page.getByText('没有适用于当前对象的已确认记忆。').waitFor()
    await page.keyboard.press('Escape')
    await page.evaluate(async()=>{
      const p=(await VE.assist.request('list')).plugins.find(x=>x.manifest.kind==='cli')
      await VE.assist.request('disable',{id:p.id,digest:p.digest})
      VE.open('flow')
    })
    await page.locator('.ve-tab.ve-on').filter({hasText:'VibeFlow'}).waitFor()
    await ve('add')
    await page.locator('#nname').fill('手动零件')
    await page.locator('#nconfirm').click()
    assert.equal(await page.evaluate(async()=>await VE.session.flush() && VE.s.nodes.some(n=>n.name==='手动零件')),true)
    assert.deepEqual(errors,[])
    console.log('AC-018、063–069 合成协议通过。Skill、MCP、缺孔 7/8、CLI 目录安装、测试和启用，连续授权暂停撤回，逐步修改 6 → 8 阶，拒绝单频建议后重新授权 10 → 12.5 Hz，重开回读、记忆停用、断开后手工创建零件。静强度与总成不变。')
  }catch(error){
    if(page&&!page.isClosed())console.error(await page.evaluate(()=>[
      document.querySelector('#toast')?.innerText,document.querySelector('#vedlg')?.innerText?.slice(-450),
      document.querySelector('#veagent')?.innerText?.slice(-500)]).catch(()=>null))
    throw error
  }finally{
    await browser?.close()
    if(server.exitCode===null){
      server.kill()
      await once(server,'exit')
    }
    rmSync(dir,{recursive:true,force:true})
  }
}
main().catch(e=>{console.error(e);process.exitCode=1})
