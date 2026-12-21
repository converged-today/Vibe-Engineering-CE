import {test} from 'node:test'
import assert from 'node:assert/strict'
import {cancellation,sameSubmission} from '../src/v1/demo-job-paths.js'

// AC-039。只推进浏览器演示计时器，真实求解、调度和网络均不可用。
let uid=0,advance,confirm,dialog,lastToast
const view={
  node:id=>view.s.nodes.find(x=>x.id===id),all:()=>({ice:view.s}),actions:{},
  uid:k=>k+(++uid),date:()=>'today',esc:String,button:(key,label)=>'<button data-ve="'+key+'">'+label+'</button>',save:()=>true,render(){},
  active:()=>({k:"flow"}),views:()=>[],toast:msg=>{lastToast=msg},close(){dialog=null},
  modal(title,text,setup){
    const select={},button={},impact={}
    setup({querySelector:k=>k==='[data-demo-target]'?select:k==='[data-demo-cancel]'?button:impact})
    dialog={title,text,select,impact}
    confirm=()=>button.onclick()
  }
}
globalThis.window={VE:view}
const elements={jlayer:{},vedlg:{open:false}}
globalThis.document={getElementById:k=>elements[k],activeElement:{matches:()=>false}}
await import('../src/v1/parts.js')
await import('../src/v1/catalog.js')
await import('../src/v1/cae.js')
await import('../src/v1/trials.js')
await import('../src/v1/records.js')
await import('../src/v1/jobs.js')
const jobs=id=>view.s.jobs.filter(j=>j.node===id)
const job=id=>jobs(id)[0]
const tick=count=>{for(let i=0;i<count;i++)advance()}
const edge=(a,b)=>view.s.edges.push({kind:'data',a,b})

function setup(t){
  const s=view.s=view.projectCatalog.create().states.ice
  t.mock.method(globalThis,'fetch',()=>assert.fail('演示不得访问服务'))
  t.mock.method(globalThis,'setInterval',(fn,ms)=>{assert.equal(ms,930);advance=fn})
  s.cadLedger={}
  view.vt.init()
  view.clock()
  view.jobsShown=false
  lastToast=confirm=dialog=null
  edge('modal','req1')
  edge('req1','engVerification')
  return s
}
function clear(id='modal'){
  const n=view.node(id)
  n.value=''
  n.cases[0].value=''
}

test('两条路径共享且只启一次，取消单条路径仅停止独占步骤，保留另一报告的实际运行',t=>{
  const s=setup(t)
  clear()
  s.paused=true
  view.runTo('doc1')
  view.runTo('engVerification')
  view.runTo('engVerification')
  assert.equal(s.jobs.length,4)
  assert.deepEqual(job('req1').deps,[job('modal').id])
  assert.deepEqual(job('doc1').deps,[job('modal').id])
  view.actions.canceljob(job('engVerification').id)
  assert.match(dialog.impact.innerHTML,/继续执行/)
  assert.equal(job('req1').status,'queued')
  confirm()
  assert.equal(job('req1').status,'canceled')
  assert.equal(job('engVerification').status,'canceled')
  assert.equal(job('modal').status,'queued')
  s.paused=false
  tick(25)
  for(const key of ['modal','doc1'])assert.equal(job(key).status,'done')
  assert.equal(job('doc1').received[0].run,job('modal').run)
  assert.equal(job('doc1').received[0].value,'638 Hz')
  view.runTo('doc1')
  assert.equal(job('doc1').reads[0].run,job('modal').run)
  assert.equal(jobs('modal').length,1)
})

test('取消预览期间加入消费者时拦截旧确认，重新预览后可从共享上游选择取消目标',t=>{
  setup(t)
  clear()
  view.runTo('engVerification')
  tick(2)
  view.actions.canceljob(job('engVerification').id)
  const old=confirm
  view.runTo('doc1')
  old()
  assert.match(lastToast,/变化/)
  assert.equal(job('modal').status,'running')
  view.actions.canceljob(job('modal').id)
  dialog.select.value=job('doc1').id
  dialog.select.onchange()
  confirm()
  assert.equal(job('doc1').status,'canceled')
  assert.equal(job('modal').status,'running')
  tick(30)
  assert.equal(job('engVerification').status,'done')
})

