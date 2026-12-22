import {positions,positionPlan,checkPosition} from './assembly-positions.js'

const mass=x=>x==null?'质量未登记':x+' kg'
const pose=p=>!p?'原记录未附定位资料':
 '固定配合 · '+p.datum+' · 平移 ('+p.translation.join(', ')+') mm · 绕固定轴 XYZ ('+p.rotation.join(', ')+') °'
const position=(E,item)=>'<div class="ve-box"><b>位置 '+E(item.number)+' · '+E(item.rev)+' · '+E(mass(item.mass))+
 '</b><p class="ve-sub">'+E(item.snap)+' · '+E(pose(item.pose))+'</p></div>'
export function inspectPosition(view,row){
 const {esc:E,s}=view
 try{
  const {part,ref}=checkPosition(view,row)
  view.modal(row.name+' · 只读','<p>'+E(view.node(ref.parent).name)+' · 采用 '+E(ref.rev)+'</p>'+
   position(E,ref)+'<div class="ve-act"><button class="btn" data-position-inspect>回看采用版</button></div>',box=>{
    box.querySelector('[data-position-inspect]').onclick=()=>{
     if(s!==view.s)return view.toast('系统已切换，请重新核对。')
     try{checkPosition(view,row);view.vt.inspectDesign(part,ref.snap)}
     catch(error){view.toast(error.message)}
    }
   })
 }catch(error){view.toast(error.message)}
}
const parents=(E,list)=>list.map(x=>'<p>'+E(x.name)+'　'+E(x.rev||'未保存')+' → '+E(x.next)+
 '　'+E(mass(x.mass))+' → '+E(mass(x.after))+'</p>').join('')
function changes(E,n){
 return [...(n.assemblyChanges||[])].reverse().map(x=>
  '<details data-position-history><summary>'+E(x.time)+' · '+(x.action==='add'?'新增':'采用')+' · 位置 '+E(x.number)+
  ' · '+E(x.chain.at(-1)?.next)+'</summary>'+parents(E,x.chain)+
  ['before','after'].map(k=>'<h4>'+(k==='before'?'变更前':'变更后')+'</h4>'+x[k].map(p=>position(E,p)).join('')).join('')+
  '</details>').join('')||'<p class="ve-sub">尚无装配采用记录</p>'
}

function placement(number){
 const vector=(key,label)=>'<label class="ve-field">'+label+'<span class="ve-row">'+['X','Y','Z'].map((axis,i)=>
  '<input style="min-width:0;width:30%" type="number" step="any" aria-label="'+number+' '+label+' '+axis+
  '" data-vector="'+key+'" value="'+(i===0&&key==='translation'&&number!=='01'?'':'0')+'" placeholder="'+axis+'">').join('')+'</span></label>'
 return '<fieldset data-position="'+number+'"><legend>位置 '+number+' · 固定配合</legend>'+
  '<label class="ve-field">定位基准<input data-datum maxlength="80" placeholder="填写定位基准与装配坐标系"></label>'+
  vector('translation','平移 (mm)')+vector('rotation','转角 (°)')+'</fieldset>'
}

