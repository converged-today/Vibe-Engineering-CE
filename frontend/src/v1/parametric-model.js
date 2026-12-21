import {fingerprint,getBytes,getCAD} from './portable.js'

const encode=text=>new TextEncoder().encode(text)
const hash=text=>fingerprint(encode(text))
const scalar=/^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*([a-z]*)$/i
const units=new Set(['','mm','cm','m','in','ft','deg','rad'])
const close=(a,b)=>Number.isFinite(a) && Number.isFinite(b) && Math.abs(a-b)<=1e-5
export const revision=index=>'R'+String(index+1).padStart(2,'0')

export function parseSource(raw) {
  let doc
  try {doc=JSON.parse(raw.replace(/^\uFEFF/,''))} catch {throw Error('请选择有效的 SolidCraft JSON 文档。')}
  if (!/^solidcraft\/\d+$/.test(doc?.format) || !Array.isArray(doc.features) || !doc.features.length ||
      !Array.isArray(doc.params??[]) || typeof doc.name!=='string') throw Error('原生文档格式或特征列表无效。')
  if (doc.units!=='mm') throw Error('原生文档单位未知或不为 mm，请先在 SolidCraft 中核对。')
  for (const p of doc.params??[]) {
    if (!p?.name || typeof p.expr!=='string' || typeof p.unit!=='string') throw Error('原生参数名称、表达式或单位缺失。')
  }
  return doc
}

// parameters.list 还包含特征尺寸和依赖。用内核的显示值，角度和厘米等不能直接显示内部值。
export function parameters(list,doc) {
  if (list?.cycles?.length || !list?.parameters?.length) throw Error('参数存在循环依赖或没有可读参数。')
  const names=new Set()
  const result=list.parameters.map(p=>{
    const {name,expression,unit,display_value:value,feature,input}=p
    if (!name || names.has(name) || typeof expression!=='string' || typeof unit!=='string' ||
        p.error || !Number.isFinite(value)) throw Error('原生参数异常或重名 · '+name)
    names.add(name)
    const declared=doc.params?.find(x=>x.name===name)
    let reason=''
    if (p.locked || p.read_only || declared?.locked || declared?.read_only) reason='已锁定'
    else if (!units.has(unit) || !['user','feature'].includes(p.source)) reason='暂不支持该参数类型或单位'
    else if (p.uses?.length || !scalar.test(expression.trim())) reason='公式派生'
    else if (p.source==='user' && !p.used_by?.length) reason='未驱动特征'
    return {name,expression,unit,value,reason,feature,input}
  })
  return result
}

export function makeEdit(param,raw) {
  if (!param || param.reason) throw Error(param?.reason || '参数已缺失。')
  const text=raw.trim(), match=scalar.exec(text)
  const expression=match && !match[2] && param.unit ? text+' '+param.unit : text
  return {name:param.name,unit:param.unit,expression}
}

function checkBody(body) {
  const {min,max}=body?.bbox??{}
  if (!body?.closed || !(body.kernel?.shells>=1) || !Number.isFinite(body.volume_mm3) ||
      body.volume_mm3<=0 || min?.length!==3 || max?.length!==3 ||
      !min.every((x,i)=>Number.isFinite(x) && Number.isFinite(max[i]) && x<max[i])) {
    throw Error('实体不闭合、体积或包围盒异常，请检查特征。')
  }
}

export function compareBodies(expected,actual) {
  if (!expected.length || expected.length!==actual.length) throw Error('实体数量不一致。')
  const rest=actual.slice()
  rest.forEach(checkBody)
  for (const body of expected) {
    checkBody(body)
    const index=rest.findIndex(b=>close(body.volume_mm3,b.volume_mm3) &&
      ['min','max'].every(k=>body.bbox[k].every((v,i)=>close(v,b.bbox[k][i]))))
    if (index<0) throw Error('实体体积或包围盒回读不一致 · '+body.name)
    rest.splice(index,1)
  }
}

async function inspect(api,doc) {
  const {units,timeline,bodies}=await api.inspect({measure:true,timeline:'summary'})
  if (units!=='mm' || timeline.length!==doc.features.length || timeline.some(f=>f.error) ||
      !bodies.length || new Set(bodies.map(b=>b.name)).size!==bodies.length) {
    throw Error('原生单位、特征或实体重建异常。')
  }
  bodies.forEach(checkBody)
  const params=parameters(await api.execute('parameters.list',{}),doc)
  return {params,bodies}
}

async function open(api,text,doc) {
  const loaded=await api.request('document.import',{text:text.replace(/^\uFEFF/,''),name:doc.name})
  if (loaded?.errors!==0 || loaded.features!==doc.features.length) throw Error('SolidCraft 重建失败，请检查源件特征。')
  const state=await inspect(api,doc)
  for (const p of doc.params??[]) {
    const found=state.params.find(x=>x.name===p.name)
    if (!found || found.expression!==p.expr || found.unit!==p.unit) throw Error('参数声明与回读不符 · '+p.name)
  }
  return state
}

async function nativeText(api) {
  const output=await api.request('document.export')
  if (output?.format!=='json' || !output.text) throw Error('原生文档导出失败。')
  return output.text
}

