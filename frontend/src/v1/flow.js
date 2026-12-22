// Flow · object references, display groups, typed links and execution previews.
import {availableTrials,runTrials} from './trial-groups.js'
import {placement} from './assembly-positions.js'
import {inspectPosition} from './position-panel.js'
import {previewBinding,commitBinding,undoBinding,flowInputIssue,groupMembers,groupPlan} from './flow-bindings.js'
(function(){
'use strict';
const W=window.VE, icon=W.ico, esc=x=>W.esc(String(x??'')), uid=()=>W.uid('group'), by=id=>{const n=W.node(id);return n?.standalone?undefined:n},
  membersOfFlow=()=>W.flowNodes(W.s),
  nlabel={group:'工况组',case:'工况',assembly:'总成',part:'零件',analysis:'分析',req:'需求',doc:'资料',plugin:'插件'},
  glyph={group:'folder',case:'layers-2',assembly:'boxes',part:'box',analysis:'activity',req:'list-checks',doc:'file-text',plugin:'puzzle'},
  live=id=>W.s.jobs.find(j=>j.node===id&&(!W.vt||W.vt.jobMatches(j))&&['running','queued'].includes(j.status))||([W.s.jobs.find(j=>j.node===id&&(!W.vt||W.vt.jobMatches(j)))].find(j=>j?.status==='blocked')),
  running=id=>W.s.jobs.find(j=>j.node===id&&(!W.vt||W.vt.jobMatches(j))&&['running','queued'].includes(j.status)),
  xy=(x,y)=>({x,y}), copy=x=>JSON.parse(JSON.stringify(x));
const wide=182, small=82, mounts=new Set(), undos=new WeakMap();
function btn(code,label,ic='',cls='',id='',title=''){
  return '<button type="button" class="fl-b '+cls+'" data-fl="'+esc(code)+'" data-fi="'+esc(id)+'" title="'+esc(title||label)+'" aria-label="'+esc(title||label)+'">'+(ic?icon(ic,15):'')+esc(label)+'</button>'
}
// V/T is a view over a part, never a second object or an extra graph connection.
const flowViews=new WeakMap();
function ownerPart(n){
 const seen=new Set();
 while(n&&!seen.has(n.id)){
   if(n.type==='part')return n;
   seen.add(n.id);n=by(n.input||n.forAnalysis||n.parent)
 }
}
const design=n=>n?.type==='part'&&!n[placement]?W.vt?.current(n.id):undefined;
function blockPreview(mm,angled){
  const top='var(--ve-top)',wall='var(--ve-side)',edge='var(--ve-edge)',hole='var(--ve-hole)',deep='var(--ve-core)',rib='var(--ve-rib)'
  const pt=(x,y,z)=>[146+x*.89-y*.74,154+x*.322+y*.399-z]
  let html='<svg role="img" aria-label="气缸体示意图，蓝色加强筋厚度 '+mm+' 毫米" viewBox="0 0 505 370" preserveAspectRatio="xMidYMid meet">'
  const poly=(pts,fill,stroke=edge,w=1)=>{html+='<polygon points="'+pts.map(p=>pt(...p).join(',')).join(' ')+'" fill="'+fill+'" stroke="'+stroke+'" stroke-width="'+w+'" stroke-linejoin="round"/>'}
  function box(x,y,z,w,d,h,face=wall,cap=top,side=deep){
   let r=x+w,b=y+d,a=z+h
   poly([[r,y,z],[r,b,z],[r,b,a],[r,y,a]],side)
   poly([[x,b,z],[r,b,z],[r,b,a],[x,b,a]],face)
   poly([[x,y,a],[r,y,a],[r,b,a],[x,b,a]],cap)
  }
  function circle(x,y,z,r,fill,vertical=false,stroke=edge){
   const p=pt(x,y,z)
   html+='<circle transform="matrix(.89 .322 '+(vertical?'0 1':'-.74 .399')+' '+p.join(' ')+')" r="'+r+'" fill="'+fill+'" stroke="'+stroke+'" stroke-width="1.3"/>'
  }
  poly([[-7,-6,-8],[381,-6,-8],[381,158,-8],[-7,158,-8]],'var(--ve-shadow)','none')
  box(-7,-6,0,384,160,13)
  box(2,4,13,366,140,110)
  box(2,143,81,366,4,5,top)
  box(2,144,22,366,5,4,top)
  for(let i=0;i<5;i++){
   let width=1.85*mm
   box(12+i*86.5-width/2,144,13,width,10,110,rib,rib,'var(--ve-blue)')
  }
  if(angled)for(let i=0;i<4;i++){
   const x=12+i*86.5
   for(let side=0;side<2;side++){
    const a=x+side*86.5,b=x+(1-side)*86.5
    poly([[a-4,154,18],[a+4,154,18],[b+4,154,120],[b-4,154,120]],rib)
   }
  }
  for(let i=0;i<4;i++){
   const x=55+i*86.5
   circle(x,145,58,18,deep,true)
   circle(x,151,58,17,top,true)
   circle(x,151,58,9,hole,true)
  }
  box(368,15,20,5,119,87,wall,top,wall)
  box(373,23,26,4,103,74,deep,top,deep)
  for(const y of [32,72,112])box(377,y,26,4,6,74)
  box(-4,-4,123,378,156,15)
  for(let i=0;i<4;i++){
   const x=55+i*86.5
   circle(x,74,138,40,wall)
   circle(x,74,138,36,hole)
   circle(x,74,138,33,deep)
   circle(x-4,79,138,26,hole,false,'none')
  }
  for(let i=0;i<5;i++)for(let j of [13,135]){
   circle(11+i*87,j,138,6.5,wall)
   circle(11+i*87,j,138,4,hole)
  }
  return html+'</svg>'
 }
W.flowPreview=(id,row)=>{
 const rib=Number(row?.rib);
 const image=id==='block'&&rib>0&&Number.isFinite(rib)?blockPreview(rib,!!row.angled):
   window.VE_ASSETS?.[id]?'<img alt="" draggable="false" src="'+esc(W.img(id))+'">':icon('box',36);
 return '<span class="fl-vt-preview">'+image+'</span>'
};
function state(){
  const s=W.s;
  if(!s.graph?.pos){
    const ids=['modal','stress','buckling'].filter(by);
    s.graph={pos:{},groups:ids.length>=2?[{id:'first',name:'缸体结构验证',ids,fold:false}]:[],hide:false,m:'graph',pick:[],snap:true,cam:null,filter:'',search:''};
  }
  const g=s.graph;
  if(g.preUpgrade?.pos===g.pos)g.preUpgrade=copy(g.preUpgrade);
  g.groups.forEach(c=>c.ids=[...new Set(c.ids)].filter(by)); g.groups=g.groups.filter(c=>c.ids.length>1||c.trials&&c.ids.length&&c.members?.length>=2);
  g.pick=g.pick.filter(by);
  for(const n of membersOfFlow())if(!Object.hasOwn(g.pos,n.id))g.pos[n.id]=xy(0,0);
  return g;
}
const currentGroup=id=>state().groups.find(c=>c.ids.includes(id));
const bounds=rs=>{
  if(!rs.length)return {x:0,y:0,w:800,h:550};
  const minX=Math.min(...rs.map(p=>p.x)),minY=Math.min(...rs.map(p=>p.y));
  return {x:minX,y:minY,w:Math.max(...rs.map(p=>p.x+p.w))-minX,h:Math.max(...rs.map(p=>p.y+p.h))-minY};
};
const rect=n=>({...W.s.graph.pos[n.id],w:wide,h:(n.id==='engine'&&W.s.systemKey||['block','head','modal','stress'].includes(n.id))?125:n.type==='case'?60:68});
function groupBox(c,expanded=false){
  const b=bounds(c.ids.map(i=>rect(by(i))));
  return {x:b.x-15,y:b.y-44,w:c.fold&&!expanded?wide+30:b.w+30,h:c.fold&&!expanded?78:b.h+61};
}
// The tree follows object ownership. Visual groups and links never reparent an object.
// Case rows are read-only references and are not additional jobs or Flow objects.
function hierarchy(){
 const items=W.flowItems(W.s),map=new Map(items.map(n=>[n.id,n])),kids=new Map(),owner=new Map(),roots=[];
 const many=k=>kids.get(k)||[];
 function attach(n,p){
   if(p&&map.has(p)&&p!==n.id){
     const seen=new Set([n.id]);let cur=p;
     while(cur&&!seen.has(cur)){seen.add(cur);cur=owner.get(cur)}
     if(!cur){owner.set(n.id,p);if(!kids.has(p))kids.set(p,[]);kids.get(p).push(n);return}
   }
   roots.push(n);
 }
 for(const n of items)attach(n,map.has(n.counterpart)?n.counterpart:n.parent);
 for(const n of items)if(n.type==='analysis'){
   const cases=W.flowCases(n);
   cases.forEach((item,i)=>{
     let id='@case/'+n.id+'/'+i;while(map.has(id))id+=':';
     const own=i>0||item.historic;
     const row={id,type:'case',name:item.name||'工况 '+(i+1),caseId:item.id??String(i),parent:n.id,rev:item.historic?item.rev:own?item.rev||n.rev:n.rev,
       kind:n.kind,value:(own?item.value:n.value)??'',solver:item.solver||n.solver,status:own?item.status||(item.value?'已完成':status(n)):status(n),historic:item.historic,projection:!n.cases?.length};
     map.set(id,row);attach(row,n.id)
   })
 }
 const path=id=>{const ids=[];for(let k=owner.get(id);k;k=owner.get(k))ids.unshift(k);return ids};
 const mainPath=new Set([...path(W.s.selected),W.s.selected,'blockGroup','block','cap']);
 const init=[...kids.keys()].filter(k=>owner.has(k)&&!mainPath.has(k));
 return {items,map,kids,many,owner,roots,path,init};
}
function status(n){
  if(n[placement])return n.status;
  if(n.type==='group')return '画布分组';
  if(n.type==='case')return n.historic?'历史记录':n.status;
  const j=live(n.id);
  if(j)return j.status==='running'?j.stage||'计算中':j.status==='blocked'?'等待输入':'排队中';
  if(n.flowMissing?.length)return '待补输入';
  if(flowInputIssue(W.s,n))return '待复核';
  if(n.type==='req')return W.requirementStatus(n.id);
  if(n.type==='analysis'&&n.rev!==W.s.rev&&n.input==='block'&&design(by('block'))?.key!==n.rev)return '可更新';
  return n.status||({doc:'工程资料',assembly:'当前配置',part:'已保存',analysis:'待配置',req:'待验证',plugin:'待运行'}[n.type]||'')
}
function mood(n){const t=status(n);return /未达标|失败|错误/.test(t)?'bad':/完成|达标|就绪|已采信/.test(t)?'ok':/待|更新|过期|失效/.test(t)?'warn':'blue'}
function meta(n,items) {
  if(n[placement])return n.mass==null?'质量未登记':n.mass+' kg';
  if(n.type==='group')return n.sub.length+' 个分析';
  if(n.type==='case')return n.value||'尚无结果';
  if(n.type==='req'&&n.goal)return n.goal;
  if(n.type==='analysis')return n.value||n.solver||n.kind;
  if(n.id==='req1')return '≥ '+W.s.threshold+' Hz';
  if(n.type==='plugin')return n.solver||'工程工具';
  if(n.type==='doc')return '报告 · 文档';
  if(n.type==='assembly'){const parts=items.filter(x=>x.parent===n.id&&x.type==='part').length,sets=items.filter(x=>x.parent===n.id&&x.type==='assembly').length;return [sets?sets+' 个机构':'',parts?parts+' 个零件':''].filter(Boolean).join(' · ')||'空装配'}
  if(n.id==='block')return (W.s.cadDirty?'草稿 ':'')+(W.s.cadDirty?W.s.rib:design(n)?.rib??W.s.rib)+' mm';
  return n.mass?n.mass+' kg':membersOfFlow().filter(t=>t.type==='analysis'&&t.input===n.id).length+' 项分析';
}
const undoStack=()=>{if(!undos.has(W.s))undos.set(W.s,[]);return undos.get(W.s)};
function remember(){
  const g=state(),u=undoStack();
  u.push({pos:copy(g.pos),groups:copy(g.groups),manual:copy(g.manual||[]),layoutKey:g.layoutKey,cam:copy(g.cam)});
  if(u.length>40)u.shift();
}
W.undoFlow=()=>{
  const u=undoStack(),x=u[u.length-1];if(!x)return W.toast('当前没有可撤销的画布编辑');
  if(x.binding)return undoLink(u,x);
  const g=state();Object.assign(g,{pos:x.pos,groups:x.groups,manual:x.manual,layoutKey:x.layoutKey,cam:x.cam,pick:[]});
  u.pop();W.render();W.toast('已还原上次画布操作');
};
W.group=(ids,name='工况组')=>{
  const g=state(), members=[...new Set(ids)].filter(id=>by(id)&&!g.groups.some(c=>c.ids.includes(id)));
  if(members.length<2){W.toast('请先选择至少两个未分组的节点');return}
  remember();
  const c={id:uid(),name,ids:members,members:groupMembers(W.s,members),fold:false};g.groups.push(c);
  const x=Math.max(468,...membersOfFlow().filter(n=>!members.includes(n.id)).map(n=>rect(n).x+wide+80));
  let y=90;members.forEach(id=>{g.pos[id]=xy(x,y);y+=rect(by(id)).h+28});
  g.cam=null;g.pick=[];W.save();return c;
};
W.locate=(id,caseId)=>{for(const f of mounts)f(id,caseId)};
function rootFor(id){
  let n=by(id);if(!n)return 'engine';
  if(n.type==='analysis')return n.input||n.parent||'block';
  return ['assembly','part'].includes(n.type)?id:n.parent||'engine';
}
function target(id){
  const n=by(id);if(!n)return;
  W.select(id);
  if(n.type==='assembly')return W.detail(id);
  W.open(({analysis:'cae',part:'cad',req:'req',plugin:'plugins',doc:'docs'})[n.type]||'flow',id)
}
function fitPanel(title,body,accept,ok='确定',more=''){
  W.modal(title,'<div class="fl-form">'+body+'<div class="fl-err" role="alert"></div><footer>'+more+'<div></div><button type="button" class="btn" data-flcancel>取消</button><button type="button" class="btn primary" data-flok>'+ok+'</button></footer></div>',el=>{
    el.querySelector('[data-flcancel]').onclick=W.close;
    el.querySelector('[data-flok]').onclick=()=>accept(el,msg=>{el.querySelector('.fl-err').textContent=msg});
    el.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.tagName==='INPUT'){e.preventDefault();el.querySelector('[data-flok]').click()}})
  })
}
W.flowInputIssue=flowInputIssue;
W.connectFlow=(a,b)=>link(a,b);
function editable(){
  const tab=W.active?.();
  if(tab?.vtLook||tab?.readOnly)throw Error('历史版本只读，请返回当前工作页');
}
const persist=()=>W.session.flush();
async function undoLink(u,entry){
  const s=W.s;
  try{
    editable();
    await undoBinding(s,entry.binding,persist);
    u.splice(u.indexOf(entry),1);
    if(W.s===s){W.render();W.toast('已还原连接与输入')}
  }catch(error){W.toast(error.message)}
}
async function saveLink(preview,label,el,fail){
  const u=undoStack(),s=W.s;
  try{
    editable();
    const binding=await commitBinding(s,preview,{id:W.uid('edge'),label,persist});
    u.push({binding});if(u.length>40)u.shift();
    if(W.s!==s)return;
    if(el?.isConnected)W.close();
    W.render();W.toast(preview.request.remove?'已断开本条关系，保留原运行':preview.affected.length?'已更新输入，运行前请复核映射':'已保存关联，原输入保持不变')
  }catch(error){if(el?.isConnected)fail(error.message);else W.toast(error.message)}
}
function impactText(plan){
  const {binding,oldSource,affected,from,to}=plan;
  const source=n=>[n.name,n.rev,n.vtSnap].filter(Boolean).join(' ');
  const before=oldSource&&oldSource!==from?'替换 '+source(oldSource)+' → '+source(from)+'。':oldSource?'更新绑定。':'新增绑定。';
  const review=plan.geometry?'请复核几何、材料、支承、接触和网格。':'';
  return (binding?before+binding.output+' → '+binding.input+' · '+binding.unit+'。'+review:'断开 '+source(from)+' → '+source(to)+' 的输入。')+
    '待复核 '+affected.map(n=>n.name).join('、')+'。保留原运行，确认后不自动执行。'
}
function link(a,b,index=-1){
  const x=by(a),y=by(b);if(!x||!y)return;
  if(a===b)return W.toast('不能连接自身');
  if(x.type==='doc'&&y.type==='doc')return W.toast('文档之间请在资料页添加引用');
  const old=W.s.edges[index],ordinary=(x.type==='doc'||y.type==='doc')?'资料依据':'普通关联';
  const plans={},errors={};
  for(const kind of ['reference','data']){
    try{editable();plans[kind]=previewBinding(W.s,{a,b,kind,index})}
    catch(error){errors[kind]=error.message}
  }
  if(!plans.reference&&!plans.data)return W.toast(errors.data);
  const chosen=old?.kind||'reference';
  const option=(kind,title,detail)=>'<label class="fl-opt"><input type="radio" name="fl-kind" value="'+kind+'" '+(!plans[kind]?'disabled':chosen===kind?'checked':'')+'><span><strong>'+esc(title)+'</strong><small>'+esc(errors[kind]||detail)+'</small></span></label>';
  const options='<div class="fl-duo"><strong>'+esc(x.name)+' '+esc(x.rev)+'</strong>'+icon('arrow-right',17)+'<strong>'+esc(y.name)+' '+esc(y.rev)+'</strong></div>'+
    option('reference',ordinary,plans.reference?.disconnect?impactText(plans.reference):'记录来源和说明。不会改变计算输入。')+
    option('data','数据连接 · '+(plans.data?.binding.port||'无兼容接口'),plans.data&&impactText(plans.data))+
    '<label>关系说明（可选）<input id="fl-note" maxlength="24" value="'+esc(old?.label||'')+'" placeholder="留空时按连接类型命名"></label>';
  fitPanel(old?'编辑连接':'确认连接',options,(el,fail)=>{
    const plan=plans[el.querySelector('[name="fl-kind"]:checked')?.value];
    if(!plan)return fail('请选择可用的连接类型');
    const label=el.querySelector('#fl-note').value.trim()||plan.binding?.port||ordinary;
    return saveLink(plan,label,el,fail)
  },old?'保存连接':'确认连接')
}
function unlink(index){
  const e=W.s.edges[index];if(!e)return;
  try{
    editable();
    const plan=previewBinding(W.s,{a:e.a,b:e.b,kind:e.kind,index,remove:true});
    if(e.kind!=='data')return saveLink(plan,e.label);
    fitPanel('核对断开影响','<p>'+esc(impactText(plan))+'</p>',(el,fail)=>saveLink(plan,e.label,el,fail),'断开连接');
  }catch(error){W.toast(error.message)}
}
function runGroup(c,retry){
  const s=W.s;
  try{
    editable();
    if(c.trials)return runTrials(W,c,retry?'missing':'all')
    const plan=groupPlan(W,s,c,retry);
    const rows=plan.rows.map(row=>'<li><div><b>'+esc(row.name)+'</b><small>'+esc([row.rev,row.condition,row.solver,row.strategyId].filter(Boolean).join(' · '))+'</small></div><span>'+esc(row.reason||'待提交')+'</span></li>');
    fitPanel('运行组内任务 · '+c.name,'<ul class="fl-listlinks">'+rows.join('')+'</ul><p class="fl-note">仅提交组内 '+plan.ids.length+' 项。组外依赖只读取已有结果。</p>',(el,fail)=>{
      if(!plan.ids.length)return fail('组内没有符合条件的可运行任务');
      try{
        editable();
        if(s!==W.s||!s.graph.groups.includes(c)||groupPlan(W,s,c,retry).stamp!==plan.stamp)return fail('组成员或输入已变化，请重新预览');
        W.close();W.run(plan.ids)
      }catch(error){fail(error.message)}
    },'确认运行')
  }catch(error){W.toast(error.message)}
}
function caption(n){
  return '<span class="fl-sym fl-'+esc(n.type)+'">'+icon(glyph[n.type]||'circle',16)+'</span><strong title="'+esc(n.name)+'">'+esc(n.name)+'</strong>';
}
function groupEdit(c){
  fitPanel('重命名分组','<label>分组名称<input maxlength="32" id="fl-group" value="'+esc(c.name)+'"></label>',(el,fail)=>{
    const name=el.querySelector('#fl-group').value.trim();if(!name)return fail('填写分组名称');
    remember();c.name=name;W.close();W.render()
  },'保存');
}
W.flow=(el,id)=>{
 const s=W.s,g=state(), $=sel=>el.querySelector(sel);
 let pickedEdge=-1, pickGroup='',drag=null, connect='', preview=null, lastClick=null,space=false,panning=false,cam=null;
 el.innerHTML='<section class="fl-main" aria-label="VibeFlow 关系与执行"><div class="fl-top"></div><div class="fl-vt-rail"></div><div class="fl-vt-dock" aria-label="并排查看同版方案"></div><div class="fl-view"></div></section>';
 const root=$('.fl-main'),top=$('.fl-top'),view=$('.fl-view');
 const point=(x,y)=>{const r=view.getBoundingClientRect();return xy((x-r.left-view.clientWidth/2)/cam.k+cam.x,(y-r.top-view.clientHeight/2)/cam.k+cam.y)};
 function topBar(){
   top.innerHTML='<div class="fl-toggle">'+btn('graph','关系图','workflow',g.m==='graph'?'on':'')+btn('table','表格','table-2',g.m==='table'?'on':'')+'</div><div class="fl-grow"></div>'+
    (by('block')?btn('impact','变更影响','git-compare','fl-less'):'')+btn('add','新建节点','plus','fl-add')+btn('an','新建分析','activity','fl-primary')
 }
 const tree=hierarchy(), get=k=>tree.map.get(k), kids=k=>tree.many(k), parent=k=>tree.owner.get(k);
 const isCase=n=>n?.type==='case', source=n=>isCase(n)?get(parent(n.id)):n;
 const chosen=()=>W.selectedPosition(s,tree.map)?.id||(g.caseKey&&parent(g.caseKey)===s.selected?g.caseKey:s.selected);
 const previousPicks=()=>new Set(g.pick.length?g.pick:!get(chosen())?.[placement]&&by(s.selected)?[s.selected]:[]);
 const description=n=>meta(n,tree.items);
 const ui=flowViews.get(s)||{open:'',x:0,y:0,offset:0};
 flowViews.set(s,ui);
 const rail=$('.fl-vt-rail'),dock=$('.fl-vt-dock');
 function rememberScroll(){
   const scroller=$('.fl-scroll');
   if(scroller){ui.x=scroller.scrollLeft;ui.y=scroller.scrollTop}
   if(dock.childElementCount)ui.offset=dock.scrollLeft;
 }
 function planUI(){
   if(!W.vt)return;
   const row=get(chosen());
   if(row?.[placement]){
    rail.innerHTML='<strong>'+esc(row.name)+'</strong><small>装配引用 · 采用 '+esc(row.rev)+' · 只读</small>'+btn('go','位置详情','eye','',row.id);
    dock.replaceChildren();return
   }
   const part=ownerPart(source(get(chosen()))),active=design(part),k=part?.id;
   const diff=membersOfFlow().filter(n=>{const v=design(n);return v&&v.key!==v.adopted});
   const open=g.m==='graph'&&active&&k===ui.open;
   const title=active?part.name+' · '+active.label+' · '+active.name:'';
   if(!W.isExample()&&!membersOfFlow().some(n=>n.type==='part'||n.modelRef||n.scDraft||n.stepMesh)){
    rail.innerHTML='<small>尚无模型，请新建零件或导入 STEP。</small>'+W.button('add','新建零件','plus','btn')+W.button('import','导入 STEP','file-input','btn');
    dock.replaceChildren();return
   }
   rail.innerHTML=(active?
    '<strong title="'+esc(title)+'">'+esc(part.name)+'</strong>'+versionLink(part,active.label)+
    '<small class="'+(active.key!==active.adopted?'diff':'')+'">总成采用 '+esc(active.adopted)+'</small>'+
    (g.m==='graph'?btn('vtExpand',open?'收起方案':'展开方案',open?'chevron-up':'chevron-down',open?'on':'',k):'')+
    btn('vtCompare','方案对比','git-compare','',k)+btn('vtHistory','历史','history','',k,'CAD 修改与仿真历史 · '+part.name):
    diff.length?'<small>'+diff.length+' 个零件正在查看其他设计</small>':'')+
    (diff.length?btn('vtReset','回到采用版','rotate-ccw','fl-vt-reset','','全部切换到总成采用版'):'');
   rail.querySelector('[data-fl="vtExpand"]')?.setAttribute('aria-expanded',String(!!open));
   if(dock.childElementCount)ui.offset=dock.scrollLeft;
   if(!open){dock.replaceChildren();return}
   // The strip compares siblings of one formal version only and is never persisted in the flow.
   const siblings=W.vt.list(k).filter(v=>v.base===active.base).sort((a,b)=>a.trial.localeCompare(b.trial,'zh-CN',{numeric:true}));
   dock.innerHTML=siblings.map(v=>{
     const current=v.key===active.key,adopted=v.key===active.adopted;
     const info=[v.rib!=null?'筋厚 '+v.rib+' mm':'',v.mass!=null?v.mass+' kg':''].filter(Boolean);
     const results=W.vt.results(k,v.key).map(r=>{
       const text=r.value||r.status||'未求解';
       return '<span title="'+esc(r.name+' · '+text)+'"><em>'+esc(r.name||r.kind)+'</em><b>'+esc(text)+'</b></span>'
     }).join('');
     return '<button type="button" class="fl-vt-card" data-fl="vtChoose" data-fi="'+esc(k)+'" data-key="'+esc(v.key)+'" aria-pressed="'+current+'" title="查看 '+esc(v.label+' · '+v.name)+'">'+
       '<span class="fl-vt-heading"><b>'+esc(v.label)+'</b>'+(adopted?'<small>总成采用</small>':'')+(current?'<small>查看中</small>':'')+'</span>'+
       '<span class="fl-vt-body">'+W.flowPreview(k,v)+'<span><b>'+esc(v.name)+'</b>'+info.map(t=>'<span>'+esc(t)+'</span>').join('')+'</span></span>'+
       '<span class="fl-vt-results">'+(results||'暂无仿真记录')+'</span></button>'
   }).join('')+btn('vtNew','新建方案','plus','fl-vt-new',k);
   dock.scrollLeft=ui.offset;
   const selected=dock.querySelector('[aria-pressed=true]');
   if(selected&&ui.last!==active.key){
     const d=selected.getBoundingClientRect(),r=dock.getBoundingClientRect();
     if(d.left<r.left||d.right>r.right)dock.scrollLeft+=d.left-r.left-10
   }
   ui.last=active.key
 }
 const currentType=n=>n.counterpart?'对算方案':nlabel[n.type]||'工程对象';
 const expandedLabel=(n,closed)=> (closed?'展开':'收起')+n.name+' · '+(g.m==='table'&&folders?folders.many(n.id):kids(n.id)).length+' 个子项';
 if(!Array.isArray(g.treeFold))g.treeFold=tree.init.slice();
 if(!Array.isArray(g.branchFold))g.branchFold=tree.init.slice();
 if(!Array.isArray(g.manual))g.manual=[];
 if(!s.activeCase)s.activeCase={};
 if(!Array.isArray(g.filteredFold))g.filteredFold=[];
 if(!Array.isArray(g.columns))g.columns=['type','rev','value','status'];
 // The DOM uses the prototype's ordinal keys. Rebind by owner and case id after a V/T switch.
 if(g.caseKey){
   const current=kids(s.selected).find(n=>isCase(n)&&n.caseId===s.activeCase[s.selected]);
   g.caseKey=current?.id||'';
 }
 let visible=[],exposed=new Map(),renderGroups=[],level=new Map(),lastRows=[];
 function visibleGroup(c){return {...c,ids:c.ids.filter(i=>exposed.get(i)===i)}}
 function repaintTree(){
   const closed=new Set(g.branchFold);
   for(const c of g.groups)if(c.fold)for(const member of c.ids)closed.add(member);
   visible=[];exposed=new Map();level=new Map();
   function see(n,depth,anchor){
     level.set(n.id,depth);
     if(!anchor)visible.push(n);
     exposed.set(n.id,anchor||n.id);
     const hidden=anchor||(closed.has(n.id)?n.id:null);
     for(const c of kids(n.id))see(c,depth+1,hidden);
   }
   tree.roots.forEach(n=>see(n,0,null));
   renderGroups=g.groups.map(visibleGroup).filter(c=>c.ids.length);
 }
 const foldedGroup=id=>renderGroups.find(c=>c.fold&&c.ids.includes(id));
 const anchorOf=id=>{const a=exposed.get(id);return foldedGroup(a)?.id||a};
 const allNodes=()=>visible.filter(n=>!foldedGroup(n.id));
 const boxOf=n=>{const key=exposed.get(n.id),c=foldedGroup(key);return c?groupBox(c):rect(get(key)||n)};
 function layout(force=false){
   const signature=JSON.stringify([visible.map(n=>[n.id,parent(n.id)]),renderGroups.map(c=>c.ids)]);
   if(g.layoutKey===signature&&!force)return;
   const pinned=new Set(force?[]:g.manual),blocks=new Map(),lanes=new Map(),order=new Map();
   const pad=21;
   for(const c of renderGroups)for(const key of c.ids)blocks.set(key,c);
   for(const n of visible){
     const c=blocks.get(n.id),ids=c?c.ids:[n.id];
     if(c&&order.has(c.id))continue;
     if(c)order.set(c.id,true);
     const depth=Math.max(...ids.map(k=>level.get(k)));
     const size=ids.reduce((h,id)=>h+rect(get(id)).h+pad,0)+(c?63:0);
     if(!lanes.has(depth))lanes.set(depth,[]);
     lanes.get(depth).push({ids,c,size});
   }
   const occupied=[];
   function boundsOf(ids,c){return c?groupBox(c,true):rect(get(ids[0]))}
   for(const rows of lanes.values())for(const row of rows){
     row.pinned=row.ids.some(k=>pinned.has(k));
     if(row.pinned)occupied.push(boundsOf(row.ids,row.c));
   }
   const height=Math.max(0,...[...lanes.values()].map(rows=>rows.reduce((h,r)=>h+r.size,0)));
   for(const [depth,rows] of lanes){
     const total=rows.reduce((h,r)=>h+r.size,0);
     let y=Math.round((height-total)*(depth?.37:.5));
     for(const {ids,c,size,pinned:pin} of rows){
       if(pin){y+=size;continue}
       const x=depth*247;
       const tile={x:x-(c?15:0),y,w:wide+(c?30:0),h:size-pad};
       let hit;
       while((hit=occupied.find(r=>r.x<tile.x+tile.w+8&&tile.x<r.x+r.w+8&&r.y<tile.y+tile.h+8&&tile.y<r.y+r.h+8)))tile.y=hit.y+hit.h+pad;
       occupied.push(tile);
       let inner=tile.y+(c?44:0);
       for(const k of ids){g.pos[k]=xy(x,inner);inner+=rect(get(k)).h+pad}
       y=tile.y+size;
     }
   }
   g.layoutKey=signature;
 }
 function uncover(id,field){
   const route=tree.path(id);
   g[field]=g[field].filter(k=>!route.includes(k));
   if(field==='branchFold')for(const c of g.groups){
     if(c.ids.some(member=>member===id||route.includes(member)))c.fold=false;
   }
 }
 function branch(k,action='toggle'){
   const old=cam&&{...cam},anchor=get(k);
   const b=anchor&&exposed.has(k)?boxOf(anchor):null;
   const closed=new Set(g.branchFold);
   if(action==='all'||action==='none'){
     closed.clear();
     if(action==='none')for(const key of tree.kids.keys())closed.add(key);
     if(action==='all')g.groups.forEach(c=>c.fold=false);
     g.cam=null
   }else if(action==='toggle'){
     if(!anchor||!kids(k).length)return;
     if(closed.has(k))closed.delete(k);else closed.add(k);
   }else{
     const under=key=>!anchor||key===k||tree.path(key).includes(k);
     const pool=visible.filter(n=>kids(n.id).length&&under(n.id)&&closed.has(n.id)===(action==='grow'));
     const fallback=pool.length?pool:visible.filter(n=>kids(n.id).length&&closed.has(n.id)===(action==='grow'));
     if(!fallback.length)return W.toast(action==='grow'?'所有分支已展开':'已收至根节点');
     const d=Math[action==='grow'?'min':'max'](...fallback.map(n=>level.get(n.id)));
     for(const n of fallback)if(level.get(n.id)===d)action==='grow'?closed.delete(n.id):closed.add(n.id)
   }
   g.branchFold=[...closed];g.pick=[];pickGroup='';pickedEdge=-1;
   repaintTree();layout();
   if(action==='toggle'&&b&&old&&exposed.get(k)===k&&g.cam){
     const now=boxOf(anchor);g.cam={...old,x:old.x+now.x-b.x,y:old.y+now.y-b.y}
   }
   const actual=exposed.get(chosen());
   if(actual&&actual!==chosen()&&!connect){g.caseKey='';W.select(actual)}
   draw();W.save();
 }
 function groupTools(){
   return '<div class="fl-float fl-branchtools">'+btn('grow','展开一级','list-plus')+btn('shrink','收起一级','list-minus')+'<i></i>'+btn('expandAll','','chevrons-up-down','','','全部展开')+btn('collapseAll','','chevrons-down-up','','','全部收起')+'</div>'
 }
 function zoomFit(){
    const b=bounds([...allNodes().map(rect),...renderGroups.map(c=>groupBox(c))]),w=view.clientWidth,h=view.clientHeight;
    let k=Math.min(1.24,(w-46)/b.w,(h-119)/b.h);
    k=Math.max(g.fitAll?.10:dock.childElementCount?.5:w<520?.67:.66,k);
    return {x:(w<540&&b.w*k>w&&by(s.selected)?Math.max(b.x+w/(2*k)-22,Math.min(b.x+b.w-w/(2*k)+22,boxOf(by(s.selected)).x+wide/2)):b.x+b.w/2),y:b.y+b.h/2+1/k,k}
 }
 function transform(){
   const world=$('.fl-world');if(!world)return;
   cam=g.cam||zoomFit();world.style.transform='translate('+Math.round(view.clientWidth/2-cam.x*cam.k)+'px,'+Math.round(view.clientHeight/2-cam.y*cam.k)+'px) scale('+cam.k+')';
   const unit=Math.max(14,21*cam.k);view.style.backgroundSize=unit+'px '+unit+'px';view.style.backgroundPosition=(view.clientWidth/2-cam.x*cam.k)+'px '+(view.clientHeight/2-cam.y*cam.k)+'px';
   const label=$('.fl-ratio');if(label)label.textContent=Math.round(cam.k*100)+'%';
 }
 function zoom(factor,client){
   const pivot=client?point(...client):cam,old=cam.k,k=Math.max(.08,Math.min(2.1,old*factor));
   g.cam={x:pivot.x-(pivot.x-cam.x)*old/k,y:pivot.y-(pivot.y-cam.y)*old/k,k};transform();W.save();
 }
 const posAttr=p=>'left:'+p.x+'px;top:'+p.y+'px;width:'+p.w+'px;height:'+p.h+'px;';
 function caseView(n){
   return '<button type="button" data-case="'+esc(n.caseId)+'" data-fl="casePick" data-fi="'+esc(n.id)+'" class="fl-node fl-casecard '+(chosen()===n.id?'fl-picked':'')+'" title="查看 '+esc(n.name)+' · '+esc(source(n).name)+'" style="'+posAttr(rect(n))+'"><div class="fl-name">'+caption(n)+'</div><div class="fl-sub"><span>'+esc(meta(n))+'</span><span class="fl-'+mood(n)+'">'+esc(n.rev)+'</span></div></button>'
 }
 function branchBtn(n){
   if(!kids(n.id).length)return '';
   const fold=g.branchFold.includes(n.id),label=expandedLabel(n,fold);
   return '<button class="fl-arrow '+(fold?'fl-collapsed':'')+'" type="button" data-fl="branch" data-fi="'+esc(n.id)+'" title="'+esc(label)+'" aria-label="'+esc(label)+'" aria-expanded="'+(!fold)+'">'+icon(fold?'chevron-right':'chevron-down',13)+'</button>'
 }
 function showGroupInfo(){
    if(!g.preUpgrade?.pos)return '';
    return btn('recover','恢复旧布局','history')
 }
 const historyTool=n=>n?.type==='part'?'cad':n?.type==='analysis'?'cae':'';
 function versionLink(n,value,cls=''){
   if(n[placement])return btn('go',n.rev,'lock-keyhole','fl-version',n.id,'只读 · '+n.name+' · 采用 '+n.rev);
   const tool=historyTool(n),rev=value||'—';
   if(!tool)return '<em>'+esc(rev)+'</em>';
   const v=design(ownerPart(n));
   if(v&&tool==='cad'){
      const label='切换设计 · '+n.name+' · 查看 '+v.label+' · 总成采用 '+v.adopted;
      return '<button type="button" class="fl-version fl-vt-pick '+(v.key===v.adopted?'':'diff')+'" data-fl="vtPick" data-fi="'+esc(n.id)+'" title="'+esc(label)+'" aria-label="'+esc(label)+'"><span>'+esc(v.label)+'</span>'+icon('chevron-down',12)+'</button>'
   }
   if(tool==='cae'&&W.vt){
      const ref=v?.key===rev?v.label:rev,info='几何输入 · '+ref+' · '+n.name;
      return '<span class="fl-version fl-vt-input '+cls+'" title="'+esc(info)+'" aria-label="'+esc(info)+'">'+esc(ref)+'</span>'
   }
   const label='查看版本历史 · '+n.name+' · '+(tool==='cad'?'设计版本 ':'几何输入 ')+rev;
   return '<button type="button" class="fl-version '+cls+'" data-fl="version" data-fi="'+esc(n.id)+'" aria-label="'+esc(label)+'" title="'+esc(label)+'"><span>'+esc(rev)+'</span>'+icon('history',12)+'</button>'
 }
 function nodeView(n){
   if(isCase(n))return caseView(n);
   const isPart=['part','assembly'].includes(n.type);
   const pic=n.id==='engine'?({ice:'engine',edu:'drive',bat:'battery',pm:'pump',th:'thermal'}[s.systemKey]):({block:'block',head:'head',modal:'result',stress:'mesh'})[n.id];
   const picked=g.pick.includes(n.id)||chosen()===n.id&&g.pick.length===0;
   const trail=pickedEdge>=0&&[s.edges[pickedEdge]?.a,s.edges[pickedEdge]?.b].includes(n.id);
   const count=kids(n.id).length,fold=g.branchFold.includes(n.id);
   const j=live(n.id);
   return '<div role="group" tabindex="0" aria-label="'+esc(n.name)+'" data-nd="'+esc(n.id)+'" class="fl-node '+(isPart?'fl-model ':'')+(!pic?'fl-slim ':'')+(picked?'fl-picked ':'')+(trail?'fl-neighbor ':'')+(n.id===connect?'fl-wiring':'')+'" style="'+posAttr(rect(n))+'">'+branchBtn(n)+
    '<div class="fl-name">'+caption(n)+(n.type==='analysis'?versionLink(n,n.rev,'fl-inputrev'):'')+btn('menu','','ellipsis','fl-itemmenu',n.id,'更多操作 · '+n.name)+'</div>'+
    (pic?'<div class="fl-picture">'+(n.id==='block'&&design(n)?.trial?W.flowPreview(n.id,design(n)):n.type==='analysis'&&(!n.value||design(ownerPart(n))?.trial)?icon('activity',28):'<img alt="" draggable="false" src="'+esc(W.img(pic))+'">')+'</div>':'')+
    '<div class="fl-sub"><span>'+esc(description(n))+'</span>'+(isPart?versionLink(n,n.id==='block'?s.rev:n.rev):'<span class="fl-'+mood(n)+'" data-stage="'+esc(n.id)+'">'+esc(status(n))+'</span>')+'</div>'+
    (count&&fold?'<button type="button" class="fl-count-tag" data-fl="branch" data-fi="'+esc(n.id)+'" title="'+esc(expandedLabel(n,true))+'">'+count+(n.type==='analysis'?' 工况':' 项')+'</button>':'')+
    (j?'<i class="fl-progress" data-progress="'+esc(n.id)+'" style="width:'+Math.min(100,Math.max(3,Number(j.progress)||0))+'%"></i>':'')+
    (n[placement]?'':'<button type="button" class="fl-port" data-port="'+esc(n.id)+'" title="新建或拖线至其他节点" aria-label="连接 '+esc(n.name)+'">'+icon('plus',13)+'</button>')+'</div>';
 }
 function bin(c){
   const ids=c.ids.filter(id=>by(id)?.type==='analysis'),busy=ids.filter(live).length,done=ids.filter(id=>by(id).value&&!live(id)).length;
   return '<div data-box="'+esc(c.id)+'" class="fl-gbox '+(c.fold?'fl-closed ':'')+(c.id===pickGroup?'fl-mark':'')+'" style="'+posAttr(groupBox(c))+'">' +
     '<div class="fl-ghead" data-group="'+esc(c.id)+'">'+btn('fold','',c.fold?'chevron-right':'chevron-down','',c.id,c.fold?'展开分组':'折叠分组')+
     '<b title="'+esc(c.name)+'">'+esc(c.name)+'</b><span>'+(c.trials?c.members.length:c.ids.length)+'</span>'+btn('gmenu','','ellipsis','',c.id,'分组操作')+'</div>'+
     (c.fold?'<div class="fl-gstat">'+esc(c.trials?c.members.length+' 个模拟工况':ids.length?done+' 完成 · '+busy+' 进行中 · '+(ids.length-done-busy)+' 待处理':'包含 '+c.ids.length+' 个工程对象')+'</div>':'')+'</div>'
 }
 function path(a,b){
   const ax=a.x+a.w,ay=a.y+a.h/2,bx=b.x,by=b.y+b.h/2;
   // Route links over an open horizontal band when they cross intervening columns.
   if(Math.abs(a.x-b.x)>wide+100){
     const forward=a.x<b.x,start=forward?ax:a.x,end=forward?b.x:b.x+b.w;
     const x1=start+(forward?26:-26),x2=end+(forward?-26:26);
     const blockers=allNodes().map(rect).filter(r=>r.x+r.w>Math.min(x1,x2)&&r.x<Math.max(x1,x2));
     const center=(ay+by)/2;
     const yy=[center,...blockers.flatMap(r=>[r.y-10.5,r.y+r.h+10.5])].sort((u,v)=>Math.abs(u-center)-Math.abs(v-center)).find(t=>blockers.every(r=>t<=r.y-10||t>=r.y+r.h+10))??center;
     const sy=ay+(forward?0:14),ey=by+(forward?0:14);
     return ['M'+start+' '+sy+' H'+x1+' V'+yy+' H'+x2+' V'+ey+' H'+end,(x1+x2)/2,yy];
   }
   const fwd=bx>ax,mid=(ax+bx)/2,r=Math.min(12,Math.abs(by-ay)/2,Math.abs(bx-ax)/3),s=by>ay?1:-1;
   if(fwd)return ['M'+ax+' '+ay+' H'+(mid-r)+' Q'+mid+' '+ay+' '+mid+' '+(ay+s*r)+' V'+(by-s*r)+' Q'+mid+' '+by+' '+(mid+r)+' '+by+' H'+bx,mid,(ay+by)/2];
   if(a.x-b.x>b.w+20){const m=(a.x+b.x+b.w)/2;return ['M'+a.x+' '+ay+' C'+m+' '+ay+' '+m+' '+by+' '+(b.x+b.w)+' '+by,m,(ay+by)/2]}
   const bend=Math.max(ax,b.x+b.w)+33;
   return ['M'+ax+' '+ay+' H'+(bend-10)+' Q'+bend+' '+ay+' '+bend+' '+(ay+10*s)+' V'+(by-s*10)+' Q'+bend+' '+by+' '+(bend-10)+' '+by+' H'+(b.x+b.w),bend,(ay+by)/2]
 }
 function wires(){
   let lines='',labels='';
   const add=(e,i)=>{
     const a=get(e.a),b=get(e.b);if(!a||!b)return;
     if(i>=0&&(a[placement]||b[placement]))return;
     if(anchorOf(a.id)===anchorOf(b.id))return;
     const [d,x,y]=path(boxOf(a),boxOf(b)),type=e.kind||'own';
     const name=a.name+' → '+b.name;
     const attr=' data-wire="'+i+'" data-owner="'+esc(b.id)+'"';
     lines+='<g class="fl-wire fl-'+type+(pickedEdge===i&&i>=0?' fl-active':'')+'"><title>'+esc(name)+'</title><path class="fl-curve" d="'+d+'" '+(type==='data'?'marker-end="url(#fl_arrow_'+instance+')"':'')+'/><path class="fl-hit" d="'+d+'"'+attr+' /></g>';
     if(i>=0)labels+='<button class="fl-tag fl-'+type+(pickedEdge===i?' fl-active':'')+'" '+attr+' style="left:'+x+'px;top:'+y+'px" title="'+esc(name+' · '+e.label)+'">'+esc(s.edges.length>=4?'#'+(i+1):String(e.label).slice(0,4))+'</button>'
   };
   if(!g.hide){
    for(const n of visible)if(parent(n.id)&&!(n.type==='doc'&&s.edges.some(e=>e.b===n.id)))add({a:parent(n.id),b:n.id},-1);
    s.edges.forEach(add)
   }
   return '<svg class="fl-svg" width="1" height="1" aria-hidden="true"><defs><marker id="fl_arrow_'+instance+'" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6Z" fill="#12877d"/></marker></defs>'+lines+'</svg>'+labels
 }
 const instance=Math.random().toString(36).slice(2);
 function graph(){
   planUI();
   const selected=get(chosen()),multi=g.pick.length>1;
   const edge=s.edges[pickedEdge],c=g.groups.find(c=>c.id===pickGroup);
   const selbar=preview?'<span>整理预览</span>'+btn('restore','还原','undo-2')+btn('keep','保留','check','fl-primary'):
    connect?'<span>选择「'+esc(by(connect)?.name)+'」的目标</span>'+btn('cancel','取消','x'):
    edge?'<span>'+esc(by(edge.a)?.name+' → '+by(edge.b)?.name)+'</span>'+btn('edit','编辑','pencil')+btn('unlink','断开','unlink')+btn('cancel','','x','','','取消选择'):
    c?'<span>'+esc(c.name)+'</span>'+btn('grun','运行整组','play','',c.id)+btn('unfold','解组','ungroup','',c.id)+btn('cancel','','x','','','取消选择'):
    multi?'<span>已选择 '+g.pick.length+' 项</span>'+btn('group','打组','group')+(g.pick.length===2?btn('pair','连接','link-2'):'')+btn('cancel','','x','','','取消选择'):
    selected?.[placement]?'<span>'+esc(selected.name)+' · 只读</span>'+btn('go','位置详情','panel-top','',selected.id):
    selected?'<span>'+esc(selected.name)+'</span>'+btn('detail','详情','panel-top','',source(selected).id)+(selected.type==='analysis'&&kids(selected.id).length?btn('branch','工况 '+kids(selected.id).filter(isCase).length,'layers-2','',selected.id,expandedLabel(selected,g.branchFold.includes(selected.id))):'')+btn('go','打开','arrow-up-right','',selected.id)+(['analysis','plugin','doc'].includes(selected.type)?btn('plan','运行到此','play','fl-action',selected.id):''):'';
   view.className='fl-view fl-plot'+(panning||space?' fl-pan':'');
   view.innerHTML='<div class="fl-world">'+renderGroups.map(bin).join('')+'<div class="fl-edges">'+wires()+'</div>'+allNodes().map(nodeView).join('')+'</div>'+
    (selbar?'<div class="fl-float fl-strip">'+selbar+'</div>':'')+
    groupTools()+'<div class="fl-float fl-tools">'+showGroupInfo()+btn('pan','','hand',panning?'on':'','','拖动画布 · 空格')+btn('tidy','整理','layout-grid','fl-tidy')+btn('undo','','undo-2','','','撤销画布编辑')+'<i></i>'+btn('wires','连接 '+s.edges.length,'cable')+btn('hide','',g.hide?'eye-off':'eye',g.hide?'on':'','',g.hide?'显示连线':'隐藏连线')+'<i></i>'+btn('minus','','minus','','','缩小')+btn('fit','100%','','fl-ratio','','适应画布 · F')+btn('plus','','plus','','','放大')+'</div>';
   transform()
 }
  let folders,groupFocus='',matchedRows=new Set();
 function tableIndex(){
   if(!W.structure||g.flat)return tree;
   const map=new Map(),owner=new Map(),lists=new Map();
   const collect=(branch,p='')=>{
     const acc=[];
     for(const node of branch){
       // Properties and runs have dedicated columns and pages, never duplicate object rows.
       if(['run','property','vtDir','vtOption'].includes(node.type))continue;
       const obj=node.type==='group'?node:node.type==='case'?kids(p).find(n=>isCase(n)&&n.caseId===node.caseId):get(node.id);
       if(!obj||map.has(obj.id))continue;
       map.set(obj.id,obj);acc.push(obj);if(p)owner.set(obj.id,p);
       const descendants=collect(node.sub||[],obj.id);if(descendants.length)lists.set(obj.id,descendants);
     }
     return acc
   };
   const roots=collect(W.structure(s,0));
   const path=id=>{const ids=[];for(let k=owner.get(id);k;k=owner.get(k))ids.unshift(k);return ids};
   return {map,owner,roots,path,kids:lists,many:k=>lists.get(k)||[]}
 }
 function isFolder(k){return folders?.map.get(k)?.type==='group'}
 function findFolder(k){
   const group=g.groups.find(c=>'grp_'+c.id===k);if(!group)return;
   g.m='graph';locate(group.ids[0])
 }
 const filtered=()=>!!(g.search.trim()||g.kind||g.filter);
 const foldField=()=>filtered()?'filteredFold':'treeFold';
 const cols={name:'工程对象',code:'编号',type:'类型',rev:'查看设计',value:'结果 / 参数',status:'状态',mass:'设计质量',solver:'求解器',src:'来源',role:'画布分组'};
 const valueOf=(n,k)=>{
   switch(k){
     case 'type':return currentType(n);
     case 'value':return description(n);
     case 'status':return status(n);
     case 'mass':{const m=design(n)?.mass??(n.id==='block'?s.cadVersions.at(-1)?.mass:n.mass);return m==null?'':m+' kg'}
     case 'src':{
       const a=source(n);
       if(a?.type!=='analysis'||!n.value)return '';
       const part=ownerPart(a),isMain=!isCase(n)||n.projection||n.caseId===a.cases?.[0]?.id;
       const candidates=part&&a.vtSnap&&isMain&&!a.counterpart
         ?[W.vt?.selected(part.id,a.vtSnap,a.id)]
         :s.runs;
       return candidates.find(r=>r&&r.node===a.id&&r.rev===n.rev&&r.value===n.value&&r.accepted&&!r.trial&&
         (!W.vt||W.vt.runMatches(r))&&(!isCase(n)||n.projection||r.caseId===n.caseId))?.id||'';
     }
     case 'rev':return n.type==='group'?'':design(n)?.key||n.rev;
     case 'role':return g.groups.find(c=>c.ids.includes(source(n)?.id))?.name||'';
     default:return n[k]||''
   }
 };
 const natural=new Intl.Collator('zh-CN',{numeric:true});
 function compareRows(a,b,k){
   const x=String(valueOf(a,k)??''),y=String(valueOf(b,k)??''),dir=g.desc?-1:1;
   if(k==='value'||k==='mass'){
     // Rank only scalar values with the same unit. Keep unlike quantities in separate groups.
     const scalar=/^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*([^\s\d]+)$/i;
     const left=x.match(scalar),right=y.match(scalar);
     if(left&&right)return natural.compare(left[2],right[2])||dir*(Number(left[1])-Number(right[1]));
     if(left||right)return left?-1:1;
   }
   return dir*natural.compare(x,y)
 }
 const treePrefix=(n,flags,count,folded)=>{
   if(g.flat)return '';
   const rails=flags.map((more,i)=>'<span aria-hidden="true" class="fl-pipe '+(i===flags.length-1?'turn ':'')+(more?'more':'')+'"></span>').join('');
   return rails+(count?'<button data-fl="twist" data-fi="'+esc(n.id)+'" class="fl-twisty" aria-expanded="'+(!folded)+'" aria-label="'+esc(expandedLabel(n,folded))+'" title="'+esc(expandedLabel(n,folded))+'">'+icon(folded?'chevron-right':'chevron-down',15)+'</button>':'<span class="fl-emptyfold"></span>')
 };
 function showRows(){
   planUI();
   folders=tableIndex();
   const target=$('.fl-rows'),q=W.flowSearch(g.search),all=[...folders.map.values()];
   const match=all.filter(n=>{
     if(g.kind&&(n.counterpart?'counterpart':n.type)!==g.kind)return false;
     if(g.filter&&g.filter!==mood(n))return false;
     if(!q)return true;
     const v=design(n);
     return W.flowSearch([n.name,n.kind,n.id,n.code,v?.key||n.rev,v?.name,currentType(n),n.solver,n.value,n.caseId,status(n),valueOf(n,'role'),description(n)].join(' ')).includes(q)
   });
   const hit=new Set(match.map(n=>n.id)),allowed=new Set(hit),closed=new Set(g[foldField()]);
   matchedRows=hit;
   if(!g.flat)for(const n of match)folders.path(n.id).forEach(id=>allowed.add(id));
   const sorted=list=>{
     const arr=list.filter(n=>allowed.has(n.id));
     if(g.sort)arr.sort((a,b)=>compareRows(a,b,g.sort));
     return arr;
   };
   const rows=[];
   function visit(list,prefix=[]){
     list.forEach((n,i)=>{
       const children=g.flat?[]:sorted(folders.many(n.id)),folded=closed.has(n.id);
       const flags=prefix.length?prefix.slice(1).concat(i<list.length-1):[];
       rows.push({n,flags,count:children.length,folded});
       if(!folded&&children.length)visit(children,[...prefix,i<list.length-1]);
     })
   }
   visit(sorted(g.flat?match:folders.roots));lastRows=rows;
   const depth=Math.max(0,...rows.map(r=>r.flags.length));
   const scroller=$('.fl-scroll');
   const visibleCols=Object.keys(cols).filter(k=>k==='name'||g.columns.includes(k));
   const widths={name:208+depth*19,code:102,type:82,rev:99,value:105,status:93,mass:97,solver:106,src:106,role:116};
   const min=visibleCols.reduce((v,k)=>v+widths[k],92);
   const head=visibleCols.map(k=>{
     const hot=g.sort===k,label=cols[k],tip=hot&&g.desc?'恢复原始顺序':(g.flat?'':'同层')+'按'+label+(hot?'降序':'升序');
     const width=k==='name'?'':' style="width:'+widths[k]+'px"';
     return '<th scope="col"'+width+' aria-sort="'+(hot?g.desc?'descending':'ascending':'none')+'">'+btn('sort',label,hot?g.desc?'chevron-down':'chevron-up':'chevrons-up-down','',k,tip)+'</th>'
   }).join('');
   const rowFocus=groupFocus||chosen(),hasSelection=rows.some(r=>r.n.id===rowFocus);
   const body=rows.map(({n,flags,count,folded})=>{
     const context=!hit.has(n.id),on=rowFocus===n.id;
     const trail=folders.path(n.id).map(id=>folders.map.get(id)?.name).concat(n.name).join(' / ');
     const cells=visibleCols.map(k=>{
       if(k==='name')return '<td class="fl-object"><div class="fl-treeitem">'+treePrefix(n,flags,count,folded)+'<span class="fl-name" title="'+esc(trail)+'">'+caption(n)+'</span>'+(count&&folded?'<span class="fl-childcount">'+count+'</span>':'')+(context?'<small>上级</small>':'')+'</div></td>';
       const raw=valueOf(n,k);
       const v=(k==='rev'&&isCase(n)?W.vt?.labels?.(raw)||raw:raw)||'—';
       if(k==='status')return '<td><span class="fl-state fl-'+mood(n)+'" data-stage="'+esc(n.id)+'" title="'+esc(v)+'">'+esc(v)+'</span></td>';
       if(k==='rev'&&historyTool(n)){
         const x=design(n);
         return '<td class="fl-cell-rev">'+versionLink(n,v)+(x&&x.key!==x.adopted?'<small>采用 '+esc(x.adopted)+'</small>':'')+'</td>'
       }
       return '<td class="fl-cell-'+esc(k)+'" title="'+esc(v)+'">'+esc(v)+'</td>'
     }).join('');
     const actions=btn('find','','locate','',n.id,'在关系图中定位 '+n.name)+(n.type==='group'?btn('gmenu','','ellipsis','',n.id.slice(4),'分组操作'):btn('go','','arrow-up-right','',n.id,'打开 '+n.name)+(!isCase(n)?btn('menu','','ellipsis','',n.id,'更多操作'):''));
     return '<tr tabindex="'+(on||(!hasSelection&&rows[0].n===n)?0:-1)+'" data-row="'+esc(n.id)+'" data-depth="'+flags.length+'" aria-level="'+(flags.length+1)+'" '+(count?'aria-expanded="'+(!folded)+'"':'')+' aria-selected="'+on+'" class="fl-row '+(on?'on ':'')+(context?'fl-context ':'')+(!flags.length&&!g.flat?'fl-troot':'')+'">'+cells+'<td class="fl-actions"><div>'+actions+'</div></td></tr>'
   }).join('');
   const top=scroller.scrollTop,left=scroller.scrollLeft;
   target.innerHTML='<table aria-label="工程对象与工况" role="treegrid" style="min-width:'+min+'px"><thead><tr class="fl-heading">'+head+'<th style="width:92px">操作</th></tr></thead><tbody>'+body+'</tbody></table>'+(rows.length?'':'<div class="fl-blank">没有匹配的对象 '+btn('reset','清除筛选','x')+'</div>');
   scroller.scrollTop=top;scroller.scrollLeft=left;
   $('.fl-count').textContent=(filtered()?match.length+' / ':'')+all.length+' 项';
   const branches=[...folders.kids.keys()].filter(k=>allowed.has(k)&&folders.many(k).some(n=>allowed.has(n.id)));
   const expand=$('[data-fl="expandAll"]'),collapse=$('[data-fl="collapseAll"]');
   if(expand)expand.disabled=!branches.some(k=>closed.has(k));
   if(collapse)collapse.disabled=!branches.some(k=>!closed.has(k));
   $('.fl-filter [data-fl="reset"]').hidden=!filtered();
 }
 function table(){
   view.className='fl-view fl-list';folders=tableIndex();
   const select=(key,label,options)=>'<select data-filter="'+key+'" aria-label="'+label+'">'+options.map(([k,v])=>'<option value="'+esc(k)+'" '+(g[key]===k?'selected':'')+'>'+esc(v)+'</option>').join('')+'</select>';
   const types=Object.entries({...nlabel,counterpart:'对算方案'}).filter(([k])=>[...folders.map.values()].some(n=>(n.counterpart?'counterpart':n.type)===k));
   view.innerHTML='<div class="fl-filter"><div class="fl-toggle">'+btn('tree','层级','list-tree',!g.flat?'on':'')+btn('flat','平铺','list',g.flat?'on':'')+'</div>'+
    (g.flat?'':'<div class="fl-tree-tools">'+btn('expandAll','','chevrons-up-down','','','全部展开')+btn('collapseAll','','chevrons-down-up','','','全部收起')+'</div>')+
    select('kind','筛选对象类型',[['','全部类型'],...types])+select('filter','筛选状态',[['','全部状态'],['ok','已完成 / 达标'],['warn','待处理'],['bad','失败 / 未达标'],['blue','其他']])+
    '<span class="fl-count" aria-live="polite"></span><span class="fl-grow"></span><label class="fl-search">'+icon('search',14)+'<input type="search" placeholder="搜索表格" aria-label="搜索表格" value="'+esc(g.search)+'"></label>'+btn('reset','','x','','','清除筛选')+btn('columns','显示列','columns-3','fl-columns')+'</div><div class="fl-scroll"><div class="fl-rows"></div></div>';
   const search=()=>{g.filteredFold=[];showRows();$('.fl-scroll').scrollTop=0;W.save()};
   $('.fl-filter input').oninput=e=>{g.search=e.target.value;search()};
   el.querySelectorAll('[data-filter]').forEach(t=>t.onchange=()=>{g[t.dataset.filter]=t.value;search()});
   showRows();
   $('.fl-scroll').scrollTop=ui.y;$('.fl-scroll').scrollLeft=ui.x;
 }
 function columns(){
   const options=Object.entries(cols).map(([key,label])=>'<label><input type="checkbox" value="'+key+'" '+(key==='name'?'checked disabled':g.columns.includes(key)?'checked':'')+'>'+label+'</label>').join('');
   const p=document.createElement('div');p.className='fl-menu fl-cols-menu';p.innerHTML='<b>表格列</b>'+options;
   p.onchange=()=>{g.columns=[...p.querySelectorAll('input:checked:not(:disabled)')].map(k=>k.value);if(!g.columns.includes(g.sort)&&g.sort!=='name')g.sort='';showRows();W.save()};
   root.append(p);p.style.right='10px';p.style.top=($('.fl-filter').offsetHeight+top.offsetHeight-4)+'px'
 }
 function focusRow(id,focus=false){
   const r=[...el.querySelectorAll('[data-row]')].find(t=>t.dataset.row===id);
   if(r){if(focus)r.focus({preventScroll:true});r.scrollIntoView({block:'nearest',inline:'nearest'})}
 }
 function selectRef(n){
   groupFocus='';
   const owner=source(n);if(!owner)return;
   g.caseKey=isCase(n)?n.id:'';
   if(owner[placement])return W.select(owner[placement].part,owner.id)
   if(isCase(n))s.activeCase[owner.id]=n.caseId
   W.select(owner.id)
 }
 function draw(){rememberScroll();topBar();if(g.m==='table')table();else{repaintTree();layout();graph()}}
 function clear(){pickedEdge=-1;pickGroup='';g.pick=[];connect='';$('.fl-menu')?.remove()}
 function locate(key,caseId){
   if(!el.isConnected||!get(key))return;
   if(caseId!=null){
     const item=kids(key).find(c=>isCase(c)&&c.caseId===caseId);
     if(!item)return W.toast('未找到指定工况');
     key=item.id;
   }
   clear();
   selectRef(get(key));
   if(g.m==='table'){
     // Keep the user's filters if the destination is already among their matches.
     if(filtered()&&!matchedRows.has(key)){g.search='';g.kind='';g.filter='';g.filteredFold=[]}
     folders=tableIndex();
     if(!g.flat){const field=foldField();g[field]=g[field].filter(id=>!folders.path(key).includes(id))}
     table();focusRow(key);W.save();return
   }
   uncover(key,'branchFold');repaintTree();layout();
   const p=rect(get(key)),z=Math.max(cam?.k||1,.85);g.cam={x:p.x+p.w/2,y:p.y+p.h/2,k:z};draw();W.save()
 }
 mounts.add(locate);
 function locateWire(i){
   const edge=s.edges[i],from=get(edge.a),to=get(edge.b);
   if(!from||!to)return W.toast('连接端点已失效，请核对关联对象');
   clear();selectRef(to);pickedEdge=i;g.hide=false;
   // 同时还原两个端点所在的路径，保留其他分支的折叠和手工布局。
   for(const key of [edge.a,edge.b])uncover(key,'branchFold');
   repaintTree();layout();
   const b=bounds([rect(from),rect(to)]);
   const k=Math.max(.08,Math.min(1.24,(view.clientWidth-64)/b.w,(view.clientHeight-136)/b.h));
   g.cam={x:b.x+b.w/2,y:b.y+b.h/2,k};
   draw();W.save();
 }
 function wireList(){
   const edges=s.edges.slice();
   const endpoint=id=>{
     const n=by(id);
     return n?[W.objectLabel(n),n.code||n.id,n.rev].filter(Boolean).join(' · '):'端点缺失 · '+id;
   };
   const rows=edges.map((edge,i)=>{
     const ends=endpoint(edge.a)+' → '+endpoint(edge.b);
     const detail='#'+(i+1)+' · '+(edge.kind==='data'?'数据连接':'普通关联')+' · '+edge.label;
     return {search:W.flowSearch([ends,detail,edge.a,edge.b].join(' ')),
       html:'<li><div><b>'+esc(ends)+'</b><small>'+esc(detail)+'</small></div>'+
         btn('wireFind','定位','locate','',String(i))+btn('edit','编辑','pencil','',String(i))+
         btn('unlink','','unlink','',String(i),'断开')+'</li>'};
   });
   const filter='<label class="ve-field">查找连接<input type="search" data-wire-search placeholder="输入端点名称、编号、版本或关系说明"></label>';
   W.modal('连接与数据传递',filter+'<ul class="fl-listlinks"></ul><p class="fl-note">定位会显示连线并展开两端所在路径。隐藏连线不会删除关联。</p>',box=>{
     const input=box.querySelector('[data-wire-search]'),list=box.querySelector('ul');
     const show=()=>{
       const query=W.flowSearch(input.value);
       list.innerHTML=rows.filter(row=>row.search.includes(query)).map(row=>row.html).join('')||
         (rows.length?'<li>未找到匹配的连接。</li>':'<li>暂无手动连接。从节点右侧的 ＋ 拖到目标建立。</li>');
     };
     input.oninput=show;show();input.focus();
     box.onclick=e=>{
       const b=e.target.closest('[data-fl]');if(!b)return;
       const i=Number(b.dataset.fi),edge=edges[i];if(!edge)return;
       W.close();
       if(!el.isConnected||W.s!==s||s.edges[i]!==edge)return W.toast('连接已变化，请重新打开列表');
       if(b.dataset.fl==='wireFind')return locateWire(i);
       if(b.dataset.fl==='unlink')unlink(i);else link(edge.a,edge.b,i)
     }
   },650)
 }
 function menu(n,e,c,port=false){
   $('.fl-menu')?.remove();
   const items=[];
   const push=(code,title,ic)=>items.push(btn(code,title,ic,'',c?.id||n?.id||''));
   if(c){const shut=g.m==='table'?g[foldField()].includes('grp_'+c.id):c.fold;
    push('fold',shut?'展开分组':'折叠分组',shut?'chevron-right':'chevron-down');push('rename','重命名','pencil');if(c.ids.some(x=>['analysis','plugin'].includes(by(x)?.type))){push('grun','运行组内任务','play');push('gretry','仅运行未完成项','refresh-cw');push('gsummary','查看组内结果','list-checks');push('jobs','管理运行任务','list-todo')}push('unfold','解组','ungroup')}
   else if(n?.[placement]){
     push('go','位置详情 · 只读','eye')
     if(g.m==='table')push('find','在图上定位','locate')
   }else if(n){
     if(!port){
       push('detail','查看详情','panel-top');
       if(!currentGroup(n.id)&&availableTrials(W,[n.id]).length>1)push('trialgroup','按工况打组','group');
       if(design(n)){
         push('vtPick','切换设计','chevron-down');
         if(g.m==='graph')push('vtExpand',ui.open===n.id?'收起方案':'展开方案','layers');
         push('vtNew','新建方案','plus');push('vtCompare','方案对比','git-compare');push('vtHistory','CAD 修改与仿真历史','history')
       }else if(historyTool(n))push('history','查看版本历史','history');
       push('go',({part:'打开 CAD',analysis:'打开 CAE',req:'查看指标',doc:'打开资料',plugin:'配置插件',assembly:'查看总成'})[n.type],'arrow-up-right');
       if(g.m==='table')push('find','在图上定位','locate');
       if(['analysis','plugin'].includes(n.type))push('run','运行当前节点','play');
       if(['analysis','doc','plugin'].includes(n.type))push('plan','运行到此节点','workflow');
       if(n.type==='part'||n.type==='analysis')push('impact','查看变更影响','git-compare');
     }
     if(['assembly','part'].includes(n.type))push('an','新建分析','activity');
     push('add','新建节点','plus');push('link','连接已有对象','cable');if(g.m==='graph')push('oncanvas','在画布点选目标','mouse-pointer-2')
   } else {push('an','新建分析','activity');push('add','新建节点','plus');if(g.m==='graph'){push('tidy','自动整理','layout-grid');push('fit','适应画布','maximize-2')}}
   const p=document.createElement('div');p.className='fl-menu';p.innerHTML=items.join('');root.append(p);
   const r=root.getBoundingClientRect();
   p.style.left=Math.max(4,Math.min(e.clientX-r.x,r.width-p.offsetWidth-6))+'px';p.style.top=Math.max(4,Math.min(e.clientY-r.y,r.height-p.offsetHeight-6))+'px'
 }
 function summary(c){
   if(c.trials){
     try{return runTrials(W,c,'summary')}catch(error){return W.toast(error.message)}
   }
   const rows=c.ids.map(by).filter(Boolean).map(n=>'<li><div><b>'+esc(n.name)+'</b><small>'+esc([n.rev,n.solver,status(n)].filter(Boolean).join(' · '))+'</small></div><span>'+esc(n.value||'—')+'</span>'+btn('go','打开','arrow-up-right','',n.id)+'</li>');
   W.modal('组内结果 · '+c.name,'<ul class="fl-listlinks">'+rows.join('')+'</ul><p class="fl-note">当前值按各自版本显示。仅在指标、工况和单位可比时比较。</p>',box=>{box.onclick=e=>{const b=e.target.closest('[data-fl]');if(b){W.close();target(b.dataset.fi)}}})
 }
 function makeTrials(ids){
   const list=availableTrials(W,ids)
   const fields=list.map((item,i)=>'<label><input data-member="'+i+'" type="checkbox" checked> '+esc(item.label)+'</label>').join('')
   fitPanel('按工况打组','<label>分组名称<input id="fl-group" maxlength="32" value="模拟工况组"></label>'+fields+
     '<p>选择已保存的工况。打组不派发任务。</p>',(el,fail)=>{
       const name=el.querySelector('#fl-group').value.trim()
       const chosen=[...el.querySelectorAll('[data-member]:checked')].map(b=>list[Number(b.dataset.member)])
       if(!name||chosen.length<2)return fail('请填写组名并至少选两个工况')
       if(W.s!==s||ids.some(currentGroup)||JSON.stringify(availableTrials(W,ids))!==stamp)return fail('工况已变化，请重新打组')
       const members=chosen.map(({id,caseId,strategyId})=>({id,caseId,strategyId}))
       const c={id:uid(),name,ids:[...new Set(members.map(m=>m.id))],members,fold:false,trials:true}
       remember();g.groups.push(c);clear();pickGroup=c.id;W.close();W.sidebar?.();draw();W.save()
     },'打组')
   const stamp=JSON.stringify(list)
 }
 function makeGroup(){
   if(g.pick.length<2)return W.toast('按住 Shift 加选，或从空白处拖框选中多个节点');
   if(g.pick.some(i=>currentGroup(i)))return W.toast('已有分组的节点请先解组。');
   if(g.pick.every(id=>availableTrials(W,[id]).length))return makeTrials([...g.pick])
   const ids=[...g.pick],x=Math.min(...ids.map(i=>g.pos[i].x)),y=Math.min(...ids.map(i=>g.pos[i].y));
   fitPanel('新建画布分组','<label>分组名称<input id="fl-group" maxlength="32" value="工况组 '+(g.groups.length+1)+'"></label><p>'+ids.map(i=>esc(by(i).name)).join('、')+'</p><p class="fl-note">分组可折叠或整组运行，成员的归属与输入保持原样。</p>',(box,fail)=>{
    const name=box.querySelector('#fl-group').value.trim();if(!name)return fail('请填写名称');
    remember();const c={id:uid(),name,ids,members:groupMembers(s,ids),fold:false};g.groups.push(c);
    clear();pickGroup=c.id;W.close();W.sidebar?.();draw();W.save();
   },'打组')
 }
 function linkOther(n){
   const list=membersOfFlow().filter(t=>t.id!==n.id);
   if(!list.length)return W.toast('请先新建目标节点');
   fitPanel('从「'+n.name+'」建立连接','<label>目标对象<select id="fl-other">'+list.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.name+' · '+nlabel[x.type]+' '+(x.rev||''))+'</option>').join('')+'</select></label>',box=>{
    const id=box.querySelector('#fl-other').value;W.close();link(n.id,id)
   },'选择用途')
 }
 function tidy(){
   if(preview)return;
   preview={pos:copy(g.pos),cam:copy(g.cam),manual:copy(g.manual),layoutKey:g.layoutKey};clear();
   g.manual=[];repaintTree();layout(true);g.cam=null;draw()
 }
 function revert(){if(preview){Object.assign(g,preview);preview=null}}
 const tableKeys=['twist','sort','expandAll','collapseAll','tree','flat','reset','columns'];
 function tableAction(code,k){
   const field=foldField(),box=$('.fl-scroll'),left=box.scrollLeft,top=box.scrollTop;
   switch(code){
    case 'twist':g[field]=g[field].includes(k)?g[field].filter(key=>key!==k):[...g[field],k];break;
    case 'tree':case 'flat':g.flat=code==='flat';groupFocus='';if(g.flat&&g.kind==='group')g.kind='';break;
    case 'reset':g.search='';g.kind='';g.filter='';g.filteredFold=[];break;
    case 'sort':
      if(g.sort===k&&g.desc){g.sort='';g.desc=false}
      else {g.desc=g.sort===k;g.sort=k}
      break;
    case 'expandAll':g[field]=[];break;
    case 'collapseAll':g[field]=[...folders.kids.keys()];break;
    case 'columns':return columns();
   }
   table();$('.fl-scroll').scrollLeft=left;$('.fl-scroll').scrollTop=code==='twist'||code==='sort'?top:0;
   if(code==='twist')focusRow(k,true);
   W.save()
 }
 function openRow(n){
   if(!n)return;
   if(n[placement]){
    clear();returnNode(n);return inspectPosition(W,n)
   }
   selectRef(n);
   if(isCase(n))return W.open('cae',n.parent);
   return target(source(n).id)
 }
 function returnNode(n){
   if(!n)return;
   if(n.type==='group'){groupFocus=n.id;showRows();focusRow(n.id,true);return}
   selectRef(n);
   if(g.m==='table'){showRows();focusRow(n.id,true)}
   else{draw();let box=boxOf(n),left=(box.x-cam.x)*cam.k+view.clientWidth/2,top=(box.y-cam.y)*cam.k+view.clientHeight/2;
     if(left<14||top<55||left+box.w*cam.k>view.clientWidth-14||top+box.h*cam.k>view.clientHeight-55){g.cam={x:box.x+box.w/2,y:box.y+box.h/2,k:cam.k};transform()}
   }
   W.save()
 }
 function arrows(e){
   const row=e.target.closest('[data-row]'),k=row?.dataset.row||chosen(),n=row?folders?.map.get(k):get(k);
   const expand=e.key==='ArrowRight';if(!n)return;
   if(g.m==='table'){
     if(!row)return;
     const i=lastRows.findIndex(item=>item.n.id===k),item=lastRows[i];
     if(e.key==='Enter'){e.preventDefault();return isFolder(k)?tableAction('twist',k):openRow(n)}
     if(e.key==='ArrowUp'||e.key==='ArrowDown'){
       e.preventDefault();return returnNode(lastRows[i+(e.key==='ArrowUp'?-1:1)]?.n)
     }
     if(!item||g.flat)return;
     e.preventDefault();
     if(item.count&&item.folded===expand)return tableAction('twist',k);
     return returnNode(expand?(item.count?lastRows[i+1]?.n:null):folders.map.get(folders.owner.get(k)));
   }
   if(e.key==='ArrowLeft'||expand){
     e.preventDefault();if(kids(k).length&&g.branchFold.includes(k)===expand)return branch(k);
     const other=expand?kids(k)[0]:get(parent(k));
     if(other&&foldedGroup(other.id))g.groups.find(c=>c.id===foldedGroup(other.id).id).fold=false;
     if(other)return returnNode(other)
   }
 }
 function execute(code,k,e){
   if(preview&&!['keep','restore','fit','plus','minus','undo','cancel'].includes(code))return W.toast('先保留或还原整理预览');
   const n=get(k||chosen()),c=g.groups.find(t=>t.id===k);
   if(n?.[placement]&&['add','an','oncanvas','link','group'].includes(code))return W.toast('此位置只读，请先选择设计节点。');
   const edge=s.edges[pickedEdge];$('.fl-menu')?.remove();
   if(g.m==='table'&&tableKeys.includes(code))return tableAction(code,k);
   if(code==='recover'&&g.preUpgrade){
     remember();g.manual=Object.keys(g.preUpgrade.pos).filter(by);Object.assign(g.pos,g.preUpgrade.pos);g.cam=g.preUpgrade.cam;g.layoutKey='';draw();W.save();return
   }
   if(code==='casePick'){
     const obj=get(k);
     if(e.shiftKey||e.ctrlKey||e.metaKey){
       if(obj.historic)return W.toast('历史工况只能回看');
       const ids=previousPicks();
       const id=source(obj).id;
       if(ids.has(id)&&s.activeCase[id]===obj.caseId)ids.delete(id);else ids.add(id);
       clear();selectRef(obj);g.pick=[...ids];draw();W.save();return
     }
     if(chosen()===k)return openRow(obj);
     return returnNode(obj)
   }
   if(code==='branch'){g.fitAll=false;return branch(k)}
   if(['grow','shrink','expandAll','collapseAll'].includes(code)){
     g.fitAll=code==='expandAll';return branch(chosen(),code==='expandAll'?'all':code==='collapseAll'?'none':code)
   }
   switch(code){
    case 'graph':case 'table':groupFocus='';g.m=code;clear();if(code==='graph')uncover(chosen(),'branchFold');break;

    case 'go':return openRow(get(k));
    case 'vtExpand':{
      if(ownerPart(source(get(chosen())))?.id!==k){clear();g.caseKey='';W.select(k)}
      ui.open=ui.open===k?'':k;ui.last='';ui.offset=0;dock.scrollLeft=0;
      lastClick=null;draw();return
    }
    case 'vtChoose':return W.vt.select(k,e.target.closest('[data-fl]').dataset.key);
    case 'vtPick':return W.vt.pick(k);
    case 'vtNew':return W.vt.newTrial(k);
    case 'vtCompare':return W.vt.compare(k);
    case 'vtHistory':{
      const item=source(get(chosen()));
      return W.vt.history(k,item?.type==='analysis'&&ownerPart(item)?.id===k?item.id:'')
    }
    case 'vtReset':ui.open='';return W.vt.reset();
    case 'version':case 'history':{
      const item=get(k),tool=historyTool(item);
      if(!tool)return W.toast('该对象没有可查阅的 CAD 或 CAE 版本');
      lastClick=null;
      const part=ownerPart(item);
      if(design(part))return W.vt.history(part.id,tool==='cae'?item.id:'');
      return W.pickVersion(tool,item.id)
    }
    case 'detail':return W.detail(k);
    case 'add':return W.addNode(rootFor(k||s.selected));
    case 'an':return W.newAnalysis(rootFor(k||s.selected));
    case 'impact':return W.impact();
    case 'run':return W.run(k);
    case 'plan':return W.runTo(k);
    case 'jobs':return W.jobs();
    case 'menu':return menu(n,e);
    case 'gmenu':return menu(null,e,c);
    case 'find':if(isFolder(k))return findFolder(k);g.m='graph';return locate(k);
    case 'link':return linkOther(n);
    case 'oncanvas':clear();connect=k;break;
    case 'pair':return link(g.pick[0],g.pick[1]);
    case 'trialgroup':return makeTrials([k]);
    case 'group':return makeGroup();
    case 'rename':return groupEdit(c);
    case 'fold':if(c&&g.m==='table')return tableAction('twist','grp_'+k);if(c){const source=connect;g.cam={...cam};c.fold=!c.fold;clear();connect=source}break;
    case 'unfold':if(c){remember();g.groups=g.groups.filter(t=>t!==c);clear();W.sidebar?.()}break;
    case 'grun':case 'gretry':return c&&runGroup(c,code==='gretry');
    case 'gsummary':return summary(c);
    case 'pan':panning=!panning;break;
    case 'minus':return zoom(1/1.17);
    case 'plus':return zoom(1.17);
    case 'fit':g.cam=null;g.fitAll=true;break;
    case 'hide':g.hide=!g.hide;clear();break;
    case 'wires':return wireList();
    case 'edit':if(edge)return link(edge.a,edge.b,pickedEdge);break;
    case 'unlink':if(edge)return unlink(pickedEdge);break;
    case 'cancel':case 'restore':revert();clear();break;
    case 'tidy':return tidy();
    case 'keep':if(preview){const p=copy(g.pos),m=copy(g.cam);revert();remember();g.pos=p;g.cam=m;g.manual=[];}break;
    case 'undo':if(!preview)return W.undoFlow();revert();break;
   }
   draw();W.save();
 }
 const wireSelect=(i,owner)=>{
   if(i<0){W.toast('受保护的归属关系，请在对象详情中核对');if(owner)selectRef(get(owner));draw();return}
   clear();pickedEdge=i;draw()
 };
 const selectNode=(k,e)=>{
   if(g.m==='table'&&isFolder(k))return tableAction('twist',k);
   const item=get(k);if(!item)return;
   if(g.m==='table'){
     const t=Date.now(),twice=lastClick&&lastClick.k===k&&t-lastClick.t<410;
     lastClick={k,t};clear();if(twice){lastClick=null;return openRow(item)}
     return returnNode(item);
   }
   g.caseKey='';
   if(connect){const a=connect;clear();draw();return item[placement]?W.toast('装配位置只读，不能连接。'):link(a,k)}
   const add=e.shiftKey||e.ctrlKey||e.metaKey;
   if(item[placement]){
    if(add)return W.toast('装配位置只读，不能加入分组。')
    const t=Date.now(),twice=lastClick?.k===k&&t-lastClick.t<410;
    lastClick=twice?null:{k,t};clear();return twice?openRow(item):returnNode(item)
   }
   if(add){
    const ids=previousPicks();
    if(ids.has(k))ids.delete(k);else ids.add(k);
    clear();g.pick=[...ids];if(g.pick.length)W.select(g.pick.at(-1));draw();W.save();return
   }
   const t=Date.now(),twice=lastClick&&lastClick.k===k&&t-lastClick.t<410;
   lastClick={k,t};clear();W.select(k);
   if(twice){lastClick=null;return target(k)}
   draw();W.save()
 };
 root.addEventListener('contextmenu',e=>{
   if(e.target.closest('input,select,textarea'))return;
   e.preventDefault();const n=e.target.closest('[data-nd],[data-row]'),c=e.target.closest('[data-group]');
   if(!c&&n?.dataset.row&&isFolder(n.dataset.row))return menu(null,e,g.groups.find(group=>'grp_'+group.id===n.dataset.row));
   menu(n&&source(get(n.dataset.nd||n.dataset.row)),e,c&&g.groups.find(x=>x.id===c.dataset.group))
 });
 root.addEventListener('click',e=>{
    if(drag?.moved)return;
    const b=e.target.closest('[data-fl]');if(b)return execute(b.dataset.fl,b.dataset.fi,e);
    if(e.target===view||e.target.closest('.fl-menu'))return;$('.fl-menu')?.remove();
    const row=e.target.closest('[data-row]');if(row)return selectNode(row.dataset.row,e);
    const line=e.target.closest('[data-wire]');if(line)return wireSelect(+line.dataset.wire,line.dataset.owner)
 });
 function boundary(x,y,w,h){return {x:Math.min(x,x+w),y:Math.min(y,y+h),w:Math.abs(w),h:Math.abs(h)}}
 const intersects=(a,b)=>a.x<=b.x+b.w&&a.y<=b.y+b.h&&a.x+a.w>=b.x&&a.y+a.h>=b.y;
 function begin(e){
    if(g.m!=='graph'||e.button===2||e.target.closest('.fl-float,[data-fl],[data-wire]'))return;
    const n=e.target.closest('[data-nd]'),grp=e.target.closest('[data-group]'),port=e.target.closest('[data-port]');
    const c=g.groups.find(x=>x.id===grp?.dataset.group);
    const kind=e.button===1||space||panning&&!n&&!c?'pan':port?'line':n?'node':c?'group':'box';
    if(preview&&kind!=='pan')return;
    const key=n?.dataset.nd;
    const ids=c?.ids||(key&&g.pick.includes(key)?[...g.pick]:key?[key]:[]);
    drag={kind,key,c,ids,camera:{...cam},press:xy(e.clientX,e.clientY),before:copy(g.pos),start:point(e.clientX,e.clientY),moved:false,id:e.pointerId};
    $('.fl-menu')?.remove();view.setPointerCapture(e.pointerId);
    if(kind==='line'||kind==='pan')e.preventDefault()
 }
 function move(e){
  const d=drag;if(!d||d.id!==e.pointerId)return;
  const dx=e.clientX-d.press.x,dy=e.clientY-d.press.y;
  if(!d.moved&&Math.hypot(dx,dy)<4)return;
  if(!d.moved){if(d.kind==='node'||d.kind==='group')remember();d.moved=true;g.cam={...d.camera}}
  const end=point(e.clientX,e.clientY),world=$('.fl-world');
  if(d.kind==='pan'){g.cam={...d.camera,x:d.camera.x-dx/d.camera.k,y:d.camera.y-dy/d.camera.k};transform();return}
  if(d.kind==='line'){
    let line=$('.fl-temp');if(!line){line=document.createElementNS('http://www.w3.org/2000/svg','path');line.classList.add('fl-temp');$('.fl-svg').append(line)}
    line.setAttribute('d','M'+d.start.x+' '+d.start.y+' L'+end.x+' '+end.y);
    const n=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-nd]');$('.fl-highlight')?.classList.remove('fl-highlight');if(n&&n.dataset.nd!==d.key)n.classList.add('fl-highlight');return
  }
  if(d.kind==='box'){
    let bar=$('.fl-rect');if(!bar){bar=document.createElement('div');bar.className='fl-rect';world.append(bar)}
    const r=boundary(d.start.x,d.start.y,end.x-d.start.x,end.y-d.start.y);bar.style.cssText=posAttr(r);d.box=r;return
  }
  const x=Math.round(dx/cam.k),y=Math.round(dy/cam.k);
  for(const id of d.ids){const p=d.before[id];if(p)g.pos[id]=xy(p.x+x,p.y+y)}
  for(const item of el.querySelectorAll('[data-nd]')){const id=item.dataset.nd;if(d.ids.includes(id))item.style.cssText=posAttr(rect(get(id)))}
  for(const box of el.querySelectorAll('[data-box]'))box.style.cssText=posAttr(groupBox(renderGroups.find(c=>c.id===box.dataset.box)));
  $('.fl-edges').innerHTML=wires()
 }
 function finish(e){
    const d=drag;if(!d||d.id!==e.pointerId)return;drag=null;
    if(view.hasPointerCapture(e.pointerId))view.releasePointerCapture(e.pointerId);
    if(!d.moved){
      if(d.kind==='line')return connect?selectNode(d.key,e):menu(by(d.key),e,null,true);
      if(d.kind==='node')return selectNode(d.key,e);
      if(d.kind==='group'){
        const t=Date.now();if(lastClick?.k===d.c.id&&t-lastClick.t<420)return groupEdit(d.c);
        lastClick={k:d.c.id,t};clear();pickGroup=d.c.id;
      }
      else if(d.kind==='box')clear();
    }else if(d.kind==='box'&&d.box){
      const old=e.shiftKey?g.pick:[];clear();g.pick=[...new Set([...old,...allNodes().filter(n=>!isCase(n)&&!n[placement]&&intersects(d.box,rect(n))).map(n=>n.id)])];if(g.pick.length)W.select(g.pick[0]);
    }else if(d.kind==='line'){
      const over=document.elementFromPoint(e.clientX,e.clientY)?.closest('[data-nd]')?.dataset.nd;
      draw();if(!over)return W.addNode(rootFor(d.key));if(get(over)?.[placement])return W.toast('装配位置只读，不能连接。');return link(d.key,over);
    }
    if(d.moved&&['group','node'].includes(d.kind))g.manual=[...new Set([...g.manual,...d.ids])];
    draw();W.save()
 }
 view.addEventListener('pointerdown',begin);
 view.addEventListener('pointermove',move);
 view.addEventListener('pointerup',finish);
 view.addEventListener('pointercancel',()=>{if(drag){g.pos=drag.before;drag=null;draw()}});
 view.addEventListener('dblclick',e=>{if(g.m==='graph'&&e.target===view&&!preview)execute('add')});
 view.addEventListener('wheel',e=>{if(g.m!=='graph'||e.target.closest('.fl-menu'))return;e.preventDefault();zoom(e.deltaY>0?.91:1.1,[e.clientX,e.clientY])},{passive:false});
 function key(e){
   if(!el.isConnected||e.defaultPrevented||e.isComposing||e.altKey||document.querySelector('dialog[open]'))return;
   if(s.split&&s.active!==el.dataset.pane)return;
   // 重绘选中卡片会让焦点回到 body。侧栏、作业层和其他工作页的按键不归画布处理。
   if(!el.contains(e.target)&&(e.target!==document.body||W.jobsShown))return;
   if((e.ctrlKey||e.metaKey)&&(e.shiftKey||!['z','g'].includes(e.key.toLowerCase())))return;
   if(e.repeat&&!e.key.startsWith('Arrow'))return;
   if(e.key==='Escape'&&$('.fl-menu')){
     e.preventDefault();
     const menu=$('.fl-menu');menu.remove();
     if(menu.classList.contains('fl-cols-menu'))$('[data-fl="columns"]')?.focus();
     return
   }
   if(e.target.isContentEditable||e.target.closest('input,select,textarea,[role=textbox],.fl-menu'))return;
   if(e.key==='Escape'&&W.jobsShown)return;
   if(!e.target.closest('button')&&(e.key==='ArrowRight'||e.key==='ArrowLeft'||g.m==='table'&&['ArrowUp','ArrowDown','Enter'].includes(e.key)))return arrows(e);
   if(g.m!=='graph')return;
   const k=e.key.toLowerCase();
   if(k==='escape'){execute('cancel');return}
   if(k===' '&&!e.target.closest('button')){space=true;view.classList.add('fl-pan');e.preventDefault();return}
   if(e.ctrlKey||e.metaKey){if(k==='z'||k==='g'){e.preventDefault();execute(k==='z'?'undo':'group')}return}
   if(k==='delete'||k==='backspace'){if(pickedEdge>=0){e.preventDefault();execute('unlink')}else if(pickGroup){e.preventDefault();execute('unfold',pickGroup)}return}
   if(k==='f')execute('fit');
   if(k==='n')execute('add');
   if(k==='l'&&s.selected)execute('oncanvas',get(chosen())?.[placement]?chosen():s.selected);
   if(k==='enter'&&e.target.dataset.nd)openRow(get(e.target.dataset.nd))
 }
 const stopSpace=()=>{space=false;if(!panning)view.classList.remove('fl-pan')};
 document.addEventListener('keydown',key);
 document.addEventListener('keyup',stopSpace);
 const resize=new ResizeObserver(()=>{if(g.m==='graph')transform()});resize.observe(view);
 el._tick=()=>{
   for(const elStatus of el.querySelectorAll('[data-stage]')){
     const n=get(elStatus.dataset.stage);
     if(n)elStatus.textContent=status(n)
   }
   for(const bar of el.querySelectorAll('[data-progress]'))bar.style.width=Math.min(100,Math.max(3,Number(live(bar.dataset.progress)?.progress)||0))+'%'
 };
 el._dispose=()=>{rememberScroll();revert();mounts.delete(locate);resize.disconnect();document.removeEventListener('keydown',key);document.removeEventListener('keyup',stopSpace)};
 draw()
};
})();

