'use strict'
// 第 08、09 章。由 v1-suite.py 提供独立工作区和测试服务，不连接用户工程。
const assert = require('node:assert/strict')
const {createHash} = require('node:crypto')
const {chromium} = require('../../frontend/node_modules/playwright')
const {V1_URL:url,V1_TEST_WORK:work,V1_CHROME} = process.env
const sha = data => createHash('sha256').update(data).digest('hex')
const path = item => new URL(item.url()).pathname
const stream = '/api/personal/project-events'

async function main(){
  assert.ok(work && url && ['127.0.0.1','localhost'].includes(new URL(url).hostname),'请通过隔离测试套件启动')
  const browser = await chromium.launch({args:['--enable-unsafe-swiftshader'],...(V1_CHROME==='1'?{channel:'chrome'}:{})})
  try{
    const page = await browser.newPage({locale:'zh-CN',viewport:{width:1630,height:970}})
    page.setDefaultTimeout(15000)
    const failures=[],writes=[],dispatch=[],reads=[]
    page.on('pageerror',e=>failures.push(e.message))
    page.on('request',r=>{
      const p=path(r)
      if(r.method()==='POST'&&p.startsWith(stream+'/'))writes.push(r)
      if(!['GET','HEAD','OPTIONS'].includes(r.method()) &&
          /\/(?:[\w-]*jobs?|mesh-plans|analysis-trials|queue|scheduler|agent)(?:\/|$)/.test(p))dispatch.push(p)
    })
    page.on('response',r=>{
      if(path(r).startsWith('/api/personal/')&&!r.ok())failures.push(r.status()+' '+path(r))
      if(r.request().method()==='GET'&&path(r).includes('/blobs/'))reads.push(r)
    })
    const click=k=>page.locator('[data-ve="'+k+'"]').first().click()
    const flush=async()=>assert.ok(await page.evaluate(()=>VE.session.flush()))
    const history=async()=>{
      if(!await page.locator('[data-ve=projectHistory]').isVisible())await click('storage')
      await page.getByRole('heading',{name:'本地存储与恢复'}).waitFor()
      await flush()
      await click('projectHistory')
      await page.locator('[data-events] section').first().waitFor()
      const promise=page.waitForResponse(r=>path(r)===stream&&r.request().method()==='GET')
      await page.locator('#vedlg [data-stream]').click()
      const first=await promise
      assert.ok(first.ok())
      await page.locator('[data-activity] [data-event]').first().waitFor()
      return first
    }
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    await flush()
    const first=await history()
    assert.equal(new URL(first.url()).searchParams.has('after'),false)
    const initial=await first.json()
    assert.ok(initial.events.some(e=>e.kind==='session.saved'))
    assert.equal(writes.length,0)
    const sync=page.waitForResponse(r=>path(r)===stream+'/sync')
    await page.locator('#vedlg [data-sync]').click()
    const receipt=await (await sync).json()
    assert.equal(receipt.kind,'project.synced')
    assert.equal(receipt.added,0)
    assert.equal(receipt.project_id,initial.project_id)
    assert.deepEqual(writes.map(path),[stream+'/validate',stream+'/sync'])
    for(const req of writes){
      assert.equal(req.headers()['idempotency-key'],receipt.request_id)
      assert.deepEqual(req.postDataJSON(),{command:'project.events.sync',expected_revision:initial.revision})
    }
    const event=page.locator('[data-activity] [data-event="project.synced"]')
    await event.waitFor()
    assert.match(await event.innerText(),/登记执行记录[\s\S]*新增 0 条/)
    const bookmark=await page.evaluate(()=>JSON.parse(sessionStorage.getItem(
      've.project-events.'+VE.session.workspace+'.'+VE.session.projectId)))
    assert.deepEqual(bookmark,{after:receipt.seq,anchor:receipt.id})
    await page.keyboard.press('Escape')

    // 保留末块短于 1 MiB 的 UTF-8 原件，导入后、重开后均核对原始字节和快照。
    const size=1024**2, bytes=Buffer.concat([Buffer.alloc(size,0x20),Buffer.from('原件末块 A-10\n')])
    const hash=sha(bytes), blob='/api/personal/blobs/'+hash
    async function verify(){
      await page.locator('[data-original]').filter({hasText:'已核验原件'}).waitFor()
      const response=reads.filter(r=>path(r)===blob).at(-1)
      assert.equal(response.headers()['x-ve-blob-manifest'],'1')
      const manifest=await response.json()
      assert.equal(manifest.sha256,hash)
      assert.equal(manifest.size,bytes.length)
      assert.deepEqual(manifest.chunk_sha256,[sha(bytes.subarray(0,size)),sha(bytes.subarray(size))])
      for(const [i,digest] of manifest.chunk_sha256.entries()){
        const block=reads.find(r=>path(r)===blob+'/chunks/'+i&&r.headers()['x-ve-blob-snapshot']===manifest.snapshot)
        assert.ok(block,'缺少块 '+i)
        assert.equal(block.headers()['x-ve-blob-sha256'],hash)
        assert.equal(block.headers()['x-ve-chunk-sha256'],digest)
        assert.equal(sha(await block.body()),digest)
      }
      reads.length=0
    }
    await page.evaluate(()=>VE.open('docs'))
    const chooser=page.waitForEvent('filechooser')
    await page.locator('[data-lib="import"]').first().click()
    await (await chooser).setFiles({name:'登记核对.txt',mimeType:'text/plain',buffer:bytes})
    await verify()
    const doc=await page.evaluate(()=>VE.active().id)
    await flush()
    await page.reload()
    await page.locator('.ve-nav').waitFor()
    if(!await page.evaluate(id=>VE.active().k==='docs'&&VE.active().id===id,doc))
      await page.evaluate(id=>VE.open('docs',id),doc)
    await verify()
    const resumed=await history()
    const query=new URL(resumed.url()).searchParams
    assert.equal(query.get('after'),String(bookmark.after))
    assert.equal(query.get('anchor'),bookmark.anchor)
    const after=await resumed.json()
    assert.equal(after.project_id,initial.project_id)
    assert.equal(after.events[0].seq,bookmark.after+1)
    assert.ok(after.events.every(e=>e.kind==='session.saved'))
    assert.equal(await event.count(),0)
    assert.equal(writes.length,2)
    assert.deepEqual(dispatch,[])
    assert.deepEqual(failures,[])
    console.log('PASS · 工程事件首次读取、登记 0 条执行记录、刷新后按原游标续读，附件两块逐项复核，未触发作业。')
  }finally{
    await browser.close()
  }
}
main().catch(e=>{console.error(e);process.exitCode=1})
