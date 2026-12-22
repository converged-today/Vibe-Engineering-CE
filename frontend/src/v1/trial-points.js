// 第 04、12 章。比较只使用两次回读原值，不插值，不给缺失采样点补值。
import {same} from './mechanics-state.js'

const extra={
  free_m:'自由端工况位移（m）',fixed_m:'约束工况位移（m）',free_pa:'自由端工况应力（Pa）',
  fixed_pa:'约束工况应力（Pa）',left_index:'热场左节点下标',right_index:'热场右节点下标',
  position_m:'轴向坐标（m）',shape:'归一化横移',sequence:'载荷段'
}
export function pointSeries(r){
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
    case 'buckling':
      return series(['mode','position_m','factor','critical_load_n','shape'],r.curve.flatMap(mode=>
        r.positions_m.map((x,i)=>[mode.mode,x,mode.factor,mode.critical_load_n,mode.shape[i]])),2)
    case 'fatigue':{
      const fields=['min_pa','max_pa','range_pa','amplitude_pa','mean_pa','count','allowed_cycles','damage']
      return series(['sequence',...fields],r.cycles.map((cycle,i)=>[i+1,...fields.map(k=>cycle[k])]),4)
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

const header=(label,k)=>extra[k]||label(k)
function grid(columns,rows){
  return '<div class="vs-table" style="max-height:270px;overflow:auto;overflow-wrap:anywhere"><table><thead><tr>'+
    columns.map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody>'+
    rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
}
export function samples(record,label){
  const {fields,rows}=pointSeries(record.observed)
  const table=rows.length?'<details><summary>逐点读数 · '+rows.length+' 点</summary>'+
    grid(fields.map(k=>header(label,k)),rows)+'</details>':'<p>没有可计数的循环，保留原始历程。</p>'
  const csv=()=>[['source','run_id','input_sha256','output_sha256',...fields],
    ...rows.map(row=>['simulation',record.run_id,record.input_sha256,record.output_sha256,...row])]
    .map(row=>row.join(',')).join('\r\n')+'\r\n'
  return {table,csv}
}

export function compareReadings(a,b,label,E){
  if(a.run_id===b.run_id||a.observed.kind!==b.observed.kind||
    ['project_id','system_id','object_id','analysis_id','case_id'].some(k=>a.scope[k]!==b.scope[k]))
    throw Error('请选择同一工况下的两次不同模拟。')
  const x=pointSeries(a.observed),y=pointSeries(b.observed)
  const l=a.params.values,r=b.params.values
  const show=v=>v===undefined?'缺失':E(JSON.stringify(v))
  const changes=[...new Set([...Object.keys(l),...Object.keys(r)])].filter(k=>!same(l[k],r[k]))
    .map(k=>[label(k),show(l[k]),show(r[k])])
  const info='<h4>两次模拟 · 只读</h4><p>A　'+E(a.run_id)+'<br>B　'+E(b.run_id)+'</p>'+
    (changes.length?grid(['变更输入','A','B'],changes):'<p>两次模型参数相同。</p>')
  if(!same(a.scope,b.scope)||a.params.binding_sha256!==b.params.binding_sha256||
    a.params.adapter!==b.params.adapter||!same(x.fields,y.fields)||!x.rows.length||x.rows.length!==y.rows.length||
    !x.rows.every((row,i)=>row.slice(0,x.axes).every((v,j)=>v===y.rows[i][j]))||
    (a.observed.kind==='thermal_stress'&&!same(a.observed.source_indices,b.observed.source_indices)))
    return info+'<p>来源、版本、模式或采样位置无法对齐。仅并列展示，不计算差值。</p>'+
      [x,y].map(({fields,rows},i)=>'<details><summary>'+(i?'B':'A')+' · '+rows.length+' 点</summary>'+
        grid(fields.map(k=>header(label,k)),rows)+'</details>').join('')
  const columns=x.fields.map((k,j)=>(j<x.axes?'':'Δ ')+header(label,k))
  const delta=x.rows.map((row,i)=>row.map((v,j)=>j<x.axes?v:y.rows[i][j]-v))
  return info+'<p>逐点差值 Δ = B − A。沿用原采样顺序，不做插值或模态配对。</p>'+grid(columns,delta)
}
