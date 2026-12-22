import {test} from 'node:test'
import assert from 'node:assert/strict'
import {observeJobs,jobInbox} from '../src/v1/job-inbox.js'

const run={job_id:'a',ticket_id:'b',request_id:'c',input_sha256:'d',model_id:'e',run_id:'r',name:'private',status:'running'}
const failed={...run,status:'failed'}

test('历史、串票和重复上报不触发新提醒，断线后核对原运行',()=>{
  const observe=observeJobs()
  assert.deepEqual(observe([failed]),[])
  assert.deepEqual(observe([run]),[])
  assert.deepEqual(observe([failed]),[])
  const next={...run,job_id:'next'}
  assert.deepEqual(observe([next]),[])
  assert.deepEqual(observe([]),[])
  for(const k of ['job_id','ticket_id','request_id','input_sha256','model_id'])
    assert.deepEqual(observe([{...next,[k]:'other',status:'failed'}]),[])
  const end={...next,status:'completed'}
  assert.deepEqual(observe([end]),[end])
  assert.deepEqual(observe([end]),[])
  assert.deepEqual(observe([run,{...failed,run_id:'new'}]),[])
})

test('只有后台且授权并显式开启时才推送，静音保留记录',()=>{
  const messages=[],toasts=[],opened=[]
  let prefs={}
  globalThis.localStorage={getItem:()=>JSON.stringify(prefs)}
  globalThis.document={hidden:true,querySelector:()=>null}
  globalThis.window={focus(){},Notification:class{
    static permission='granted'
    constructor(title,{body}){this.body=body;messages.push(this)}
    close(){}
  }}
  try{
    function check(){
      const view={session:{workspace:'w'},toast:x=>toasts.push(x)}
      const inbox=jobInbox(view,()=>[failed],j=>j.status,j=>opened.push(j))
      inbox.update([run])
      inbox.update([failed])
      inbox.update([failed])
    }
    check()
    prefs={system:true,mute:true}
    check()
    prefs.mute=false
    window.Notification.permission='denied'
    check()
    window.Notification.permission='granted'
    document.hidden=false
    check()
    assert.equal(toasts.length,1)
    assert.equal(messages.length,0)
    document.hidden=true
    check()
    assert.equal(messages.length,1)
    assert.equal(messages[0].body,'本机作业 · failed')
    messages[0].onclick()
    assert.deepEqual(opened,[failed])
  }finally{
    for(const k of ['window','document','localStorage'])delete globalThis[k]
  }
})
