'use strict'
// AC-027/033/037/041。指定隔离工作区，启动已配置 CalculiX 的本机服务后运行。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {scenario,api,read,save,sha}=require('./v1-geometry.cjs')
const label='analysis-external'
const file=process.env.V1_ANALYSIS_MOCK==='1'?require('./synthetic-block.cjs'):join(__dirname,'../../examples/personal-v1/external-bar.inp')

// 仅显式的合成入口使用浏览器路由。服务没有配置 ccx，工程读写、文件摘要和重启走真实隔离服务。
async function syntheticModel(page,restart){
  let release,started
  const submitted=new Promise(resolve=>{started=resolve}),ack=new Promise(resolve=>{release=resolve})
  let job=restart?read(label+'.json').job:null,model,serial=0
  await page.route(api+'capabilities',async route=>{
    const response=await route.fetch(),catalog=await response.json()
    assert.equal(catalog.features.models.available,false)
    for(const name of ['models','model-summaries','scheduler'])catalog.features[name].available=true
    await route.fulfill({response,json:catalog})
  })
  let scheduler={max_running:1,running:0,queued:0,paused:false,token:'a'.repeat(32)}
  await page.route(api+'scheduler',async route=>{
    const request=route.request()
    if(request.method()==='PATCH'){
      const update=request.postDataJSON()
      assert.equal(update.token,scheduler.token)
      scheduler={...scheduler,...update,token:(scheduler.paused?'c':'b').repeat(32)}
    }
    return route.fulfill({json:scheduler,headers:{'X-VE-Workspace':request.headers()['x-ve-workspace']}})
  })
  await page.route(url=>url.href.startsWith(api+'model'),async route=>{
    const request=route.request(),path=request.url().slice(api.length)
    const reply=json=>route.fulfill({json,headers:{'X-VE-Workspace':request.headers()['x-ve-workspace']}})
    if(path==='model-job-summaries'||path==='model-jobs')return reply({jobs:job?[job]:[]})
    if(job&&path==='model-jobs/'+job.job_id)return reply(job)
    if(!restart&&path==='models'&&request.method()==='POST'){
      const {name,content}=request.postDataJSON()
      assert.equal(content.split('\n',1)[0],'** VE EXTERNAL 2 '+sha(file.buffer)+' mm')
      assert.ok(content.includes('*ELEMENT,TYPE=C3D8,ELSET=BODY1\n101,1,2,3,4,5,6,7,8\n'))
      assert.ok(content.includes('*STATIC'))
      model={name,model_id:'model-'+String(++serial).padStart(32,'0'),analysis:'static',modes:0,
        input_sha256:sha(content),normalized_sha256:sha('synthetic:'+content),
        nodes:8,elements:1,constrained_dofs:12,element_types:['C3D8']}
      return reply(model)
    }
    if(!restart&&model&&path==='models/'+model.model_id+'/jobs'&&request.method()==='POST'){
      assert.equal(job,null)
      const {request_id}=request.postDataJSON()
      assert.match(request_id,/^inp\.[0-9a-f-]{36}\.[a-f0-9]{64}$/)
      started()
      await ack
      job={...model,request_id,job_id:'job-'+'1'.repeat(32),ticket_id:'ticket-'+'2'.repeat(32),
        run_id:'run-'+'3'.repeat(32),status:'completed',submitted_at:'2026-01-01T00:00:00Z',
        max_displacement:0.05,reaction_force:[-10000,0,0],message:'合成回归 · 未调用求解器'}
      return reply(job)
    }
    await route.abort()
  })
  await page.reload()
  await page.locator('.ve-nav').waitFor()
  assert.equal(await page.evaluate(()=>VE.session.hasModels),true)
  return Object.assign(()=>job,{submitted,release})
}

