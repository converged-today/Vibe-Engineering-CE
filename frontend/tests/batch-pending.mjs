import {test} from 'node:test'
import assert from 'node:assert/strict'
import {pendingBatches} from '../src/v1/batch-pending.js'

const make=()=>({batch_id:crypto.randomUUID(),system_id:'s',targets:[{analysis_id:'stress',case_id:'default'}],
  retry_of:null,plan_sha256:'a'.repeat(64),revision:8})
const session=()=>({workspace:crypto.randomUUID(),projectId:crypto.randomUUID()})
function storage(t){
  const old=Object.getOwnPropertyDescriptor(globalThis,'sessionStorage')
  const map=new Map()
  const mock={getItem:k=>map.get(k)??null,setItem:(k,v)=>map.set(k,v),removeItem:k=>map.delete(k)}
  Object.defineProperty(globalThis,'sessionStorage',{value:mock,configurable:true})
  t.after(()=>{
    if(old)Object.defineProperty(globalThis,'sessionStorage',old)
    else delete globalThis.sessionStorage
  })
  return {map,mock}
}

test('刷新后只保留原批次回查字段，同号异载荷不能替换请求',async t=>{
  const {map}=storage(t),s=session(),pending=pendingBatches(s,'s')
  const row=make(),input={...structuredClone(row),confirmed:true,materials:['private'],grant:'private'}
  input.targets[0].settings={private:true}
  assert.equal(pending.save(input),true)
  input.targets[0].case_id='changed'
  assert.equal(pending.save(row),true)
  assert.equal(pending.save({...row,revision:10}),false)
  assert.deepEqual(JSON.parse([...map.values()][0]),[row])
  pending.read()[0].targets[0].case_id='other'
  const fresh=await import('../src/v1/batch-pending.js?refresh')
  const reopened=fresh.pendingBatches({...s},'s')
  assert.deepEqual(reopened.read(),[row])
  const second={...make(),retry_of:row.batch_id}
  reopened.save(second)
  assert.deepEqual(reopened.read(),[second,row])
  reopened.clear(row.batch_id)
  assert.deepEqual(reopened.read(),[second])
  reopened.clear(second.batch_id)
  assert.equal(map.size,0)
})

test('按工作区、工程和系统隔离，旧会话句柄不能切换写入范围',t=>{
  storage(t)
  const s=session(),original={...s},row=make()
  const pending=pendingBatches(s,'s')
  pending.save(row)
  for(const detached of [pendingBatches({...s,workspace:'x'},'s'),pendingBatches({...s,projectId:'p'},'s'),
    pendingBatches(s,'another'),pendingBatches({...s,projectId:null},'s')]){
    assert.deepEqual(detached.read(),[])
    detached.clear(row.batch_id)
  }
  s.projectId='other'
  assert.deepEqual(pending.read(),[])
  assert.equal(pending.save(row),false)
  pending.clear(row.batch_id)
  assert.deepEqual(pendingBatches(original,'s').read(),[row])
})

test('异常、跨系统、重复工况和夹带执行许可的缓存均不能用于查回',t=>{
  const {map}=storage(t),row=make()
  const pending=pendingBatches(session(),'s')
  pending.save(row)
  const [id]=map.keys()
  for(const bad of ['{','[]','{}','null',' '.repeat(300000),JSON.stringify([row,row])]){
    map.set(id,bad)
    assert.deepEqual(pending.read(),[])
  }
  for(const patch of [{batch_id:'bad'},{retry_of:row.batch_id},{plan_sha256:'A'.repeat(64)},
    {targets:[]},{targets:[null]},{targets:row.targets.concat(row.targets)},
    {targets:[{analysis_id:'a',case_id:' '}]},{revision:0},{revision:1.5},{system_id:'other'}]){
    const bad={...row,...patch}
    map.set(id,JSON.stringify([bad]))
    assert.equal(pending.save(bad),false)
    assert.deepEqual(pending.read(),[])
  }
  map.set(id,JSON.stringify([{...row,confirmed:true},{...row,targets:[{...row.targets[0],grant:true}]},row]))
  assert.deepEqual(pending.read(),[row])
})

test('会话存储权限在保存后撤销，既有请求仍可核对',t=>{
  storage(t)
  const s=session(),row=make()
  pendingBatches(s,'s').save(row)
  Object.defineProperty(globalThis,'sessionStorage',{get(){throw Error('denied')},configurable:true})
  const later=pendingBatches(s,'s')
  assert.deepEqual(later.read(),[row])
  later.clear(row.batch_id)
  assert.deepEqual(later.read(),[])
})

test('存储禁用或配额耗尽后，重开弹窗仍可从内存查回及清除',t=>{
  const {mock}=storage(t),s=session(),row=make(),second=make()
  const pending=pendingBatches(s,'s')
  pending.save(row)
  mock.setItem=mock.removeItem=()=>{throw Error('quota')}
  assert.equal(pending.save(second),true)
  const reopened=pendingBatches(s,'s')
  assert.deepEqual(reopened.read(),[second,row])
  reopened.clear(second.batch_id)
  reopened.clear(row.batch_id)
  assert.deepEqual(pending.read(),[])
  Object.defineProperty(globalThis,'sessionStorage',{get(){throw Error('denied')},configurable:true})
  const other=session()
  assert.equal(pendingBatches(other,'s').save(row),true)
  assert.deepEqual(pendingBatches(other,'s').read(),[row])
  assert.deepEqual(reopened.read(),[])
})
