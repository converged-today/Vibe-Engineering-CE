// node --test frontend/tests/assistant-panel.mjs
// 合成回归。只模拟工作台 DOM 和 V.assist，不启动本机服务、CLI 或求解器。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {assistantPanel} from '../src/v1/assistant-panel.js'

const tick = () => new Promise(resolve => setImmediate(resolve))
const proposal = {node_id:'modal', case_id:'bare', token:'private-token', evidence:'mesh-proof', before:6, after:8}
const answer = {text:'请核对映射。', reference:{node_id:'modal', case_id:'bare', rev:'V8', token:'private-token'}, proposal}

function element() {
  const children = new Map()
  return {
    isConnected:true,
    querySelector(key) {
      if (!children.has(key)) children.set(key, element())
      return children.get(key)
    },
    querySelectorAll() {
      return Array.from(this.innerHTML.matchAll(/<button/g), (_, i) => this.querySelector(i))
    }
  }
}

function setup(handlers = {}) {
  const calls = [], saves = [], notices = []
  const node = {id:'modal', name:'自由模态', type:'analysis', kind:'模态分析', rev:'V8', mesh:'M5',
    cases:[{id:'bare', name:'裸缸体'}]}
  const part = {id:'block', type:'part', name:'气缸体', rev:'V8'}
  const s = {selected:'modal', messages:[], convos:[], jobs:[{status:'running'}], memory:'不外发',
    nodes:[node, part], activeCase:{}, scope:'A', enabled:{CLI:true}}
  let dialog, state = s, reloads = 0
  globalThis.window = {location:{reload:() => reloads++}}
  const V = {
    actions:{}, get s() { return state }, node:id => state.nodes.find(n => n.id === id),
    modal(title, html, init) {
      V.close()
      dialog = {...element(), title, html}
      dialog.done = init?.(dialog)
    },
    close() { if (dialog) dialog.isConnected = false },
    active:() => ({k:'flow'}), esc:x => String(x ?? '').replaceAll('<','&lt;'),
    button:(key,label) => '[' + key + ']' + label, toast:m => notices.push(m), save:() => saves.push(JSON.stringify(state)),
    session:{projectId:'project',hasAssistantReceipts:true,flush:async () => { calls.push(['flush']); return true }},
    selectTarget:id => state.selected = id,
    assist:{
      available:() => true, scope:() => state.scope,
      async request(op, body) {
        calls.push([op, body])
        if (handlers[op]) return handlers[op](body)
        if (op === 'list') return {plugins:[
          {enabled:false, manifest:{kind:'cli'}}, {enabled:true, manifest:{kind:'skill'}},
          {id:'service', digest:'digest', enabled:true, tested:true, default:true, manifest:{kind:'cli', name:'本机 CLI'}}
        ]}
        if (op === 'ask') return answer
        if (op === 'grant') return {grant:'private-grant'}
        if (op === 'receipt') return {status:'not_found',receipt:null}
        if (op === 'apply') return {revision:9, before:6, after:8,node_id:'modal',case_id:'bare',
          message_id:calls.find(([op])=>op==='ask')[1].request_id}
        if (op === 'cancel' || op === 'revoke') return {}
        throw Error('意外调用 ' + op)
      }
    }
  }
  const panel = assistantPanel(V, () => {}, () => {}, () => {})
  const a = V.actions
  const el = name => dialog.querySelector(name)
  const click = name => el(name).onclick()
  async function connect() {
    a.cliServices()
    await dialog.done
    const choices = el('#cliList').querySelectorAll('button')
    assert.equal(choices.length, 1)
    choices[0].onclick()
  }
  async function send() {
    await connect()
    panel.preview('检查映射')
    await click('#cliConfirm')
  }
  return {V, calls, saves, notices, panel, node, s, a, click, el, connect, send,
    switchSystem() { state = {...s, scope:'B', messages:[]} },
    get dialog() { return dialog }, get reloads() { return reloads }}
}

const defaultCLI={id:'ce.codex.bracket',digest:'a'.repeat(64),tested:true,enabled:true,default:true,
  manifest:{kind:'cli',name:'Codex · 支架设计'}}

