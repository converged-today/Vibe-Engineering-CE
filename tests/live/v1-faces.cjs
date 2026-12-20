'use strict'
// Run after tests/live/v1-faces.py. Bundle the actual mesh module in memory without a server.
const {resolve,join}=require('node:path')
const {createRequire}=require('node:module')
const {readFileSync,writeFileSync,mkdtempSync}=require('node:fs')
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const root=resolve(__dirname,'../../frontend')
const frontend=createRequire(join(root,'package.json'))
const {chromium}=frontend('playwright')
const {build}=frontend('vite')
const {decodeMesh,faceSelection}=frontend('./src/v1/step-geometry.ts')
const folder=resolve(process.argv[2])
const out=mkdtempSync(join(folder,'checks-'))
const fixtures=JSON.parse(readFileSync(join(folder,'fixtures.json'),'utf8'))
const hash=data=>createHash('sha256').update(data).digest('hex')
const report={input:fixtures,negative:[],browsers:[]}
console.log(out)

function read(name) {
  const raw=file=>readFileSync(join(folder,'step-mesh',fixtures[name],file),'utf8')
  const text=raw('mesh.inp'), info=JSON.parse(raw('summary.json')), topology=JSON.parse(raw('topology.json'))
  assert.equal(hash(text),info.mesh_sha256)
  assert.equal(hash(raw('topology.json')),info.topology_sha256)
  return {text,info,topology}
}
const plate=read('plate'),stack=read('stack')
const decode=({text,info,topology})=>decodeMesh(text,info,topology)
const quadratic=decode(plate), twin=decode(stack)
const sort=items=>[...items].sort((a,b)=>a-b)
const text='*NODE\n41,0,0,0\n7,2,0,0\n62,0,2,0\n14,0,0,2\n*ELEMENT,TYPE=C3D4\n35,41,7,62,14'
const tetra={text,info:{element_type:'C3D4',nodes:4,elements:1,mesh_sha256:hash(text)},
  topology:{schema:1,mesh_sha256:hash(text),faces:[4,1,2,3].map(s=>({id:s*5,kind:'Plane',body:1,sides:[[35,s]]}))}}

