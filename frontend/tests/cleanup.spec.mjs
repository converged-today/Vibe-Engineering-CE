// AC-072 实际临时工程只读预览。删除交互用合成回执，真实文件复查另由隔离后端测试覆盖。
import {expect,test} from '@playwright/test'

test('存储页只清理预览范围，取消不写入，确认不发送路径或摘要',async({page})=>{
  await page.goto('/')
  await expect(page.locator('.ve-nav')).toBeVisible()
  await page.evaluate(()=>VE.open('storage'))
  const launch=page.locator('[data-ve=cleanup]')
  const box=page.locator('[data-cleanup]')
  await launch.click()
  await expect(box).toContainText('本次没有可以清理的文件')
  await expect(box.locator('[data-remove]')).toHaveCount(0)
  await page.keyboard.press('Escape')
  const confirmations=[]
  let preview
  await page.route('**/api/personal/cleanup/*',route=>{
    const r=route.request(),args=r.postDataJSON()
    const headers={'X-VE-Workspace':r.headers()['x-ve-workspace']}
    if(r.url().endsWith('/preview')){
      preview={preview_id:'cleanup-'+'a'.repeat(32),revision:args.revision,project_id:r.headers()['x-ve-project-id']}
      return route.fulfill({headers,json:{...preview,candidates:[{sha256:'b'.repeat(64),bytes:128}],
        bytes:128,skipped:0,protected:12,staged:1}})
    }
    confirmations.push(args)
    return route.fulfill({headers,json:{...preview,removed:0,skipped:1,bytes:0}})
  })
  await launch.click()
  await expect(box).toContainText('128 字节')
  await box.getByText('取消').click()
  expect(confirmations).toEqual([])
  await launch.click()
  await box.locator('[data-remove]').click()
  await expect(box).toContainText('释放 0 字节，跳过 1 个')
  expect(confirmations).toEqual([{preview_id:preview.preview_id,confirmed:true}])
})
