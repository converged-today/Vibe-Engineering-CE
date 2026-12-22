// 第 08 章 AC-072。合成服务回执，所有请求均拦截，不读写工程。
import {test,expect} from '@playwright/test'
import {createHash} from 'node:crypto'

test('启动保护页显示离线原清单，异内容不上传，按原指纹补回后仍等待用户重新打开',async({page})=>{
  const file=Buffer.from('old'),workspace='a'.repeat(64),project='00000000-0000-4000-8000-000000000000'
  const headers={'X-VE-Workspace':workspace}
  const scope={revision:5,project_id:project}
  const entry={
    record_sha256:'d'.repeat(64),sha256:createHash('sha256').update(file).digest('hex'),
    filename:'支架.txt',bytes:file.length,version:2,document_id:'report',source_id:'doc1',system_id:'a',role:'report',
  }
  let attempts=0
  const unexpected=[]
  await page.route('**/api/personal/**',async route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname.slice('/api/personal/'.length)
    if(path==='session'&&req.method()==='GET')return route.fulfill({
      headers:{...headers,'X-VE-Project-Id':project,'X-VE-CAD-Damaged':'1'},json:{revision:5,state:{}},
    })
    if(path==='recovery'&&req.method()==='GET')return route.fulfill({headers,json:{checkpoints:[]}})
    if(req.headers()['x-ve-workspace']===workspace&&req.headers()['x-ve-project-id']===project){
      if(path==='archive-media/5'&&req.method()==='GET')return route.fulfill({headers,json:{
        ...scope,offset:0,has_more:false,records:[{...entry,status:attempts?'available':'offline'}],
      }})
      if(path==='archive-media/5/'+entry.record_sha256&&req.method()==='PUT'&&req.postDataBuffer()?.equals(file)){
        attempts++
        return route.fulfill({headers,json:{...scope,...entry,status:'available'}})
      }
    }
    unexpected.push(req.method()+' '+path)
    return route.abort()
  })
  await page.goto('/')
  const panel=page.locator('#shell section')
  await expect(panel).toContainText('支架.txt · D2 · 已离线')
  await expect(panel).toContainText(entry.sha256)
  const input=panel.locator('[type=file]')
  await input.setInputFiles({name:'支架.txt',mimeType:'text/plain',buffer:Buffer.from('new')})
  await expect(panel).toContainText('内容摘要不符')
  expect(attempts).toBe(0)
  await input.setInputFiles({name:'归档副本.txt',mimeType:'text/plain',buffer:file})
  await expect(panel).toContainText('已按原摘要补回')
  await expect(panel).toContainText('支架.txt · D2 · 已核验')
  await expect(panel.locator('input')).toHaveCount(0)
  await expect(page.locator('.ve-nav')).toHaveCount(0)
  await expect(page.getByRole('button',{name:'重新打开'})).toBeVisible()
  expect(attempts).toBe(1)
  expect(unexpected).toEqual([])
})
