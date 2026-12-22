import assert from 'node:assert/strict'
import {test} from 'node:test'
import {readMedia,reconnect} from '../src/v1/archive-media.js'
import {openSession} from '../src/v1/session.js'
import {fingerprint} from '../src/v1/portable.js'

const scope={workspace:'test',projectId:'project',revision:7}
const headers={'X-VE-Workspace':scope.workspace,'X-VE-Project-Id':scope.projectId}
const identity={project_id:scope.projectId,revision:7}
const file=new File(['old'],'副本.txt')
const original={filename:'同名.txt',bytes:3,version:2,sha256:await fingerprint(await file.arrayBuffer()),
  document_id:'d',system_id:'s',source_id:'d',role:'version',status:'offline',record_sha256:'a'.repeat(64)}
const manifest={...identity,offset:0,has_more:false,records:[original]}
const active=()=>true

test('受损保存点保留恢复身份且不进入工作台',async t=>{
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    assert.equal(url,'/api/personal/session')
    assert.equal(options.method,undefined)
    return Response.json({revision:7,state:{}},{headers:{...headers,'X-VE-CAD-Damaged':'1'}})
  })
  await assert.rejects(openSession({}),error=>{
    assert.deepEqual(error.archiveScope,scope)
    return true
  })
})

test('只上传明确选择且完整核对的原始字节，拒绝同名错误原件',async t=>{
  let calls=0
  t.mock.method(globalThis,'fetch',async(url,options)=>{
    calls++
    assert.equal(options.headers['X-VE-Project-Id'],scope.projectId)
    assert.equal(options.headers['X-VE-Workspace'],scope.workspace)
    if(options.method==='GET'){
      assert.equal(url,'/api/personal/archive-media/7?offset=0')
      return Response.json(manifest,{headers})
    }
    assert.equal(url,'/api/personal/archive-media/7/'+original.record_sha256)
    assert.equal(options.method,'PUT')
    assert.equal(options.headers['Content-Type'],'application/octet-stream')
    assert.deepEqual(options.body,await file.arrayBuffer())
    return Response.json({...identity,...original,status:'available'},{headers})
  })
  const {records:[row]}=await readMedia(scope,0,active)
  await assert.rejects(reconnect(scope,row,new File(['new'],row.filename),active),/摘要不符/)
  await assert.rejects(reconnect(scope,row,new File(['xx'],row.filename),active),/长度不符/)
  for(const status of ['disconnected','damaged','available']){
    await assert.rejects(reconnect(scope,{...row,status},file,active),/重新选择/)
  }
  let current=true
  await assert.rejects(reconnect(scope,row,{size:3,async arrayBuffer(){
    current=false
    return file.arrayBuffer()
  }},()=>current),/工程已切换/)
  assert.equal(calls,1)
  await reconnect(scope,row,file,active)
  assert.equal(calls,2)
})

test('跨工程、跨修订、重号、错配回执及迟到响应均拒绝',async t=>{
  let reply,current=true
  t.mock.method(globalThis,'fetch',async()=>reply)
  for(const edit of [{revision:8},{offset:1},{project_id:'other'},{records:[original,original]},
    {records:[{...original,status:'unknown'}]},{records:[{...original,sha256:''}]}]){
    reply=Response.json({...manifest,...edit},{headers})
    await assert.rejects(readMedia(scope,0,active))
  }
  for(const edit of [{revision:8},{version:3},{document_id:'e'},{role:'report'},{record_sha256:'b'.repeat(64)},{sha256:'c'.repeat(64)}]){
    reply=Response.json({...identity,...original,status:'available',...edit},{headers})
    await assert.rejects(reconnect(scope,original,file,active))
  }
  reply=Response.json(manifest,{headers:{...headers,'X-VE-Workspace':'other'}})
  await assert.rejects(readMedia(scope,0,active),/工作区已切换/)
  reply={ok:true,headers:new Headers(headers),json:async()=>{current=false;return manifest}}
  await assert.rejects(readMedia(scope,0,()=>current),/工作区已切换/)
})