function verify() {
  // Independently derive every side from the input. Order here is by node position, not display winding.
  const offsets=[[1,2,3,5,6,7],[1,2,4,5,8,9],[2,3,4,6,9,10],[1,3,4,7,8,10]]
  for (const [source,mesh] of [[plate,quadratic],[stack,twin]]) {
    const {info,text}=source
    const [nodeRows,elementRows]=text.trim().split(/\*ELEMENT[^\n]*\n/)
    const records=rows=>rows.trim().split('\n').filter(s=>!s.startsWith('*')).map(s=>s.split(',').map(Number))
    const points=new Map(records(nodeRows).map(([n,...xyz])=>[n,xyz]))
    const boundary=new Map()
    const width=info.order===2?6:3
    for(const cell of records(elementRows)) offsets.forEach((o,i)=>{
      const labels=o.slice(0,width).map(j=>cell[j])
      const key=sort(labels).join(',')
      if(boundary.has(key)) boundary.delete(key)
      else boundary.set(key,{pair:[cell[0],i+1],labels})
    })
    const ids=new Map([...boundary.values()].map(s=>[s.pair.join(','),s.labels]))
    assert.equal(ids.size,mesh.elementFaces.length)
    const maxId=Math.max(...mesh.faces.map(f=>f.id))
    const holes=[]
    for (const f of mesh.faces) {
      const nodes=new Set(), sides=[]
      let centre
      for (const [e,s] of f.sides) {
        const key=[e,s].join(','), labels=ids.get(key)
        assert.ok(labels)
        ids.delete(key)
        const element=faceSelection(mesh,[maxId+(e-1)*4+s])
        assert.deepEqual(element.sides,[[e,s]])
        assert.deepEqual(sort(element.nodes.map(i=>mesh.points[i][0])),sort(labels))
        for(const label of labels) nodes.add(label)
        sides.push([e,s])
        if (f.kind==='Cylinder') {
          for(const n of labels.slice(0,3)) {
            const [x,y]=points.get(n)
            centre??=[6+12*Math.round((x-6)/12),6+12*Math.round((y-6)/12)]
            assert.ok(Math.abs(Math.hypot(x-centre[0],y-centre[1])-2.5)<1e-7)
          }
        }
      }
      const selected=faceSelection(mesh,[f.id])
      assert.deepEqual(selected.sides,sides)
      assert.deepEqual(sort(selected.nodes.map(i=>mesh.points[i][0])),sort(nodes))
      if (centre) holes.push({centre,id:f.id,sides:sides.length,nodes:nodes.size})
      else {
        const coords=[...nodes].map(n=>points.get(n))
        assert.ok([0,1,2].some(k=>coords.every(p=>Math.abs(p[k]-coords[0][k])<1e-7)))
      }
    }
    assert.equal(ids.size,0)
    const all=faceSelection(mesh,mesh.faces.map(f=>f.id))
    assert.equal(new Set(all.nodes).size,all.nodes.length)
    const summary={order:info.order,faces:mesh.faces.length,sides:all.sides.length,nodes:all.nodes.length}
    if (mesh===quadratic) {
      assert.equal(new Set(holes.map(h=>h.centre.join())).size,8)
      assert.equal(holes.length,8)
      const region=faceSelection(mesh,holes.map(f=>f.id))
      report.plate={...summary,holes,holeNodes:region.nodes.length,holeSides:region.sides.length}
      const legacy=decodeMesh(text,{...info,topology_sha256:null})
      assert.deepEqual(legacy.planes,mesh.planes)
      assert.equal(legacy.faces.length,0)
      assert.equal(legacy.planes.length,6)
      assert.equal(legacy.elementFaces.length,all.sides.length)
    } else {
      report.stack=summary
      const sides=mesh.faces.filter(f=>f.nodes.every(i=>mesh.points[i][3]===10))
      assert.equal(sides.length,2)
      assert.notEqual(sides[0].body,sides[1].body)
      assert.equal(new Set(sides.flatMap(f=>f.nodes)).size,sides[0].nodes.length+sides[1].nodes.length)
    }
  }
  const reject=(label,fn)=>{assert.throws(fn);report.negative.push(label)}
  for (const [label,change] of [
    ['schema',t=>t.schema=2],['mesh hash',t=>t.mesh_sha256='0'.repeat(64)],
    ['empty kind',t=>t.faces[0].kind=''],['duplicate id',t=>t.faces[1].id=t.faces[0].id],
    ['missing side',t=>t.faces[0].sides.pop()],['duplicate side',t=>t.faces[1].sides.push(t.faces[0].sides[0])],
    ['out of range',t=>t.faces[0].sides[0][1]=5],['empty face',t=>t.faces[0].sides=[]],
    ['body overlap',t=>t.faces[0].body=2],['wrong label',t=>t.faces[0].sides[0][0]=1234567],
    ['noninteger',t=>t.faces[0].id=2.5],['unknown body',t=>t.faces.forEach(f=>f.body+=1)],
    ['internal side',t=>{
      for (let i=1;i<=4*stack.info.elements;i++) if (!twin.bySide.has(i)) {
        t.faces[0].sides[0]=[Math.ceil(i/4),1+(i-1)%4]
        break
      }
    }],
  ]) {
    const copy=structuredClone(stack.topology)
    change(copy)
    reject(label,()=>decodeMesh(stack.text,stack.info,copy))
  }
  reject('missing topology',()=>decodeMesh(stack.text,stack.info))
  reject('stored topology is null',()=>decodeMesh(stack.text,{...stack.info,topology_sha256:null,
    topology:{blob_sha256:stack.info.topology_sha256}},null))
  const swapped=structuredClone(plate.topology)
  const [left,right]=swapped.faces.filter(f=>f.kind==='Cylinder')
  ;[left.sides[2],right.sides[2]]=[right.sides[2],left.sides[2]]
  reject('crossed hole patches',()=>decodeMesh(plate.text,plate.info,swapped))
  reject('duplicate selection',()=>faceSelection(twin,[1,1]))
  reject('unknown selection',()=>faceSelection(twin,[-2]))
  const first=twin.elementFaces[0]
  reject('double assignment',()=>faceSelection(twin,[first.id,first.cadId]))
  const shifted=plate.text.replace(/(\*ELEMENT[^\n]*\n)([^\n]+)/,(_,heading,row)=>{
    const values=row.split(',')
    ;[values[5],values[6]]=[values[6],values[5]]
    return heading+values.join(',')
  })
  reject('wrong C3D10 midside',()=>decodeMesh(shifted,{...plate.info,topology_sha256:null}))
  const tet=decode(tetra)
  assert.deepEqual(faceSelection(tet,[20+34*4+4]),{ids:[160],sides:[[35,4]],nodes:[2,0,3]})
  assert.deepEqual(faceSelection(tet,[20]).nodes.map(i=>tet.points[i][0]),[62,41,14])
}

