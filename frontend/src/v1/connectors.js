import {hasPreload,savedContact,same,selectionMatches} from './mechanics-state.js'
import {chosen,definitions,draftOf,editNumber,fields,pickLabels,planeKey,setting,targets,unit} from './connector-fields.js'
import './connectors.css'

// V1 原型 cae.js / cae.css 的系统树、字段、选择器和对象操作。
const paths={
  connectors:'M10 14a4 4 0 0 1 0-6l4-4a4 4 0 0 1 6 6l-2 2M14 10a4 4 0 0 1 0 6l-4 4a4 4 0 0 1-6-6l2-2',
  add:'M5 12h14M12 5v14',ok:'M4 12l5 5L20 6',x:'M6 6l12 12M18 6 6 18',down:'M6 9l6 6 6-6',next:'M9 6l6 6-6 6',
  more:'M5 12h.5M12 12h.5M19 12h.5',edit:'M4 16l12-12 4 4-12 12H4zm10-10 4 4',
  face:'M4 8l10-5 7 9-10 8zM4 8l7 12',edge:'M4 18 19 4M2 16h4v4H2zM17 2h4v4h-4z',
  tree:'M3 4h6v5H3zM14 10h7v4h-7zm0 8h7v4h-7zM6 9v11h8m-8-8h8',
}
const icon=(key,n=16)=>`<svg class="s-icon" width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${key==='more'?3.8:1.65}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[key]}"/></svg>`
const warn='请在连接器静力中复核支承和载荷。其他分析不含已启用的连接器。'
const sets=new WeakMap()
const drafts=new WeakMap()
const short=n=>+n.toPrecision(6)

function requestBody(version,connectors) {
  const contact=version[savedContact(version)]
  const pairs=contact?(contact.pairs||[contact]):[]
  return {mesh_id:version.mesh_id,connectors,
    support_ids:[...(version.support?.ids||[]),...(contact?.support_face?[contact.support_face]:[])],
    contact_ids:pairs.flatMap(p=>[p.master_face,p.slave_face])}
}

export function connectorPanel(view,version,mesh) {
  if (!version.topology || !mesh.faces.length) return ''
  return '<section class="st27 vm-faces vm-connectors" data-connectors tabindex="-1" aria-label="连接器"><div class="s-area"></div></section>'
}

