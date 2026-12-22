// 第 06 章 AC-059。按装配位置汇总采用版，分析账目不进入设计质量和求解输入。
import {same} from './mechanics-state.js'
import {positions} from './assembly-positions.js'

const positive=x=>Number.isFinite(x)&&x>0
const present=s=>typeof s==='string'&&!!s.trim()
const model=n=>!n?.standalone&&['assembly','part'].includes(n?.type)
// 先以十进制原值相加，再转回指标读数。逐件浮点累加会把 0.1 + 0.2 误判为超出 0.3。
function subtotal(rows){
 let units=0n,scale=0
 for(const {kg} of rows){
  if(kg==null)continue
  const [mantissa,power=0]=String(kg).split('e'),[whole,frac='']=mantissa.split('.')
  const places=frac.length-Number(power)
  const next=Math.max(scale,places)
  units=units*10n**BigInt(next-scale)+BigInt(whole+frac)*10n**BigInt(next-places)
  scale=next
 }
 return Number(units+'e-'+scale)
}
const detail=(view,identity)=>view.s.lib?.massLedger?.find(item=>same(item.identity,identity))
const location=(view,n)=>{
 const path=[],seen=new Set()
 while(model(n)&&!seen.has(n.id)){
  seen.add(n.id)
  path.unshift(n.id)
  n=view.node(n.parent)
 }
 return path
}
function instance(view,n,assembly,position){
 const vt=view.vt?.part?.(n.id)
 const selected=assembly?position?.rev||vt?.adopted:vt?.active
 const design=view.vt?.current?.(n.id,selected)
 const rev=design?.key||selected||n.rev
 const snapshot=design?.snap??(vt?null:n.vtSnap??null)
 const path=location(view,n),identity={id:n.id,path,rev,snapshot}
 // 位置 01 沿用旧版身份，既有的人工登记仍可核对。
 if(position&&position.number!=='01')identity.position=position.number
 const row={identity,name:n.name,code:n.code,label:path.map(k=>view.node(k)?.name).join(' / '),kg:null}
 if(position)row.label+=' · 位置 '+position.number
 if(vt&&(!selected||design?.key!==selected)||!rev||n.missing)return {...row,reason:'设计修订缺失'}
 if(design?.dirty||!design&&n.scDirty||String(rev).startsWith('草稿-'))return {...row,reason:'设计尚未保存'}
 const mass=design?design.mass:n.mass
 if(positive(mass))return {...row,method:view.isExample()?'示例设计属性':'已登记设计属性',kg:mass}
 const entry=detail(view,identity)
 row.editable=true
 row.method='人工登记 · 封闭实体体积 × 材料密度'
 if(!entry)return {...row,reason:'缺少设计质量或材料依据'}
 const {volume_mm3,density_kg_m3,material,source,at}=entry
 Object.assign(row,{volume_mm3,density_kg_m3,material,source,at})
 if(!present(material)||!present(source))return {...row,reason:'缺少材料或依据'}
 if(!positive(volume_mm3))return {...row,reason:'缺少封闭实体体积'}
 if(!positive(density_kg_m3))return {...row,reason:'缺少材料密度'}
 const kg=volume_mm3*density_kg_m3/1e9
 return positive(kg)?{...row,kg}:{...row,reason:'质量超出有效范围'}
}

function analysisRows(view,scope,rows){
 const list=[]
 for(const n of view.s.nodes){
  const owner=n.input||n.parent
  if(n.type!=='analysis'||n.standalone||n.counterpart||!scope.has(owner))continue
  const involved=rows.filter(({identity:x})=>x.path.includes(owner)&&(x.id!==owner||
   x.rev===n.rev&&(!n.vtSnap||x.snapshot===n.vtSnap)))
  if(!involved.length)continue
  const cases=n.cases?.length?n.cases:[{id:'default',name:'默认工况'}]
  for(const [index,c] of cases.entries()){
   if(c.historic||!c.id)continue
   const target=index?c:n
   const identity={analysis:n.id,caseId:c.id,owner,rev:n.rev||'',snapshot:n.vtSnap||null,
    inputVersion:target.inputVersion??n.inputVersion??null,input:target.externalBinding?.model?.input_sha256||null,
    positions:involved.map(row=>row.identity)}
   const entry=detail(view,identity)
   const row={identity,name:n.name,label:[view.node(owner)?.name,n.name,c.name||c.id].join(' / ')}
   if(positive(entry?.extra_kg)&&present(entry.source)){
    row.extra_kg=entry.extra_kg
    row.source=entry.source
    row.at=entry.at
   }
   list.push(row)
  }
 }
 return list
}

