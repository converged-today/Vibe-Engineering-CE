// 第 04、12 章。比较只使用两次回读原值，不插值，不给缺失采样点补值。
import {same} from './mechanics-state.js'

const extra={
  free_m:'自由端工况位移（m）',fixed_m:'约束工况位移（m）',free_pa:'自由端工况应力（Pa）',
  fixed_pa:'约束工况应力（Pa）',left_index:'热场左节点下标',right_index:'热场右节点下标',
  position_m:'轴向坐标（m）',shape:'归一化横移',scaled_rotation:'缩放转角（原始无量纲值）',
  sequence:'载荷段',cumulative_damage:'按计数次序累加的损伤'
}
export function pointSeries(r,raw){
  const series=(fields,rows,axes=1)=>{
    if((!rows.length&&r.kind!=='fatigue')||rows.some(row=>row.length!==fields.length||!row.every(Number.isFinite)))
      throw Error('模拟采样点不完整。')
    return {fields,rows,axes}
  }
  const curve=(fields,axes)=>series(fields,r.curve.map(row=>fields.map(k=>row[k])),axes)
  const columns=(object,fields)=>{
    const n=object[fields[0]].length
    if(!fields.every(k=>object[k]?.length===n))throw Error('各列采样点数量不符。')
    return series(fields,object[fields[0]].map((_,i)=>fields.map(k=>object[k][i])))
  }
  switch(r.kind){
    case 'harmonic':return curve(['frequency_hz','force_n','real_m','imag_m','amplitude_m','phase_deg'])
    case 'transient':return curve(['time_s','displacement_m','velocity_m_s','energy_j'])
    case 'plastic':return curve(['step','increment','displacement_m','strain','stress_pa','force_n','plastic_strain','residual_n'],2)
    case 'buckling':{
      const extra=raw?['scaled_rotation']:[]
      return series(['mode','position_m','factor','critical_load_n',...extra,'shape'],r.curve.flatMap((mode,j)=>
        r.positions_m.map((x,i)=>[mode.mode,x,mode.factor,mode.critical_load_n,
          ...(raw?[raw.samples[j][3][i]]:[]),mode.shape[i]])),2)
    }
    case 'fatigue':{
      const fields=['min_pa','max_pa','range_pa','amplitude_pa','mean_pa','count','allowed_cycles','damage']
      let total=0
      return series(['sequence',...fields,'cumulative_damage'],r.cycles.map((cycle,i)=>{
        total+=cycle.damage
        return [i+1,...fields.map(k=>cycle[k]),total]
      }),4)
    }
    case 'steady_heat':return columns(r.field,['x_m','temperature_k'])
    case 'transient_heat':return columns(r,r.center_k?
      ['time_s','quarter_k','center_k','three_quarter_k','energy_above_boundary_j']:
      ['time_s','source_w_m3','temperature_k','energy_above_initial_j'])
    case 'thermal_stress':
      return series(['x_m','temperature_k','left_index','right_index','free_m','fixed_m','free_pa','fixed_pa'],
        r.x_m.map((x,i)=>[x,r.temperature_k[i],...r.source_indices[i],r.free.displacement_x_m[i],
          r.fixed.displacement_x_m[i],r.free.stress_x_pa,r.fixed.stress_x_pa]))
    default:throw Error('未识别的读数类型。')
  }
}

