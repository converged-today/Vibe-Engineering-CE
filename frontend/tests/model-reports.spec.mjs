// 第 05、09 章 AC-039。浏览器只使用合成冻结模型和原票据。
import {createHash} from 'node:crypto'
import {expect,test} from '@playwright/test'

test('预览与派发分开，报告项共享求解，撤销后仍按原运行读取另一项',async({page})=>{
  const errors=[],writes=[]
  page.on('pageerror',e=>errors.push(e.message))
  const content=Buffer.from('mock INP for browser')
  const model={name:'试件.inp',model_id:'model-'+'1'.repeat(32),analysis:'static',modes:0,
    input_sha256:createHash('sha256').update(content).digest('hex'),normalized_sha256:'b'.repeat(64)}
  const plan_sha256='c'.repeat(64)
  let job,wrong=false
  await page.route('**/api/personal/capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    for (const key of ['models','model-summaries','model-reports','job-cancel'])catalog.features[key].available=true
    await route.fulfill({response,json:catalog})
  })
  await page.route(url=>url.pathname.startsWith('/api/personal/model'),async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.split('/').at(-1)
    const reply=json=>route.fulfill({headers:{'X-VE-Workspace':req.headers()['x-ve-workspace']},json})
    if (req.method()==='GET'){
      if (path==='model-job-summaries')return reply({jobs:job?[job]:[]})
      if (job&&path===job.job_id)return reply(job)
      if (job&&path==='report')return reply({...job,plan_sha256,run_id:wrong?'run-'+'0'.repeat(32):job.run_id,
        items:job.report_targets.map(target=>job.canceled_targets.includes(target)?{target,status:'canceled',value:null}:
          job.status==='queued'?{target,status:'waiting',value:null}:{target,status:'ready',value:job.reaction_force})})
      return route.abort()
    }
    const data=req.postDataJSON()
    writes.push({path,data})
    if(path==='models')return reply(model)
    if(path==='report-plan')return reply({...data,model_id:model.model_id,plan_sha256})
    if(path==='report-jobs'){
      if(writes.filter(w=>w.path===path).length===1)return route.abort()
      job={...model,job_id:'job-'+'2'.repeat(32),ticket_id:'ticket-'+'3'.repeat(32),request_id:data.request_id,
        run_id:null,extraction_id:null,submitted_at:'2026-01-01T00:00:00Z',status:'queued',
        report_plan_sha256:data.plan_sha256,report_targets:data.targets,canceled_targets:[]}
      return reply(job)
    }
    if(path==='cancel-target'){
      job={...job,canceled_targets:[data.target]}
      return reply(job)
    }
    return route.abort()
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  await page.evaluate(()=>VE.jobs())
  await page.locator('[data-ve=modelOpen]').click()
  await page.locator('#model-file').setInputFiles({name:model.name,mimeType:'text/plain',buffer:content})
  await page.locator('#model-check').click()
  const dialog=page.locator('dialog[open]')
  await dialog.locator('[data-target=displacement]').check()
  await dialog.locator('[data-target=reaction]').check()
  await expect(dialog.locator('[data-plan]')).toContainText('一次求解 → 最大位移、支承反力合计')
  expect(writes.map(w=>w.path)).toEqual(['models','report-plan','report-plan'])
  await dialog.locator('#ccx-confirm').click()
  await expect(dialog.locator('[data-target=displacement]')).toBeDisabled()
  await dialog.getByRole('button',{name:'重送原请求'}).click()
  const row=page.locator('[data-real-job]')
  await expect(row).toHaveCount(1)
  await expect(row.getByText('撤销排队')).toHaveCount(0)
  await row.getByText('报告项',{exact:true}).click()
  const drop=dialog.locator('[data-detach=displacement]')
  await drop.click()
  await expect(dialog.locator('[data-impact]')).toContainText('保留「支承反力合计」')
  await dialog.locator('[data-back]').click()
  expect(writes.at(-1).path).toBe('report-jobs')
  await drop.click()
  await dialog.locator('[data-confirm]').click()
  const item=target=>dialog.locator('[data-report-item="'+target+'"]')
  await expect(item('displacement')).toContainText('已撤销')
  expect(writes.at(-1).data.remaining).toEqual(['displacement','reaction'])
  job={...job,status:'completed',run_id:'run-'+'4'.repeat(32),extraction_id:'extract-'+'5'.repeat(32),
    reaction_force:[-280,0,0],max_displacement:0.0123}
  await dialog.locator('[data-refresh]').click()
  await expect(item('reaction')).toContainText('-280 / 0 / 0')
  await expect(dialog).not.toContainText('0.0123')
  wrong=true
  await dialog.locator('[data-refresh]').click()
  await expect(dialog).toContainText('身份不一致')
  await expect(dialog).not.toContainText('-280')
  expect(writes.map(w=>w.path)).toEqual(['models','report-plan','report-plan','report-jobs','report-jobs','cancel-target'])
  expect(writes[3]).toEqual(writes[4])
  expect(errors).toEqual([])
})
