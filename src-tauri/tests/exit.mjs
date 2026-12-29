// 第 05、09 章。执行宿主真实注入的脚本，覆盖异步保存跨会话和旧回执。
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {test} from 'node:test'
import {runInNewContext} from 'node:vm'
import {setImmediate} from 'node:timers/promises'

const source=await readFile(new URL('../src/save.js',import.meta.url),'utf8')
function desktop() {
  const operations=[]
  const VE={
    s:{nodes:[{id:1},{id:2}]},
    session:{workspace:'a',flush:async()=>{operations.push('project');return true}},
    hasCAD:id=>id===2,flushCAD:async id=>{operations.push(id);return true},
  }
  const window={VE,__veOriginalWorkspace:'a'}
  const document={body:{},querySelector:()=>null}
  const start=()=>{
    runInNewContext(source,{window,document})
    return window.__veSaveAttempt
  }
  return {VE,window,document,operations,start}
}
test('先回读 CAD，等待工程落盘后才能退出',async()=>{
  const {document,operations,start}=desktop()
  const attempt=start()
  assert.equal(attempt.status,'saving')
  assert.equal(document.body.inert,true)
  await setImmediate()
  assert.deepEqual(operations,[2,'project'])
  assert.equal(attempt.status,'saved')
})
test('未应用的弹窗、CAD、CAE 或切换工作区时不触发保存',async()=>{
  const {VE,document,operations,start}=desktop()
  document.querySelector=selector=>selector.startsWith('dialog[open],')
  assert.equal(start().status,'dirty')
  document.querySelector=()=>null
  VE.s.cadDirty=true
  assert.equal(start().status,'dirty')
  VE.s.cadDirty=false
  VE.hasCaeEdits=()=>true
  assert.equal(start().status,'dirty')
  VE.hasCaeEdits=()=>false
  VE.switchingSystem=true
  assert.equal(start().status,'dirty')
  VE.switchingSystem=false
  VE.caeEditLocation=()=>'另一系统'
  assert.equal(start().status,'cae')
  VE.caeEditLocation=()=>''
  VE.hasStaticEdits=()=>true
  assert.equal(start().status,'statics')
  VE.hasStaticEdits=()=>false
  VE.session.workspace='b'
  assert.equal(start().status,'dirty')
  assert.deepEqual(operations,[])
})
test('拒绝失败、异常和过期回执',async()=>{
  const {VE,start,operations,window}=desktop()
  VE.flushCAD=()=>false
  const failed=start()
  await setImmediate()
  assert.equal(failed.status,'cad')
  VE.flushCAD=async()=>{throw Error('写入失败')}
  const error=start()
  await setImmediate()
  assert.equal(error.status,'error')
  const old=Promise.withResolvers()
  VE.flushCAD=()=>old.promise
  start()
  VE.s.cadDirty=true
  start()
  old.resolve(true)
  await setImmediate()
  assert.equal(window.__veSaveAttempt.status,'dirty')
  assert.deepEqual(operations,[])
})
test('等待项目保存期间切换系统必须保留窗口',async()=>{
  const {VE,start}=desktop()
  const saved=Promise.withResolvers()
  VE.session.flush=()=>saved.promise
  const request=start()
  await setImmediate()
  VE.s={nodes:[]}
  saved.resolve(true)
  await setImmediate()
  assert.equal(request.status,'dirty')
})
