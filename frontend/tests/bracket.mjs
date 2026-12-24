import assert from 'node:assert/strict'
import test from 'node:test'
import {bracketPlan,bracketVolume,bracketCommands,widthTarget} from '../src/v1/bracket.js'
import {attachRun,matchesReference,staticText,staticParent} from '../src/v1/statics-report.js'

const message={serviceId:'ce.codex.bracket',origin:{},serviceDigest:'1'.repeat(64),request_id:'example',
  text:'四孔双筋支架 · mm\n底板 200 × 120 × 10，通孔 Ø12，边距 18\n双筋 150 × 8 × 20，中心距 50\n说明'}
test('支架只由本机尺寸构造，拒绝孔筋相交、非法值、用户回显和其他服务',()=>{
  const p=bracketPlan(message),commands=bracketCommands(p)
  assert.equal(commands.filter(c=>c.params.operation==='cut').length,4)
  assert.equal(commands.filter(c=>c.params.operation==='join').length,2)
  assert.deepEqual(commands.filter(c=>c.command==='solid.cylinder').map(c=>c.params.base),
    [[-82,-42,-1],[-82,42,-1],[82,-42,-1],[82,42,-1]])
  assert.ok(Math.abs(bracketVolume(p)-283476.106579)<1e-6)
  for(const change of [{user:true},{serviceId:'test'},{text:message.text.replace('50','9999')},
    {text:message.text.replace('Ø12','Ø38')},{text:message.text.replace('8 ×','80 ×')},
    {text:message.text.replace('200','2;cmd')},{text:message.text.replace('18','1.2.3')}])
    assert.equal(bracketPlan({...message,...change}),null)
})

test('试改须匹配已保存源件、驱动值和草稿',()=>{
  const plan=bracketPlan({...message,text:'支架试改 · mm\n双筋宽度 8 → 10\n说明'})
  const metadata={source_sha256:'original',name:'双筋安装支架',edits:[],params:[{name:'ribWidth',unit:'mm',value:8}]}
  const model={source:{blob_sha256:'original'},records:[{metadata}],draft:{edits:[]}}
  const state={parametric:{active:'original',models:[model]}}
  assert.equal(widthTarget(state,plan),metadata)
  assert.equal(widthTarget(state,{...plan,before:7}),null)
  model.draft.edits.push({name:'ribWidth'})
  assert.equal(widthTarget(state,plan),null)
})

function fixture() {
  const v={mesh_id:'mesh',mesh:{blob_sha256:'mh'},topology:{blob_sha256:'th'}}
  const node={id:'part',rev:'V1',parametricRevision:{rev:'R01',step_sha256:'sh'},
    stepMesh:{source:{blob_sha256:'sh'},versions:[v]}}
  const job={job_id:'job',run_id:'run',input_sha256:'input',results:{frd_sha256:'frd'},
    model:{mesh_id:'mesh',mesh_sha256:'mh',topology_sha256:'th',model_id:'model'}}
  const view={s:{nodes:[node],edges:[]},session:{flush:async()=>true},save(){},uid:()=> 'analysis'}
  return {view,node,job,v}
}

test('静力结果按原网格挂接，拒绝重复、错场和来源歧义',async()=>{
  const {view,node,job,v}=fixture()
  const link=await attachRun(view,job)
  assert.equal(link.value,'')
  assert.equal(await attachRun(view,job),link)
  assert.equal(view.s.edges.length,1)
  assert.ok(matchesReference(view.s.nodes,link,job))
  assert.ok(!matchesReference(view.s.nodes,link,{...job,results:{frd_sha256:'other'}}))
  assert.equal(staticParent([node,node],job.model),null)
  v.topology.blob_sha256='other'
  assert.ok(!matchesReference(view.s.nodes,link,job))
})

test('保存失败回滚关联，报告不读取其他工况',async()=>{
  const {view,job}=fixture()
  view.session.flush=async()=>false
  await assert.rejects(attachRun(view,job),/未保存/)
  assert.equal(view.s.nodes.length,1)
  assert.equal(view.s.edges.length,0)
  job.model.settings={young_mpa:70000,poisson:.33,loads:[],support_faces:[7]}
  Object.assign(job.results,{applied_n:[0,0,-10],reaction_n:[0,0,10],balance_error:0,
    strain_energy_j:.01,max_displacement_mm:.123,max_mises_mpa:10})
  const text=staticText(job,null)
  assert.match(text,/最大位移   0.123 mm/)
  assert.match(text,/FRD SHA-256\nfrd$/)
})