test('项目默认 CLI 重开后自动选中，读取服务不会试连或提问，仍须单次确认外发',async()=>{
  const h=setup({list:()=>({plugins:[defaultCLI]})})
  await h.panel.restoreDefault()
  await h.panel.restoreDefault()
  assert.ok(h.panel.online())
  assert.equal(h.panel.name(),defaultCLI.manifest.name)
  h.panel.preview('核对两条筋的宽度')
  assert.match(h.dialog.html,/确认发送/)
  assert.deepEqual(h.calls.map(c=>c[0]),['list'])
  assert.equal(h.saves.length,0)
  assert.equal(h.s.messages.length,0)
  h.panel.reset()
  await h.panel.restoreDefault()
  assert.equal(h.panel.name(),defaultCLI.manifest.name)
  assert.equal(h.calls.length,2)
})

test('未连接、未测试、非默认、非 CLI 和冲突默认项不会被自动调用',async()=>{
  for(const [plugins,status] of [
    [[{...defaultCLI,enabled:false}],''],
    [[{...defaultCLI,tested:false}],'retest'],
    [[{...defaultCLI,tested:undefined}],'retest'],
    [[{...defaultCLI,default:false}],''],
    [[{...defaultCLI,manifest:{kind:'mcp'}}],''],
    [[defaultCLI,{...defaultCLI,id:'other'}],'unavailable']
  ]){
    const h=setup({list:()=>({plugins})})
    await h.panel.restoreDefault()
    assert.ok(!h.panel.online())
    assert.equal(h.panel.status(),status)
    assert.deepEqual(h.calls.map(c=>c[0]),['list'])
  }
})

test('等新系统保存完成再查默认项，切换系统后丢弃旧结果',async()=>{
  const saving=Promise.withResolvers(),first=Promise.withResolvers()
  let n=0
  const h=setup({list:()=>++n===1?first.promise:{plugins:[]}})
  h.V.session.pendingSave=saving.promise
  const restore=h.panel.restoreDefault()
  await tick()
  assert.equal(h.calls.length,0)
  saving.resolve(true)
  await tick()
  assert.equal(h.calls.length,1)
  h.switchSystem()
  await h.panel.restoreDefault()
  first.resolve({plugins:[defaultCLI]})
  await restore
  assert.ok(!h.panel.online())
  assert.equal(h.panel.status(),'')
  assert.equal(h.calls.length,2)
})

test('手动离线覆盖迟到的默认项，插件中心可直接切换及断开',async()=>{
  const pending=Promise.withResolvers()
  let n=0
  const h=setup({list:()=>++n===1?pending.promise:{plugins:[]}})
  const restoring=h.panel.restoreDefault()
  await tick()
  h.a.cliServices()
  await h.dialog.done
  h.click('#cliOffline')
  pending.resolve({plugins:[defaultCLI]})
  await restoring
  await h.panel.restoreDefault()
  assert.ok(!h.panel.online())
  assert.equal(n,2)
  h.V.selectAssistantCLI(defaultCLI)
  assert.equal(h.panel.name(),defaultCLI.manifest.name)
  h.V.invalidateAssistantCLI(defaultCLI.id)
  assert.ok(!h.panel.online())
})

test('AC-063 外发确认只提交白名单，切焦点后引用原对象，历史不保留授权', async () => {
  const d = Promise.withResolvers()
  const h = setup({ask:() => d.promise})
  h.s.selected = 'block'
  await h.connect()
  h.panel.preview('材料影响？')
  for (const field of ['确认发送','本机 CLI','材料影响？','block','V8','part','网格','配置摘要'])
    assert.ok(h.dialog.html.includes(field))
  assert.deepEqual(h.calls.map(c => c[0]), ['list'])
  const sent = h.click('#cliConfirm')
  await tick()
  const [, body] = h.calls.at(-1)
  assert.deepEqual(body, {question:'材料影响？', node_id:'block', case_id:'default', request_id:body.request_id,
    digest:'digest', id:'service', confirmed:true})
  assert.match(body.request_id,/^[0-9a-f-]{36}$/)
  h.s.selected = 'modal'
  await h.panel.deauthorize()
  d.resolve({text:'只读', reference:{node_id:'block', rev:'V8'}})
  await sent
  h.a.cliReference(1)
  assert.match(h.dialog.html,/气缸体/)
  h.click('#cliLocate')
  assert.equal(h.s.selected,'block')
  assert.deepEqual(h.calls.map(c => c[0]), ['list','flush','ask'])
})

