'use strict'
const assert=require('node:assert/strict')
// 独立按输入文件定位完整孔壁。角点检查圆柱，直边二次节点取弦中点。
function holes({inp,topo},front,missing=[]) {
  const nodes=new Map(),tet=new Map()
  let data
  for (const line of inp.trim().split(/\r?\n/)) {
    if(line.startsWith('*')){data=line.startsWith('*NODE')?nodes:tet;continue}
    const [id,...row]=line.split(',').map(Number)
    data.set(id,row)
  }
  const faces=[[1,2,3,5,6,7],[1,2,4,5,9,8],[2,3,4,6,10,9],[3,1,4,7,8,10]]
  const regions=[]
  for (let i=0;i<(front?8:1);i++){
    const x=front?50*Math.sin(i*Math.PI/4):20,y=front?50*Math.cos(i*Math.PI/4):10
    const matches=topo.faces.filter(f=>f.kind==='Cylinder'&&f.sides.every(([el,s])=>
      faces[s-1].slice(0,3).every(n=>{
        const [u,v]=nodes.get(tet.get(el)[n-1])
        return Math.abs(Math.hypot(u-x,v-y)-4)<1e-5
      })))
    if (missing.includes(i+1)) {
      assert.equal(matches.length,0,'不应存在孔位 '+(i+1))
      continue
    }
    assert.ok(matches.length,'缺少孔位 '+(i+1))
    const corners=new Set(),mids=new Set(),sides=matches.flatMap(m=>m.sides)
    for(const [el,s] of sides) {
      const row=faces[s-1].map(n=>tet.get(el)[n-1])
      for(let j=0;j<3;j++){
        const a=nodes.get(row[j]),b=nodes.get(row[(j+1)%3]),c=nodes.get(row[j+3])
        assert.ok(a.every((v,k)=>Math.abs((v+b[k])/2-c[k])<1e-6))
        corners.add(row[j]);mids.add(row[j+3])
      }
    }
    const z=[...corners].map(i=>nodes.get(i)[2])
    assert.ok(Math.abs(Math.min(...z))<1e-6 && Math.abs(Math.max(...z)-6)<1e-6)
    regions.push({position:i+1,x,y,ids:matches.map(f=>f.id),sides,corners:[...corners],mids:[...mids]})
  }
  assert.equal(new Set(regions.flatMap(h=>h.ids)).size,regions.flatMap(h=>h.ids).length)
  return regions
}

module.exports={holes}
