// 第 07 章。只桩接本机接口，真实确认与票据逻辑均来自 tickets.js。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {setImmediate} from 'node:timers/promises'
import {connectTickets} from '../src/v1/tickets.js'

const digest='a'.repeat(64),model={model_id:'model-'+'a'.repeat(32),name:'静力',analysis:'static',
  normalized_sha256:digest,input_sha256:digest}
const mesh={mesh_id:digest,candidate_sha256:digest,input_sha256:digest}
const contact={...mesh,model_id:'contact-'+digest,guide_x_faces:[1],guide_y_faces:[2]}
const friction={...mesh,model_id:'friction-'+digest,settings:{confirmed:true,mu:0.1}}
const queued={ticket_id:'ticket-'+'b'.repeat(32),job_id:'job-'+'c'.repeat(32),request_id:'req',
  status:'queued',run_id:null,input_sha256:digest,submitted_at:'2026-01-01T00:00:00Z'}
const routes=[
  ['/jobs',tickets=>tickets.confirm()],
  ['/models/'+model.model_id+'/jobs',tickets=>tickets.confirmModel(model)],
  ['/models/'+model.model_id+'/jobs',(tickets,link)=>tickets.confirmModel({...model,analysis:'frequency'},()=>{},link)],
  ['/contact/models/'+contact.model_id+'/jobs',(tickets,link)=>tickets.confirmContact(contact,()=>{},link)],
  ['/friction/models/'+friction.model_id+'/jobs',(tickets,link)=>tickets.confirmMechanics('friction',friction,()=>{},link)],
]

async function fixture(t){
  const calls=[],messages=[],dialogs=[]
  const input={dataset:{target:'displacement'}}
  const storage=Object.getOwnPropertyDescriptor(globalThis,'sessionStorage'),values=new Map()
  Object.defineProperty(globalThis,'sessionStorage',{configurable:true,value:{
    getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k),
  }})
  t.after(()=>{
    if(storage)Object.defineProperty(globalThis,'sessionStorage',storage)
    else delete globalThis.sessionStorage
  })
  globalThis.window={addEventListener(){}}
  globalThis.document={getElementById:()=>null,querySelector:()=>null,
    createElement:()=>({isConnected:true,querySelectorAll:()=>[input],querySelector:()=>({})})}
  t.after(()=>{delete globalThis.window;delete globalThis.document})
  t.mock.method(globalThis,'setTimeout',()=>0)
  const api={jobs:[]}
  t.mock.method(globalThis,'fetch',async(url,{method='GET',body,headers})=>{
    const path=url.slice('/api/personal'.length)
    const data=JSON.parse(body||'{}')
    calls.push({path,method,headers})
    const reply=method==='GET'?path.endsWith('/'+queued.job_id)?queued:{jobs:path==='/job-summaries'?api.jobs:[]}:
      path.endsWith('/cancel')?{...queued,status:'canceled'}:
      path.endsWith('/report-plan')?{...data,model_id:model.model_id,plan_sha256:digest}:
      await api.submit(data,path)
    return Response.json(reply,{headers:{'X-VE-Workspace':'test'}})
  })
  api.submit=async (data,path)=>({...queued,...(path==='/jobs'?{}:path.startsWith('/contact/')?contact:
    path.startsWith('/friction/')?{...friction,model:friction,kind:'friction'}:model),request_id:data.request_id,
    job_id:'job-'+'d'.repeat(32),ticket_id:'ticket-'+'f'.repeat(32),
    report_plan_sha256:data.plan_sha256,report_targets:data.targets})
  const view={actions:{},s:{nodes:[]},sys:()=>view.system,system:'支架 A',
    session:{workspace:'test',deck:digest,hasDeckSummaries:true,hasModels:true,hasModelSummaries:true,
      hasScheduler:true,hasJobCancel:true,hasContact:true,hasMechanics:true,hasJobSummaries:true,projectId:'project'},
    jobRender(){},toast:m=>messages.push(m),esc:String,button:(action,label,i,c,attrs)=>action+' '+attrs+'\n',
    modal:(_,html,render)=>{
      const go={closest:()=>({before(){}})},alert={}
      const body={isConnected:true,querySelector:s=>s==='[role=alert]'?alert:go}
      dialogs.push({go,alert,html})
      render(body)
    },close(){}}
  const tickets=connectTickets(view)
  await setImmediate()
  return {view,tickets,calls,messages,dialogs,api,input,posts:()=>calls.filter(r=>r.method==='POST')}
}