test('AC-063 取消使用咨询原请求号，撤销或切换工程后丢弃迟到回答', async () => {
  for (const cancel of [true,false]) {
    const d = Promise.withResolvers()
    const h = setup({ask:() => d.promise})
    const sent = h.send()
    await tick()
    if (cancel) {
      await h.a.cliCancel()
      assert.deepEqual(h.calls.at(-1), ['cancel',{request_id:h.calls[2][1].request_id}])
    } else h.switchSystem()
    d.resolve(answer)
    await sent
    assert.equal(h.s.messages.length,1)
    if (!cancel) assert.equal(h.V.s.messages.length,0)
    assert.equal(h.panel.controls(),'')
  }
})

test('AC-064 逐步授权，防双击，重送沿用原号，成功后刷新且不再保存旧工程', async () => {
  let attempts = 0
  const h = setup({apply:() => {
    if (++attempts === 1) throw Error('连接中断')
    return {revision:9,before:6,after:8,message_id:h.calls[2][1].request_id,node_id:'modal',case_id:'bare'}
  }})
  await h.send()
  await Promise.all([h.a.cliGrant(), h.a.cliGrant()])
  assert.deepEqual(h.calls.at(-1),['grant',{token:proposal.token}])
  await Promise.all([h.a.cliApply(), h.a.cliApply()])
  assert.match(h.panel.controls(),/cliApply/)
  await h.a.cliApply()
  assert.deepEqual(h.calls.map(c => c[0]),['list','flush','ask','grant','flush','apply','receipt','flush','apply'])
  assert.deepEqual(h.calls[6][1],{request_id:h.calls[5][1].request_id})
  assert.deepEqual(h.calls[5],h.calls[8])
  assert.notEqual(h.calls[5][1].request_id,h.calls[2][1].request_id)
  assert.equal(h.reloads,1)
  assert.equal(h.node.mesh,'M5')
  assert.doesNotMatch(h.saves.join('') + JSON.stringify(h.s),/private-grant|private-token/)
  assert.equal(h.panel.controls(),'')
})

test('AC-064 连续授权可暂停撤回，迟到的授权也会撤回，独立作业保持运行', async () => {
  for (const late of [false,true]) {
    const d = Promise.withResolvers()
    const h = setup({grant:() => d.promise})
    await h.send()
    const granting = h.a.cliContinuous()
    if (late) h.a.cliRevoke()
    d.resolve({grant:'private-grant'})
    await granting
    if (!late) {
      assert.match(h.panel.controls(),/cliPause/)
      h.a.cliPause()
      assert.match(h.panel.controls(),/cliApply/)
      h.a.cliRevoke()
    }
    await h.a.cliApply()
    assert.deepEqual(h.calls.at(-1),['revoke',{grant:'private-grant'}])
    assert.equal(h.s.jobs[0].status,'running')
    assert.equal(h.reloads,0)
  }
})

test('AC-065 跨对象、跨工况、映射歧义和换网格都不能套用旧建议', async () => {
  for (const change of [{node_id:'stress'}, {case_id:'other'}, {before:0}]) {
    const h = setup({ask:() => ({...answer,proposal:{...proposal,...change}})})
    await h.send()
    assert.equal(h.panel.controls(),'')
    assert.match(h.s.messages[1].text,/阻断/)
  }
  for (const change of [{mesh:'M6'}, {mappingIssue:true}, {inputVersion:3}]) {
    const h = setup()
    await h.send()
    await h.a.cliGrant()
    Object.assign(h.node,change)
    await h.a.cliApply()
    assert.equal(h.calls.at(-1)[0],'revoke')
    h.a.cliReference(1)
    assert.match(h.dialog.html,/mesh-proof/)
    assert.match(h.dialog.html,/M5/)
    assert.match(h.dialog.html,/仅显示当时/)
  }
})