test('已采信结果可复用，提取失败阻断实际下游和再次请求，不用屏幕历史值回填',t=>{
  setup(t)
  view.runTo('doc1')
  assert.equal(job('doc1').reads[0].run,'ENG-502')
  assert.equal(jobs('modal').length,0)
  tick(12)
  view.run('modal')
  job('modal').fail=true
  view.runTo('engVerification')
  view.run('stress')
  assert.equal(jobs('modal').length,1)
  tick(30)
  assert.equal(job('modal').status,'failed')
  assert.equal(job('stress').status,'done')
  assert.equal(view.node('modal').value,'638 Hz')
  for(const key of ['req1','engVerification']){
    assert.equal(job(key).status,'blocked')
    assert.equal(job(key).received,undefined)
    assert.equal(job(key).output,'')
    assert.match(job(key).stage,/缺少上游/)
  }
  view.run('doc1')
  assert.equal(job('doc1').status,'blocked')
  view.runTo('doc1')
  assert.equal(jobs('modal').length,2)
  assert.deepEqual(job('doc1').deps,[job('modal').id])
})

test('同名工况、草稿、配置和上游票据变化不得复用，历史工况只读',t=>{
  const s=setup(t)
  clear()
  view.runTo('doc1')
  const a=job('modal')
  assert.equal(sameSubmission(a,structuredClone(a)),true)
  for(const patch of [{caseId:'other'},{vtSnap:'other'},{key:'other'},{deps:['other']},
      {trial:{rev:a.rev}},{input:{...a.input,mesh:'其他网格'}}]){
    assert.equal(sameSubmission(a,{...a,...patch}),false)
  }
  s.ceData.configs[view.node('modal').vtCaeKey].version++
  view.runTo('doc1')
  assert.equal(jobs('modal').length,2)
  assert.notEqual(job('modal').id,a.id)
  assert.deepEqual(job('doc1').deps,[job('modal').id])
  s.activeCase.stress='preload'
  view.run('stress')
  assert.equal(job('stress').status,'blocked')
  assert.match(job('stress').stage,/历史工况|只读/)
})

test('保留独立请求的共享步骤，未被其他目标引用的最后一条路径可整体取消',t=>{
  const s=setup(t)
  clear()
  view.run('modal')
  view.runTo(['doc1','engVerification'])
  const shared=job('modal').id
  assert.equal(jobs('modal').length,1)
  for(const id of ['doc1','engVerification']){
    view.actions.canceljob(job(id).id)
    confirm()
  }
  assert.equal(job('modal').status,'queued')
  assert.deepEqual(cancellation(s.jobs,shared).stop,[shared])
  view.actions.canceljob(shared)
  confirm()
  assert.equal(job('modal').status,'canceled')
})

test('循环、缺失对象、无凭据的旧值都不能生成有效输出',t=>{
  const s=setup(t)
  s.runs=[]
  edge('doc1','modal')
  view.runTo('doc1')
  assert.match(lastToast,/循环/)
  assert.deepEqual(s.jobs,[])
  s.edges.pop()
  edge('missing','modal')
  view.runTo('doc1')
  assert.equal(job('modal').status,'blocked')
  assert.equal(job('doc1').status,'blocked')
})

test('设计转到其他 T 后迟到结果留在原方案，同版本的不同 CAD 快照分别排队',t=>{
  const s=setup(t)
  view.vt.ensureTrial('block')
  s.rib=5
  view.vt.changed('block')
  const original=view.vt.checkpoint('block')
  view.run('modal')
  const first=job('modal')
  s.rib=6
  view.vt.changed('block')
  view.vt.checkpoint('block')
  view.run('modal')
  assert.equal(jobs('modal').length,2)
  assert.notEqual(first.vtSnap,job('modal').vtSnap)
  tick(25)
  assert.equal(view.vt.selected('block',original.id,'modal').id,first.run)
  assert.equal(view.node('modal').vtRun,job('modal').run)
})

