// node --test frontend/tests/external-mesh.mjs
import {test} from 'node:test'
import {sampleOptions} from './bundle/sample-input.js'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {inspectExternalMesh,maxBytes} from '../src/v1/external-mesh-check.js'

const mesh='*node,nset=all\n1,0,0,0\n2,1D0,0,0\n3,0,1,0\n4,0,0,1\n*Element, type=c3d4,elset=body\n11,1,2,3,4'
const check=(text,unit='mm')=>inspectExternalMesh(Buffer.from(text),unit)
function reject(text,line,pattern) {
  const result=check(text)
  assert.ok(result.errors>0)
  assert.equal(result.bound,false)
  assert.equal(result.mapped,false)
  assert.ok(result.issues.some(i=>i.line===line&&pattern.test(i.message)),JSON.stringify(result.issues))
}

test('UTF-8 BOM、CRLF、D 指数、集合、单元面、单位及有向雅可比',()=>{
  const text=('\uFEFF** 开头\n*HEADING\ncase A\n'+mesh+
    '\n*NSET,NSET=EDGE,GENERATE\n1,3,2\n*ELSET,ELSET=PIECE\n11,\n*SURFACE,NAME=TOP,TYPE=ELEMENT\nBODY,S4\n11,S3').replaceAll('\n','\r\n')
  for (const [unit,k] of [['mm',1],['cm',10],['m',1000]]) {
    const r=check(text,unit)
    assert.equal(r.errors,0)
    assert.equal(r.bad,0)
    assert.equal(r.minDet,1)
    assert.equal(r.worst,Math.SQRT2)
    assert.equal(r.minElement,11)
    assert.deepEqual(r.bounds_mm,[0,0,0,k,k,k])
    assert.deepEqual(r.sets.map(s=>[s.kind,s.name,s.line,s.count]),[
      ['NSET','ALL',4,4],['ELSET','BODY',9,1],['NSET','EDGE',11,2],['ELSET','PIECE',13,1],['SURFACE','TOP',15,2]
    ])
    assert.equal(r.mapped,false)
    assert.equal(r.bound,false)
  }
})

test('自带算例的 C3D8 可读取，保留材料或载荷卡片时禁止登记，仍拒绝 C3D6',sampleOptions('axial.inp'),()=>{
  const text=readFileSync(new URL('../../examples/personal-v1/axial.inp',import.meta.url),'utf8').replaceAll('\r\n','\n')
  const result=check(text,'m')
  assert.equal(result.issues[0].line,18)
  assert.match(result.issues[0].message,/MATERIAL/)
  assert.ok(result.issues.some(i=>i.message.includes('CLOAD')))
  assert.equal(result.count,1)
  assert.equal(result.bound,false)
  const geometry=text.split('*MATERIAL')[0]
  assert.equal(check(geometry,'m').errors,0)
  reject(geometry.replace('C3D8','C3D6'),12,/不支持的单元类型.*C3D6/)
})

test('重复、缺少或无效编号，畸形坐标及坐标系，退化与反向单元均给出源行',()=>{
  reject(mesh+'\n*Node\n1,1,1,1',9,/节点编号重复.*第 2 行/)
  reject(mesh+'\n11,4,3,2,1',8,/单元编号重复.*第 7 行/)
  reject(mesh+'\n12,4,3,2,1',8,/连接重复/)
  reject(mesh.replace('11,1,2,3,4','11,1,2,3,3'),7,/四个不同/)
  reject(mesh.replace('11,1,2,3,4','11,1,2,3,15'),7,/缺失节点 15/)
  reject(mesh.replace('11,1,2,3,4','11,2,1,3,4'),7,/方向反向/)
  reject(mesh.replace('4,0,0,1','4,0,0,0'),7,/退化/)
  reject(mesh.replace('1D0','1e200').replace('4,0,0,1','4,0,0,1e200'),7,/尺度/)
  reject(mesh.replace('1,0,0,0','9007199254740992,0,0,0'),2,/编号/)
  for (const value of ['NaN','Infinity','0xA','','1e500','1e-500']) reject(mesh.replace('1D0',value),3,/坐标/)
  reject(mesh.replace('*node','*node,system=C'),1,/直角坐标/)
})

test('空集和错引含声明或引用行，禁止外部文件与不支持的卡片',()=>{
  for (const header of ['*NSET,NSET=END','*ELSET,ELSET=END','*SURFACE,NAME=END']) {
    reject(mesh+'\n'+header+'\n** 空\n',8,/空集/)
    reject(mesh+'\n'+header+'\n*NSET,NSET=ANOTHER\n1',8,/空集/)
  }
  reject(mesh+'\n*NSET,NSET=END\n2,5',9,/缺失节点 5/)
  reject(mesh+'\n*ELSET,ELSET=END\n12',9,/缺失单元 12/)
  reject(mesh+'\n*NSET,NSET=END,GENERATE\n2,1,0',9,/范围或步长无效/)
  reject(mesh+'\n*SURFACE,NAME=TOP\nBAD,S1',9,/缺失单元或空单元集/)
  reject(mesh+'\n*SURFACE,NAME=TOP\nBODY,S5',9,/S1 至 S4/)
  reject(mesh+'\n*INCLUDE, INPUT=other.inp',8,/INCLUDE/)
  reject(mesh+'\n*BOUNDARY\nALL,1,3',8,/BOUNDARY/)
  reject(mesh.replace('type=c3d4','type=c3d4,type=c3d8'),6,/重复/)
})

test('文件、单位、编码与集合展开预算受限，诊断不无限堆积',()=>{
  assert.throws(()=>check(mesh,'in'),/单位/)
  assert.throws(()=>check(''),/非空/)
  assert.throws(()=>inspectExternalMesh(Buffer.alloc(maxBytes+1),'mm'),/2 MiB/)
  assert.throws(()=>inspectExternalMesh(Uint8Array.of(0xff,0xff),'mm'),/UTF-8/)
  assert.throws(()=>check(mesh+'\n*NSET,NSET=END,GENERATE\n1,9007199254740991,1'),/第 9 行/)
  assert.throws(()=>check(mesh+'\n'+'1'.repeat(9000)),/第 8 行/)
  const r=check(mesh+'\n11,1,2,3,4'.repeat(99))
  assert.equal(r.errors,99)
  assert.equal(r.issues.length,50)
})
