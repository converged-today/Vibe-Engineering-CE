'use strict'
const {chromium} = require('../../frontend/node_modules/playwright')
const assert = require('node:assert/strict')
const {createHash} = require('node:crypto')
const {readFileSync,writeFileSync,mkdirSync} = require('node:fs')
const {join,dirname} = require('node:path')
const {V1_URL:url,V1_TEST_WORK:work,V1_RESTART:restart,V1_SHOTS:shots} = process.env
const archive = join(dirname(work),'test-cad.zip')
const hash = bytes=>createHash('sha256').update(bytes).digest('hex')
const summary = join(dirname(work),'cad-receipt.json')
async function main() {
  const browser = await chromium.launch(process.env.V1_CHROME==='1'?{channel:'chrome'}:{})
  const errors = []
  try {
    const page = await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})
    page.setDefaultTimeout(15000)
    page.on('pageerror',e=>errors.push(e.message))
    page.on('response',async r=>{
      if (r.status()>=400 && r.url().includes('/api/personal/')) console.log(r.status(),(await r.text().catch(()=>'' )).slice(0,190))
    })
    const action = k=>page.locator('[data-ve="'+k+'"]').first().click()
    const flush = async()=>assert.ok(await page.evaluate(()=>VE.session.flush()))
    const shot = async name=>{
      if (!shots) return
      mkdirSync(shots,{recursive:true})
      await page.screenshot({path:join(shots,name+'.png')})
    }
    const open = async()=>{
      await page.evaluate(()=>VE.open('cad','block'))
      await page.waitForFunction(()=>document.querySelector('.vr-editor')?.style.visibility==='visible'||document.querySelector('[data-again]'),null,{timeout:80000})
      if (await page.locator('[data-again]').count()) throw Error(await page.locator('.vr-load').innerText())
    }
    const inspect = ()=>page.evaluate(async()=>{
      const api = document.querySelector('.vr-editor').contentWindow.solidcraft
      const obj = await api.inspect({measure:true,timeline:'summary'})
      return {rib:await getSCRib(api),features:obj.timeline.length,volumes:obj.bodies.map(b=>b.volume_mm3)}
    })
    const check = async record=>{
      for (const item of [record.doc,record.preview]) {
        assert.match(item,/^[a-f0-9]{64}$/)
        const result = await fetch(url+'api/personal/blobs/'+item)
        assert.equal(result.status,200)
        const bytes = Buffer.from(await result.arrayBuffer())
        assert.equal(hash(bytes),item)
        if (item===record.doc) {
          assert.ok(bytes.toString().length>96000)
          assert.ok(JSON.parse(bytes).features.some(f=>f.step?.length>96000))
        } else assert.match(bytes.toString(),/^data:image\//)
      }
    }
    await page.goto(url)
    await page.waitForSelector('.ve-nav')
    await flush()
    if (restart==='0') {
      await page.evaluate(()=>VE.vt.select('block','V8-T1'))
      await open()
      const bytes = await page.evaluate(async()=>{
        const api = document.querySelector('.vr-editor').contentWindow.solidcraft
        await setSCRib(api,6)
        // 真实 STEP 作为非链接第二实体。仅考察文档及几何往返，不作为求解输入。
        const meta = await api.execute('file.export_step',{path:'block.step'})
        await api.execute('file.insert_step',{path:meta.path,reader:'solidcraft',link:false})
        await VE.flushCAD('block')
        return meta.bytes
      })
      const geometry = await inspect()
      console.log('SolidCraft STEP',bytes,geometry)
      assert.equal(geometry.rib,6)
      assert.ok(geometry.volumes.length && geometry.volumes.every(v=>v>0))
      await page.evaluate(()=>VE.actions.cadver('block'))
      await page.locator('#vsummary').fill('跨设备几何回读')
      await page.locator('#vnewrev').click()
      await page.waitForFunction(()=>!document.querySelector('#vnewrev') || document.querySelector('[data-err]')?.textContent,{},{timeout:30000})
      if (await page.locator('[data-err]').count()) throw Error(await page.locator('[data-err]').innerText())
      await page.evaluate(()=>VE.close())
      await flush()
      const record = await page.evaluate(async()=>{
        const r = VE.s.vt.parts.block.entries['V8-T1'].records.at(-1)
        const ref = VE.node('block').scDraft
        const raw = await VE.readSC(ref)
        const pic = await VE.readSC(r.preview)
        // 复现旧版浏览器索引，导出时应自动补齐，来源记录维持原样。
        const db = await new Promise((ok,no)=>{
          const q=indexedDB.open('ve.solidcraft.v1.'+VE.session.workspace,1)
          q.onupgradeneeded=()=>q.result.createObjectStore('content')
          q.onsuccess=()=>ok(q.result)
          q.onerror=()=>no(q.error)
        })
        await new Promise((ok,no)=>{
          const tx=db.transaction('content','readwrite')
          tx.objectStore('content').put(pic,'shotlegacy')
          tx.oncomplete=ok;tx.onabort=no
        })
        const preview=r.preview.blob_sha256
        r.preview={key:'shotlegacy'}
        VE.s.enabled.CLI=true
        VE.s.memory='private-marker'
        return {source:VE.session.workspace,doc:ref.blob_sha256,preview,chars:raw.length}
      })
      await check(record)
      await action('tab:flow:')
      await action('storage')
      await flush()
      await action('backup')
      await page.waitForFunction(()=>document.querySelector('#save-portable')||document.querySelector('#toast')?.textContent.includes('导出失败'))
      if (!await page.locator('#save-portable').count()) throw Error(await page.locator('#toast').innerText())
      await shot('portable-export')
      const next = page.waitForEvent('download')
      await page.locator('#save-portable').click()
      await (await next).saveAs(archive)
      const zip = readFileSync(archive)
      assert.equal(zip.subarray(0,2).toString(),'PK')
      writeFileSync(summary,JSON.stringify({...record,geometry,stepBytes:bytes,zipSize:zip.length,sha256:hash(zip)},null,2))
      assert.equal(await page.evaluate(()=>VE.s.vt.parts.block.entries['V8-T1'].records.at(-1).preview.key),'shotlegacy')
      console.log('PASS · 大文档、历史预览和旧索引导出',record.chars,zip.length)
    } else {
      const record = JSON.parse(readFileSync(summary))
      const zip = readFileSync(archive)
      assert.equal(hash(zip),record.sha256)
      assert.notEqual(await page.evaluate(()=>VE.session.workspace),record.source)
      assert.equal(await page.evaluate(async()=>(await indexedDB.databases()).length),0)
      assert.equal((await fetch(url+'api/personal/blobs/'+record.doc)).status,404)
      await action('storage')
      await flush()
      const before = await page.evaluate(()=>[VE.session.revision,VE.db().systems.length])
      const choose = async file=>{
        await page.locator('#impbk').click()
        const selecting=page.waitForEvent('filechooser')
        await page.locator('#recovery-file').click()
        await (await selecting).setFiles(file)
      }
      const response = page.waitForResponse(r=>r.url().endsWith('/portable/import'))
      await choose({name:'truncated.zip',mimeType:'application/zip',buffer:zip.subarray(0,-22)})
      assert.ok((await response).status()>=400)
      assert.equal(await page.locator('#confirmimport').count(),0)
      assert.deepEqual(await page.evaluate(()=>[VE.session.revision,VE.db().systems.length]),before)
      // 外来 JSON 即使猜中本地浏览器键也不能访问该键。
      const foreign=await page.evaluate(()=>{
        const copy=VE.exportState(VE.s)
        copy.nodes[1].scDraft={key:'scprivate'}
        return JSON.stringify({format:'VE-P1',state:copy})
      })
      await choose({name:'old.json',mimeType:'application/json',buffer:Buffer.from(foreign)})
      await page.locator('#toast').filter({hasText:'备份不能直接读取此设备的 CAD 文件'}).waitFor()
      assert.equal(await page.locator('#confirmimport').count(),0)
      assert.equal(await page.evaluate(async()=>(await indexedDB.databases()).length),0)
      await page.evaluate(()=>VE.toast(''))
      await choose(archive)
      await page.waitForFunction(()=>document.querySelector('#confirmimport')||/无效|缺少|层级|未经核验|找不到|直接读取/.test(document.querySelector('#toast')?.textContent))
      if (!await page.locator('#confirmimport').count()) throw Error(await page.locator('#toast').innerText())
      await shot('portable-import')
      await page.locator('#confirmimport').click()
      await page.waitForFunction(()=>VE.sys()!=='ice')
      await flush()
      await page.reload()
      await page.waitForSelector('.ve-nav')
      const copy = await page.evaluate(()=>{
        const row=VE.s.vt.parts.block.entries['V8-T1'].records.at(-1)
        return [VE.db().systems.length,VE.db().states.ice.rib,VE.s.rib,VE.s.enabled.CLI,VE.s.memory,
          VE.s.jobs.length,VE.node('block').scDraft.blob_sha256,row.ref.blob_sha256,row.preview.blob_sha256]
      })
      assert.deepEqual(copy,[before[1]+1,4,6,false,'',0,record.doc,record.doc,record.preview])
      await check(record)
      await open()
      const geometry=await inspect()
      assert.deepEqual(geometry,record.geometry)
      await shot('portable-reopened')
      // 通过独立浏览器模拟头修订损坏。早期保存点必须导出 ZIP，不能仅导出索引。
      await flush()
      const rescue=await browser.newPage()
      let writes=0
      await rescue.route('**/api/personal/session',async route=>{
        if (route.request().method()!=='GET') {writes++;return route.abort()}
        const response=await route.fetch()
        await route.fulfill({response,headers:{...response.headers(),'x-ve-cad-damaged':'1'}})
      })
      await rescue.goto(url)
      await rescue.getByText('当前保存点的 CAD 文件缺失',{exact:false}).waitFor()
      const saving=rescue.waitForEvent('download')
      await rescue.getByRole('button',{name:'导出备份'}).click()
      const recovered=await saving
      assert.ok(recovered.suggestedFilename().endsWith('.zip'))
      assert.equal(readFileSync(await recovered.path()).subarray(0,2).toString(),'PK')
      assert.equal(writes,0)
      await rescue.close()
      writeFileSync(join(work,'verified.json'),JSON.stringify({workspace:await page.evaluate(()=>VE.session.workspace),geometry,copy},null,2))
      console.log('PASS · 新浏览器、新端口和空工作区，坏包拒绝，原生几何、摘要、预览和副本隔离通过',geometry)
    }
    assert.deepEqual(errors,[])
  } finally {await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1})
