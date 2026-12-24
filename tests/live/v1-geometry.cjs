'use strict'
const {chromium}=require(process.env.PLAYWRIGHT_PATH || '../../frontend/node_modules/playwright')
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const {join}=require('node:path')
const {readFileSync,writeFileSync,mkdirSync}=require('node:fs')
const {V1_URL:url,V1_TEST_WORK:work,V1_SHOTS:shots,V1_RESTART:restart}=process.env
const sha=bytes=>createHash('sha256').update(bytes).digest('hex')
const api=url+'api/personal/'
const read=path=>JSON.parse(readFileSync(join(work,path),'utf8'))
const save=(name,data)=>writeFileSync(join(work,name),JSON.stringify(data,null,2))
const sample=name=>join(__dirname,'../../examples/personal-v1',name+'.step')

async function scenario(label,test,expectedSubmits=1) {
  const browser=await chromium.launch({args:['--enable-unsafe-swiftshader'],...(process.env.V1_CHROME==='1'?{channel:'chrome'}:{})})
  const page=await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})
  const errors=[],submits=[]
  page.on('pageerror',e=>{errors.push(e.message);console.error(e.message)})
  page.on('request',r=>{
    if (r.method()==='POST' && r.url().endsWith('/jobs')) submits.push(r.url())
  })
  page.on('response',async r=>{
    if (r.status()>=400 && r.url().startsWith(api)) console.log(r.status(),(await r.text().catch(()=>'' )).slice(0,150))
  })
  page.setDefaultTimeout(16000)
  const act=k=>page.locator('[data-ve="'+k+'"]').first().click()
  const flush=async()=>assert.ok(await page.evaluate(()=>VE.session.flush()))
  const shot=async name=>{
    if (!shots) return
    mkdirSync(shots,{recursive:true})
    await page.screenshot({path:join(shots,label+'-'+name+'.png')})
  }
  const waitMesh=async hash=>{
    await page.waitForFunction(hash=>document.querySelector('[data-mesh-hash]')?.textContent===hash,hash)
    await page.locator('.vm-stage canvas').waitFor()
    await flush()
  }
  const mesh=async (file,length=0,order=1,profile='')=>{
    if (file) {
      await act('plus')
      await act('import')
      await page.locator('#stepfile').setInputFiles(file)
    } else await page.click('[data-settings]')
    if (profile) {
      await page.selectOption('[name=profile]',profile)
      assert.equal(await page.inputValue('[name=sizing]'),'manual')
      assert.equal(await page.inputValue('[name=order]'),'1')
      assert.ok(await page.locator('[name=order]').isDisabled())
    } else await page.selectOption('[name=sizing]',length?'manual':'auto')
    if (length) await page.fill('[name=length]',String(length/1000))
    if (!profile) await page.selectOption('[name=order]',String(order))
    const res=page.waitForResponse(r=>r.url().startsWith(api+'step-mesh?'),{timeout:75000})
    await page.click('#step-generate')
    const response=await res,info=await response.json()
    assert.ok(response.ok(),info.detail)
    if (profile) assert.equal(info.strategy,profile)
    await waitMesh(info.mesh_sha256)
    if(file) assert.equal(info.input_sha256,sha(readFileSync(file)))
    assert.equal(await page.textContent('[data-topology-hash]'),info.topology_sha256)
    const root=join(work,'step-mesh',info.mesh_id)
    const inp=readFileSync(join(root,'mesh.inp')),topo=readFileSync(join(root,'topology.json'))
    assert.equal(sha(inp),info.mesh_sha256)
    assert.equal(sha(topo),info.topology_sha256)
    return {info,inp:inp.toString(),topo:JSON.parse(topo)}
  }
  const backup=async()=>{
    await act('tab:flow:')
    await act('storage')
    await act('backup')
    const zip=page.waitForEvent('download')
    await page.click('#save-portable')
    await (await zip).saveAs(join(work,label+'.zip'))
    await flush()
  }
  try {
    await page.goto(url)
    await page.locator('.ve-nav').waitFor()
    await flush()
    await test({page,act,shot,waitMesh,mesh,backup,flush,submits,restart:restart==='1'})
    assert.deepEqual(errors,[])
    assert.equal(submits.length,restart==='1'?0:expectedSubmits)
  } catch(error) {
    await shot('failure')
    console.error((await page.locator('body').innerText()).slice(-780))
    throw error
  } finally {await browser.close()}
}
module.exports={scenario,api,work,read,save,sha,sample}
