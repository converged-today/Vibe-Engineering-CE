import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
import test from 'node:test'
import {blobChunks,getBytes,getCAD,verifyCheckpoint} from '../src/v1/portable.js'

const hash=b=>createHash('sha256').update(b).digest('hex')
const size=1024**2, data=Buffer.from('a'.repeat(size-1)+'工程')
const id=hash(data),path='/api/personal/blobs/'+id
const blocks=[data.subarray(0,size),data.subarray(size)]
const headers={'X-VE-Workspace':'w'},plan={sha256:id,snapshot:'a'.repeat(32),size:data.length,
  chunk_size:size,chunk_sha256:blocks.map(hash)}
function manifest(changes={}){
  return Response.json({...plan,...changes},{headers:{...headers,'X-VE-Blob-Manifest':'1'}})
}
function block(i,changes={},bytes=blocks[i]){
  return new Response(bytes,{headers:{...headers,'X-VE-Blob-Snapshot':plan.snapshot,
    'X-VE-Chunk-Index':String(i),'X-VE-Blob-SHA256':id,'X-VE-Chunk-SHA256':plan.chunk_sha256[i],
    'Content-Length':String(blocks[i].length),...changes}})
}
function mock(t,provide){
  return t.mock.method(globalThis,'fetch',async(url,init)=>{
    assert.equal(init.headers['X-VE-Workspace'],'w')
    assert.equal(init.method,'GET')
    if(url===path)assert.equal(init.headers['X-VE-Accept-Manifest'],'1')
    else if(url!==path+'/chunks')assert.equal(init.headers['X-VE-Blob-Snapshot'],plan.snapshot)
    return provide(url)
  })
}

test('按摘要随机读取指定块，分块边界跨中文字符，旧服务仍核对原件',async t=>{
  let legacy=false
  const fetch=mock(t,url=>url===path||url===path+'/chunks'?
    legacy?new Response(data,{headers}):manifest():block(Number(url.at(-1))))
  const file=await blobChunks('w',id)
  assert.equal(file.size,data.byteLength)
  assert.equal(file.count,2)
  assert.deepEqual(Buffer.from(await file.read(1)),blocks[1])
  assert.deepEqual(fetch.mock.calls.map(c=>c.arguments[0]),[path+'/chunks',path+'/chunks/1'])
  for(const index of [-1,2,1.5,'0'])await assert.rejects(file.read(index),/序号/)
  assert.equal(await getCAD('w',id),data.toString())
  legacy=true
  assert.deepEqual(Buffer.from(await getBytes('w',id)),data)
  await assert.rejects(getBytes('w','../'+id),/索引/)
})

test('恢复时同一引用只校验一次，只逐块计算摘要，切换工程阻止后续恢复',async t=>{
  const view={session:{workspace:'w',projectId:'p'}},source=[{blob_sha256:id},{blob_sha256:id}]
  let switched=false
  const digest=crypto.subtle.digest.bind(crypto.subtle)
  const sizes=[]
  t.mock.method(crypto.subtle,'digest',async(algorithm,bytes)=>{
    sizes.push(bytes.byteLength)
    return digest(algorithm,bytes)
  })
  const fetch=mock(t,url=>{
    if(switched)view.session={...view.session}
    return url===path?manifest():block(Number(url.at(-1)))
  })
  await verifyCheckpoint(view,source)
  assert.deepEqual(sizes,blocks.map(b=>b.length))
  assert.equal(fetch.mock.callCount(),3)
  switched=true
  await assert.rejects(verifyCheckpoint(view,source),/已切换/)
})

test('清单超限、丢块、同名异内容、串清单与串工作区均不返回部分数据',async t=>{
  let planResponse=manifest,partResponse=block
  const fetch=mock(t,url=>url===path?planResponse():partResponse(Number(url.at(-1))))
  for(const bad of [{sha256:'b'.repeat(64)},{snapshot:1},{size:0},{size:257*size},{chunk_size:9},{chunk_sha256:[id]}]){
    planResponse=()=>manifest(bad)
    await assert.rejects(getBytes('w',id),/清单/)
  }
  assert.equal(fetch.mock.callCount(),6)
  planResponse=manifest
  for(const bad of [{'X-VE-Workspace':'other'},{'X-VE-Blob-SHA256':'e'.repeat(64)},
    {'X-VE-Chunk-Index':'2'},{'X-VE-Blob-Snapshot':'c'.repeat(32)},
    {'X-VE-Chunk-SHA256':'e'.repeat(64)},{'Content-Length':'123'}]){
    partResponse=i=>block(i,bad)
    await assert.rejects(getBytes('w',id))
  }
  partResponse=i=>i?block(i,{},Buffer.alloc(blocks[i].length)):block(i)
  await assert.rejects(getBytes('w',id),/分块摘要/)
  partResponse=i=>i?Response.json({detail:'缺件'},{status:404}):block(i)
  await assert.rejects(getBytes('w',id),/缺件/)
  partResponse=block
  planResponse=()=>new Response('wrong',{headers})
  await assert.rejects(getBytes('w',id),/文件摘要/)
})
