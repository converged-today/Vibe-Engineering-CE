// 第 04、12 章 AC-044–052。合成回执测试，不读取工程或调用求解器。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {pointSeries,readingPair,samples} from '../src/v1/trial-points.js'
import {curveChoices} from '../src/v1/trial-curves.js'
import {checkHistory,checkExtraction} from '../src/v1/trial-evidence.js'

const hash=i=>String(i).repeat(64)
const id=(key,i)=>key+'-'+String(i).repeat(32)
const base={project_id:'p',system_id:'sys',object_id:'part',analysis_id:'analysis',case_id:'c',revision:'V1',snapshot_id:'snap'}
function record(i,kind='harmonic'){
  const values={frequencies_hz:[10,20]}
  const observed={kind,input:values,model:'测试模型',converged:true,revision:1,curve:values.frequencies_hz.map(f=>({
    frequency_hz:f,force_n:2,real_m:0,imag_m:-1,amplitude_m:1,phase_deg:-90,omega_rad_s:2*Math.PI*f}))}
  const params={values,units:'SI',binding_sha256:hash(7),adapter:'sdof-real-pair-v1'}
  return {source:'simulation',adoptable:false,prior:false,scope:{...base,analysis:kind},input_sha256:hash(1),
    output_sha256:hash(i),request_id:id('request',i),freeze_id:id('freeze',1),run_id:id('run',i),ticket_id:id('ticket',i),
    params,observed,comparison:{passed:true,reasons:[],differences:[]},
    raw:{columns:['Hz','N','Re_m','Im_m'],samples:[[10,2,0,-1],[20,2,0,-1]],status:'completed',
      adapter:params.adapter,input_sha256:hash(1)}}
}

test('模拟归档按原件和完整工况读取，允许同一冻结件分票据重跑，拒绝异系统和错版',()=>{
  const a=record(1),b=record(2)
  checkHistory(a.scope,[a,b])
  checkExtraction(a.scope,a,structuredClone(a))
  for(const change of [r=>r.scope.system_id='copy',r=>r.scope.case_id='other',r=>r.scope.revision='V2',
    r=>r.ticket_id=b.ticket_id,r=>r.run_id=b.run_id,r=>r.source='production',r=>r.adoptable=true,
    r=>r.params.units='mm',r=>r.raw.status='failed',r=>r.raw.samples.pop(),r=>r.raw.columns.reverse(),
    r=>r.raw.samples[1][2]=1,r=>r.observed.curve[1].amplitude_m=7,r=>r.observed.curve[0].phase_deg=90]){
    const copy=structuredClone(a)
    change(copy)
    assert.throws(()=>checkExtraction(a.scope,a,copy))
  }
  assert.throws(()=>checkHistory(a.scope,[a,{...b,request_id:a.request_id}]),/重复/)
  assert.throws(()=>checkHistory({...a.scope,system_id:'s2'},[a]))
  assert.throws(()=>checkExtraction({...a.scope,snapshot_id:'new'},a,a))
  checkExtraction({...a.scope,snapshot_id:'new'},a,{...a,prior:true})
})

