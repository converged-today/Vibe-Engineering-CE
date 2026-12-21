(function(){
'use strict';
const $=id=>document.getElementById(id), root=$("shell"),dlg=$("vedlg"), assets=window.VE_ASSETS
const esc=t=>(''+(t??'')).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const aliases={'fold-vertical':'chevrons-down-up','unfold-vertical':'chevrons-up-down','circle-help':'circle-question-mark','history':'rotate-ccw-clock','rotate-ccw':'rotate-ccw','list-checks':'list-checks'}
const ico=(k,w=16)=>`<svg class="ve-ico" width="${+w||16}" height="${+w||16}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${window.VE_ICONS[k]||window.VE_ICONS[aliases[k]]||window.VE_ICONS.box}</svg>`
const uid=(p='v')=>p+Date.now().toString(36)+Math.random().toString(36).slice(2,6), img=k=>assets[k]||assets.block
const V=window.VE={ico,esc,uid,img}
const logo=`<svg viewBox="0 0 32 30"><path d="M1 4h7l9 16 8-16h6L17 29z" fill="#315df6"/><path d="M11 4h11l-5.4 11z" fill="#789aff"/></svg>`
let timer,small=innerWidth<941,side=!small,agent=!small,cat=0,projects=false,db,projectScope='',q='',views=[]
const defs=[['engine','直列四缸发动机','assembly','','V3'],['block','气缸体','part','engine','V8'],['head','气缸盖','part','engine','V6'],['modal','自由模态分析','analysis','block','V8','模态分析','638 Hz'],['stress','静强度分析','analysis','block','V8','静力分析','174 MPa'],['buckling','屈曲分析','analysis','block','V8','屈曲分析',''],['engmode','整机模态分析','analysis','engine','V3','模态分析','318 Hz'],['req1','一阶频率要求','req','engine','V1'],['doc1','结构验证报告','doc','engine','V1']]
const catalog=[['ICE','发动机开发'],['E01','新能源动力平台'],['T02','整车热管理'],['P03','工业泵站']]
const systems=[['ice','ICE','直列四缸发动机','ICE-01','engine',1],['edu','E01','电驱总成','EDU-01','drive',1],['bat','E01','动力电池包','BAT-02','battery'],['th','T02','热管理系统','THM-01','thermal'],['pm','P03','离心泵机组','PMP-01','pump']]
const date=()=>new Date().toLocaleString("zh-CN",{hour12:false});V.date=date
function seed(sys){
const demo=sys[0]==='ice'
const nodes=defs.slice(0,demo?9:1).map(([id,name,type,parent,rev,kind,value])=>({id,name,type,parent,rev,kind,value,...(kind?{input:parent,solver:'CalculiX',status:value?'已完成':'待配置'}:{})}))
nodes[0].name=sys[2]
if(!demo&&nodes.length>1){nodes[1].name=sys[2]+'壳体';nodes[2].name='端盖'}
return V.hydrate({baselinePending:demo,nodes,edges:demo?[{a:'modal',b:'doc1',kind:'data',label:'一阶频率'}]:[],rev:'V8',rib:4,cadDirty:false,assembly:'V8',selected:demo?'block':'engine',threshold:620,jobs:[],runs:nodes.filter(n=>n.value).map((n,i)=>({id:['ENG-502','ENG-505','ENG-503'][i],node:n.id,rev:n.rev,solver:n.solver,value:n.value,mesh:'M5',time:'2026/12/16',accepted:true})),cae:{},templates:[],lib:{},enabled:{SolidCraft:true,Gmsh:true,CalculiX:true,Abaqus:false,CLI:true,Skill:true,MCP:false,'疲劳计算':true},tabs:[{k:'flow',id:'',key:'flow:'}],active:'flow:',cadVersions:[{rev:'V8',rib:4,mass:28.40,note:'基准设计',time:'2026/12/16'}],snaps:[],history:[],messages:[],convos:[],memory:'',mode:'只读',fold:{},jobsConfig:{max:2,cpu:8,mem:16,notify:true,tray:true},log:[],paused:false},sys[0],true)
}
const node=id=>V.s.nodes.find(n=>n.id===id), typeIcon={assembly:'boxes',part:'box',analysis:'activity',req:'target',doc:'file-text',plugin:'puzzle'}, types={statics:['静力分析','activity'],staticResult:['静力结果','chart-line'],stepMesh:['网格','boxes'],cadHistory:['历史设计','lock-keyhole'],caeHistory:['历史分析','lock-keyhole'],archive:['只读','lock-keyhole'],flow:['VibeFlow','workflow'],cad:['CAD','box'],cae:['CAE','activity'],docs:['工程资料','file-text'],req:['工程需求','target'],plugins:['插件','puzzle'],versions:['版本历史','history'],compare:['版本对比','columns-2'],storage:['本地存储','hard-drive'],evidence:['前端盖 · 实机记录','file-search']}
const button=(act,name,icon='',cl='',at='')=>`<button data-ve="${esc(act)}" class="${cl}" ${at}>${icon?ico(icon):''}${name}</button>`
function toast(m){clearTimeout(timer);let t=$('toast');t.textContent=m;if(dlg.open)dlg.appendChild(t);else document.body.appendChild(t);timer=setTimeout(()=>t.textContent='',4000)}
function close(){dlg.classList.remove('vt-drawer');if(dlg.contains($('toast')))document.body.appendChild($('toast'));dlg.close();dlg.innerHTML=''}
function modal(title,html,setup,w=500){close();dlg.style.setProperty('--dw',Math.min(1380,+w||500)+'px');dlg.innerHTML=`<div class="ve-dtitle">${esc(title)}${button('close','','x')}</div><div class="ve-dbody">${html}</div>`;dlg.showModal();dlg.scrollTop=0;if(typeof setup==='function')setup(dlg.querySelector('.ve-dbody'))}
dlg.addEventListener('cancel',e=>{e.preventDefault();close()})
function save(){return V.session.queue(db)}
function reset(){V.disposeEditors?.();V.deauthorize?.();db={index:'ice',catalog:structuredClone(catalog),systems:structuredClone(systems),states:{ice:seed(systems[0])}};V.s=db.states.ice}
function start(state){
if(state===null)reset()
else {db=state;V.s=db.states[db.index]}
for(const [id,st] of Object.entries(db.states)){
 const flow=st.tabs.find(t=>t.k==='flow'&&t.key==='flow:')||{k:'flow',id:'',key:'flow:'}
 st.tabs=[flow,...st.tabs.filter(t=>t.k!=='flow')]
 if(!V.session.hasArchive){
  st.tabs=st.tabs.filter(tab=>tab.k!=='evidence')
 }
 if(!st.tabs.some(tab=>tab.key===st.active))st.active='flow:'
 V.hydrate(st,id)
}
route()
window.addEventListener('hashchange',route)
V.clock?.()
}
function route(){
const h=location.hash.slice(1).split('/');projects=h[0]==='projects'
close();V.jobsShown=false;V.deauthorize?.()
if(['trials','vtcompare','impact','new','jobs','cae','cad','req','docs','compare','versions','flow','table','cadHistory','caeHistory'].includes(h[0])){if(V.sys()!=='ice'&&db.states.ice){db.index='ice';V.s=db.states.ice}V.s.split=null}
if(h[0]==='table'||h[0]==='flow'){if(V.s.graph)V.s.graph.m=h[0]==='table'?'table':'graph';open('flow');if(h[0]==='table'&&V.s.graph?.m!=='table'){V.s.graph.m='table';render()}}
else if(types[h[0]])open(h[0],h[1]||(h[0]==='cae'?'modal':h[0]==='cad'?'block':''));else render()
if(h[0]==='cap'){useSystem('edu');V.s.activeCase.capModal='capModalC1';V.s.split=null;open('cae','capModal')}
if(['trials','vtcompare'].includes(h[0])){V.vt.clearInspection();open('flow');if(h[0]==='trials')V.vt.pick('block');else V.vt.compare('block')}
if(h[0]==='new')V.newAnalysis('block');if(h[0]==='jobs')V.jobs();if(h[0]==='impact')V.impact()
}
function label(t){
if(t.k==='statics')return '静力分析 · '+(node(t.id)?.name||'STEP')
if(t.k==='staticResult')return '静力结果 · '+t.id.split('~').at(-1).slice(0,12)
if(t.k==='stepMesh')return '网格 · '+(node(t.id)?.name||'STEP');const vtitle=V.vt?.pageLabel?.(t);if(vtitle)return vtitle;if(['cadHistory','caeHistory'].includes(t.k))return V.historyLabel(t);if(t.k==='archive')return '只读 · '+(t.id.startsWith('cad-')?'气缸体 '+t.id.slice(4):t.id);const n=node(t.id);return ['cad','cae'].includes(t.k)?types[t.k][0]+' · '+(n?.name||'独立工作页')+(n?.rev?' '+n.rev:''):t.k==='docs'&&n?n.name:t.k==='compare'&&n?'运行对比 · '+n.name:types[t.k][0]}
function active(){return V.s.tabs.find(t=>t.key===V.s.active)||V.s.tabs[0]}
function renderAgent(){
 const tab=active(),pane=$('veagent')
 if(pane&&['cadHistory','caeHistory','archive'].includes(tab.k)){
  pane.innerHTML=`<div class="ve-note">${esc(label(tab))}<br>历史只读 · 返回工作区后可继续使用工程助手</div>`
 }else V.agent?.()
}
function focusTab(tab){
 const s=V.s
 if(tab.key===s.active&&tab.k==='flow')return
 if(tab.key!==s.active){
  if(active().k==='flow')s.flowSelected=s.selected
  V.deauthorize?.()
  // split 始终指向另一页，切换焦点不交换两块视口的位置。
  if(s.split===tab.key){s.split=s.active;s.activeLeft=!s.activeLeft}
  s.active=tab.key
 }
 const id=tab.vtLook?.part||(tab.k==='flow'?s.flowSelected:tab.k==='caeHistory'?V.historyRecord(tab.id)?.node:tab.k==='cadHistory'?tab.id.split('@')[0]:tab.id)
 if(node(id))s.selected=id
}
function activate(tab){
 V.jobsShown=false;close();projects=false
 focusTab(tab)
 if(small)side=agent=false
 render()
}
function open(k,id=''){
if(k==='cad'&&node(id)?.stepMesh)k='stepMesh'
if((k==='stepMesh'||k==='statics')&&!node(id)?.stepMesh)return
if((k==='statics'||k==='staticResult')&&!V.session.hasMechanicsV3)return toast('当前工作区缺少静力计算服务。')
if(!types[k] || (k==='evidence'&&!V.session.hasArchive))return
const s=V.s
if(k==='flow')id=''
if(k==='compare'&&!node('block')&&!id)id=s.runs[0]?.node||''
if(k==='cad'&&!node(id))id=node('block')?'block':s.nodes.find(x=>x.type==='part')?.id||'engine'
if(k==='cae'&&!node(id)){V.newAnalysis();return}
const key=k+':'+id
let tab=s.tabs.find(t=>t.key===key)||V.vt?.matchingPin(k,id)
if(!tab){tab={k,id,key};s.tabs.push(tab)}
activate(tab)
}
function closeTab(tk){
 const s=V.s,i=s.tabs.findIndex(t=>t.key===tk),tab=s.tabs[i]
 if(!tab||tab.k==='flow')return
 const finish=()=>{
  if(s!==V.s||!s.tabs.includes(tab))return
  if(tk===s.active){
   focusTab(s.tabs.find(t=>t.key===s.split)||s.tabs[s.tabs.indexOf(tab)-1])
   s.split=null
  }else if(s.split===tk)s.split=null
  s.tabs.splice(s.tabs.indexOf(tab),1)
  render()
 }
 V.vt.beforeClose(tab,views.find(el=>el.dataset.pane===tk),finish)
}
function select(id){if(!node(id))return;V.s.selected=id;sidebar(true);renderAgent();save()}
function sidebar(focus=false){
let el=$('veside')
if(el&&!projects)V.directory?.(el,focus)
}
function selectTarget(id){
const n=node(id);if(!n)return
const k={assembly:'flow',part:'cad',analysis:'cae',req:'req',doc:'docs',plugin:'plugins'}[n.type];open(k,id);if(k==='flow'){select(id);V.locate?.(id)}
}
function focusPane(tab){
 const s=V.s
 if(!tab||s.split!==tab.key||dlg.open)return
 focusTab(tab)
 if(V.vt.needsProjection(tab)||V.vt.sameEditor(tab,s.tabs.find(t=>t.key===s.split)))return render()
 // 当前控件还要处理这次点击，避免重建表单或打断拖拽。
 for(const el of views)el.parentElement.querySelector('.ve-pane-label')?.classList.toggle('on',el.dataset.pane===tab.key)
 for(const el of root.querySelectorAll('.ve-tab'))el.classList.toggle('ve-on',el.dataset.key===tab.key)
 sidebar();renderAgent();save()
}
// SolidCraft 的 iframe 由原生编辑器放在 shell 外部，内部点击不会冒泡到工作页。
window.addEventListener('blur',()=>{
 const frame=document.activeElement
 if(!V.s?.split||!frame?.matches('.vr-editor'))return
 const rect=frame.getBoundingClientRect()
 const el=views.find(el=>{
  const slot=el.querySelector('.vr-stage')?.getBoundingClientRect()
  return slot&&Math.abs(slot.left-rect.left)<2&&Math.abs(slot.top-rect.top)<2
 })
 if(el)focusPane(V.s.tabs.find(tab=>tab.key===el.dataset.pane))
})
function render(){
let s=V.s;V.initRevisions?.();V.vt?.init();if(V.vt?.align?.(active())===false)return;views.forEach(el=>el._dispose?.());views=[]
if(!s.tabs.find(t=>t.key===s.split)||s.split===s.active){s.split=null;delete s.activeLeft;restorePanels()}
else if(!beforeSplit&&(innerWidth<1500||/History:/.test(s.split)||/History:/.test(s.active))){beforeSplit=[side,agent];side=agent=false}
const t=active(), both=s.tabs.find(tab=>tab.key===s.split)
const panes=s.activeLeft?[t,both]:[both,t]
const nav=`<header class="ve-nav">${button('projects',`${logo}<span class="ve-word">Vibe <em>Engineering</em></span>`,'','ve-logo','title="项目中心"')}${button('projects','<span class="ve-optional">项目中心</span>','layout-grid','ve-hide-sm','title="项目中心"')}`
if(projects){center(nav);V.jobsShown=false;V.jobRender?.();V.session.status();return}
const left=side&&!both&&!['cad','cae','cadHistory','caeHistory','evidence','stepMesh','statics','staticResult'].includes(t.k)||side&&s.showToolsSide
root.innerHTML=nav+button('side','','panel-left','','title="切换工程目录"')+`<div class="ve-tabs">${s.tabs.map(a=>`<div data-key="${esc(a.key)}" class="ve-tab ${a.key===s.active?'ve-on':''}" draggable="${a.k!=='flow'}">${button('tab:'+a.key,`<span>${esc(label(a))}</span>`,types[a.k][1],'',`title="${esc(label(a))}"`)}${a.k==='flow'?'':button('remove:'+a.key,'','x','ve-close','title="关闭工作页"')}</div>`).join('')}</div>`+(node(t.id)?.standalone?button('join:'+t.id,'加入 Flow','link','btn'):'' )+button('plus','','plus','','title="新建或打开工作页"')+button('split','',both?'panel-left-close':'columns-2','','title="左右分屏"')+(V.session.hasKit?`<a href="02-开发文档.html" target="_blank" rel="noopener" class="ve-optional" title="开发文档">${ico('book-open')}</a>`:button('help','','book-open','ve-optional','title="使用说明"'))+button('agent','<span class="ve-hide-sm">Agent</span>','sparkles',agent&&(t.k!=='plugins'||s.pluginsAgent)?'ve-on':'','title="工程助手"')+button('help','','circle-help','','title="使用说明"')+`</header><main class="ve-middle">${left?'<aside id="veside" class="ve-side"></aside>':''}<div class="ve-panes">${panes.filter(Boolean).map(x=>`<div class="ve-pane">${both?`<div class="ve-line ve-pane-label ${x===t?'on':''}"><b class="ve-ellipsis">${esc(label(x))}</b><div class="ve-fill"></div>${button('tab:'+x.key,'激活','mouse-pointer-2')}${button('unsplit:'+x.key,'','maximize-2','','title="单页显示"')}</div>`:''}<section class="ve-view" data-pane="${esc(x.key)}"></section></div>`).join('')}</div>${agent&&(t.k!=='plugins'||s.pluginsAgent)?'<aside class="ve-agent" id="veagent"></aside>':''}</main><footer class="ve-foot">${button('jobs','本机作业','list-checks')}<span id="vejobstatus"></span><div class="ve-fill"></div><span class="ve-optional"><span id="save-state" aria-live="polite"></span> · 个人开源版</span>${button('help','离线演示','info')}${button('prefs','','settings-2','','title="运行偏好"')}</footer>`
root.querySelectorAll('.ve-view').forEach(el=>{
let a=s.tabs.find(tab=>tab.key===el.dataset.pane);views.push(el)
if(both){
 el.addEventListener('pointerdown',()=>focusPane(a),true)
 el.addEventListener('focusin',()=>focusPane(a),true)
}
let mount=a.k==='compare'?V.comparePage:V[a.k];if(mount&&!V.vt?.mount?.(el,a,mount))mount(el,a.id)
V.vt.restoreView(el,a)
})
sidebar()
root.querySelector('.ve-tab.ve-on')?.scrollIntoView({block:'nearest',inline:'nearest'})
renderAgent();V.jobRender?.();save()
}
function center(nav){
const list=db.systems.filter(x=>projectScope==='*'?x[5]===1:projectScope?projectScope===x[1]:true)
root.innerHTML=nav+`<div class="ve-fill"></div>${button('back','返回工作台','arrow-left')}</header><main class="ve-middle"><aside class="ve-side" style="position:relative;display:${small?'none':'flex'}">${[['','所有项目'],['*','收藏'],...db.catalog].map(([id,name])=>button('scope:'+id,`<span class="ve-ellipsis">${esc(name)}</span><span class="ve-fill"></span>${db.systems.filter(x=>!id||x[1]===id||(id==='*'&&x[5]===1)).length}`,id==='*'?'star':id?'folder':'layout-grid',id===projectScope?'ve-on':'')).join('')}<div class="ve-fill"></div>${button('newproj','新建项目','plus','btn')}</aside><section class="ve-scroll ve-fill"><div class="ve-page"><div class="ve-row"><h1>${esc(db.catalog.find(c=>c[0]===projectScope)?.[1]||(projectScope?'收藏':'所有项目'))}</h1><span id="save-state" class="ve-sub" hidden aria-live="polite"></span><span id="pcount" class="ve-sub">${list.length} 个系统</span><div class="ve-fill"></div><input id="pquery" placeholder="搜索项目、系统或编号">${button('newsys','添加系统','plus','primary')}${small?button('newproj','新建项目','folder-plus'):''}</div><div class="ve-pcards">${list.map(([id,c,name,code,im,star])=>`<article class="ve-pcard"><button data-ve="sys:${esc(id)}"><span class="ve-code">${esc(code)}</span><img src="${img(im)}" alt=""><div style="padding:13px"><strong>${esc(name)}</strong> ${db.index===id?'<span class="ve-tag">当前系统</span>':''}<p class="ve-sub">${ico('folder',14)} ${esc(db.catalog.find(k=>k[0]===c)?.[1])}</p><div class="ve-sep"></div><div class="ve-row ve-sub">${db.states[id]?.nodes.filter(n=>n.type==='part').length??(window.VE_PARTS[id]?.reduce((n,g)=>n+g[3].length,0)||0)} 个示例零件 · ${db.states[id]?.nodes.filter(n=>n.type==='analysis'&&!n.counterpart).length??({ice:8,edu:1,bat:1,pm:1}[id]||0)} 项分析 <div class="ve-fill"></div>打开 →</div></div></button>${button('star:'+id,'','star','ve-pstar',`style="color:${star===1?'#ce7b08':'#8b9db5'}" title="收藏或取消"`)} </article>`).join('')}</div>${list.length?'':'<p>此处暂无系统，可添加系统或返回所有项目。</p>'}</div></section></main>`
$('pquery').oninput=e=>{let c=0;root.querySelectorAll('.ve-pcard').forEach(n=>{n.hidden=!n.innerText.toLowerCase().includes(e.target.value.toLowerCase());if(!n.hidden)c++});$('pcount').textContent=c+' 个系统'}
save()
}
function newProject(sub){
modal(sub?'添加系统':'新建项目',`${sub?`<select id="vowner">${db.catalog.map(([id,n])=>`<option value="${esc(id)}" ${projectScope===id?'selected':''}>${esc(n)}</option>`).join('')}</select>`:''}<label class="ve-field">名称<input id="vname" maxlength="34"></label><label class="ve-field">编号<input maxlength="16" id="vcode" value="${uid(sub?'SYS':'PRJ').slice(-6)}"></label><div id="verr" class="ve-red"></div><div class="ve-act"><button class="primary" id="vcreate">创建${sub?'并打开':''}</button></div>`,()=>{
$('vcreate').onclick=()=>{let n=$('vname').value.trim(),c=$('vcode').value.trim();if(!n||!/^[\w-]+$/.test(c)||(sub?db.systems:db.catalog).some(x=>x[sub?3:0].toLowerCase()===c.toLowerCase())){$('verr').textContent='请填写名称并使用唯一的字母数字编号';return}
if(sub){let id=uid('sys');db.systems.push([id,$('vowner').value,n,c,'gear',-1]);useSystem(id)}else{db.catalog.push([c,n]);projectScope=c;close();render()}}
})
}
function useSystem(id){close();V.deauthorize?.();db.index=id;V.s=db.states[id]??=seed(db.systems.find(a=>a[0]===id));V.hydrate(V.s,id);if(db.config)V.s.jobsConfig=db.config;projects=false;V.jobsShown=false;cat=0;render()}
function finder(split=false){
let arr=split?V.s.tabs.filter(t=>t.key!==V.s.active).map(t=>[t.key,label(t)]):V.s.nodes.map(n=>[n.id,n.name+' '+n.rev])
modal(split?'选择左侧工作页':'工程对象搜索',`<input id="vsearch" style="width:100%" placeholder="输入名称或编号"><div id="vlist">${arr.map(([id,n])=>button((split?'left:':'goto:')+id,esc(n),'arrow-up-right','ve-q')).join('')}</div>${!arr.length?'<p>请先打开另一个工作页。</p>'+button('plus','新建工作页','plus','btn'):''}`,()=>{$('vsearch').oninput=e=>{$('vlist').querySelectorAll('button').forEach(b=>b.hidden=!(b.innerText+b.dataset.ve).toLowerCase().includes(e.target.value.toLowerCase()))}})
}
let lastPick='',pickTime=0,beforeSplit
function restorePanels(){if(beforeSplit){[side,agent]=beforeSplit;beforeSplit=null}}
function cmd(action){
const [k,...tail]=action.split(':'),id=tail.join(':'),s=V.s
if(k==='close'){close();return}
if(k==='side'){if(['cae','cad','cadHistory','caeHistory','evidence','stepMesh','statics','staticResult'].includes(active().k)||s.split){s.showToolsSide=!s.showToolsSide;side=true}else side=!side;if(side&&small)agent=false}
else if(k==='agent'){if(active().k==='plugins'){agent=s.pluginsAgent=!s.pluginsAgent}else agent=!agent;if(small&&agent)side=false}
else if(k==='projects'){projects=true;projectScope=''}
else if(k==='back')projects=false
else if(k==='sys')return useSystem(id)
else if(k==='scope')projectScope=id
else if(k==='star'){const x=db.systems.find(x=>x[0]===id);x[5]=x[5]===1?0:1}
else if(k==='newproj'||k==='newsys')return newProject(k==='newsys')
else if(k==='pick'){if(small||lastPick===id&&Date.now()-pickTime<485){lastPick='';return selectTarget(id)}lastPick=id;pickTime=Date.now();select(id);if(active().k==='flow')V.locate?.(id);if(['doc','req'].includes(node(id)?.type))selectTarget(id);return}
else if(k==='tab'){const a=s.tabs.find(t=>t.key===id);if(a)return activate(a)}
else if(k==='remove')return closeTab(id)
else if(k==='split'){if(s.split){s.split=null;restorePanels()}else return finder(true)}
else if(k==='left'){if(id===s.active||!s.tabs.some(t=>t.key===id))return;s.split=id;s.activeLeft=false;close();V.deauthorize?.()}
else if(k==='unsplit'){const tab=s.tabs.find(t=>t.key===id);if(!tab)return;focusTab(tab);s.split=null;restorePanels()}
else if(k==='goto')return selectTarget(id)
else if(k==='find')return finder()
else if(types[k])return open(k,id)
else if(k==='new')return V.newAnalysis()
else if(k==='add')return V.addNode()
else if(k==='reset'){close();V.jobsShown=false;projects=false;reset();side=agent=!small;cat=0;save()}
else if(V.actions[k])return V.actions[k](id)
else return
render()
}
function click(e){let b=e.target.closest('[data-ve]');if(b&&!b.disabled)cmd(b.dataset.ve)}
root.addEventListener('click',click);dlg.addEventListener('click',click);$('jlayer').addEventListener('click',click)
root.addEventListener('dblclick',e=>{const b=e.target.closest('[data-ve^="pick:"]');if(b)selectTarget(b.dataset.ve.slice(5))})
matchMedia('(max-width:940px)').addEventListener('change',e=>{small=e.matches;side=agent=!small;render()})
let drag
root.addEventListener('dragstart',e=>{const a=e.target.closest('.ve-tab[data-key]');drag=a?.dataset.key})
root.addEventListener('dragover',e=>{if(drag&&e.target.closest('.ve-tab'))e.preventDefault()})
root.addEventListener('drop',e=>{let key=e.target.closest('.ve-tab')?.dataset.key;if(!drag||!key||key==='flow:'||drag===key)return;let a=V.s.tabs;const t=a.find(x=>x.key===drag);if(!t||t.k==='flow')return;a.splice(a.indexOf(t),1);a.splice(a.findIndex(x=>x.key===key),0,t);drag='';render()})
window.addEventListener('keydown',e=>{if(dlg.open)return;if(e.key==='Escape'&&V.jobsShown){V.jobs();return}if(e.ctrlKey&&(e.key==='k'||e.key==='s')){e.preventDefault();if(e.key==='s'){if(active()?.vtLook||['cadHistory','caeHistory','archive'].includes(active()?.k))return toast('当前为历史只读');if(active()?.k==='cad'&&V.persistCAD)return V.persistCAD(active().id);if(['evidence','staticResult'].includes(active()?.k))return toast('实机归档只读');V.session.flush().then(ok=>{if(ok)toast('已保存工作草稿')})}else finder()}})
function actionsList(title,items){modal(title,items.map(([key,n,ic,tip])=>button(key,`<div><strong>${esc(n)}</strong><small>${esc(tip)}</small></div>`,ic,'ve-choice','style="width:100%;margin-bottom:7px"')).join(''))}
Object.assign(V,{node,select,selectTarget,active,sidebar,button,modal,close,toast,save,render,open,actionsList,start,cmd,all:()=>db.states,db:()=>db,views:()=>views,actions:{},typeIcon,sys:()=>db.index,refreshAgent:()=>{agent=true;render()}})
})();
