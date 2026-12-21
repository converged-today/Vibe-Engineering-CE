import test from 'node:test'
import assert from 'node:assert/strict'
import {previewBinding,commitBinding,undoBinding,flowInputIssue,groupMembers,groupPlan} from '../src/v1/flow-bindings.js'

const ok=async()=>true
const source=(id,rev)=>({id,name:id,rev,type:'part',vtSnap:'snap-'+id})
const analysis=(id,kind)=>({id,name:id,type:'analysis',kind,input:'block',parent:'block',rev:'V8',vtSnap:'snap-block',
  value:'630 Hz',vtRun:'old',status:'已完成',mesh:'M2',solver:'CalculiX'})
function fixture(){
  const modal=analysis('modal','模态分析')
  modal.cases=[{id:'bare',value:'630 Hz'},{id:'old',historic:true,value:'620 Hz'}]
  const report={id:'report',name:'报告',type:'doc',rev:'V1'}
  return {nodes:[source('block','V8'),source('head','V6'),modal,analysis('harmonic','谐响应'),
    analysis('static','静力分析'),analysis('buckling','屈曲分析'),report],systemKey:'ice',projectId:'ICE',activeCase:{},
    edges:[{a:'block',b:'modal',kind:'data',label:'几何输入'},{a:'modal',b:'report',kind:'data',label:'一阶频率'}],
    jobs:[],runs:[{node:'modal',value:'630 Hz',accepted:true}],log:[]}
}
const modal=s=>s.nodes.find(n=>n.id==='modal')
const bind=(s,options={})=>previewBinding(s,{a:'head',b:'modal',kind:'data',...options})
const submit=(s,p,persist=ok)=>commitBinding(s,p,{id:'link',label:'确认',persist})

test('AC-013 普通关联与数据依赖共存，断开与撤销保持输入和结构线',async()=>{
  const s=fixture(),before=structuredClone(s)
  await submit(s,bind(s,{kind:'reference'}))
  assert.deepEqual(s.nodes,before.nodes)
  const edge=s.edges.at(-1)
  const transaction=await submit(s,bind(s,{kind:'reference',index:2,remove:true}))
  assert.deepEqual(s.edges,before.edges)
  modal(s).value='新读数'
  await undoBinding(s,transaction,ok)
  assert.deepEqual(s.edges.at(-1),edge)
  assert.equal(modal(s).value,'新读数')
  assert.throws(()=>bind(s,{kind:'parent'}),/归属线/)
})
test('AC-014 替换预览不修改工程，确认后同步失效，不碰归属、旧工况或冻结运行',async()=>{
  const s=fixture(),before=structuredClone(s),p=bind(s)
  assert.equal(p.oldSource.id,'block')
  assert.deepEqual(p.affected.map(n=>n.id),['modal','report'])
  assert.deepEqual(s,before)
  const transaction=await submit(s,p)
  assert.equal(s.edges.length,2)
  assert.deepEqual(s.edges.at(-1),{id:'link',a:'head',b:'modal',kind:'data',port:'参与几何',label:'确认',
    input:'geometry',output:'geometry',dataType:'geometry',unit:'mm',sourceRev:'V6',targetRev:'V8',sourceVersion:0,
    targetVersion:0,sourceSnap:'snap-head',targetCaseId:'bare',replaces:'block'})
  const n=modal(s)
  assert.deepEqual([n.input,n.parent,n.rev,n.mesh,n.vtSnap,n.vtRun,n.value,n.inputVersion],
    ['head','block','V6','待重划','snap-head',undefined,'',1])
  assert.equal(n.cases[0].value,'')
  assert.deepEqual(n.cases[1],modal(before).cases[1])
  assert.equal(s.nodes.at(-1).status,'待复核')
  assert.deepEqual(s.runs,before.runs)
  assert.equal(flowInputIssue(s,n),'')
  assert.match(flowInputIssue(s,n,'old'),/工况/)
  await undoBinding(s,transaction,ok)
  assert.deepEqual(s.nodes,before.nodes)
  assert.deepEqual(s.edges,before.edges)
  assert.equal(s.log.length,2)
})
test('AC-014 断开阻断运行，重新绑定解除缺项；保存失败、撤销冲突保留原状态',async()=>{
  const s=fixture(),before=structuredClone(s)
  await assert.rejects(submit(s,bind(s),async()=>false),/保存失败/)
  assert.deepEqual(s,before)
  const removal=await submit(s,bind(s,{a:'block',index:0,remove:true}))
  assert.equal(modal(s).input,'')
  assert.match(flowInputIssue(s,modal(s)),/待补输入/)
  const changed=structuredClone(s)
  await assert.rejects(undoBinding(s,removal,async()=>false),/保存失败/)
  assert.deepEqual(s,changed)
  await submit(s,bind(s))
  assert.equal(flowInputIssue(s,modal(s)),'')
  assert.throws(()=>undoBinding(s,removal,ok),/变化/)
  s.nodes[1].vtSnap='new'
  assert.match(flowInputIssue(s,modal(s)),/版本/)
})
test('AC-015 自连、重复、量纲或坐标不符、数据回路给出原因且零写入',()=>{
  const s=fixture()
  assert.throws(()=>bind(s,{a:'modal'}),/自身/)
  assert.throws(()=>bind(s,{a:'block'}),/同类/)
  assert.throws(()=>bind(s,{a:'modal',b:'buckling'}),/不兼容/)
  const unit=(id,type)=>({id,name:id,type:'plugin',manifest:{inputs:[{name:'force',type,unit:'N'}],
    outputs:[{name:'force',type,unit:'N'}]}})
  const a=unit('p1','force'),b=unit('p2','force')
  s.nodes.push(a,b)
  const link=()=>bind(s,{a:'p1',b:'p2'})
  a.manifest.outputs[0].unit='kN'
  assert.throws(link,/不自动换算/)
  a.manifest.outputs[0].unit='N'
  a.manifest.outputs[0].frame='local'
  assert.throws(link,/坐标系/)
  b.manifest.inputs[0].frame='local'
  s.edges.push({a:'p2',b:'p1',kind:'data'})
  const before=structuredClone(s)
  assert.throws(link,/p1 → p2 → p1/)
  assert.deepEqual(s,before)
})
test('AC-015 预览后来源、目标、下游和活动工况任一变化都阻断提交',()=>{
  for(const change of [s=>s.nodes[1].rev='V7',s=>modal(s).inputVersion=2,s=>s.nodes.at(-1).rev='V4',
    s=>s.activeCase.modal='old',s=>s.jobs.push({node:'report',status:'running'})]){
    const s=fixture(),p=bind(s)
    change(s)
    const before=structuredClone(s)
    assert.throws(()=>submit(s,p),/变化|只读|任务/)
    assert.deepEqual(s,before)
  }
})
test('AC-011 组计划去重、固定工况和方案，折叠不改变计划，组外依赖不派发',async()=>{
  const s=fixture(),ids=['harmonic','modal','modal','block']
  await submit(s,bind(s,{a:'modal',b:'harmonic'}))
  const group={id:'g',ids,members:groupMembers(s,ids),fold:false}
  const plan=groupPlan({},s,group)
  assert.deepEqual(plan.ids,['modal','harmonic'])
  group.fold=true
  assert.equal(groupPlan({},s,group).stamp,plan.stamp)
  const outside=groupPlan({},s,{id:'g',ids:['harmonic','static']})
  assert.deepEqual(outside.ids,['static'])
  assert.match(outside.rows[0].reason,/组外/)
  s.activeCase.modal='old'
  assert.deepEqual(groupPlan({},s,group).ids,[])
  assert.equal(s.jobs.length,0)
})

