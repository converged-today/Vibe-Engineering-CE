// 对实际 V1 编译结果逐字节核对。write:false 不触碰主工作台 dist。
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {fileURLToPath} from 'node:url'
import {createHash} from 'node:crypto'
import {build} from 'vite'

const root=fileURLToPath(new URL('../../',import.meta.url))
const digest=(bytes,encoding='hex')=>createHash('sha256').update(bytes).digest(encoding)
const source=name=>readFile(root+'src/v1/'+name+'.js','utf8')

test('生产构建独立资源保留原字节、相对路径、手册完整性和所有异步分块',async()=>{
 const images=await source('assets'),cae=await source('cae')
 const previews=JSON.parse(images.slice(images.indexOf('{'),images.lastIndexOf('}')+1))
 const handbook=cae.match(/const handbook27="([^"]+)"/)
 const native=await readFile(root+'src/v1/native-revision-A.json').catch(e=>{
  if(e.code!=='ENOENT')throw e
  return null
 })
 const result=await build({root,base:'./',logLevel:'error',build:{write:false}})
 const files=new Map(result.output.map(item=>[item.fileName,item.type==='chunk'?item.code:item.source]))
 const index=files.get('index.html'),manifest=files.get('ve-build.json')
 assert.ok(index.includes('name="ve-build" content="'+digest(manifest)+'"'))
 const {assets}=JSON.parse(manifest)
 const paths=[...files.keys()].filter(path=>path.startsWith('assets/'))
 assert.deepEqual(Object.keys(assets).sort(),paths.sort())
 for(const path of paths)assert.equal(digest(files.get(path)),assets[path],path)
 // 桌面中英文字体和许可必须能随包离线使用。仅用 CSS @import 会漏掉 Vite 的许可收集。
 const notices=String(files.get('frontend-licenses.md'))
 for(const family of ['inter','noto-sans-sc']){
  const fonts=paths.filter(p=>p.startsWith('assets/'+family+'-')&&p.endsWith('.woff2'))
  assert.ok(fonts.length,family)
  for(const path of fonts)assert.equal(Buffer.from(files.get(path)).subarray(0,4).toString(),'wOF2')
  const license=await readFile(root+'node_modules/@fontsource-variable/'+family+'/LICENSE','utf8')
  assert.ok(notices.includes(license.trim()),family+' OFL')
 }
 const js=files.get(index.match(/src="\.\/(assets\/index-[\w-]+\.js)"/)[1])
 const scripts=result.output.filter(item=>item.type==='chunk').map(item=>item.code).join('\n')
 const revisionPaths=paths.filter(p=>p.includes('native-revision-A-'))
 if(native){
  assert.equal(revisionPaths.length,1)
  assert.deepEqual(Buffer.from(files.get(revisionPaths[0])),native)
 }else{
  assert.equal(revisionPaths.length,0)
  assert.match(scripts,/未附 A 前端盖 R04 源件/)
 }
 if(!handbook){
  assert.match(cae,/^const handbook27=null$/m)
  assert.deepEqual(previews,{})
  assert.ok(!paths.some(p=>p.includes('ve-preview-')||p.includes('ve-handbook-')))
  assert.ok(['示例图未提供',encodeURIComponent('示例图未提供')].some(text=>scripts.includes(text)))
  assert.match(scripts,/未附参数手册/)
  return
 }
 function assertResource(relative,original){
  assert.ok(js.includes('./assets/'+relative),relative)
  assert.deepEqual(Buffer.from(files.get('assets/'+relative)),original)
  assert.ok(!js.includes(original.toString('base64')),relative)
 }
 for(const [name,url] of Object.entries(previews)){
  const [,kind,content]=url.match(/^data:image\/(png|webp);base64,(.+)$/)
  const bytes=Buffer.from(content,'base64')
  assertResource('ve-preview-'+name+'-'+digest(bytes)+'.'+kind,bytes)
 }
 const bytes=Buffer.from(handbook[1],'base64')
 assertResource('ve-handbook-'+digest(bytes)+'.bin',bytes)
 assert.ok(js.includes('sha256-'+digest(bytes,'base64')))
 assert.ok(js.includes('sandbox="allow-scripts allow-downloads allow-popups allow-popups-to-escape-sandbox"'))
})