test('AC-066 本地手动召回，修订编辑与停用，切换工程隔离', async () => {
  const items = []
  const h = setup({recall:() => ({items:h.V.s.scope === 'A' ? items.filter(x=>x.active) : []}), memories:() => ({items:h.V.s.scope === 'A' ? items : []}), remember:body => {
    items[0] = {...body, id:'m', revision:body.revision + 1}
    return items[0]
  }})
  h.panel.memory()
  await h.dialog.done
  h.click('#cliAdd')
  const fields = {title:'安装孔', content:'核对孔数', condition:'modal', evidence:'运行 1'}
  async function enter(data) {
    for (const key in data) h.el('[name=' + key + ']').value = data[key]
    await h.click('#cliSave')
    await h.dialog.done
  }
  await enter(fields)
  assert.deepEqual(h.calls.find(c => c[0] === 'remember')[1],{...fields, active:true, revision:0})
  h.el('#cliItems').querySelector(0).onclick()
  await enter({...fields, content:'复核孔数'})
  assert.equal(items[0].revision,2)
  async function recall(expected) {
    h.a.cliRecall()
    await h.dialog.done
    assert.equal(h.el('#cliItems').innerHTML.includes('复核孔数'),expected)
  }
  await recall(true)
  h.s.selected = 'block'
  await recall(false)
  h.s.selected = 'modal'
  h.panel.memory()
  await h.dialog.done
  h.el('#cliItems').querySelector(0).onclick()
  await h.click('#cliDisable')
  assert.equal(items[0].active,false)
  await recall(false)
  h.switchSystem()
  await recall(false)
  assert.ok(h.calls.every(([op]) => ['memories','remember','recall'].includes(op)))
})

test('AC-063 发送前来源变化或保存失败不外发，错版回答不进入历史', async () => {
  const h = setup({ask:() => ({...answer, reference:{node_id:'stress'}})})
  await h.connect()
  h.panel.preview('第一次')
  h.node.rev = 'V9'
  await h.click('#cliConfirm')
  assert.deepEqual(h.calls.map(c => c[0]), ['list'])
  h.V.session.flush = async () => false
  h.panel.preview('第二次')
  await h.click('#cliConfirm')
  assert.equal(h.s.messages.length,0)
  h.V.session.flush = async () => true
  h.panel.preview('第三次')
  await h.click('#cliConfirm')
  assert.equal(h.s.messages.length,1)
  assert.match(h.notices.at(-1),/来源不符/)
  assert.equal(h.panel.controls(),'')
})

test('AC-064 连续应用前保存失败暂停，断线后仅以原请求号恢复回执', async t => {
  t.mock.timers.enable({apis:['setTimeout']})
  let n = 0
  const h = setup({apply:() => {
    n++
    throw Error('断线')
  },receipt:()=>({status:'applied',receipt:{revision:10,message_id:h.calls[2][1].request_id,
      before:6,after:8,node_id:'modal',case_id:'bare'}})})
  await h.send()
  await h.a.cliContinuous()
  h.V.session.flush = async () => false
  t.mock.timers.tick(3000)
  await tick()
  assert.equal(n,0)
  assert.match(h.panel.controls(),/cliApply/)
  h.V.session.flush = async () => true
  await h.a.cliApply()
  await h.a.cliApply()
  assert.equal(h.reloads,1)
  assert.equal(n,1)
  assert.equal(h.calls.at(-1)[0],'receipt')
  assert.equal(h.calls.at(-1)[1].request_id,h.calls.at(-2)[1].request_id)
})

