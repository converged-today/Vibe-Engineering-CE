// 第 05、09 章 AC-042。合成实时页，无求解进程和网络请求。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readCapabilities} from '../src/v1/capabilities.js'
import {checkedLivePage,liveLogIdentity,mountLiveLog} from '../src/v1/job-live-log.js'

const run={job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'live.1',
  run_id:'run-'+'3'.repeat(32),input_sha256:'a'.repeat(64)}
const time='2026-12-18T12:00:00Z'
const job={...run,can_read_live_log:true,status:'running',started_at:time}
const empty='e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
const message='*ERROR <img src=x onerror=alert(1)>'
function sample(total,wanted='latest') {
  const pages=Math.ceil(total/50),page=wanted==='latest'?pages:wanted
  const lines=Array.from({length:page?Math.min(50,total-(page-1)*50):0},(_,i)=>{
    const line=(page-1)*50+i+1,offset=50*(line-1)
    if(line===4||line===501)return {line,offset,level:'error',text:message}
    return {line,offset,level:line===2?'warning':'info',text:'line '+line}
  })
  const count=total<4?0:total<501?1:2
  const first_error=count?{line:4,offset:150,text:message,page:1,count}:null
  const last_line=count===1?4:501
  const error_notices=count?[{...first_error,last_line,last_offset:(last_line-1)*50}]:[]
  return {...run,live:true,observed_at:time,source:'ccx.log',parser_version:1,stage:'solve',segment:Math.max(1,Math.ceil(page/10)),
    page,pages,total_lines:total,lines,warning_count:total<2?0:1,error_count:count,first_error,error_notices,unlisted_errors:0,
    window_seconds:60,recent_errors:error_notices.map(n=>({...n,first_seen_at:time,last_seen_at:time})),
    log_sha256:total?total.toString(16).padStart(64,'0'):empty}
}

test('日志开关独立于停止权限，运行中可读取报告或已申请停止的作业，只信完整原票据',async()=>{
  const flags=await readCapabilities(new Headers({'X-VE-Job-Live-Logs':'1','X-VE-Job-Log-Export':'1'}),'workspace')
  assert.ok(flags.hasJobLiveLogs&&flags.hasJobLogExport&&!flags.hasJobStop)
  assert.deepEqual(liveLogIdentity({...job,stop_requested_at:time,can_stop:false}),run)
  assert.deepEqual(liveLogIdentity({...job,report_plan_sha256:'b'.repeat(64)}),run)
  for(const patch of [{summary:true},{status:'queued'},{status:'unknown'},{status:'completed'},{status:'failed'},
    {status:'canceled'},{finished_at:time},{exit_code:0},{can_read_live_log:1},{can_read_live_log:false},
    {run_id:null},{job_id:'../job'},{ticket_id:''},{request_id:''},{input_sha256:'abc'}])
    assert.equal(liveLogIdentity({...job,...patch}),null)
})

test('首次空前缀、重复读取、跨 500 行轮换与按原行查看早期片段',()=>{
  const zero=checkedLivePage(run,sample(0),'latest')
  const first=checkedLivePage(run,sample(500),'latest',zero)
  assert.equal(first.segment,1)
  const next=checkedLivePage(run,sample(501),'latest',first)
  assert.equal(next.segment,2)
  assert.equal(next.lines[0].line,501)
  assert.equal(next.error_notices[0].count,2)
  const old=checkedLivePage(run,sample(501,1),1,next)
  assert.equal(old.segment,1)
  assert.equal(old.lines[3].text,message)
  assert.deepEqual(checkedLivePage(run,sample(501),'latest',old),next)
  const {window_seconds,recent_errors,...legacy}=old
  assert.deepEqual(checkedLivePage(run,legacy,1,old),legacy)
})

