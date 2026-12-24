// 实算列表会出现未领取票据。只有终态原件通过核验后才允许绘图或导出。
import {same} from './mechanics-state.js'
import {checkHistory,identity} from './trial-evidence.js'
import {pointSeries} from './trial-points.js'

const states={queued:'排队中',running:'计算中',completed:'已完成',failed:'失败',cancelled:'已撤销',unverified:'待核实'}
const digest=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value)
const owner=['project_id','system_id','object_id','analysis_id','analysis','case_id']

export function checkValidation(scope,job){
  if(!Object.hasOwn(states,job?.status)||!digest(job.input_sha256)||
     !['job','ticket','freeze'].every(k=>new RegExp('^'+k+'-[0-9a-f]{32}$').test(job[k+'_id']))||
     (scope.analysis==='fatigue'?job.solver_sha256!==null:!digest(job.solver_sha256))||
     owner.some(k=>!scope[k]||job.scope?.[k]!==scope[k])||
     typeof job.request_id!=='string'||!/^[!-~]{1,128}$/.test(job.request_id)||
     (job.run_id!==null&&!/^run-[0-9a-f]{32}$/.test(job.run_id))||
     (job.status==='queued'&&job.run_id!==null)||
     (job.status==='running'&&!job.run_id)||
     (job.status!=='completed'&&job.output_sha256!==null))throw Error('算例票据与当前工况不符。')
  if(job.status==='completed')checkHistory(scope,[job])
}

const near=(a,b)=>Number.isFinite(a)&&Number.isFinite(b)&&Math.abs(a-b)<=1e-10*Math.max(Math.abs(a),Math.abs(b),1e-25)
function checkSamples(r){
  const p=r.input
  pointSeries(r)
  const regular=(xs,n)=>xs.length===n+1&&xs.every((x,i)=>near(x,p.length_m*i/n))
  switch(r.kind){
    case 'harmonic':
      return same(r.curve.map(x=>x.frequency_hz),p.frequencies_hz)&&
        r.curve.every(x=>near(x.amplitude_m,Math.hypot(x.real_m,x.imag_m)))
    case 'transient':{
      const dt=2*Math.PI*Math.sqrt(p.mass_kg/p.stiffness_n_m)/p.steps_per_period
      return r.curve.length===2*p.steps_per_period+1&&near(r.dt_s,dt)&&
        r.curve.every((x,i)=>near(x.time_s,dt*i))
    }
    case 'plastic':{
      // 第二步的屈服点可能单独占用一个增量。
      const n=p.increments_per_step,counts=[0,0,0]
      return r.curve.every((x,i)=>x.converged===true&&[1,2,3].includes(x.step)&&
        (!i||x.step>=r.curve[i-1].step)&&x.increment===++counts[x.step-1])&&
        counts[0]===n&&[n,n+1].includes(counts[1])&&counts[2]===n
    }
    case 'buckling':
      return regular(r.positions_m,p.elements)&&r.curve.length===2&&
        r.curve.every((x,i)=>x.mode===i+1&&x.shape.length===r.positions_m.length&&
          near(x.critical_load_n,x.factor*p.reference_load_n))
    case 'fatigue':
      return near(r.damage,r.cycles.reduce((total,c)=>total+c.damage,0))&&
        near(r.block_cycles,r.cycles.reduce((total,c)=>total+c.count,0))&&
        r.cycles.every(c=>near(c.damage,c.count/c.allowed_cycles))
    case 'steady_heat':
      return r.field.unit==='K'&&r.field.axis==='+x'&&r.field.region==='bar'&&regular(r.field.x_m,4)
    case 'transient_heat':{
      const ts=r.time_s
      if(!ts.every((t,i)=>i?t>ts[i-1]:t===0))return false
      if(p.mode==='decay')return ts.length===2*p.steps_per_half+1&&ts.every((t,i)=>near(t,i*r.step_s))
      return p.mode==='adiabatic'&&ts.includes(p.switch_off_s)&&ts.at(-1)===p.end_s&&
        ts.slice(1).every((t,i)=>near(t,Math.min(ts[i]+p.step_s,ts[i]<p.switch_off_s?p.switch_off_s:p.end_s)))
    }
    case 'thermal_stress':
      return regular(r.x_m,p.elements)&&p.source.run_id===p.run_id&&p.time_s===0&&p.source.time_s===0&&
        p.source.field.region===p.region&&p.source.field.unit==='K'&&p.source.field.axis==='+x'&&
        r.source_indices.every(([a,b],i)=>Number.isInteger(a)&&Number.isInteger(b)&&b===a+1&&
          p.source.field.x_m[a]<=r.x_m[i]&&r.x_m[i]<=p.source.field.x_m[b])
    default:return false
  }
}

