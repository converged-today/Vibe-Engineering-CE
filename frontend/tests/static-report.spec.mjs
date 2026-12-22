// AC-052、055、061。真实导入、核验与需求/报告界面，合成一张静力票据，不派发求解。
import {expect,test} from '@playwright/test'
import {readFile} from 'node:fs/promises'

test('外部静力同一 FRD 分别绑定最大位移与节点应力，锁定重开不复用变化的原件',async({page})=>{
 const errors=[],dispatches=[]
 let job
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/api/personal/**',async route=>{
  const r=route.request(),path=new URL(r.url()).pathname
  if(path.endsWith('/capabilities')){
   const response=await route.fetch(),data=await response.json()
   for(const key of ['models','model-summaries','model-stress'])data.features[key].available=true
   return route.fulfill({response,json:data})
  }
  if(r.method()==='POST'&&/\/(?:model-)?jobs(?:\/|$)/.test(path)){
   dispatches.push(path)
   return route.abort()
  }
  const reply=json=>route.fulfill({headers:{'X-VE-Workspace':r.headers()['x-ve-workspace']},json})
  if(path.endsWith('/model-job-summaries')||path.endsWith('/model-jobs'))return reply({jobs:[]})
  if(path.includes('/model-jobs/'))return job&&path.endsWith('/'+job.job_id)?reply(job):route.abort()
  return route.continue()
 })
 await page.goto('/')
 await page.locator('[data-ve=projects]').first().click()
 await page.locator('[data-ve=newsys]').click()
 await page.locator('#vname').fill('强度报告')
 await page.locator('#vcode').fill('SPEC-STRESS')
 await page.locator('#vcreate').click()
 await expect(page.locator('.fl-vt-rail')).toContainText('尚无模型')
 job=await page.evaluate(async()=>{
  const {putBytes}=await import('/src/v1/portable.js')
  const {parseExternalMesh}=await import('/src/v1/external-mesh-check.js')
  const {prepareExternal,verifyExternalModel}=await import('/src/v1/external-mesh-deck.js')
  const {externalSubmission}=await import('/src/v1/external-analysis.js')
  const bytes=new TextEncoder().encode('*NODE\n11,0,0,0\n22,2,0,0\n33,0,3,0\n44,0,0,4\n*ELEMENT,TYPE=C3D4,ELSET=BODY\n9,11,22,33,44\n*NSET,NSET=FIXED\n11,22,33\n*NSET,NSET=TIP\n44\n')
  const source=await putBytes(VE.session.workspace,bytes)
  const spec={schema:1,source_sha256:source.blob_sha256,unit:'mm',elset:'BODY',young_mpa:200000,poisson:0,
   fixed:'NSET:FIXED',analysis:'static',load:'NSET:TIP',force_n:[0,0,-10],stress:true}
  const mesh=parseExternalMesh(bytes,spec.unit),deck=await prepareExternal(mesh,spec)
  const key='6'.repeat(32),model={model_id:'model-'+key,name:deck.name,input_sha256:deck.input,
   normalized_sha256:'b'.repeat(64),analysis:'static',modes:0,constrained_dofs:deck.dofs,nodes:4,elements:1,element_types:['C3D4']}
  verifyExternalModel(deck,mesh,spec,model)
  const binding={...spec,model},s=VE.s
  const n={id:'staticA',name:'顶板强度',parent:'plate',input:'plate',type:'analysis',kind:'静力分析',
   rev:'V1',solver:'CalculiX',status:'待配置',value:'',externalCaseSchema:1,cases:[
    {id:'base',name:'主工况',rev:'V1',value:''},
    {id:'load',name:'端部载荷',rev:'V1',value:'',solver:'CalculiX',externalCase:true,
     externalMesh:{...mesh.report,source,name:'tetra.inp'},externalBinding:binding}]}
  s.nodes.push({id:'plate',name:'顶板',type:'part',parent:'engine',rev:'V1'},n,
   {id:'req',name:'顶板要求',type:'req',parent:'plate',rev:'V1'},
   {id:'report',name:'强度验证',type:'doc',parent:'plate',rev:'D1'})
  s.lib.req={req:{desc:'端部载荷',list:[
   {id:'strength',name:'最大应力',mode:'上限',lo:150,unit:'MPa',sources:[]},
   {id:'movement',name:'最大位移',mode:'上限',lo:0.1,unit:'mm',sources:[]}]}}
  s.lib.docs={report:{kind:'md',version:1,parent:'plate',changes:[],body:'{{验证报告}}'}}
  s.activeCase={staticA:'load'}
  VE.open('cae',n.id)
  if(!await VE.session.flush())throw Error('合成工程保存失败')
  const entry=await externalSubmission(VE,n,binding,()=>{})
  await entry.prepare()
  const stamp='2026-12-21T00:00:00Z',extraction_id='extract-'+key,frd='9'.repeat(64)
  const result={...model,job_id:'job-'+key,ticket_id:'ticket-'+key,run_id:'run-'+key,request_id:entry.requestId,
   status:'completed',exit_code:0,finished_at:stamp,solver_sha256:'c'.repeat(64),
   max_displacement:.04,reaction_force:[0,0,10],outputs_sha256:{'mod.dat':'d'.repeat(64),'mod.frd':frd,'ccx.log':'e'.repeat(64)},
   stress:{max_mises:150.00000001,components:[150.00000001,0,0,0,0,0],node_id:44,normalized_node_id:4,
    element_ids:[9],normalized_element_ids:[1],source:'mod.frd',frd_sha256:frd,region:'all_nodes',averaging:'ccx_nodal_components'},
   extraction_id,extractions:[{extraction_id,status:'completed',started_at:stamp,finished_at:stamp,
    previous_extraction_id:null,message:'合成回执'}]}
  await entry.receipt(result)
  return result
 })
 const box=page.locator('[data-review-case]')
 const verify=async()=>{
  await page.locator('[data-ce=caseReview]').click()
  await expect(box).toContainText('端部载荷')
  await box.locator('[data-read-case]').click()
 }
 await verify()
 await expect(box).toContainText('最大位移 0.04 mm')
 await expect(box).toContainText('150.00000001 MPa')
 await expect(box).toContainText('节点平均分量计算，非积分点峰值')
 await box.locator('[data-ve=close]').click()
 await page.evaluate(()=>VE.open('req','req'))
 const metric=name=>page.locator('[data-mid="'+name+'"]')
 const form=page.locator('form.lib-dialog')
 const submit=()=>form.locator('[type=submit]').click()
 const action=k=>page.locator('[data-lib="'+k+'"]').first().click()
 const select=key=>form.locator('select[name=key]').selectOption(key)
 await metric('strength').locator('[data-lib=bind]').click()
 await select('staticA#load')
 await submit()
 await expect(form.locator('.lib-error')).toContainText('核对数据单位')
 await select('staticA#load#mises')
 await submit()
 await metric('movement').locator('[data-lib=bind]').click()
 await select('staticA#load')
 await submit()
 await expect(metric('strength').locator('td').nth(2)).toHaveText('150.00000001 MPa')
 await expect(metric('strength').locator('td').nth(4)).toHaveText('未达标')
 await expect(metric('movement').locator('td').nth(2)).toHaveText('0.04 mm')
 await expect(metric('movement').locator('td').nth(4)).toHaveText('达标')
 await action('report')
 await action('edit')
 await page.locator('.lib-editor').fill('{{验证报告}}\n端部应力 ')
 await action('reference')
 await select('staticA#load#mises')
 await submit()
 await expect(page.locator('.lib-editor')).toHaveValue(/\{\{分析结果:staticA#load#mises\}\}/)
 await action('save')
 await action('lock')
 await submit()
 await expect(page.locator('.lib-paper')).toContainText('固定报告 · 只读')
 const fixed=await page.evaluate(()=>({id:VE.active().id,snapshot:VE.requirementSnapshot(VE.active().id)}))
 const evidence=fixed.snapshot.evidence
 expect(evidence.runs).toHaveLength(1)
 expect(evidence.runs[0]).toMatchObject({id:job.run_id,ticket_id:job.ticket_id,stress:job.stress,max_displacement:.04})
 expect(evidence.readings.map(r=>[r.runIndex,r.x,r.u])).toEqual([[0,150.00000001,'MPa'],[0,.04,'mm'],[0,150.00000001,'MPa']])
 expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
 await page.reload()
 await expect(page.locator('.lib-paper')).toContainText('固定报告 · 只读')
 job.stress.frd_sha256='8'.repeat(64)
 await page.evaluate(()=>VE.open('req','req'))
 await metric('strength').locator('[data-lib=source]').first().click()
 await verify()
 await expect(box).toContainText('应力来源、区域、节点或平均方法不完整')
 await box.locator('[data-ve=close]').click()
 await page.evaluate(()=>VE.open('req','req'))
 await expect(metric('movement')).toContainText('待验证')
 await expect(metric('strength')).toContainText('待验证')
 await page.evaluate(id=>VE.open('docs',id),fixed.id)
 expect(await page.evaluate(id=>VE.requirementSnapshot(id),fixed.id)).toEqual(fixed.snapshot)
 await action('export')
 await form.locator('[name=format]').selectOption('md')
 const event=page.waitForEvent('download')
 await submit()
 const text=await readFile(await (await event).path(),'utf8')
 for(const value of ['最大位移 0.04 mm','150.00000001 MPa','未达标','原节点 44','相邻单元 9','非积分点峰值',
  'FRD '+'9'.repeat(64),job.run_id])expect(text).toContain(value)
 expect(text).not.toContain(job.stress.frd_sha256)
 expect(errors).toEqual([])
 expect(dispatches).toEqual([])
})
