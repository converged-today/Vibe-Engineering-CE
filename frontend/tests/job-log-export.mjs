// 第 05、09 章 AC-042。仅模拟归档读取，显式导出不产生写请求。
import assert from 'node:assert/strict'
import {test} from 'node:test'
import {logIdentity,mountJobLog} from '../src/v1/job-log.js'

const ticket={
  job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'archive.1',run_id:'run-'+'3'.repeat(32),
  input_sha256:'a'.repeat(64),log_sha256:'b'.repeat(64),status:'failed',finished_at:'2026-12-18T12:00:00Z',
}
const path='/model-jobs/'+ticket.job_id
const url=path+'/log/export/'+ticket.run_id+'/'+ticket.log_sha256
const rows=Array.from({length:52},(_,i)=>i===2?'':i===3?'〔已隐藏可能包含路径或凭据的行〕':'合成行 '+(i+1))
const exported={...logIdentity(ticket),source:'ccx.log',parser_version:1,total_lines:52,text:rows.join('\n')+'\n'}
const latest={...exported,page:2,pages:2,error_count:0,warning_count:0,first_error:null,
  lines:rows.slice(50).map((text,i)=>({text,line:51+i,offset:800+20*i,level:'info'}))}

function panel(t,enabled=true) {
  const calls=[],downloads=[],fields={},job=structuredClone(ticket),dialog={open:true}
  const view={session:{workspace:'test',hasJobLogs:true,hasJobLogExport:enabled},download:(...args)=>downloads.push(args)}
  const target={dataset:{id:job.job_id}}
  const pre={style:{},append(){},insertAdjacentHTML(_,html){assert.equal(html.includes('data-log-export>'),enabled)}}
  const log={isConnected:true,open:false,closest:()=>dialog,querySelector(selector){
    if(selector==='pre')return pre
    return fields[selector.slice(10,-1)]??={value:''}
  }}
  globalThis.document={createElement:()=>({style:{},dataset:{}})}
  t.after(()=>{delete globalThis.document})
  const state={response:exported,page:latest}
  async function request(...args) {
    calls.push(args)
    return args[0]===path+'/log/pages/latest'?state.page:state.response
  }
  mountJobLog({view,target,job,log,path,request})
  const toggle=open=>{log.open=open;return log.ontoggle()}
  return {calls,downloads,fields,job,view,log,target,dialog,state,toggle}
}

test('旧服务不显示导出入口，展开仅加载末页',async t=>{
  const {toggle,calls,downloads,fields}=panel(t,false)
  await toggle(true)
  assert.deepEqual(calls,[[path+'/log/pages/latest']])
  assert.equal(fields.export,undefined)
  assert.deepEqual(downloads,[])
})

test('实时片段不能作为终态归档展示或导出',async t=>{
  const {state,toggle,fields,calls,downloads}=panel(t)
  state.page={...latest,live:true}
  await toggle(true)
  assert.equal(fields.tools.hidden,true)
  await fields.export.onclick()
  assert.deepEqual(calls,[[path+'/log/pages/latest']])
  assert.deepEqual(downloads,[])
})

test('点击才按原运行和摘要请求全部页，筛选不缩减内容，重复点击不重发',async t=>{
  const {calls,downloads,fields,toggle,job}=panel(t)
  await toggle(true)
  fields.search.value='无匹配'
  fields.search.oninput()
  assert.equal(calls.length,1)
  const first=fields.export.onclick()
  assert.equal(fields.export.disabled,true)
  await fields.export.onclick()
  await first
  assert.deepEqual(calls,[[path+'/log/pages/latest'],[url]])
  assert.deepEqual(downloads,[[exported.text,'ccx-'+ticket.run_id+'.txt','text/plain;charset=utf-8']])
  assert.equal(fields.export.disabled,false)
  assert.deepEqual(job,ticket)
})

test('身份、解析版本、行分界和已展示内容均须匹配，拒绝控制字符与超长行',async t=>{
  const {state,downloads,fields,toggle}=panel(t)
  await toggle(true)
  for(const patch of [
    ...Object.keys(logIdentity(ticket)).map(k=>({[k]:'wrong'})),
    {source:'other'},{parser_version:2},{live:true},{total_lines:51},{text:42},
    {text:exported.text.slice(0,-1)},{text:exported.text+'\n'},{text:exported.text.slice(exported.text.indexOf('\n')+1)},
    {text:exported.text.replace('合成行 52','替换')},{text:'\x1b'+exported.text},{text:'x'.repeat(5000)+exported.text},
  ]) {
    state.response={...exported,...patch}
    await fields.export.onclick()
    assert.match(fields['export-note'].textContent,/无法导出/)
    assert.equal(fields.export.disabled,false)
    assert.deepEqual(downloads,[])
  }
})

test('关闭、切换工作区或票据、重新打开时拒绝迟到响应',async t=>{
  const {toggle,downloads,fields,job,view,log,target,dialog,state}=panel(t)
  await toggle(true)
  for(const [item,key,value] of [
    [dialog,'open',false],[log,'open',false],[log,'isConnected',false],[target.dataset,'id','other'],
    [view.session,'workspace','other'],[view.session,'hasJobLogExport',false],[view,'session',{...view.session}],
    [job,'run_id','run-'+'8'.repeat(32)],[job,'log_sha256','c'.repeat(64)],
  ]) {
    const old=item[key],pending=fields.export.onclick()
    item[key]=value
    await pending
    item[key]=old
    assert.deepEqual(downloads,[])
  }
  let release
  state.response=new Promise(resolve=>{release=resolve})
  const late=fields.export.onclick()
  await toggle(false)
  await toggle(true)
  release(exported)
  await late
  assert.deepEqual(downloads,[])
  assert.equal(fields.export.disabled,false)
})

test('按原行范围导出当前脱敏片段，拒绝错页、串段和中途切换',async t=>{
  const {state,fields,toggle,downloads,calls,view}=panel(t)
  const segment_info={number:2,first_line:501,last_line:502,offset:10000,end_offset:10040,
    sha256:'d'.repeat(64),previous_sha256:'e'.repeat(64)}
  const page={...latest,total_lines:502,page:11,pages:11,segment_info,lines:[
    {line:501,offset:10000,text:'〔已隐藏可能包含路径或凭据的行〕',level:'info'},
    {line:502,offset:10020,text:'final',level:'info'},
  ]}
  state.page=page
  await toggle(true)
  assert.equal(fields.part.hidden,false)
  for(const diff of [{page:10},{live:true},{lines:[{...page.lines[0],text:'unexpected'},page.lines[1]]},
    {segment_info:{...segment_info,previous_sha256:'1'.repeat(64)}}]){
    state.response={...page,...diff}
    await fields.part.onclick()
    assert.equal(downloads.length,0)
  }
  state.response=page
  await fields.part.onclick()
  assert.deepEqual(downloads,[['〔已隐藏可能包含路径或凭据的行〕\nfinal\n',
    'ccx-'+ticket.run_id+'-lines-501-502.txt','text/plain;charset=utf-8']])
  assert.ok(calls.slice(1).every(([url])=>url===path+'/log/pages/11'))
  const pending=fields.part.onclick()
  view.session.workspace='changed'
  await pending
  assert.equal(downloads.length,1)
})