export function checkedResult(scope,job,result){
  checkValidation(scope,job)
  checkValidation(scope,result)
  const {observed:r,files,params,comparison}=result
  const kind=scope.analysis,fatigue=kind==='fatigue'
  const names=fatigue?['spectrum.json','cycles.json']:['mod.inp','mod.dat','mod.frd','ccx.log']
  if(kind==='plastic')names.push('mod.sta')
  if(result.source!=='validation'||result.adoptable!==false||result.status!=='completed'||job.status!=='completed'||
      !same(identity(job),identity(result))||!same(job.scope,result.scope)||job.job_id!==result.job_id||
      !same(job.files,files)||names.some(k=>!digest(files?.[k]))||
      params?.deck_sha256!==files[names[0]]||params.units!=='SI'||!digest(params.binding_sha256)||
      params.solver_sha256!==job.solver_sha256||params.solver_sha256!==result.solver_sha256||
      params.adapter!==(fatigue?'miner-uniaxial-v1':'ccx-2.24-'+kind+'-v1')||
      typeof result.prior!=='boolean'||(!same(scope,result.scope)&&!result.prior)||
      !r||r.kind!==kind||!same(r.input,params.values)||r.revision!==1||
      (['harmonic','transient','plastic','buckling'].includes(kind)?r.converged!==true:r.state!=='completed')||
      typeof comparison?.passed!=='boolean'||comparison.passed!==job.passed||
      result.passed!==job.passed||
      !Array.isArray(comparison.differences)||!Array.isArray(comparison.reasons)||
      (kind==='thermal_stress'&&(params.upstream?.run_id!==r.input.run_id||
        params.upstream.scope?.analysis!=='steady_heat'||
        ['project_id','system_id','object_id','revision','snapshot_id'].some(k=>params.upstream.scope[k]!==result.scope[k]))))
    throw Error('实算输入、原始文件或运行身份不符，已拒绝显示。')
  try{if(checkSamples(r))return result}catch{}
  throw Error('实算采样点、位置或读数不符，已拒绝显示。')
}

export function validationRows(scope,tickets,E){
  if(!Array.isArray(tickets))throw Error('算例票据清单缺失。')
  const seen=new Set()
  return tickets.map((job,i)=>{
    checkValidation(scope,job)
    for(const key of ['ticket_id','job_id','request_id','run_id']){
      if(job[key]===null)continue
      const id=key+':'+job[key]
      if(seen.has(id))throw Error('算例票据重复。')
      seen.add(id)
    }
    const action=job.status==='completed'?'<button data-extract="'+i+'">提取并核对</button>':
      job.status==='queued'?'<button data-withdraw="'+i+'">撤销排队</button>':''
    return '<div class="ce-row"><span><b>'+states[job.status]+'</b> · '+E(job.scope.revision||'未编号')+
      ' · '+E(job.run_id||job.ticket_id)+'<br>'+E(job.message||job.submitted_at)+'</span>'+action+'</div>'
  }).join('')||'<p>当前工况还没有算例实算票据。</p>'
}

export function bindThermalSources(form,sources,fill,E){
  const control=form.querySelector('[data-heat-source]')
  control.innerHTML='<option value="">选择同一设计的稳态传热运行</option>'+sources.map(({source},i)=>
    '<option value="'+i+'">'+E(source.run_id)+' · '+E(source.field.temperature_k[0])+' → '+
      E(source.field.temperature_k.at(-1))+' K</option>').join('')
  if(!sources.length)control.options[0].textContent='请先在同一零件下完成稳态传热实算并通过核验'
  control.onchange=()=>{
    if(control.value===''){fill(null);return}
    const {source}=sources[Number(control.value)]
    fill(source)
  }
}

export function spectrum(text){
  const lines=text.trim().split(/\r?\n/)
  if(lines.shift()!=='time_s,stress_pa'||lines.length<2||lines.length>1024)
    throw Error('请使用表头 time_s,stress_pa，提供 2 至 1024 行以秒和 Pa 表示的单轴历程。')
  let last=-1
  return lines.map((line,i)=>{
    const pair=line.split(',').map(x=>x.trim())
    if(pair.length!==2||pair.some(s=>!/^[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?$/i.test(s)||!Number.isFinite(Number(s))))
      throw Error('第 '+(i+2)+' 行的时间或应力无效。')
    const [time,stress]=pair.map(Number)
    if(time<0||time<=last||time>1e12||Math.abs(stress)>1e12)
      throw Error('第 '+(i+2)+' 行超出范围或时间未严格递增。')
    last=time
    return [time,stress]
  })
}
