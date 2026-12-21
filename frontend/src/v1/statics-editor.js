import {axes,fields,fmt} from './mechanics-fields.js'
import {volumesOf,loadName,valueOfLoad} from './statics-conditions.js'
import {assigned,hasCurve,resolveMaterial,temperatureError} from './statics-materials.js'
import {materialEditor,modelEditor} from './statics-material-editor.js'
import {faceSelection} from './step-geometry'

export function editorTools(view,mesh,faces) {
  const {ico,esc}=view
  const btn=(id,label,icon='',css='',title=label)=>`<button class="s-btn ${css}" type="button" data-s="${id}" title="${esc(title)}"
    aria-label="${esc(title)}">${icon?ico(icon):''}${label?`<span>${label}</span>`:''}</button>`
  const kv=(k,v)=>`<div class="s-kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`
  const item=(id,label,value,icon='chevron-right')=>`<button type="button" class="s-opt" data-s="open:${id.replace(/^open:/,'')}">
    ${ico(icon)}<span>${esc(label)}</span><small>${esc(value)}</small></button>`
  function row(id,label,icon,{depth=0,fold,add,status,sub='',current}={}) {
    const arrow=fold===undefined?'<span class="s-space"></span>':btn('fold-'+id,'',fold?'chevron-right':'chevron-down','s-fold',(fold?'展开':'折叠')+label)
    const mark=status?`<i class="s-state ${status}">${status==='good'?ico('check',11):status==='bad'?'!':''}</i>`:ico(icon)
    return `<div class="s-row ${current?'on':''}" data-item="${id}" style="--depth:${depth}">${arrow}
      <button class="s-label" title="${esc(label)}" data-s="${id}">${mark}<span>${esc(label)}</span><small>${esc(sub)}</small></button>
      ${add?btn(add,'','plus','s-plus','添加'+label):''}</div>`
  }
  function section(title,path,content,edit=false,foot='') {
    return `<div class="s-eh"><b>${esc(title)}</b>${edit?btn('accept','','check','primary','应用设置'):''}
      ${btn('cancel','','x','','放弃编辑并关闭')}</div>
      <div class="s-scroll"><div class="s-path">${esc(path)}</div>${content}</div>
      <div role="alert" class="s-error" hidden></div>
      ${edit||foot?`<div class="s-foot">${foot}${edit?btn('reset',title==='物理模型'?'恢复本次打开时的值':'重置','rotate-ccw')+btn('apply','应用','check','primary'):''}</div>`:''}`
  }
  function summary(ids) {
    const selected=faceSelection(mesh,ids)
    return `${ids.length} 面 · ${selected.sides.length} 侧 · ${selected.nodes.length} 节点 · ${fmt(ids.reduce((sum,id)=>sum+faces.get(id).area_mm2,0))} mm²`
  }
  function picker(draft,sets) {
    const ids=draft.ids
    const evidence=ids.length?`<details class="s-rec"><summary>核对面映射</summary>${ids.map(id=>{
      const f=faces.get(id),cad=mesh.byId.get(id)
      return `<div class="vs-coverage">${kv('面 '+id+' · 实体 '+f.body,f.kind)}
        ${kv('面积 · mm²',fmt(f.area_mm2))}${kv('形心 · mm',f.center_mm.map(fmt).join(' / '))}
        <details><summary>${f.side_count} 个单元侧</summary>${cad.sides.map(([e,n])=>'E'+e+' S'+n).join('、')}</details>
        <details><summary>${f.node_count} 个节点</summary>${cad.nodes.map(row=>mesh.points[row][0]).sort((a,b)=>a-b).join('、')}</details></div>`
    }).join('')}</details>`:''
    return `<div class="s-pick active"><div>${btn('pick','作用面','mouse-pointer-2','mini')}
      ${btn('empty','清空','x','mini')}</div>
      <select name="face" aria-label="添加作用面"><option value="">点击模型或选择 CAD 面</option>
      ${[...faces.values()].map(f=>`<option value="${f.id}">实体 ${f.body} · F${f.id} · ${esc(f.kind)} · ${fmt(f.area_mm2)} mm²</option>`).join('')}</select>
      <div class="s-chips">${draft.ids.map(id=>`<div>${btn('focus-'+id,'体 '+faces.get(id).body+' · 面 '+id,'scan','mini')}
      <small>${faces.get(id).node_count} 节点</small>${btn('remove-'+id,'','x','','移除面 '+id)}</div>`).join('')||'<small>尚未选择作用面</small>'}</div></div>
      <p class="s-hint">${summary(draft.ids)}</p>
      ${evidence}
      ${btn('name','命名选集','bookmark','mini')}
      ${sets.length?`<div class="s-pick"><select name="recall" aria-label="调用命名选集"><option value="">调用选集并添加到当前选择</option>
      ${sets.map(({name},i)=>`<option value="${i}">${esc(name)}</option>`).join('')}</select></div>`:''}`
  }
  function edit(d,sets,s,bodies) {
    const {input,select,method,vector}=fields(view,d)
    if (d.type==='material') return materialEditor(view,d,s,bodies,{btn,kv,section})
    if (d.type==='model') return modelEditor(view,d,s,{btn,kv,section})
    const fixed=d.type==='support'
    return section(fixed?'固定支承':d.index<0?'新建载荷':'载荷 '+(d.index+1),
      fixed?'边界条件　/　Fixed support':'边界条件　/　Surface load',`
      ${fixed?method('约束','固定 XYZ')+kv('Ux / Uy / Uz','0 / 0 / 0 mm'):
      select('kind','加载方式',[['','请选择'],['force','合力'],['pressure','压力']])}
      ${d.kind==='force'?method('坐标系','全局 XYZ')+vector('force','合力','N')+
        '<p class="s-hint">总合力按所选全部面面积均布。三个分量均须填写。</p>':
        d.kind==='pressure'?input('pressure_mpa','压力 · MPa','min="1e-9" max="1e6"')+
        '<p class="s-hint">正压力沿各离散面的内法线，1 MPa = 1 N/mm²。</p>':''}
      ${picker(d,sets)}
      <p class="s-hint">${fixed?'所有选中面的节点均固定，包括二次单元中间节点。':'不同组在相同面上的载荷会叠加。'}</p>
      ${!fixed && d.index>=0?btn('copy-load','复制此组','copy','mini'):''}`,true,
      (fixed || d.index>=0)?btn('delete','移除','trash-2','danger'):'')
  }
  function coverage(s) {
    const volumes=volumesOf(faces)
    const physics=view.session.hasMechanicsV4?item('model','物理模型',s.gravity?'重力 · '+s.gravity.acceleration_m_s2+' m/s²':'重力停用','settings-2')+
      (s.gravity?kv('全局方向',s.gravity.direction.join(' / ')):'')+
      (hasCurve(s)?kv('统一温度',s.temperature_c===undefined?'待填写':s.temperature_c+' °C'):''):''
    return `<h4>工作页条件</h4>${physics}${[...volumes.keys()].sort((a,b)=>a-b).map(body=>{
      const m=assigned(s,body)
      const title=item('material-'+body,'实体 '+body,m?m.name||'工程常量':'未赋材','layers')
      if (!m) return title
      const valid=!temperatureError([m],s.temperature_c) && (!s.gravity || (m.curve?.[0]??m).density_kg_m3!==undefined)
      const r=valid && resolveMaterial(m,s.temperature_c,volumes.get(body),s.gravity)
      return `<div class="s-record" data-assigned="${body}">${title}
        <div class="s-path">${esc(m.source)} · ${m.curve?m.curve.length+' 点温度曲线':'常量'}</div>
        ${r?`<p class="s-hint">E ${fmt(r.young_mpa)} MPa · ν ${fmt(r.poisson)}${r.density_kg_m3!==undefined?' · ρ '+fmt(r.density_kg_m3)+' kg/m³':''}</p>
          ${s.gravity?kv('体积 · mm³',fmt(r.volume_mm3))+kv('重力 XYZ · N',r.gravity_n.map(fmt).join(' / ')):''}`:''}
        ${volumes.size>1?item('support','固定 XYZ',s.support_faces.filter(id=>faces.get(id).body===body).map(id=>'F'+id).join('、')||'未选择','anchor'):''}</div>`
    }).join('')}
      ${volumes.size===1?item('support','固定 XYZ',s.support_faces.map(id=>'F'+id).join('、')||'未选择','anchor'):''}
      <p class="s-hint">${summary(s.support_faces)}</p>
      ${s.loads.map((l,i)=>`<div class="s-record">${item('load-'+i,(i+1)+' · '+loadName(l),valueOfLoad(l),'arrow-down-right')}
        <div class="s-path">${l.faces.map(id=>'F'+id).join('、')}</div>
        <small>${summary(l.faces)}</small></div>`).join('')}`
  }
  return {btn,kv,row,item,section,edit,summary,coverage}
}
export function startDraft(panel,s) {
  if (panel==='support') return {type:panel,ids:[...s.support_faces]}
  if (panel==='add-load' || panel.startsWith('load-')) {
    const index=panel==='add-load'?-1:+panel.slice(5),l=s.loads[index]
    return {type:'load',index,kind:l?.kind??'',ids:[...l?.faces??[]],pressure_mpa:l?.pressure_mpa??'',
      ...Object.fromEntries(axes.map((a,i)=>['force_'+a,l?.force_n?.[i]??'']))}
  }
  return null
}
const number=x=>x==='' || x==null?NaN:Number(x)
export const loadOf=d=>({kind:d.kind,faces:[...d.ids],...(d.kind==='force'?
  {force_n:axes.map(a=>number(d['force_'+a]))}:{pressure_mpa:number(d.pressure_mpa)})})
