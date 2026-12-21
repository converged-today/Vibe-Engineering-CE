import assert from 'node:assert/strict'
import {test} from 'node:test'

globalThis.window = {VE: {}}
await import('../src/v1/parts.js')
await import('../src/v1/catalog.js')
const catalog = window.VE.projectCatalog

test('自建系统即使与示例同名，也只有未建模的根对象', () => {
  const state = catalog.seed(['sys1','ICE','直列四缸发动机','A','blank',0,'user'])
  assert.deepEqual(state.nodes, [{id:'engine', name:'直列四缸发动机', type:'assembly', parent:'', rev:''}])
  for (const field of ['threshold','rib','rev','assembly','systemKey']) assert.ok(!(field in state))
  for (const field of ['cadVersions','edges','jobs','runs','messages']) assert.deepEqual(state[field], [])
})

test('旧目录只复位完整匹配的示例，保留自建、恢复副本、收藏和引用', () => {
  const db = catalog.create()
  db.catalog = db.catalog.map(row => row.slice(0, 2))
  db.systems = db.systems.map(row => row.slice(0, 6))
  db.catalog.push(['USER','发动机开发'])
  const user = ['sys1','ICE','直列四缸发动机','U1','gear',1]
  const restored = ['restore1','USER','直列四缸发动机','U2','engine',1]
  db.systems.push(user, restored)
  db.states.sys1 = catalog.seed(user)
  db.states.sys1.edges.push({a:'engine',b:'part1'})
  db.states.sys1.nodes.push({id:'part1',name:'支架',parent:'engine',type:'part',rev:'V1'})
  db.states.restore1 = structuredClone(db.states.ice)
  db.index = 'sys1'
  db.states.ice.memory = '仅限示例'
  db.systems[0][5] = 0
  const untouched = structuredClone({user:db.states.sys1, copy:db.states.restore1})
  const current = db.states.sys1, released = []
  const ids = catalog.reset(db, state => released.push(state.memory))
  assert.deepEqual(ids, ['ice','edu','bat','th','pm'])
  assert.deepEqual(released, ['仅限示例'])
  assert.equal(db.systems[0][5], 1)
  assert.equal(db.states.ice, undefined)
  assert.equal(db.catalog.at(-1)[2], 'user')
  assert.deepEqual(user.slice(5), [1,'user'])
  assert.deepEqual(restored.slice(5), [1,'restored'])
  assert.equal(db.states[db.index], current)
  assert.deepEqual({user:db.states.sys1, copy:db.states.restore1}, untouched)
  const saved = JSON.stringify(db)
  catalog.identify(db)
  assert.equal(JSON.stringify(db), saved)
})

test('重置当前样例时恢复内置设计，冲突身份和离线恢复不重置', () => {
  const db = catalog.create()
  db.states.ice.rib = 9
  catalog.reset(db)
  assert.equal(db.states.ice.rib, 4)
  assert.ok(db.states.ice.nodes.some(n => n.id === 'block'))
  db.states.ice.recoveredFrom = {revision:2}
  db.systems[1][3] = 'U1'
  db.catalog[2][2] = 'user'
  assert.deepEqual(catalog.reset(db), ['bat','pm'])
  assert.equal(db.systems[0][6], 'restored')
  assert.equal(db.systems[1][6], 'user')
  assert.equal(db.systems[3][6], 'user')
  const migrated = {catalog:[['P-123456789abc','离线恢复']], systems:[['restore1','P-123456789abc','副本','X','engine',0]], states:{restore1:db.states.ice}, index:'restore1'}
  assert.deepEqual(catalog.reset(migrated), [])
  assert.equal(migrated.catalog[0][2], 'restored')
  assert.equal(migrated.states.restore1, db.states.ice)
})

test('自建系统的分析不会套用发动机演示公式', async () => {
  const state = catalog.seed(['sys1','A','支架','A1','blank',0,'user'])
  const analysis = {id:'ana1', name:'模态', type:'analysis', kind:'模态分析', value:'', rev:'V1'}
  state.nodes.push(analysis)
  const view = window.VE
  Object.assign(view, {
    s:state, actions:{}, node:id=>state.nodes.find(n=>n.id===id),
    date:()=>'2026/01/01', uid:key=>key, close(){}, render(){},
  })
  await import('../src/v1/jobs.js')
  view.run(analysis.id)
  assert.equal(state.jobs[0].status, 'blocked')
  assert.equal(state.jobs[0].output, '')
  assert.equal(analysis.value, '')
  assert.deepEqual(state.runs, [])
})