test('AC-014 提交等待期间若保存失败，保留其他窗口的新草稿并撤回本次绑定',async()=>{
  const s=fixture(),previous=structuredClone(s)
  const result=submit(s,bind(s),async()=>{
    modal(s).mesh='用户另存的网格'
    s.nodes[4].value='另一分析的读数'
    return false
  })
  await assert.rejects(result,/保存失败/)
  assert.equal(modal(s).mesh,'用户另存的网格')
  assert.equal(s.nodes[4].value,'另一分析的读数')
  assert.equal(modal(s).input,'block')
  assert.deepEqual(s.log,[])
  assert.deepEqual(s.edges,previous.edges)
})

test('AC-015 撤销前重新核对源版本；禁用插件、版本漂移和确认时变动拒绝写入',async()=>{
  const s=fixture()
  const transaction=await submit(s,bind(s))
  s.nodes[1].rev='V7'
  assert.throws(()=>undoBinding(s,transaction,ok),/变化/)
  const plugin={id:'tool',name:'疲劳',type:'plugin',manifest:{inputs:[{type:'stress',unit:'MPa',name:'stress'}]}}
  s.nodes.push(plugin)
  s.enabled={疲劳:true}
  const p=bind(s,{a:'static',b:'tool'})
  s.enabled.疲劳=false
  assert.throws(()=>submit(s,p),/授权/)
  s.enabled.疲劳=true
  plugin.manifest.version='2.0'
  assert.throws(()=>submit(s,p),/变化/)
})

test('AC-013–015 内置系统通过产品确认入口连接模态、Hz 要求和判定证据，取消不落盘',async()=>{
  let dialog,writes=0,uid=0
  const view={node:id=>view.s.nodes.find(n=>n.id===id),uid:k=>k+(++uid),ico:()=>'',esc:String,
    session:{flush:async()=>{writes++;return true}},render(){},toast(){},close(){dialog=null},
    modal(title,html,setup){
      const controls={'[data-flcancel]':{},'[data-flok]':{},'[name="fl-kind"]:checked':{value:'data'},
        '#fl-note':{value:''},'.fl-err':{}}
      setup({isConnected:true,querySelector:k=>controls[k],addEventListener(){}})
      dialog={html,cancel:controls['[data-flcancel]'].onclick,confirm:controls['[data-flok]'].onclick}
    }}
  globalThis.window={VE:view}
  try{
    await import('../src/v1/parts.js')
    await import('../src/v1/catalog.js')
    await import('../src/v1/flow.js')
    view.s=view.projectCatalog.create().states.ice
    const before=structuredClone(view.s)
    view.connectFlow('head','modal')
    assert.match(dialog.html,/替换 气缸体 V8 → 气缸盖 V6/)
    dialog.cancel()
    assert.deepEqual(view.s,before)
    assert.equal(writes,0)
    for(const [a,b,type,unit] of [['modal','req1','metric','Hz'],['req1','engVerification','verdict','1']]){
      view.connectFlow(a,b)
      await dialog.confirm()
      const e=view.s.edges.at(-1)
      assert.deepEqual([e.a,e.b,e.dataType,e.unit],[a,b,type,unit])
      assert.equal(view.flowInputIssue(view.s,view.node(b)),'')
    }
    assert.equal(writes,2)
    assert.deepEqual(view.s.jobs,[])
  }finally{delete globalThis.window}
})
