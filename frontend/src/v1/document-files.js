// 第 06、08 章。持久化的外链只有文件身份，不包含设备路径或本次选择的读取权限。
import {fingerprint,getBytes,putBytes} from './portable.js'

const memory=new WeakMap()
const types={
  pdf:['pdf','application/pdf'],png:['image','image/png'],jpg:['image','image/jpeg'],jpeg:['image','image/jpeg'],
  csv:['csv','text/csv'],md:['md','text/markdown'],txt:['md','text/plain'],
}
export const accept=Object.keys(types).map(k=>'.'+k).join(',')
export const isFile=d=>d?.kind==='attachment'||d?.kind==='external'
export const atVersion=(doc,v)=>!doc?undefined:v==null||doc.version===v?doc:doc.versions?.find(item=>item.version===v)
export const located=d=>memory.has(d)
export const disconnect=d=>memory.delete(d)
const validHash=value=>typeof value==='string'&&/^[0-9a-f]{64}$/.test(value)
const fileType=name=>typeof name==='string'&&name.includes('.')&&!/[<>\\/:\u0000-\u001f]/.test(name)&&types[name.split('.').pop().toLowerCase()]

function verify(bytes,kind,mime){
  const head=new Uint8Array(bytes,0,Math.min(bytes.byteLength,8))
  const starts=prefix=>prefix.every((v,i)=>head[i]===v)
  if(!head.length||kind==='pdf'&&!starts([37,80,68,70,45])||
    kind==='image'&&!(mime==='image/png'?starts([137,80,78,71,13,10,26,10]):starts([255,216,255])))
    throw Error('文件内容与声明类型不符。')
  if(kind==='md'||kind==='csv'){
    if(bytes.byteLength>2*1024*1024)throw Error('文字附件预览支持 2 MiB 以内的 UTF-8 文件。')
    try{
      const text=new TextDecoder('utf-8',{fatal:true}).decode(bytes)
      if(!text.includes('\0'))return text
    }catch{ /* 统一报告不支持的文本编码 */ }
    throw Error('请使用 UTF-8 文本文件。')
  }
}

export async function inspectFile(file){
  const type=fileType(file.name)
  if(!Array.isArray(type))throw Error('请选择 Markdown、TXT、CSV、PNG、JPEG 或 PDF 文件。')
  if(!file.size||file.size>16*1024*1024)throw Error('请选择不超过 16 MiB 的非空附件。')
  const [attachmentKind,mime]=type,data=await file.arrayBuffer()
  if(data.byteLength!==file.size)throw Error('文件大小已变化，请重新选择。')
  verify(data,attachmentKind,mime)
  return {data,meta:{attachmentKind,mime,filename:file.name,hash:await fingerprint(data),bytes:file.size}}
}

export async function importAttachment(workspace,file,external=false,version=1){
  const {data,meta}=await inspectFile(file)
  const entry={...meta,version,at:new Date().toISOString(),kind:external?'external':'attachment'}
  if(external)memory.set(entry,file)
  else entry.source=await putBytes(workspace,data)
  return entry
}

export async function relocate(entry,file,oldName){
  if(entry.kind!=='external')throw Error('仅外部引用可重新定位。')
  const {meta}=await inspectFile(file)
  if(entry.hash!==meta.hash||entry.bytes!==meta.bytes||entry.attachmentKind!==meta.attachmentKind){
    memory.delete(entry)
    entry.mismatch=true
    throw Error('所选文件内容已变化。保留原引用，请重新定位或导入新修订。')
  }
  const filename=entry.filename||oldName||meta.filename
  const type=fileType(filename)
  if(!type||type[0]!==entry.attachmentKind)throw Error('原件登记类型不符，请导入新修订。')
  memory.set(entry,file)
  entry.mismatch=false
  entry.filename=filename
  entry.at??=new Date().toISOString()
  entry.locatedName=meta.filename
  entry.mime=type[1]
}