test('AC-064 连续应用在等待结束后仅写入一次', async t => {
  t.mock.timers.enable({apis:['setTimeout']})
  const h = setup()
  await h.send()
  await h.a.cliContinuous()
  t.mock.timers.tick(2999)
  assert.equal(h.calls.at(-1)[0],'grant')
  t.mock.timers.tick(1)
  await tick()
  await h.a.cliApply()
  assert.equal(h.calls.filter(([op]) => op === 'apply').length,1)
  assert.equal(h.reloads,1)
})

test('AC-063 离线咨询保留，新会话恢复默认 CLI 但不继承授权', async () => {
  const h = setup()
  const pane = element(), textarea = element()
  globalThis.document = {getElementById:id => ({veagent:pane, vask:textarea})[id]}
  window.VE = Object.assign(h.V, {
    ico:() => '', sys:() => 'ice', date:() => 'today', typeIcon:{}, isExample:() => true, guess:() => []
  })
  h.V.assist.available = () => false
  await import('../src/v1/agent.js')
  h.V.agent()
  assert.match(pane.innerHTML,/离线规则演示/)
  textarea.value = '查看插件'
  h.a.send()
  assert.equal(h.s.messages[1].go,'plugins')
  h.a.newchat()
  assert.equal(h.s.convos.length,1)
  assert.equal(h.calls.length,0)
  h.V.assist.available = () => true
  await h.connect()
  assert.match(pane.innerHTML,/本机 CLI/)
  textarea.value = '提取八阶'
  h.a.send()
  assert.match(h.dialog.html,/确认发送/)
  await h.click('#cliConfirm')
  assert.match(pane.innerHTML,/cliGrant/)
  h.a.newchat()
  await tick()
  assert.match(pane.innerHTML,/本机 CLI/)
  assert.equal(h.calls.filter(([op])=>op==='ask').length,1)
  assert.doesNotMatch(pane.innerHTML,/cliGrant/)
  assert.doesNotMatch(JSON.stringify(h.s.convos),/private-token/)
  delete globalThis.document
})

test('AC-064 未知、错配或断线时仅允许查询，撤权后仍可只读核对，不自动刷新',async()=>{
  let mode='offline'
  const h=setup({apply:()=>{throw Error('未收到回执')},receipt:()=>{
    if(mode==='offline') throw Error('服务暂不可用')
    if(mode==='unknown') return {status:'unknown',receipt:null}
    return {status:'applied',receipt:{revision:9,before:6,after:8,message_id:h.calls[2][1].request_id,
      node_id:mode==='wrong'?'other':'modal',case_id:'bare'}}
  }})
  await h.send()
  await h.a.cliGrant()
  await h.a.cliApply()
  for(mode of ['unknown','wrong']){
    await Promise.all([h.a.cliReceipt(),h.a.cliReceipt()])
    await h.a.cliApply()
    assert.match(h.panel.controls(),/cliReceipt/)
    assert.doesNotMatch(h.panel.controls(),/cliApply/)
  }
  h.a.cliRevoke()
  await tick()
  assert.doesNotMatch(h.panel.controls(),/cliRevoke|cliApply/)
  mode='ok'
  await h.a.cliReceipt()
  assert.equal(h.reloads,0)
  assert.equal(h.panel.controls(),'')
  assert.equal(h.calls.filter(([k])=>k==='apply').length,1)
  assert.equal(h.calls.filter(([k])=>k==='receipt').length,4)
  assert.match(h.notices.at(-1),/保存点 9/)
})

test('AC-064 刷新仅保留原号和核对条件，跨工程不可见，无法由历史发起写入',async t=>{
  const cache=new Map()
  globalThis.sessionStorage={getItem:key=>cache.get(key),setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)}
  t.after(()=>{delete globalThis.sessionStorage})
  const h=setup({apply:()=>{throw Error('断线')},receipt:()=>({status:'unknown'})})
  await h.send()
  await h.a.cliGrant()
  await h.a.cliApply()
  assert.equal(cache.size,1)
  assert.doesNotMatch([...cache.values()].join(''),/private-grant|private-token|mesh-proof|检查映射/)
  const other=setup()
  other.switchSystem()
  assert.equal(other.panel.controls(),'')
  const reload=setup()
  assert.match(reload.panel.controls(),/cliReceipt/)
  await reload.a.cliApply()
  await reload.a.cliReceipt()
  assert.deepEqual(reload.calls.map(([op])=>op),['receipt'])
  assert.equal(cache.size,0)
})