export const header=(label,k)=>extra[k]||label(k)
function grid(columns,rows){
  return '<div class="vs-table" style="max-height:270px;overflow:auto;overflow-wrap:anywhere"><table><thead><tr>'+
    columns.map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody>'+
    rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
export function samples(record,label){
  const {fields,rows}=pointSeries(record.observed,record.raw)
  const table=rows.length?'<details><summary>逐点读数 · '+rows.length+' 点</summary>'+
    grid(fields.map(k=>header(label,k)),rows)+'</details>':'<p>没有可计数的循环，保留原始历程。</p>'
  const csv=()=>[['source','run_id','input_sha256','output_sha256',...fields],
    ...rows.map(row=>[record.source,record.run_id,record.input_sha256,record.output_sha256,...row])]
    .map(row=>row.join(',')).join('\r\n')+'\r\n'
  return {table,csv,fields,rows}
}

function difference(key,a,b){
  const delta=b-a
  if(key==='phase_deg')return delta>180?delta-360:delta< -180?delta+360:delta
  return delta
}

export function readingPair(a,b){
  if(['run_id','request_id','ticket_id'].some(k=>!a[k]||!b[k]||a[k]===b[k])||
    !['simulation','validation'].includes(a.source)||a.source!==b.source||
    ![a,b].every(r=>r.adoptable===false&&r.params.units==='SI'&&
      r.observed.kind===r.scope.analysis&&same(r.params.values,r.observed.input))||
    ['project_id','system_id','object_id','analysis_id','case_id','analysis'].some(k=>!a.scope[k]||a.scope[k]!==b.scope[k]))
    throw Error('请选择同一工况和来源下的两次不同运行。')
  const x=pointSeries(a.observed,a.raw),y=pointSeries(b.observed,b.raw)
  const l=a.params.values,r=b.params.values,kind=a.observed.kind
  let reason=''
  if(!same(a.scope,b.scope)||a.params.binding_sha256!==b.params.binding_sha256||a.params.adapter!==b.params.adapter||
    a.observed.model!==b.observed.model)reason='来源、模型或版本不一致'
  else if(!a.comparison.passed||!b.comparison.passed)reason='至少一条记录未通过算例核对'
  else if(kind==='buckling')reason='屈曲振型尚未独立配对，不能按阶号直接相减'
  else if(kind==='plastic'&&!same(x.rows.map(row=>row[3]),y.rows.map(row=>row[3])))
    reason='应变路径不同'
  else if(kind==='thermal_stress'&&(!same(l.source,r.source)||!same(a.observed.source_indices,b.observed.source_indices)))
    reason='温度场来源或映射不同'
  else if(kind==='fatigue'&&(a.observed.counting!==b.observed.counting||l.sn_revision!==r.sn_revision||
    !same(l.sn_curve,r.sn_curve)))reason='计数口径或 S-N 曲线不同'
  else if(!same(x.fields,y.fields)||!x.rows.length||x.rows.length!==y.rows.length||
    !x.rows.every((row,i)=>row.slice(0,x.axes).every((v,j)=>v===y.rows[i][j])))reason='采样点或模式无法对齐'
  if(reason)return {x,y,reason}
  // 插值来源下标是标识，不能当作物理量相减。
  const indices=x.fields.map((_,i)=>i).filter(i=>!x.fields[i].endsWith('_index'))
  const fields=indices.map(i=>x.fields[i])
  const delta=x.rows.map((row,i)=>indices.map(j=>j<x.axes?row[j]:difference(x.fields[j],row[j],y.rows[i][j])))
  const csv=()=>{
    const origins=['run_id','ticket_id','input_sha256','output_sha256']
    const columns=['source',...['a','b'].flatMap(side=>origins.map(key=>key+'_'+side)),
      ...fields.flatMap((k,j)=>j<x.axes?[k]:['a_'+k,'b_'+k,'delta_'+k])]
    const prefix=[a.source,...[a,b].flatMap(record=>origins.map(key=>record[key]))]
    return [columns,...delta.map((row,i)=>[...prefix,...row.flatMap((d,j)=>j<x.axes?[d]:
      [x.rows[i][indices[j]],y.rows[i][indices[j]],d])])].map(row=>row.join(',')).join('\r\n')+'\r\n'
  }
  return {x,y,fields,delta,csv}
}

export function compareReadings(a,b,label,E,pair=readingPair(a,b)){
  const {x,y,fields,delta,reason}=pair
  const l=a.params.values,r=b.params.values
  const show=v=>v===undefined?'缺失':E(JSON.stringify(v))
  const changes=[...new Set([...Object.keys(l),...Object.keys(r)])].filter(k=>!same(l[k],r[k]))
    .map(k=>[label(k),show(l[k]),show(r[k])])
  const info='<h4>两次'+(a.source==='validation'?'实算':'模拟')+' · 只读</h4>'+[a,b].map((r,i)=>'<p>'+(i?'B':'A')+'　'+E(r.run_id)+' · '+E(r.scope.revision)+
    '<br>票据 '+E(r.ticket_id)+'<br>输入 '+E(r.input_sha256)+'<br>输出 '+E(r.output_sha256)+'</p>').join('')+
    (changes.length?grid(['变更输入','A','B'],changes):'<p>两次模型参数相同。</p>')
  if(reason)
    return info+'<p>'+reason+'。仅并列展示，不计算差值。</p>'+
      [x,y].map(({fields,rows},i)=>'<details><summary>'+(i?'B':'A')+' · '+rows.length+' 点</summary>'+
        grid(fields.map(k=>header(label,k)),rows)+'</details>').join('')
  const columns=fields.map((k,j)=>(j<x.axes?'':'Δ ')+header(label,k))
  return info+'<p>逐点差值 Δ = B − A。沿用原采样顺序，不做插值。'+
    (a.observed.kind==='harmonic'?'相位差折回 −180° 至 180°。':'')+'</p>'+grid(columns,delta)
}
