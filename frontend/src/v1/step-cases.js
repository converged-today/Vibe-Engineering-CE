// 每个工况/方案有自己的网格工作页。复制时只沿用经核对的同版几何和已应用设置。
import {checkConnectors,contactKinds,exclusiveStatics,same,verifyConnectorModel} from './mechanics-state.js'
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
    index:record.versions.indexOf(v),step:record.source.blob_sha256,meshId:v.mesh_id,
    mesh:v.mesh.blob_sha256,topology:v.topology?.blob_sha256}
}
export function guardMesh(view,node,record,v){
  const owner=view.s,session=view.session,scope=meshScope(view,node,record,v)
  return ()=>view.s===owner&&view.session===session&&view.node(node.id)===node&&node.stepMesh===record&&
    record.versions[record.selected]===v&&same(scope,meshScope(view,node,record,v))
}

export function meshTemplate(node){
  const record=node.stepMesh,v=record.versions[record.selected]
  if(!v?.mesh_id||!v.topology?.blob_sha256||!v.mesh?.blob_sha256||!record.source?.blob_sha256)
    throw Error('原始 STEP、网格或拓扑缺失，请重新核对。')
  const settings=pick(v,conditions)
  for(const item of Object.values(settings).flat()){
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
const noncePattern=/^step\.([a-f0-9-]{36})\.[a-f0-9]{64}$/
const settings=v=>pick(v,conditions)
const encode=new TextEncoder()
// 对象键顺序不属于工况。数组顺序（包括连接器、接触对和增量）保持原样。
const canonical=data=>JSON.stringify(data,(_,v)=>v&&typeof v==='object'&&!Array.isArray(v)
  ?pick(v,Object.keys(v).sort()):v)

export function caseIdentity(view,node,record,v){
  const scope=meshScope(view,node,record,v)
  if(!scope.workspace||!scope.system||!scope.node||!scope.step||!scope.meshId||!scope.mesh||scope.index<0)
    throw Error('缺少工作区、系统或原网格身份，请重新打开工作页。')
  const applied=structuredClone(settings(v))
  const version=canonical(applied)
  const request=async(kind,model,nonce)=>{
    // INP 模态票据没有 mesh_id。网格和选区由本次 STEP 页面提供，读取时再核对原始与重建输入。
    const id=[scope,kind,version,model.model_id,model.input_sha256,
        kind==='frequency'?model.normalized_sha256:model.candidate_sha256,nonce]
    return 'step.'+nonce+'.'+await fingerprint(encode.encode(JSON.stringify(id)))
  }
  const current=()=>view.node(node.id)===node&&node.stepMesh===record&&
    same(scope,meshScope(view,node,record,v))&&same(applied,settings(v))
  async function matches(job){
    const nonce=noncePattern.exec(job.request_id)?.[1],kind=job.analysis||job.kind
    if(!nonce||!kind||!job.job_id||!job.ticket_id||!job.model_id||!job.input_sha256)return false
    if(job.mesh_id!=null&&job.mesh_id!==scope.meshId)return false
    if(kind==='frequency'?!job.normalized_sha256:!job.mesh_id||!job.candidate_sha256)return false
    return job.request_id===await request(kind,job,nonce)
  }
  return {scope,request,current,matches}
}

// 模态每次预检查会重新分配模型号。只在原工况、原始输入和重建输入都一致时重送原模型。
const attempts=new Map()
function pending(key){
  const local=attempts.get(key)
  if(local)return local
  let value
  try{value=sessionStorage.getItem(key)}catch{}
  return value?JSON.parse(value):null
}
function mark(key,value){
  if(value)attempts.set(key,value)
  else attempts.delete(key)
  try{
    if(value)sessionStorage.setItem(key,JSON.stringify(value))
    else sessionStorage.removeItem(key)
  }catch{}
}

export function stepCaseView(view,node,record,v){
  const active=guardMesh(view,node,record,v)
  const check=()=>{if(!active())throw Error('工程、工况或网格已变化，请重新复核。')}
  async function confirm(kind,model,source,open){
    try{
      check()
      if(model.mesh_id!==v.mesh_id||!model.model_id||!model.input_sha256||
          (kind==='frequency'?model.analysis!=='frequency'||!model.normalized_sha256:!model.candidate_sha256))
        throw Error('冻结输入与当前网格不符。')
      const {scope,request,current}=caseIdentity(view,node,record,v)
      const snapshot=structuredClone(model)
      const validate=()=>{
        check()
        // 网格身份仍相同时，明确指出确认期间新出现的互斥条件。
        if(kind==='statics')exclusiveStatics(v)
        if(!current()||!same(model,snapshot))throw Error('当前条件或冻结输入已变化，请重新复核。')
        if(kind==='joint'||kind==='clamp')verifyConnectorModel(kind,v,model)
        else if(kind!=='statics')checkConnectors(v,kind)
        source()
      }
      validate()
      const key='ve.step.'+await request(kind,kind==='frequency'?{...snapshot,model_id:null}:snapshot,'')
      const prior=pending(key)
      const frozen={...snapshot}
      if(prior&&kind==='frequency'){
        if(!/^model-[a-f0-9]{32}$/.test(prior.model_id))throw Error('原模型号无效。')
        frozen.model_id=prior.model_id
      }
      const nonce=prior?noncePattern.exec(prior.requestId)?.[1]:crypto.randomUUID()
      const requestId=await request(kind,frozen,nonce)
      if(prior&&(!nonce||requestId!==prior.requestId))throw Error('原请求与当前工况不符，请核对本机作业。')
      validate()
      open(validate,{
        summary:node.name+' · 工况 '+scope.caseId+' · 方案 '+scope.strategyId+' · M'+(scope.index+1),
        requestId,retry:!!prior,visible:()=>active()&&current(),
        async prepare(){
          validate()
          if(!await view.session.flush())throw Error('工况保存失败，未提交。')
          validate()
        },
        sending(){
          validate()
          const last=pending(key)
          if(last&&last.requestId!==requestId)throw Error('请先核对上次请求。')
          mark(key,{requestId,model_id:frozen.model_id})
        },
        async receipt(job){
          // 迟到回执只核对提交时的值，不写当前工作页或正在查看的快照。
          if(job.request_id!==requestId||!job.job_id||!job.ticket_id||
             (kind!=='frequency'||job.mesh_id!=null)&&job.mesh_id!==scope.meshId||
             kind==='frequency'&&job.analysis!=='frequency'||
             job.analysis&&job.analysis!==kind||await request(kind,job,nonce)!==requestId)
            throw Error('票据与原工况不匹配，请核对本机作业。')
          if(pending(key)?.requestId===requestId)mark(key,null)
        },
      },frozen)
    }catch(error){view.toast(error.message)}
  }
  const tickets={...view.tickets,
    async staticJobs(meshId,live=()=>true){
      check()
      const identity=caseIdentity(view,node,record,v)
      const jobs=await view.tickets.staticJobs(meshId,live)
      const matches=await Promise.all(jobs.map(job=>job.run_id&&job.model&&
        identity.matches({...job,analysis:'statics'})))
      check()
      if(!live()||!identity.current())return []
      return jobs.filter((_,i)=>matches[i])
    },
    async stepHistory(live=()=>true){
      check()
      const identity=caseIdentity(view,node,record,v)
      const rows=await view.tickets.stepHistory(identity.matches,()=>live()&&active()&&identity.current())
      check()
      return live()&&identity.current()?rows:[]
    },
    confirmMechanics:(kind,model,source)=>confirm(kind,model,source,
      (validate,link)=>view.tickets.confirmMechanics(kind,model,validate,link)),
    confirmContact:(model,source)=>confirm('contact',model,source,
      (validate,link)=>view.tickets.confirmContact(model,validate,link)),
    confirmModel:(model,source)=>confirm('frequency',model,source,
      (validate,link,frozen)=>view.tickets.confirmModel(frozen,validate,link))}
  return Object.create(view,{tickets:{value:tickets},stepActive:{value:active}})
}
export {stepCaseView as staticCaseView}

// 收敛对比可以跨本工况的网格版本，不跨系统、设计、工况、方案或未复核的设置。
export async function comparisonScope(view,job){
  const owner=view.s
  for(const node of owner.nodes){
    const record=node.stepMesh
    const anchor=record?.versions.find(v=>v.mesh_id===job.mesh_id)
    if(!anchor)continue
    const source=caseIdentity(view,node,record,anchor)
    if(!await source.matches(job))continue
    const versions=new Map(record.versions.filter(v=>v.mesh?.blob_sha256&&v.topology?.blob_sha256)
      .map(v=>[v.mesh_id,caseIdentity(view,node,record,v)]))
    const check=()=>{
      if(view.s!==owner||!source.current())throw Error('原工况已变化，请重新打开运行。')
    }
    check()
    return async item=>{
      check()
      const identity=versions.get(item.mesh_id)
      const ok=item.analysis===job.analysis&&identity&&await identity.matches(item)
      check()
      return !!ok&&identity.current()
    }
  }
  throw Error('无法核对原工况及网格版本，请回到原作业查看。')
}

export function bindCaseHistory(view,el,node,current){
  const button=el.querySelector('[data-step-case-history]')
  if(!button)return
  button.onclick=()=>{
    if(!current())return view.toast('工况已变化，请重新打开网格。')
    view.modal('工况运行记录 · '+node.name,
      '<p class="ve-sub">只列本工况、方案及当前网格的记录。旧票据请在本机作业回看。</p>'+
      '<div data-step-runs>正在核对票据…</div>',async body=>{
        const box=body.querySelector('[data-step-runs]')
        const active=()=>box.isConnected&&current()
        try{
          const rows=await view.tickets.stepHistory(active)
          if(!active())return
          box.replaceChildren()
          if(!rows.length)box.textContent='当前条件暂无匹配的运行记录。'
          for(const row of rows){
            const link=document.createElement('button')
            link.className='ve-q'
            link.type='button'
            link.textContent=[row.name,row.status,row.run||row.ticket].join(' · ')
            link.onclick=()=>row.open().catch(e=>view.toast(e.message))
            box.append(link)
          }
        }catch(e){if(box.isConnected)box.textContent=e.message}
      })
  }
}
