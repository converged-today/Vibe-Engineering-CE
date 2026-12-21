'use strict'
// AC-039。隔离示例工作区，仅推进浏览器内的演示时钟。
const assert=require('node:assert/strict')
const {scenario}=require('./v1-geometry.cjs')

scenario('job-paths',async({page,act,shot,flush})=>{
  await page.addInitScript(()=>{
    const native=window.setInterval
    window.setInterval=(fn,delay,...args)=>{
      if(delay!==930)return native(fn,delay,...args)
      window.demoTicks=count=>{for(let i=0;i<count;i++)fn()}
      return 0
    }
  })
  await page.reload()
  await page.waitForFunction(()=>window.VE?.s&&window.demoTicks)
  await act('projects')
  await act('sys:ice')
  const jobs=()=>page.evaluate(()=>VE.s.jobs.map(({id,node,status,stage,deps,run,received,reads})=>({id,node,status,stage,deps,run,received,reads})))
  const tick=count=>page.evaluate(n=>window.demoTicks(n),count)
  // 与画布走同一端口校验和保存事务。取消预览时不能留下绑定或失效标记。
  await flush()
  const connect=(a,b)=>page.evaluate(([a,b])=>VE.connectFlow(a,b),[a,b])
  const dialog=page.locator('#vedlg')
  const snapshot=()=>page.evaluate(()=>JSON.stringify([VE.s.edges,VE.node('req1'),VE.node('engVerification')]))
  const before=await snapshot()
  await connect('modal','req1')
  await dialog.locator('[name="fl-kind"][value=data]').check()
  await dialog.locator('[data-flcancel]').click()
  assert.equal(await snapshot(),before)
  for(const [a,b] of [['modal','req1'],['req1','engVerification']]){
    await connect(a,b)
    await dialog.locator('[name="fl-kind"][value=data]').check()
    await dialog.locator('[data-flok]').click()
    await dialog.locator('[data-flok]').waitFor({state:'hidden'})
  }
  const rows=await page.evaluate(()=>{
    VE.s.paused=true
    VE.node('modal').value=''
    VE.node('modal').cases[0].value=''
    VE.runTo('doc1')
    VE.runTo('engVerification')
    VE.runTo('engVerification')
    return Object.fromEntries(VE.s.jobs.map(j=>[j.node,j.id]))
  })
  assert.equal((await jobs()).length,4)
  assert.deepEqual((await jobs()).find(x=>x.node==='req1').deps,[rows.modal])
  await act('canceljob:'+rows.engVerification)
  const impact=await dialog.locator('[data-demo-impact]').innerText()
  for(const key of ['modal','engVerification','req1'])assert.ok(impact.includes(rows[key]))
  assert.match(impact,/继续执行/)
  await shot('impact')
  await dialog.locator('[data-demo-cancel]').click()
  const pending=await jobs()
  assert.equal(pending.find(x=>x.id===rows.modal).status,'queued')
  assert.equal(pending.find(x=>x.id===rows.req1).status,'canceled')
  assert.equal(pending.find(x=>x.id===rows.engVerification).status,'canceled')
  await act('pause')
  await tick(25)
  const done=await jobs()
  const upstream=done.find(x=>x.id===rows.modal)
  assert.equal(upstream.status,'done')
  assert.ok(upstream.run)
  assert.equal(done.find(x=>x.id===rows.doc1).received[0].run,upstream.run)
  await page.evaluate(()=>{
    VE.runTo('doc1')
    VE.run('modal')
    VE.s.jobs.find(j=>j.node==='modal').fail=true
    VE.runTo('engVerification')
    VE.run('stress')
  })
  const verified=(await jobs()).find(x=>x.node==='doc1')
  assert.equal(verified.reads[0].run,upstream.run)
  await tick(30)
  const records=await jobs()
  assert.equal(records.find(x=>x.node==='modal').status,'failed')
  assert.equal(records.find(x=>x.node==='stress').status,'done')
  const blocked=records.find(x=>x.node==='engVerification')
  assert.equal(blocked.status,'blocked')
  assert.equal(blocked.received,undefined)
  assert.match(blocked.stage,/缺少上游/)
  await act('monitor:'+blocked.id)
  assert.match(await dialog.innerText(),/缺少上游/)
  await shot('blocked')
  await flush()
  console.log('PASS AC-039 演示共享上游与取消范围，保留其他消费者，失败不取旧值')
},0).catch(error=>{console.error(error);process.exitCode=1})
