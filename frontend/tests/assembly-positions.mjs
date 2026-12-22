// AC-021、022、023。真实 V/T 状态机，内存中的重复位置、版本和模拟写盘。
import test from 'node:test'
import assert from 'node:assert/strict'
import {positionPlan,positions,placement,checkPosition} from '../src/v1/assembly-positions.js'
import {inspectPosition} from '../src/v1/position-panel.js'
import {massLedger} from '../src/v1/mass-ledger.js'

let tab
const V={node:id=>V.s.nodes.find(x=>x.id===id),active:()=>tab,sys:()=>'ice',uid:()=>crypto.randomUUID(),
  isExample:()=>true,save:()=>true,render(){},close(){},date:()=>new Date().toISOString(),toast(){}}
globalThis.window={VE:V}
await import('../src/v1/trials.js')
await import('../src/v1/directory.js')
const part=()=>V.node('block')
const list=()=>positions(V,part())
const mass=()=>massLedger(V,'engine')
const pose=x=>({datum:'装配系',mate:'fixed',units:'mm',translation:[x,0,0],rotation:[0,0,90]})
const register=()=>positionPlan(V,'block',{action:'add',pose:pose(400),origin:pose(0)})
const plan=number=>positionPlan(V,'block',{action:'adopt',number})
const adopt=(p,options={})=>V.vt.savePosition(p,{verified:true,...options})

function reset(){
 tab={id:'block',k:'cad'}
 V.session={projectId:'p1',flush:async()=>true}
 V.s={nodes:[
  {type:'assembly',id:'engine',name:'整机',rev:'V3',mass:28.4},
  {type:'assembly',id:'kit',name:'机体组',rev:'V5',parent:'engine',mass:28.4},
  {type:'part',id:'block',name:'气缸体',rev:'V8',parent:'kit',mass:28.4},
  {type:'analysis',id:'engmode',name:'整机模态',input:'engine',parent:'engine',kind:'模态分析',rev:'V3',value:'318 Hz',vtRun:'run1',
    cases:[{id:'mode',rev:'V3',value:'318 Hz'},{id:'old',historic:true,rev:'V1',value:'302 Hz'}]},
 ],assembly:'V8',rib:4,runs:[{id:'run1',node:'engmode',rev:'V3',value:'318 Hz'}],jobs:[],cae:{},log:[],
 cadVersions:[{rev:'V8',rib:4,mass:28.4}]}
 V.vt.init()
}
async function formal(){
 V.vt.ensureTrial('block')
 V.s.rib=5
 V.vt.changed('block')
 const trial=V.vt.checkpoint('block')
 assert.throws(register,/正式设计/)
 await V.vt.promote('block',trial.id,'加强筋 5 mm')
 assert.equal(part().rev,'V9')
}

test('同一零件 V/T 查看与重复位置分离，换版只修改确认的位置和上级链',async()=>{
 reset()
 const engine=structuredClone(V.node('engmode'))
 await adopt(register())
 assert.equal(mass().kg,56.8)
 assert.equal(V.node('engine').rev,'V4')
 await formal()
 assert.equal(mass().kg,56.8)
 assert.equal(massLedger(V,'block').kg,28.65)
 assert.deepEqual(list().map(x=>x.rev),['V8','V8'])
 const before=structuredClone(part().assemblyChanges)
 const proposed=plan('01')
 await assert.rejects(V.vt.savePosition(proposed),/人工|核对/)
 await adopt(proposed)
 assert.deepEqual(list().map(x=>x.rev),['V9','V8'])
 assert.equal(V.s.assembly,'V9')
 assert.deepEqual(list().map(x=>x.pose),[pose(0),pose(400)])
 assert.deepEqual(part().assemblyChanges.slice(0,1),before)
 assert.deepEqual(part().assemblyChanges[1].before,proposed.before)
 assert.deepEqual(mass().rows.map(x=>[x.identity.position,x.identity.rev,x.kg]),[[undefined,'V9',28.65],['02','V8',28.4]])
 assert.equal(mass().kg,57.05)
 for(const [id,rev] of [['kit','V7'],['engine','V5']]){
  assert.equal(V.node(id).mass,57.05)
  assert.equal(V.node(id).rev,rev)
 }
 assert.deepEqual(V.node('engmode'),engine)
 assert.equal(V.s.jobs.length,0)
 V.s=JSON.parse(JSON.stringify(V.s))
 V.vt.init()
 await V.vt.select('block','V8')
 assert.equal(mass().kg,57.05)
 assert.deepEqual(list().map(x=>x.rev),['V9','V8'])
 await V.vt.select('block','V9')
 await adopt(plan('02'),{update:true})
 assert.equal(mass().kg,57.3)
 assert.equal(V.node('engmode').rev,'V6')
 assert.equal(V.node('engmode').value,'')
 assert.equal(V.node('engmode').vtRun,undefined)
 assert.deepEqual(V.node('engmode').cases[1],engine.cases[1])
 assert.equal(V.s.runs[0].value,'318 Hz')
 assert.equal(V.s.jobs.length,0)
})