test('拒绝错配的运行、页号、阶段、采集时间、空页元数据和不完整提醒',()=>{
  for(const key of Object.keys(run))assert.throws(()=>checkedLivePage(run,{...sample(1),[key]:'other'},'latest'))
  for(const patch of [{page:1},{segment:2},{lines:[{}]},{error_count:1},{error_notices:[{}]},{log_sha256:'b'.repeat(64)}])
    assert.throws(()=>checkedLivePage(run,{...sample(0),...patch},'latest'))
  for(const change of [
    p=>p.stage='queued',p=>p.observed_at='1',p=>p.parser_version=2,p=>p.source='other',p=>p.live=false,
    p=>p.log_sha256='broken',p=>p.segment=1,p=>p.lines[0].line=1,p=>p.lines[0].level='info',
    p=>p.first_error.page=2,p=>p.error_notices[0].last_offset++,p=>p.unlisted_errors++,
    p=>p.window_seconds=1,p=>p.recent_errors[0].first_seen_at='2026-12-18T11:58:00Z',
    p=>p.recent_errors[0].last_seen_at='2026-12-18T12:01:00Z',p=>p.recent_errors[0].last_offset++,
    p=>p.recent_errors[0].count=3,p=>p.recent_errors.push(p.recent_errors[0]),
  ]){
    const value=sample(501)
    change(value)
    assert.throws(()=>checkedLivePage(run,value,'latest'),String(change))
  }
})

test('同一运行只能追加。拒绝行数回退、摘要替换、可见行篡改、累计重置，时间窗可过期',()=>{
  const prior=sample(504)
  for(const patch of [sample(500),{observed_at:'2026-12-18T11:59:59Z'},{log_sha256:'e'.repeat(64)},
    {...sample(505),log_sha256:prior.log_sha256},{...sample(505),warning_count:0}]){
    assert.throws(()=>checkedLivePage(run,{...prior,...patch},'latest',prior))
  }
  const changed=sample(505)
  changed.lines[1].text='different'
  assert.throws(()=>checkedLivePage(run,changed,'latest',prior))
  const older=sample(505,1)
  older.lines[0].text='other'
  assert.throws(()=>checkedLivePage(run,older,1,prior,sample(500,1)))
  const expired={...prior,observed_at:'2026-12-18T12:03:00Z',recent_errors:[]}
  assert.deepEqual(checkedLivePage(run,expired,'latest',prior),expired)
})

function panel(t) {
  function element() {
    return {style:{},dataset:{},value:'',content:'',children:[],
      set textContent(value){this.content=value;this.replaceChildren()},
      get textContent(){return this.content+this.children.map(item=>item.textContent??item).join('')},
      append(item){this.children.push(item)},replaceChildren(){this.children=[]},scrollIntoView(){}}
  }
  globalThis.document={createElement:element}
  t.after(()=>{delete globalThis.document})
  const calls=[],fields={},state={total:500},text=element()
  const view={session:{workspace:'w',hasJobLiveLogs:true},s:{chatDraft:'待发送'}}
  const target={dataset:{id:run.job_id}},path='/jobs/'+run.job_id
  const log={isConnected:true,open:false,insertAdjacentHTML(_,html){assert.ok(!html.includes(message))},
    querySelector:key=>key==='pre'?text:fields[key.slice(10,-1)]??=element()}
  const request=async(...args)=>{
    calls.push(args)
    const page=args[0].split('/').at(-1)
    return state.respond?state.respond():sample(state.total,page==='latest'?page:Number(page))
  }
  const {poll,suspend}=mountLiveLog({view,target,log,path,identity:run,request})
  fields.window.value='recent'
  const toggle=open=>{log.open=open;return log.ontoggle()}
  return {view,target,log,fields,state,calls,text,poll,suspend,toggle,path}
}