test('停用后八孔、INP、STEP、接触和力学不再打开确认页，已有确认在点击时失效',async t=>{
  const {view,tickets,messages,dialogs,posts}=await fixture(t)
  for (const [,open] of routes)open(tickets)
  assert.equal(dialogs.length,routes.length)
  view.s.enabled={CalculiX:false}
  assert.match(tickets.launch(),/modelOpen disabled/)
  assert.match(tickets.launch(),/ccxSubmit disabled/)
  for (const [,open] of routes)open(tickets)
  assert.equal(dialogs.length,routes.length)
  assert.equal(messages.filter(m=>m.includes('停用 CalculiX')).length,routes.length)
  for (const {go,alert} of dialogs){
    await go.onclick()
    assert.equal(go.disabled,true)
    assert.match(alert.textContent,/停用 CalculiX/)
  }
  await assert.rejects(tickets.contact('/models/'+contact.model_id+'/jobs',{request_id:'1'}),/停用/)
  await assert.rejects(tickets.mechanics('friction','/models/'+friction.model_id+'/jobs',{request_id:'2'}),/停用/)
  assert.deepEqual(posts(),[])
})

test('等待原工况保存时停用或切换系统，确认失效且不会记录已发送',async t=>{
  const {view,tickets,dialogs,posts}=await fixture(t)
  for (const [,open] of routes.slice(2)){
    for (const change of [()=>{view.s.enabled={CalculiX:false}},()=>{view.system+='1'}]){
      view.s.enabled={CalculiX:true}
      open(tickets,{requestId:'step.1',prepare:async()=>{await setImmediate();change()},sending:()=>assert.fail('未发送')})
      const {go,alert}=dialogs.at(-1)
      await go.onclick()
      assert.match(alert.textContent,/停用 CalculiX|系统已变化/)
      assert.equal(go.disabled,true)
      view.s.enabled.CalculiX=true
      await go.onclick()
    }
  }
  assert.deepEqual(posts(),[])
})

for (const [index,[path,open]] of routes.entries()){
  test('旧工程缺 enabled 仍能确认，登记带原工程和编码系统头 · '+['八孔','INP','模态','接触','力学'][index],async t=>{
    const {view,tickets,dialogs,posts}=await fixture(t)
    open(tickets)
    await dialogs[0].go.onclick()
    assert.equal(dialogs[0].alert.textContent,undefined)
    assert.equal(posts().length,1)
    const [post]=posts()
    assert.equal(post.path,path)
    assert.equal(post.headers['X-VE-Project-Id'],view.session.projectId)
    assert.equal(post.headers['X-VE-System-Id'],encodeURIComponent(view.system))
  })
}

test('报告登记带工程头，预览、历史与撤销不附加当前工程头',async t=>{
  const {view,tickets,input,dialogs,calls,posts,api}=await fixture(t)
  view.session.hasModelReports=true
  tickets.confirmModel(model)
  input.checked=true
  await input.onchange()
  await dialogs[0].go.onclick()
  const registration=posts()[1]
  assert.ok(registration.path.endsWith('/report-jobs'))
  assert.equal(registration.headers['X-VE-Project-Id'],view.session.projectId)
  assert.equal(registration.headers['X-VE-System-Id'],encodeURIComponent(view.system))
  view.s.enabled={CalculiX:false}
  api.jobs=[queued]
  await tickets.refresh()
  assert.match(tickets.rows(),/ccxCancel/)
  view.actions.ccxCancel(queued.job_id)
  await dialogs.at(-1).go.onclick()
  assert.equal(posts().at(-1).path,'/jobs/'+queued.job_id+'/cancel')
  for (const request of calls.filter(r=>r!==registration)){
    assert.equal(request.headers['X-VE-Project-Id'],undefined)
    assert.equal(request.headers['X-VE-System-Id'],undefined)
  }
})

test('停用不丢弃已经登记的迟到回执，旧系统缺系统号时不发送半套工程头',async t=>{
  const {view,tickets,dialogs,api,posts}=await fixture(t)
  delete view.sys
  let receipt
  api.submit=async data=>{
    view.s.enabled={CalculiX:false}
    return {...queued,...model,request_id:data.request_id}
  }
  tickets.confirmModel(model,()=>{},{requestId:'inp.1',prepare:async()=>{},receipt:async j=>{receipt=j}})
  await dialogs[0].go.onclick()
  assert.equal(receipt.ticket_id,queued.ticket_id)
  assert.equal(receipt.request_id,'inp.1')
  assert.equal(posts()[0].headers['X-VE-Project-Id'],undefined)
  assert.equal(posts()[0].headers['X-VE-System-Id'],undefined)
})
