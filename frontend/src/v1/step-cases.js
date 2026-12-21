// 每个工况/方案有自己的网格工作页。复制时只沿用经核对的同版几何和已应用设置。
import {contactKinds,same} from './mechanics-state.js'
import {fingerprint} from './portable.js'

const geometry=['mesh_id','mesh','topology','strategy','nodes','elements','solids','element_type',
  'size_mm','min_quality','quality_metric','source_unit','gmsh_version','settings','worst_element',
  'volume_mm3','mesh_volume_mm3']
const provenance=['nativeRevision','parametricRevision','stepReplay','coverReplay','stepEdit']
const conditions=['support','connectors','joint','statics',...contactKinds]
const pick=(v,keys)=>Object.fromEntries(keys.filter(k=>Object.hasOwn(v,k)).map(k=>[k,v[k]]))
const privateKeys=new Set(['confirmed','reviewed','authorization','request_id','ticket_id','job_id',
  'run_id','extraction_id','result','results','ticket','tickets','runs','jobs','accepted'])
function draft(value){
  if(Array.isArray(value))return value.map(draft)
  if(!value||typeof value!=='object')return value
  return Object.fromEntries(Object.entries(value).filter(([key])=>!privateKeys.has(key)).map(([k,v])=>[k,draft(v)]))
}

export function meshScope(view,node,record,v){
  return {workspace:view.session.workspace,project:view.session.projectId,system:view.sys?.()||view.s.systemKey,
    projectId:view.s.projectId,node:node.id,rev:node.rev,snap:node.vtSnap,
    caseId:node.meshCaseId||node.id,strategyId:node.meshStrategyId||node.id,
    index:record.selected,step:record.source.blob_sha256,meshId:v.mesh_id,
    mesh:v.mesh.blob_sha256,topology:v.topology?.blob_sha256}
}
export function guardMesh(view,node,record,v){
  const owner=view.s,scope=meshScope(view,node,record,v)
  return ()=>view.s===owner&&view.node(node.id)===node&&node.stepMesh===record&&
    record.versions[record.selected]===v&&same(scope,meshScope(view,node,record,v))
}

export function meshTemplate(node){
  const record=node.stepMesh,v=record.versions[record.selected]
  if(!v?.mesh_id||!v.topology?.blob_sha256||!v.mesh?.blob_sha256||!record.source?.blob_sha256)
    throw Error('原始 STEP、网格或拓扑缺失，请重新核对。')
  const settings=pick(v,conditions)
  for(const item of Object.values(settings)){
    if(item?.mesh_id&&item.mesh_id!==v.mesh_id||item?.mesh_sha256&&item.mesh_sha256!==v.mesh.blob_sha256||
        item?.topology_sha256&&item.topology_sha256!==v.topology.blob_sha256)
      throw Error('已应用条件不属于当前网格，无法复制。')
  }
  return structuredClone({...pick(node,provenance),rev:node.rev,parent:node.parent,
    stepMesh:{source:record.source,selected:0,versions:[{...pick(v,geometry),...draft(settings)}]}})
}

export async function copyMeshCase(view,node,name,strategy,verify,active){
  const owner=view.s,record=node.stepMesh,v=record.versions[record.selected]
  const current=guardMesh(view,node,record,v),template=meshTemplate(node)
  function check(){
    if(!active()||!current()||!same(template,meshTemplate(node)))throw Error('工程、网格或条件已变化，请重新核对。')
    if(!name.trim()||name.length>80||/[<>\p{Cc}]/u.test(name)||owner.nodes.some(n=>n.name===name.trim()))
      throw Error('请填写未使用的名称。')
  }
  check()
  if(await verify(view,record,v.settings)!==record.selected)throw Error('本机缺少可复用网格，请先生成网格。')
  check()
  const target={...template,id:view.uid('cad'),type:'part',imported:true,standalone:true,name:name.trim(),
    meshCaseOf:node.id,meshCaseId:strategy?(node.meshCaseId||node.id):view.uid('case'),
    meshStrategyId:view.uid('strategy')}
  if(strategy)target.meshStrategyOf=node.id
  owner.nodes.push(target)
  try{
    if(!await view.session.flush())throw Error('工况保存失败，请核对工作区。')
  }catch(e){
    owner.nodes=owner.nodes.filter(n=>n!==target)
    if(view.s===owner)view.save()
    throw e
  }
  if(active()&&current())view.open('stepMesh',target.id)
  return target
}