test('旧版位置 01 无需重新登记，旧装配及整机证据保留',async()=>{
 reset()
 await formal()
 const decision=plan('01')
 await V.vt.savePosition(decision)
 assert.equal(V.node('engine').rev,'V4')
 assert.equal(V.node('engine').mass,28.65)
 assert.equal(V.node('engmode').rev,'V3')
 assert.equal(list()[0].pose,null)
 assert.deepEqual(part().assemblyChanges[0].before,decision.before)
 await assert.rejects(adopt(decision),/换版/)
})

test('AC-012 独立位置只投影视图，表格、目录共用标识，设计切换不复制引用或分析',async()=>{
 reset()
 tab={k:'flow'}
 const items=()=>V.flowItems(V.s)
 const partRows=()=>items().filter(n=>n.type==='part')
 const flatten=branch=>branch.flatMap(n=>[n,...flatten(n.sub)])
 assert.deepEqual(partRows(),[part()])
 await adopt(register())
 const id=partRows()[1].id
 await formal()
 await adopt(plan('01'))
 V.s.graph={positionKey:id}
 V.s.selected='block'
 const before=structuredClone(V.s)
 const [source,reference]=partRows()
 assert.deepEqual([source.id,source.rev,source.name],['block','V9','气缸体 · 位置 01'])
 assert.deepEqual([reference.id,reference.rev,reference.mass,reference.name],[id,'V8',28.4,'气缸体 · 位置 02'])
 assert.equal(reference[placement].part,'block')
 assert.deepEqual(checkPosition(V,reference).ref,list()[1])
 assert.equal(V.selectedPosition(V.s).id,id)
 assert.equal(V.node(id),undefined)
 assert.equal(V.flowNodes(V.s).length,V.s.nodes.length)
 const tree=flatten(V.structure(V.s))
 assert.deepEqual(tree.filter(n=>n.type==='part').map(n=>n.id),['block',id])
 assert.deepEqual(tree.find(n=>n.id===id).sub,[])
 assert.equal(tree.filter(n=>n.type==='vtDir').length,1)
 assert.equal(flatten(V.structure(V.s,1)).some(n=>n.id===id),false)
 assert.deepEqual(V.s,before)
 V.s.selected='kit'
 assert.equal(V.selectedPosition(V.s),undefined)
 await V.vt.select('block','V8')
 assert.deepEqual(partRows().map(n=>[n.id,n.rev]),[['block','V8'],[id,'V8']])
 assert.deepEqual(list().map(p=>p.rev),['V9','V8'])
 assert.equal(V.s.jobs.length,0)
})

test('AC-012 真实节点同名不被遮蔽，打开回看前核对原位置和快照，缺件不显示旧值',async()=>{
 reset()
 await adopt(register())
 const original=V.flowItems(V.s).find(n=>n[placement])
 V.s.nodes.push({id:original.id,type:'part',parent:'kit',name:'另一零件'})
 const rows=V.flowItems(V.s),ref=rows.find(n=>n[placement])
 assert.notEqual(ref.id,original.id)
 assert.equal(rows.find(n=>n.id===original.id).name,'另一零件')
 const button={},calls=[]
 const view={...V,esc:String,modal:(title,html,mount)=>mount({querySelector:()=>button}),
   vt:{...V.vt,inspectDesign:(...args)=>calls.push(args)}}
 inspectPosition(view,ref)
 button.onclick()
 assert.deepEqual(calls,[['block',list()[1].snap]])
 part().assemblyPositions[1].pose.translation[0]++
 button.onclick()
 assert.equal(calls.length,1)
 part().assemblyPositions[1].snap='missing'
 assert.throws(()=>checkPosition(V,ref),/记录/)
 assert.equal(V.flowItems(V.s).some(n=>n[placement]),false)
 assert.match(V.flowItems(V.s).find(n=>n.id==='block').name,/待复核/)
})

test('无定位、错误单位、变换或重复位置不得登记，损坏的快照不可计重',async()=>{
 reset()
 for(const pose of [{},{...register().request.pose,units:'in'},{...register().request.pose,rotation:[0,0,NaN]},
    {...register().request.pose,datum:' '},{...register().request.pose,mate:'unresolved'}])
  assert.throws(()=>positionPlan(V,'block',{...register().request,pose}),/定位/)
 assert.throws(()=>positionPlan(V,'block',{...register().request,pose:pose(0)}),/重合/)
 await adopt(register())
 part().assemblyPositions[1].snap='other'
 assert.throws(list,/记录/)
 assert.equal(mass().kg,null)
 assert.ok(mass().missing)
})

test('过期确认、只读回看、竞争写入和落盘失败均不覆盖原位置',async()=>{
 reset()
 await adopt(register())
 await formal()
 const decision=plan('01')
 const before=structuredClone(V.s)
 tab.vtLook={part:'block'}
 await assert.rejects(adopt(decision),/历史/)
 delete tab.vtLook
 V.node('kit').rev='V99'
 await assert.rejects(adopt(decision),/变化/)
 V.node('kit').rev='V6'
 V.session.flush=async()=>false
 await assert.rejects(adopt(decision,{update:true}),/无法保存/)
 assert.deepEqual(V.s,before)
 V.session.flush=async()=>true
 const outcomes=await Promise.allSettled([adopt(decision),adopt(decision)])
 assert.equal(outcomes.filter(x=>x.status==='fulfilled').length,1)
 assert.equal(part().assemblyChanges.length,2)
})
