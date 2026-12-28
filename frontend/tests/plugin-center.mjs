// 第 07 章 AC-018、067–069。文件均在内存中，模拟插件注册表和抽屉。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {pluginSource,pluginCard,pluginCenter,checkedCoverage,pluginCatalog} from '../src/v1/plugin-center.js'

test('本机 Codex CLI 替代静态入口，保留真实插件摘要、连接状态和其他工具',()=>{
  const record=sample()
  record.id=record.manifest.id='ce.codex.bracket'
  record.manifest.kind='cli'
  record.manifest.name='Codex · 支架设计'
  record.enabled=record.tested=record.default=true
  const builtin=[{id:'cli'},{id:'aba'}]
  const cli=pluginCard(record)
  assert.equal(cli.name,'Codex CLI')
  assert.equal(cli.record.manifest.name,'Codex · 支架设计')
  assert.deepEqual(cli.readiness,['已连接','on'])
  assert.deepEqual(pluginCatalog([cli],builtin),[cli,builtin[1]])
  assert.deepEqual(pluginCatalog([],builtin),builtin)
  assert.equal(pluginCatalog([pluginCard(sample())],builtin).length,3)
})

const file=(path,text='abc')=>({name:path.split('/').at(-1),webkitRelativePath:path,size:Buffer.byteLength(text),
  arrayBuffer:async()=>new TextEncoder().encode(text).buffer})
const digest='a'.repeat(64)
const sample=()=>({
  id:'test.sample',digest,manifest:{schema:1,id:'test.sample',kind:'skill',name:'支架',version:'1.0.0',
    entry:'SKILL.md',permissions:[],capabilities:['read.method'],network:false,inputs:[],outputs:[]},
  files:[{name:'manifest.json',size:100,sha256:digest}],source:{kind:'directory',name:'sample'},
  enabled:false,tested:false,default:false,
})

test('来源按导入相对路径、完整提交号、ZIP 或选择的目录组装',async()=>{
  assert.deepEqual(await pluginSource('directory',{path:' sample/pkg '}),{kind:'directory',path:'sample/pkg'})
  const commit='f'.repeat(40)
  assert.deepEqual(await pluginSource('git',{path:'sample',commit}),{kind:'git',path:'sample',commit})
  assert.deepEqual(await pluginSource('zip',{files:[file('sample.zip')]}),{kind:'zip',name:'sample.zip',data:'YWJj'})
  assert.deepEqual(await pluginSource('upload',{files:[file('pkg/manifest.json','{}'),file('pkg/text/method.txt')]}),
    {kind:'directory',name:'pkg',files:[{name:'manifest.json',data:'e30='},{name:'text/method.txt',data:'YWJj'}]})
  for(const path of ['/tmp/demo','..','sample/../demo','C:\\demo','https://host.invalid/repo']){
    await assert.rejects(pluginSource('directory',{path}),/相对路径/)
  }
  await assert.rejects(pluginSource('git',{path:'sample',commit:'HEAD'}),/完整/)
  await assert.rejects(pluginSource('zip',{files:[{size:2097153}]}),/2 MiB/)
  for(const files of [[file('sample/README.md')],[file('sample/manifest.json'),file('sample/.env')],
    [file('sample/manifest.json'),file('other/secret')],Array(65).fill(file('sample/readme'))])
    await assert.rejects(pluginSource('upload',{files}))
})

test('版本摘要标识卡片，当前项目启用且本服务测试通过才可用',()=>{
  const item=sample(),card=pluginCard(item)
  assert.equal(card.readiness[1],'off')
  assert.equal(pluginCard({...item,tested:true}).readiness[1],'off')
  assert.equal(pluginCard({...item,enabled:true}).readiness[1],'fix')
  assert.equal(pluginCard({...item,enabled:true,tested:true}).readiness[1],'on')
  assert.notEqual(pluginCard({...item,digest:'b'.repeat(64)}).id,card.id)
  for(const change of [{digest:'invalid'},{id:'other'},{files:[]},{source:{kind:'unknown'}}])
    assert.throws(()=>pluginCard({...item,...change}),/不完整/)
})

function harness(request){
  const view={s:{},scope:'a',frame:{isConnected:true}}
  const db={index:'S',systems:[['S','Project']],catalog:[['Project','项目一']]}
  const esc=x=>String(x).replaceAll('<','&lt;')
  const V={s:view.s,db:()=>db,esc,assist:{available:()=>true,scope:()=>view.scope,request}}
  const dialog={open:true,querySelector:()=>view.panel}
  function pgDialog(title,body,footer,select){
    if(view.panel)view.panel.isConnected=false
    const alert={scrollIntoView(){}}
    view.panel={style:{},isConnected:true,setAttribute(){},removeAttribute(){},querySelector:()=>alert}
    Object.assign(view,{title,body,footer,alert,select})
  }
  const helpers={el:{querySelector:()=>view.frame},dialog,pgDialog,
    pgHint:esc,pgInfo:(k,v)=>k+esc(v),pgIntro:p=>esc(p.name),pgMark:()=>'',dependencies:()=>[],
    B:(action,label,css,icon,disabled)=>action+(disabled?'[disabled]':''),
    update(cards,note){view.cards=cards;view.note=note}}
  view.center=pluginCenter(V,helpers)
  view.press=key=>view.select(key,{isConnected:true})
  return view
}

