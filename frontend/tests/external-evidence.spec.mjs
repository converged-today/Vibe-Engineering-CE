// 第 06 章 AC-041、055–058。合成四面体、两张票据，经过实际原件存储和核验界面。
import {expect,test} from '@playwright/test'

test('分析页核验正式工况，原始频率参与判定，复核后才替换，重开需重新核验',async({page})=>{
  const errors=[],dispatches=[],ticketReads=[]
  let records=[]
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/personal/**',async route=>{
    const r=route.request()
    if(r.method()==='POST'&&/\/(?:model-)?jobs(?:\/|$)/.test(new URL(r.url()).pathname)){
      dispatches.push(r.url())
      return route.abort()
    }
    const path=new URL(r.url()).pathname
    if(path.endsWith('/capabilities')){
      const response=await route.fetch(),catalog=await response.json()
      catalog.features.models.available=true
      catalog.features['model-summaries'].available=true
      return route.fulfill({response,json:catalog})
    }
    const reply=json=>route.fulfill({headers:{'X-VE-Workspace':r.headers()['x-ve-workspace']},json})
    if(path.endsWith('/model-job-summaries')||path.endsWith('/model-jobs'))return reply({jobs:[]})
    if(path.includes('/model-jobs/')){
      const record=records.find(item=>path.endsWith('/'+item.job_id))
      if(!record)return route.abort()
      ticketReads.push(record.request_id)
      return reply(record)
    }
    await route.continue()
  })
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  await page.locator('[data-ve=projects]').first().click()
  await page.locator('[data-ve=newsys]').click()
  await page.locator('#vname').fill('外部模态核验')
  await page.locator('#vcode').fill('CHECK-INP')
  await page.locator('#vcreate').click()
  await expect(page.locator('.fl-vt-rail')).toContainText('尚无模型')
  const jobs=await page.evaluate(async()=>{
    const {putBytes}=await import('/src/v1/portable.js')
    const {parseExternalMesh}=await import('/src/v1/external-mesh-check.js')
    const {prepareExternal,verifyExternalModel}=await import('/src/v1/external-mesh-deck.js')
    const {externalSubmission}=await import('/src/v1/external-analysis.js')
    const text='*NODE\n11,0,0,0\n22,2,0,0\n33,0,3,0\n44,0,0,4\n*ELEMENT,TYPE=C3D4,ELSET=BODY\n9,11,22,33,44\n*NSET,NSET=FIXED\n11,22,33\n'
    const bytes=new TextEncoder().encode(text)
    const source=await putBytes(VE.session.workspace,bytes)
    const spec={schema:1,source_sha256:source.blob_sha256,unit:'mm',elset:'BODY',young_mpa:200000,poisson:0,
      fixed:'NSET:FIXED',analysis:'frequency',density_kg_m3:8000,modes:2}
    const mesh=parseExternalMesh(bytes,spec.unit),deck=await prepareExternal(mesh,spec)
    const model={model_id:'model-'+'a'.repeat(32),name:deck.name,input_sha256:deck.input,normalized_sha256:'b'.repeat(64),
      analysis:spec.analysis,modes:2,constrained_dofs:deck.dofs,nodes:4,elements:1,element_types:['C3D4']}
    verifyExternalModel(deck,mesh,spec,model)
    const binding={...spec,model},s=VE.s
    const n={id:'modes',name:'安装模态',parent:'bracket',input:'bracket',type:'analysis',kind:'模态分析',
      rev:'V1',solver:'CalculiX',status:'待配置',value:'',externalCaseSchema:1,cases:[
        {id:'default',name:'主工况',rev:'V1',value:''},
        {id:'fixed',name:'底面固定',rev:'V1',externalCase:true,value:'',solver:'CalculiX',
          externalMesh:{...mesh.report,source,name:'tetra.inp'},externalBinding:binding},
      ]}
    s.nodes.push({id:'bracket',name:'支架',type:'part',parent:'engine',rev:'V1'},n,
      {id:'frequencyReq',name:'一阶频率要求',type:'req',parent:'bracket',rev:'V1'})
    s.lib.req={frequencyReq:{desc:'底面固定',list:[{id:'frequencyLimit',name:'一阶频率',mode:'下限',lo:500,unit:'Hz',
      sources:[{id:'fixedLimit',kind:'CAE',owner:'bracket',key:n.id,caseId:'fixed',role:'必验'}]},
      {id:'secondLimit',name:'第二阶频率',mode:'下限',lo:750,unit:'Hz',sources:[]}]}}
    s.activeCase={modes:'fixed'}
    VE.open('cae',n.id)
    if(!await VE.session.flush())throw Error('合成工程保存失败')
    const jobs=[]
    for(const [digit,hz] of [['1',512.4],['2',499.9999999]]){
      const entry=await externalSubmission(VE,n,binding,()=>{})
      await entry.prepare()
      const stamp='2026-12-21T00:00:0'+digit+'Z',key=digit.repeat(32),extraction_id='extract-'+key
      const job={...model,job_id:'job-'+key,ticket_id:'ticket-'+key,run_id:'run-'+key,request_id:entry.requestId,
        status:'completed',exit_code:0,finished_at:stamp,solver_sha256:'c'.repeat(64),frequencies_hz:[hz,digit==='1'?720.3:760.25],
        outputs_sha256:{'mod.dat':digit.repeat(64),'mod.frd':'d'.repeat(64),'ccx.log':'e'.repeat(64)},
        extraction_id,extractions:[{extraction_id,status:'completed',started_at:stamp,finished_at:stamp,
          previous_extraction_id:null,message:'合成回执'}]}
      if(jobs.length)job.previous_job_id=jobs[0].job_id
      await entry.receipt(job)
      jobs.push(job)
    }
    return jobs
  })
  const serve=items=>{records=items;ticketReads.length=0}
  const state=async()=>({...await page.evaluate(()=>{
    const n=VE.node('modes'),metric=VE.s.lib.req.frequencyReq.list[0]
    const reading=VE.caseEvidence(n,'fixed'),{rows,status}=VE.evaluateMetric(metric)
    return {x:rows[0].x,status,selected:reading.run?.id||null,raw:reading.value,primary:VE.caseEvidence(n,'default'),
      decisions:n.externalSubmissions[0].decisions?.length||0,
      jobs:VE.s.jobs.length,runs:VE.s.runs.length}
  }),reads:ticketReads.length})
  const box=page.locator('[data-review-case]')
  const start=async()=>{
    await page.locator('[data-ce=caseReview]').click()
    await expect(box).toContainText('底面固定')
    await expect(box.locator('[data-read-case]')).toHaveText('核验归档')
  }
  const verify=()=>box.locator('[data-read-case]').click()
  const close=()=>box.locator('[data-ve=close]').click()
  const openMetric=()=>page.evaluate(()=>VE.open('req','frequencyReq'))
  const row=page.locator('[data-sid=fixedLimit]')
  const backToCase=()=>row.locator('[data-lib=source]').first().click()
  await serve(jobs)
  await start()
  expect(await state()).toMatchObject({x:null,raw:null,selected:null,status:'待验证',decisions:0,reads:0})
  await verify()
  await expect(box).toContainText('已采信 · 第一阶频率 512.4 Hz')
  await expect(box.locator('[data-mode="2"]')).toHaveText(['第 2 阶 · 720.3 Hz','第 2 阶 · 760.25 Hz'])
  await expect(box).toContainText('未做振型配对')
  await expect(box).toContainText('候选')
  expect(await state()).toMatchObject({raw:512.4,x:512.4,selected:jobs[0].run_id,primary:null,status:'结果冲突',reads:2,decisions:1})
  await close()
  await openMetric()
  await expect(row).toContainText('结果冲突')
  await expect(row).toContainText('499.9999999 Hz')
  const second=page.locator('[data-mid=secondLimit]')
  const form=page.locator('.lib-dialog')
  const submit=()=>form.locator('[type=submit]').click()
  const chooseSecond=async()=>{
    await form.locator('select[name=key]').selectOption('modes#fixed')
    const modes=form.locator('select[name=modeIndex]')
    await expect(modes).toHaveValue('1')
    await modes.selectOption('2')
    await submit()
  }
  await second.locator('[data-lib=bind]').click()
  await chooseSecond()
  await expect(second.locator('td').nth(2)).toHaveText('720.3 Hz')
  await expect(second).toContainText('760.25 Hz')
  await expect(second).toContainText('结果冲突')
  await page.evaluate(()=>VE.open('docs'))
  const action=key=>page.locator('[data-lib="'+key+'"]').first().click()
  await action('newReport')
  await action('edit')
  await page.locator('.lib-editor').fill('{{验证报告}}\n固定工况读数 ')
  await action('reference')
  await chooseSecond()
  await expect(page.locator('.lib-editor')).toHaveValue(/\{\{分析结果:modes#fixed#2\}\}/)
  await action('save')
  await expect(page.locator('.lib-mark')).toContainText('原始第 2 阶 · '+jobs[0].run_id+' · 720.3 Hz')
  await action('lock')
  await submit()
  await expect(page.locator('.lib-paper')).toContainText('固定报告 · 只读')
  const locked=await page.evaluate(()=>({id:VE.active().id,report:VE.requirementSnapshot(VE.active().id)}))
  expect(locked.report.evidence.runs.map(r=>[r.id,r.selectedModes])).toEqual(jobs.map(j=>[j.run_id,[1,2]]))
  expect(locked.report.evidence.readings.map(r=>[r.modeIndex,r.x])).toEqual([[1,512.4],[2,720.3],[2,720.3]])
  await openMetric()
  await backToCase()
  await start()
  await verify()
  await box.locator('[data-decide="1"]').click()
  await box.locator('[data-confirm] input').fill('已复核同一冻结输入与支承')
  await box.locator('[data-confirm] button').click()
  await expect(box).toContainText('已采信 · 第一阶频率 499.9999999 Hz')
  await expect(box).toContainText('已复核同一冻结输入与支承')
  expect(await state()).toMatchObject({x:499.9999999,status:'未达标',selected:jobs[1].run_id,primary:null,decisions:2})
  await close()
  await openMetric()
  await expect(row.locator('td').nth(2)).toHaveText('499.9999999 Hz')
  await expect(row).toContainText('未达标')
  await expect(second.locator('td').nth(2)).toHaveText('760.25 Hz')
  await expect(second.locator('td').nth(4)).toHaveText('达标')
  expect(await page.evaluate(id=>VE.requirementSnapshot(id),locked.id)).toEqual(locked.report)
  expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
  await page.reload()
  await expect(row).toContainText('待验证')
  await expect(second.locator('td').nth(2)).toHaveText('—')
  expect(await page.evaluate(id=>VE.requirementSnapshot(id),locked.id)).toEqual(locked.report)
  await serve([jobs[0],{...jobs[1],ticket_id:jobs[0].ticket_id}])
  expect(await state()).toMatchObject({x:null,status:'待验证',decisions:2,reads:0})
  await backToCase()
  await start()
  await verify()
  await expect(box).toContainText('票据、运行或冻结输入不匹配')
  expect(await state()).toMatchObject({x:null,selected:null,status:'待验证',decisions:2})
  await close()
  await serve(jobs)
  await start()
  await verify()
  await expect(box).toContainText('已采信 · 第一阶频率 499.9999999 Hz')
  expect(await state()).toMatchObject({x:499.9999999,raw:499.9999999,selected:jobs[1].run_id,primary:null,
    status:'未达标',decisions:2,jobs:0,runs:0})
  const exported=await page.evaluate(async id=>{
    const state=VE.exportState(VE.s)
    const result=await fetch('/api/personal/portable/export',{method:'POST',
      headers:{'X-VE-Workspace':VE.session.workspace,'Content-Type':'application/json'},body:JSON.stringify({state})})
    return {error:result.ok?'':await result.text(),report:state.lib.docs[id].evidence}
  },locked.id)
  expect(exported.error).toBe('')
  expect(exported.report.runs.map(r=>r.id)).toEqual(locked.report.evidence.runs.map(r=>r.id))
  expect(JSON.stringify(exported.report)).not.toMatch(/"(?:ticket_id|job_id|request_id)":/)
  expect(dispatches).toEqual([])
  expect(errors).toEqual([])
})