const codex = {...defaultCLI,builtin_codex:true,manifest:{...defaultCLI.manifest,id:defaultCLI.id,version:'1.0.0',
  permissions:['read.selectedInputs'],capabilities:['ask'],network:true}}
const available = {state:'available',id:codex.id,digest:codex.digest,fingerprint:'b'.repeat(64),message:'可连接'}
function project(handlers={}) {
  const h=setup({
    list:()=>({plugins:[]}),
    'codex-status':()=>available,
    'codex-connect':()=>({plugins:[codex]}),
    ...handlers
  })
  h.V.isExample=()=>false
  h.V.db=()=>({index:'example',systems:[['example','p','工作系统']],catalog:[['p','试验项目']]})
  return h
}

test('Codex 连接与外发分别确认，重入只提交一次检测指纹，不在项目保存登录态',async()=>{
  const h=project()
  h.a.connectCodex()
  await h.dialog.done
  assert.deepEqual(h.calls.map(([op])=>op),['list','codex-status'])
  assert.deepEqual(h.calls[1][1],{})
  for(const text of ['试验项目','工作系统','联网只读','默认 CLI','另行确认','codexConfirm'])
    assert.ok(h.dialog.html.includes(text))
  await Promise.all([h.click('#codexConfirm'),h.click('#codexConfirm')])
  assert.deepEqual(h.calls.slice(2),[['codex-connect',{confirmed:true,fingerprint:available.fingerprint}]])
  assert.ok(h.panel.online())
  assert.equal(h.saves.length,0)
  assert.equal(h.s.messages.length,0)
  h.panel.preview('配置缺了什么？')
  assert.match(h.dialog.html,/联网发送至 Codex/)
  assert.match(h.dialog.html,/对象信息仅在本机核对/)
  assert.equal(h.calls.length,3)
  await h.click('#cliConfirm')
  assert.deepEqual(h.calls.map(([op])=>op),['list','codex-status','codex-connect','flush','ask'])
  assert.ok(!JSON.stringify(h.s).includes(available.fingerprint))
})

test('Codex 未安装、未登录、手动配置、未知状态或缺少指纹时均无连接授权',async()=>{
  for(const state of ['missing','signed-out','configured','error','unexpected','available']) {
    const h=project({'codex-status':()=>({...available,state,message:'<debug>',fingerprint:undefined})})
    h.a.connectCodex()
    await h.dialog.done
    assert.match(h.dialog.html,/本机配置/)
    assert.doesNotMatch(h.dialog.html,/codexConfirm|<debug>/)
    assert.deepEqual(h.calls.map(([op])=>op),['list','codex-status'])
    assert.ok(!h.panel.online())
  }
})

test('Codex 复用已测默认，拒绝隐式替换其他默认和当前手动选择',async()=>{
  for(const id of [codex.id,'other']) {
    const h=project({list:()=>({plugins:[{...codex,id}]})})
    h.a.connectCodex()
    await h.dialog.done
    assert.deepEqual(h.calls.map(([op])=>op),['list'])
    assert.equal(!!h.panel.online(),id===codex.id)
    if(id!==codex.id) assert.match(h.dialog.html,/其他默认/)
  }
  const h=project()
  h.V.selectAssistantCLI({...codex,id:'manual',default:false})
  h.V.selectAssistantCLI(codex,true)
  h.a.connectCodex()
  assert.equal(h.calls.length,0)
  assert.match(h.notices.at(-1),/其他 CLI/)
})

