// 第 04 章 AC-053。使用独立状态，无浏览器服务和求解器。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {capability,difference,reviewSolver,solverIssue} from '../src/v1/solver-review.js'

const defs={
  root:{fields:[{id:'solver'},{id:'notes',label:'说明'}]},
  load:{fields:[{id:'force',label:'力',unit:'N'},{id:'faces',label:'加载面',type:'pick'}]},
  numerics:{fields:[{id:'solver',label:'线性算法'}]},
}
function setup() {
  const part={id:'part',type:'part',rev:'V1',vtSnap:'S1'}
  const n={id:'analysis',type:'analysis',name:'试件 <img>',kind:'静力分析',input:'part',parent:'part',
    rev:part.rev,vtSnap:part.vtSnap,solver:'Abaqus',cases:[{id:'case1'}]}
  const view={
    s:{enabled:{CalculiX:true,Abaqus:true},runs:[],jobs:[],cae:{},activeCase:{analysis:'case1'}},
    session:{projectId:'project1',hasModels:false},sys:()=>'sys1',
    node:id=>id===n.id?n:id===part.id?part:null,save(){},close(){this.closed=true},
    toast(message){this.message=message},esc:s=>s.replaceAll('<','&lt;'),
    modal(title,html,build){
      this.html=html
      const buttons={}
      build({querySelector:key=>html.includes(key.slice(1,-1))?(buttons[key]={}):null})
      this.ok=buttons['[data-review-ok]']?.onclick
      this.cancel=buttons['[data-review-cancel]'].onclick
    }
  }
  const cfg={version:2,mesh:'M1',nodes:[
    {id:'root',uid:'root',v:{solver:'Abaqus',notes:'<script>'}},
    {id:'load',uid:'L1',v:{force:100,faces:['F1'],nativeSet:45}},
    {id:'numerics',uid:'numerics',v:{solver:'MUMPS'}},
  ],vendor:{status:'returned',review:{field:'RF',memo:'保留原厂字段'}}}
  const next=structuredClone(cfg)
  delete next.vendor
  next.nodes[0].v.solver='CalculiX'
  next.nodes[1].v.force=200
  const read=()=>({from:{name:n.name,cfg,solver:'Abaqus'},to:{name:'新方案',cfg:next,solver:'CalculiX'}})
  let count=0
  const open=(mode='copy')=>reviewSolver(view,{node:n,read,defs,mode,commit:()=>count++})
  return {view,n,cfg,next,part,open,count:()=>count}
}

test('按实际字段对照单位、算法、选区、原生回传与未知参数',()=>{
  const {cfg,next}=setup()
  const {common,check,native}=difference(cfg,next,defs)
  assert.deepEqual(common,[['root · 说明','<script>','<script>']])
  assert.deepEqual(check,[['load · 力','100 N','200 N'],['load · 加载面','["F1"]','["F1"]'],['numerics · 线性算法','MUMPS','MUMPS']])
  assert.deepEqual(native,[['load · nativeSet','45','45'],['Abaqus · field','RF','未提供'],['Abaqus · memo','保留原厂字段','未提供']])
})

test('区分白名单算例、外部工程输入与缺失的本机服务',()=>{
  const {view}=setup()
  view.session.hasValidationRuns=true
  assert.match(capability(view,'CalculiX','瞬态动力学'),/未配置/)
  assert.match(capability(view,'疲劳计算','疲劳分析'),/单轴/)
  view.session.hasModels=true
  assert.match(capability(view,'CalculiX','瞬态动力学'),/算例实算.*不转换/)
  assert.doesNotMatch(capability(view,'CalculiX','疲劳分析'),/算例实算/)
  assert.match(capability(view,'CalculiX','模态分析'),/单独绑定/)
})

test('未探测到本机能力时保持原选择，不假定原生映射或替换软件',()=>{
  const {view,n,open,count}=setup()
  assert.match(capability(view,'CalculiX',n.kind),/未配置/)
  assert.match(capability(view,'Abaqus',n.kind),/未验证/)
  view.session.hasModels=true
  assert.match(capability(view,'CalculiX',n.kind),/2.24/)
  assert.match(capability(view,'CalculiX','瞬态动力学'),/没有可用/)
  for(const disabled of [undefined,false]){
    view.s.enabled.Abaqus=disabled
    assert.match(solverIssue(view,n.solver),/启用 Abaqus/)
    assert.equal(solverIssue(view,'CalculiX'),'')
    open()
    assert.ok(view.html.includes('RF')&&!view.html.includes('<script>')&&!view.html.includes('<img>'))
    view.cancel()
    assert.equal(n.solver,'Abaqus')
    assert.equal(count(),0)
  }
})

test('原厂编辑禁止覆盖和复制，浏览独立方案不改源配置',()=>{
  const {view,cfg,open,count}=setup()
  cfg.vendor.status='editing'
  const before=structuredClone(cfg)
  for(const mode of ['apply','copy']){
    open(mode)
    assert.match(view.html,/原厂编辑中/)
    assert.equal(view.ok,undefined)
    view.cancel()
  }
  open('select')
  view.ok()
  assert.equal(count(),1)
  assert.deepEqual(cfg,before)
})

test('确认时复核系统、工况、版本、两端字段和能力，变化后均拒绝',()=>{
  for (const mutate of [
    q=>q.view.s=structuredClone(q.view.s),q=>q.view.sys=()=>'sys2',
    q=>q.view.s.activeCase.analysis='case2',q=>q.part.rev='V2',
    q=>q.n.vtSnap='S2',q=>q.cfg.version++,q=>q.cfg.vendor.review.field='U',
    q=>q.next.nodes[1].v.force++,q=>q.next.mesh='M2',
    q=>q.view.s.enabled.Abaqus=false,q=>q.view.session.hasModels=true,
  ]) {
    const q=setup()
    q.open()
    mutate(q)
    q.view.ok()
    assert.equal(q.count(),0)
    assert.match(q.view.message,/重新核对/)
  }
})

test('实际 CAE 冻结不夹带其他软件的原厂字段，返回原方案可查看',async()=>{
  const {n,view}=setup()
  globalThis.window={VE:view}
  await import('../src/v1/cae.js')
  view.freezeAnalysis(n.id)
  const cfg=view.s.ceData.configs[view.s.cae[n.id].key]
  cfg.vendor={status:'returned',review:{field:'RF',memo:'原生副本'}}
  const before=structuredClone(cfg.vendor)
  const root=cfg.nodes.find(node=>node.id==='root').v
  for(const solver of ['Abaqus','CalculiX','Abaqus']){
    root.solver=solver
    const frozen=view.freezeAnalysis(n.id)
    assert.equal(frozen.solver,solver)
    assert.deepEqual(frozen.config.vendor,solver==='Abaqus'?before.review:undefined)
    assert.deepEqual(view.caeTemplate(n.id).vendor,frozen.config.vendor)
    assert.deepEqual(cfg.vendor,before)
  }
})
