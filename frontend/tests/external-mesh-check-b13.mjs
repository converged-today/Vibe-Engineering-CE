// node --test frontend/tests/external-mesh-check-b13.mjs
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {parseExternalMesh} from '../src/v1/external-mesh-check.js'

const inspect=(text,unit='mm')=>parseExternalMesh(Buffer.from(text),unit)
const close=(value,expected)=>assert.ok(Math.abs(value-expected)<1e-13,value+' ≠ '+expected)
function reject(text,pattern,line) {
  const {report}=inspect(text)
  assert.ok(report.errors>0)
  assert.ok(report.issues.some(i=>(!line||line===i.line)&&pattern.test(i.message)),JSON.stringify(report.issues))
  assert.equal(report.bound,false)
  assert.equal(report.mapped,false)
}
const brick='*NODE\n1,0,0,0\n2,2,0,0\n3,2,3,0\n4,0,3,0\n5,0,0,4\n6,2,0,4\n7,2,3,4\n8,0,3,4\n'+
  '*ELEMENT,TYPE=c3d8,ELSET=BRICK\n101,1,2,3,4,5,6,7,8'
const tetra='*NODE\n11,0,0,0\n13,2,0,0\n17,0,2,0\n19,0,0,2'
const quadratic=tetra+'\n23,1,0,0\n29,1,1,0\n31,0,1,0\n37,0,0,1\n41,1,0,1\n43,0,1,1\n'+
  '*ELEMENT,TYPE=C3D10,ELSET=SECOND\n103,11,13,17,19,23,29,31,37,41,43'

test('历史 C3D4 摘要保持原字段与集合去重语义',()=>{
  const text=tetra+'\n*ELEMENT,TYPE=C3D4\n103,11,13,17,19\n*SURFACE,NAME=SIDE\n103,S1\n103,S1'
  const {report}=inspect(text)
  assert.deepEqual(report,{
    unit:'mm',points:4,count:1,element_type:'C3D4',bad:0,minDet:8,minElement:103,worst:Math.SQRT2,
    worstElement:103,bounds_mm:[0,0,0,2,2,2],sets:[{kind:'SURFACE',name:'SIDE',line:8,count:1}],
    issues:[],errors:0,bound:false,mapped:false
  })
})

test('C3D8 以十二条棱和局部雅可比检查，端面 S5、S6 可提前引用单元集与编号',()=>{
  const text='*SURFACE,NAME=ENDS\nBRICK,S5\n101,s6\n'+brick
  for (const [unit,scale] of [['mm',1],['cm',10],['m',1000]]) {
    const {report,elements,groups}=inspect(text,unit)
    assert.equal(report.errors,0)
    assert.equal(report.element_type,'C3D8')
    assert.deepEqual(report.element_types,['C3D8'])
    assert.equal(report.worst,2)
    close(report.minDet,3)
    assert.deepEqual(report.bounds_mm,[0,0,0,2*scale,3*scale,4*scale])
    assert.deepEqual(elements.get(101),{type:'C3D8',line:14,refs:[1,2,3,4,5,6,7,8]})
    assert.deepEqual([...groups.get('SURFACE:ENDS').items.keys()],['BRICK,S5','101,S6'])
  }
  reject(brick.replace('7,8','7,7'),/8个不同/,11)
  reject(brick.replace('7,8','7,9'),/缺失节点 9/,11)
  reject(brick+'\n105,5,6,7,8,1,2,3,4',/连接重复/,12)
  reject(brick.replace('7,2,3,4','7,2,3,0'),/退化/,11)
  reject(brick.replace('7,2,3,4','7,2,3,-1'),/方向反向/,11)
  reject(brick+'\n*SURFACE,NAME=ENDS\n101,S7',/S1 至 S6/,13)
})

test('C3D8 八角均为正时仍检查中心和内部高斯点',()=>{
  // 底面是 [-1,1]²，顶面对角缩放 -a、-b。det J = (1-(1+a)t)(1-(1+b)t)，t=(1+ζ)/2。
  const twisted=(a,b)=>'*NODE\n1,-1,-1,-1\n2,1,-1,-1\n3,1,1,-1\n4,-1,1,-1\n'+
    [[5,a,b,1],[6,-a,b,1],[7,-a,-b,1],[8,a,-b,1]].join('\n')+'\n*ELEMENT,TYPE=C3D8\n101,1,2,3,4,5,6,7,8'
  for (const [a,b,t] of [[2,.5,.5],[.5,.2,(1+1/Math.sqrt(3))/2]]) {
    const {report}=inspect(twisted(a,b))
    close(report.minDet,(1-(1+a)*t)*(1-(1+b)*t))
    assert.equal(report.bad,1)
    assert.equal(report.minElement,101)
    assert.match(report.issues[0].message,/方向反向/)
  }
})