test('有已采信值时，提交后上游改型不能把旧报告写回新设计',t=>{
  const s=setup(t)
  s.paused=true
  view.runTo('doc1')
  assert.equal(job('doc1').reads[0].run,'ENG-502')
  view.vt.ensureTrial('block')
  view.vt.changed('block')
  view.vt.checkpoint('block')
  s.paused=false
  tick(20)
  assert.equal(job('doc1').status,'blocked')
  assert.equal(job('doc1').output,'')
  assert.ok(!view.node('doc1').value)
})

test('几何记录相同，配置版本或网格已换时不沿用旧分析值',t=>{
  const s=setup(t)
  const n=view.node('modal')
  view.freezeAnalysis('modal')
  s.ceData.configs[n.vtCaeKey].version++
  n.mesh='M9'
  view.runTo('doc1')
  assert.equal(jobs('modal').length,1)
  assert.deepEqual(job('doc1').reads,[])
})

test('共享上游已完成但报告仍在排队或运行时，连点目标不另建报告',t=>{
  const s=setup(t)
  clear()
  view.runTo('doc1')
  tick(10)
  assert.equal(job('modal').status,'done')
  assert.ok(['queued','running'].includes(job('doc1').status))
  const pending=job('doc1').id
  view.runTo('doc1')
  assert.equal(job('doc1').id,pending)
  assert.equal(s.jobs.length,2)
})

test('服务排序键名后重开示例，网格和已应用条件保持兼容',t=>{
  const s=setup(t)
  for(const id of ['modal','stress'])assert.deepEqual(view.check(id),[])
  view.s=JSON.parse(JSON.stringify(s,(_key,v)=>v&&typeof v==='object'&&!Array.isArray(v)
    ?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a.localeCompare(b))):v))
  for(const id of ['modal','stress'])assert.deepEqual(view.check(id),[])
})

test('网格仍严格核对元素、几何和嵌套设置，真实变化不能通过兼容性检查',t=>{
  const s=setup(t)
  view.check('modal')
  const mesh=s.ceData.meshes.find(x=>x.id===view.node('modal').mesh)
  const original=structuredClone(mesh.input)
  for(const alter of [
    x=>{x.geometry.push('未选中的另一实体')},
    x=>{x.element.order=String(x.element.order)+'changed'},
    x=>{x.config[0].v.size=123456}
  ]){
    mesh.input=structuredClone(original)
    alter(mesh.input)
    assert.match(view.check('modal').join(' '),/网格已过期/)
  }
  mesh.input=original
  assert.deepEqual(view.check('modal'),[])
})

test('AC-039 两种分析共享实际网格准备，取消一个消费者后重开只准备一次',t=>{
  const s=setup(t)
  clear();clear('stress')
  view.run(['modal','stress'])
  assert.equal(s.demoPreparations.length,1)
  const prep=job('modal').preparation
  assert.ok(prep)
  assert.equal(job('stress').preparation,prep)
  view.actions.canceljob(job('modal').id)
  assert.match(dialog.impact.innerHTML,/共享网格准备/)
  confirm()
  view.s=JSON.parse(JSON.stringify(s))
  tick(16)
  assert.equal(job('modal').status,'canceled')
  assert.equal(job('stress').status,'done')
  assert.equal(view.s.demoPreparations[0].starts,1)
  assert.equal(view.s.log.filter(line=>line.includes('演示求解')).length,1)
})