async function bundle() {
  const entry=join(root,'v1-faces-test.js').replaceAll('\\','/')
  const js=`
    import './src/v1/base.css'
    import './src/v1/cae.css'
    import './src/v1/evidence.css'
    import {mountMesh} from './src/v1/mesh-view'
    import {decodeMesh} from './src/v1/step-geometry'
    window.mount=({text,info,topology,controls=true})=>{
      window.renderer?.dispose()
      window.changes=[];window.applied=[];window.saved=[];window.picks=[]
      const mesh=decodeMesh(text,info,topology)
      window.renderer=mountMesh(document.querySelector('.vm-stage'),mesh,controls?{
        controls:document.querySelector('[data-face-picker]'),onPick:id=>picks.push(id),
        onChange:s=>changes.push(s.ids),onApply:s=>applied.push(s),onSaveSet:s=>saved.push(s)
      }:undefined)
    }`
  const result=await build({root,configFile:false,logLevel:'error',
    plugins:[{name:'fixture',resolveId:id=>id===entry?entry:null,load:id=>id===entry?js:null}],
    build:{write:false,rollupOptions:{input:entry,output:{format:'iife'}}}})
  return result.output
}

async function browserCheck(browser,assets,software) {
  const tag=software?'cpu':'gpu'
  const page=await browser.newPage({locale:'zh-CN',viewport:{width:1440,height:900},deviceScaleFactor:software?1.25:1})
  const errors=[]
  page.on('pageerror',e=>errors.push(e.message))
  page.on('console',m=>{if(m.type()==='error') errors.push(m.text())})
  page.setDefaultTimeout(5000)
  const shot=name=>page.screenshot({path:join(out,tag+'-'+name+'.png')})
  const paint=()=>page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true)))))
  const mount=async (sample,controls=true)=>{
    await page.evaluate(data=>window.mount(data),{...sample,controls})
    await page.waitForFunction(()=>document.querySelector('canvas')?.width>350)
    await paint()
    assert.equal(await page.evaluate(()=>!!document.querySelector('canvas').getContext('2d')),software)
  }
  const button=name=>page.getByRole('button',{name,exact:true})
  const panel=page.locator('[data-face-picker]')
  const draw=page.locator('canvas')
  const pixel=async()=>{
    const bytes=await draw.screenshot()
    return page.evaluate(async data=>{
      const image=await createImageBitmap(new Blob([data],{type:'image/png'}))
      const c=document.createElement('canvas'),ctx=c.getContext('2d')
      c.width=image.width;c.height=image.height
      ctx.drawImage(image,0,0)
      return [...ctx.getImageData(c.width/2-10,c.height/2+10,1,1).data]
    },new Uint8Array(bytes))
  }
  const selection=()=>page.evaluate(()=>renderer.selection())
  try {
    await page.setContent('<div class="ve-view"><div class="ce-record vm-sheet"><div class="ce-field vm-grid"><aside class="vm-versions">网格版本</aside><section class="vm-stage"></section><aside class="ve-scroll vm-info"><h3>固定支承</h3><div data-face-picker></div></aside></div></div></div>')
    if (software) await page.evaluate(()=>{
      const old=HTMLCanvasElement.prototype.getContext
      HTMLCanvasElement.prototype.getContext=function(k,...args){return k==='webgl2'?null:old.call(this,k,...args)}
    })
    for(const asset of assets) {
      if (asset.type==='chunk') await page.addScriptTag({content:asset.code})
      else if(asset.fileName.endsWith('.css')) await page.addStyleTag({content:asset.source})
    }
    await mount(plate)
    const box=await draw.boundingBox(),cx=box.x+box.width/2,cy=box.y+box.height/2
    const scale=quadratic.frame.scale*Math.min(box.width,box.height)/141
    function iso(x,y,z) {
      const a=-.5,b=-.8
      return [cx+scale*(Math.cos(a)*(x-24)-Math.sin(a)*(y-12)),
        cy-scale*(Math.cos(b)*(Math.sin(a)*(x-24)+Math.cos(a)*(y-12))+Math.sin(b)*(z-2.5))]
    }
    const [one,two]=report.plate.holes
    const pick=async h=>{await page.mouse.click(...iso(...h.centre,4.5));await paint()}
    await page.mouse.move(...iso(...one.centre,4.5))
    await page.locator('.vm-overlay[data-hover="'+one.id+'"]').waitFor()
    await pick(one)
    assert.deepEqual((await selection()).ids,[one.id])
    await pick(two)
    assert.deepEqual(await selection(),faceSelection(quadratic,[one.id,two.id]))
    await pick(one)
    assert.deepEqual((await selection()).ids,[two.id])
    await pick(one)
    assert.deepEqual(await page.evaluate(()=>applied),[])
    await panel.getByText('未应用',{exact:true}).waitFor()
    await shot('holes')
    await button('保存选集').click()
    const name=page.getByLabel('选集名称')
    await name.fill('<invalid>')
    await button('保存').click()
    await page.getByRole('dialog').getByRole('alert').waitFor()
    assert.deepEqual(await page.evaluate(()=>saved),[])
    await name.fill('孔'.repeat(49))
    await button('保存').click()
    await page.getByRole('dialog').getByRole('alert').waitFor()
    assert.deepEqual(await page.evaluate(()=>saved),[])
    await name.fill('  安装孔组  ')
    await button('保存').click()
    assert.deepEqual(await page.evaluate(()=>saved),[{name:'安装孔组',ids:[two.id,one.id]}])
    await button('保存选集').click()
    await name.fill('安装孔组')
    await button('保存').click()
    await page.getByRole('dialog').getByRole('alert').waitFor()
    await page.keyboard.press('Escape')
    await button('移除 F'+one.id).click()
    assert.deepEqual((await selection()).ids,[two.id])
    await button('清空').click()
    assert.deepEqual((await selection()).ids,[])
    await page.getByLabel('使用命名选集').selectOption({label:'安装孔组'})
    assert.deepEqual((await selection()).ids,[two.id,one.id])
    await page.keyboard.press('Control+Enter')
    await panel.getByText('已应用',{exact:true}).waitFor()
    assert.deepEqual(await page.evaluate(()=>applied),[faceSelection(quadratic,[two.id,one.id])])
    await button('清空').click()
    await button('取消').click()
    assert.deepEqual((await selection()).ids,[two.id,one.id])
    await button('清空').click()
    await page.keyboard.press('Escape')
    await button('放弃').click()
    assert.deepEqual((await selection()).ids,[two.id,one.id])
    await button('清空').click()
    await button('列出可用面').click()
    await page.locator('[data-face-id="'+one.id+'"]').click()
    await shot('list')
    await button('全选').click()
    assert.equal((await selection()).ids.length,quadratic.faces.length)
    await button('完成').click()
    await button('清空').click()
    await button('对象列表').click()
    await button('单元面').click()
    await button('完成').click()
    await pick(one)
    const element=await selection()
    assert.equal(element.nodes.length,6)
    assert.equal(element.sides.length,1)
    assert.equal(quadratic.byId.get(element.ids[0]).cadId,one.id)
    await button('应用').click()
    assert.deepEqual(await page.evaluate(()=>applied.at(-1)),element)
    await page.evaluate(()=>renderer.select(0))
    await paint()
    assert.deepEqual(await selection(),element)
    await page.evaluate(()=>{renderer.highlight([1],[2]);renderer.preview()})
    await paint()
    assert.deepEqual(await selection(),element)
    await button('清空').click()
    await page.keyboard.press('Control+Enter')
    assert.deepEqual(await page.evaluate(()=>applied.at(-1)),{ids:[],sides:[],nodes:[]})
    await mount(stack)
    await page.getByLabel('标准视图').selectOption({label:'俯视'})
    await page.mouse.click(cx+5,cy+3)
    const top=twin.faces.find(f=>f.nodes.every(i=>twin.points[i][3]===20))
    assert.deepEqual((await selection()).ids,[top.id])
    await page.mouse.click(box.x+3,box.y+100)
    await page.mouse.move(cx,cy)
    for(const key of ['Control',null]) {
      if(key) await page.keyboard.down(key)
      await page.mouse.down()
      await page.mouse.move(cx+35,cy+30,{steps:4})
      await page.mouse.up()
      if(key) await page.keyboard.up(key)
      await page.mouse.move(cx,cy)
    }
    await page.mouse.wheel(0,-200)
    await paint()
    assert.deepEqual(await page.evaluate(()=>picks),[top.id])
    await button('适应窗口').click()
    await page.getByLabel('标准视图').selectOption({label:'俯视'})
    await page.mouse.move(cx,cy)
    await page.mouse.down({button:'middle'})
    await page.mouse.move(cx+205,cy,{steps:5})
    await page.mouse.up({button:'middle'})
    await page.mouse.wheel(0,-150)
    await paint()
    await page.mouse.click(cx+205,cy)
    assert.deepEqual(await page.evaluate(()=>picks),[top.id,top.id])
    await button('适应窗口').click()
    await page.getByLabel('标准视图').selectOption({label:'俯视'})
    await button('剖切').click()
    await page.getByLabel('剖切方向').selectOption({label:'Z'})
    await page.getByLabel('剖切位置').fill('-0.1')
    await paint()
    await page.mouse.click(cx+10,cy-13)
    const bottom=twin.faces.find(f=>f.nodes.every(i=>twin.points[i][3]===0))
    assert.deepEqual(await page.evaluate(()=>picks),[top.id,top.id,bottom.id])
    await mount(stack,false)
    const pair=twin.faces.filter(f=>f.nodes.every(i=>twin.points[i][3]===10))
    for(const f of pair) {
      const isMaster=f.body===bottom.body
      await page.evaluate(({isMaster,f})=>{
        renderer.isolate(f.body)
        renderer.highlight(isMaster?[f.id]:[],isMaster?[]:[f.id])
      },{isMaster,f})
      await paint()
      await shot(isMaster?'master':'slave')
      const rgb=await pixel()
      assert.ok(isMaster?rgb[2]-rgb[0]>70:rgb[0]-rgb[2]>70)
    }
    await page.evaluate(()=>{renderer.isolate(0);renderer.highlight([])})
    await paint()
    // S1/S2/S4 together contain all four nodes. The visible slanted S3 must remain unpainted.
    await mount(tetra)
    await page.getByLabel('标准视图').selectOption({label:'俯视'})
    await paint()
    const base=await pixel()
    await page.evaluate(()=>renderer.highlight([5,10,20]))
    await paint()
    assert.deepEqual(await pixel(),base)
    await page.evaluate(()=>renderer.highlight([15]))
    await paint()
    const blue=await pixel()
    assert.ok(blue[2]-blue[0]>70)
    await page.mouse.click(cx-10,cy+10)
    assert.deepEqual((await selection()).ids,[15])
    await page.setViewportSize({width:555,height:740})
    await button('对象列表').click()
    await button('单元面').click()
    await button('完成').click()
    await page.keyboard.press('Control+Enter')
    await panel.getByText('已应用',{exact:true}).waitFor()
    await shot('split')
    await page.setViewportSize({width:1440,height:900})
    await mount({...plate,topology:undefined,info:{...plate.info,topology_sha256:null}},false)
    await page.evaluate(()=>renderer.select(0))
    await paint()
    assert.equal(await page.locator('.s-pick').count(),0)
    await shot('legacy')
    await page.evaluate(()=>renderer.dispose())
    assert.deepEqual(errors,[])
    report.browsers.push({tag,element,top:top.id,cut:bottom.id,errors})
  } catch(e) {
    console.error(errors)
    await shot('failure')
    throw e
  } finally {await page.close()}
}
async function main() {
  verify()
  console.log('Geometry verified',report.plate.holeNodes)
  const assets=await bundle()
  const browser=await chromium.launch({args:['--enable-unsafe-swiftshader']})
  try {
    report.browser=browser.version()
    for(const software of [false,true]) await browserCheck(browser,assets,software)
  } finally {await browser.close()}
}
main().then(()=>{report.passed=true;console.log('Passed',out)})
  .catch(e=>{report.error=String(e);console.error(e);process.exitCode=1})
  .finally(()=>writeFileSync(join(out,'report.json'),JSON.stringify(report,null,2)))
