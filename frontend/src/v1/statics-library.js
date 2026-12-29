import {same} from './mechanics-state.js'
import {materialError,exact,personalReference} from './statics-materials.js'
import {curveRows} from './statics-material-editor.js'
import './statics-library.css'

// V1 原型的内置参考值。用户主动带入，工程材料和个人副本均保留独立数据。
const catalogue=[['结构钢',205000,.28,7870],['铝合金',70000,.34,2700],['铜',110000,.34,8960],
  ['灰铸铁',110000,.26,7200],['钛合金',114000,.34,4430]].map(([name,young_mpa,poisson,density_kg_m3])=>
    ({material:{name,source:'内置参考 · V1 · '+name,young_mpa,poisson,density_kg_m3}}))
const local=new WeakMap()
const refOf=item=>'个人 · '+item.id+' · R'+item.revision
function valid(item) {
  return exact(item,['id','revision','material']) && typeof item.id==='string' && /^[0-9a-f]{16}$/.test(item.id) &&
    Number.isSafeInteger(item.revision) && item.revision>0 && item.material && !Object.hasOwn(item.material,'body') &&
    !materialError({...item.material,body:1})
}
async function readLibrary(view) {
  const {items}=await view.tickets.materials()
  const seen=new Map()
  if (!Array.isArray(items)) throw Error('个人材料清单格式不符。')
  for (const item of items) {
    if (!valid(item) || (seen.get(item.id)??0)+1!==item.revision)
      throw Error('个人材料版本不完整或物性无效。')
    seen.set(item.id,item.revision)
  }
  return items
}

function preview(item,esc) {
  if (!item) return ''
  const m=item.material
  const kind=item.id?refOf(item):item.pending?'待保存的设置':item.temporary?'会话副本':'内置样例 · 只读'
  const temperature=m.curve?m.curve[0].temperature_c+' 至 '+m.curve.at(-1).temperature_c+' °C':'未提供'
  return `<strong>${esc(m.name)}</strong><p>${esc(kind)}<br>来源　${esc(m.source)}</p>
    <div class="ce-row">适用温区<b>${temperature}</b></div>
    ${m.curve?curveRows(m,esc)+'<p>按温度线性插值，不外推。'+(m.curve[0].density_kg_m3===undefined?'密度未提供。':'')+'</p>':`<div class="ce-row">弹性模量 E<b>${m.young_mpa/1000} GPa · ${m.young_mpa} MPa</b></div>
    <div class="ce-row">泊松比 ν · 无量纲<b>${m.poisson}</b></div>
    <div class="ce-row">密度 ρ<b>${m.density_kg_m3!==undefined?m.density_kg_m3+' kg/m³':'未提供'}</b></div>`}`
}

// 列表只用来提示，不向工程赋值。迟到的读取不得覆盖后来在弹窗中核对的修订。
export function versionNotice(view,editor) {
  let request=0,latest=new Map()
  function display() {
    const label=editor.querySelector('[data-version-notice]')
    if (!label) return
    const ref=personalReference(label.dataset.versionNotice)
    const head=ref && latest.get(ref.id)
    label.hidden=!head || head<=ref.revision
    if (!label.hidden) label.textContent='个人库已有 R'+head+'，当前设置仍基于 R'+ref.revision+'。可打开材料库核对。'
  }
  function update(items) {
    request++
    latest=new Map(items.map(x=>[x.id,x.revision]))
    display()
  }
  async function refresh(source) {
    if (!view.session.hasMaterialLibrary || !personalReference(source)) return
    const id=++request
    try {
      const items=await readLibrary(view)
      if (id===request && editor.isConnected) update(items)
    } catch {
      // 编辑已有副本不依赖个人库，打开库时另行报告读取错误。
      if (id===request) update([])
    }
  }
  return {display,refresh,update}
}

