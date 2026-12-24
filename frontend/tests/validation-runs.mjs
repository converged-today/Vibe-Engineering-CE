import test from 'node:test'
import assert from 'node:assert/strict'
import {checkedResult,spectrum,validationRows} from '../src/v1/validation-runs.js'
import {readingPair,samples} from '../src/v1/trial-points.js'

const scope={project_id:'p',system_id:'s',object_id:'part',analysis_id:'a',
  analysis:'harmonic',case_id:'fixed',revision:'V1',snapshot_id:'snap'}
const hash=char=>char.repeat(64)
function record(char='a'){
  const id=char.repeat(32),values={frequencies_hz:[2.5,5]}
  return {
    scope:{...scope},source:'validation',adoptable:false,prior:false,status:'completed',passed:true,
    job_id:'job-'+id,ticket_id:'ticket-'+id,run_id:'run-'+id,freeze_id:'freeze-'+id,
    request_id:id,input_sha256:hash('1'),output_sha256:hash('2'),solver_sha256:hash('3'),
    files:{'mod.inp':hash('4'),'mod.dat':hash('5'),'mod.frd':hash('6'),'ccx.log':hash('7')},
    params:{adapter:'ccx-2.24-harmonic-v1',values,units:'SI',solver_sha256:hash('3'),
      binding_sha256:hash('8'),deck_sha256:hash('4')},
    comparison:{passed:true,reasons:[],differences:[]},
    observed:{kind:'harmonic',revision:1,model:'oscillator',input:values,converged:true,
      curve:values.frequencies_hz.map(frequency_hz=>({
        frequency_hz,real_m:1,imag_m:0,amplitude_m:1,phase_deg:0,force_n:10
      }))}
  }
}

test('核对实算身份、来源、原件与求解器，旧版只读',()=>{
  const job=record()
  assert.deepEqual(checkedResult(scope,job,record()),job)
  for(const change of [
    r=>r.scope.project_id='other',r=>r.job_id=record('b').job_id,r=>r.params.solver_sha256=hash('0'),
    r=>r.source='simulation',r=>r.adoptable=true,r=>r.files['mod.dat']=hash('9'),
    r=>delete r.files['mod.frd'],r=>r.params.units='mm',r=>r.passed=false,
  ]){
    const r=record()
    change(r)
    assert.throws(()=>checkedResult(scope,job,r))
  }
  const current={...scope,revision:'V2'}
  assert.throws(()=>checkedResult(current,job,record()))
  assert.ok(checkedResult(current,job,{...record(),prior:true}).prior)
})

test('拒绝截断、换位、缺列、未收敛或非有限采样值',()=>{
  const job=record()
  for(const change of [
    r=>r.curve.pop(),r=>r.curve.reverse(),r=>delete r.curve[1].real_m,
    r=>r.curve[0].phase_deg=NaN,r=>r.curve[0].amplitude_m=2,r=>r.converged=false
  ]){
    const result=record()
    change(result.observed)
    assert.throws(()=>checkedResult(scope,job,result))
  }
})

test('排队只能撤销，已完成才能提取，重复身份阻断',()=>{
  const queued={...record(),status:'queued',run_id:null,output_sha256:null}
  const rows=validationRows(scope,[queued,record('b')],String)
  assert.match(rows,/data-withdraw="0"/)
  assert.doesNotMatch(rows,/data-extract="0"/)
  assert.match(rows,/data-extract="1"/)
  assert.throws(()=>validationRows(scope,[queued,{...record('b'),request_id:queued.request_id}],String))
  assert.throws(()=>validationRows(scope,[{...queued,run_id:record().run_id}],String))
})

test('实算导出保留来源与运行号，不与模拟混用',()=>{
  const a=record(),b=record('b')
  assert.match(samples(a,String).csv(),/\r\nvalidation,run-a/)
  assert.match(readingPair(a,b).csv(),/\r\nvalidation,run-a/)
  assert.throws(()=>readingPair(a,{...b,source:'simulation'}))
  assert.throws(()=>readingPair(a,{...b,scope:{...scope,case_id:'other'}}))
})

test('疲劳 CSV 只接受明确的单位、两列数值、严格递增的时间和有限行数',()=>{
  assert.deepEqual(spectrum('\uFEFFtime_s,stress_pa\r\n0,1e8\r\n0.5,-1e8\r\n'),[[0,1e8],[.5,-1e8]])
  assert.throws(()=>spectrum('s,MPa\n0,1\n1,2'))
  for(const rows of ['0,1','0,1\n0,2','0,1\n1,2,3','-1,0\n0,1','0,1\n1,1e333',
    '0,1\n1,','0,1\n1,=A1',Array.from({length:1025},(_,i)=>i+',2').join('\n')])
    assert.throws(()=>spectrum('time_s,stress_pa\n'+rows))
})
