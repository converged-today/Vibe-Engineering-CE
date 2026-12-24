// The CLI supplies dimensions only. Build every CAD command locally, never from model code.
const dimensions=/^四孔双筋支架 · mm\n底板 ([\d.]+) × ([\d.]+) × ([\d.]+)，通孔 Ø([\d.]+)，边距 ([\d.]+)\n双筋 ([\d.]+) × ([\d.]+) × ([\d.]+)，中心距 ([\d.]+)(?:\n|$)/

export function bracketPlan(message) {
  if (message?.serviceId!=='ce.codex.bracket' || message.user || !message.origin ||
      !message.request_id || !message.serviceDigest || typeof message.text!=='string') return null
  const edit=/^支架试改 · mm\n双筋宽度 ([\d.]+) → ([\d.]+)(?:\n|$)/.exec(message.text)
  if(edit){
    const [before,after]=edit.slice(1).map(Number)
    return before!==after && [before,after].every(x=>x>=1 && x<=100 && +x.toFixed(3)===x)
      ?{edit:'ribWidth',before,after}:null
  }
  const match=dimensions.exec(message.text)
  if(!match)return null
  const values=match.slice(1).map(Number)
  if(!values.every(x=>Number.isFinite(x)&&x>=1&&x<=1000&&+x.toFixed(3)===x)) return null
  const [length,width,thickness,diameter,inset,span,rib,height,spacing]=values
  if (2*inset<=diameter || 2*inset+diameter>=Math.min(length,width) ||
      span>=length || spacing<=rib || spacing+rib+diameter>=width-2*inset) return null
  return {length,width,thickness,diameter,inset,span,rib,height,spacing}
}

export function widthTarget(state,plan) {
  const work=state.parametric
  const model=work?.models.find(m=>m.source.blob_sha256===work.active)
  const row=model?.records.at(-1)?.metadata
  if (!row || row.name!=='双筋安装支架' || row.source_sha256!==work.active ||
      row.params.find(p=>p.name==='ribWidth'&&p.unit==='mm')?.value!==plan.before ||
      JSON.stringify(row.edits)!==JSON.stringify(model.draft.edits))return null
  return row
}

export function bracketVolume({length,width,thickness,diameter,span,rib,height}) {
  return (length*width-Math.PI*diameter**2)*thickness+2*span*rib*height
}

export function bracketCommands(plan) {
  const {length,width,thickness,diameter,inset,span,rib,height,spacing}=plan
  const commands=[]
  const add=(command,params)=>commands.push({command,params})
  for(const [name,value] of Object.entries({ribHeight:height,ribWidth:rib,holeRadius:diameter/2,
    plateLength:length,plateWidth:width,plateThickness:thickness,ribLength:span})) {
    add('parameters.add',{name,expression:value+' mm',unit:'mm'})
  }
  add('solid.box',{length:'plateLength',width:'plateWidth',height:'plateThickness',
    center:[0,0,thickness/2],body_name:'Bracket',name:'Plate'})
  let hole=0
  for(const x of [-1,1]) for(const y of [-1,1]) {
    add('solid.cylinder',{base:[x*(length/2-inset),y*(width/2-inset),-1],
      radius:'holeRadius',height:thickness+2,operation:'cut',name:'H0'+(++hole)})
  }
  for(const side of [-1,1]) {
    add('solid.box',{length:'ribLength',width:'ribWidth',height:'ribHeight',
      center:[0,side*spacing/2,thickness+height/2],operation:'join',name:side<0?'Rib1':'Rib2'})
  }
  return commands
}

export async function buildBracket(api,plan,guard) {
  // Called only in a fresh SolidCraft frame. Do not modify the user's open document.
  const blank=await api.request('document.export')
  if (JSON.parse(blank.text).features?.length) throw Error('请在空白建模窗口中创建支架。')
  guard()
  await api.request('document.import',{text:blank.text,name:'Bracket'})
  const result=await api.request('engine.batch',{commands:bracketCommands(plan),rollback:true})
  guard()
  const state=await api.inspect({measure:true,timeline:'summary'})
  const [body]=state.bodies
  if (result.undone!==0 || state.units!=='mm' || state.bodies.length!==1 ||
      !body?.closed || body.kernel?.shells!==1 || body.face_types?.cylinder!==4 ||
      state.timeline.length!==7 || state.timeline.some(t=>t.error) ||
      !(Math.abs(body.volume_mm3-bracketVolume(plan))<1e-5)) {
    throw Error('支架的实体、孔数、特征或体积不符，未保存。')
  }
  return (await api.request('document.export')).text
}
