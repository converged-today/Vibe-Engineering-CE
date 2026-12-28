import {test} from 'node:test'
import assert from 'node:assert/strict'
import {addReviewDraft,scheduleReviews} from '../src/v1/script-reviews.js'

test('保存后合并检查，只处理可见的当前自建系统，切换或离开后丢弃旧请求',async t=>{
  const timers=t.mock.timers
  timers.enable({apis:['setInterval','setTimeout']})
  const page=new EventTarget()
  globalThis.window=page
  globalThis.document=Object.assign(new EventTarget(),{hidden:false,querySelector:()=>null})
  t.after(()=>{delete globalThis.window;delete globalThis.document})
  const calls=[]
  let scope='a',builtin=true
  const V={
    session:{projectId:'saved'},
    assist:{available:()=>true,scope:()=>scope,request:async op=>{calls.push([scope,op]);return {pending:0}}},
    isExample:()=>builtin,
  }
  const advance=async ms=>{timers.tick(ms);await new Promise(resolve=>setImmediate(resolve))}
  scheduleReviews(V)
  await advance(1300)
  builtin=false
  document.hidden=true
  await advance(60000)
  assert.equal(calls.length,0)
  document.hidden=false
  V.afterScriptSave()
  V.afterScriptSave()
  await advance(1300)
  assert.deepEqual(calls,[['a','rsi_tick']])
  let done
  V.session.pendingSave=new Promise(resolve=>{done=resolve})
  V.afterScriptSave()
  await advance(1300)
  scope='b'
  done()
  await advance(50)
  assert.equal(calls.length,1)
  await advance(60000)
  assert.deepEqual(calls[1],['b','rsi_tick'])
  page.dispatchEvent(new Event('pagehide'))
  await advance(60000)
  assert.equal(calls.length,2)
  assert.equal(V.afterScriptSave,undefined)
})

test('复盘和已确认的工程记忆只带入草稿，保留原问题，超长时明确提示',t=>{
  const input={value:'已有提问',focus(){}}
  globalThis.document={getElementById:id=>id==='vask'&&input}
  t.after(()=>{delete globalThis.document})
  let notice
  const V={s:{},close(){},toast:text=>{notice=text}}
  addReviewDraft(V,'复盘 #1','脚本已换版')
  assert.match(input.value,/^已有提问/)
  assert.match(input.value,/脚本已换版/)
  assert.equal(input.value,V.s.chatDraft)
  addReviewDraft(V,'工程记忆','复核'.repeat(2000))
  assert.equal(input.value.length,1600)
  assert.match(notice,/已截取/)
  assert.match(notice,/尚未发送/)
})
