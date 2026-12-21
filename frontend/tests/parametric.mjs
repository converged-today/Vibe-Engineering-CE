// node --test frontend/tests/parametric.mjs
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {checkRecord,compareBodies,makeEdit,metadata,parameters,parseSource,replay} from '../src/v1/parametric-model.js'

const doc={name:'Box',units:'mm',format:'solidcraft/91',params:[{name:'width',expr:'5 mm',unit:'mm'}],features:[{id:1}]}
const user={name:'width',expression:'5 mm',unit:'mm',source:'user',display_value:5,used_by:['d1']}
const face={name:'d1',expression:'width',unit:'mm',source:'feature',display_value:5,uses:['width']}
const solid=(x=0)=>({closed:true,kernel:{shells:1},volume_mm3:10,bbox:{min:[x,0,0],max:[x+1,2,5]}})
const edit=makeEdit(user,'6.25')
test('原生文档须有明确单位，参数和依赖从内核读取',()=>{
  assert.deepEqual(parseSource('\uFEFF'+JSON.stringify(doc)),doc)
  for (const bad of [null,{}, {...doc,units:'?'},{...doc,params:[{name:'n',expr:'3'}]}]) {
    assert.throws(()=>parseSource(JSON.stringify(bad)))
  }
  const angle={...user,name:'a',unit:'deg',expression:'90 deg',value:Math.PI/2,display_value:90}
  const list=parameters({parameters:[user,face,angle]},doc)
  assert.equal(list[2].value,90)
  assert.deepEqual(edit,{name:'width',unit:'mm',expression:'6.25 mm'})
  assert.throws(()=>makeEdit(list[1],'3'),/公式派生/)
  for (const change of [{locked:true},{used_by:[]},{unit:'?'},{expression:'2 * 5'}]) {
    const [p]=parameters({parameters:[{...user,...change}]},doc)
    assert.ok(p.reason)
  }
  assert.throws(()=>parameters({parameters:[user,user]},doc),/重名/)
  assert.throws(()=>parameters({parameters:[user],cycles:[['a','b']]},doc),/循环/)
})

test('多体逐一消耗匹配，拒绝重复、开口、位置偏移和非有限体积',()=>{
  compareBodies([solid(),solid(4)],[solid(4),solid()])
  for (const bad of [solid(),solid(4.001),{...solid(4),closed:false},{...solid(4),volume_mm3:NaN}]) {
    assert.throws(()=>compareBodies([solid(),solid(4)],[solid(),bad]))
  }
  assert.throws(()=>compareBodies([solid()],[]))
})

test('有序重放在第二步失效时停止，不能执行第三步或导出不完整状态',async()=>{
  for (const bad of [{...edit,name:'lost'},{...edit,unit:'cm'},{...edit,expression:'NaN mm'},{...edit,expression:'5 cm'}]) {
    const calls=[]
    let p={...user}
    const api={
      request:async command=>{
        assert.equal(command,'document.import')
        return {features:1,errors:0}
      },
      inspect:async()=>({units:'mm',timeline:[{id:1}],bodies:[solid()]}),
      execute:async(command,input)=>{
        if (command==='parameters.list') return {parameters:[p]}
        assert.equal(command,'parameters.change')
        calls.push(input)
        p={...p,...input,display_value:6.25}
        return {...p,recomputed:1,errors:[]}
      },
    }
    await assert.rejects(replay(api,JSON.stringify(doc),[edit,bad,makeEdit(user,'8')]),e=>
      e.failedIndex===1 && e.params[0].value===6.25 && e.message.includes('第 2 步'))
    assert.deepEqual(calls,[edit])
  }
})

test('修订必须与同源、同序号、两份文件、驱动值、单位和逐项几何实测匹配',()=>{
  const model={name:'Box',source:{blob_sha256:'1'.repeat(64)},records:[]}
  const result={params:parameters({parameters:[user]},doc),native_sha256:'2'.repeat(64),step_sha256:'3'.repeat(64),
    bodies:[solid()],size_mm:[1,2,5],volume_mm3:10}
  const m=metadata(model,result,[edit],0)
  model.records.push({metadata:m})
  checkRecord(model,0,result)
  for (const delta of [{source_sha256:''},{rev:'R02'},{native_sha256:''},{step_sha256:''},{size_mm:[1,5,2]},
    {params:[{...m.params[0],value:3}]},{units:'in'},{volume_mm3:12}]) {
    model.records[0].metadata={...m,...delta}
    assert.throws(()=>checkRecord(model,0,result))
  }
})
