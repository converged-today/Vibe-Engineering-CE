// 第 05、09 章 AC-042。只使用合成归档与模拟的监控面板。
import assert from 'node:assert/strict'
import {test} from 'node:test'
import {checkedLogPage,logIdentity,mountJobLog} from '../src/v1/job-log.js'
import {readCapabilities} from '../src/v1/capabilities.js'

const ticket={
  job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'log.1',run_id:'run-'+'3'.repeat(32),
  input_sha256:'a'.repeat(64),outputs_sha256:{'ccx.log':'b'.repeat(64)},status:'failed',finished_at:'2026-12-18T12:00:00Z',
}
const identity=logIdentity(ticket)
const source='/model-jobs/'+ticket.job_id
const error='*ERROR <img src=x onerror=alert(1)>'
function page(number=2) {
  const lines=Array.from({length:52},(_,i)=>({line:i+1,offset:i*40,
    ...i===0?{level:'warning',text:'cutback'}:i<=20?{level:'error',text:error}:{level:'info',text:'row '+(i+1)},
  }))
  return {...identity,source:'ccx.log',parser_version:1,page:number,pages:2,total_lines:52,
    lines:lines.slice(50*(number-1),50*number),error_count:20,warning_count:1,
    first_error:{line:2,offset:40,page:1,text:error,count:20}}
}

test('归档日志能力默认关闭，由清单或旧响应头显式开启',async t=>{
  assert.equal((await readCapabilities(new Headers(),'w')).hasJobLogs,false)
  assert.equal((await readCapabilities(new Headers({'X-VE-job-logs':'1'}),'w')).hasJobLogs,true)
  t.mock.method(globalThis,'fetch',async()=>Response.json({schema_version:1,deck:null,replay_sources:[],
    features:{'job-logs':{available:true}}},{headers:{'X-VE-Workspace':'w'}}))
  assert.equal((await readCapabilities(new Headers({'X-VE-Capabilities':'1'}),'w')).hasJobLogs,true)
})

test('只有终态、已结束且带运行身份和日志摘要的完整票据可读取',()=>{
  for(const status of ['completed','failed','incomplete'])assert.deepEqual(logIdentity({...ticket,status}),identity)
  assert.deepEqual(logIdentity({...ticket,outputs_sha256:{},log_sha256:identity.log_sha256}),identity)
  for(const patch of [{status:'queued'},{status:'running'},{status:'interrupted'},{status:'unknown'},{status:'canceled'},
    {summary:true},{job_id:'job-?'},{ticket_id:''},{request_id:null},{run_id:null},{finished_at:''},{finished_at:null},
    {outputs_sha256:{}},{outputs_sha256:{'ccx.log':'broken'}},{log_sha256:'c'.repeat(64)},{input_sha256:'abcd'}])
    assert.equal(logIdentity({...ticket,...patch}),null,JSON.stringify(patch))
})

test('页回执须对应原票据、请求、运行、输入、文件、解析器和请求页码',()=>{
  const latest=checkedLogPage(identity,page(),'latest')
  assert.equal(latest.lines[0].line,51)
  assert.equal(checkedLogPage(identity,page(1),1,latest).first_error.count,20)
  for(const key of Object.keys(identity))assert.throws(()=>checkedLogPage(identity,{...page(),[key]:'other'},'latest'))
  for(const patch of [{source:'other'},{parser_version:2},{page:0},{page:-1},{page:1},{pages:3},{page:'2'},
    {total_lines:50},{total_lines:0},{total_lines:52.5},{lines:null},{lines:page().lines.slice(1)},
    {error_count:0},{warning_count:33},{error_count:-1},{warning_count:1.5},{first_error:null}])
    assert.throws(()=>checkedLogPage(identity,{...page(),...patch},'latest'),JSON.stringify(patch))
  assert.throws(()=>checkedLogPage(identity,page(),1))
  assert.throws(()=>checkedLogPage(identity,page(1),'latest'))
  assert.throws(()=>checkedLogPage(identity,{...page(),warning_count:2},2,latest))
})

test('行序、字节偏移、错误统计和原文定位不一致时拒绝显示，重试回退不能变更终态',()=>{
  for(const change of [
    p=>p.lines.reverse(),p=>p.lines[3].line=3,p=>p.lines[0].offset=1,p=>p.lines[2].offset=40,
    p=>p.lines[1].offset=-1,p=>p.lines[2].level='debug',p=>p.lines[2].text=123,p=>p.lines[0].level='error',
    p=>p.lines[1].level='info',p=>p.lines[2].level=['error'],p=>p.first_error.offset++,p=>p.first_error.page=2,p=>p.first_error.line=100,
    p=>p.first_error.text='替换原文',p=>p.first_error.count=21,p=>p.first_error.count=0,
  ]){
    const value=page(1)
    change(value)
    assert.throws(()=>checkedLogPage(identity,value,1),String(change))
  }
  const completed={...ticket,status:'completed'}
  const result=checkedLogPage(logIdentity(completed),{...page(),page:1,pages:1,total_lines:2,error_count:0,first_error:null,
    lines:[{line:1,offset:0,level:'warning',text:'cutback'},{line:2,offset:8,level:'info',text:'Job finished'}]},'latest')
  assert.equal(result.first_error,null)
  assert.equal(completed.status,'completed')
})

