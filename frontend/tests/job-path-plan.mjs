import {test} from 'node:test'
import assert from 'node:assert/strict'
import {planPaths,sharedPreparation,cancellation,retryPlan,retryCommand} from '../src/v1/job-path-plan.js'

test('AC-039 仅沿数据边展开，菱形依赖、重复目标及端口不重复执行',()=>{
  const edges=[['mesh','static'],['mesh','modal'],['static','report'],['modal','report'],['modal','report']]
    .map(([a,b])=>({a,b,kind:'data'}))
  edges.push({a:'report',b:'static',kind:'reference'},{a:'group',b:'mesh',kind:'owner'})
  const plan=planPaths(['report','report'],edges,()=>undefined)
  assert.deepEqual(plan.map(x=>[x.id,x.deps]),[
    ['mesh',[]],['static',['mesh']],['modal',['mesh']],['report',['static','modal']]])
  assert.throws(()=>planPaths(['report'],[...edges,{a:'report',b:'mesh',kind:'data'}],()=>undefined),/循环/)
  assert.deepEqual(planPaths(['report'],edges,e=>({run:e.a})).map(x=>x.id),['report'])
})

test('AC-039 相同网格号不能跨工程、实例、几何、配方或上游准备复用',()=>{
  const identity={project:'P',system:'S',object:'A',revision:'V1',snap:'T1-1',instance:['a'],mesh:'M5',
    recipe:{element:'C3D10',partition:['a','b']},tools:['upstream']}
  const steps=[{id:'p1',identity,status:'done'}]
  assert.equal(sharedPreparation(steps,structuredClone(identity)).id,'p1')
  for(const key of Object.keys(identity))assert.equal(sharedPreparation(steps,{...identity,[key]:'other'}),undefined)
  steps[0].status='canceled'
  assert.equal(sharedPreparation(steps,identity),undefined)
})

test('AC-039 等待项仍是消费者，撤销最后一个目标才释放独占依赖',()=>{
  const tasks=[
    {id:'one',status:'queued',requested:false,preparation:'p'},
    {id:'report',status:'queued',deps:['one']},
    {id:'second',status:'blocked',waiting:true,deps:['one','failed']},
    {id:'failed',status:'failed'}
  ]
  const impact=cancellation(tasks,'one','report')
  assert.deepEqual(impact.stop,['report'])
  assert.deepEqual(impact.keep,['one'])
  tasks[1].status='canceled'
  assert.deepEqual(cancellation(tasks,'second').stop,['second','one'])
})

test('AC-043 白名单、阶段、重试预算和原运行严格匹配，只唤醒尚未启动的下游',()=>{
  const source={id:'A',status:'failed',ticket:'T',attemptNo:1,run:'R',inputId:'I',
    failure:{stage:'solve',retryable:true,code:'TEMPORARY_RESOURCE'}}
  const tasks=[source,{id:'B',status:'blocked',waiting:true,deps:['A']},{id:'C',status:'queued',deps:['B']},
    ...['running','done','blocked','canceled'].map(id=>({id,status:id,deps:['A']}))]
  assert.deepEqual(retryPlan(tasks,'A'),{command:'job.retry',resume:['B','C']})
  for(const patch of [{status:'done'},{attemptNo:2},{failure:{...source.failure,code:'UNCONVERGED'}},
    {failure:{...source.failure,retryable:false}}])assert.equal(retryCommand({...source,...patch}),undefined)
  Object.assign(source,{failure:{stage:'extract',retryable:true,code:'READER_FAILED'},extractNo:1,
    extractionId:'E1',raw:{ticket:'T',attemptNo:1,run:'R',inputId:'I',artifactId:'raw'}})
  assert.equal(retryCommand(source),'result.extract')
  for(const field of Object.keys(source.raw)){
    assert.equal(retryCommand({...source,raw:{...source.raw,[field]:null}}),undefined)
  }
  assert.equal(retryCommand({...source,extractNo:2}),undefined)
  assert.equal(retryPlan([...tasks,{retryOf:'A'}],'A'),undefined)
})