// current === null 时只选用。回调收到独立副本，可返回 false 保留弹窗。
export function library(view,current,use,single=false,requireVersion=()=>{},onItems=()=>{}) {
  const {ico,esc,session}=view,persistent=session.hasMaterialLibrary && session.hasMechanicsV4
  const ref=personalReference(current?.source),issue=materialError(current,true)
  let mine=persistent?[]:local.get(view.s)??[],selected,busy=false,ready=!persistent
  if (!persistent) local.set(view.s,mine)
  view.modal('材料库 · 为参与体选择材料',`<section class="ce-modal vs-library">
    <div class="ce-row"><input placeholder="按名称、来源或修订搜索" aria-label="搜索材料">
    <select aria-label="材料范围"><option value="">全部材料</option><option value="builtin">内置参考</option>
    <option value="personal">${persistent?'个人材料':'会话副本'}</option><option value="constant">常量</option><option value="curve">温度曲线</option></select>
    ${persistent?`<button class="btn" data-lib-refresh>${ico('refresh-cw')}刷新</button>`:''}</div>
    <div class="ce-lib"><div></div><article></article></div>
    <p>内置属性仅供参考。带入设置后，请核对实体并应用。${current===null?'':persistent?'保存个人材料不会替换工程副本。':'本机服务未启用个人库，副本仅在本工程本次会话可用。'}</p>
    <label data-legacy-option hidden><input type="checkbox" name="elastic_only" checked> 单体仅带入 E、ν（沿用旧版条件）</label>
    ${issue?'':`<label class="ce-row vs-copy-name">实体 ${current.body} · 另存名称<input data-lib-name aria-label="另存名称"></label>`}
    <div data-lib-version hidden></div>
    <div data-lib-status role="status"></div>
    <div class="ce-row vs-library-actions"><button class="btn" data-stash ${current===null?'hidden':''}>${ico('copy')}${ref?'另存个人副本':'保存当前材料副本'}</button>
    ${ref && persistent?`<button class="btn" data-lib-update>${ico('save')}更新个人材料</button>`:''}
    <button data-lib-use class="primary">${ico('check')}带入设置</button></div></section>`,body=>{
    const q=k=>body.querySelector(k),search=q('input'),status=q('[data-lib-status]'),version=q('[data-lib-version]')
    const filter=q('select'),copyName=q('[data-lib-name]')
    const base=()=>ref && mine.find(x=>x.id===ref.id && x.revision===ref.revision)
    const latest=()=>ref && mine.findLast(x=>x.id===ref.id)
    function message(text,bad=false) {
      status.textContent=text
      status.classList.toggle('ve-red',bad)
    }
    function populate() {
      const all=[...catalogue,...mine],term=search.value.trim().toLowerCase()
      const match=all.map((_,i)=>i).filter(i=>{
        const x=all[i],m=x.material
        if (filter.value && filter.value!==(i<catalogue.length?'builtin':'personal') &&
            filter.value!==(m.curve?'curve':'constant')) return false
        return [m.name,m.source,x.id?refOf(x):''].some(v=>v.toLowerCase().includes(term))
      })
      // 工程指向的版本缺失时，不用同名材料或第一条内置样例代替。
      if (!match.includes(all.indexOf(selected))) {
        const missing=ref && !base() && !term && !filter.value
        selected=missing?undefined:all[match[0]]
      }
      q('.ce-lib>div').innerHTML=match.map(i=>{
        const item=all[i],on=item===selected
        return `<button data-material="${i}" aria-pressed="${on}" title="${esc(item.id?refOf(item):item.material.source)}" class="${on?'is-on':''}" ${busy?'disabled':''}>${ico('layers')}
          <span>${esc(item.material.name)}${item.id?' · R'+item.revision+'<small>'+item.id.slice(0,8)+'</small>':''}</span></button>`
      }).join('')||'没有匹配项'
      q('article').innerHTML=preview(selected,esc)
      q('article').scrollTop=0
      q('.is-on')?.scrollIntoView({block:'nearest'})
      search.disabled=filter.disabled=busy
      if (persistent) q('[data-lib-refresh]').disabled=busy
      q('[data-lib-use]').disabled=busy || !selected || (!ready && !!selected.id)
      q('[data-legacy-option]').hidden=!single || !catalogue.includes(selected) || !session.hasMechanicsV4
      const stash=q('[data-stash]'),update=q('[data-lib-update]')
      stash.disabled=busy || !ready || !!issue
      stash.title=issue||'将当前设置中的材料另存为副本'
      if (copyName) {
        copyName.disabled=stash.disabled
        const name=(current.name||'自定义').replace(/ · 个人 \d+$/,'')
        copyName.placeholder=name+' · 个人 '+(mine.filter(x=>!x.id||x.revision===1).length+1)
      }
      if (update) {
        const old=base(),head=latest()
        version.hidden=!ready
        version.textContent=!old?'个人库中未找到工程引用的修订，工程副本保留。':
          head!==old?'当前设置源自 R'+old.revision+'，个人库已有 R'+head.revision+'。请核对后再带入。':
          '当前设置源自 R'+old.revision+'。更新将新增修订，保留旧版。'
        update.disabled=stash.disabled || !old || old!==head || selected!==old
        update.title='选中当前设置所引用的最新修订后，可用设置中的物性更新个人材料'
      }
    }
    async function fetchItems() {
      busy=true
      ready=false
      message('正在读取个人材料…')
      const previous=selected
      mine=[]
      populate()
      try {
        mine=await readLibrary(view)
        if (!body.isConnected) return
        requireVersion()
        onItems(mine)
        ready=true
        selected=previous?.id?mine.find(x=>refOf(x)===refOf(previous)):previous??base()
        message('')
      } catch(e) {
        mine=[]
        message('读取失败，请刷新。'+e.message,true)
      } finally {
        busy=false
        if (body.isConnected) populate()
      }
    }
    async function save(update) {
      const old=base()
      const {body:target,...material}=structuredClone(current)
      if (!update) material.name=copyName.value.trim()||copyName.placeholder
      if (old) material.source=old.material.source
      const problem=materialError({...material,body:target})
      if (problem) return message(problem,true)
      const request=update?{id:old.id,revision:old.revision,material}:{material}
      busy=true
      populate()
      message('正在保存实体 '+target+' 的材料副本…')
      q('article').innerHTML=preview({material,pending:true},esc)
      try {
        requireVersion()
        const result=persistent?await view.tickets.materials(request):{material,temporary:true}
        if (persistent && (!valid(result) || !same(result.material,material) ||
            (update?result.id!==old.id || result.revision!==old.revision+1:result.revision!==1 || mine.some(x=>x.id===result.id))))
          throw Error('个人材料保存回执不符。')
        mine.push(result)
        if (persistent && body.isConnected) onItems(mine)
        selected=result
        search.value=filter.value=copyName.value=''
        message(persistent?'已保存 '+refOf(result)+'，工程副本未改变。':'已保存会话副本。')
      } catch(e) {
        ready=false
        message(e.message+' 请刷新核对个人库，当前设置已保留。',true)
      } finally {
        busy=false
        if (body.isConnected) populate()
      }
    }
    function choose() {
      if (ready) message('')
      populate()
    }
    search.oninput=filter.onchange=choose
    body.onclick=async e=>{
      const btn=e.target.closest('button')
      if (!btn || btn.disabled || busy) return
      const a=btn.dataset
      if ('libRefresh' in a) return void fetchItems()
      if ('stash' in a || 'libUpdate' in a) return void save('libUpdate' in a)
      if ('material' in a) {
        selected=[...catalogue,...mine][+a.material]
        choose()
      } else if ('libUse' in a) {
        const m=structuredClone(selected.material)
        if (selected.id) m.source=refOf(selected)
        if (selected.temporary && !m.source.startsWith('会话副本 · ')) m.source='会话副本 · '+m.source
        if (!session.hasMechanicsV4 || (single && catalogue.includes(selected) && q('[name=elastic_only]').checked)) {
          m.name=''
          delete m.density_kg_m3
        }
        try {
          if (await use(m)!==false && body.isConnected) view.close()
        } catch(e) {message(e.message,true)}
      }
    }
    if (!ref) selected=catalogue.find(x=>x.material.name===current?.name)
    if (persistent) void fetchItems()
    else populate()
  },590)
}