test('迟到目录和离开页面后的授权均失效，返回项目只展示活动摘要',async()=>{
  const item={...sample(),enabled:true,tested:true}
  const {promise,resolve}=Promise.withResolvers()
  const calls=[]
  const h=harness(async op=>{calls.push(op);return promise})
  const pending=h.center.load()
  h.scope='b'
  resolve({plugins:[item],activity:[{id:item.id,action:'invoke',status:'成功',time:'now'}]})
  assert.equal(await pending,false)
  assert.equal(h.cards,undefined)
  h.scope='a'
  await h.center.load()
  h.center.detail(h.cards[0])
  await h.press('use')
  assert.match(h.body,/仅授权本次读取/)
  h.scope='b'
  await h.press('invoke')
  assert.deepEqual(calls,['list','list'])
  h.scope='a'
  await h.center.activity()
  assert.match(h.panel.innerHTML,/项目一/)
  assert.match(h.panel.innerHTML,/成功/)
})

test('重启须再次测试，服务回执错配或列表未核实均不激活调用',async()=>{
  const item={...sample(),enabled:true}
  let version='0.9.0'
  const calls=[]
  const h=harness(async op=>{
    calls.push(op)
    if(op==='list')return {plugins:[structuredClone(item)],activity:[]}
    if(op==='probe')return {version,logged_in:true,capabilities:['read.method']}
    throw Error('意外调用')
  })
  await h.center.load()
  h.center.detail(h.cards[0])
  assert.match(h.footer,/use\[disabled\]/)
  await h.press('use')
  assert.deepEqual(calls,['list'])
  await h.press('probe')
  assert.match(h.alert.textContent,/回执/)
  version=item.manifest.version
  await h.press('probe')
  assert.match(h.alert.textContent,/状态已变化/)
  item.tested=true
  await h.press('probe')
  assert.match(h.body,/测试通过/)
  assert.doesNotMatch(h.footer,/disabled/)
})

test('重复点击确认只发送一个明确版本的请求，切换项目后拒绝迟到内容',async()=>{
  const item={...sample(),enabled:true,tested:true}
  const {promise,resolve}=Promise.withResolvers(),sent=[]
  const h=harness(async(op,data)=>{
    if(op==='list')return {plugins:[item],activity:[]}
    sent.push({op,data})
    return promise
  })
  await h.center.load()
  h.center.detail(h.cards[0])
  await h.press('use')
  const select=h.select
  const running=select('invoke',{isConnected:true})
  await select('invoke',{isConnected:true})
  assert.equal(sent.length,1)
  const {request_id,...body}=sent[0].data
  assert.match(request_id,/^[a-f0-9-]{36}$/)
  assert.deepEqual(body,{id:item.id,digest,tool:'read.method',arguments:{},confirmed:true})
  h.scope='other'
  resolve({text:'迟到内容'})
  await running
  assert.doesNotMatch(h.body,/迟到内容/)
})

test('支承覆盖输出须与选定版本、实例、网格和工况一致',()=>{
  const card=pluginCard(sample())
  const expected={project_id:'p',assembly_revision:'A',instance_id:'i',object_id:'o',design_revision:'d',body_id:'b',holes:[{hole_id:'H1'}]}
  const mesh={expected_sha256:digest,mesh_revision:'M',element_type:'C3D10'}
  const constraints={mesh_sha256:digest,revision:'R',case_id:'C',mode:'mounted_modal'}
  const input={expected,mesh,constraints}
  const output={plugin_id:card.key,plugin_digest:digest,plugin_version:'1.0.0',type:'engineering.checkResult',unit:'1',
    input_sha256:digest,output_sha256:digest,constraints_sha256:digest,mesh_sha256:digest,expected_sha256:digest,
    missing:['H1'],ambiguous:[],holes:[{hole_id:'H1'}],coverage:'0/1',
    location:{...expected,...mesh,...constraints,constraint_revision:'R'}}
  assert.equal(checkedCoverage(card,input,output),true)
  for(const key of ['case_id','instance_id','mesh_revision','constraint_revision','object_id','body_id','design_revision'])
    assert.equal(checkedCoverage(card,input,{...output,location:{...output.location,[key]:'other'}}),false)
  for(const key of ['plugin_digest','plugin_version','mesh_sha256','expected_sha256','type','unit'])
    assert.equal(checkedCoverage(card,input,{...output,[key]:'other'}),false)
})