test('曲线与 CSV 原值按采样顺序，差值使用 B−A 和折回相位，导出逐行带两份来源',()=>{
  const a=record(1),b=record(2)
  a.observed.curve[0].phase_deg=179
  b.observed.curve[0].phase_deg=-179
  b.observed.curve[0].real_m=.123456789012345
  const pair=readingPair(a,b)
  assert.equal(pair.delta[0].at(-1),2)
  assert.equal(readingPair(b,a).delta[0].at(-1),-2)
  const [header,row]=pair.csv().split('\r\n').map(line=>line.split(','))
  assert.equal(header.length,row.length)
  assert.equal(row[header.indexOf('delta_real_m')],'0.123456789012345')
  for(const [index,r] of [a,b].entries()){
    for(const k of ['ticket_id','run_id','input_sha256','output_sha256'])
      assert.equal(row[header.indexOf(k+'_'+(index?'b':'a'))],r[k])
  }
  assert.equal(samples(a,String).csv().split('\r\n')[1].split(',').at(-1),'179')
  for(const change of [r=>r.scope.revision='V2',r=>r.params.binding_sha256=hash(4),r=>r.comparison.passed=false,
    r=>r.observed.curve.reverse(),r=>r.observed.curve.pop()]){
    const other=structuredClone(b)
    change(other)
    assert.equal(readingPair(a,other).csv,undefined)
  }
  for(const change of [r=>r.run_id=a.run_id,r=>r.scope.case_id='other',r=>r.source='engineering']){
    const other=structuredClone(b)
    change(other)
    assert.throws(()=>readingPair(a,other))
  }
})

test('屈曲逐阶显示不跨阶连线，模态未配对只并列',()=>{
  const a=record(1,'buckling'),b=record(2,'buckling')
  for(const r of [a,b]){
    r.observed.positions_m=[0,1,2]
    r.observed.curve=[1,2].map(mode=>({mode,factor:mode,critical_load_n:100*mode,shape:[0,mode,0]}))
  }
  for(const r of [a,b])r.raw.samples=r.observed.curve.map(m=>[m.mode,m.factor,m.shape,[1,0,-1]])
  const withRaw=curveChoices('buckling',samples(a,String))
  assert.deepEqual(withRaw.map(c=>[c.mode,c.field]),[[1,'shape'],[1,'scaled_rotation'],[2,'shape'],[2,'scaled_rotation']])
  assert.deepEqual(withRaw[1].rows.map(r=>r.at(-2)),[1,0,-1])
  const modes=curveChoices('buckling',pointSeries(a.observed))
  assert.deepEqual(modes.map(c=>c.mode),[1,2])
  assert.deepEqual(modes[1].rows.map(row=>row.at(-1)),[0,2,0])
  assert.match(readingPair(a,b).reason,/配对/)
})

test('热应力映射下标不求差，更换热场来源不得叠加，缺时刻不补零',()=>{
  const a=record(1,'thermal_stress'),b=record(2,'thermal_stress')
  for(const r of [a,b]){
    r.params.values.source={run_id:'heat'}
    Object.assign(r.observed,{x_m:[0,1],temperature_k:[300,310],source_indices:[[0,1],[0,1]],
      free:{displacement_x_m:[0,.01],stress_x_pa:0},fixed:{displacement_x_m:[0,0],stress_x_pa:-100}})
  }
  assert.doesNotMatch(readingPair(a,b).csv(),/index/)
  b.params.values.source.run_id='changed'
  assert.match(readingPair(a,b).reason,/温度场/)
  assert.throws(()=>pointSeries({kind:'transient_heat',time_s:[0,1],temperature_k:[300],source_w_m3:[1,1],
    energy_above_initial_j:[0,3]}),/数量/)
})

test('非线性应变路径变化时不使用 A 的应变轴套用 B，疲劳按计数次序累加损伤',()=>{
  const a=record(1,'plastic'),b=record(2,'plastic')
  for(const r of [a,b])r.observed.curve=[{step:1,increment:1,displacement_m:.01,strain:.02,stress_pa:5,
    force_n:10,plastic_strain:0,residual_n:0}]
  b.observed.curve[0].strain=.03
  assert.match(readingPair(a,b).reason,/应变路径/)
  const cycles=[.2,.3].map((damage,i)=>({min_pa:-2,max_pa:2,range_pa:4,amplitude_pa:2,mean_pa:0,
    count:i+1,allowed_cycles:(i+1)/damage,damage}))
  const result=pointSeries({kind:'fatigue',cycles})
  assert.equal(result.fields.at(-1),'cumulative_damage')
  assert.deepEqual(result.rows.map(row=>row.at(-1)),[.2,.5])
})
