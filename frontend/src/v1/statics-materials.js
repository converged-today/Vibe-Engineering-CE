import {same} from './mechanics-state.js'

// 工作页按实体编辑。没有名称、密度、温度或重力的单体继续使用原版常量协议。
export const exact=(o,keys)=>o && typeof o==='object' && !Array.isArray(o) && same(Object.keys(o).sort(),keys.sort())
export const hasCurve=s=>s.materials.some(m=>m.curve)
export const assigned=(s,body)=>s.materials.find(m=>m.body===body)
export function asDraft(s) {
  if (s.materials) return s
  const {young_mpa,poisson,...rest}=s
  return {...rest,materials:young_mpa==null?[]:[{body:1,name:'',source:'已存工程参数',young_mpa,poisson}]}
}
export function asSettings(s) {
  const {materials,...rest}=s
  const m=materials[0]
  if (materials.length===1 && m.body===1 && !m.name && !m.curve && m.density_kg_m3===undefined && !s.gravity)
    return {...rest,young_mpa:m.young_mpa,poisson:m.poisson}
  return s
}

const validLabel=v=>typeof v==='string' && !!v.trim() && !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(v)
export function personalReference(source) {
  const match=/^个人 · ([0-9a-f]{16}) · R([1-9]\d*)(?: · 已编辑)?$/.exec(source)
  return match && {id:match[1],revision:Number(match[2])}
}
const optionalDensity=p=>Object.hasOwn(p,'density_kg_m3')?['density_kg_m3']:[]
function propertiesError(p) {
  if (!Number.isFinite(p.young_mpa) || p.young_mpa<100 || p.young_mpa>1e6)
    return '弹性模量范围为 100 至 1 000 000 MPa。'
  if (!Number.isFinite(p.poisson) || p.poisson<0 || p.poisson>.45)
    return '泊松比范围为 0 至 0.45。'
  if (Object.hasOwn(p,'density_kg_m3') && (!Number.isFinite(p.density_kg_m3) || p.density_kg_m3<=0))
    return '密度须为正数，单位 kg/m³。'
}
export function materialError(m,allowLegacy=false) {
  if (!m || !Number.isSafeInteger(m.body) || m.body<1) return '请指派材料。'
  // 旧版两个常量没有来源字段，个人材料不可因清空名称而丢失修订。
  const unnamed=allowLegacy && m.name==='' && !m.curve && !Object.hasOwn(m,'density_kg_m3') && !personalReference(m.source)
  if (!validLabel(m.source) || (!validLabel(m.name) && !unnamed))
    return '请填写非空、可显示的材料名称和来源。'
  const keys=['body','name','source'],props=['young_mpa','poisson']
  if (!Object.hasOwn(m,'curve')) return exact(m,[...keys,...props,...optionalDensity(m)])?
    propertiesError(m):'常量材料字段不符。'
  if (!exact(m,[...keys,'curve']) || !Array.isArray(m.curve) || m.curve.length<2)
    return '温度曲线至少需要两个点，不能混用常量字段。'
  for (const [i,p] of m.curve.entries()) {
    const row='温度表第 '+(i+1)+' 行 · '
    if (!p || !exact(p,['temperature_c',...props,...optionalDensity(p)]) || !Number.isFinite(p.temperature_c))
      return row+'请填写温度（°C）并核对物性列。'
    if (i && p.temperature_c<=m.curve[i-1].temperature_c) return row+'温度须严格递增。'
    if (Object.hasOwn(p,'density_kg_m3')!==Object.hasOwn(m.curve[0],'density_kg_m3'))
      return row+'密度须逐行填全或全部留空。'
    const error=propertiesError(p)
    if (error) return row+error
  }
}
export function temperatureError(materials,t) {
  for (const {body,curve} of materials) {
    if (!curve) continue
    const lo=curve[0].temperature_c,hi=curve.at(-1).temperature_c
    if (!Number.isFinite(t)) return '请在物理模型中填写统一材料温度（°C）。'
    if (t<lo || t>hi) return '实体 '+body+' 的材料温区为 '+lo+' 至 '+hi+' °C，不能外推。'
  }
}
export function gravityError(g) {
  if (!exact(g,['acceleration_m_s2','direction']) || !Number.isFinite(g.acceleration_m_s2) || !g.acceleration_m_s2)
    return '请填写非零、有符号的重力加速度（m/s²）。'
  if (!Array.isArray(g.direction) || g.direction.length!==3 || !g.direction.every(Number.isFinite) ||
      !g.direction.some(x=>x!==0))
    return '重力方向须为非零全局向量，三个分量均须填写。'
}
export function gravityDirection(g) {
  const scale=Math.max(...g.direction.map(Math.abs))
  const d=g.direction.map(v=>v/scale)
  const norm=Math.hypot(...d)
  return d.map(v=>Math.sign(g.acceleration_m_s2)*v/norm)
}
export function materialIssues(s,bodies) {
  const issues=[]
  for (const id of bodies) {
    const m=assigned(s,id)
    const error=materialError(m,bodies.length===1)
    if (error) issues.push(['material-'+id,'实体 '+id+' · '+error])
    else if (s.gravity && (m.curve?.[0]??m).density_kg_m3===undefined)
      issues.push(['material-'+id,'实体 '+id+' · 重力需要材料密度（kg/m³）。'])
  }
  const temp=temperatureError(s.materials,s.temperature_c)
  if (temp) issues.push(['model',temp])
  const gravity=s.gravity && gravityError(s.gravity)
  if (gravity) issues.push(['model',gravity])
  return issues
}

// 逐体复算物性与重力，既用于预检查预览，也用于独立核对冻结回执。
export function resolveMaterial(m,t,volume,g) {
  const props=['young_mpa','poisson',...optionalDensity(m.curve?.[0]??m)]
  const result={body:m.body,volume_mm3:volume,gravity_n:[0,0,0]}
  if (!m.curve) {
    for (const k of props) result[k]=m[k]
  } else {
    const j=m.curve.findIndex(p=>p.temperature_c>=t)
    const b=m.curve[j],a=m.curve[j-1]
    const factor=j?(t-a.temperature_c)/(b.temperature_c-a.temperature_c):0
    for (const k of props) result[k]=!j||t===b.temperature_c?b[k]:a[k]+factor*(b[k]-a[k])
  }
  if (g) {
    const mass=result.density_kg_m3*1e-9*volume
    result.gravity_n=gravityDirection(g).map(x=>mass*(x*Math.abs(g.acceleration_m_s2)))
  }
  return result
}
