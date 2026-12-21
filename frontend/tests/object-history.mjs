import assert from 'node:assert/strict'
import {test} from 'node:test'
import {historyPage} from '../src/v1/object-history.js'

const session = {workspace:'ws', projectId:'project'}
const row = {revision:5, version:2, change:'deleted', sha256:null}
const page = {project_id:'project', system_id:'a +', object_id:'b&c', cursor:2,
  revision:6, history:[row], has_more:true}
const reply = body => Response.json(body,{headers:{'X-VE-Workspace':'ws'}})

test('按对象版本翻页，系统和对象 ID 分别编码，只读查询携带工程身份', async t => {
  t.mock.method(globalThis,'fetch',async (url,opts) => {
    const query=new URL(url,'http://localhost').searchParams
    assert.deepEqual(Object.fromEntries(query),{system_id:'a +',object_id:'b&c',after:'1',limit:'30'})
    assert.equal(opts.headers['X-VE-Project-Id'],'project')
    assert.equal(opts.headers['X-VE-Workspace'],'ws')
    assert.equal(opts.method,undefined)
    return reply(page)
  })
  assert.deepEqual(await historyPage(session,'a +','b&c',1,3),page)
})

test('跨工程、对象、重复版本、倒序保存点和缺失摘要都不能显示', async t => {
  let next
  t.mock.method(globalThis,'fetch',async () => reply(next))
  for (const invalid of [{project_id:'other'},{system_id:'b'},{object_id:'x'},{cursor:3},
    {history:[{...row,change:'updated'}]},{history:[{...row,revision:3}]},{history:[{...row,version:1}]}]) {
    next={...page,...invalid}
    await assert.rejects(historyPage(session,'a +','b&c',1,3),/无法核对/)
  }
  await assert.rejects(historyPage({},'a','b',0),/先保存/)
})