test('展开才拉取，暂停滚动仍采集，切换范围只保留一个提醒，查找和筛选不重发',async t=>{
  const {view,fields,state,calls,text,poll,toggle,path}=panel(t)
  await poll()
  assert.deepEqual(calls,[])
  await toggle(true)
  assert.match(text.textContent,/line 500/)
  fields.pause.onclick()
  fields.search.value='line 500'
  fields.search.oninput()
  fields.level.value='info'
  fields.level.onchange()
  assert.equal(calls.length,1)
  state.total=502
  await poll()
  await poll()
  assert.match(fields.state.textContent,/新增 2 行/)
  assert.match(text.textContent,/line 500/)
  assert.equal(fields.notices.children.length,1)
  fields.window.value='all'
  fields.window.onchange()
  assert.equal(fields.notices.children.length,1)
  const [notice]=fields.notices.children
  assert.match(notice.textContent,/2 次/)
  await notice.children[1].onclick()
  assert.equal(fields.search.value,'')
  assert.equal(fields.level.value,'')
  assert.ok(text.textContent.includes(message))
  assert.equal(text.children[3].dataset.logHit,'')
  await fields.next.onclick()
  await poll()
  assert.match(text.textContent,/line 51/)
  await fields.prev.onclick()
  await notice.children[2].onclick()
  assert.equal(text.children[0].dataset.logHit,'')
  await fields.pause.onclick()
  state.total=503
  await poll()
  assert.match(text.textContent,/line 503/)
  await toggle(false)
  const count=calls.length
  await poll()
  assert.equal(calls.length,count)
  assert.ok(calls.every(args=>args.length===1&&args[0].startsWith(path+'/log/live/'+run.run_id+'/')))
  assert.equal(view.s.chatDraft,'待发送')
})

test('请求未结束不堆积轮询。折叠重开、断线及切换运行后丢弃迟到回执',async t=>{
  const {view,target,fields,state,calls,text,poll,suspend,toggle}=panel(t)
  let release
  state.respond=()=>new Promise(resolve=>{release=resolve})
  const waiting=toggle(true)
  await poll()
  assert.equal(calls.length,1)
  toggle(false)
  state.respond=null
  await toggle(true)
  release(sample(700))
  await waiting
  assert.match(text.textContent,/line 500/)
  assert.doesNotMatch(text.textContent,/line 700/)
  suspend()
  assert.equal(fields.tools.hidden,true)
  state.total=501
  await poll()
  assert.equal(fields.tools.hidden,false)
  assert.equal(fields.notices.children.length,1)
  for(const [object,key,value] of [[view.session,'workspace','changed'],[target.dataset,'id','other']]){
    const old=object[key]
    state.total=502
    const pending=poll()
    object[key]=value
    await pending
    assert.doesNotMatch(text.textContent,/line 502/)
    object[key]=old
  }
})

test('跨段须衔接已封存摘要和偏移，片段内完整行与原边界一致',()=>{
  const first=sample(500),next=sample(501)
  first.segment_info={number:1,first_line:1,last_line:500,offset:0,end_offset:25000,
    sha256:first.log_sha256,previous_sha256:null}
  next.segment_info={number:2,first_line:501,last_line:501,offset:25000,end_offset:25050,
    sha256:'a'.repeat(64),previous_sha256:first.log_sha256}
  checkedLivePage(run,first,'latest')
  checkedLivePage(run,next,'latest',first)
  for(const bad of [{number:3},{offset:24999},{last_line:502},{end_offset:25000},
    {previous_sha256:'a'.repeat(64)},{sha256:'x'}]){
    assert.throws(()=>checkedLivePage(run,{...next,segment_info:{...next.segment_info,...bad}},'latest',first))
  }
  const altered={...next,segment_info:{...next.segment_info,sha256:'b'.repeat(64)}}
  assert.throws(()=>checkedLivePage(run,altered,'latest',next))
  assert.throws(()=>checkedLivePage(run,sample(501),'latest',first))
})

test('断线期间跨过整段，按第一个未读行续读，不跳行、不重复展示旧页',async t=>{
  const {toggle,suspend,poll,fields,state,text}=panel(t)
  state.total=498
  await toggle(true)
  suspend()
  state.total=1003
  await poll()
  assert.equal(fields.resume.hidden,false)
  assert.match(fields.resume.textContent,/499/)
  assert.match(text.textContent,/line 498/)
  const received=[]
  for(let i=0;i<12;i++){
    await fields.resume.onclick()
    received.push(...text.children.map(e=>e.dataset.logLine))
    await poll()
  }
  assert.deepEqual(received,Array.from({length:505},(_,i)=>499+i))
  assert.equal(fields.resume.hidden,true)
  assert.equal(fields.notices.children.length,1)
  assert.match(fields.notices.textContent,/2 次/)
})