export function setupConnectors(view,el,version,mesh,renderer) {
  const root=el.querySelector('[data-connectors]')
  if (!root) return
  const area=root.querySelector('.s-area'),grid=el.querySelector('.vm-grid')
  const pool=document.createElement('div')
  pool.className='st27 vm-faces vm-connector-pool'
  grid.append(pool)
  const {esc:E}=view
  const workspace=view.session.workspace
  const owner=view.s.nodes.find(n=>n.stepMesh?.versions[n.stepMesh.selected]===version)
  const current=()=>root.isConnected && view.stepActive() && view.session.workspace===workspace &&
    view.s.nodes.includes(owner) && owner.stepMesh.versions[owner.stepMesh.selected]===version
  const saved=()=>version.connectors||[]
  const originals=()=>requestBody(version,saved())
  if (!sets.has(version)) sets.set(version,[])
  const named=sets.get(version)
  let draft=null,initial=null,menu='',open=true,focusKey='',list=false,filterBody=0,page=0,busy=false
  let candidates=null,issue='',review='',baseline=null
  const editing=()=>draft && saved().find(c=>c.id===draft.id)
  const button=(action,title,path='',label='',cls='',extra='')=>`<button type="button" class="s-btn ${cls}" data-s="${E(action)}" title="${E(title)}" aria-label="${E(title)}" ${extra}>${path?icon(path):''}${label?`<span>${E(label)}</span>`:''}</button>`
  const action=(key,label,cls='',disabled=false)=>button(key,label,'',label,cls,disabled?'disabled':'')
  const note=(text,cls='')=>`<div class="s-note ${cls}">${E(text)}</div>`

  async function send(route,data) {
    const response=await fetch('/api/personal/connectors/'+route,{method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json','X-VE-Workspace':workspace},body:JSON.stringify(data)})
    const result=await response.json().catch(()=>({}))
    if (!response.ok) throw Error(typeof result.detail==='string'?result.detail:'无法复核连接器，请检查本机网格。')
    if (response.headers.get('X-VE-Workspace')!==workspace || result.mesh_id!==version.mesh_id ||
        result.mesh_sha256!==version.mesh.blob_sha256 || result.topology_sha256!==version.topology.blob_sha256 ||
        result.input_sha256!==owner.stepMesh.source.blob_sha256) throw Error('连接器与当前网格版本不符，请重新打开。')
    return result
  }
  async function load() {
    if (candidates) return
    const {faces}=await send('candidates',{mesh_id:version.mesh_id})
    const found=new Map(faces.map(f=>[f.id,f]))
    if (found.size!==mesh.faces.length || mesh.faces.some(f=>{
      const c=found.get(f.id)
      return !c || c.body!==f.body || c.kind!==f.kind || f.nodes.length!==c.node_count || f.sides.length!==c.side_count
    })) throw Error('候选面与当前网格不一致。')
    candidates=found
  }
  function tree() {
    const items=saved(),active=items.filter(c=>c.enabled).length
    const row=(c,index)=>`<div class="s-row ${draft?.id===c.id?'on':''} ${!c.enabled?'dim':''}" style="--depth:2">
      <span class="s-space"></span>
      <button type="button" class="s-label" data-s="open:${index}" title="${E(c.name)} · ${definitions[c.type]?.en||''}">
      <i class="s-state ${!c.enabled?'off':'wait'}"></i><span>${E(c.name)}</span><small>${!c.enabled?'已停用':'已启用'}</small></button>
      ${button('more:'+index,'管理'+c.name,'more','','s-more')}</div>`
    return `<div class="s-tree"><div class="s-row" style="--depth:1">
      ${items.length?button('fold',(open?'折叠':'展开')+'连接器',open?'down':'next','','s-fold'):'<span class="s-space"></span>'}
      <button type="button" class="s-label" data-s="group" title="连接器 · Connectors">${icon('connectors')}<span>连接器</span><small>${active}</small></button>
      ${button('plus:connectors','添加连接器','add','','s-plus')}</div>
      ${open?items.map(row).join(''):''}
      ${draft&&!editing()?`<div class="s-row on" style="--depth:2"><span class="s-space"></span><span class="s-label"><i class="s-state wait"></i><span>${E(draft.name)}</span><small>新建</small></span></div>`:''}</div>`
  }
  function options() {
    if (!menu) return ''
    if (menu==='add') return `<div class="s-tree"><div class="s-mhead">可用设置${button('dismiss','关闭','x')}</div>
      ${Object.entries(definitions).map(([type,def])=>`<button type="button" data-s="add:${type}" class="s-opt" title="${def.hint}">${icon('connectors')}<span>${def.label}<small>${def.en}</small>${icon('add',14)}</span></button>`).join('')}</div>`
    const c=saved()[+menu]
    return `<div class="s-tree"><div class="s-mhead">${E(c.name)}${button('dismiss','关闭','x')}</div>
      ${[['open','打开与改名'],['duplicate','复制'],['suppress',c.enabled?'停用':'启用'],['delete','删除']].map(([key,title])=>action(key+':'+menu,title,'s-opt')).join('')}</div>`
  }
  function label(id,plane) {
    const f=candidates.get(id)
    if (!f) return '失效引用'
    const dims=f.cylinder?' · R'+short(f.cylinder.radius_mm)+' mm':f.kind==='Cylinder'?' · 非完整圆柱面':' · 平面'
    return `F${id}${plane?' ∩ F'+plane:''}　实体 ${f.body}${dims}`
  }
  function availableSets(key) {
    const fromSupport=(version.support?.sets||[]).filter(s=>s.ids.every(id=>candidates.get(id)?.cylinder))
    const kind=k=>k.endsWith('Edge')?'edge':k==='faces'||k==='thread'?'cylinder':'plane'
    const compatible=named.filter(s=>kind(s.key)===kind(key))
    if (kind(key)==='cylinder') compatible.push(...fromSupport)
    return compatible.filter(s=>key==='faces'||s.ids.length===1)
  }
  function pick(key) {
    const ids=chosen(draft,key), title=pickLabels[key], edge=key.endsWith('Edge')
    const groups=availableSets(key)
    const chips=ids.map(id=>`<div>${button('focus:'+key+':'+id,'高亮 F'+id,'',label(id,edge?draft[planeKey(key)]:null))}${button('remove:'+key+':'+id,'移除 F'+id,'x')}</div>`).join('')
    return `<div class="s-field" data-field="${key}"><div class="s-pick ${focusKey===key?'active':''}">
      <div>${button('pick:'+key,'拾取'+title,edge?'edge':'face',title+' ('+ids.length+')')}${action('clear:'+key,'清空','mini',!ids.length)}</div>
      <div class="s-chips">${chips||`<small>${edge?'从列表选取圆柱面与端面的交线':'点选模型上的面，或从对象列表添加'}</small>`}</div>
      <div>${button('pool:'+key,edge?'列出可用边':'列出可用面','tree','从列表选','mini')}
      ${action('saveSet:'+key,'保存选集','mini',!ids.length)}</div>
      ${groups.length?`<select aria-label="使用命名选集" data-set="${key}"><option value="">添加命名选集…</option>${groups.map((s,i)=>`<option value="${i}">${E(s.name)}</option>`).join('')}</select>`:''}
    </div></div>`
  }
  function editor() {
    const def=definitions[draft.type],c=editing()
    return `<div class="s-editor">
      <div class="s-eh"><input data-name aria-label="对象名称" maxlength="48" title="点击改名" value="${E(draft.name)}">
      <span class="s-pen">${icon('edit',13)}</span>${button('apply','应用设置','ok','','primary')}${button('cancel','放弃编辑并关闭','x')}</div>
      <div class="s-scroll"><div class="s-path">连接器　/　${def.en}</div>
      ${draft.enabled?'':note('对象已停用。可以修改其参数，启用后生效。','warn')}
      <p class="s-hint">${def.hint}</p>
      ${fields(draft,pick,E)}
      ${draft.type==='bolt'?note('螺杆初值来自示例，请核对材料与尺寸。支持端部平面及其与完整圆柱面的交线。'):''}
      ${targets(draft).some(k=>chosen(draft,k).length)?button('all','显示全部','','显示全部','mini'):''}
      </div><div class="s-foot">${c?button('duplicate','复制对象','add','复制')+action('suppress',c.enabled?'停用':'启用')+action('delete','删除','danger'):
        action('reset','恢复本次打开时的值')+action('apply','应用','primary')}</div></div>`
  }

  function showList() {
    if (!list || !draft) {pool.replaceChildren();return}
    const key=focusKey,edge=key.endsWith('Edge')
    const options=[]
    for (const f of candidates.values()) {
      if (filterBody && filterBody!==f.body) continue
      if (edge) {
        for (const plane of f.cylinder?.planes||[]) options.push([f.id,plane])
      } else if (key==='faces'||key==='thread'?f.kind==='Cylinder':f.kind==='Plane') options.push([f.id])
    }
    const limit=100,last=Math.max(0,Math.ceil(options.length/limit)-1)
    page=Math.min(last,page)
    const scroll=pool.querySelector('.s-pool')?.scrollTop||0
    pool.innerHTML=`<div class="s-area"><div class="s-side">
      <div class="s-eh"><b>指派 · ${pickLabels[key]}</b>${button('done','关闭列表','x')}</div>
      ${version.solids>1?`<div class="s-field"><select data-isolate aria-label="单独显示实体">${Array.from({length:version.solids+1},(_,i)=>`<option value="${i}" ${filterBody===i?'selected':''}>${i?'实体 '+i:'显示全部'}</option>`).join('')}</select></div>`:''}
      <div class="s-pool">${options.slice(page*limit,(page+1)*limit).map(([id,plane])=>{
        const on=chosen(draft,key).includes(id)&&(!edge||draft[planeKey(key)]===plane)
        const name=label(id,plane)
        return button('select:'+id+':'+(plane||0),name,on?'ok':edge?'edge':'face',name,on?'on':'',`data-connector-face="${id}" aria-pressed="${on}"`)
      }).join('')||note('当前实体没有可选对象。')}</div>
      ${last?`<div class="vm-pages">${action('prev','上一页','mini',!page)}${page+1} / ${last+1}${action('next','下一页','mini',page===last)}</div>`:''}
      <div class="s-foot">${action('clear:'+key,'清空')}${action('done','完成','primary')}</div>
    </div></div>`
    pool.querySelector('.s-pool').scrollTop=scroll
  }
  function render() {
    if (draft) drafts.set(version,{draft,initial,baseline,candidates,focusKey,list,filterBody,page})
    else drafts.delete(version)
    const top=area.querySelector('.s-scroll')?.scrollTop||0
    area.innerHTML=tree()+options()+(draft?editor():'')+
      `<div data-connector-error role="alert" class="s-error">${E(issue)}</div>`+
      (review?note(review,'info'):'')+
      (saved().some(c=>c.enabled)?note(hasPreload(version)&&view.session.hasMechanicsV3?'请在「螺栓预紧与接触」中复核接触面、支承与载荷。':view.session.hasMechanicsV2?warn:'当前服务仅保存设置，请配置连接器静力求解。','info'):'')
    if (draft) area.querySelector('.s-scroll').scrollTop=top
    showList()
  }
  function highlight(body=filterBody) {
    renderer.isolate(body)
    if (!draft) {renderer.preview();return}
    const [a,b]=targets(draft)
    const main=chosen(draft,a),other=b?chosen(draft,b):[]
    renderer.highlight(main,other.filter(id=>!main.includes(id)))
  }
  function reset() {
    issue=focusKey=menu=''
    draft=initial=baseline=null
    filterBody=page=0
    list=false
    highlight()
  }
  function changed() {
    issue=review=''
    render()
    highlight()
    root.focus({preventScroll:true})
  }
  function fail(error) {
    issue=error.message
    const alert=area.querySelector('[data-connector-error]')
    alert.textContent=issue
    alert.scrollIntoView({block:'nearest'})
  }
  function ask(title,message,ok,key='') {
    return new Promise(resolve=>{
      const box=document.createElement('dialog')
      box.className='s-dialog'
      box.setAttribute('aria-label',title)
      box.innerHTML=`<form method="dialog"><div class="s-eh"><b>${E(title)}</b></div>
        <div class="s-dialogbody">${key?`<label>选集名称<input class="s-text" maxlength="48" required value="${key.endsWith('Edge')?'边':'面'}选集 ${named.length+1}"></label>`:''}${note(message)}</div>
        <div class="s-foot">${action('dismiss','取消')}<button type="submit" class="s-btn primary" value="ok">${E(ok)}</button></div></form>`
      const input=box.querySelector('input')
      if (input) input.oninput=()=>input.setCustomValidity('')
      box.onsubmit=e=>{
        e.preventDefault()
        if (input) {
          const name=input.value.trim()
          if (!name || /[<>\p{Cc}]/u.test(name) || [...named,...(version.support?.sets||[])].some(s=>s.name===name)) {
            input.setCustomValidity('请使用 1–48 字的不重复名称。')
            input.reportValidity()
            return
          }
        }
        finish(input?.value.trim()||true)
      }
      box.onclick=e=>{e.stopPropagation();if (e.target.closest('[data-s=dismiss]')) finish(false)}
      box.oncancel=e=>{e.preventDefault();finish(false)}
      function finish(value) {
        root.inert=true
        box.close()
        box.remove()
        resolve(value)
      }
      area.append(box)
      root.inert=false
      box.showModal()
      input?.select()
    })
  }
  function allowDiscard() {
    return !draft || same(draft,initial) || ask('放弃当前编辑？','已应用的配置不受影响。','放弃')
  }
  function uniqueName(base) {
    let index=1
    while (saved().some(c=>c.name===base+' '+index)) index++
    return base+' '+index
  }
  async function start(type,item,copy=false) {
    if (!await allowDiscard()) return
    await load()
    if (!current()) return
    // 关闭独立的固定支承列表，保留其草稿。进入本次拾取时切回选择工具。
    grid.querySelector('.vm-stage .s-side [title="关闭列表"]')?.click()
    grid.querySelector('.vm-stage [title="选择"]')?.click()
    reset()
    const c=item?structuredClone(item):{type,mesh_id:version.mesh_id,enabled:true}
    if (!item || copy) {
      c.id=view.uid('connector')
      c.name=uniqueName(definitions[type].label)
    }
    draft=draftOf(c)
    initial=structuredClone(draft)
    baseline=structuredClone(originals())
    focusKey=targets(draft)[0]
    open=true
    changed()
    area.querySelector('.s-editor').scrollIntoView({block:'nearest'})
  }

  async function save(items,expected,reviewId) {
    const body=requestBody(version,items)
    const out=await send('validate',body)
    if (!current()) return
    if (!same(originals(),expected)) throw Error('网格设置已变化，请重新打开连接器复核。')
    const active=items.filter(c=>c.enabled)
    if (!same(items,out.connectors) || out.solver_ready!==false || out.active.length!==active.length ||
        !active.every((c,i)=>selectionMatches(c,out.active[i])))
      throw Error('复核结果与本次设置不符，未保存。')
    const result=out.active.find(c=>c.id===reviewId)
    if (version.statics && out.active.length) throw Error('请先到静力分析工作页清除已应用的条件，再启用连接器。')
    delete version.clamp
    delete version.joint
    version.connectors=out.connectors
    view.save()
    reset()
    review=result?`已核对 ${result.side_count} 个单元面 · ${result.node_count} 个节点`:''
    render()
    root.dispatchEvent(new CustomEvent('connectors-changed',{bubbles:true}))
    view.toast('连接器设置已保存')
  }
  async function manage(op,index) {
    const item=index===undefined?editing():saved()[+index]
    if (op==='open'||op==='duplicate') return start(item.type,item,op==='duplicate')
    if (!await allowDiscard()) return
    if (op==='delete'&&!await ask('删除「'+item.name+'」？','已冻结的记录不受影响。','删除')) return
    const next=op==='delete'?saved().filter(c=>c!==item):saved().map(c=>c===item?{...c,enabled:!c.enabled}:c)
    return save(next,structuredClone(originals()),item.id)
  }

  function clear(key,id) {
    if (key==='faces') draft.faces=id?draft.faces.filter(i=>i!==id):[]
    else {
      delete draft[key]
      delete draft[planeKey(key)]
    }
    focusKey=key
    changed()
  }
  function choose(id,plane=0) {
    const f=candidates.get(id),key=focusKey
    if (!f) throw Error('请选择完整 CAD 面。')
    if (key.endsWith('Edge')) {
      if (!f.cylinder?.planes.includes(plane)) throw Error('请从列表选择完整的端部圆边。')
      if (draft[key]===id && draft[planeKey(key)]===plane) return clear(key)
      draft[planeKey(key)]=plane
      draft[key]=id
    } else {
      if (key==='faces'||key==='thread') {
        if (!f.cylinder) throw Error(`实体 ${f.body} 面 ${id} 不是完整圆柱面，请重选。`)
      } else if (f.kind!=='Plane') throw Error('请选取螺栓头或螺母的端部平面。')
      if (chosen(draft,key).includes(id)) return clear(key,id)
      if (key==='faces') draft.faces.push(id)
      else draft[key]=id
    }
    changed()
  }
  root.pickFace=id=>{
    if (!draft) return false
    if (!busy) {
      try {choose(mesh.byId.get(id)?.cadId??id)}
      catch(error) {fail(error)}
    }
    return true
  }

  async function run(key) {
    const [op,arg,sub]=key.split(':')
    if (op==='add') return start(arg)
    if (['open','duplicate','suppress','delete'].includes(op)) return manage(op,arg)
    if (op==='apply') {
      const item=setting(draft)
      return save(editing()?saved().map(c=>c.id===item.id?item:c):[...saved(),item],baseline,item.id)
    }
    issue=review=''
    switch(op) {
      case 'plus': case 'group': menu=menu==='add'?'':'add';break
      case 'more': menu=menu===arg?'':arg;break
      case 'dismiss': menu='';break
      case 'fold': open=!open;break
      case 'cancel': if (await allowDiscard()) reset();break
      case 'reset': draft=structuredClone(initial);list=false;focusKey=targets(draft)[0];filterBody=0;return changed()
      case 'pool': case 'pick':
        focusKey=arg;list=op==='pool'||arg.endsWith('Edge');page=filterBody=0;return changed()
      case 'done': list=false;filterBody=0;return changed()
      case 'prev': page--;break
      case 'next': page++;break
      case 'clear': case 'remove': return clear(arg,+sub)
      case 'focus':
        renderer.isolate(candidates.get(+sub).body)
        renderer.highlight([+sub],arg.endsWith('Edge')?[draft[planeKey(arg)]]:[])
        return
      case 'all': filterBody=0;return changed()
      case 'select': return choose(+arg,+sub)
      case 'saveSet': {
        const ids=[...chosen(draft,arg)]
        const name=await ask('保存命名选集',ids.length+' 个'+(arg.endsWith('Edge')?'边':'面')+'，仅在当前网格会话中可用。','保存',arg)
        if (!name) return
        named.push({name,key:arg,ids,plane:draft[planeKey(arg)]})
        break
      }
    }
    render()
    root.focus({preventScroll:true})
  }
  async function dispatch(key) {
    if (!current()||busy) return
    busy=true
    root.inert=pool.inert=true
    try {await run(key)}
    catch(error) {if (current()) fail(error)}
    finally {
      busy=false
      root.inert=pool.inert=false
      if (current() && document.activeElement===document.body) root.focus({preventScroll:true})
    }
  }
  root.onclick=pool.onclick=e=>{
    const b=e.target.closest('button[data-s]')
    if (b) {e.stopPropagation();dispatch(b.dataset.s)}
  }
  root.oninput=e=>{
    if (!draft || busy) return
    const t=e.target
    if (t.hasAttribute('data-name')) draft.name=t.value
    if (t.type==='number') editNumber(draft,t.dataset.f,t.value)
  }
  root.onchange=e=>{
    if (!draft||busy) return
    const t=e.target, {f,unit:key,set}=t.dataset
    if (key) unit(draft,key,t.value)
    else if (set) {
      if (t.value==='') return
      const group=availableSets(set)[+t.value]
      if (set==='faces') draft.faces=[...new Set([...draft.faces,...group.ids])]
      else {
        draft[set]=group.ids[0]
        if (set.endsWith('Edge')) draft[planeKey(set)]=group.plane
      }
      focusKey=set
    } else if (f && t.type!=='number') {
      draft[f]=t.type==='checkbox'?t.checked:t.value
      if (f==='headMode'||f==='nutMode') {
        const side=f.slice(0,-4)
        delete draft[side]
        delete draft[side+'Edge']
      }
      if (!targets(draft).includes(focusKey)) focusKey=targets(draft)[0]
    } else return
    list=false
    filterBody=0
    changed()
    area.querySelector(key?`[data-unit="${key}"]`:`[data-f="${f}"]`)?.focus({preventScroll:true})
  }
  pool.onchange=e=>{
    filterBody=+e.target.value
    page=0
    changed()
  }
  // 编辑中的视口对象列表只指向当前指派字段，不进入固定支承选择器。
  grid.addEventListener('click',e=>{
    if (!draft || !e.target.closest('.vm-stage [title="对象列表"]')) return
    e.preventDefault()
    e.stopPropagation()
    dispatch(list?'done':'pool:'+focusKey)
  },true)
  // 网格切版和重新划分由 STEP 页负责，先让用户处理尚未应用的字段。
  grid.closest('.vm-sheet').addEventListener('click',async e=>{
    const target=e.target.closest('[data-settings],[data-mesh-index]')
    if (!target||!draft) return
    if (!busy&&same(draft,initial)) {drafts.delete(version);return}
    e.preventDefault()
    e.stopPropagation()
    if (busy) return
    await dispatch('cancel')
    if (current()&&!draft) target.click()
  },true)
  grid.addEventListener('keydown',e=>{
    if (e.isComposing||e.target.closest('dialog')||(!draft&&!menu)||!e.target.closest('[data-connectors],.vm-connector-pool,.vm-stage')) return
    const op=e.key==='Escape'?(list?'done':menu?'dismiss':'cancel'):
      draft&&(e.ctrlKey||e.metaKey)&&e.key==='Enter'?'apply':''
    if (!op) return
    e.preventDefault();e.stopPropagation()
    if (!e.repeat) dispatch(op)
  },true)
  // 工作台在宽窄布局之间切换时会重挂载，保留该网格对象的会话草稿。
  const prior=drafts.get(version)
  if (prior && same(prior.baseline,originals())) {
    ;({draft,initial,baseline,candidates,focusKey,list,filterBody,page}=prior)
    highlight()
  }
  render()
}
