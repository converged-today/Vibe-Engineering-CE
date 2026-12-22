// 第 03、08 章。工作台按装配位置引用正式设计，不改变零件编辑器、草稿或运行快照。
import {same} from './mechanics-state.js'

const fail=message=>{throw Error(message)}
const kg=x=>Number.isFinite(x)&&x>0?x:null
const number=index=>String(index+1).padStart(2,'0')
function transform(t){
 const triple=(a,max)=>Array.isArray(a)&&a.length===3&&a.every(x=>Number.isFinite(x)&&Math.abs(x)<=max)
 if(!t||t.mate!=='fixed'||t.units!=='mm'||typeof t.datum!=='string'||!t.datum.trim()||
    !triple(t.translation,1e9)||!triple(t.rotation,180))fail('请核对固定配合、定位基准、毫米平移和 XYZ 转角（±180°）。')
 return {mate:'fixed',datum:t.datum.trim(),units:'mm',translation:[...t.translation],rotation:[...t.rotation]}
}
function design(view,id,rev){
 const d=view.vt.current(id,rev),record=view.vt.snapshot(id,d?.snap)
 if(!rev||!d||d.trial||d.dirty||d.key!==rev||!record||record.rev!==rev||record.id!==d.snap||
    kg(record.mass)!==kg(d.mass))fail('装配位置只能引用已保存且来源一致的正式设计。')
 return {rev,snap:d.snap,mass:kg(d.mass)}
}

export function positions(view,n){
 const p=view.vt.part(n.id),parent=n.parent
 if(!p||!parent||n.standalone||view.node(parent)?.type!=='assembly')fail('未找到所属装配。')
 const stored=n.assemblyPositions
 if(stored===undefined)return [{number:'01',parent,...design(view,n.id,p.adopted),pose:null}]
 if(!Array.isArray(stored)||!stored.length||stored[0]?.rev!==p.adopted)fail('装配引用不一致。')
 return stored.map((item,i)=>{
  const ref=design(view,n.id,item?.rev)
  if(item.number!==number(i)||item.parent!==parent||item.snap!==ref.snap||item.mass!==ref.mass)
   fail('装配位置、设计记录或质量已变化，请重新核对。')
  const pose=stored.length===1&&item.pose==null?null:transform(item.pose)
  return {number:item.number,parent,...ref,pose}
 })
}

// 01 延用工程对象和设计选择。其余位置只有展示标识，不能作为分析、工具或连线的输入。
// 用 Symbol 区分实际生成的投影，避免把导入数据的同名字段当成可信引用。
export const placement=Symbol('assembly position')
export function positionRows(view,items){
 const used=new Set(view.s.nodes.map(n=>n.id))
 return items.flatMap(n=>{
  if(n.type!=='part'||n.standalone||n.assemblyPositions===undefined)return [n]
  let refs
  try{refs=positions(view,n)}
  catch{return [{...n,name:n.name+' · 位置待复核'}]}
  if(refs.length===1)return [n]
  return refs.map((ref,i)=>{
   const name=n.name+' · 位置 '+ref.number
   if(!i)return {...n,name}
   const {parent,number,rev,mass}=ref
   let id='@position/'+[parent,n.id,number].map(encodeURIComponent).join('/')
   while(used.has(id))id+='~'
   used.add(id)
   return {id,type:'part',parent,name,code:n.code,rev,mass,status:'装配引用 · 只读',
    [placement]:{part:n.id,ref}}
  })
 })
}

export function checkPosition(view,row){
 const ref=row?.[placement]
 const n=ref&&view.node(ref.part)
 if(!n||n.type!=='part'||n.missing||
    !positions(view,n).some(p=>same(p,ref.ref)))fail('装配引用已变化，请重新核对。')
 return ref
}

function parents(view,n,delta){
 const out=[],seen=new Set()
 for(let id=n.parent;id;){
  const a=view.node(id)
  if(seen.has(id)||a?.type!=='assembly'||a.standalone)fail('装配层级不完整或存在循环。')
  seen.add(id)
  const rev=a.rev||'',match=rev.match(/(\d+)$/)
  if(rev&&!match)fail('上级装配版本无法递增，请核对版本。')
  const next=match?rev.replace(/\d+$/,String(Number(match[1])+1).padStart(match[1].length,'0')):'V1'
  const mass=kg(a.mass)
  const after=mass!=null&&delta!=null?kg(Number((mass+delta).toPrecision(15))):null
  out.push({id,name:a.name,rev,mass,next,after})
  id=a.parent
 }
 return out
}

