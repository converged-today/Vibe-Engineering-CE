'use strict'
// 直接构造一个长方体单元。公开包和完整仓都可复现，不读取待核权的工程样件。
const vertices=[[0,0],[1,0],[1,1],[0,1]]
const nodes=[0,1].flatMap(z=>vertices.map(([x,y],i)=>[4*z+i+1,x*11,y*7,z*5].join(',')))
module.exports={name:'synthetic-block.inp',mimeType:'text/plain',buffer:Buffer.from([
  '*NODE',...nodes,'*ELEMENT,TYPE=C3D8,ELSET=BODY','101,1,2,3,4,5,6,7,8',
  '*NSET,NSET=FIXED','1,4,5,8','*SURFACE,NAME=TIP,TYPE=ELEMENT','BODY,S4','',
].join('\n'))}
