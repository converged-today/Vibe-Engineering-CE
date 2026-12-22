import {test,expect} from '@playwright/test'

test('工程变更独立翻页，旧事件与四类操作并存，拒绝冒用其他系统的操作',async({page})=>{
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  const start=await page.evaluate(async()=>{
    await VE.session.flush()
    VE.open('storage')
    return VE.session.eventCursor
  })
  const requests=[]
  await page.route('**/api/personal/events?**',async route=>{
    const request=route.request(),url=new URL(request.url()),headers=request.headers()
    if(url.searchParams.get('limit')!=='30')return route.continue()
    const after=Number(url.searchParams.get('after'))
    requests.push([request.method(),after])
    const event={seq:after+1,revision:after+2,kind:'session.saved',systems:['a'],metadata_changed:false,created_at:'2026-12-21'}
    if(requests.length!==1)event.domain_changes=[
      {kind:'design.promoted',from_revision:'V2-T1',to_revision:'V3'},
      {kind:'assembly.adopted',position:'02',from_revision:'V2',to_revision:'V3'},
      {kind:'result.accepted',origin:'demo'},
      {kind:'report.locked',source_id:'<img src=x>'}
    ].map(row=>({...row,reference_sha256:'a'.repeat(64),system_id:requests.length===2?'a':'b',object_id:'part'}))
    await route.fulfill({headers:{'X-VE-Workspace':headers['x-ve-workspace']},
      json:{project_id:headers['x-ve-project-id'],cursor:after+1,events:[event],has_more:true}})
  })
  await page.locator('[data-ve=projectHistory]').click()
  const list=page.locator('[data-events]')
  await expect(list).toContainText('保存点')
  await expect(list.locator('[data-operation]')).toHaveCount(0)
  await page.locator('[data-next]').click()
  await expect(list.locator('[data-operation]')).toHaveCount(4)
  await expect(list).toContainText('位置 02 · V2 → V3')
  await expect(list).toContainText('原文档 <img src=x>')
  await expect(list.locator('img')).toHaveCount(0)
  await page.locator('[data-next]').click()
  await expect(page.locator('dialog [role=status]')).toContainText('不匹配')
  await expect(list.locator('[data-operation]')).toHaveCount(0)
  expect(await page.evaluate(()=>VE.session.eventCursor)).toEqual(start)
  expect(requests.map(row=>row[0])).toEqual(['GET','GET','GET'])
})