export function positionPlan(view,id,request) {
 const node=view.node(id),active=view.active?.(),d=view.vt.current(id),adding=request.action==='add'
 if(!node||node.type!=='part'||node.missing||!d||d.history||d.trial||d.dirty||active?.vtLook||
    ['archive','cadHistory','caeHistory'].includes(active?.k))fail('请退出历史回看并选择已保存的正式设计。')
 const before=positions(view,node),after=structuredClone(before)
 let pos,delta
 if(adding){
  if(!after[0].pose)after[0].pose=transform(request.origin)
  const pose=transform(request.pose)
  if(after.some(x=>same(x.pose.translation,pose.translation)))fail('请指定独立的装配位置，不能重合。')
  // 新增位置先引用 01 的采用版。使用其他版必须单独确认。
  pos={...after[0],number:number(after.length),pose}
  after.push(pos)
  delta=pos.mass
 }else{
  pos=after.find(x=>x.number===request.number)
  if(request.action!=='adopt'||!pos||pos.rev===d.key)fail('请选择需要换版的装配位置。')
  const next=design(view,id,d.key)
  delta=next.mass!=null&&pos.mass!=null?next.mass-pos.mass:null
  Object.assign(pos,next)
 }
 const chain=parents(view,node,delta)
 const affected=view.s.nodes.filter(a=>a.type==='analysis'&&!a.standalone&&chain.some(x=>x.id===(a.input||a.parent)))
  .map(a=>({id:a.id,name:a.name,rev:a.rev,inputVersion:a.inputVersion,value:a.value,run:a.vtRun}))
 return {id,name:node.name,system:view.sys?.(),project:view.session?.projectId,current:d.key,snap:d.snap,
  request:structuredClone(request),number:pos.number,before,after,chain,affected}
}

export async function commitPosition(view,review,{verified=false,update=false}={}){
 const s=view.s,n=view.node(review.id),p=view.vt.part(review.id)
 const plan=positionPlan(view,review.id,review.request)
 if(!same(plan,review))fail('版本、质量、装配引用或分析已变化，请重新核对。')
 if(plan.after.length>1&&!verified)fail('请先核对定位、配合、接触、连接和载荷。')
 const add=plan.request.action==='add',index=plan.after.findIndex(x=>x.number===plan.number)
 const g=update&&plan.affected.some(a=>a.id==='engmode')&&view.node('engmode')
 const undo=[]
 const set=(object,key,value)=>{
  const own=Object.hasOwn(object,key),old=object[key]
  undo.push(()=>{if(own)object[key]=old;else delete object[key]})
  if(value===undefined)delete object[key];else object[key]=value
 }
 const {request,...snapshot}=plan
 const record={...snapshot,action:request.action,time:view.date(),id:view.uid('position-'),part:n.id}
 try{
  set(n,'assemblyPositions',structuredClone(plan.after))
  set(n,'assemblyChanges',[...(n.assemblyChanges||[]),record])
  if(index===0){
   set(p,'adopted',plan.current)
   if(n.id==='block')set(s,'assembly',plan.current)
  }
  for(const row of plan.chain){
   const a=view.node(row.id)
   set(a,'rev',row.next)
   set(a,'mass',row.after??undefined)
  }
  if(g){
   const rev=view.node(g.input||g.parent).rev
   for(const [key,value] of Object.entries({rev,value:'',mesh:'待重划',status:'待复算',inputVersion:(g.inputVersion||0)+1}))
    set(g,key,value)
   set(g,'vtRun',undefined)
   if(g.cases?.length)set(g,'cases',g.cases.map(c=>c.historic?c:{...c,rev,value:''}))
  }
  set(s,'log',[...s.log,record.time+'　'+n.name+' · 位置 '+plan.number+(add?' 新增 ':' 采用 ')+plan.after[index].rev])
  if(!await (view.session?.flush()??view.save()))fail('无法保存装配引用，已保留原版本。')
  return record
 }catch(error){
  for(const revert of undo.reverse())revert()
  throw error
 }
}
