import {positionRows,placement} from './assembly-positions.js'
import {inspectPosition} from './position-panel.js'

(function(){
'use strict'
const V=window.VE,{esc:E,button:B,ico:I}=V
const labels=[['产品结构','boxes'],['仿真分析','activity'],['工程需求','target'],['工程资料','files']]
const parts=n=>['part','assembly'].includes(n.type)
const makeBtn=(act,title,ic)=>B(act,'',ic,'',`title="${title}" aria-label="${title}"`)
const qty=n=>n.mass==null?'':`${n.mass} kg`
const cache=new WeakMap()
// Node ids identify placements. A definition, its label and its current V/T are not row ids.
function distinct(items){
 const seen=new Set()
 return items.filter(({id})=>{
   if(seen.has(id))return false
   seen.add(id)
   return true
 })
}
V.flowNodes=s=>distinct(s.nodes.filter(n=>!n.standalone))
V.flowItems=s=>positionRows(V,V.flowNodes(s))
V.selectedPosition=(s,map)=>{
 const key=s.graph?.positionKey
 if(!key||V.active()?.k!=='flow')return
 const n=map?map.get(key):V.flowItems(s).find(row=>row.id===key)
 if(n?.[placement]&&n[placement].part===s.selected)return n
}
// A linked static run opens its frozen field directly. It has no editable default case.
V.flowCases=n=>n.staticRecord?[]:distinct(n.cases?.length?n.cases:[{id:'default',name:'默认工况'}])
V.flowSearch=text=>String(text).trim().toLowerCase().replace(/(v\d+)\s*[-· ]?\s*(t\d+)/g,'$1-$2')
const version=key=>V.vt?.labels?.(key)||key
// Synthetic folders belong to the product directory only. They carry no mass or analysis ids.
function designFolder(n,current){
 const id='vt-dir-'+n.id,all=V.vt.list(n.id)
 if(all.length<2)return
 const trialCount=all.filter(v=>v.trial).length
 const option=v=>{
   const viewed=v.key===current.key,used=v.key===current.adopted
   return {id:'vt-choice-'+n.id+'-'+v.key,type:'vtOption',ic:v.trial?'git-branch':'box',
     name:(v.trial||v.base)+' · '+v.name,rev:[used?'采用':'',viewed?'查看':''].filter(Boolean).join(' · '),
     code:v.label+' '+v.note,viewed,act:'vtSwitch:'+n.id+':'+v.key,sub:[]}
 }
 return {id,name:'设计方案',ic:'folder',type:'vtDir',act:'fold:'+id,rev:trialCount?trialCount+' 个方案':all.length+' 个版本',
   sub:all.filter(v=>!v.trial).map(base=>({...option(base),expanded:base.base===current.base,
     sub:all.filter(t=>t.trial&&t.base===base.base).map(option)}))}
}
function tree(s,cat){
const real=V.flowItems(s),existing=new Map(real.map(n=>[n.id,n])),children=new Map()
const add=(parent,n)=>{if(!children.has(parent))children.set(parent,[]);children.get(parent).push(n)}
for(const n of real){
let parent=n.counterpart&&existing.has(n.counterpart)?n.counterpart:n.parent
if(!existing.has(parent))parent=''
if(!cat||parts(n)||n.type===['','analysis','req','doc'][cat])add(parent,n)
}
for(let group of s.graph?.groups||[]){
if(cat>1)break
let ids=[...new Set(group.ids)].map(id=>existing.get(id)).filter(Boolean),owner=ids[0]?.parent
if(!owner||ids.length<2||!ids.every(n=>n.parent===owner&&n.type==='analysis'&&!n.counterpart))continue
let peers=children.get(owner)
if(!peers||!ids.every(n=>peers.includes(n)))continue
let g={id:'grp_'+group.id,name:group.name,type:'group',rev:ids.length+' 项'}
let idx=peers.findIndex(n=>ids.includes(n))
if(idx<0)continue
const rest=peers.filter(n=>!ids.includes(n));rest.splice(idx,0,g);children.set(owner,rest);children.set(g.id,ids)
}
function collect(n,path=[]){
if(path.includes(n.id))return
if(n[placement])return cat?undefined:{...n,act:'position:'+n.id,sub:[]}
let sub=(children.get(n.id)||[]).map(r=>collect(r,path.concat(n.id))).filter(Boolean)
if(cat&&parts(n)&&!sub.length)return
if(n.type==='analysis'){
let tests=V.flowCases(n).map((c,k)=>{
 const value=k||c.historic?c.value:n.value
 const input=version(c.historic?c.rev:c.rev||n.rev)
 return {id:'case_'+n.id+'_'+c.id,name:c.name,type:'case',parent:n.id,caseId:c.id,
   rev:value||input,code:[input,c.historic?'历史记录':k?c.status:n.status].filter(Boolean).join(' · '),sub:[],historic:!!c.historic}
})
for(let r of s.runs.filter(x=>x.node===n.id&&(!V.vt||V.vt.runMatches(x)))){
let item=r.caseId==null?tests[0]:tests.find(c=>c.caseId===r.caseId)
if(!item||item.sub.some(x=>x.id==='run_'+r.id))continue
item.sub.push({id:'run_'+r.id,name:r.id,type:'run',rev:r.rev,sub:[],act:'record:'+r.id,code:r.solver+' '+r.value})
}
sub=tests.concat(sub)
}
if(!cat&&parts(n)&&n.type==='part'){
const design=V.vt?.current(n.id)
const folder=design&&designFolder(n,design)
if(folder)sub.unshift(folder)
let mass=design?.mass??(n.id==='block'?s.cadVersions.at(-1)?.mass:n.mass)
let detail=(k,name,rev,ic,act)=>({id:n.id+'_'+k,name,rev,type:'property',sub:[],ic,act})
sub.push(detail('geom','设计模型',design?.label||n.rev,'box','cad:'+n.id))
if(mass!=null)sub.push(detail('mass','设计质量',Number(Number(mass).toFixed(3))+' kg','scale','detail:'+n.id))
}
if(!cat&&n.type==='assembly'&&n.mass!=null)sub.push({id:n.id+'_info',name:'质量明细',rev:qty(n),type:'property',sub:[],ic:'scale',act:'mass:'+n.id})
if(n.type==='req')for(let m of s.lib?.req?.[n.id]?.list||[])sub.push({id:n.id+'_'+m.id,name:m.name,rev:m.unit,type:'property',sub:[],ic:'target',act:'req:'+n.id})
return {...n,sub}
}
return (children.get('')||[]).map(n=>collect(n)).filter(Boolean)
}
function sidebar(el,focus){
const s=V.s,cat=s.treeTab||0,st=cache.get(s)||{q:'',pos:[0,0,0,0]},k=cat?'dir'+cat:'fold'
cache.set(s,st)
let fold=s[k]??={},nodes=tree(s,cat)
const selection=V.selectedPosition(s)?.id||s.selected
const old=el.querySelector('.ve-tree')
if(old)st.pos[+old.dataset.cat]=old.scrollTop
const isSelectedCase=n=>n.type==='case'&&s.selected===n.parent&&s.activeCase?.[n.parent]===n.caseId&&s.graph?.caseKey
function walk(branch,f,path=[]){for(let n of branch){f(n,path);if(n.sub.length)walk(n.sub,f,path.concat(n.id))}}
walk(nodes,(n,path)=>{
if(n.sub.length&&fold[n.id]==null)fold[n.id]=n.expanded?false:cat?n.type==='analysis'||n.type==='case':n.id!=='engine'&&n.id!=='blockGroup'&&n.id!=='shell'
if(focus&&(n.id===selection||isSelectedCase(n)))for(let id of path)fold[id]=false
})
el.innerHTML=B('projects',`<span class="ve-ellipsis">${E(s.nodes[0].name)}</span>${I('chevron-down',13)}`,'boxes','ve-project')+B('plugins','插件','puzzle',V.active().k==='plugins'?'ve-on':'')+`<div class="ve-sep"></div><div class="ve-line ve-cats">${labels.map(([n,i],j)=>B('cat:'+j,`<span>${['结构','仿真','需求','资料'][j]}</span>`,i,cat===j?'ve-on':'',`title="${n}" aria-label="${n}"`)).join('')}</div><div class="ve-section">${labels[cat][0]}<div class="ve-fill"></div>${makeBtn('dirall:open','全部展开','chevrons-up-down')}${makeBtn('dirall:fold','全部折叠','chevrons-down-up')}${makeBtn('searchdir','搜索目录','search')}${makeBtn(['add','new','req','docs'][cat],'新建或管理','plus')}</div><div class="ve-dfind" ${st.search?'':'hidden'}>${I('search',13)}<input placeholder="名称、编号或工况" value="${E(st.q)}" aria-label="搜索当前目录">${makeBtn('endfind','结束搜索','x')}</div><div class="ve-tree" role="tree" aria-label="${labels[cat][0]}" data-cat="${cat}"></div><div class="ve-sep"></div>`+B('compare','版本对比','columns-2')+B('versions','版本历史','history')+B('storage','本地存储','hard-drive')+'<div class="ve-sizer" role="separator" aria-label="调整工程目录宽度" title="拖动调整宽度，双击恢复"></div>'
const out=el.querySelector('.ve-tree'),box=el.querySelector('input')
function draw(){
let query=V.flowSearch(st.q)
function row(n,depth=0){
const has=!!n.sub.length,closed=!!fold[n.id],self=V.flowSearch([n.name,n.code,n.rev,n.kind,n.id,n.value,n.status].join(' ')).includes(query)
let kids=has&&(query||!closed)?n.sub.map(c=>row(c,depth+1)).join(''):''
if(query&&!self&&!kids)return ''
let open=query?!!kids:!closed,selected=n.id===selection||isSelectedCase(n)
let icon=n.ic||({case:'layers',run:'history',group:'folder'})[n.type]||V.typeIcon[n.type]
const design=n.type==='part'&&!n[placement]&&cat<2?V.vt?.current(n.id):null
const title=design?'切换设计 · '+n.name+' · 查看 '+design.label+' · 总成采用 '+design.adopted:''
const chip=design?B('vtPick:'+n.id,E(design.label)+I('chevron-down',11),'','ve-vt-pick '+(design.key===design.adopted?'':'ve-diff'),`title="${E(title)}" aria-label="${E(title)}"`):''
let label=n.name,rev=design?'':version(n.rev)||'',desc=[label,n.code,rev,n.status,n.value,qty(n),n.historic?'历史工况，只读':''].filter(Boolean).join(' · ')
let action=n.act||(n.type==='case'?'case:'+n.parent+':'+n.caseId:n.type==='group'?'fold:'+n.id:'pick:'+n.id)
let arrow=has?B('fold:'+n.id,'',open?'chevron-down':'chevron-right','ve-tog',`aria-label="${open?'收起':'展开'}${E(label)}" title="${open?'收起':'展开'}${E(label)}"`):'<span class="ve-space"></span>'
return `<div class="ve-branch" role="treeitem" aria-level="${depth+1}" ${has?'aria-expanded="'+open+'"':''} data-dir="${E(n.id)}"><div class="ve-leaf ${selected?'ve-on':''} ${n.viewed?'ve-vt-view':''}" style="--depth:${Math.min(depth,10)}">${arrow}${B(action,`<span class="ve-ellipsis">${E(label)}</span><span class="ve-rev">${E(rev)}</span>`,icon,'ve-route',`title="${E(desc)}" ${n.viewed?'aria-current="true"':''}`)}${chip}</div>${kids?`<div role="group">${kids}</div>`:''}</div>`
}
out.innerHTML=nodes.map(n=>row(n)).join('')||'<div class="ve-note">'+(query?'未找到匹配项':'此分类暂无对象')+'</div>'
if(cat>1)out.insertAdjacentHTML('beforeend',B(cat===2?'req':'docs',cat===2?'管理需求与指标':'管理资料与报告','arrow-up-right','ve-blue'))
}
draw()
out.onscroll=()=>{if(out.isConnected)st.pos[cat]=out.scrollTop}
out.scrollTop=st.pos[cat]
if(focus)(out.querySelector('.ve-leaf.ve-on [data-ve^="case:"]')||out.querySelector('.ve-leaf.ve-on'))?.scrollIntoView({block:'nearest',inline:'nearest'})
box.oninput=()=>{st.q=box.value;draw()}
box.onkeydown=e=>{if(e.key==='Escape'){st.q='';st.search=false;sidebar(el)}}
if(st.focus){box.focus();st.focus=false}
if(innerWidth>940&&s.treeWidth)el.style.width=Math.min(s.treeWidth,Math.max(235,innerWidth*.34))+'px'
let handle=el.querySelector('.ve-sizer')
handle.onpointerdown=e=>{handle.setPointerCapture(e.pointerId);e.preventDefault()}
handle.onpointermove=e=>{if(!handle.hasPointerCapture(e.pointerId))return;s.treeWidth=Math.max(225,Math.min(470,Math.min(innerWidth*.34,e.clientX)));el.style.width=s.treeWidth+'px'}
handle.onpointerup=()=>V.save()
handle.ondblclick=()=>{delete s.treeWidth;el.style.width='';V.save()}
function change(){sidebar(el);V.save()}
Object.assign(V.actions,{
dirall:how=>{st.q='';walk(nodes,n=>{if(n.sub.length)fold[n.id]=how==='fold'});change()},
searchdir:()=>{st.search=true;st.focus=true;change()},
endfind:()=>{st.search=false;st.q='';change()},
fold:id=>{if(st.q)st.q='';fold[id]=!fold[id];change()},
cat:i=>{s.treeTab=Number(i);st.q='';change()},
detail:id=>V.detail(id),
position:id=>{
 const row=V.flowItems(s).find(n=>n.id===id&&n[placement])
 if(s!==V.s||!row)return V.toast('装配位置已变化，请重新核对。')
 if(selection===id||V.active().k!=='flow'||V.active().vtLook)return inspectPosition(V,row)
 V.locate(id)
},
case:key=>{let [id,cid]=key.split(':');s.activeCase[id]=cid;V.select(id);if(V.active().k==='flow')V.locate?.(id,cid);V.open('cae',id)}
})
}
V.structure=(s,cat=0)=>tree(s,cat)
V.directory=sidebar
})();