test('关闭确认、切换系统、迟到的回执或插件版本错配均不改变服务',async()=>{
  for(const mode of ['close','switch','late','digest','untested']) {
    const p=Promise.withResolvers()
    const h=project({'codex-connect':()=>p.promise})
    h.a.connectCodex()
    await h.dialog.done
    if(mode==='close') h.V.close()
    if(mode==='switch') h.switchSystem()
    const sent=h.click('#codexConfirm')
    if(mode==='late') h.switchSystem()
    p.resolve({plugins:[{...codex,digest:mode==='digest'?'c'.repeat(64):codex.digest,tested:mode!=='untested'}]})
    await sent
    assert.ok(!h.panel.online())
    assert.equal(h.calls.length,['close','switch'].includes(mode)?2:3)
  }
})

test('自建项目无 CLI 不执行示例授权或回复，保留输入并可手动工作',async t=>{
  const h=project(),pane=element(),textarea=element()
  globalThis.document={getElementById:id=>({veagent:pane,vask:textarea})[id]}
  t.after(()=>{delete globalThis.document})
  window.VE=Object.assign(h.V,{ico:()=>'',sys:()=>'example',date:()=>'',typeIcon:{}})
  await import('../src/v1/agent.js?custom')
  h.V.agent()
  await tick()
  assert.match(pane.innerHTML,/CLI · 未连接/)
  assert.match(pane.innerHTML,/连接 Codex/)
  assert.doesNotMatch(pane.innerHTML,/离线规则演示|\[allow\]/)
  h.a.allow()
  assert.match(h.notices.at(-1),/内置示例/)
  textarea.value='把气缸体加强筋改为 5 mm'
  textarea.oninput({target:textarea})
  h.a.send()
  await h.dialog.done
  assert.match(h.dialog.title,/选择助手服务/)
  assert.doesNotMatch(h.dialog.html,/演示/)
  h.click('#cliOffline')
  assert.equal(h.s.chatDraft,textarea.value)
  assert.equal(h.s.messages.length,0)
  assert.ok(h.calls.every(([op])=>op==='list'))
  h.a.help()
  assert.match(h.dialog.html,/\[setup\]/)
})

test('重启后的内置 Codex 默认项从设置或助手入口只测试原版本，不重复安装或咨询',async t=>{
  globalThis.document={querySelector:()=>null}
  t.after(()=>{delete globalThis.document})
  for(const setupPage of [true,false]){
    let tested=false,opened=0
    const h=project({
      list:()=>({plugins:[{...codex,tested}]}),
      probe:data=>{
        assert.deepEqual(data,{id:codex.id,digest:codex.digest})
        tested=true
        return {logged_in:true,version:'1.0.0',capabilities:['ask']}
      }
    })
    h.V.refreshAgent=()=>opened++
    if(!setupPage){
      await h.panel.restoreDefault()
      assert.equal(h.panel.retestCodex(),codex.digest)
      assert.deepEqual(h.calls.map(([op])=>op),['list'])
      h.calls.length=0
    }
    h.a.connectCodex()
    await h.dialog.done
    assert.deepEqual(h.calls.map(([op])=>op),['list','probe','list'])
    assert.equal(opened,1)
    assert.ok(h.panel.online())
    assert.equal(h.s.messages.length,0)
    assert.equal(h.saves.length,0)
  }
})

test('重新测试时切换版本、停用、测试失效或改成手动 CLI 均不自动启用',async()=>{
  for(const mode of ['before','after','disabled','untested','manual','login','version']){
    let p={...codex,tested:false}
    const h=project({
      list:()=>({plugins:[p]}),
      probe:()=>{
        p={...p,tested:mode!=='untested',enabled:mode!=='disabled',builtin_codex:mode!=='manual'}
        if(mode==='after')p.digest='e'.repeat(64)
        return {logged_in:mode!=='login',version:mode==='version'?'2.0.0':'1.0.0',capabilities:['ask']}
      }
    })
    await h.panel.restoreDefault()
    if(mode==='before')p.digest='d'.repeat(64)
    h.a.connectCodex()
    await h.dialog.done
    assert.ok(!h.panel.online())
    assert.ok(h.calls.every(([op])=>op==='list'||op==='probe'))
    assert.equal(h.calls.filter(([op])=>op==='probe').length,mode==='before'?0:1)
  }
})
