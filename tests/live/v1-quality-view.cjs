'use strict'
// AC-034 独立视图测试。以本机生成的两份拒绝报告和可选通过报告为输入，不连接工作区或派发任务。
const assert=require('node:assert/strict')
const {readFileSync,writeFileSync,mkdirSync}=require('node:fs')
const {resolve,join}=require('node:path')
const {chromium}=require('../../frontend/node_modules/playwright')
const {build}=require('node:module').createRequire(resolve(__dirname,'../../frontend/package.json'))('vite')
const root=resolve(__dirname,'../../frontend')
const [dest,first,second,...accepted]=process.argv.slice(2)
assert.ok(dest && first && second,'node tests/live/v1-quality-view.cjs <outDir> <sliver1.json> <sliver2.json> [accepted.json]')
const dir=resolve(dest)
const read=file=>JSON.parse(readFileSync(file,'utf8').replace(/^\uFEFF/,''))
const save=(name,item)=>writeFileSync(join(dir,name+'.json'),JSON.stringify(item,null,2))
const failed=c=>c.min_sicn<.01 || c.det_jac_mm3<=0
const ids=rows=>rows.map(c=>c.id).sort((a,b)=>a-b)
const worstFirst=(a,b)=>a.min_sicn-b.min_sicn||a.id-b.id

// 独立拾取对照。在模型空间用视线与所有四面体的四个角点面求交。
// 这些 STEP 采用直边二次单元，核对时不使用前端三角形索引和外表面提取。
function rayHit({points,cells},box,x,y) {
  const map=new Map(points.map(([id,...p])=>[id,p]))
  const low=[1,2,3].map(i=>Math.min(...points.map(p=>p[i])))
  const high=[1,2,3].map(i=>Math.max(...points.map(p=>p[i])))
  const sub=(a,b)=>a.map((v,i)=>v-b[i])
  const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
  const cross=([a,b,c],[x,y,z])=>[b*z-c*y,c*x-a*z,a*y-b*x]
  const d=Math.hypot(...sub(high,low))*1.41/Math.min(box.width,box.height)
  const u=d*(Math.floor(x-box.x)+.5-box.width/2)
  const v=d*(box.height/2-Math.floor(y-box.y)-.5)
  const cy=Math.cos(-.5),sy=Math.sin(-.5),cp=Math.cos(-.8),sp=Math.sin(-.8)
  const right=[cy,-sy,0],up=[cp*sy,cp*cy,sp],towards=cross(right,up)
  const origin=low.map((lo,i)=>(lo+high[i])/2+u*right[i]+v*up[i])
  let depth=-Infinity,hit=0
  for (const c of cells) {
    const p=c.nodes.slice(0,4).map(id=>map.get(id))
    for (let i=0;i<4;i++) {
      const a=p[i],ab=sub(p[(i+1)%4],a),ac=sub(p[(i+2)%4],a)
      const h=cross(towards,ac),det=dot(ab,h)
      if (!det) continue
      const r=sub(origin,a),s=dot(r,h)/det
      if (s<0 || s>1) continue
      const q=cross(r,ab),t=dot(towards,q)/det
      if (t<0 || s+t>1) continue
      const z=dot(ac,q)/det
      if (z>depth) {depth=z;hit=c.id}
    }
  }
  return hit
}

async function bundle() {
  const entry='quality-test'
  // 真实 shell + V1 样式 + 质量模块。测试不加载会话，也不读写工程目录。
  await build({root,configFile:false,logLevel:'warn',
    plugins:[{name:entry,resolveId(id){if(id===entry) return '\0'+entry},
      load(id) {
        if (id==='\0'+entry) return [
          "import '/src/v1/base.css'", "import '/src/v1/cae.css'", "import '/src/v1/icons.js'",
          "import '/src/v1/shell.js'", "import {openMeshQuality} from '/src/v1/mesh-quality.js'",
          "VE.s={active:'flow:',tabs:[{key:'flow:',k:'flow'}],nodes:[]};VE.session={queue(){}};VE.vt={init(){},restoreView(){}}",
          'window.backs=0;window.show=report=>openMeshQuality(VE,report,()=>{window.backs++})'
        ].join('\n')
      }}],
    build:{outDir:join(dir,'dist'),emptyOutDir:false,cssCodeSplit:false,
      rollupOptions:{input:entry,output:{entryFileNames:'quality.js',assetFileNames:'[name][extname]'}}}})
}