export function massLedger(view,id){
 const root=view.node(id)
 if(!model(root))return null
 const assembly=root.type==='assembly',scope=new Set(),rows=[],issues=[]
 const todo=[root]
 for(const n of todo){
  if(scope.has(n.id)){issues.push('装配位置重复或出现循环 · '+n.id);continue}
  scope.add(n.id)
  if(n.type==='part'){
   if(assembly&&Object.hasOwn(n,'assemblyPositions')){
    try{for(const p of positions(view,n))rows.push(instance(view,n,true,p))}
    catch{issues.push('装配位置或设计记录不一致 · '+n.name+' · '+n.id)}
   }else rows.push(instance(view,n,assembly))
   continue
  }
  const children=view.s.nodes.filter(item=>model(item)&&item.parent===n.id)
  if(!children.length)issues.push('缺少装配成员 · '+n.name+' · '+n.id)
  todo.push(...children)
 }
 const knownKg=rows.some(r=>r.kg!=null)?subtotal(rows):null
 if(knownKg!=null&&!Number.isFinite(knownKg))issues.push('设计质量汇总超出有效范围')
 const missing=issues.length+rows.filter(r=>r.kg==null).length
 return {id,name:root.name,rev:assembly?root.rev:rows[0]?.identity.rev,basis:assembly?'装配采用版':'当前查看版',
  rows,issues,missing,knownKg:Number.isFinite(knownKg)?knownKg:null,kg:missing?null:knownKg,
  analyses:analysisRows(view,scope,rows)}
}

const format=kg=>kg==null?'待补充':kg+' kg'
const place=row=>row.label+' · '+row.identity.id+' · '+row.identity.rev+(row.identity.snapshot?' · '+row.identity.snapshot:'')
const explanation=row=>[row.method,row.material,positive(row.volume_mm3)?row.volume_mm3+' mm³':'',
 positive(row.density_kg_m3)?row.density_kg_m3+' kg/m³':'',row.source,row.reason].filter(Boolean).join(' · ')
const analysisLabel=row=>[row.label,row.identity.analysis,row.identity.caseId,row.identity.rev].filter(Boolean).join(' · ')
export function massSummary(ledger){
 return ledger.kg==null?'数据不全 · 缺 '+ledger.missing+' 项 · 已知小计 '+format(ledger.knownKg):
  '设计质量 '+format(ledger.kg)
}
export function massReport(ledger){
 const lines=['质量明细 · '+ledger.basis+' · '+massSummary(ledger)]
 for(const row of ledger.rows)lines.push('- '+[place(row),explanation(row),format(row.kg)].join(' · '))
 for(const issue of ledger.issues)lines.push('- '+issue)
 lines.push('分析附加质量 · 仅作核对，不计入设计质量')
 const recorded=ledger.analyses.filter(row=>positive(row.extra_kg))
 if(!recorded.length)lines.push('- 未登记')
 for(const row of recorded)lines.push('- '+analysisLabel(row)+' · 集中质量 '+format(row.extra_kg)+' · '+row.source)
 return lines
}

export function registerMass(view,ledger,row,values){
 if(!same(ledger,massLedger(view,ledger.id)))throw Error('装配、修订或来源已变化，请重新核对。')
 const extra=ledger.analyses.includes(row)
 if(!extra&&(!ledger.rows.includes(row)||!row.editable))throw Error('此处没有可登记的位置。')
 const {identity}=row,source=values.source?.trim()
 if(!source)throw Error('请注明来源及记录编号。')
 const item={identity,source,at:new Date().toISOString()}
 if(extra){
  if(!positive(values.extra_kg))throw Error('集中质量应为正数。')
  item.extra_kg=values.extra_kg
 }else{
  const {material,volume_mm3,density_kg_m3}=values
  if(!present(material))throw Error('请填写材料名称。')
  if([volume_mm3,density_kg_m3].some(v=>v!=null&&!positive(v)))throw Error('体积和密度须为正数，缺项请留空。')
  Object.assign(item,{material:material.trim(),volume_mm3,density_kg_m3})
 }
 const lib=view.s.lib??={}
 lib.massLedger=[...(lib.massLedger||[]).filter(x=>!same(x.identity,identity)),item]
}

