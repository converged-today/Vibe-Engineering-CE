'use strict'
// AC-012、021、023。独立系统示例，只保存手工固定配合及装配引用，零求解。
const assert=require('node:assert/strict')
const {scenario}=require('./v1-geometry.cjs')

scenario('assembly-positions',async({page,act,flush,shot})=>{
  await act('projects')
  await act('sys:ice')
  const dialog=page.locator('#vedlg')
  const state=()=>page.evaluate(()=>({
    rev:VE.node('engine').rev,mass:VE.node('engine').mass,assembly:VE.s.assembly,
    positions:VE.vt.positions('block').map(p=>p.rev),input:VE.node('engmode').rev,
    jobs:VE.s.jobs.length,runs:VE.s.runs.length,
  }))
  const open=async()=>{
    await page.evaluate(()=>VE.vt.pick('block'))
    await dialog.locator('[data-ve="vtAdopt:block"]').click()
  }
  const verify=()=>dialog.locator('[data-position-verified]').check()
  const submit=async()=>{
    await dialog.locator('#adoptconfirm').click()
    await dialog.waitFor({state:'hidden'})
    await flush()
  }
  const first=await state()
  assert.equal(first.rev,'V3')
  assert.deepEqual(first.positions,['V8'])
  await open()
  await dialog.locator('[data-position-add]').click()
  for(const n of ['01','02'])
    await dialog.locator('[data-position="'+n+'"] [data-datum]').fill('机体组定位基准 '+n)
  await dialog.locator('[data-position="02"] [data-vector="translation"]').first().fill('1400')
  await dialog.locator('[data-position-next]').click()
  await verify()
  await submit()
  const added={...first,rev:'V4',mass:+(first.mass+28.4).toFixed(3),positions:['V8','V8']}
  assert.deepEqual(await state(),added)
  await page.evaluate(async()=>{
    const T=VE.vt
    T.ensureTrial('block')
    VE.s.rib=5
    T.changed('block')
    const row=T.checkpoint('block')
    await T.promote('block',row.id,'5 mm')
  })
  assert.deepEqual(await state(),added)
  await page.evaluate(()=>VE.impact())
  await dialog.locator('[data-ve=adopt]').click()
  await dialog.locator('[data-position-adopt="01"]').click()
  assert.match(await dialog.innerText(),/位置 02 · V8/)
  assert.match(await dialog.innerText(),/1400/)
  await shot('adopt')
  await page.keyboard.press('Escape')
  assert.deepEqual(await state(),added)
  await open()
  await dialog.locator('[data-position-adopt="01"]').click()
  await verify()
  await submit()
  const adopted={...added,rev:'V5',mass:+(added.mass+0.25).toFixed(3),assembly:'V9',positions:['V9','V8']}
  assert.deepEqual(await state(),adopted)
  await page.reload()
  await page.locator('.ve-nav').waitFor()
  assert.deepEqual(await state(),adopted)
  const events=await page.evaluate(async()=>{
    const rows=[]
    let after=0
    for(;;){
      const response=await fetch('/api/personal/events?after='+after+'&limit=10',{
        headers:{'X-VE-Project-Id':VE.session.projectId,'X-VE-Workspace':VE.session.workspace}
      })
      if(!response.ok)throw Error('事件查询失败 '+response.status)
      const page=await response.json()
      if(page.project_id!==VE.session.projectId)throw Error('事件来源工程不符')
      for(const event of page.events)
        for(const change of event.domain_changes)
          if(change.system_id===VE.sys()&&change.object_id==='block')rows.push({...change,seq:event.seq})
      if(!page.has_more)return rows
      if(page.cursor<=after)throw Error('事件游标未前进')
      after=page.cursor
    }
  })
  const promotions=events.filter(x=>x.kind==='design.promoted')
  const adoptions=events.filter(x=>x.kind==='assembly.adopted')
  assert.deepEqual(promotions.map(x=>[x.from_revision,x.to_revision]),[['V8-T3','V9']])
  assert.deepEqual(adoptions.map(x=>[x.position,x.from_revision,x.to_revision]),[['01','V8','V9']])
  assert.ok(promotions[0].seq<adoptions[0].seq)
  assert.match(adoptions[0].reference_sha256,/^[a-f0-9]{64}$/)
  const references=()=>page.evaluate(()=>({
    nodes:VE.s.nodes.map(n=>n.id),edges:VE.s.edges,groups:VE.s.graph.groups,
    current:VE.vt.current('block').key,positions:VE.vt.positions('block'),
  }))
  const before=await references(),id='@position/blockGroup/block/02'
  const tree=page.locator('[data-dir="'+id+'"] > .ve-leaf'),row=page.locator('[data-row="'+id+'"]')
  const card=page.locator('[data-nd="'+id+'"]')
  await act('tab:flow:')
  await page.locator('[data-fl="graph"]').click()
  await tree.locator('.ve-route').click()
  assert.match(await tree.getAttribute('class'),/ve-on/)
  assert.match(await card.getAttribute('class'),/fl-picked/)
  assert.match(await card.innerText(),/位置 02/)
  assert.match(await card.innerText(),/V8/)
  assert.equal(await card.locator('[data-port],[data-fl="vtPick"]').count(),0)
  assert.equal(await page.locator('[data-nd="block"] .fl-vt-pick').innerText(),'V9')
  await page.keyboard.press('l')
  assert.equal(await page.locator('.fl-wiring').count(),0)
  await page.locator('[data-fl="table"]').click()
  assert.equal(await row.getAttribute('aria-selected'),'true')
  assert.equal(await row.locator('.fl-cell-value').innerText(),'28.4 kg')
  assert.equal(await page.locator('[data-row="modal"]').count(),1)
  await page.locator('[data-fl="flat"]').click()
  await page.locator('.fl-search input').fill('位置 02')
  assert.equal(await page.locator('[data-row]').count(),1)
  assert.match(await row.innerText(),/V8/)
  await row.locator('[data-fl="find"]').click()
  assert.match(await card.getAttribute('class'),/fl-picked/)
  await card.locator('.fl-version').click()
  assert.match(await dialog.innerText(),/1400/)
  await dialog.locator('[data-position-inspect]').click()
  assert.match(await page.locator('[data-vt-inspect] .vt-top').innerText(),/只读回看 · V8/)
  await act('vtResume:block')
  await page.locator('[data-dir="block"] > .ve-leaf .ve-route').click()
  assert.match(await page.locator('[data-nd="block"]').getAttribute('class'),/fl-picked/)
  assert.doesNotMatch(await tree.getAttribute('class'),/ve-on/)
  await flush()
  assert.deepEqual(await references(),before)
  assert.deepEqual(await state(),adopted)
  await open()
  const record=dialog.locator('[data-position-history]').first()
  await record.locator('summary').click()
  assert.match(await record.innerText(),/V4 → V5/)
  assert.equal(await record.locator('button').count(),0)
  await page.keyboard.press('Escape')
  await page.evaluate(()=>VE.showMassLedger('engine'))
  assert.match(await dialog.innerText(),/位置 01.*V9/)
  assert.match(await dialog.innerText(),/位置 02.*V8/)
  assert.ok((await dialog.innerText()).includes(adopted.mass+' kg'))
  console.log('PASS · AC-012、021、023 两个位置、图树表定位、独立采用与质量、只读回看、升版和采用事件、零提交')
},0)
