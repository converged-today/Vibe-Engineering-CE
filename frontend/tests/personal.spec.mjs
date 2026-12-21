import { expect, test } from '@playwright/test'

test('V1 项目中心按系统身份保存同名工程，重开后依然独立', async ({page}) => {
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  await page.goto('/')
  const action = key => page.locator('[data-ve="' + key + '"]').first().click()
  const flush = async () => expect(await page.evaluate(() => VE.session.flush())).toBe(true)
  await expect(page.getByRole('button', {name:'VibeFlow', exact:true})).toBeVisible()
  await expect(page.locator('body')).not.toContainText(/提案|审批|合入|优化试验/)
  await flush()
  await action('projects')
  await action('newproj')
  await page.locator('#vname').fill('联调样件')
  await page.locator('#vcode').fill('V1LAB')
  await page.locator('#vcreate').click()
  const ids = []
  await action('newproj')
  await page.locator('#vname').fill('联调工装')
  await page.locator('#vcode').fill('V1TOOLS')
  await page.locator('#vcreate').click()
  for (const [project,code,part] of [['V1LAB','BRACKET-A','底板'], ['V1TOOLS','BRACKET-B','顶板']]) {
    await action('newsys')
    await page.locator('#vowner').selectOption(project)
    await page.locator('#vname').fill('同名支架')
    await page.locator('#vcode').fill(code)
    await page.locator('#vcreate').click()
    await expect(page.locator('.fl-vt-rail')).toContainText('尚无模型')
    await expect(page.locator('.fl-world img')).toHaveCount(0)
    await expect(page.locator('body')).not.toContainText(/气缸体|加强筋|620 Hz|V8/)
    expect(await page.evaluate(() => {
      const {nodes,cadVersions,runs,jobs,threshold,cadLedger} = VE.s
      return [nodes.length,nodes[0].name,nodes[0].rev,cadVersions,runs,jobs,threshold??null,cadLedger]
    })).toEqual([1,'同名支架','',[],[],[],null,{}])
    await page.locator('.fl-vt-rail [data-ve="add"]').click()
    await page.locator('#nname').fill(part)
    await page.locator('#nconfirm').click()
    await flush()
    ids.push(await page.evaluate(() => VE.sys()))
    await action('projects')
  }
  expect(new Set(ids).size).toBe(2)
  await action('star:' + ids[0])
  await flush()
  await action('scope:*')
  await expect(page.locator('[data-ve="sys:'+ids[0]+'"]')).toBeVisible()
  await expect(page.locator('[data-ve="sys:'+ids[1]+'"]')).toHaveCount(0)
  await action('sys:' + ids[0])
  await page.evaluate(() => {location.hash='table'})
  await expect(page.locator('.fl-rows')).toContainText('底板')
  await action('help')
  await action('wantreset')
  await action('reset')
  await flush()
  await page.reload()
  await expect(page.locator('.ve-tab.ve-on')).toContainText('VibeFlow')
  await expect(page.locator('.fl-rows')).toContainText('底板')
  expect(await page.evaluate(() => VE.sys())).toBe(ids[0])
  await action('projects')
  await action('scope:*')
  await expect(page.locator('[data-ve="sys:'+ids[0]+'"]')).toContainText('自建系统')
  await action('scope:')
  await page.locator('#pquery').fill('BRACKET-B')
  await expect(page.locator('.ve-pcard:visible')).toHaveCount(1)
  await action('sys:' + ids[1])
  await flush()
  expect(await page.evaluate(() => VE.sys())).toBe(ids[1])
  expect(await page.evaluate(() => VE.s.nodes.map(n => n.name))).toEqual(['同名支架','顶板'])
  await page.reload()
  await expect(page.locator('.fl-world')).toContainText('顶板')
  expect(await page.evaluate(() => VE.sys())).toBe(ids[1])
  await page.evaluate(()=>VE.newAnalysis('engine'))
  await page.locator('#amake').click()
  await expect(page.locator('[data-unmapped]')).toContainText('尚未映射几何')
  await expect(page.locator('.s-canvas canvas')).toHaveCount(0)
  expect(await page.evaluate(()=>{
    const analysis=VE.s.nodes.find(node=>node.type==='analysis')
    const input=VE.freezeAnalysis(analysis.id)
    return [analysis.value, input.revision, input.geometry.bodies, input.mesh, VE.s.runs]
  })).toEqual(['','',[],'',[]])
  await flush()
  await page.reload()
  await expect(page.locator('[data-unmapped]')).toBeVisible()
  // AC-008、012、016、041。每次通过同一个零件的实例编号创建关联对象。
  const partId = await page.evaluate(() => VE.s.nodes.find(n=>n.type==='part').id)
  await flush()
  const beforeHistory = await page.evaluate(() => VE.session.revision)
  await page.evaluate(id => VE.detail(id),partId)
  await action('objectHistory:' + partId)
  await expect(page.locator('[data-history]')).toContainText('序号 1 · 新增 · 保存点')
  await page.locator('dialog[open] [data-ve=close]').click()
  expect(await page.evaluate(() => VE.session.revision)).toBe(beforeHistory)
  const addForPart = async (kind,name) => {
    await page.evaluate(() => VE.cmd('add'))
    await page.locator('#vobj').selectOption(partId)
    await page.locator('#nkind').selectOption(kind)
    await page.locator('#nname').fill(name)
    await page.locator('#nconfirm').click()
  }
  const submit = () => page.locator('.lib-dialog button[type=submit]').click()
  const lib = key => page.locator('[data-lib="'+key+'"]').first().click()
  await addForPart('analysis','顶板强度')
  await expect(page.locator('#anname')).toHaveValue('顶板强度')
  await expect(page.locator('[data-aidx="0"]')).toContainText('静力分析')
  await expect(page.locator('[data-aidx="0"]')).toHaveAttribute('aria-pressed','true')
  await page.locator('#amake').click()
  const analysisId = await page.evaluate(() => VE.s.nodes.find(n=>n.name==='顶板强度').id)
  await addForPart('req','支架强度')
  await expect(page.locator('.lib-dialog [name=parent]')).toHaveValue(partId)
  await page.locator('.lib-dialog [name=desc]').fill('顶板应力不超过 150 MPa')
  await submit()
  await lib('addRule')
  await expect(page.locator('.lib-dialog [name=lo]')).toHaveValue('')
  await page.locator('.lib-dialog [name=name]').fill('最大应力')
  await page.locator('.lib-dialog [name=mode]').selectOption('上限')
  await page.locator('.lib-dialog [name=unit]').fill('MPa')
  await page.locator('.lib-dialog [name=lo]').fill('150')
  await submit()
  await expect(page.locator('[data-mid]')).toContainText('目标 ≤ 150 MPa')
  await lib('bind')
  await expect(page.locator('.lib-dialog [name=key] option')).toHaveCount(1)
  await expect(page.locator('.lib-dialog [name=key]')).toHaveValue(analysisId)
  await submit()
  await expect(page.locator('[data-mid]')).toContainText('待验证')
  await expect(page.locator('[data-sid] td').nth(2)).toHaveText('—')
  await lib('unlink')
  await page.locator('.lib-dialog [data-lib=cancel]').click()
  await expect(page.locator('[data-sid]')).toHaveCount(1)
  await addForPart('doc','验证说明')
  await expect(page.locator('.lib-dialog [name=parent]')).toHaveValue(partId)
  await submit()
  await page.locator('.lib-editor').fill('当前结果 ')
  await lib('reference')
  await expect(page.locator('.lib-dialog [name=key]')).toHaveValue(analysisId)
  await submit()
  await lib('save')
  await expect(page.locator('.lib-mark')).toContainText('暂无正式读数')
  await flush()
  await page.reload()
  await expect(page.locator('.lib-mark')).toContainText('顶板强度')
  expect(await page.evaluate(() => {
    const req=VE.s.nodes.find(n=>n.type==='req'),doc=VE.s.nodes.find(n=>n.type==='doc')
    return [req.parent,doc.parent,VE.s.lib.req[req.id].list[0].sources[0].key,
      VE.requirementStatus(req.id),VE.s.jobs.length,VE.s.runs.length]
  })).toEqual([partId,partId,analysisId,'待验证',0,0])
  await action('projects')
  await action('sys:' + ids[0])
  await flush()
  expect(await page.evaluate(() => VE.s.nodes.map(n=>n.name))).toEqual(['同名支架','底板'])
  expect(errors).toEqual([])
})