async function run(page) {
  const logs=[],errors=[],outgoing=[]
  page.on('pageerror',e=>{errors.push(e.message);console.error(e)})
  page.on('console',m=>{if(m.type()==='error') errors.push(m.text())})
  page.setDefaultTimeout(7000)
  const html='<html lang="zh-CN"><meta charset="utf-8"><link rel="stylesheet" href="/style.css"><body>'+
    '<div id="shell"></div><div id="jlayer"></div><dialog id="vedlg"></dialog><div id="toast"></div>'+
    '<script type="module" src="/quality.js"></script></body></html>'
  await page.route('**/*',r=>{
    const key=new URL(r.request().url()).pathname
    if (key==='/') return r.fulfill({contentType:'text/html',body:html})
    if (['/style.css','/quality.js'].includes(key)) return r.fulfill({path:join(dir,'dist',key)})
    outgoing.push(key)
    return r.abort()
  })
  await page.addInitScript(()=>{
    // 关闭弹窗后应释放视口尺寸、DOM 销毁监测器。
    window.active=new Set()
    for (const key of ['ResizeObserver','MutationObserver']) {
      window[key]=class extends window[key] {
        observe(...args){if(args[0] instanceof Element) window.active.add(this);super.observe(...args)}
        disconnect(){window.active.delete(this);super.disconnect()}
      }
    }
  })
  await page.goto('http://localhost/')
  const baseline=await page.evaluate(()=>window.active.size)
  const shot=async name=>page.screenshot({path:join(dir,name+'.png')})
  const q=name=>page.locator('[data-quality-'+name+']')
  const panel=q('view'),canvas=q('canvas')
  async function show(report) {
    const elapsed=await page.evaluate(report=>{
      const before=performance.now()
      window.show(report)
      return performance.now()-before
    },report)
    if (await q('error').count()) throw Error(await q('error').innerText())
    await canvas.waitFor()
    assert.equal(await panel.getAttribute('data-status'),report.status)
    return elapsed
  }
  async function check(cell) {
    assert.equal(await panel.getAttribute('data-selected'),String(cell.id))
    assert.equal(await q('row="'+cell.id+'"').getAttribute('aria-pressed'),'true')
    assert.equal(await q('detail').getAttribute('data-body'),String(cell.body))
    const text=await q('detail').innerText()
    for (const key of [cell.nodes.join('、'),cell.min_sicn,cell.det_jac_mm3,cell.edge_ratio??'零边'])
      assert.ok(text.includes(String(key)),key+' '+text)
    assert.equal(await q('trace').getAttribute('data-quality-trace'),String(cell.id))
  }
  for (const file of [first,second,...accepted]) {
    const raw=read(file),report=raw.quality??raw
    const {cells,points,status,element_type}=report,tag=status+'-'+element_type+'-'+cells.length
    const start=await show(report)
    const problem=cells.filter(failed)
    const warn=cells.filter(c=>!failed(c)&&c.min_sicn<.1)
    const worst=cells.slice().sort(worstFirst)[0]
    const stats={tag,start_ms:start,nodes:points.length,count:cells.length,failed:problem.length,warnings:warn.length,worst}
    assert.equal(await q('row').count(),Math.min(30,cells.length))
    assert.equal((await q('bin').locator('strong').allTextContents()).reduce((s,c)=>s+Number(c),0),cells.length)
    if (status==='rejected') {
      assert.equal(worst.id,595)
      assert.equal(problem.length,18)
      assert.ok((await q('reason').innerText()).includes(report.reason))
    }
    await shot(tag+'-initial')
    const bin=q('bin').locator('strong').filter({hasText:/^[1-9]/}).first()
    const count=Number(await bin.innerText())
    await bin.click()
    assert.equal(+await panel.getAttribute('data-count'),count)
    await q('filter="failed"').click()
    assert.equal(+await panel.getAttribute('data-count'),problem.length)
    if (problem.length) {
      // 根据共用节点表独立计算筛选集合的投影，核对从内部露出的单元。
      const nodes=new Set(problem.flatMap(c=>c.nodes))
      const subset={cells:problem,points:points.filter(p=>nodes.has(p[0]))}
      const bounds=await canvas.boundingBox()
      const {x,y,width:w,height:h}=bounds
      let hit=0
      for (let j=22;j<78&&!hit;j+=3) {
        for (let i=30;i<70&&!hit;i+=2) {
          const a=x+w/2+(i-50)*h/100,b=y+j*h/100
          hit=rayHit(subset,bounds,a,b)
          if (!hit) continue
          await page.mouse.click(a,b)
          await check(cells[hit-1])
        }
      }
      assert.ok(hit)
      stats.groupHit=hit
      await shot(tag+'-failed')
      const sample=problem.slice().sort(worstFirst)[1]
      await q('row="'+sample.id+'"').click()
      await check(sample)
    }
    await q('worst').click()
    await check(worst)
    assert.equal(await panel.getAttribute('data-mode'),'focus')
    stats.internal=await q('detail').getAttribute('data-internal')==='true'
    if (status==='rejected') assert.ok(stats.internal)
    await shot(tag+'-worst')
    const pending=page.waitForEvent('download')
    await q('export').click()
    const path=join(dir,tag+'-set.json')
    await (await pending).saveAs(path)
    const fileData=read(path)
    assert.deepEqual(fileData.failed_ids,ids(problem))
    assert.deepEqual(fileData.warning_ids,ids(warn))
    assert.equal(fileData.selected_id,worst.id)
    assert.equal(fileData.input_sha256,report.input_sha256)
    if (problem.length) assert.deepEqual([...fileData.filtered_ids].sort((a,b)=>a-b),ids(problem))
    const expectedIds=new Set([...ids(problem),...ids(warn),...fileData.filtered_ids,worst.id])
    assert.deepEqual(fileData.cells,cells.filter(c=>expectedIds.has(c.id)))
    const needed=new Set(fileData.cells.flatMap(c=>c.nodes))
    assert.deepEqual(fileData.points,points.filter(p=>needed.has(p[0])))
    await q('isolate').click()
    assert.equal(await panel.getAttribute('data-mode'),'isolate')
    await shot(tag+'-isolate')
    await q('reset').click()
    assert.equal(await panel.getAttribute('data-mode'),'all')
    await q('filter="warning"').click()
    assert.equal(+await panel.getAttribute('data-count'),warn.length)
    await q('threshold').fill('.45')
    await q('threshold').press('Enter')
    assert.equal(+await panel.getAttribute('data-count'),cells.filter(c=>!failed(c)&&c.min_sicn<.45).length)
    assert.ok((await q('filter="failed"').innerText()).includes(String(problem.length)))
    await q('find').fill('99999999')
    await q('find').press('Enter')
    await panel.locator('[role=alert]').waitFor()
    await q('find').fill(String(cells.length))
    await q('search').click()
    await check(cells.at(-1))
    await q('filter="all"').click()
    const box=await canvas.boundingBox()
    const x=box.x+box.width/2,y=box.y+box.height/2
    await page.mouse.move(x,y)
    await page.mouse.down()
    await page.mouse.move(x+43,y+27,{steps:3})
    await page.mouse.up()
    assert.equal(await panel.getAttribute('data-selected'),'')
    assert.equal(await panel.locator('.s-vbar select').inputValue(),'-1')
    await page.mouse.wheel(0,-140)
    await page.waitForFunction(()=>document.querySelector('[data-quality-zoom]').textContent!=='100%')
    await q('reset').click()
    assert.equal(await q('zoom').innerText(),'100%')
    // 先尝试中心，再向外探测。点空白不能臆选单元。
    for (const [dx,dy] of [[0,0],[.08,.08],[-.1,-.1],[0,.15],[.12,0],[.2,.1],[-.2,0]]) {
      const a=x+box.height*dx,b=y+box.height*dy
      await page.mouse.click(a,b)
      stats.picked=Number(await panel.getAttribute('data-selected'))
      stats.ray=rayHit(report,box,a,b)
      assert.equal(stats.picked,stats.ray)
      if (stats.picked) break
    }
    assert.ok(stats.picked)
    await check(cells[stats.picked-1])
    await shot(tag+'-pick')
    await q('back').click()
    await panel.waitFor({state:'detached'})
    assert.equal(await page.evaluate(()=>window.active.size),baseline)
    logs.push(stats)
    assert.equal(await page.evaluate(()=>window.backs),logs.length)
    save('checks',logs)
  }
  const report=read(second).quality
  await page.setViewportSize({width:360,height:710})
  await show(report)
  await q('worst').click()
  await q('detail').locator('summary').click()
  await q('isolate').click()
  await check(report.cells[594])
  for (const width of [320,360,480,768,880,1024]) {
    await page.setViewportSize({width,height:710})
    const overflow=await panel.evaluate(el=>[el,el.parentElement,el.closest('.ve-dbody'),
      ...el.querySelectorAll('aside,.s-selector,.mq-grid,.mq-distribution,.s-pool,.ve-act,.s-vbar')]
      .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.className,e.clientWidth,e.scrollWidth]))
    assert.deepEqual(overflow,[],'width '+width+' '+JSON.stringify(overflow))
    if (width===360 || width===768) {
      await canvas.scrollIntoViewIfNeeded()
      await shot('narrow-'+width)
    }
  }
  await page.keyboard.press('Escape')
  await panel.waitFor({state:'detached'})
  await page.setViewportSize({width:1440,height:900})
  // 合成反例仅用于输入防护与门限分界。
  for (const bad of [{cells:[]},{points:report.points.slice(0,2)},{mesh_id:'forbidden'},
    {cells:[{...report.cells[0],min_sicn:null}]},{cells:[{...report.cells[0],id:2}]},
    {cells:[{...report.cells[0],nodes:Array(10).fill(1)}]},{status:'accepted',mesh_id:'bad',mesh_sha256:'0'.repeat(64),reason:''}]) {
    await page.evaluate(r=>window.show(r),{...report,...bad})
    await q('error').waitFor()
    assert.equal(await canvas.count(),0)
    await page.click('#vedlg [data-ve=close]')
  }
  const edge={...report,element_type:'C3D4',reason:'合成退化输入 <b>边界</b>',
    points:[[1,0,0,0],[2,0,0,0],[3,0,1,0],[4,0,0,1]],
    cells:[{id:1,body:1,nodes:[1,2,3,4],min_sicn:0,det_jac_mm3:0,edge_ratio:null}]}
  await show(edge)
  await q('worst').click()
  await check(edge.cells[0])
  assert.ok((await q('reason').innerText()).includes(edge.reason))
  await q('threshold').fill('1.1')
  await q('threshold').press('Enter')
  await panel.locator('[role=alert]').waitFor()
  assert.equal(Number(await q('threshold').inputValue()),.1)
  await shot('synthetic-zero-edge')
  await page.click('#vedlg [data-ve=close]')
  const boundary={...report,cells:report.cells.slice(0,4).map((c,i)=>({...c,
    min_sicn:[.01,.1,.5,.009][i],det_jac_mm3:i===2?-1:1}))}
  await show(boundary)
  await q('filter="failed"').click()
  assert.equal(await panel.getAttribute('data-count'),'2')
  await q('filter="warning"').click()
  assert.equal(await panel.getAttribute('data-count'),'1')
  assert.equal(await q('row').getAttribute('data-quality-row'),'1')
  await page.keyboard.press('Escape')
  await panel.waitFor({state:'detached'})
  assert.equal(await page.evaluate(()=>window.backs),logs.length)
  assert.equal(await page.evaluate(()=>window.active.size),baseline)
  assert.deepEqual(outgoing,[])
  assert.deepEqual(errors,[])
  save('result',{logs,errors,outgoing,observerBaseline:baseline,malformed:7,widths:[320,360,480,768,880,1024]})
  console.log(JSON.stringify(logs))
}

;(async()=>{
  mkdirSync(dir,{recursive:true})
  await bundle()
  const args=process.env.V1_QUALITY_CPU?['--disable-webgl']:['--enable-unsafe-swiftshader']
  const browser=await chromium.launch({args})
  try {
    const page=await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900}})
    try {await run(page)}
    catch (e) {await page.screenshot({path:join(dir,'failure.png')});throw e}
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
