(function(){
'use strict';
const $=id=>document.getElementById(id), root=$("shell"),dlg=$("vedlg"), assets=window.VE_ASSETS
const esc=t=>(''+(t??'')).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const aliases={'fold-vertical':'chevrons-down-up','unfold-vertical':'chevrons-up-down','circle-help':'circle-question-mark','history':'rotate-ccw-clock','rotate-ccw':'rotate-ccw','list-checks':'list-checks'}
const ico=(k,w=16)=>`<svg class="ve-ico" width="${+w||16}" height="${+w||16}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${window.VE_ICONS[k]||window.VE_ICONS[aliases[k]]||window.VE_ICONS.box}</svg>`
const uid=(p='v')=>p+Date.now().toString(36)+Math.random().toString(36).slice(2,6), img=k=>assets[k]||assets.block||
 'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60"><text x="60" y="35" font-size="14" fill="#627292" text-anchor="middle">示例图未提供</text></svg>')
const V=window.VE={ico,esc,uid,img}
const logo=`<svg viewBox="0 0 32 30"><path d="M1 4h7l9 16 8-16h6L17 29z" fill="#315df6"/><path d="M11 4h11l-5.4 11z" fill="#789aff"/></svg>`
let timer,small=innerWidth<941,side=!small,agent=!small,cat=0,projects=false,db,projectScope='',q='',views=[]
const date=()=>new Date().toLocaleString("zh-CN",{hour12:false});V.date=date
const node=id=>V.s.nodes.find(n=>n.id===id), typeIcon={assembly:'boxes',part:'box',analysis:'activity',req:'target',doc:'file-text',plugin:'puzzle'}, types={statics:['静力分析','activity'],staticResult:['静力结果','chart-line'],stepMesh:['网格','boxes'],cadHistory:['历史设计','lock-keyhole'],caeHistory:['历史分析','lock-keyhole'],archive:['只读','lock-keyhole'],flow:['VibeFlow','workflow'],cad:['CAD','box'],cae:['CAE','activity'],docs:['工程资料','file-text'],req:['工程需求','target'],plugins:['插件','puzzle'],versions:['版本历史','history'],compare:['版本对比','columns-2'],storage:['本地存储','hard-drive'],evidence:['前端盖 · 实机记录','file-search']}
const button=(act,name,icon='',cl='',at='')=>`<button data-ve="${esc(act)}" class="${cl}" ${at}>${icon?ico(icon):''}${name}</button>`
function toast(m){clearTimeout(timer);let t=$('toast');t.textContent=m;if(dlg.open)dlg.appendChild(t);else document.body.appendChild(t);timer=setTimeout(()=>t.textContent='',4000)}
function close(){dlg.classList.remove('vt-drawer');if(dlg.contains($('toast')))document.body.appendChild($('toast'));dlg.close();dlg.innerHTML=''}
function modal(title,html,setup,w=500){close();dlg.style.setProperty('--dw',Math.min(1380,+w||500)+'px');dlg.innerHTML=`<div class="ve-dtitle">${esc(title)}${button('close','','x')}</div><div class="ve-dbody">${html}</div>`;dlg.showModal();dlg.scrollTop=0;if(typeof setup==='function')setup(dlg.querySelector('.ve-dbody'))}
dlg.addEventListener('cancel',e=>{e.preventDefault();close()})
function save(){return V.session.queue(db)}
function resetExamples(){
 const ids=V.projectCatalog.reset(db,st=>V.disposeEditors?.(st))
 if(!ids.length)return toast('当前工作区没有可重置的内置示例')
 if(ids.includes(db.index)){
  V.deauthorize?.()
  V.s=db.states[db.index]
  if(db.config)V.s.jobsConfig=db.config
 }
}
function start(state){
 db=state===null?V.projectCatalog.create():state
 V.projectCatalog.identify(db)
 V.s=db.states[db.index]
for(const [id,st] of Object.entries(db.states)){
 const flow=st.tabs.find(t=>t.k==='flow'&&t.key==='flow:')||{k:'flow',id:'',key:'flow:'}
 st.tabs=[flow,...st.tabs.filter(t=>t.k!=='flow')]
 if(!V.session.hasArchive){
  st.tabs=st.tabs.filter(tab=>tab.k!=='evidence')
 }
 if(!st.tabs.some(tab=>tab.key===st.active))st.active='flow:'
 V.hydrate(st,V.isExample(id)?id:null)
}
route()
window.addEventListener('hashchange',route)
V.clock?.()
}
async function route(){
 const [page,ref]=location.hash.slice(1).split('/')
 projects=page==='projects'
 close();V.jobsShown=false;V.deauthorize?.()
 if(page&&!projects)V.s.split=null
 if(page==='table'||page==='flow'){
  const mode=page==='table'?'table':'graph'
  if(V.s.graph)V.s.graph.m=mode
  open('flow')
  if(V.s.graph&&V.s.graph.m!==mode){V.s.graph.m=mode;render()}
  return
 }
 if(page==='cap'){
  if(!node('capModal')&&V.isExample()&&V.isExample('edu')&&!await useSystem('edu'))return
  if(!node('capModal')){open('flow');return toast('当前系统没有前端盖安装模态分析')}
  V.s.activeCase.capModal='capModalC1';V.s.split=null;return open('cae','capModal')
 }
 if(['cad','cae','trials','vtcompare'].includes(page)){
  const kinds=page==='cae'?['analysis']:page==='cad'?['part','assembly']:['part']
  const match=n=>kinds.includes(n?.type)
  const preferred=node(page==='cae'?'modal':'block')
  const target=ref?node(ref):preferred||V.s.nodes.find(n=>n.id===V.s.selected&&n.type===kinds[0])||
   V.s.nodes.find(n=>n.type===kinds[0])||(page==='cad'&&node('engine')?.rev?node('engine'):null)
  if(!match(target)){
   open('flow')
   if(!ref&&page==='cae')return V.newAnalysis()
   return toast('当前系统没有对应对象，请先新建节点或导入模型')
  }
  if(page==='cad'||page==='cae')return open(page,target.id)
  V.vt.clearInspection();open('flow')
  return page==='trials'?V.vt.pick(target.id):V.vt.compare(target.id)
 }
 if(Object.hasOwn(types,page))return open(page,ref||'')
 render()
 if(page==='new')V.newAnalysis(node('block')?.id)
 if(page==='jobs')V.jobs()
 if(page==='impact')V.impact()
}
function label(t){
if(t.k==='statics')return '静力分析 · '+(node(t.id)?.name||'STEP')
if(t.k==='staticResult')return '只读 · 静力结果 · '+t.id.split('~').at(-1).slice(0,12)
if(t.k==='stepMesh')return '网格 · '+(node(t.id)?.name||'STEP')
const vtitle=V.vt?.pageLabel?.(t)
if(vtitle){
 if(t.vtLook)return vtitle
 const id=V.vt.owner(node(t.id))
 return vtitle+(V.vt.current(id,t.vtPin||V.vt.part(id)?.view)?.dirty?' · 草稿':'')
}
if(['req','docs'].includes(t.k)&&node(t.id))return [node(t.id).name,node(t.id).rev].filter(Boolean).join(' · ')
if(['cadHistory','caeHistory'].includes(t.k))return V.historyLabel(t);if(t.k==='archive')return '只读 · '+(t.id.startsWith('cad-')?'气缸体 '+t.id.slice(4):t.id);const n=node(t.id);return ['cad','cae'].includes(t.k)?types[t.k][0]+' · '+(n?.name||'独立工作页')+(n?.rev?' '+n.rev:''):t.k==='docs'&&n?n.name:t.k==='compare'&&n?'运行对比 · '+n.name:types[t.k][0]}
function active(){return V.s.tabs.find(t=>t.key===V.s.active)||V.s.tabs[0]}
function renderAgent(){
 const tab=active(),pane=$('veagent')
 if(pane&&(tab.vtLook||['cadHistory','caeHistory','archive'].includes(tab.k))){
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
if((k==='statics'||k==='staticResult')&&!V.session.hasMechanicsV3)return V.actions.setup?V.actions.setup():toast('当前工作区缺少静力计算服务。')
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
function closeTabs(requested){
 const s=V.s,original=[...s.tabs],keys=original.map(t=>t.key),scope=systemEpoch
 const removed=original.filter(t=>t.k!=='flow'&&requested.includes(t))
 if(!removed.length)return
 const remaining=original.filter(t=>!removed.includes(t))
 const source=s.active,other=s.split,discard=[]
 // 逐页沿用 CAD 保存与 CAE 草稿确认。完成全部检查前不移除标签或切换焦点。
 function check(i){
  if(s!==V.s||projects||scope!==systemEpoch||s.active!==source||s.split!==other||original.length!==s.tabs.length||
     original.some((t,j)=>s.tabs[j]!==t||t.key!==keys[j]))return
  const tab=removed[i]
  if(tab)return V.vt.beforeClose(tab,views.find(el=>el.dataset.pane===tab.key),onDiscard=>{
   if(onDiscard)discard.push(onDiscard)
   check(i+1)
  })
  for(const drop of discard)drop()
  V.tabMenu?.remember(removed)
  if(removed.includes(active())){
   const left=original.slice(0,keys.indexOf(source)).reverse().find(t=>remaining.includes(t))
   focusTab(remaining.find(t=>t.key===other)||left||remaining[0])
   s.split=null
  }else if(!remaining.some(t=>t.key===other))s.split=null
  s.tabs=remaining
  render()
 }
 return check(0)
}
function select(id,positionKey=''){
 if(!node(id))return
 const g=V.s.graph
 if(g&&positionKey){
  g.positionKey=positionKey
  V.deauthorize?.()
 }else if(g)delete g.positionKey
 V.s.selected=id;sidebar(true);renderAgent();save()
}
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
V.tabMenu?.dispose()
if(projects){center(nav);V.jobsShown=false;V.jobRender?.();V.session.status();return}
const left=side&&!both&&!['cad','cae','cadHistory','caeHistory','evidence','stepMesh','statics','staticResult'].includes(t.k)||side&&s.showToolsSide
root.innerHTML=nav+button('side','','panel-left','','title="切换工程目录"')+`<div class="ve-tabs">${s.tabs.map(a=>`<div data-key="${esc(a.key)}" class="ve-tab ${a.key===s.active?'ve-on':''}" draggable="${a.k!=='flow'}">${button('tab:'+a.key,`<span>${esc(label(a))}</span>`,types[a.k][1],'',`title="${esc(label(a))}"`)}${a.k==='flow'?'':button('remove:'+a.key,'','x','ve-close','title="关闭工作页"')}</div>`).join('')}</div>`+(node(t.id)?.standalone?button('join:'+t.id,'加入 Flow','link','btn'):'' )+button('plus','','plus','','title="新建或打开工作页"')+button('split','',both?'panel-left-close':'columns-2','','title="左右分屏"')+(V.session.hasKit?`<a href="02-开发文档.html" target="_blank" rel="noopener" class="ve-optional" title="开发文档">${ico('book-open')}</a>`:button('help','','book-open','ve-optional','title="使用说明"'))+button('agent','<span class="ve-hide-sm">Agent</span>','sparkles',agent&&(t.k!=='plugins'||s.pluginsAgent)?'ve-on':'','title="工程助手"')+button('help','','circle-help','','title="使用说明"')+`</header><main class="ve-middle">${left?'<aside id="veside" class="ve-side"></aside>':''}<div class="ve-panes">${panes.filter(Boolean).map(x=>`<div class="ve-pane">${both?`<div class="ve-line ve-pane-label ${x===t?'on':''}"><b class="ve-ellipsis">${esc(label(x))}</b><div class="ve-fill"></div>${button('tab:'+x.key,'激活','mouse-pointer-2')}${button('unsplit:'+x.key,'','maximize-2','','title="单页显示"')}</div>`:''}<section class="ve-view" data-pane="${esc(x.key)}"></section></div>`).join('')}</div>${agent&&(t.k!=='plugins'||s.pluginsAgent)?'<aside class="ve-agent" id="veagent"></aside>':''}</main><footer class="ve-foot">${button('jobs','本机作业','list-checks')}<span id="vejobstatus"></span><div class="ve-fill"></div><span class="ve-optional"><span id="save-state" aria-live="polite"></span> · 个人开源版</span>${button('help',V.isExample()?'离线演示':'使用说明','info')}${V.isExample()&&!V.session.desktop?button('prefs','','settings-2','','title="运行偏好"'):button('setup','<span class="ve-optional">本机配置</span>','settings-2','','title="本机配置"')}</footer>`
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
V.tabMenu?.mount(root,{activate,closeTabs,label})
root.querySelector('.ve-tab.ve-on')?.scrollIntoView({block:'nearest',inline:'nearest'})
renderAgent();V.jobRender?.();save()
}
function projectName(id,name){
 return db.catalog.some(row=>row[0]!==id&&row[1]===name)?name+' · '+id:name
}
function systemCard([id,project,name,code,im,star,origin]){
 const nodes=db.states[id]?.nodes,example=origin==='builtin'
 const parts=nodes?.filter(n=>n.type==='part').length??(example?window.VE_PARTS[id]?.reduce((n,g)=>n+g[3].length,0):0)
 const analyses=nodes?.filter(n=>n.type==='analysis'&&!n.counterpart).length??(example?{ice:8,edu:1,bat:1,pm:1}[id]:0)
 const preview=example?`<img src="${img(im)}" alt="">`:`<span class="ve-project-cover">${ico('boxes',52)}</span>`
 return `<article class="ve-pcard" data-project="${esc(project)}" data-origin="${esc(origin)}"><button data-ve="sys:${esc(id)}"${example?' title="内置示例" aria-description="内置示例"':''}><span class="ve-code">${esc(code)}</span>${preview}
 <div style="padding:13px"><strong>${esc(name)}</strong> ${db.index===id?'<span class="ve-tag">当前系统</span>':''}
 <p class="ve-sub">${ico('folder',14)} ${esc(projectName(project,db.catalog.find(k=>k[0]===project)?.[1]))}${example?'':origin==='restored'?' · 恢复副本':' · 自建系统'}</p>
 <div class="ve-sep"></div><div class="ve-row ve-sub">${parts||0} 个${example?'示例':''}零件 · ${analyses||0} 项分析 <div class="ve-fill"></div>打开 →</div></div>
 </button>${button('star:'+id,'','star','ve-pstar',`style="color:${star===1?'#ce7b08':'#8b9db5'}" title="收藏或取消"`)}</article>`
}
function center(nav){
const list=db.systems.filter(x=>projectScope==='*'?x[5]===1:projectScope?projectScope===x[1]:true)
root.innerHTML=nav+`<div class="ve-fill"></div>${V.session.desktop?button('setup','本机配置','settings-2'):''}${button('back','返回工作台','arrow-left')}</header><main class="ve-middle"><aside class="ve-side" style="position:relative;display:${small?'none':'flex'}">${[['','所有项目'],['*','收藏'],...db.catalog].map(([id,name])=>button('scope:'+id,`<span class="ve-ellipsis">${esc(id&&id!=='*'?projectName(id,name):name)}</span><span class="ve-fill"></span>${db.systems.filter(x=>!id||x[1]===id||(id==='*'&&x[5]===1)).length}`,id==='*'?'star':id?'folder':'layout-grid',id===projectScope?'ve-on':'')).join('')}<div class="ve-fill"></div>${button('newproj','新建项目','plus','btn')}</aside><section class="ve-scroll ve-fill"><div class="ve-page"><div class="ve-row"><h1>${esc(db.catalog.find(c=>c[0]===projectScope)?.[1]||(projectScope?'收藏':'所有项目'))}</h1><span id="save-state" class="ve-sub" hidden aria-live="polite"></span><span id="pcount" class="ve-sub">${list.length} 个系统</span><div class="ve-fill"></div><input id="pquery" placeholder="搜索项目、系统或编号">${button('newsys','添加系统','plus','primary')}${small?button('newproj','新建项目','folder-plus'):''}</div><div class="ve-pcards">${list.map(systemCard).join('')}</div>${list.length?'':'<p>此处暂无系统，可添加系统或返回所有项目。</p>'}</div></section></main>`
$('pquery').oninput=e=>{let c=0;root.querySelectorAll('.ve-pcard').forEach(n=>{n.hidden=!(n.dataset.project+' '+(n.dataset.origin==='builtin'?'内置示例 ':'')+n.textContent).toLowerCase().includes(e.target.value.trim().toLowerCase());if(!n.hidden)c++});$('pcount').textContent=c+' 个系统'}
save()
}
function newProject(sub){
modal(sub?'添加系统':'新建项目',`${sub?`<select id="vowner">${db.catalog.map(([id,n])=>`<option value="${esc(id)}" ${projectScope===id?'selected':''}>${esc(projectName(id,n))}</option>`).join('')}</select>`:''}<label class="ve-field">名称<input id="vname" maxlength="34"></label><label class="ve-field">编号<input maxlength="16" id="vcode" value="${uid(sub?'SYS':'PRJ').slice(-6)}"></label><div id="verr" class="ve-red"></div><div class="ve-act"><button class="primary" id="vcreate">创建${sub?'并打开':''}</button></div>`,()=>{
$('vcreate').onclick=()=>{let n=$('vname').value.trim(),c=$('vcode').value.trim();if(!n||!/^[\w-]+$/.test(c)||(sub?db.systems:db.catalog).some(x=>x[sub?3:0].toLowerCase()===c.toLowerCase())){$('verr').textContent='请填写名称并使用唯一的字母数字编号';return}
if(sub){
 const id=uid('sys'),owner=$('vowner').value
 useSystem(id,()=>db.systems.push([id,owner,n,c,'blank',0,'user']))
}else{db.catalog.push([c,n,'user']);projectScope=c;close();render()}}
})
}
V.isExample=(id=db.index)=>db.systems.some(row=>row[0]===id&&row[6]==='builtin')
let systemEpoch=0
V.switchSystem=useSystem
async function useSystem(id,create){
 if(V.switchingSystem)return false
 // 原生编辑器只允许所属系统回读。必须在更换 V.s 和创建新目录项前完成。
 if(window.__VE_TAURI__ && V.s && db.index!==id){
  if(document.body.inert)return false
  const current=V.s,session=V.session,workspace=session.workspace
  const editors=current.nodes.filter(n=>V.hasCAD?.(n.id))
  if(editors.length){
   const active=()=>V.s===current&&V.session===session&&session.workspace===workspace
   V.switchingSystem=true
   document.body.inert=true
   try{
    for(const node of editors){
     if(!active()||await V.flushCAD(node.id)!==true)throw Error()
    }
    if(!active()||!await session.flush()||!active())throw Error()
   }catch{
    toast('原生草稿尚未保存，已暂停切换。请回到 CAD 工作页检查或导出。')
    return false
   }finally{
    document.body.inert=false
    V.switchingSystem=false
   }
  }
 }
 create?.()
 const row=db.systems.find(a=>a[0]===id)
 if(!row)return toast('当前工作区没有该系统')
 close();V.deauthorize?.();systemEpoch++;db.index=id
 V.s=db.states[id]??=V.projectCatalog.seed(row)
 V.hydrate(V.s,V.isExample()?id:null)
 if(db.config)V.s.jobsConfig=db.config
 projects=false;V.jobsShown=false;cat=0
 if(location.hash)history.replaceState(null,'',location.pathname+location.search)
 render()
 return true
}
function finder(split=false){
let arr=split?V.s.tabs.filter(t=>t.key!==V.s.active).map(t=>[t.key,label(t)]):V.s.nodes.map(n=>[n.id,n.name+' '+n.rev])
modal(split?'选择左侧工作页':'工程对象搜索',`<input id="vsearch" style="width:100%" placeholder="输入名称或编号"><div id="vlist">${arr.map(([id,n])=>button((split?'left:':'goto:')+id,esc(n),'arrow-up-right','ve-q')).join('')}</div>${!arr.length?'<p>请先打开另一个工作页。</p>'+button('plus','新建工作页','plus','btn'):''}`,()=>{
 const field=$('vsearch'),buttons=[...$('vlist').querySelectorAll('button')]
 const labels=buttons.map(b=>(b.textContent+' '+b.dataset.ve.split(':').slice(1).join(':')).toLowerCase())
 field.oninput=()=>{
  const query=field.value.trim().toLowerCase()
  buttons.forEach((b,i)=>{b.hidden=!labels[i].includes(query)})
 }
 // 与 V1 的输入框保持一致，方向键留给文本，Tab 进入首个可见结果。
 field.focus()
})
}
let lastPick='',pickTime=0,beforeSplit
function restorePanels(){
 if(!beforeSplit)return
 if(small)side=agent=false
 else [side,agent]=beforeSplit
 beforeSplit=null
}
function showAgent(open){
 agent=open
 if(active().k==='plugins')V.s.pluginsAgent=open
 if(small&&open)side=false
}
function cmd(action){
const [k,...tail]=action.split(':'),id=tail.join(':'),s=V.s
if(k==='close'){close();return}
if(k==='side'){
 // 窄屏面板互斥。另一个面板展开时，保存的偏好不代表当前仍可见。
 const open=!$('veside')
 if(['cae','cad','cadHistory','caeHistory','evidence','stepMesh','statics','staticResult'].includes(active().k)||s.split){
  s.showToolsSide=open
  side=!small||open
 }else side=open
 if(small&&open)agent=false
}
else if(k==='agent')showAgent(!$('veagent'))
else if(k==='projects'){close();projects=true;projectScope=''}
else if(k==='back')projects=false
else if(k==='sys')return useSystem(id)
else if(k==='scope')projectScope=id
else if(k==='star'){const x=db.systems.find(x=>x[0]===id);x[5]=x[5]===1?0:1}
else if(k==='newproj'||k==='newsys')return newProject(k==='newsys')
else if(k==='pick'){if(small||lastPick===id&&Date.now()-pickTime<485){lastPick='';return selectTarget(id)}lastPick=id;pickTime=Date.now();select(id);if(active().k==='flow')V.locate?.(id);if(['doc','req'].includes(node(id)?.type))selectTarget(id);return}
else if(k==='tab'){const a=s.tabs.find(t=>t.key===id);if(a)return activate(a)}
else if(k==='remove')return closeTabs(s.tabs.filter(t=>t.key===id))
else if(k==='split'){if(s.split){s.split=null;restorePanels()}else return finder(true)}
else if(k==='left'){if(id===s.active||!s.tabs.some(t=>t.key===id))return;s.split=id;s.activeLeft=false;close();V.deauthorize?.()}
else if(k==='unsplit'){const tab=s.tabs.find(t=>t.key===id);if(!tab)return;focusTab(tab);s.split=null;restorePanels()}
else if(k==='goto')return selectTarget(id)
else if(k==='find')return finder()
else if(types[k])return open(k,id)
else if(k==='new')return V.newAnalysis()
else if(k==='add')return V.addNode()
else if(k==='reset'){close();V.jobsShown=false;resetExamples()}
else if(V.actions[k])return V.actions[k](id)
else return
render()
}
function click(e){
 const b=e.target.closest('[data-ve]')
 if(!b||b.disabled)return
 const key=b.dataset.ve
 cmd(key)
 if(e.detail===0&&(key==='side'||key==='agent'))root.querySelector('.ve-nav [data-ve="'+key+'"]')?.focus()
}
root.addEventListener('click',click);dlg.addEventListener('click',click);$('jlayer').addEventListener('click',click)
root.addEventListener('dblclick',e=>{const b=e.target.closest('[data-ve^="pick:"]');if(b)selectTarget(b.dataset.ve.slice(5))})
matchMedia('(max-width:940px)').addEventListener('change',e=>{
 const target=document.activeElement?.closest('.ve-tab [data-ve]')?.dataset.ve
 small=e.matches;side=agent=!small;render()
 if(target&&!dlg.open){
  const current=[...root.querySelectorAll('.ve-tab [data-ve]')].find(b=>b.dataset.ve===target)
  current?.focus()
 }
})
let drag
root.addEventListener('dragstart',e=>{
 const key=e.target.closest('.ve-tab[data-key]')?.dataset.key
 const tab=V.s.tabs.find(t=>t.k!=='flow'&&t.key===key)
 drag=tab?{tab,state:V.s,scope:systemEpoch}:null
})
root.addEventListener('dragend',()=>drag=null)
root.addEventListener('dragover',e=>{if(drag?.state===V.s&&e.target.closest('.ve-tab'))e.preventDefault()})
root.addEventListener('drop',e=>{
 const source=drag
 drag=null
 if(!source||source.state!==V.s||source.scope!==systemEpoch)return
 const key=e.target.closest('.ve-tab')?.dataset.key,tabs=V.s.tabs
 const from=tabs.indexOf(source.tab),to=tabs.findIndex(t=>t.key===key)
 if(from<=0||to<=0||from===to)return
 e.preventDefault()
 tabs.splice(from,1);tabs.splice(to,0,source.tab);render()
})
window.addEventListener('keydown',e=>{
 if(!V.s||e.defaultPrevented||e.isComposing||document.querySelector('dialog[open]'))return
 if(e.key==='Escape'&&V.jobsShown){V.jobs();return}
 const key=e.key.toLowerCase()
 if(projects||!(e.ctrlKey||e.metaKey)||e.altKey||e.shiftKey||!['k','s'].includes(key))return
 if(e.target.isContentEditable||e.target.closest?.('input,textarea,select,[role=textbox]'))return
 e.preventDefault()
 if(e.repeat)return
 if(key==='k')return finder()
 const tab=active()
 if(tab?.vtLook||tab?.readOnly||['cadHistory','caeHistory','archive'].includes(tab?.k))return toast('当前为历史只读')
 if(tab?.k==='cad'&&V.persistCAD)return V.persistCAD(tab.id)
 if(['evidence','staticResult'].includes(tab?.k))return toast('实机归档只读')
 const current=V.s
 V.session.flush().then(ok=>{if(ok&&current===V.s)toast('已保存工作草稿')})
})
function actionsList(title,items){
 if(title==='新建与打开'&&V.tabMenu)items=[...items,...V.tabMenu.choices()]
 modal(title,items.map(([key,n,ic,tip])=>button(key,`<div><strong>${esc(n)}</strong><small>${esc(tip)}</small></div>`,ic,'ve-choice','style="width:100%;margin-bottom:7px"')).join(''))}
Object.assign(V,{node,select,selectTarget,active,sidebar,button,modal,close,toast,save,render,open,actionsList,start,cmd,all:()=>db.states,db:()=>db,views:()=>views,actions:{},typeIcon,sys:()=>db.index,refreshAgent:()=>{showAgent(true);render()}})
})();