export function showMassLedger(view,id){
 const ledger=massLedger(view,id),state=view.s
 if(!ledger)return view.toast('原装配位置已失效。')
 const e=x=>view.esc(String(x??''))
 const readonly=()=>view.active?.()?.vtLook||['archive','cadHistory','caeHistory','staticResult','evidence'].includes(view.active?.()?.k)
 const action=(label,kind,i)=>readonly()?'':'<button type="button" class="lib-link" data-mass-'+kind+'="'+i+'">'+label+'</button>'
 const design=ledger.rows.map((row,i)=>'<tr><td>'+e(place(row))+'</td><td>'+e(explanation(row))+'</td><td>'+
  e(format(row.kg))+'</td><td>'+(row.editable?action(row.at?'修改依据':'登记依据','part',i):'')+'</td></tr>').join('')
 const extra=ledger.analyses.map((row,i)=>'<tr><td>'+e(analysisLabel(row))+'</td><td>'+e(row.source||'未登记')+'</td><td>'+
  e(row.extra_kg?format(row.extra_kg):'—')+'</td><td>'+action(row.at?'修改记录':'登记集中质量','extra',i)+'</td></tr>').join('')
 const table=(head,body)=>'<div class="lib-tablewrap"><table class="lib-grid"><thead><tr>'+head.map(x=>'<th>'+x+'</th>').join('')+
  '<th>操作</th></tr></thead><tbody>'+body+'</tbody></table></div>'
 const html='<div class="lib-dialog"><h3>'+e(ledger.rows.length+' 个装配位置 · '+massSummary(ledger))+'</h3>'+
  '<p>'+e(ledger.basis)+' · 每个装配位置只计一次，工况、方案与求解器均不增加件数。</p>'+
  ledger.issues.map(x=>'<p class="lib-no">'+e(x)+'</p>').join('')+
  table(['位置与修订','方法、材料与依据','设计质量'],design)+
  '<h3>分析附加质量</h3><p>按当前对应分析和工况单列，仅供核对。不计入设计质量，不修改求解输入。</p>'+
  (extra?table(['分析与工况','简化说明与依据','等效集中质量'],extra):'<p>当前修订没有对应的分析。</p>')+'</div>'
 view.modal('质量明细 · '+ledger.name,html,box=>{
  box.onclick=ev=>{
   const b=ev.target.closest('[data-mass-part],[data-mass-extra]')
   if(!b||readonly())return
   const extra=b.dataset.massExtra!=null
   const row=extra?ledger.analyses[b.dataset.massExtra]:ledger.rows[b.dataset.massPart]
   const input=(key,label,numeric=false)=>'<label class="lib-lab">'+label+'<input name="'+key+'" value="'+e(row[key])+
    '" '+(numeric?'type="number" step="any" min="0"':'required maxlength="140"')+'></label>'
   view.modal(extra?'登记等效集中质量':'登记设计质量依据','<form class="lib-dialog"><p>'+e(extra?analysisLabel(row):place(row))+'</p>'+
    (extra?input('extra_kg','等效集中质量 · kg',true)+'<p>仅登记此工况的核对依据，未施加到分析模型。</p>':
     input('material','材料')+input('volume_mm3','封闭实体体积 · mm³',true)+input('density_kg_m3','材料密度 · kg/m³',true)+
     '<p>按此位置所用材料与设计实体登记。缺项留空，数据不全时不作判定。</p>')+
    input('source',extra?'简化说明与依据':'体积与材料来源 / 记录编号')+
    '<div class="lib-error" role="alert"></div><div class="lib-footer"><button type="button" class="btn">返回</button>'+
    '<button class="primary" type="submit">保存记录</button></div></form>',panel=>{
     const form=panel.querySelector('form')
     form.querySelector('button').onclick=()=>showMassLedger(view,id)
     form.onsubmit=ev=>{
      ev.preventDefault()
      if(view.s!==state||readonly())return view.close()
      const data=Object.fromEntries(new FormData(form))
      for(const key of ['volume_mm3','density_kg_m3','extra_kg'])data[key]=data[key]?Number(data[key]):null
      try{
       registerMass(view,ledger,row,data)
       view.close();view.render();showMassLedger(view,id)
      }catch(error){form.querySelector('[role=alert]').textContent=error.message}
     }
    })
  }
 },900)
}