export function bindCaseCopy(view,el,node,verify,current){
  for(const button of el.querySelectorAll('[data-mesh-copy]')){
    button.onclick=()=>{
      const strategy=button.dataset.meshCopy==='strategy'
      const title=strategy?'新增对算方案':'复制工况'
      if(!current())return view.toast('当前网格已变化，请重新打开。')
      let template
      try{template=meshTemplate(node)}catch(error){return view.toast(error.message)}
      const name=node.name.slice(0,60)+(strategy?' · 对算方案':' · 工况副本')
      view.modal(title,'<form><label class="ve-field">名称<input required maxlength="80" value="'+view.esc(name)+'"></label>'+
        '<p>'+view.esc(node.name)+' · M'+(node.stepMesh.selected+1)+' · '+(strategy?'沿用工况编号，新建独立方案。':'新建工况和方案编号。')+'</p>'+
        '<p class="ve-sub">只复制本版已应用的条件，不带入确认、运行或结果。修改后须单独预检查。</p>'+
        '<div role="alert" class="ve-red"></div><div class="ve-act">'+view.button('close','取消','','btn')+
        '<button type="submit" class="primary">'+title+'</button></div></form>',body=>{
        const form=body.querySelector('form'),go=form.querySelector('[type=submit]')
        form.onsubmit=async event=>{
          event.preventDefault()
          if(go.disabled)return
          go.disabled=true
          try{
            if(!current()||!same(template,meshTemplate(node)))throw Error('网格或设置已变化，请重新打开。')
            await copyMeshCase(view,node,form.querySelector('input').value,strategy,verify,()=>body.isConnected&&current())
          }catch(e){body.querySelector('[role=alert]').textContent=e.message}
          finally{go.disabled=false}
        }
      })
    }
  }
}

// 同一网格、同一条件也可能属于不同工况。用提交时的身份核对本机已校验票据，不在工程中保存授权。
async function scopedRequest(scope,model,nonce){
  const bytes=new TextEncoder().encode(JSON.stringify([scope,model.model_id,model.mesh_id,
    model.input_sha256,model.candidate_sha256,nonce]))
  return 'step.'+nonce+'.'+await fingerprint(bytes)
}
export function staticCaseView(view,node,record,v){
  const current=guardMesh(view,node,record,v),scope=meshScope(view,node,record,v)
  const check=()=>{if(!current())throw Error('工程、工况或网格已变化，请重新复核。')}
  const tickets={...view.tickets,
    async staticJobs(meshId,active){
      check()
      const jobs=await view.tickets.staticJobs(meshId,active)
      const matches=await Promise.all(jobs.map(async job=>{
        if(job.mesh_id!==v.mesh_id||!job.run_id||!job.job_id||!job.ticket_id||!job.model)return false
        const nonce=/^step\.([a-f0-9-]{36})\.[a-f0-9]{64}$/.exec(job.request_id)?.[1]
        if(!nonce)return false
        return job.request_id===await scopedRequest(scope,job,nonce)
      }))
      check()
      return jobs.filter((_,i)=>matches[i])
    },
    async confirmMechanics(kind,model,source){
      try{
        check()
        if(kind!=='statics'||model.mesh_id!==v.mesh_id)throw Error('冻结输入与当前静力工况不符。')
        const requestId=await scopedRequest(scope,model,crypto.randomUUID())
        const validate=()=>{check();source()}
        validate()
        view.tickets.confirmMechanics(kind,model,validate,{
          summary:node.name+' · 工况 '+scope.caseId+' · 方案 '+scope.strategyId,requestId,
          async prepare(){
            validate()
            if(!await view.session.flush())throw Error('工况保存失败，未提交。')
            validate()
          },
          async receipt(job){
            if(job.request_id!==requestId||!job.job_id||!job.ticket_id||
              await scopedRequest(scope,job,requestId.split('.')[1])!==requestId)
              throw Error('票据与原工况不匹配，请核对本机作业。')
          },
        })
      }catch(error){view.toast(error.message)}
    }}
  return Object.create(view,{tickets:{value:tickets}})
}