test('C3D8 斜平行六面体整体平移后保持相同的有向雅可比与边长比',()=>{
  // 棱向量 (2,1,0)、(1,3,1)、(1,1,4)，混合积为 19。
  const points=[[0,0,0],[2,1,0],[3,4,1],[1,3,1],[1,1,4],[3,2,4],[4,5,5],[2,4,5]]
  for (const offset of [0,1e12]) {
    const nodes=points.map((p,i)=>[i+1,...p.map(x=>x+offset)].join(','))
    const {report}=inspect('*NODE\n'+nodes.join('\n')+'\n*ELEMENT,TYPE=C3D8\n101,1,2,3,4,5,6,7,8')
    assert.equal(report.errors,0)
    close(report.minDet,19/8)
    close(report.worst,Math.sqrt(18/5))
  }
})

test('C3D10 支持尾逗号续行及行间注释，质量只计六条完整棱，原编号与行号保留',()=>{
  const text=quadratic.replace('31,37,41,43','31,\n** 续行\n37,\n41,43,').replaceAll('\n','\r\n')
  const {report,elements}=inspect(text,'cm')
  assert.equal(report.errors,0)
  assert.deepEqual(report.element_types,['C3D10'])
  assert.equal(report.element_type,'C3D10')
  assert.equal(report.minDet,8)
  assert.equal(report.worst,Math.SQRT2)
  assert.deepEqual(elements.get(103),{type:'C3D10',line:13,refs:[11,13,17,19,23,29,31,37,41,43]})
  reject(quadratic.replace('41,43','41,'),/续行不完整/,13)
  reject(quadratic.replace('41,43','41,\n*NSET,NSET=FIX\n11,13,17'),/续行不完整/,13)
  reject(quadratic.replace('41,43','41\n43'),/10个不同/,13)
  reject(quadratic.replace('41,43','41,\n41'),/10个不同/,13)
  reject(quadratic.replace('41,43','41,\n71'),/缺失节点 71/,13)
  reject(quadratic+'\n*SURFACE,NAME=EDGE\n103,S5',/C3D10.*S1 至 S4/,15)
})

test('C3D10 中点偏移按边长缩放，共边正反向必须复用同号，禁止混用角点与中间节点',()=>{
  const pair=quadratic+'\n*NODE\n47,0,0,-2\n53,0,0,-1\n59,0,1,-1\n61,1,0,-1\n'+
    '*ELEMENT,TYPE=C3D10\n107,11,17,13,47,31,29,23,53,59,61'
  assert.equal(inspect(pair).report.errors,0)
  assert.equal(inspect(pair.replace('23,1,0,0','23,1,1.9e-7,0'),'m').report.errors,0)
  reject(pair.replace('23,1,0,0','23,1,2.1e-7,0'),/中间节点 23.*中点/,13)
  reject(pair.replace('29,23,53','29,67,53')+'\n*NODE\n67,1,0,0',/共边.*不一致/,20)
  reject(pair.replace('23,53,59','23,37,59'),/用于多条边/,20)
  reject(pair+'\n*ELEMENT,TYPE=C3D4\n109,23,31,37,41',/角点.*中间节点/,22)
  reject(quadratic+'\n*NODE\n47,0,0,-2\n*ELEMENT,TYPE=C3D4\n107,11,17,13,47',/一次边.*共边/,17)
})

test('混合网格按原顺序保留不同单元族，S5、S6 在混合单元集上逐族核对',()=>{
  const mixed=brick+'\n'+quadratic+'\n*NODE\n67,3,0,0\n71,4,0,0\n73,3,1,0\n79,3,0,1\n'+
    '*ELEMENT,TYPE=C3D4,ELSET=LINEAR\n107,67,71,73,79\n*ELSET,ELSET=ALL\n101,103,107\n*SURFACE,NAME=ENDS\nALL,S4'
  const {elements,report}=inspect(mixed)
  assert.equal(report.errors,0)
  assert.equal(report.element_type,'MIXED')
  assert.deepEqual(report.element_types,['C3D10','C3D4','C3D8'])
  assert.deepEqual([...elements].map(([id,e])=>[id,e.type]),[[101,'C3D8'],[103,'C3D10'],[107,'C3D4']])
  assert.equal(report.minElement,107)
  assert.equal(report.minDet,1)
  assert.equal(report.worstElement,101)
  assert.equal(report.worst,2)
  assert.equal(report.sets.find(s=>s.name==='ALL').count,3)
  reject(mixed+'\nALL,S6',/103.*C3D10.*S1 至 S4/)
  reject(mixed+'\nLINEAR,S5',/107.*C3D4.*S1 至 S4/)
})