test('AC-043 模态成功、静强度失败、屈曲等待，原票据追加求解并只接续等待项',t=>{
  const s=setup(t)
  clear();clear('stress')
  // 屈曲默认缺材料和载荷。此处仅注入预检通过的合成工况，不声称有真实预应力场。
  const check=view.check
  t.mock.method(view,'check',id=>id==='buckling'?[]:check(id))
  edge('stress','buckling')
  edge('buckling','engThermal')
  view.runTo(['modal','engThermal'])
  const modal=job('modal'),stress=job('stress'),buckling=job('buckling'),report=job('engThermal')
  view.actions.failSolve(stress.id)
  tick(20)
  assert.equal(modal.status,'done')
  const success=structuredClone(modal)
  assert.equal(stress.failure.stage,'solve')
  assert.ok(stress.run)
  assert.equal(stress.extractionId,undefined)
  for(const j of [buckling,report]){
    assert.equal(j.status,'blocked')
    assert.equal(j.waiting,true)
    assert.equal(j.run,undefined)
  }
  view.actions.retry(report.id)
  assert.equal(jobs('engThermal').length,1)
  view.actions.retry(stress.id)
  view.actions.retry(stress.id)
  const next=job('stress')
  assert.equal(jobs('stress').length,2)
  assert.equal(next.command,'job.retry')
  assert.equal(next.ticket,stress.ticket)
  assert.equal(next.attemptNo,2)
  assert.equal(next.run,undefined)
  assert.deepEqual(buckling.deps,[next.id])
  assert.equal(buckling.status,'queued')
  tick(40)
  assert.notEqual(next.run,stress.run)
  assert.equal(next.status,'done')
  assert.equal(buckling.received[0].run,next.run)
  assert.equal(report.status,'done')
  assert.deepEqual(modal,success)
  assert.equal(jobs('buckling').length,1)
  assert.equal(s.log.filter(line=>line.includes('演示求解')).length,4)
  assert.equal(s.demoPreparations[0].starts,1)
})

test('AC-043 重开后显式重提取沿用运行号与冻结输入，报告继续，不新增求解',t=>{
  const s=setup(t)
  clear()
  view.runTo('doc1')
  view.actions.fail(job('modal').id)
  tick(18)
  const original=structuredClone(job('modal')),report=job('doc1').id
  assert.ok(original.raw.artifactId)
  assert.ok(original.extractionId)
  assert.equal(original.output,'')
  assert.equal(job('doc1').waiting,true)
  view.s=JSON.parse(JSON.stringify(s))
  tick(20)
  assert.equal(jobs('modal').length,1)
  view.actions.retry(original.id)
  const current=job('modal')
  assert.equal(current.command,'result.extract')
  assert.equal(current.run,original.run)
  assert.equal(current.ticket,original.ticket)
  assert.deepEqual(current.input,original.input)
  assert.equal(current.extractionId,undefined)
  tick(18)
  assert.equal(current.status,'done')
  assert.equal(current.extractNo,2)
  assert.notEqual(current.extractionId,original.extractionId)
  assert.equal(view.s.runs.filter(x=>x.id===original.run).length,1)
  assert.equal(view.s.log.filter(line=>line.includes('演示求解')).length,1)
  assert.equal(job('doc1').id,report)
  assert.equal(job('doc1').received[0].run,original.run)
  assert.equal(job('doc1').status,'done')
})

test('AC-043 原始产物缺失或输入被替换时禁止重读，取消的下游不复活',t=>{
  setup(t)
  clear()
  view.runTo('doc1')
  const first=job('modal')
  first.fail=true
  tick(18)
  const raw=first.raw
  first.raw=null
  view.actions.retry(first.id)
  first.raw={...raw,input:{...first.input,mesh:'other'}}
  view.actions.retry(first.id)
  assert.equal(jobs('modal').length,1)
  first.raw=raw
  view.actions.canceljob(job('doc1').id)
  confirm()
  view.actions.retry(first.id)
  tick(20)
  assert.equal(job('modal').status,'done')
  assert.equal(job('doc1').status,'canceled')
  assert.match(job('doc1').stage,/缺失/)
})

test('外部绑定、恢复副本及来源不明的排队项不能进入示例时钟',t=>{
  const s=setup(t)
  view.node('modal').externalBinding={model_id:'external'}
  view.runTo('doc1')
  assert.deepEqual(s.jobs,[])
  delete view.node('modal').externalBinding
  view.run('modal')
  const queued=job('modal')
  s.recoveredFrom={revision:1}
  tick(12)
  assert.equal(queued.progress,0)
  delete s.recoveredFrom
  delete queued.demo
  tick(12)
  assert.equal(queued.run,undefined)
})

