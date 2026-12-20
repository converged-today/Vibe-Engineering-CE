// 与 V1 cae.js 的 pin / bolt 字段、显隐、初值和显示单位对应。
// 规范量在切换单位时保持不变，只在真实编辑时从原文更新。
export const definitions={
  pin:{label:'销连接',en:'Pin connector',hint:'每根销单独创建。选取完整的同轴圆柱面，避免在多个连接器中重复使用。',
    initial:{interaction:'body',rotation:'free',axial:'rigid',faces:[],torsion:100,stiffness:1e6}},
  bolt:{label:'螺栓连接',en:'Bolt connector',hint:'螺栓头与另一端须属于不同体。螺钉的螺纹端只选圆柱面。',
    initial:{boltType:'nut',diameter:0.01,young:2.05e11,poisson:0.28,density:7870,preload:false,force:1000}},
}
const numbers={
  torsion:['扭转刚度',{'N·m/rad':1}],
  stiffness:['轴向刚度',{'N/m':1,'N/mm':1e3}],
  diameter:['杆径',{m:1,mm:1e-3,cm:1e-2,in:0.0254}],
  young:['弹性模量',{Pa:1,kPa:1e3,MPa:1e6,GPa:1e9}],
  poisson:['泊松比',{'':1}],
  density:['密度',{'kg/m³':1}],
  force:['预紧力',{N:1,kN:1e3,MN:1e6}],
}
export const pickLabels={faces:'同轴圆柱面',head:'螺栓头面',nut:'螺母面',headEdge:'螺栓头边',nutEdge:'螺母边',thread:'螺纹端圆柱面'}
const behavior={RBE3:'可变形 (RBE3)',RBE2:'刚性 (RBE2)'}
export const end=(d,key)=>d[key+'Mode']==='edge'?key+'Edge':key
export const targets=d=>d.type==='pin'?['faces']:[end(d,'head'),d.boltType==='nut'?end(d,'nut'):'thread']
export const chosen=(d,key)=>key==='faces'?d.faces:d[key]?[d[key]]:[]
export const planeKey=key=>key.replace(/Edge$/,'')

export function draftOf(c) {
  const d={...structuredClone(definitions[c.type].initial),behavior:'RBE3',...structuredClone(c)}
  d.headMode=c.headEdge?'edge':'face'
  d.nutMode=c.nutEdge?'edge':'face'
  d.display??={}
  for (const [key,[,units]] of Object.entries(numbers)) {
    if (key in d) d.display[key]??={unit:Object.keys(units)[0],text:format(d[key])}
  }
  return d
}

const format=value=>Math.abs(value)>=1e9?value.toExponential().replace('e+','e'):String(value)

export function editNumber(d,key,text) {
  const raw=d.display[key]
  raw.text=text
  d[key]=text===''?null:Number(text)*numbers[key][1][raw.unit]
}

export function unit(d,key,value) {
  const text=d[key]===null?'':format(d[key]/numbers[key][1][value])
  d.display[key]={unit:value,text}
}

export function setting(d) {
  const {id,name,enabled,mesh_id,type,behavior}=d
  const c={id,name:name.trim(),enabled,mesh_id,type,behavior}
  if (!c.name) throw Error('请输入对象名称。')
  const fields=[]
  if (type==='pin') {
    Object.assign(c,{interaction:d.interaction,rotation:d.rotation,axial:d.axial,faces:[...d.faces].sort((a,b)=>a-b)})
    if (d.rotation==='spring') fields.push('torsion')
    if (d.axial==='spring') fields.push('stiffness')
  } else {
    Object.assign(c,{boltType:d.boltType,preload:d.preload})
    for (const key of targets(d)) {
      c[planeKey(key)]=d[planeKey(key)]
      if (key.endsWith('Edge')) c[key]=d[key]
    }
    fields.push('diameter','young','poisson','density')
    if (d.preload) fields.push('force')
  }
  for (const key of targets(d)) {
    if (!chosen(c,key).length) throw Error('请选取'+pickLabels[key]+'。')
  }
  if (fields.length) c.display={}
  for (const k of fields) {
    const value=d[k]
    if (!Number.isFinite(value) || (k==='poisson'?value<=-1||value>=0.5:value<=0))
      throw Error(k==='poisson'?'泊松比须大于 −1 且小于 0.5。':numbers[k][0]+'须为正数。')
    c[k]=value
    c.display[k]={...d.display[k]}
  }
  return c
}

export function fields(d,pick,esc) {
  const opts=(data,current)=>Object.entries(data).map(([value,label])=>
    `<option value="${value}" ${value===current?'selected':''}>${label}</option>`).join('')
  const row=(key,label,control)=>`<div class="s-field" data-field="${key}"><div class="s-frow"><span title="${label}">${label}</span><div class="s-input">${control}</div></div></div>`
  const select=(key,label,values)=>row(key,label,`<select data-f="${key}" aria-label="${label}">${opts(values,d[key])}</select>`)
  function number(key) {
    const [label,units]=numbers[key], {unit,text}=d.display[key]
    const options=Object.keys(units)
    const suffix=options.length>1?
      `<select data-unit="${key}" class="s-unit" aria-label="${label}单位">${opts(Object.fromEntries(options.map(u=>[u,u])),unit)}</select>`:
      unit?`<small>${esc(unit)}</small>`:''
    return row(key,label,`<input type="number" step="any" aria-label="${label}" data-f="${key}" value="${esc(text)}">${suffix}`)
  }
  const assignment=select('behavior','指派面行为',behavior)
  if (d.type==='pin') return [
    select('interaction','连接方式',{body:'体与体',ground:'体与地'}),
    select('rotation','转动',{free:'自由转动',rigid:'刚性',spring:'扭转弹簧'}),
    d.rotation==='spring'?number('torsion'):'',
    select('axial','轴向平移',{rigid:'刚性',free:'自由滑动',spring:'轴向弹簧'}),
    d.axial==='spring'?number('stiffness'):'',
    assignment,pick('faces'),
  ].join('')
  const endpoint=(key,name)=>select(key+'Mode',name+'类型',{face:'面',edge:'边'})+pick(end(d,key))
  return [
    select('boltType','连接类型',{nut:'螺栓与螺母',screw:'螺钉'}),
    endpoint('head','螺栓头'),d.boltType==='nut'?endpoint('nut','螺母'):pick('thread'),
    '<h4>螺杆属性</h4>',
    number('diameter'),number('young'),number('poisson'),number('density'),
    row('preload','启用螺栓预紧',`<input type="checkbox" role="switch" data-f="preload" aria-label="启用螺栓预紧" ${d.preload?'checked':''}>`),
    d.preload?number('force'):'',assignment,
  ].join('')
}