scenario(label,async({page,act,flush,submits,restart,shot})=>{
  const mock=process.env.V1_ANALYSIS_MOCK==='1'?await syntheticModel(page,restart):null
  if(mock)console.log('合成回归 · 浏览器注入模型及票据，未调用 CalculiX')
  const dialog=page.locator('#vedlg')
  const button=k=>dialog.locator('[data-ce="'+k+'"]')
  const field=k=>dialog.locator('[name="'+k+'"]')
  const close=()=>page.keyboard.press('Escape')
  const current=()=>page.evaluate(()=>{
    const n=VE.node(VE.active().id)
    return {project:VE.session.projectId,system:VE.sys(),id:n.id,parent:n.parent,revision:n.rev,
      binding:n.externalBinding,refs:n.externalSubmissions||[],value:n.value,runs:VE.s.runs.length}
  })
  async function open(){
    await page.locator('.ce-tabs [data-ce=mesh]').click()
    await page.locator('[data-s="meshImport"],[data-s="open:meshImport"]').first().click()
    await dialog.locator('[data-analysis-scope]').waitFor()
    assert.match(await dialog.innerText(),/支架强度/)
  }
  async function review(job){
    await open()
    const panel=dialog.locator('[data-binding]')
    await panel.filter({hasText:job.run_id}).waitFor()
    const text=await panel.innerText()
    for(const key of ['request_id','ticket_id','job_id','run_id'])assert.ok(text.includes(job[key]))
    assert.match(text,/最大位移/)
    assert.equal(await panel.locator('button').count(),1)
    await close()
    await flush()
    const {refs,runs,value}=await current()
    assert.equal(refs.length,1)
    assert.equal(refs[0].run_id,job.run_id)
    assert.equal(runs,0)
    assert.equal(value,'')
    assert.deepEqual(await page.evaluate(()=>{
      const copy=VE.exportState(VE.s)
      const n=copy.nodes.find(x=>x.id===VE.active().id)
      return [Object.hasOwn(n,'externalSubmissions'),!!n.externalBinding,!!n.externalMesh]
    }),[false,true,true])
  }
  const chooseCase=idx=>page.locator('.ce-case').selectOption(String(idx))
  async function makeCase(copy,name){
    await page.click(copy?'[data-ce=copyCase]':'[data-ce=addCase]')
    await field('caseName').fill(name)
    await button('confirm-case').click()
    await dialog.waitFor({state:'hidden'})
    await flush()
  }
  const selectedCase=()=>page.evaluate(()=>{
    const n=VE.node(VE.active().id)
    return n.cases?.find(c=>c.id===VE.s.activeCase[n.id])
  })
  async function history(job){
    await page.click('[data-ce=externalHistory]')
    const history=dialog.locator('[data-external-history]')
    await history.getByText('核验票据').click()
    await history.filter({hasText:job.run_id}).waitFor()
    const text=await history.innerText()
    for(const value of [job.job_id,job.ticket_id,job.request_id,'最大位移','未采信'])assert.ok(text.includes(value))
    await close()
  }
  if(restart){
    const {job,record}=read(label+'.json')
    assert.deepEqual(await current(),record)
    await review(job)
    await open()
    await button('detach').click()
    await close()
    assert.deepEqual(await current(),record)
    await open()
    await button('detach').click()
    assert.match(await dialog.innerText(),/1 条关联请求/)
    await button('confirm-detach').click()
    await dialog.waitFor({state:'hidden'})
    await flush()
    await page.reload()
    await page.locator('.ce-tabs').waitFor()
    const detached=await current()
    assert.ok(!detached.binding)
    assert.deepEqual(detached.refs,record.refs)
    assert.equal(detached.value,'')
    if(mock)await history(job)
    console.log('PASS 重启回看、取消和确认撤销，保留票据，没有重新求解或采信')
    return
  }
  if(mock){
    const demo=await page.evaluate(()=>VE.s.paused)
    await page.evaluate(()=>VE.jobs())
    for(const paused of [true,false]){
      await act('dispatchPrefs')
      await dialog.locator('[type=number]').fill('2')
      await dialog.locator('[type=checkbox]').setChecked(paused)
      await dialog.getByText('确认应用').click()
      await dialog.waitFor({state:'hidden'})
      assert.deepEqual(await page.evaluate(()=>[VE.scheduler.status.paused,VE.scheduler.status.max_running,VE.s.paused]),[paused,2,demo])
    }
    await page.evaluate(()=>VE.jobs())
    console.log('PASS 合成调度设置与演示队列相互隔离')
  }
  await act('projects')
  await act('newproj')
  await page.fill('#vname','试件')
  await page.fill('#vcode','LAB')
  await page.click('#vcreate')
  await act('newsys')
  await page.selectOption('#vowner','LAB')
  await page.fill('#vname','支架')
  await page.fill('#vcode','LAB-1')
  await page.click('#vcreate')
  await page.click('.fl-vt-rail [data-ve=add]')
  await page.fill('#nname','顶板')
  await page.click('#nconfirm')
  await page.evaluate(()=>VE.newAnalysis(VE.s.nodes.find(n=>n.type==='part').id))
  await page.fill('#anname','支架强度')
  await page.click('#amake')
  await flush()
  if(mock){
    const created=await page.evaluate(()=>VE.vt.create(VE.node(VE.active().id).parent,'基准工况方案'))
    assert.match(created.key,/-T1$/)
  }
  await open()
  await dialog.getByLabel('选择 INP 网格').setInputFiles(file)
  if(mock)await field('unit').selectOption('mm')
  await button('register').click()
  await dialog.waitFor({state:'hidden'})
  async function freeze(){
    await open()
    await button('bind').click()
    assert.equal(await field('analysis').inputValue(),'static')
    assert.ok(await field('analysis').isDisabled())
    for(const [k,v] of Object.entries({elset:'BODY',fixed:'NSET:FIXED',load:'SURFACE:TIP'}))await field(k).selectOption(v)
    for(const [k,v] of Object.entries({young_mpa:200000,poisson:0,fx:10000,fy:0,fz:0}))await field(k).fill(String(v))
    await button('check-binding').click()
    await field('review').check()
    await button('freeze').click()
    await button('run').click()
    await page.waitForSelector('#ccx-confirm')
    assert.match(await dialog.innerText(),/请求号/)
  }
  await freeze()
  await close()
  assert.deepEqual((await current()).refs,[])
  assert.deepEqual(submits,[])
  await freeze()
  await page.evaluate(()=>{VE.s.activeCase[VE.active().id]='other'})
  await page.click('#ccx-confirm')
  await dialog.locator('[role=alert]').filter({hasText:/变化|工况/}).waitFor()
  assert.deepEqual(submits,[])
  await page.evaluate(()=>{delete VE.s.activeCase[VE.active().id]})
  await page.evaluate(()=>{const confirm=document.getElementById('ccx-confirm');confirm.click();confirm.click()})
  if(mock){
    await mock.submitted
    await page.evaluate(()=>{VE.close();VE.cmd('snapshot')})
    await page.click('#makesnap')
    const original=await current()
    assert.equal(original.refs[0].ticket_id,undefined)
    assert.equal(original.refs[0].scope.revision,original.revision)
    await makeCase(true,'横向受力')
    const copied=await selectedCase()
    assert.ok(copied.externalCase)
    assert.equal(copied.externalMesh.source.blob_sha256,original.binding.source_sha256)
    assert.equal(copied.value,'')
    assert.equal(copied.externalBinding,undefined)
    assert.equal(copied.externalSubmissions,undefined)
    const next=await page.evaluate(async()=>{
      const id=VE.node(VE.active().id).parent
      const created=await VE.vt.create(id,'独立修改方案')
      VE.vt.changed(id)
      VE.render()
      return created.key
    })
    assert.match(next,/-T2$/)
    const protectedData=()=>page.evaluate(()=>{
      const n=VE.node(VE.active().id)
      const {externalSubmissions,...state}=n
      return {state,cache:VE.s.vt,snapshot:VE.s.snaps[0],runs:VE.s.runs}
    })
    const before=await protectedData()
    assert.equal(before.state.externalBinding,undefined)
    assert.equal(before.state.value,'')
    assert.equal(before.state.rev,next)
    assert.ok(!JSON.stringify(before).includes('externalSubmissions'))
    assert.notEqual(before.state.vtSnap,original.refs[0].scope.snapshot_id)
    mock.release()
    await page.waitForFunction(()=>VE.node(VE.active().id).externalSubmissions[0].ticket_id)
    await flush()
    const after=await protectedData()
    assert.deepEqual(after,before)
    const late=await current()
    assert.equal(late.refs[0].ticket_id,mock().ticket_id)
    assert.deepEqual(late.refs[0].scope,original.refs[0].scope)
    await history(mock())
    assert.deepEqual(await protectedData(),before)
    assert.ok(await page.evaluate(({parent,revision})=>VE.vt.select(parent,revision),original))
    assert.equal((await selectedCase()).id,copied.id)
    await page.evaluate(()=>VE.jobs())
    console.log('PASS T1 派发后保存快照、复制工况、切换并改动 T2，迟到票据只回原请求')
  }
  const row=page.locator('[data-real-job][data-status=completed]')
  await row.waitFor({timeout:75000})
  const id=await row.getAttribute('data-real-job')
  const job=mock?mock():await (await fetch(api+'model-jobs/'+id)).json()
  assert.equal(job.status,'completed')
  await page.evaluate(()=>VE.jobsShown&&VE.jobs())
  if(mock){
    const first=await current()
    await freeze()
    await close()
    const selected=await selectedCase()
    assert.notEqual(selected.externalBinding.model.model_id,job.model_id)
    assert.deepEqual((await current()).binding,first.binding)
    await flush()
    await page.reload()
    await page.locator('.ce-tabs').waitFor()
    assert.deepEqual(await selectedCase(),selected)
    await open()
    const panel=dialog.locator('[data-binding]')
    await panel.filter({hasText:'没有对应的已确认请求'}).waitFor()
    assert.ok(!(await panel.innerText()).includes(job.run_id))
    await close()
    await makeCase(false,'空白工况')
    const blank=await selectedCase()
    assert.ok(!blank.externalMesh&&!blank.externalBinding&&!blank.value)
    await chooseCase(1)
    assert.deepEqual(await selectedCase(),selected)
    await chooseCase(0)
    console.log('PASS 多工况独立冻结、取消、重开，未套用同分析旧票据')
  }
  await review(job)
  const record=await current()
  const {scope,archive,...ids}=record.refs[0]
  assert.deepEqual(archive.binding,record.binding)
  assert.equal(archive.source.blob_sha256,scope.source_sha256)
  for(const [k,v] of Object.entries(ids))assert.equal(v,job[k])
  assert.equal(scope.analysis_id,record.id)
  assert.equal(scope.system_id,record.system)
  assert.equal(scope.project_id,record.project)
  assert.equal(scope.object_id,record.parent)
  assert.equal(scope.revision,record.revision)
  assert.equal(scope.case_id,'default')
  assert.equal(scope.source_sha256,record.binding.source_sha256)
  assert.equal(scope.input_sha256,job.input_sha256)
  assert.equal(scope.normalized_sha256,job.normalized_sha256)
  await page.reload()
  await page.locator('.ce-tabs').waitFor()
  await review(job)
  await shot('review')
  save(label+'.json',{record,job})
  console.log('PASS 取消、切换工况、双击确认、重开与票据回看，未自动采信')
}).catch(error=>{console.error(error);process.exitCode=1})