test('AC-043 失败后新增的报告保留原依赖，重新提交报告不重复入队',t=>{
  setup(t)
  clear('stress')
  edge('stress','engThermal')
  view.run('stress')
  const failed=job('stress')
  failed.failSolve=true
  tick(15)
  view.runTo('engThermal')
  view.runTo('engThermal')
  const report=job('engThermal')
  assert.equal(jobs('engThermal').length,1)
  assert.equal(jobs('stress').length,1)
  assert.equal(report.waiting,true)
  view.actions.retry(failed.id)
  tick(25)
  assert.equal(report.status,'done')
  assert.equal(report.received[0].run,job('stress').run)
})

test('AC-043 求解已失败后工况换版阻止重试，同名同工况新版本独立入队',t=>{
  setup(t)
  clear('stress')
  view.run('stress')
  const failed=job('stress')
  failed.failSolve=true
  tick(15)
  view.node('stress').cases[0].version=2
  view.actions.retry(failed.id)
  assert.equal(jobs('stress').length,1)
  assert.match(lastToast,/变化/)
  view.run('stress')
  const version2=job('stress')
  view.node('stress').cases[0].version=3
  view.run('stress')
  assert.notEqual(job('stress').ticket,version2.ticket)
  assert.equal(job('stress').preparation,version2.preparation)
})

test('AC-043 进入重提取队列后原产物身份变化，重开仍然拒绝读取',t=>{
  const s=setup(t)
  clear()
  view.run('modal')
  const original=job('modal')
  original.fail=true
  tick(15)
  view.actions.retry(original.id)
  original.raw.artifactId='other'
  view.s=JSON.parse(JSON.stringify(s))
  tick(15)
  assert.equal(job('modal').status,'blocked')
  assert.match(job('modal').stage,/原始输出/)
  assert.equal(job('modal').output,'')
  assert.equal(view.s.log.filter(line=>line.includes('演示求解')).length,1)
  assert.ok(!view.s.runs.some(r=>r.id===original.run))
})

test('AC-039 通过实际几何数据边复用成功项，过期边不能凭相同面板值回填',t=>{
  const s=setup(t)
  clear()
  s.edges.push({kind:'data',a:'block',b:'modal',sourceRev:'V8',port:'参与几何'})
  view.runTo('doc1')
  tick(25)
  const first=job('modal')
  assert.equal(first.status,'done')
  view.runTo('engVerification')
  tick(28)
  assert.equal(jobs('modal').length,1)
  assert.equal(job('req1').received[0].run,first.run)
  s.edges.at(-1).sourceRev='V7'
  view.runTo('doc1')
  assert.equal(job('modal').status,'blocked')
  assert.equal(job('doc1').status,'blocked')
  assert.equal(job('doc1').output,'')
})

test('作业面板标注演示，按失败阶段显示重试动作，非暂时性错误不提供重试',t=>{
  setup(t)
  view.run(['modal','stress'])
  const modal=job('modal'),stress=job('stress')
  view.actions.fail(modal.id)
  view.actions.failSolve(stress.id)
  tick(16)
  view.jobRender()
  const rows=elements.jlayer.innerHTML
  assert.match(rows,/演示 · 自由模态分析/)
  assert.ok(rows.includes('retry:'+modal.id+'">重试提取'))
  assert.ok(rows.includes('retry:'+stress.id+'">重试求解'))
  view.actions.retry(stress.id)
  const retry=job('stress')
  retry.failSolve='UNCONVERGED'
  tick(16)
  view.jobRender()
  assert.equal(retry.status,'failed')
  assert.ok(!elements.jlayer.innerHTML.includes('retry:'+retry.id+'"'))
  assert.ok(!elements.jlayer.innerHTML.includes('retry:'+stress.id+'"'))
  view.actions.retry(retry.id)
  assert.equal(jobs('stress').length,2)
})

test('AC-041 演示的只读副工况即使缺少旧版历史标记也不能覆盖主工况',t=>{
  const s=setup(t)
  const n=view.node('stress')
  const before=structuredClone(n.cases)
  n.cases.push({id:'other',name:'同名静力',rev:n.rev})
  s.activeCase.stress='other'
  view.run('stress')
  tick(20)
  assert.equal(job('stress').status,'blocked')
  assert.match(job('stress').stage,/只读/)
  assert.deepEqual(n.cases[0],before[0])
})