test('AC-039 合成排队项取消与确认分开，原票据保留，演示记录不变',async ({page})=>{
  const ticket={
    job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),request_id:'fixture-1',
    model_id:'model-'+'3'.repeat(32),input_sha256:'a'.repeat(64),normalized_sha256:'b'.repeat(64),
    analysis:'static',name:'排队试件',status:'queued',submitted_at:'2026-01-01T00:00:00Z',run_id:null,
  }
  const posts=[]
  const prefix='**/api/personal/'
  await page.route(prefix+'capabilities',async route=>{
    const response=await route.fetch()
    const catalog=await response.json()
    for(const feature of ['models','model-summaries','job-cancel'])catalog.features[feature].available=true
    await route.fulfill({response,json:catalog})
  })
  await page.route(url=>url.pathname.startsWith('/api/personal/model-'),async route=>{
    const req=route.request()
    const headers={'X-VE-Workspace':req.headers()['x-ve-workspace']}
    if (req.method()==='GET' && req.url().endsWith('/model-job-summaries')) {
      await route.fulfill({headers,json:{jobs:[ticket]}})
      return
    }
    posts.push([req.method(),new URL(req.url()).pathname,req.postDataJSON()])
    ticket.status='canceled'
    await route.fulfill({headers,json:ticket})
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const demo=await page.evaluate(()=>{VE.jobs();return VE.s.jobs.map(j=>j.id)})
  const job=page.locator('[data-real-job="'+ticket.job_id+'"]')
  await job.getByText('撤销排队',{exact:true}).click()
  await page.keyboard.press('Escape')
  expect(posts).toEqual([])
  await job.getByText('撤销排队',{exact:true}).click()
  await expect(page.locator('dialog[open]')).toContainText(ticket.ticket_id)
  await page.locator('[data-cancel-queued]').click()
  await expect(job).toHaveAttribute('data-status','canceled')
  await expect(job).toContainText('已取消')
  expect(posts).toEqual([['POST','/api/personal/model-jobs/'+ticket.job_id+'/cancel',{
    ticket_id:ticket.ticket_id,request_id:ticket.request_id,input_sha256:ticket.input_sha256,
  }]])
  expect(await page.evaluate(()=>VE.s.jobs.map(j=>j.id))).toEqual(demo)
})

test('AC-038 合成票据按调度顺序展示，置顶保留预算与阻塞原因',async ({page})=>{
  const jobs=[1,2,3].map(n=>({
    job_id:'job-'+String(n).repeat(32),ticket_id:'ticket-'+String(n).repeat(32),request_id:'budget-'+n,
    model_id:'model-'+String(n).repeat(32),input_sha256:'a'.repeat(64),normalized_sha256:'b'.repeat(64),
    analysis:'static',name:'测试作业 '+n,status:'queued',submitted_at:'2026-01-0'+n+'T00:00:00Z',run_id:null,
  }))
  const writes=[]
  let scheduler={token:'a'.repeat(32),running:1,queued:3,max_running:2,paused:false,cpu_threads:8,
    memory_mib:16384,reserve_disk_mib:1024,used_cpu_threads:6,used_memory_mib:10240,
    pending:jobs.map(({job_id,ticket_id},i)=>({job_id,ticket_id,cpu_threads:4,memory_mib:6144,disk_mib:128,
      reason:i===2?'尚缺 2 个线程。':'工作盘空间不足。'}))}
  const prefix='**/api/personal/'
  await page.route(prefix+'capabilities',async route=>{
    const response=await route.fetch()
    const catalog=await response.json()
    for(const key of ['models','model-summaries','scheduler','scheduler-resources'])catalog.features[key].available=true
    await route.fulfill({response,json:catalog})
  })
  const reply=(route,json)=>route.fulfill({headers:{'X-VE-Workspace':route.request().headers()['x-ve-workspace']},json})
  await page.route(prefix+'model-job-summaries',route=>reply(route,{jobs}))
  await page.route(prefix+'scheduler',async route=>{
    if (route.request().method()==='PATCH'){
      const change=route.request().postDataJSON()
      writes.push(change)
      scheduler={...scheduler,...change,token:'d'.repeat(32)}
    }
    await reply(route,scheduler)
  })
  await page.route(prefix+'scheduler/priority',async route=>{
    const change=route.request().postDataJSON()
    writes.push(change)
    const pending=[...scheduler.pending]
    const index=pending.findIndex(p=>p.ticket_id===change.ticket_id)
    pending.splice(change.action==='top'?0:index-1,0,pending.splice(index,1)[0])
    scheduler={...scheduler,pending,token:(writes.length===1?'b':'c').repeat(32)}
    await reply(route,scheduler)
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const demo=await page.evaluate(()=>{VE.jobs();return {...VE.s.jobsConfig}})
  const rows=page.locator('[data-real-job]')
  const last=page.locator('[data-real-job="'+jobs[2].job_id+'"]')
  await expect(rows.first()).toContainText('测试作业 1')
  await expect(last.locator('[data-resources]')).toContainText('尚缺 2 个线程')
  await last.getByText('上移',{exact:true}).click()
  await expect(rows.nth(1)).toContainText('测试作业 3')
  await last.getByText('置顶',{exact:true}).click()
  await expect(rows.first()).toContainText('测试作业 3')
  await expect(last).toContainText('尚缺 2 个线程')
  await expect(last.locator('[data-ve^="ccxOrder:"]')).toHaveCount(0)
  await page.locator('[data-ve=dispatchPrefs]').click()
  const dialog=page.locator('dialog[open]')
  await expect(dialog).toContainText('6 个线程、10240 MiB')
  await dialog.locator('[name=cpu_threads]').fill('4')
  await dialog.locator('[name=memory_mib]').fill('8192')
  await dialog.locator('[name=reserve_disk_mib]').fill('512')
  await dialog.getByText('确认应用').click()
  await expect(dialog).toHaveCount(0)
  expect(writes.map(x=>x.action)).toEqual(['up','top',undefined])
  expect(writes[2]).toEqual({token:'c'.repeat(32),max_running:2,paused:false,cpu_threads:4,memory_mib:8192,reserve_disk_mib:512})
  expect(await page.evaluate(()=>VE.s.jobsConfig)).toEqual(demo)
})
