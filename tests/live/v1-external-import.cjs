'use strict'
// AC-033 · 无 CAD 的系统检查和已存在 STEP 网格的节点检查，两者均禁止建立绑定。
const assert=require('node:assert/strict')
const {readFileSync,writeFileSync}=require('node:fs')
const {join}=require('node:path')
const {scenario,api,work,read,save,sample,sha}=require('./v1-geometry.cjs')

const label='external-import'
const input='*NODE,NSET=NALL\n1,0,0,0\n2,1,0,0\n3,0,1,0\n4,0,0,1\n*ELEMENT,TYPE=C3D4,ELSET=EALL\n7,1,2,3,4'
const invalid=[
  ['empty',input+'\n*NSET,NSET=SIDE\n** 空集',8,'空集'],
  ['duplicate',input+'\n*NODE\n2,2,0,0',9,'节点编号重复'],
  ['unsupported',input.replace('C3D4','C3D6'),6,'不支持的单元类型'],
  ['missing',input.replace('7,1,2,3,4','7,1,2,3,9'),7,'缺失节点 9'],
  ['reverse',input.replace('7,1,2,3,4','7,2,1,3,4'),7,'方向反向'],
  ['flat',input.replace('4,0,0,1','4,1,1,0'),7,'退化'],
  ['emptySurface',input+'\n*SURFACE,NAME=TOP',8,'空集']
]
const json=x=>JSON.parse(JSON.stringify(x))
scenario(label,async({page,act,mesh,shot,flush,restart,submits,backup,waitMesh})=>{
  const writes=[],failures=[]
  page.on('request',r=>{
    if (r.url().startsWith(api) && !['GET','HEAD'].includes(r.method()))
      writes.push([r.method(),new URL(r.url()).pathname.slice('/api/personal/'.length)])
  })
  const dialog=page.locator('#vedlg')
  const report=dialog.locator('article')
  const commit=dialog.locator('[data-ce=register]')
  const choose=path=>dialog.getByLabel('选择 INP 网格').setInputFiles(path)
  const open=async()=>{
    await act('plus')
    await act('import')
    await page.click('[data-external-import]')
    await commit.waitFor()
    assert.equal(await dialog.locator('.ve-dtitle').innerText(),'导入外部网格 · 只读检查')
  }
  const snapshot=async()=>json(await page.evaluate(()=>({
    independent:VE.s.externalMesh,nodes:VE.s.nodes.filter(n=>n.stepMesh).map(n=>({
      id:n.id,stepMesh:n.stepMesh,externalMesh:n.externalMesh
    })),jobs:VE.s.jobs.length,runs:VE.s.runs.length
  })))
  const checkSaved=async (summary,name)=>{
    const saved=dialog.locator('[data-saved]')
    await saved.getByText('外部网格检查摘要 · 未绑定').waitFor()
    await dialog.locator('[data-ce=quality]').click()
    const text=await saved.innerText()
    for (const key of [summary.name,summary.source.blob_sha256,'禁止自动换版和求解']) assert.ok(text.includes(key))
    assert.equal(summary.bound,false)
    assert.equal(summary.mapped,false)
    const res=await fetch(api+'blobs/'+summary.source.blob_sha256)
    assert.ok(res.ok)
    assert.equal(sha(Buffer.from(await res.arrayBuffer())),summary.source.blob_sha256)
    await shot(name)
    await page.keyboard.press('Escape')
  }
  const checkWrites=()=>{
    assert.deepEqual(submits,[])
    assert.ok(writes.every(([m,p])=>m==='PATCH'&&p==='session'||m==='PUT'&&(p==='session'||p.startsWith('blobs/'))||
      m==='POST'&&(p==='step-mesh'||p==='portable/export')),JSON.stringify(writes))
    assert.equal(writes.filter(([,p])=>p==='step-mesh').length,restart?0:1)
  }
  if (restart) {
    const state=read(label+'.json')
    assert.deepEqual(await snapshot(),state.after)
    // 只替换浏览器收到的一个响应，不碰磁盘原件。旧摘要不能掩盖错误的原件。
    const blob=api+'blobs/'+state.after.independent.source.blob_sha256
    await page.route(blob,async route=>{
      const response=await route.fetch()
      await route.fulfill({response,body:Buffer.from(input)})
    },{times:1})
    await open()
    await dialog.getByText(/原文件缺失、损坏或摘要不符/).waitFor()
    assert.ok(await commit.isDisabled())
    await shot('restart-mismatch')
    await page.keyboard.press('Escape')
    await open()
    await checkSaved(state.after.independent,'restart-independent')
    const [node]=state.after.nodes
    await act('tab:stepMesh:'+node.id)
    await waitMesh(node.stepMesh.versions[0].mesh.blob_sha256)
    await page.click('[data-external-mesh]')
    await checkSaved(node.externalMesh,'restart-node')
    assert.deepEqual(await snapshot(),state.after)
    assert.equal(sha(readFileSync(join(work,label+'.zip'))),state.backup_sha256)
    checkWrites()
    save(label+'-restart.json',{writes,submits,after:await snapshot()})
    console.log('PASS',label,'两处原件与摘要重启后核对一致，零新增网格、绑定和作业')
    return
  }
  const before=await snapshot()
  assert.deepEqual(before.nodes,[])
  await open()
  await shot('empty-dialog')
  await dialog.locator('[data-ce=sample]').click()
  await dialog.locator('[data-ce=register]:enabled').waitFor()
  assert.ok((await report.innerText()).includes('4 / 1'))
  await shot('sample')
  const baseline=writes.filter(([,p])=>p!=='session').length
  // 人为延迟一次合法文件的读取，核对换文件后旧检查不会重新打开保存按钮。
  await page.evaluate(()=>{
    const original=File.prototype.arrayBuffer
    File.prototype.arrayBuffer=function(){
      File.prototype.arrayBuffer=original
      return new Promise(resolve=>{
        window.finishRead=async()=>resolve(await original.call(this))
      })
    }
  })
  await choose({name:'earlier.inp',mimeType:'text/plain',buffer:Buffer.from(input)})
  await page.waitForFunction(()=>!!window.finishRead)
  for (const [key,text,line,diagnosis] of invalid) {
    const file=join(work,key+'.inp')
    writeFileSync(file,text)
    await choose(file)
    await report.getByText(new RegExp('第 '+line+' 行 · .*'+diagnosis)).first().waitFor()
    if (key==='empty') {
      await page.evaluate(async()=>{await window.finishRead();delete window.finishRead})
      await flush()
      assert.ok((await report.innerText()).includes('空集'))
    }
    assert.ok(await commit.isDisabled())
    assert.deepEqual(await snapshot(),before)
    failures.push({key,sha256:sha(text),line,diagnosis,report:await report.innerText(),bound:false})
    await shot(key)
  }
  assert.equal(writes.filter(([,p])=>p!=='session').length,baseline)
  const valid=input+'\n*NSET,NSET=SIDE,GENERATE\n1,3,1\n*SURFACE,NAME=TOP,TYPE=ELEMENT\nEALL,S1'
  const path=join(work,'独立网格.inp')
  writeFileSync(path,valid)
  await choose(path)
  await dialog.locator('[name=unit]').selectOption('cm')
  await report.getByText('1.0000 cm³').waitFor()
  await dialog.locator('[data-ce=quality]').click()
  await report.getByText('10 × 10 × 10').waitFor()
  await shot('valid')
  await commit.click()
  await dialog.waitFor({state:'hidden'})
  await flush()
  const {independent}=await snapshot()
  assert.equal(independent.source.blob_sha256,sha(valid))
  assert.equal(independent.unit,'cm')
  assert.deepEqual(independent.bounds_mm,[0,0,0,10,10,10])
  assert.deepEqual(independent.sets.map(x=>x.count),[4,1,3,1])
  assert.deepEqual(await snapshot(),{...before,independent})
  const {info,inp}=await mesh(sample('cube'),2,1)
  const original=await snapshot()
  await page.click('[data-external-mesh]')
  assert.equal(await dialog.locator('[data-saved]').count(),0)
  await choose(join(work,'step-mesh',info.mesh_id,'mesh.inp'))
  await report.getByText(info.nodes+' / '+info.elements).waitFor()
  await commit.click()
  await dialog.waitFor({state:'hidden'})
  await flush()
  const after=await snapshot(),[node]=after.nodes
  assert.equal(node.externalMesh.source.blob_sha256,sha(inp))
  assert.equal(node.externalMesh.unit,'mm')
  assert.equal(node.externalMesh.points,info.nodes)
  assert.equal(node.externalMesh.count,info.elements)
  assert.deepEqual(after,{...original,nodes:[{...original.nodes[0],externalMesh:node.externalMesh}]})
  await page.click('[data-external-mesh]')
  await checkSaved(node.externalMesh,'same-bytes-unbound')
  await page.click('[data-external-mesh]')
  await choose(join(work,'reverse.inp'))
  await report.getByText(/方向反向/).waitFor()
  assert.ok(await commit.isDisabled())
  await page.keyboard.press('Escape')
  await flush()
  assert.deepEqual(await snapshot(),after)
  await backup()
  checkWrites()
  save(label+'.json',{failures,before,original,after,writes,submits,backup_sha256:sha(readFileSync(join(work,label+'.zip')))})
  console.log('PASS',label,failures.length,'份异常禁止保存，独立原件和 Gmsh 文件分别留存，零绑定和求解')
},0).catch(error=>{console.error(error);process.exitCode=1})