export function metadata(d,name=d.filename){
  const {version,kind,attachmentKind,mime,filename,hash,bytes,at,source}=d
  return {version,kind,attachmentKind,mime:mime||fileType(name||'')?.[1],filename:filename||name,hash,bytes,at,
    ...(kind==='attachment'&&source?{source:{blob_sha256:source.blob_sha256}}:{})}
}

export function replaceAttachment(d,name,next){
  if(!isFile(d)||next.version!==d.version+1)throw Error('资料已换版，请重新核对。')
  if(d.hash===next.hash&&d.attachmentKind===next.attachmentKind)throw Error('文件内容与当前修订相同。')
  const previous=metadata(d,name)
  if(memory.has(d))memory.set(previous,memory.get(d))
  ;(d.versions??=[]).unshift(previous)
  for(const k of ['source','locatedName','mismatch'])delete d[k]
  memory.delete(d)
  Object.assign(d,next)
  if(memory.has(next))memory.set(d,memory.get(next))
}

export function reference(d,id,name,follow=false){
  const stored={id,follow}
  return follow?stored:{...stored,version:d.version,hash:d.hash,filename:d.filename||name}
}

export function resolveReferences(d,lookup){
  if(d.locked)return (d.evidence?.attachments||[]).filter(isFile)
  const refs=[...(d.attachments||[])]
  if(d.origin?.hash)refs.push({...d.origin,origin:true})
  return refs.map(ref=>{
    const found=lookup(ref.id),file=atVersion(found?.doc,ref.follow?null:ref.version)
    if(!isFile(file)||!ref.follow&&(file.hash!==ref.hash||file.version!==ref.version))
      return {id:ref.id,filename:ref.filename||ref.id,version:ref.version,missing:true}
    return {id:ref.id,follow:!!ref.follow,...metadata(file,found.name),
      ...(ref.origin?{origin:true,page:ref.page,line:ref.line}:{})}
  })
}

export async function readAttachment(workspace,entry){
  if(!isFile(entry)||!validHash(entry.hash))throw Error('缺少可核验的附件修订。')
  const type=fileType(entry.filename)
  if(!Array.isArray(type)||type[0]!==entry.attachmentKind||type[1]!==entry.mime||
    !Number.isSafeInteger(entry.bytes)||entry.bytes<1||entry.bytes>16*1024*1024)
    throw Error('附件登记的类型或长度不符，请核对原件。')
  let data
  if(entry.kind==='external'){
    const file=memory.get(entry)
    if(!file)throw Error(entry.mismatch?'所选文件内容已变化，请重新定位。':'外部原件未连接，请重新定位并核对摘要。')
    try{data=await file.arrayBuffer()}catch{
      memory.delete(entry)
      throw Error('无法读取外部原件，文件可能已移动或权限发生变化。请重新定位。')
    }
    if(memory.get(entry)!==file||await fingerprint(data)!==entry.hash)throw Error('外部原件或引用发生变化，请重新定位。')
  }else{
    if(entry.source?.blob_sha256!==entry.hash)throw Error('附件索引与登记摘要不一致。')
    try{data=await getBytes(workspace,entry.hash)}
    catch{throw Error('受管原件缺失或摘要不符，无法读取此修订。')}
  }
  if(data.byteLength!==entry.bytes)throw Error('附件长度与登记记录不符。')
  return {data,text:verify(data,entry.attachmentKind,entry.mime)}
}

// 固定时显式收存外链。回看只按原始摘要读受管副本，绝不取同名文件或最新修订。
export async function freezeFiles(workspace,refs,resolve,active){
  const result=[]
  for(const item of refs){
    const entry=resolve(item)
    if(!entry||item.missing||entry.hash!==item.hash||entry.version!==item.version)throw Error('附件修订已失效，请核对引用。')
    const {data}=await readAttachment(workspace,entry)
    if(!active())throw Error('来源已变化，请重新打开预览。')
    const source=item.kind==='external'?await putBytes(workspace,data):item.source
    if(source?.blob_sha256!==item.hash)throw Error('无法核对归档附件。')
    result.push({...item,kind:'attachment',source,follow:false,fromExternal:item.kind==='external'})
  }
  return result
}
