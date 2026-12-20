// Vibe Engineering · synthetic inline-four block, dimensions in mm.
// Official v0.64.0 browser command API and command schemas exposed by api.commands().
// https://github.com/tangency-labs/solidcraft/blob/v0.64.0/docs/browser-api.md
// https://github.com/tangency-labs/solidcraft/blob/v0.64.0/docs/control-protocol.md
// This sample is for editing and rebuild tests. It is not a manufacturing or CAE reference.
(function(){
'use strict'
const building=new WeakSet()
function dimension(rib){
  const mm=Number(rib)
  if(!Number.isFinite(mm)||mm<1||mm>25)throw RangeError('示例加强筋厚度须在 1–25 mm 范围内')
  return mm
}
function valueOfRib(doc){
  const p=doc?.params?.find(item=>item.name==='ribThickness')
  return p&&!p.error&&p.unit==='mm'&&Number.isFinite(p.value)?p.value:null
}
async function confirmBlock(api,mm){
  const model=await api.inspect({measure:true,timeline:'summary'})
  const error=model.timeline?.find(step=>step.error)
  if(error||model.bodies?.length!==1||model.bodies[0].closed!==true||!(model.bodies[0].volume_mm3>0)){
    throw Error('示例几何核对失败 · '+(error?.name||'需要一个封闭实体'))
  }
  const value=valueOfRib(model)
  if(value===null||Math.abs(value-mm)>1e-7)throw Error('加强筋厚度回读与预期不符')
  return model
}
window.getSCRib=async function getSCRib(api){
  try{return valueOfRib(await api.inspect({timeline:false,bodies:false}))}catch{return null}
}
// The browser host writes ui.screenshot to its virtual filesystem. Request a
// fresh paint, then copy a nonblank frame before WebGL discards the buffer.
// This leaves the document, camera, and user's selection untouched.
window.captureSC=async function captureSC(frame,api){
  try{
    const win=frame?.contentWindow||frame
    if(!win?.document||typeof api?.request!=='function')return null
    const source=[...win.document.querySelectorAll('canvas')].filter(c=>c.width>1&&c.height>1)
      .sort((a,b)=>b.width*b.height-a.width*a.height)[0]
    if(!source)return null
    const out=document.createElement('canvas'),probe=document.createElement('canvas')
    const scale=Math.min(1,1800/source.width,1280/source.height)
    out.width=Math.max(1,Math.round(source.width*scale))
    out.height=Math.max(1,Math.round(source.height*scale))
    probe.width=96;probe.height=64
    const dest=out.getContext('2d'),test=probe.getContext('2d',{willReadFrequently:true})
    if(!dest||!test)return null
    return await new Promise(resolve=>{
      let frameId=0,count=0,valid=false,painted=false,done=false
      const timer=setTimeout(()=>finish(),4000)
      function finish(){
        if(done)return
        done=true;clearTimeout(timer)
        try{
          win.cancelAnimationFrame(frameId)
          const image=valid?out.toDataURL('image/jpeg',0.92):null
          resolve(image?.startsWith('data:image/jpeg;base64,')?image:null)
        }catch{resolve(null)}
      }
      function sample(){
        if(done)return
        try{
          if(!source.isConnected||!source.width||!source.height)return finish()
          test.clearRect(0,0,96,64)
          test.drawImage(source,0,0,96,64)
          const pixels=test.getImageData(0,0,96,64).data
          const colors=new Set()
          for(let i=0;i<pixels.length&&colors.size<12;i+=4){
            if(pixels[i+3]>128)colors.add((pixels[i]<<16)|(pixels[i+1]<<8)|pixels[i+2])
          }
          if(colors.size>=12){
            dest.drawImage(source,0,0,out.width,out.height)
            valid=true
          }
          if((painted&&valid)||++count>=32)return finish()
          frameId=win.requestAnimationFrame(sample)
        }catch{finish()}
      }
      Promise.resolve().then(()=>api.request('ui.screenshot')).then(()=>{painted=true},()=>{painted=true})
      frameId=win.requestAnimationFrame(sample)
    })
  }catch{return null}
}
window.setSCRib=async function setSCRib(api,rib){
  const mm=dimension(rib)
  if(!api||typeof api.execute!=='function')throw Error('SolidCraft 编辑器尚未就绪')
  if(building.has(api))throw Error('气缸体正在重建，请等待当前操作完成')
  building.add(api)
  try{
    const current=await window.getSCRib(api)
    if(current===null)throw Error('当前设计缺少可读的 ribThickness 参数，请在原生编辑器中核对')
    if(Math.abs(current-mm)>1e-7){
      const result=await api.execute('parameters.change',{name:'ribThickness',expression:mm+' mm'})
      if(result?.errors?.length)throw Error('部分原生特征未重建成功，请在时间线中核对')
    }
    return await confirmBlock(api,mm)
  }finally{building.delete(api)}
}
window.makeSCBlock=async function makeSCBlock(api,rib=4){
  if(!api||typeof api.request!=='function'||typeof api.inspect!=='function'||typeof api.execute!=='function')throw Error('SolidCraft 编辑器尚未就绪')
  const mm=dimension(rib)
  if(building.has(api))throw Error('正在创建气缸体，请等待当前操作完成')
  building.add(api)
  try{
    const start=await api.inspect({timeline:'summary'})
    if(!Array.isArray(start?.bodies)||!Array.isArray(start?.timeline)||start.bodies.length||start.timeline.length||start.active_sketch!=null||start.sketches?.length||start.params?.length||start.dirty){
      throw Error('示例仅能在空白设计中创建，已有工作保持不变')
    }
    const commands=[]
    const add=(command,params)=>commands.push({command,params})
    const box=(name,length,width,height,corner)=>add('solid.box',{name,corner,length,width,height,operation:'join'})
    const cylinder=(name,base,radius,height,axis='Z',operation='cut')=>add('solid.cylinder',{name,base,radius,height,axis,operation})
    const repeat=(feature,count1,spacing1,secondRow)=>add('solid.pattern.rectangular',{
      features:[feature],dir1:[1,0,0],count1,spacing1,
      ...(secondRow?{dir2:[0,1,0],count2:2,spacing2:secondRow}:{})
    })
    add('parameters.change',{name:'ribThickness',expression:mm+' mm',unit:'mm',comment:'加强筋厚度 · 气缸体示例',favorite:true})
    add('solid.box',{name:'缸体毛坯',body_name:'气缸体',corner:[-199,-60,0],length:398,width:120,height:146})
    box('缸盖结合面',414,144,14,[-207,-72,140])
    box('曲轴箱底座',420,150,16,[-210,-75,-12])
    add('solid.box',{name:'加强筋',center:[-180,0,72],length:'ribThickness',width:138,height:142,operation:'join'})
    repeat('加强筋',5,90)
    cylinder('气缸孔',[-150,0,-20],41,186)
    repeat('气缸孔',4,100)
    cylinder('缸套沉孔',[-150,0,151],45,8)
    repeat('缸套沉孔',4,100)
    cylinder('缸盖螺栓孔',[-150,-52,118],5,44)
    repeat('缸盖螺栓孔',4,100,104)
    cylinder('侧面工艺孔座',[-135,-71,82],15,15,'Y','join')
    repeat('侧面工艺孔座',4,90)
    cylinder('侧面工艺孔',[-135,-74,82],8,18,'Y')
    repeat('侧面工艺孔',4,90)
    const result=await api.request('engine.batch',{commands,rollback:true})
    if(result.failed||result.completed!==commands.length){
      const failure=result.failed||{}
      throw Error('气缸体构建失败 · '+(failure.command||'批处理')+' · '+(failure.error||'未完成全部特征'))
    }
    const model=await confirmBlock(api,mm)
    await api.execute('view.isometric')
    await api.execute('view.fit')
    return model
  }finally{building.delete(api)}
}
})();
