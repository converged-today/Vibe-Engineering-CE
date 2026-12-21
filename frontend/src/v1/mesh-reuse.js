import {fingerprint} from './portable.js'

// 与 solver/step_mesh.py 的 _identity 保持一致。文件内容另由 getBytes 校验。
const gmsh='4.15.2'
const generation=new Map([
  ['gap-refined',4],['clamp-refined',4],['gap-graded',5],['clamp-graded',5],['clamp-balanced',6]
])
const automatic=new Set(['default','cone-rings','local-curvature','dense-curvature'])
const units=new Set(['mm','m','cm','um','in','ft'])
const digest=value=>typeof value==='string' && /^[0-9a-f]{64}$/.test(value)

function config(source,settings) {
  if (!settings || Object.keys(settings).some(k=>!['size_mm','fineness','order','profile'].includes(k))) return
  const {size_mm:size,order,fineness,profile=''}=settings
  if (![size,order,fineness].every(x=>typeof x==='number'||typeof x==='string') || String(size).length>32 ||
      !/^(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]{1,3})?$/.test(size) ||
      +size>1e9 || (+size===0 && /[1-9]/.test(String(size).split(/[eE]/)[0])) ||
      !/^[12]$/.test(order) || !/^(10|[1-9])$/.test(fineness) ||
      (profile!=='' && (!generation.has(profile)||+order!==1||+size<=0))) return
  const schema=profile?'step-v'+generation.get(profile)+'-'+profile:'step-v3'
  // Python json.dumps 把整数边长写成浮点数，负指数至少两位。
  const mm=+size>0 && +size<1e-4?(+size).toExponential().replace(/e-(\d)$/,'e-0$1'):
    Number.isInteger(+size)?(+size).toFixed(1):String(+size)
  return `["${schema}", "${gmsh}", "${source}", ${mm}, ${order}, ${fineness}]`
}

export async function findReusable(record,settings) {
  const source=record?.source?.blob_sha256
  if (!digest(source)||!Array.isArray(record.versions)) return -1
  const key=config(source,settings)
  if (!key) return -1
  const expected=await fingerprint(new TextEncoder().encode(key))
  if (record.source?.blob_sha256!==source || config(source,settings)!==key || !Array.isArray(record.versions)) return -1
  // 同一身份对应多份记录时，不能随意挑一个版本并带出其工况。
  const index=record.versions.findIndex(v=>v?.mesh_id===expected)
  if (index<0 || record.versions.findLastIndex(v=>v?.mesh_id===expected)!==index) return -1
  const v=record.versions[index]
  if (v.gmsh_version!==gmsh || !units.has(v.source_unit) || config(source,v.settings)!==key ||
      !digest(v.mesh?.blob_sha256) || !digest(v.topology?.blob_sha256) ||
      v.element_type!==(Number(settings.order)===1?'C3D4':'C3D10') ||
      !Number.isFinite(v.size_mm) || v.size_mm<=0 || (+settings.size_mm && v.size_mm!==+settings.size_mm) ||
      (settings.profile?v.strategy!==settings.profile || v.solids!==2:!automatic.has(v.strategy))) return -1
  return index
}
