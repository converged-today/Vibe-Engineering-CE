// 本机服务按归档字节复核摘要。浏览器另外核对回执、工况和回读列，不把算例参考当作原件。
import {same} from './mechanics-state.js'

const ids=['freeze_id','input_sha256','request_id','ticket_id','run_id','output_sha256']
const owner=['project_id','system_id','object_id','analysis_id','analysis','case_id']
const digest=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x)
const adapters={
  harmonic:['sdof-real-pair-v1','Hz N Re_m Im_m'],
  transient:['sdof-rk4-v1','time_s displacement_m velocity_m_s energy_j'],
  plastic:['bar-return-map-v1','step increment displacement_m stress_pa plastic_strain force_n residual_n converged'],
  buckling:['pinned-hermite-v1','mode factor shape scaled_rotation'],
  fatigue:['rainflow-miner-v1','from_pa to_pa count allowed_cycles'],
  steady_heat:['bar-four-elements-v1','m K'],
  transient_heat:['bar-heat-step-v1','time_s source_w_m3 temperature_k stored_j'],
  thermal_stress:['bar-expansion-v1','x_m temperature_k left_index right_index free_m fixed_m'],
}
export const identity=ticket=>Object.fromEntries(ids.map(k=>[k,ticket[k]]))
export function checkReceipt(ticket){
  if(!ticket||!digest(ticket.input_sha256)||!digest(ticket.output_sha256)||
     !['freeze','ticket','run'].every(k=>new RegExp('^'+k+'-[a-f0-9]{32}$').test(ticket[k+'_id']))||
     typeof ticket.request_id!=='string'||!/^\S{1,128}$/.test(ticket.request_id))
    throw Error('缺少完整的模拟运行身份或摘要。')
}

export function checkHistory(scope,tickets){
  if(!Array.isArray(tickets))throw Error('模拟票据清单缺失。')
  const seen=new Set()
  for(const ticket of tickets){
    checkReceipt(ticket)
    if(owner.some(k=>!scope[k]||scope[k]!==ticket.scope?.[k])||
       ['revision','snapshot_id'].some(k=>typeof ticket.scope[k]!=='string'))
      throw Error('模拟票据不属于当前工程、分析或工况。')
    for(const key of ['request_id','ticket_id','run_id']){
      const id=key+':'+ticket[key]
      if(seen.has(id))throw Error('模拟票据身份重复，无法唯一定位。')
      seen.add(id)
    }
  }
}

