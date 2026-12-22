// AC-052 合成浏览器回归。独立内存工程和力学接口，无真实派发或样件依赖。
import {test,expect} from '@playwright/test'
import {readFile} from 'node:fs/promises'
import {part,sample} from './statics-fixture.js'

async function fixture(page){
  const headers={'X-VE-Workspace':'statics-synthetic','X-VE-Mechanics-V3':'1','X-VE-Models':'1'}
  const records=[],errors=[],writes=[],fields=[],mock={}
  let state=null,revision=0
  page.on('pageerror',e=>errors.push(e.message))
  await page.route('**/api/**',async route=>{
    const req=route.request(),path=new URL(req.url()).pathname.replace('/api/personal/','')
    const answer=json=>route.fulfill({headers,json})
    if(path==='session'){
      if(req.method()==='GET')return answer({state,revision})
      if(req.method()==='PUT'&&req.postDataJSON().expected_revision===revision){
        state=req.postDataJSON().state
        return answer({revision:++revision})
      }
    }
    if(req.method()!=='GET')writes.push(path)
    if(path==='statics/jobs')return answer({jobs:records.map(r=>r.job)})
    if(path.endsWith('jobs'))return answer({jobs:[]})
    const record=records.find(({job})=>path.split('/')[2]===job.job_id)
    if(record){
      if(path.endsWith('/field')){
        const {job_id,run_id,input_sha256,mesh_id,model_id}=record.job
        fields.push(run_id)
        const payload={job_id,run_id,input_sha256,mesh_id,model_id,frd_sha256:record.field.frd_sha256,field:record.field}
        return answer(mock.field?await mock.field(structuredClone(payload)):payload)
      }
      return answer(record.job)
    }
    return route.fulfill({headers,status:404,json:{}})
  })
  await page.goto('/')
  await expect(page.locator('.fl-plot')).toBeVisible()
  const {scope,node}=await page.evaluate(node=>{
    VE.s.nodes.push(node)
    VE.initRevisions?.()
    VE.vt.init()
    return {node,scope:{s:{projectId:VE.s.projectId,systemKey:VE.sys()},
      session:{workspace:VE.session.workspace,projectId:VE.session.projectId}}}
  },part())
  for(const i of [1,2,3])records.push(await sample(scope,node,i))
  records.push(await sample({...scope,s:{...scope.s,systemKey:'foreign'}},node,4))
  const [a,b,c]=records.map(r=>r.job)
  await page.evaluate(job=>VE.open('staticResult',job.job_id+'~'+job.run_id),a)
  const left=page.locator('[data-static-side=left]'),right=page.locator('[data-static-side=right]')
  const select=page.locator('[data-compare-run]'),status=page.locator('[data-compare-status]')
  await expect(left.locator('canvas').first()).toBeVisible()
  await page.locator('[data-compare-statics]').click()
  await expect(status).not.toHaveText('核对原工况与运行来源…')
  await expect(select,await status.textContent()).toBeEnabled()
  await expect(select.locator('option')).toHaveCount(3)
  expect(fields).toEqual([a.run_id])
  await expect(right).toBeHidden()
  const check=()=>{expect(writes).toEqual([]);expect(errors).toEqual([])}
  return {left,right,select,status,a,b,c,mock,fields,check}
}

test('静力双视口按票据各查原值和 CSV，同步旋转缩放与独立剖面',async({page})=>{
  const {left,right,select,status,a,b,fields,check}=await fixture(page)
  await select.selectOption(b.run_id)
  await expect(right.locator('canvas').first()).toBeVisible()
  expect(fields).toEqual([a.run_id,b.run_id])
  const sync=page.locator('[data-sync-camera]')
  await expect(status).toContainText('相机已同步 · 两侧各自适配变形和图例范围')
  await left.locator('.s-vbar select').selectOption('2')
  await expect(right.locator('.s-vbar select')).toHaveValue('2')
  await right.locator('[data-tool=plus]').click()
  await expect(left.locator('.s-vbar span')).toHaveText('120%')
  await sync.uncheck()
  await expect(status).toContainText('相机独立 · 两侧各自适配变形和图例范围')
  await right.locator('[data-tool=fit]').click()
  await expect(left.locator('.s-vbar span')).toHaveText('120%')
  await expect(right.locator('.s-vbar span')).toHaveText('100%')
  await sync.check()
  await expect(status).toContainText('相机已同步 · 两侧各自适配变形和图例范围')
  await expect(right.locator('.s-vbar span')).toHaveText('120%')
  await right.locator('[data-tool=cut]').click()
  await expect(left.locator('[data-tool=cut]')).toHaveAttribute('aria-pressed','false')
  await right.locator('[name=shape]').selectOption('deformed')
  await expect(left.locator('[name=shape]')).toHaveValue('original')
  for(const [side,job,key,value] of [[left,a,'Uz','0.01 mm'],[right,b,'Sxx','2 MPa']]){
    await expect(side.locator('[data-source]')).toContainText(job.ticket_id)
    await side.locator('[name=field]').selectOption(key)
    await side.locator('[name=node]').fill('4')
    await side.locator('[data-probe]').click()
    await expect(side.locator('[data-probe-raw]')).toHaveText('N4 · '+key+' = '+value)
    const pending=page.waitForEvent('download')
    await side.locator('[data-action=csv]').click()
    const download=await pending
    expect(download.suggestedFilename()).toBe(job.run_id+'-nodes.csv')
    const lines=(await readFile(await download.path(),'utf8')).split('\r\n')
    expect(lines).toHaveLength(5)
    expect(lines[4].split(',').slice(0,4)).toEqual([job.run_id,job.input_sha256,job.results.frd_sha256,'4'])
    expect(Number(lines[4].split(',').at(-1))).toBe(job.results.max_mises_mpa)
  }
  await page.locator('[data-close-compare]').click()
  await expect(page.locator('.vs-result')).toHaveCount(1)
  await expect(left.locator('[data-probe-raw]')).toHaveText('N4 · Uz = 0.01 mm')
  check()
})

test('第二场身份互换、节点值损坏均拒绝，迟到的旧选择不覆盖当前运行',async({page})=>{
  const {left,right,select,status,a,b,c,mock,fields,check}=await fixture(page)
  mock.field=data=>({...data,run_id:a.run_id})
  await select.selectOption(b.run_id)
  await expect(status).toContainText('原始场')
  await expect(right).toBeHidden()
  mock.field=data=>{data.field.stress_mpa[3][0]=999;return data}
  await select.selectOption(b.run_id)
  await expect(status).toContainText('静力结果不完整')
  await expect(right).toBeHidden()
  let resume
  mock.field=data=>data.run_id===b.run_id?new Promise(resolve=>{resume=()=>resolve(data)}):data
  await select.selectOption(b.run_id)
  await expect.poll(()=>fields.length).toBe(4)
  await select.selectOption(c.run_id)
  await expect(right.locator('.vs-run')).toContainText(c.run_id)
  const late=page.waitForResponse(r=>r.url().endsWith(b.job_id+'/field'))
  resume()
  await (await late).finished()
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))))
  await expect(right.locator('.vs-run')).toContainText(c.run_id)
  await expect(left.locator('.vs-run')).toContainText(a.run_id)
  check()
})
