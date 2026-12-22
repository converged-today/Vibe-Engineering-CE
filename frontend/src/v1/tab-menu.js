// 第 02 章。仅保存当前页面会话内按系统分开的导航记录，不进入工程、备份或作业队列。
(function(){
'use strict'
const V=window.VE,closed=new WeakMap(),E=V.esc
let host,observer
const recents=()=>closed.get(V.s)||[]
const identity=t=>JSON.stringify([t.k,t.id,t.vtPin,t.vtLook?.kind,t.vtLook?.part,t.vtLook?.snap,t.vtLook?.run])
function remember(removed){
 const state=V.s,items=recents()
 for(const t of removed){
  const {k,id,key,vtPin,vtLook}=t
  const tab={k,id,key}
  if(vtPin)tab.vtPin=vtPin
  if(vtLook){
   const {kind,part,snap,run}=vtLook
   tab.vtLook={kind,part,snap,run}
  }
  const prior=items.findIndex(x=>identity(x.tab)===identity(tab))
  if(prior>=0)items.splice(prior,1)
  items.unshift({tab,title:host.label(t),slot:state.tabs.indexOf(t)})
 }
 closed.set(state,items.slice(0,20))
}

function reopen(item){
 const items=recents(),s=V.s
 if(!items.includes(item))return
 const {id,k,vtPin,vtLook:look}=item.tab,n=V.node(id)
 let tab=item.tab
 const missing=()=>V.toast('原工作页不可用 · '+item.title)
 if(look){
  // 就地只读回看可能共用可写页的 key。再次打开时不能覆盖已重开的编辑页。
  if(look.kind==='cae'){
   const run=V.historyRecord(look.run)
   if(!run||look.snap&&look.snap!==(run.vtSnap||run.input?.vtSnap))return missing()
  }else if(look.kind!=='cad'||!V.vt.snapshot(look.part,look.snap))return missing()
  if(!V.vt.part(look.part)||!n||s.tabs.some(t=>t.key===tab.key&&identity(t)!==identity(tab))){
   const kind=look.kind+'History',target=look.kind==='cad'?look.part+'@!'+look.snap:look.run
   tab={k:kind,id:target,key:kind+':'+target}
  }
 }else{
  if(['cad','cae','req','docs','compare','stepMesh','statics'].includes(k)&&id&&!n)return missing()
  if(vtPin&&!V.vt.entry(V.vt.owner(n),vtPin))return missing()
  if(k==='evidence'&&!V.session.hasArchive)return missing()
  if(['statics','staticResult'].includes(k)&&!V.session.hasMechanicsV3)return missing()
  if(['stepMesh','statics'].includes(k)&&!n?.stepMesh)return missing()
 }
 let existing=s.tabs.find(t=>identity(t)===identity(tab))
 if(!existing&&!vtPin&&!look)existing=V.vt.matchingPin(k,id)
 if(!existing&&s.tabs.some(t=>t.key===tab.key))return V.toast('此页正显示其他历史记录，请先返回工作区')
 if(!existing)s.tabs.splice(Math.min(s.tabs.length,Math.max(1,item.slot)),0,tab)
 items.splice(items.indexOf(item),1)
 host.activate(existing||tab)
}

function list(recent){
 if(!host)return
 const state=V.s,items=recent?recents().slice():state.tabs.map(tab=>({tab,title:host.label(tab)}))
 const rows=items.map(({tab,title},i)=>
  '<div class="ve-tab-row" data-row="'+i+'"><button data-open class="ve-q">'+
  V.ico(recent?'history':tab.key===state.active?'check':'arrow-up-right')+'<span>'+E(title)+'</span></button>'+
  (recent?'':'<button data-manage aria-label="管理 '+E(title)+'">'+V.ico('ellipsis')+'</button>')+'</div>').join('')
 V.modal(recent?'最近关闭':'所有工作页',
  '<div class="ve-tab-list"><input type="search" placeholder="查找工作页" aria-label="查找工作页">'+rows+
  '<p class="ve-sub" data-empty hidden></p></div>',body=>{
   const search=body.querySelector('input'),empty=body.querySelector('[data-empty]')
   const rows=[...body.querySelectorAll('[data-row]')]
   function filter(){
    const term=search.value.trim().toLowerCase()
    rows.forEach((row,i)=>row.hidden=!items[i].title.toLowerCase().includes(term))
    empty.hidden=rows.some(row=>!row.hidden)
    empty.textContent=items.length?'没有匹配的工作页':'本系统暂无最近关闭的工作页'
   }
   search.oninput=filter
   search.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)rows.find(r=>!r.hidden)?.querySelector('[data-open]').click()}
   filter();search.focus()
   body.onclick=e=>{
    const row=e.target.closest('[data-row]'),button=e.target.closest('button')
    if(!row||!button||!host||!body.isConnected||state!==V.s)return
    const item=items[+row.dataset.row]
    if(recent)return reopen(item)
    if(!state.tabs.includes(item.tab))return
    if(button.hasAttribute('data-manage'))menu(item.tab)
    else host.activate(item.tab)
   }
  })
}