const near=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-10*Math.max(Math.abs(a),Math.abs(b),1e-25)
function bad(){throw Error('模拟原始输出与采样位置、单位或读数不符，未显示或导出。')}
function verifyRows(kind,p,r,raw){
  const rows=raw.samples
  const check=(expected,extra=()=>true)=>{
    if(!same(rows,expected)||!rows.every(extra))bad()
  }
  switch(kind){
    case 'harmonic':
      if(!same(p.frequencies_hz,r.curve.map(x=>x.frequency_hz)))bad()
      check(r.curve.map(x=>[x.frequency_hz,x.force_n,x.real_m,x.imag_m]),([hz,,x,y],i)=>{
        const point=r.curve[i]
        return near(point.omega_rad_s,2*Math.PI*hz)&&near(Math.hypot(x,y),point.amplitude_m)&&
          near(Math.atan2(y,x)*180/Math.PI,point.phase_deg)
      })
      break
    case 'transient':
      if(rows.length!==2*p.steps_per_period+1)bad()
      check(r.curve.map(x=>[x.time_s,x.displacement_m,x.velocity_m_s,x.energy_j]),
        ([t],i)=>near(t,r.dt_s*i))
      break
    case 'plastic':
      if(rows.length!==p.displacements_m.length*p.increments_per_step)bad()
      check(r.curve.map(x=>[x.step,x.increment,x.displacement_m,x.stress_pa,x.plastic_strain,x.force_n,x.residual_n,x.converged]),
        ([step,inc,u,,,,,ok],i)=>ok===true&&step===1+Math.floor(i/p.increments_per_step)&&
          inc===1+i%p.increments_per_step&&near(u/p.length_m,r.curve[i].strain))
      break
    case 'buckling':
      if(!same(raw.positions_m,r.positions_m)||r.positions_m.length!==p.elements+1||rows.length!==2||
        r.curve.length!==2||['load_version','prestress_version','prestress_pa'].some(k=>p[k]!==raw[k])||
        !rows.every(([mode,factor,shape,rotation],i)=>rotation.length===r.positions_m.length&&rotation.every(Number.isFinite)&&
          mode===i+1&&mode===r.curve[i].mode&&factor===r.curve[i].factor&&
          near(r.curve[i].critical_load_n,factor*p.reference_load_n)&&shape.length===r.positions_m.length&&same(shape,r.curve[i].shape)))bad()
      break
    case 'fatigue':
      if(!near(r.damage,r.cycles.reduce((sum,c)=>sum+c.damage,0))||
        !near(r.block_cycles,r.cycles.reduce((sum,c)=>sum+c.count,0))||
        (r.damage>0&&(!near(r.life_blocks,1/r.damage)||!near(r.life_cycles,r.block_cycles/r.damage)))||
        rows.length!==r.cycles.length||!rows.every(([a,b,count,n],i)=>{
        const c=r.cycles[i]
        return same([Math.min(a,b),Math.max(a,b),count,n],[c.min_pa,c.max_pa,c.count,c.allowed_cycles])&&
          near(c.range_pa,Math.abs(a-b))&&near(c.amplitude_pa,Math.abs(a-b)/2)&&near(c.mean_pa,(a+b)/2)&&near(c.damage,count/n)
      })||!same(raw.turns,(r.turning_points||[]).map(pt=>[pt.time_s,pt.stress_pa])))bad()
      break
    case 'steady_heat':
      if(rows.length!==5||r.field.unit!=='K'||r.field.axis!=='+x'||r.field.region!=='bar'||
         !same(raw.outward_w,[r.left_outward_w,r.right_outward_w])||raw.flux_x_w_m2!==r.flux_x_w_m2)bad()
      check(r.field.x_m.map((x,i)=>[x,r.field.temperature_k[i]]))
      break
    case 'transient_heat':{
      const decay=p.mode==='decay'
      if(!decay&&p.mode!=='adiabatic'||decay&&rows.length!==2*p.steps_per_half+1||
        !decay&&(!r.time_s.includes(p.switch_off_s)||r.time_s.at(-1)!==p.end_s))bad()
      check(r.time_s.map((t,i)=>decay?[t,r.quarter_k[i],r.center_k[i],r.three_quarter_k[i],r.energy_above_boundary_j[i]]:
        [t,r.source_w_m3[i],r.temperature_k[i],r.energy_above_initial_j[i]]),([t],i)=>i?t>rows[i-1][0]:t===0)
      break
    }
    case 'thermal_stress':
      if(rows.length!==p.elements+1||p.source.run_id!==p.run_id||p.source.time_s!==p.time_s||
        p.source.field.region!==p.region||p.source.field.unit!=='K'||p.source.field.axis!=='+x'||
        !['free','fixed'].every(k=>near(r[k].stress_x_pa,raw[k+'_force_n']/p.area_m2)))bad()
      check(r.x_m.map((x,i)=>[x,r.temperature_k[i],...r.source_indices[i],r.free.displacement_x_m[i],r.fixed.displacement_x_m[i]]))
  }
}

export function checkExtraction(scope,prior,record){
  checkHistory(scope,[prior])
  checkReceipt(record)
  if(record.source!=='simulation'||record.adoptable!==false||!same(identity(prior),identity(record))||
     !same(prior.scope,record.scope)||typeof record.prior!=='boolean'||!same(scope,prior.scope)&&!record.prior)
    throw Error('模拟回读的原工况或运行身份不匹配。')
  const {raw,params,observed:r,comparison}=record,kind=scope.analysis
  if(!Object.hasOwn(adapters,kind)||!digest(params?.binding_sha256)||params.units!=='SI'||
     params.adapter!==adapters[kind][0]||raw?.adapter!==params.adapter||raw.input_sha256!==record.input_sha256||
     raw.status!=='completed'||!Array.isArray(raw.samples)||r?.kind!==kind||!same(params.values,r.input)||
     r.revision!==1||!r.model||typeof comparison?.passed!=='boolean'||!Array.isArray(comparison.reasons)||
     !Array.isArray(comparison.differences))bad()
  const names=kind==='transient_heat'&&params.values.mode==='decay'?
    'time_s quarter_k center_k three_quarter_k stored_j':adapters[kind][1]
  if(!same(raw.columns,names.split(' '))||
     (['harmonic','transient','plastic','buckling'].includes(kind)?r.converged!==true:r.state!=='completed'))bad()
  try{verifyRows(kind,params.values,r,raw)}catch{bad()}
  return record
}