// 每次从受管源件重放。出错的操作留在草稿里，后续操作不得继续执行。
export async function replay(api,raw,edits,guard=()=>{}) {
  const doc=parseSource(raw)
  let state=await open(api,raw,doc)
  const original=state
  for (const [index,edit] of edits.entries()) {
    guard()
    try {
      const p=state.params.find(x=>x.name===edit.name)
      if (!p || p.unit!==edit.unit || p.reason) throw Error(p?.reason || '目标参数缺失或单位改变')
      const match=scalar.exec(edit.expression)
      const value=Number(match?.[1])
      if (!Number.isFinite(value) || match[2]!==p.unit) throw Error('请输入有限数值并核对参数单位')
      const changed=await api.execute('parameters.change',{name:p.name,expression:edit.expression,unit:p.unit})
      const issue=changed?.errors?.[0]
      if (issue) throw Error([issue.feature,issue.error].filter(Boolean).join(' · ') || '特征重建失败')
      if (changed?.name!==p.name || !close(changed.display_value,value) || !changed.recomputed) {
        throw Error('未重建关联特征或驱动值不符')
      }
      const next=await inspect(api,doc)
      const found=next.params.find(x=>x.name===p.name)
      if (!found || found.unit!==p.unit || found.expression!==edit.expression || !close(found.value,value)) {
        throw Error('驱动参数回读不一致')
      }
      state=next
    } catch (error) {
      throw Object.assign(Error('第 '+(index+1)+' 步 · '+edit.name+' 重建失败 · '+error.message),
        {failedIndex:index,params:state.params})
    }
  }
  guard()
  const text=await nativeText(api)
  const size_mm=[0,1,2].map(i=>Math.max(...state.bodies.map(b=>b.bbox.max[i]))-Math.min(...state.bodies.map(b=>b.bbox.min[i])))
  const volume=bodies=>bodies.reduce((v,b)=>v+b.volume_mm3,0)
  return {...state,text,native_sha256:await hash(text),size_mm,volume_mm3:volume(state.bodies),
    baseVolume:volume(original.bodies),features:doc.features.length}
}

// 取回内核实际写出的 STEP。只核对回执中的新增实体，插入操作不进设计。
// 固定虚拟文件名，避免系统路径、上传文件名或修订号进入 STEP 交换内容。
export async function exchange(api,design) {
  const {text,bodies}=design
  const doc=parseSource(text)
  const reopened=await open(api,text,doc)
  compareBodies(bodies,reopened.bodies)
  const meta=await api.execute('file.export_step',{path:'part.step'})
  if (meta?.format!=='Step' || meta.skipped?.length || meta.warnings?.length) throw Error('STEP 导出不完整。')
  const added=await api.execute('file.insert_step',{path:meta.path,reader:'solidcraft',link:false})
  const state=await api.inspect({measure:true,timeline:'summary'})
  const names=new Set(added.created_bodies)
  if (added.warnings?.length || names.size!==bodies.length || state.bodies.length!==bodies.length*2 ||
      reopened.bodies.some(b=>names.has(b.name))) throw Error('STEP 回读实体数量或身份不一致。')
  const imported=state.bodies.filter(b=>names.has(b.name))
  compareBodies(bodies,imported)
  const stepText=JSON.parse(await nativeText(api)).features.at(-1).step
  if (!stepText?.includes('SI_UNIT(.MILLI.,.METRE.)')) throw Error('STEP 长度单位未知，应为 mm。')
  const step=encode(stepText)
  const step_sha256=await fingerprint(step)
  if (step.length!==meta.bytes || step_sha256!==added.content_sha256) throw Error('STEP 文件内容与回读摘要不符。')
  await open(api,text,doc)
  if (await nativeText(api)!==text) throw Error('原生文档复开不一致。')
  return {step,step_sha256,stepVolume:imported.reduce((v,b)=>v+b.volume_mm3,0)}
}

export function metadata(model,design,edits,index) {
  const {native_sha256,step_sha256,bodies,volume_mm3,size_mm,params}=design
  return {kind:'solidcraft-parametric-v1',name:model.name,rev:revision(index),units:'mm',
    source_sha256:model.source.blob_sha256,native_sha256,step_sha256,solids:bodies.length,volume_mm3,size_mm,
    params:params.map(({name,expression,unit,value})=>({name,expression,unit,value})),edits:structuredClone(edits)}
}

export async function readFiles(workspace,row) {
  const {native,step,metadata:m}=row
  if (!m || native?.blob_sha256!==m.native_sha256 || step?.blob_sha256!==m.step_sha256) throw Error('设计记录与文件索引不符。')
  const text=await getCAD(workspace,native.blob_sha256)
  const bytes=await getBytes(workspace,step.blob_sha256)
  return {text,step:bytes}
}

export function checkRecord(model,index,design) {
  const m=model.records[index].metadata
  const expected=metadata(model,design,m.edits,index)
  const same=(a,b)=>Object.keys(b).every(k=>a?.[k]===b[k])
  const {size_mm,params,volume_mm3,edits,...fields}=expected
  if (!same(m,fields) || !close(m.volume_mm3,volume_mm3) || m.size_mm?.length!==3 ||
      !size_mm.every((v,i)=>close(v,m.size_mm[i])) || m.params?.length!==params.length ||
      !params.every((p,i)=>same(m.params[i],p))) throw Error('保存的修订与原生重放、STEP 回读不一致。')
}
