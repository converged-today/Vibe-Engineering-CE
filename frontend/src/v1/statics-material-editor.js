import {axes,fields} from './mechanics-fields.js'
import {assigned,hasCurve,gravityError,temperatureError} from './statics-materials.js'

const number=x=>x==='' || x==null?NaN:Number(x)
const props=p=>({young_mpa:number(p.young_mpa),poisson:number(p.poisson),
  ...(p.density_kg_m3==='' || p.density_kg_m3===undefined?{}:{density_kg_m3:number(p.density_kg_m3)})})
export const materialOf=d=>({body:d.body,name:d.material_name.trim(),source:d.source,...(d.material_mode==='curve'?
  {curve:d.curve.map(p=>({temperature_c:number(p.temperature_c),...props(p)}))}:props(d))})
const columns=[['temperature_c','温度 °C'],['young_mpa','E MPa'],['poisson','ν'],['density_kg_m3','ρ kg/m³']]
export function materialDraft(body,m,multi) {
  return {type:'material',body,material_name:m?.name??(multi?'自定义':''),source:m?.source??'自定义',
    young_mpa:m?.young_mpa??'',poisson:m?.poisson??'',density_kg_m3:m?.density_kg_m3??'',
    material_mode:m?.curve?'curve':'constant',curve:structuredClone(m?.curve??[{},{}])}
}
export function physicsDraft(s) {
  return {type:'model',temperature_c:s.temperature_c??'',gravity_mode:s.gravity?'constant':'off',
    acceleration_m_s2:s.gravity?.acceleration_m_s2??'',
    ...Object.fromEntries(axes.map((a,i)=>['direction_'+a,s.gravity?.direction[i]??(i===2?1:0)]))}
}
export function gravityOf(d) {
  return d.gravity_mode==='constant' && {acceleration_m_s2:number(d.acceleration_m_s2),
    direction:axes.map(a=>number(d['direction_'+a]))}
}
export function applyPhysics(s,d) {
  const t=number(d.temperature_c),tempError=temperatureError(s.materials,t)
  if (tempError) throw Error(tempError)
  const g=gravityOf(d)
  const msg=g && gravityError(g)
  if (msg) throw Error(msg)
  if (hasCurve(s)) s.temperature_c=t
  else delete s.temperature_c
  if (g) s.gravity=g
  else delete s.gravity
}
export function curveRows(m,esc) {
  return `<div class="vs-table"><table><thead><tr>${columns.map(([,label])=>'<th>'+label+'</th>').join('')}</tr></thead>
    <tbody>${m.curve.map(p=>'<tr>'+columns.map(([k])=>'<td>'+esc(p[k]??'—')+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`
}
export function materialEditor(view,d,s,bodies,{btn,kv,section}) {
  const {esc}=view,{input,select,method,row}=fields(view,d),multi=bodies.length>1
  const v4=view.session.hasMechanicsV4
  const table=`<div class="s-field"><div class="s-frow"><b>材料温度表</b>${btn('curve-add','加行','plus','mini','新增一行')}</div>
    <div class="s-table vs-curve"><table><thead><tr>${columns.map(([,label])=>'<th>'+label+'</th>').join('')}<th></th></tr></thead>
    <tbody>${d.curve.map((p,i)=>`<tr>${columns.map(([key,label])=>`<td><input type="number" step="any"
      name="curve_${i}_${key}" value="${esc(p[key]??'')}" aria-label="材料温度表 第 ${i+1} 行 ${label}"></td>`).join('')}
      <td>${btn('curve-remove-'+i,'','x','','删除第 '+(i+1)+' 行')}</td></tr>`).join('')}</tbody></table></div></div>
    <p class="s-hint">温度严格递增。E 用 MPa，ν 无量纲，ρ 用 kg/m³。密度逐行填全或整列留空。应用后在物理模型中设置统一温度。</p>`
  return section('材料','材料　/　Material',`
    <div class="s-frow"><b>工程材料副本</b>${btn('choose-material','材料库','layers')}</div>
    <div data-material-source>${kv('属性来源',d.source)}</div>
    <div class="s-note info" data-version-notice="${esc(d.source)}" hidden></div>
    ${v4?row('材料名称',`<input type="text" name="material_name" value="${esc(d.material_name)}" placeholder="${multi?'输入名称':'未命名 · 仅 E 和 ν'}">`):''}
    <div class="s-pick active">${select('body','指派实体',bodies.map(id=>[id,'实体 '+id+' · '+(assigned(s,id)?'已赋材':'未赋材')]))}
    <div>${btn('body','高亮实体 '+d.body,'box','mini')}<small>点击模型切换实体</small></div></div>
    ${method('材料模型','各向同性线弹性')}
    ${v4?select('material_mode','材料参数',[['constant','常量'],['curve','温度曲线']]):''}
    ${d.material_mode==='curve'?table:`${input('young_mpa','弹性模量 E · MPa','min="100" max="1000000"')}
      ${input('poisson','泊松比 ν','min="0" max="0.45"')}
      ${v4?row('密度 ρ',`<input type="number" name="density_kg_m3" step="any" value="${esc(d.density_kg_m3)}" placeholder="${s.gravity?'必填':'可选'}"><small>kg/m³</small>`):''}
      <p class="s-hint">1 GPa = 1000 MPa。${v4?'启用重力时每个实体均需填写密度。':''}</p>`}
    <p class="s-hint">当前设置仅应用于实体 ${d.body}。编辑不会改写材料库。${multi?'各体需分别应用。':v4?'使用密度或温度曲线时请填写材料名称。':''}</p>`,true,
    assigned(s,d.body)?btn('delete','移除赋材','trash-2','danger'):'')
}
export function modelEditor(view,d,s,{kv,section}) {
  const {input,select}=fields(view,d)
  const temp=hasCurve(s)?`<h4>材料温度</h4>${input('temperature_c','统一温度 · °C')}
    ${s.materials.filter(m=>m.curve).map(m=>kv('实体 '+m.body+' · 温区',m.curve[0].temperature_c+' 至 '+m.curve.at(-1).temperature_c+' °C')).join('')}
    <p class="s-hint">在温区内线性插值，不允许外推。只用于确定物性，不计算热膨胀。</p>`:''
  return section('物理模型','物理模型　/　Model',`<p class="s-hint">加速度大小可带符号，方向按全局坐标填写。重力作用于全部实体，须逐体核对密度。</p>
    ${select('gravity_mode','重力输入',[['off','停用'],['constant','常量']])}
    ${d.gravity_mode==='constant'?`${input('acceleration_m_s2','重力加速度 · m/s²')}
    <div class="s-field"><div class="s-frow"><b>重力方向</b></div><div class="s-vector">
    ${axes.map(k=>`<label><span>${k.toUpperCase()}</span><input type="number" name="direction_${k}" required step="any" value="${view.esc(d['direction_'+k])}"></label>`).join('')}</div></div>
    <p class="s-hint">有符号加速度乘以归一化方向。沿 −Z 可填 −9.81 m/s² 和 (0, 0, 1)。避免同时反转方向和幅值。</p>`:''}
    ${temp}`,true)
}