test('错误提醒保持原运行的分组和位置，拒绝错行、重复、计数不符和跨页变更',()=>{
  const p=page(1)
  p.error_notices=[{...p.first_error,last_line:21,last_offset:800}]
  p.unlisted_errors=0
  checkedLogPage(identity,p,1)
  for(const change of [
    v=>v.error_notices.push(v.error_notices[0]),v=>v.error_notices[0].last_offset++,
    v=>v.error_notices[0].last_line=22,v=>v.error_notices[0].count=1,
    v=>v.error_notices[0].text='替换',v=>v.unlisted_errors=2,v=>v.error_notices=null,
  ]){
    const copy=structuredClone(p)
    change(copy)
    assert.throws(()=>checkedLogPage(identity,copy,1))
  }
  assert.throws(()=>checkedLogPage(identity,page(),2,p))
})

function panel(t,respond) {
  const calls=[],fields={},job=structuredClone(ticket)
  const view={session:{workspace:'test',hasJobLogs:true},s:{chatDraft:'未发送'}}
  const target={dataset:{id:job.job_id}}
  const pre={style:{},text:'',get textContent(){return this.text},set textContent(value){this.text=value},
    append(span){this.text+=span.textContent},insertAdjacentHTML(_,html){assert.ok(!html.includes(error))}}
  const log={isConnected:true,open:false,querySelector(selector){
    if(selector==='pre')return pre
    return fields[selector.slice(10,-1)]??={value:''}
  }}
  globalThis.document={createElement:()=>({style:{},dataset:{},scrollIntoView(){}})}
  t.after(()=>{delete globalThis.document})
  const request=async(...args)=>{
    calls.push(args)
    return respond?respond(calls.length):page(args[0].endsWith('/1')?1:2)
  }
  mountJobLog({view,target,job,log,path:source,request})
  const toggle=open=>{log.open=open;return log.ontoggle()}
  return {calls,fields,pre,view,job,log,target,toggle}
}

test('展开才读取末页。筛选和查找不发请求，首错跳转重置条件，日志仅按文本显示',async t=>{
  const {calls,fields,pre,view,job,toggle}=panel(t)
  assert.deepEqual(calls,[])
  await toggle(true)
  assert.match(pre.textContent,/row 52/)
  fields.search.value='row 51'
  fields.search.oninput()
  assert.doesNotMatch(pre.textContent,/row 52/)
  fields.level.value='warning'
  fields.level.onchange()
  assert.match(pre.textContent,/没有匹配行/)
  assert.equal(calls.length,1)
  await fields.first.onclick()
  assert.equal(fields.search.value,'')
  assert.equal(fields.level.value,'')
  assert.equal(pre.textContent.split(error).length-1,20)
  await fields.first.onclick()
  await fields.next.onclick()
  await fields.prev.onclick()
  await fields.latest.onclick()
  assert.deepEqual(calls,['latest',1,2,1,'latest'].map(page=>[source+'/log/pages/'+page]))
  assert.equal(view.s.chatDraft,'未发送')
  assert.deepEqual(job,ticket)
})

test('关闭、切换作业或工作区、身份变化、换页后迟到的响应不得覆盖当前显示',async t=>{
  let release
  const delayed=new Promise(resolve=>{release=resolve})
  const {pre,toggle,job,view,log,target}=panel(t,n=>n===1?delayed:page())
  const late=toggle(true)
  toggle(false)
  await toggle(true)
  const expected=pre.textContent
  release({...page(),lines:page().lines.map(row=>({...row,text:'过期'}))})
  await late
  assert.equal(pre.textContent,expected)
  for(const [item,key,val] of [[log,'open',false],[log,'isConnected',false],[target.dataset,'id','other'],
    [job,'run_id','run-'+'8'.repeat(32)],[view.session,'workspace','other'],[view,'session',{...view.session}]]){
    const old=item[key],pending=toggle(true)
    item[key]=val
    await pending
    assert.doesNotMatch(pre.textContent,/row 52/)
    item[key]=old
  }
})

test('翻页后若归档统计或身份变动，隐藏原文，拒绝使用旧日志入口',async t=>{
  const {pre,fields,calls,toggle}=panel(t,n=>n===1?page():{...page(1),log_sha256:'c'.repeat(64)})
  await toggle(true)
  await fields.prev.onclick()
  assert.match(pre.textContent,/无法读取归档日志/)
  assert.doesNotMatch(pre.textContent,/row 52|ERROR/)
  assert.equal(fields.tools.hidden,true)
  assert.equal(calls.length,2)
})