function menu(tab){
 const state=V.s,index=state.tabs.indexOf(tab)
 if(!host||index<0)return
 const groups={
  page:tab.k==='flow'?[]:[tab],
  others:state.tabs.filter(t=>t!==tab&&t.k!=='flow'),
  right:state.tabs.slice(index+1).filter(t=>t.k!=='flow')
 }
 const action=(key,name,icon='x')=>'<button data-tab-action="'+key+'" class="ve-q" '+
  (groups[key]?.length===0?'disabled':'')+'>'+V.ico(icon)+name+'</button>'
 V.modal('管理工作页','<div class="ve-tab-options"><b>'+E(host.label(tab))+'</b>'+
  action('page','关闭工作页')+action('others','关闭其他页')+action('right','关闭右侧页')+
  action('recent','最近关闭','history')+action('all','所有工作页','list-checks')+'</div>',body=>{
   body.onclick=e=>{
    const key=e.target.closest('[data-tab-action]')?.dataset.tabAction
    if(!key||!body.isConnected||!host||V.s!==state||!state.tabs.includes(tab))return
    if(key==='recent'||key==='all')return list(key==='recent')
    V.close()
    host.closeTabs(groups[key])
   }
  },360)
}
function dispose(){
 observer?.disconnect()
 observer=host=null
}
function mount(root,api){
 host=api
 const strip=root.querySelector('.ve-tabs')
 const trigger=document.createElement('button')
 trigger.title='所有工作页'
 trigger.setAttribute('aria-label',trigger.title)
 trigger.setAttribute('data-ve','openTabs')
 trigger.hidden=true
 trigger.innerHTML=V.ico('chevron-down')
 strip.after(trigger)
 function update(){
  if(!strip.isConnected)return
  const end=strip.lastElementChild.getBoundingClientRect().right-strip.getBoundingClientRect().left+strip.scrollLeft
  const gap=parseFloat(getComputedStyle(strip.parentElement).columnGap)||0
  trigger.hidden=end<=strip.clientWidth+(trigger.hidden?0:trigger.offsetWidth+gap)+1
 }
 update()
 observer=new ResizeObserver(update)
 observer.observe(strip)
 for(const el of strip.children)observer.observe(el)
 function contextual(e){
  const el=e.target.closest('.ve-tab')
  if(!el)return
  e.preventDefault()
  menu(V.s.tabs.find(t=>t.key===el.dataset.key))
 }
 strip.oncontextmenu=contextual
 strip.onkeydown=e=>{if(e.key==='ContextMenu'||e.shiftKey&&e.key==='F10')contextual(e)}
}
function choices(){
 return [['openTabs','所有工作页','list-checks','切换页面、关闭其他页或右侧页'],
  ['closedTabs','最近关闭','history','本次会话 · 当前系统 '+recents().length+' 页']]
}
V.tabMenu={mount,dispose,remember,choices}
V.actions.openTabs=()=>list(false)
V.actions.closedTabs=()=>list(true)
})()
