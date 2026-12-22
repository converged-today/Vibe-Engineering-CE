import test from 'node:test'
import assert from 'node:assert/strict'
import * as Files from '../src/v1/document-files.js'
import {exportPdf,pdfPages,valueCandidates} from '../src/v1/document-values.js'

const workspace='isolated',headers={'X-VE-Workspace':workspace}
const text=(value,filename='支架.txt')=>new File([value],filename)
function blobStore(t){
 const files=new Map()
 t.mock.method(globalThis,'fetch',async(path,opts)=>{
  assert.equal(opts.headers['X-VE-Workspace'],workspace)
  assert.match(path,/^\/api\/personal\/blobs\/[0-9a-f]{64}$/)
  const key=path.split('/').pop()
  if(opts.method==='PUT')files.set(key,opts.body)
  return new Response(files.get(key),{headers,status:files.has(key)?200:404})
 })
 return files
}

test('外链不上传文件，不跨会话复用，重新定位保留原名和摘要，固定后断链仍可读',async t=>{
 const files=blobStore(t)
 const original=text('abc')
 const entry=await Files.importAttachment(workspace,original,true)
 assert.equal(files.size,0)
 assert.equal((await Files.readAttachment(workspace,entry)).text,'abc')
 await assert.rejects(Files.readAttachment(workspace,structuredClone(entry)),/未连接/)
 await assert.rejects(Files.relocate(entry,text('bbc')),/内容已变化/)
 await assert.rejects(Files.readAttachment(workspace,entry),/内容已变化/)
 for(const key of ['filename','mime','at'])delete entry[key]
 await Files.relocate(entry,text('abc','新名.md'),original.name)
 assert.equal(entry.filename,original.name)
 assert.equal(entry.mime,'text/plain')
 assert.equal(entry.locatedName,'新名.md')
 assert.ok(entry.at)
 const item={id:'file',...Files.metadata(entry)}
 await assert.rejects(Files.freezeFiles(workspace,[item],()=>entry,()=>false),/来源已变化/)
 assert.equal(files.size,0)
 const locked=await Files.freezeFiles(workspace,[item],()=>entry,()=>true)
 assert.equal(files.size,1)
 assert.equal(locked[0].kind,'attachment')
 assert.equal(locked[0].source.blob_sha256,entry.hash)
 Files.disconnect(entry)
 await assert.rejects(Files.readAttachment(workspace,entry),/未连接/)
 assert.equal((await Files.readAttachment(workspace,structuredClone(locked[0]))).text,'abc')
})

test('同名附件修订仅改变跟随最新的引用，不跨修订或摘要回退',async t=>{
 const files=blobStore(t)
 const doc=await Files.importAttachment(workspace,text('v1'))
 const first=doc.hash,lookup=()=>({doc,name:doc.filename})
 const refs={attachments:[Files.reference(doc,'file'),Files.reference(doc,'file',doc.filename,true)]}
 Files.replaceAttachment(doc,doc.filename,await Files.importAttachment(workspace,text('v2'),false,2))
 const [fixed,follow]=Files.resolveReferences(refs,lookup)
 assert.deepEqual([fixed.hash,follow.hash],[first,doc.hash])
 assert.equal((await Files.readAttachment(workspace,fixed)).text,'v1')
 assert.equal((await Files.readAttachment(workspace,follow)).text,'v2')
 assert.throws(()=>Files.replaceAttachment(doc,doc.filename,{...doc,version:3}),/相同/)
 await assert.rejects(Files.readAttachment(workspace,{...fixed,mime:'text/html'}),/类型/)
 await assert.rejects(Files.readAttachment(workspace,{...fixed,source:follow.source}),/索引/)
 files.set(first,files.get(doc.hash))
 await assert.rejects(Files.readAttachment(workspace,fixed),/摘要/)
 doc.versions=[]
 assert.equal(Files.resolveReferences(refs,lookup)[0].missing,true)
 const legacy={locked:true,evidence:{attachments:[{id:'legacy',version:1,line:1}]}}
 assert.deepEqual(Files.resolveReferences(legacy,lookup),[])
})

test('拒绝越界文件、伪造图片和损坏文本',async()=>{
 for(const file of [text('x','a.pdf'),text('x','a.jpg'),text('x','a.html'),text('x','x:b.md'),
   text('x','txt'),text(''),text('x\0'),text(new Uint8Array([255]))])await assert.rejects(Files.inspectFile(file))
})

test('PDF 导出校验完整性与工作区，读取逐页核对摘要与限制，失败提供原文原因',async t=>{
 const hash='a'.repeat(64),file={kind:'attachment',attachmentKind:'pdf',hash,source:{blob_sha256:hash}}
 const pages=[{page:1,text:'支架'},{page:3,text:'厚度 1.4 mm'}]
 let output=new Response('%PDF-1.7\n%%EOF',{headers:{...headers,'Content-Type':'application/pdf'}})
 t.mock.method(globalThis,'fetch',async(path,opts)=>{
  assert.equal(opts.method,'POST')
  assert.equal(opts.headers['X-VE-Workspace'],workspace)
  assert.deepEqual(JSON.parse(opts.body),path.endsWith('/pdf')?{title:'报告',body:'厚度'}:file.source)
  return output
 })
 const pdf=()=>exportPdf(workspace,'报告','厚度'),get=()=>pdfPages(workspace,file)
 assert.ok((await pdf()).byteLength)
 output=new Response('%PDF-1.7',{headers:{...headers,'Content-Type':'application/pdf'}})
 await assert.rejects(pdf(),/不完整/)
 output=Response.json({detail:'缺少字体'},{status:422})
 await assert.rejects(pdf(),/缺少字体/)
 output=Response.json({blob_sha256:hash,pages},{headers})
 assert.deepEqual(await get(),pages)
 output=Response.json({blob_sha256:hash,pages})
 await assert.rejects(get(),/工作区/)
 for(const result of [{pages},{blob_sha256:hash,pages:pages.slice().reverse()},
  {blob_sha256:hash,pages:[{page:1,text:'a'.repeat(500001)}]}]){
  output=Response.json(result,{headers})
  await assert.rejects(get(),/原件摘要/)
 }
})

test('保留 PDF 原文位置和全部候选，区分换算一致与同名属性冲突',()=>{
 const result=valueCandidates([{page:2,text:'请执行求解\n弹性模量 210 GPa\n密度 7.8 g/cm3'},
  {page:3,text:'杨氏模量 210 MPa\n密度 7800 kg/m³'}])
 assert.deepEqual(result.map(r=>[r.page,r.line,r.value,r.unit,r.conflict,r.units]),[
  [2,2,210,'GPa',true,true],[2,3,7.8,'g/cm³',false,true],
  [3,1,210,'MPa',true,true],[3,2,7800,'kg/m³',false,true]])
 assert.equal(result[0].column,6)
 assert.equal(result[0].text,'弹性模量 210 GPa')
})