export function openPositions(view,id){
 const {esc:E}=view,state=view.s,n=view.node(id),d=view.vt.current(id)
 let rows
 try{rows=positions(view,n)}catch(error){return view.toast(error.message)}
 const first=rows.find(x=>x.rev!==d.key)
 const canEdit=!d.history&&!d.trial&&!d.dirty&&!view.active()?.vtLook
 const history='<h3>装配历史 · 只读</h3>'+changes(E,n)
 const valid=()=>state===view.s&&view.node(id)===n&&view.vt.current(id)?.snap===d.snap&&
  JSON.stringify(positions(view,n))===JSON.stringify(rows)
 function confirm(plan,box){
  const q=s=>box.querySelector(s)
  q('#adoptconfirm').onclick=async e=>{
   const button=e.currentTarget
   if(button.disabled)return
   button.disabled=true
   try{
    if(!valid())throw Error('装配或设计已变化，请重新核对。')
    const result=await view.vt.savePosition(plan,{verified:q('[data-position-verified]')?.checked,update:q('#eupdate')?.checked})
    if(result&&state===view.s){
     view.close();view.render()
     view.toast('已保存装配位置 '+result.number+'，未启动求解。')
    }
   }catch(error){button.disabled=false;view.toast(error.message)}
  }
 }
 function preview(request){
  try{
   if(!valid())throw Error('装配或设计已变化，请重新核对。')
   const plan=positionPlan(view,id,request),adding=request.action==='add'
   const target=plan.after.find(x=>x.number===plan.number),prior=plan.before.find(x=>x.number===plan.number)
   view.modal(adding?'确认新增装配位置':'确认装配采用',
    '<h3>'+E(n.name)+' · 位置 '+plan.number+'　'+(prior?E(prior.rev)+' → ':'新增 ')+E(target.rev)+'</h3>'+
    (prior?'<p>'+E(mass(prior.mass))+' → '+E(mass(target.mass))+'</p>':'')+
    plan.after.map(p=>position(E,p)).join('')+'<h4>影响范围</h4>'+parents(E,plan.chain)+
    '<p>待复核分析　'+(plan.affected.map(a=>E(a.name)+' · '+E(a.rev)).join('、')||'未发现直接引用')+'</p>'+
    '<div class="ve-note">保留旧版装配与历史运行。只更新所选位置和上级装配，整机分析需单独更新。</div>'+
    (plan.after.length>1?'<label class="ve-row"><input type="checkbox" data-position-verified> 已人工核对基准、变换、固定配合、接触、连接和载荷，无冲突或缺失。</label>':'')+
    (plan.affected.some(a=>a.id==='engmode')?'<label class="ve-row"><input id="eupdate" type="checkbox">更新整机模态输入，暂不求解</label>':'')+
    '<div class="ve-act">'+view.button('close','取消','','btn')+'<button id="adoptconfirm" class="btn primary">'+
    (adding?'新增位置 '+plan.number:'采用 '+E(target.rev))+'</button></div>',box=>confirm(plan,box),590)
  }catch(error){view.toast(error.message)}
 }
 function add(){
  const next=String(rows.length+1).padStart(2,'0')
  view.modal('复用零件 · 新增位置 '+next,'<p>'+E(n.name)+' · 引用位置 01 的 '+E(rows[0].rev)+
   '，可在保存后独立采用其他正式版。</p><div class="ve-note">按父装配坐标系登记平移及依次绕固定轴 X、Y、Z 的旋转。只保存人工核对的定位资料，不执行几何装配或配合求解。</div>'+
   (rows[0].pose?'':placement('01'))+placement(next)+'<div class="ve-act">'+view.button('close','取消','','btn')+
   '<button class="btn primary" data-position-next>预览影响</button></div>',box=>{
    const read=num=>{
     const group=box.querySelector('[data-position="'+num+'"]')
     const vector=key=>Array.from(group.querySelectorAll('[data-vector="'+key+'"]'),el=>el.valueAsNumber)
     return {datum:group.querySelector('[data-datum]').value,mate:'fixed',units:'mm',translation:vector('translation'),rotation:vector('rotation')}
    }
    box.querySelector('[data-position-next]').onclick=()=>preview({action:'add',pose:read(next),origin:rows[0].pose||read('01')})
   },540)
 }
 if(canEdit&&first&&rows.length===1)return preview({action:'adopt',number:first.number})
 view.modal('装配位置 · '+n.name,'<p>当前查看 '+E(d.label)+' · 所属装配 '+E(view.node(n.parent).name)+'</p>'+
  (canEdit?'':'<div class="ve-note">仅查看正式引用。请在已保存的正式设计下操作。</div>')+
  rows.map(p=>position(E,p)+(canEdit&&p.rev!==d.key?'<button class="btn" data-position-adopt="'+p.number+'">位置 '+p.number+' 采用 '+E(d.key)+'</button>':'')).join('')+
  (canEdit?'<div class="ve-act"><button class="btn primary" data-position-add>新增装配位置</button></div>':'')+history,box=>{
   box.querySelector('[data-position-add]')?.addEventListener('click',add)
   for(const b of box.querySelectorAll('[data-position-adopt]'))b.onclick=()=>preview({action:'adopt',number:b.dataset.positionAdopt})
  },610)
}
