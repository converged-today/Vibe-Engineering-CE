import test from 'node:test'
import assert from 'node:assert/strict'
import {restartDrill,restartLimit,verifyDrill} from '../src/v1/restart-drill.js'

const project=crypto.randomUUID(),adapter='drill.verlet/1'
const input={mass_kg:1,stiffness_n_m:100,x0_m:0.01,v0_m_s:0,dt_s:0.001,steps:500}
function at(step){
  let x=.01,v=0
  for(let i=0;i<step;i++){
    v-=.05*x
    x+=.001*v
    v-=.05*x
  }
  return {step,x_m:x,v_m_s:v}
}
const initial={project_id:project,created_at:new Date().toISOString(),runtime_sha256:'a'.repeat(64),
  input_sha256:'6d7e38aa36f1131dcceb2231f4f6731a723ad4051b68b00b5efa7100beba6fc3',adapter}
const ask=()=>({confirmed:true,request_id:crypto.randomUUID()})
const original={...initial,attempt_id:crypto.randomUUID(),command:ask(),status:'interrupted',
  checkpoints:[{...at(100),checkpoint_sha256:'b'.repeat(64)},{...at(250),checkpoint_sha256:'c'.repeat(64)}]}
const parent={attempt_id:original.attempt_id,step:250,checkpoint_sha256:original.checkpoints[1].checkpoint_sha256,
  input_sha256:initial.input_sha256}
const make=command=>({...initial,attempt_id:crypto.randomUUID(),command,status:'completed',result:at(500)})
const data=(continuations=[])=>({project_id:project,adapter,input,items:[{original,continuations}]})

test('断点演练只认同工程同环境的完整原尝试和派生链',()=>{
  const cmd={...ask(),...parent},response=data([make(cmd)])
  assert.deepEqual(verifyDrill(response,project,cmd),response.items)
  assert.throws(()=>verifyDrill(response,'other'))
  assert.throws(()=>verifyDrill(response,project,{...cmd,step:100}))
  for(const mutate of [
    a=>a.original.status='unknown',a=>a.original.input_sha256='1'.repeat(64),
    a=>a.original.checkpoints[0].x_m*=2,a=>a.continuations[0].runtime_sha256='3'.repeat(64),
    a=>a.continuations[0].command.attempt_id=crypto.randomUUID(),
    a=>a.continuations[0].attempt_id=original.attempt_id,
    a=>a.continuations[0].command.checkpoint_sha256=original.checkpoints[0].checkpoint_sha256,
    a=>a.continuations.push(make({...cmd,...ask()})),a=>a.continuations[0].result.step=499,
  ]){
    const changed=structuredClone(response)
    mutate(changed.items[0])
    assert.throws(()=>verifyDrill(changed,project),String(mutate))
  }
})

function fixture(t){
  const calls=[],panel={isConnected:true},alert={}
  let ready,fetcher=()=>data()
  const view={actions:{},s:{},session:{workspace:'lab',projectId:project,hasRestartDrill:true},esc:String,
    button:id=>id,modal(title,html,setup){
      assert.match(html,/不调用 CalculiX/)
      ready=setup({querySelector:k=>k==='[data-restart-drill]'?panel:alert})
    }}
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    assert.equal(options.headers['X-VE-Workspace'],'lab')
    assert.equal(options.headers['X-VE-Project-Id'],project)
    assert.ok(url.startsWith('/api/personal/restart-drill/'))
    const cmd=JSON.parse(options.body)
    calls.push([url.split('/').pop(),cmd])
    const result=await fetcher(cmd)
    return Response.json(result,{headers:{'X-VE-Workspace':'lab'}})
  })
  const {launch}=restartDrill(view)
  const click=drill=>panel.onclick({target:{closest:()=>({dataset:{drill}})}})
  return {view,panel,calls,click,launch,alert,fetch:fn=>{fetcher=fn},open:()=>{view.actions.restartDrill();return ready}}
}

test('只读打开、选点返回、人工再次确认，丢回执按原号重送，不创建实算票据',async t=>{
  const f=fixture(t)
  assert.equal(f.launch(),'restartDrill')
  await f.open()
  const target=original.attempt_id+'-250'
  assert.match(f.panel.innerHTML,/选择检查点/)
  await f.click(target)
  assert.match(f.panel.innerHTML,/第 250 步派生/)
  await f.click('back')
  await f.click(target)
  assert.deepEqual(f.calls,[['history',{}],['history',{}]])
  f.fetch(()=>{throw Error('连接断开')})
  await f.click('confirm')
  assert.match(f.alert.textContent,/断开/)
  f.fetch(cmd=>data([make(cmd)]))
  await Promise.all([f.click('confirm'),f.click('confirm')])
  assert.equal(f.calls.length,4)
  const cmd=f.calls.at(-1)[1]
  assert.deepEqual(f.calls[2],['resume',{...parent,request_id:cmd.request_id,confirmed:true}])
  assert.deepEqual(f.calls[2],f.calls[3])
  assert.match(f.panel.innerHTML,/已续算至第 500 步/)
})

test('新建演练需确认，切换工程丢弃迟到响应，旧服务与真实未知票据无续算入口',async t=>{
  const f=fixture(t)
  f.view.session.hasRestartDrill=false
  await f.open()
  assert.equal(f.launch(),'')
  assert.equal(f.calls.length,0)
  f.view.session.hasRestartDrill=true
  await f.open()
  await f.click('start')
  assert.equal(f.calls.length,1)
  f.fetch(cmd=>{
    f.view.session.projectId='new'
    const result=structuredClone(data())
    result.items[0].original.command=cmd
    return result
  })
  await f.click('confirm')
  assert.equal(f.calls[1][0],'begin')
  assert.match(f.panel.innerHTML,/确认开始演练/)
  assert.equal(restartLimit({status:'completed'}),'')
  assert.match(restartLimit({status:'unknown'}),/不能用于续算/)
  assert.match(restartLimit({status:'interrupted'}),/没有已核验/)
})
