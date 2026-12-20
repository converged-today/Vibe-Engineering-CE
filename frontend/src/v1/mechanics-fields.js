// 与 V1 设置编辑器共用 s-field、s-frow、s-input、s-btn 和单位标签。
export const fmt=n=>Number.isFinite(n)?String(+n.toPrecision(6)):'—'
export const axes=['x','y','z']
export function fields(view,values) {
  const row=(title,field,extra='')=>`<div class="s-field" ${extra}>
    <label class="s-frow"><span>${title}</span><span class="s-input">${field}</span></label></div>`
  const input=(name,label,limits='',fallback='')=>{
    const [title,unit]=label.split(' · ')
    return row(title,`<input type="number" name="${name}" required step="any" ${limits}
      value="${view.esc(String(values?.[name]??fallback))}">${unit?`<small>${unit}</small>`:''}`)
  }
  const method=(title,value,extra)=>row(title,`<select disabled><option>${value}</option></select>`,extra)
  const select=(name,title,options)=>row(title,`<select required name="${name}">${options.map(([id,text])=>
    `<option value="${id}" ${String(values?.[name]??'')===String(id)?'selected':''}>${text}</option>`).join('')}</select>`)
  const tick=(name,title,on=false)=>row(title,`<input type="checkbox" role="switch" name="${name}" required ${on && values?.[name]!==false?'checked':''}>`)
  const pick=(name,title,faces)=>{
    const options=faces.map(f=>[f.face??f.id,`实体 ${f.body} · 面 ${f.face??f.id}`])
    return select(name,title,[['','请选择'],...options])+`<button type="button" class="s-btn mini" data-highlight="${name}">在视口查看${title}</button>`
  }
  const vector=(prefix,title,unit)=>axes.map(k=>input(prefix+'_'+k,title+' '+k.toUpperCase()+' · '+unit)).join('')
  const material=`<h4>材料与载荷</h4><p class="s-hint">全部实体共用各向同性线弹性材料。</p>
    ${input('young_mpa','弹性模量 · MPa','min="100" max="1000000"')}${input('poisson','泊松比','min="0" max="0.45"')}`
  return {row,input,method,select,tick,pick,vector,material}
}

export function bindFaces(form,render) {
  for (const btn of form.querySelectorAll('[data-highlight$="_face"]')) {
    const field=form.elements.namedItem(btn.dataset.highlight)
    const preview=()=>{
      btn.disabled=!field.value
      if (field.value) render([Number(field.value)])
      else render([])
    }
    btn.disabled=!field.value
    field.onchange=preview
    btn.onclick=preview
  }
}

export function draftValues(form) {
  return Object.fromEntries([...form.querySelectorAll('input[type=number],select[name],input[name^=use_friction],input[name=friction]')]
    .map(n=>[n.name,n.type==='checkbox'?n.checked:n.value]))
}

export function bindEditor(form,reset) {
  const accept=form.querySelector('[data-accept]')
  form.querySelector('[data-cancel]').onclick=reset
  form.onkeydown=e=>{
    if (e.isComposing || e.repeat) return
    if (e.key==='Escape') {e.preventDefault();e.stopPropagation();reset()}
    if ((e.ctrlKey||e.metaKey) && e.key==='Enter') {
      e.preventDefault()
      e.stopPropagation()
      if (!accept.disabled) form.requestSubmit()
    }
  }
}
