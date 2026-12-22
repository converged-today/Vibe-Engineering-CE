// 第 05 章。网格准备可以共享，应用后的工况、确认和求解请求绝不共享。
import {same} from './mechanics-state.js'
import {findReusable} from './mesh-reuse.js'
import {getBytes} from './portable.js'
import {hostGuard} from './host-guard.js'

const label={frequency:'模态分析',static:'静力分析'}
const states={queued:'排队',running:'准备中',completed:'网格已就绪',failed:'准备失败',canceled:'已取消',unknown:'待核实'}
const digest=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v)
const live=a=>['queued','running'].includes(a.status)
const invalid=()=>{throw Error('计划、原件或网格版本已变化，请重新核对。')}
const recipe=({size_mm,order,fineness})=>({size_mm,order,fineness})
const title=t=>(t.size_mm?t.size_mm+' mm':'自动边长')+' · '+(t.order===1?'一次':'二次')+'四面体 · 精细度 '+t.fineness
const removed=(plan,k)=>plan.withdrawals.some(row=>Object.hasOwn(row.tickets,k))
const latest=(plan,key)=>plan.attempts.findLast(a=>a.mesh_id===key)
const ref=p=>({system_id:p.system_id,node_id:p.node_id,plan_id:p.plan_id})

export function canPlan(view,node){
  return !!view.session.hasMeshPlans&&!view.s.systemKey&&!view.s.recoveredFrom&&
    !node.historic&&!node.readOnly&&view.db().systems.some(r=>r[0]===view.sys()&&r[6]==='user')
}

export function checkPlan(plan,scope,preview=false){
  if(!plan||['system_id','node_id','plan_id','project_id','source_sha256','source_mesh_id','targets','revision','plan_sha256']
    .some(k=>scope[k]!=null&&!same(plan[k],scope[k]))||
    !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(plan.plan_id)||
    !Number.isSafeInteger(plan.revision)||plan.revision<=0||
    ![plan.scope_sha256,plan.plan_sha256,plan.source_sha256,plan.source_mesh_id].every(digest)||
    !Array.isArray(plan.targets)||!plan.targets.length||plan.targets.length>2||!plan.groups)invalid()
  const groupKeys=Object.keys(plan.groups)
  if(!groupKeys.length||groupKeys.length>2||groupKeys.some(k=>!digest(k)||!Array.isArray(plan.groups[k])||!plan.groups[k].length))invalid()
  const targets=plan.targets.map(r=>r.target)
  if(plan.targets.some(t=>!Number.isFinite(t.size_mm)||t.size_mm<0||t.size_mm>1e9||
      ![1,2].includes(t.order)||!Number.isInteger(t.fineness)||t.fineness<1||t.fineness>10))invalid()
  if(new Set(targets).size!==targets.length||targets.some(k=>!Object.hasOwn(label,k))||
      !same(Object.values(plan.groups).flat().sort(),[...targets].sort()))invalid()
  if(targets.length===2&&(groupKeys.length===1)!==same(...plan.targets.map(recipe)))invalid()
  if(preview)return plan
  if(!digest(plan.state_sha256)||!Array.isArray(plan.attempts)||!Array.isArray(plan.withdrawals))invalid()
  const ids=new Set(),last=new Map()
  for(const a of plan.attempts){
    const old=last.get(a.mesh_id)
    if(!groupKeys.includes(a.mesh_id)||!Object.hasOwn(states,a.status)||!/^job-[a-f0-9]{32}$/.test(a.job_id)||
        !/^ticket-[a-f0-9]{32}$/.test(a.ticket_id)||ids.has(a.job_id)||ids.has(a.ticket_id)||
        (old?old.status!=='failed'||a.retry_of!==old.ticket_id:a.retry_of!=null||a.request_id!==plan.plan_id))invalid()
    ids.add(a.job_id);ids.add(a.ticket_id);last.set(a.mesh_id,a)
    if(a.status==='completed'){
      const r=a.summary
      if(!r||r.mesh_id!==a.mesh_id||r.input_sha256!==plan.source_sha256||!digest(r.mesh_sha256)||
          !digest(r.topology_sha256)||r.gmsh_version!==plan.gmsh_version||
          !same({size_mm:r.requested_size_mm,order:r.order,fineness:r.fineness},recipe(plan.targets.find(t=>t.target===plan.groups[a.mesh_id][0]))))invalid()
    }else if(a.summary!=null)invalid()
  }
  if(last.size!==groupKeys.length)invalid()
  for(const w of plan.withdrawals){
    if(!same(ref(w),ref(plan))||w.plan_sha256!==plan.plan_sha256)invalid()
    for(const [k,ticket] of Object.entries(w.tickets)){
      const row=plan.attempts.find(a=>a.ticket_id===ticket)
      if(!row||!plan.groups[row.mesh_id].includes(k))invalid()
    }
  }
  return plan
}

export async function attachPrepared(view,node,plan,k,current,collect){
  if(!current()||removed(plan,k))invalid()
  const key=Object.keys(plan.groups).find(id=>plan.groups[id].includes(k))
  const a=latest(plan,key),source=node.stepMesh.source
  if(a?.status!=='completed'||!a.summary||source.blob_sha256!==plan.source_sha256||
      node.rev!==plan.source_revision||node.stepMesh.versions[node.stepMesh.selected].mesh_id!==plan.source_mesh_id)invalid()
  const {s,session}=view,bytes=await getBytes(session.workspace,source.blob_sha256)
  if(!current())invalid()
  const settings=recipe(plan.targets.find(t=>t.target===k))
  const ready=await collect(view,bytes,settings,new AbortController().signal,a.summary)
  const record={source:ready.source,selected:0,versions:[ready.version]}
  if(!same(ready.source,source)||ready.version.mesh_id!==key||ready.version.mesh.blob_sha256!==a.summary.mesh_sha256||
      ready.version.topology.blob_sha256!==a.summary.topology_sha256||await findReusable(record,settings)!==0||!current())invalid()
  const id='cad'+plan.plan_id.replaceAll('-','')+k
  const origin={plan_id:plan.plan_id,ticket_id:a.ticket_id,target:k,mesh_id:key}
  const existing=view.node(id)
  if(existing){
    const v=existing.stepMesh?.versions?.[0]
    if(!same(existing.meshPlanOrigin,origin)||existing.meshCaseOf!==node.id||existing.rev!==node.rev||
        existing.stepMesh.selected!==0||v?.mesh_id!==key||!same(v.mesh,ready.version.mesh)||!same(v.topology,ready.version.topology)||
        !same(existing.stepMesh.source,source))invalid()
    return existing
  }
  const target={id,type:'part',name:node.name.slice(0,45)+' · '+label[k]+' · '+plan.plan_id.slice(0,8),
    standalone:true,imported:true,parent:node.parent,rev:node.rev,meshCaseOf:node.id,meshCaseId:id,meshStrategyId:id,
    meshPlanOrigin:origin,stepMesh:record}
  for(const name of ['nativeRevision','parametricRevision','coverReplay','stepEdit','stepReplay']){
    if(node[name])target[name]=structuredClone(node[name])
  }
  s.nodes.push(target)
  try{
    if(!await session.flush())throw Error('工况保存失败，请检查工程。')
  }catch(e){
    s.nodes=s.nodes.filter(n=>n!==target)
    if(view.s===s)view.save()
    throw e
  }
  return target
}

export function bindMeshPlan(view,el,node,current,collect){
  const entry=el.querySelector('[data-mesh-plan]')
  if(!entry)return
  const {session,esc:E,s}=view,{workspace,projectId}=session,system_id=view.sys(),node_id=node.id
  const context={system_id,node_id},scope={...context,project_id:projectId}
  const base=node.stepMesh.versions[node.stepMesh.selected]
  const host=hostGuard(view)
  entry.onclick=()=>view.modal('多分析准备 · STEP',
    '<div data-mesh-plans style="overflow-wrap:anywhere"></div><p class="ve-red" role="alert"></p>',body=>{
      const panel=body.querySelector('[data-mesh-plans]'),alert=body.querySelector('[role=alert]')
      const active=()=>panel.isConnected&&current()&&view.s===s&&view.sys()===system_id&&
        view.session===session&&session.projectId===projectId&&session.workspace===workspace&&canPlan(view,node)
      const guard=()=>{
        const tab=view.active()
        if(!active()||tab.k!=='stepMesh'||tab.id!==node_id||tab.vtLook||tab.readOnly||tab.historic)invalid()
      }
      let busy=false
      const button=(op,text,value='',primary=false)=>'<button class="btn'+(primary?' primary':'')+'" data-mp-'+op+'="'+E(value)+'">'+text+'</button>'
      function bind(op,action){
        panel.querySelectorAll('[data-mp-'+op+']').forEach(btn=>{
          btn.onclick=async()=>{
            if(busy||!btn.isConnected)return
            busy=btn.disabled=true
            alert.textContent=''
            try{guard();await action(btn.getAttribute('data-mp-'+op))}
            catch(e){if(active())alert.textContent=e.message}
            finally{busy=btn.disabled=false}
          }
        })
      }
      async function saved(){
        guard()
        if(!await session.flush())throw Error('工程保存失败，未执行操作。')
        guard()
        return session.revision
      }
      async function post(op,data){
        guard()
        if(['preview','submit','retry'].includes(op)&&s.enabled?.Gmsh===false)throw Error('当前工程已停用 Gmsh。')
        const response=await fetch('/api/personal/step-mesh/plans/'+op,{
          method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-VE-Workspace':workspace,'X-VE-Project-Id':projectId},
          body:JSON.stringify(data)})
        const result=await response.json()
        guard()
        if(response.headers.get('X-VE-Workspace')!==workspace)invalid()
        if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'请重新核对准备记录。')
        return result
      }
      async function read(p){
        const result=await post('read',ref(p))
        return checkPlan(result,{...scope,...ref(p),plan_sha256:p.plan_sha256})
      }
      function back(){
        panel.insertAdjacentHTML('beforeend','<p>'+button('home','返回计划')+'</p>')
        bind('home',home)
      }
      async function home(){
        const revision=await saved()
        const {plans}=await post('history',context)
        for(const plan of plans)checkPlan(plan,scope)
        if(session.revision!==revision)invalid()
        panel.innerHTML='<b>'+E(node.name)+' · '+E(node.rev)+'</b><p class="ve-note">按同一 STEP 和标准四面体配方共享准备。只生成网格，不启动求解。每个工况需独立设置材料、支承和载荷。</p>'+
          Object.entries(label).map(([k,name])=>'<fieldset data-mp-set="'+k+'"><legend><label><input type="checkbox" checked> '+name+'</label></legend>'+
            '<div class="ve-row"><label>目标边长 / mm <input type="number" min="0" max="1000000000" step="any" required style="width:90px" name="size" value="'+E(String(base.settings.size_mm))+'"></label>'+
            '<label>阶次 <select name="order"><option value="1">一次</option><option value="2" '+(+base.settings.order===2?'selected':'')+'>二次</option></select></label>'+
            '<label>精细度 <input type="number" name="fine" min="1" max="10" required style="width:60px" value="'+E(String(base.settings.fineness))+'"></label></div></fieldset>').join('')+
          '<p class="ve-sub">边长 0 表示自动。仅共用同尺寸、同阶次和同精细度的准备，不继承局部加密。</p>'+
          button('preview','预览依赖','',true)+'<hr><b>本对象最近 20 个计划</b>'+
          plans.map((p,i)=>'<p>'+button('history',E(p.plan_id)+' · '+p.attempts.length+' 次准备',String(i))+'</p>').join('')
        bind('history',async i=>show(await read(plans[i])))
        bind('preview',async()=>{
          const targets=[]
          for(const set of panel.querySelectorAll('[data-mp-set]')){
            if(!set.querySelector('[type=checkbox]').checked)continue
            for(const item of set.querySelectorAll('[type=number]'))if(!item.reportValidity())return
            targets.push({target:set.dataset.mpSet,size_mm:set.querySelector('[name=size]').valueAsNumber,
              order:+set.querySelector('[name=order]').value,fineness:set.querySelector('[name=fine]').valueAsNumber})
          }
          if(!targets.length)throw Error('请选择要准备的分析。')
          const selection={...context,plan_id:crypto.randomUUID(),targets,revision:await saved()}
          const plan=checkPlan(await post('preview',selection),{...scope,...selection,source_sha256:node.stepMesh.source.blob_sha256,
            source_mesh_id:base.mesh_id},true)
          panel.innerHTML='<b>准备依赖 · '+Object.keys(plan.groups).length+' 个网格任务</b>'+
            Object.values(plan.groups).map((ks,i)=>'<p>准备 '+(i+1)+' · '+title(targets.find(t=>t.target===ks[0]))+' → '+ks.map(k=>label[k]).join('、')+'</p>').join('')+
            '<p class="ve-sub">每项申请 '+plan.resources.cpu_threads+' 线程、'+plan.resources.memory_mib+' MiB 内存、'+plan.resources.disk_mib+
            ' MiB 磁盘。Gmsh '+E(plan.gmsh_version)+' · 仅网格准备</p><p>STEP '+E(plan.source_sha256)+'</p><p>计划 '+E(plan.plan_sha256)+'</p>'+
            button('submit','确认并准备网格','',true)
          bind('submit',async()=>{
            if(await saved()!==plan.revision)invalid()
            await send('submit',{...selection,plan_sha256:plan.plan_sha256,confirmed:true},plan)
          })
          back()
        })
      }
      async function send(op,data,p){
        host.submitting(true)
        try{show(checkPlan(await post(op,data),{...scope,...ref(p),plan_sha256:p.plan_sha256}))}
        catch(e){
          if(active()){
            panel.innerHTML='<p>未核实请求回执 · '+E(p.plan_id)+'</p>'+button('check','回查原计划')
            bind('check',async()=>show(await read(p)))
            back()
          }
          throw e
        }finally{host.submitting(false);void view.tickets?.refresh()}
      }
      function show(p){
        const outstanding={}
        panel.innerHTML='<b>准备计划 '+E(p.plan_id)+'</b><p class="ve-sub">源版本 '+E(p.source_revision)+' · STEP '+E(p.source_sha256)+'</p>'+
          Object.entries(p.groups).map(([key,ks],i)=>{
            const a=latest(p,key),remaining=ks.filter(k=>!removed(p,k))
            const attempts=p.attempts.filter(x=>x.mesh_id===key)
            return '<section class="ve-note" data-mp-task><b>准备 '+(i+1)+' · '+title(p.targets.find(t=>ks.includes(t.target)))+'</b>'+
              attempts.map(x=>'<p data-mp-attempt>'+E(x.ticket_id)+' · '+states[x.status]+(x.message?' · '+E(x.message):'')+'</p>').join('')+
              ks.map(k=>{
                if(!remaining.includes(k))return '<p>'+label[k]+' · 已撤销</p>'
                if(live(a))outstanding[k]=a.ticket_id
                const status=a.status==='completed'?button('use','打开独立工况',k):live(a)?button('impact','撤销此路径',k):
                  a.status==='failed'?'等待准备重试':'等待核实'
                return '<p>'+label[k]+' → '+status+'</p>'
              }).join('')+(a.status==='failed'&&remaining.length?button('retry','重试本项准备',a.ticket_id):'')+'</section>'
          }).join('')+'<p>'+button('refresh','刷新原票据')+(Object.keys(outstanding).length>1?button('impact','撤销全部活动路径','all'):'')+'</p>'
        bind('refresh',async()=>show(await read(p)))
        bind('impact',k=>{
          const tickets=k==='all'?outstanding:{[k]:outstanding[k]}
          panel.innerHTML='<b>撤销影响</b>'+Object.entries(p.groups).map(([key,ks],i)=>{
            const keep=ks.filter(v=>!removed(p,v)&&!tickets[v])
            return '<p>准备 '+(i+1)+' · '+(keep.length?'保留 '+keep.map(v=>label[v]).join('、'):'停止准备')+'</p>'
          }).join('')+'<p>撤销 '+Object.keys(tickets).map(v=>label[v]).join('、')+'。已完成的网格和原工况保留。</p>'+
            button('withdraw','确认撤销')
          bind('withdraw',()=>change('cancel',{tickets}))
          back()
        })
        bind('retry',ticket_id=>{
          const a=p.attempts.find(x=>x.ticket_id===ticket_id)
          panel.innerHTML='<p>重试同一配方 · '+title(p.targets.find(t=>p.groups[a.mesh_id].includes(t.target)))+'</p>'+
            '<p>影响 '+p.groups[a.mesh_id].filter(k=>!removed(p,k)).map(k=>label[k]).join('、')+'，其他路径保持原票据。</p>'+
            button('again','确认重试准备')
          bind('again',()=>change('retry',{ticket_id}))
          back()
        })
        async function change(op,fields){
          await send(op,{...ref(p),...fields,revision:await saved(),plan_sha256:p.plan_sha256,
            state_sha256:p.state_sha256,confirmed:true,request_id:crypto.randomUUID()},p)
        }
        bind('use',async k=>{
          const original=await read(p)
          if(original.state_sha256!==p.state_sha256)invalid()
          const verify=await post('preview',{...ref(p),targets:p.targets,revision:await saved()})
          if(verify.scope_sha256!==p.scope_sha256)invalid()
          const target=await attachPrepared(view,node,p,k,active,collect)
          if(active()){view.close();view.open(k==='static'?'statics':'stepMesh',target.id)}
        })
        back()
      }
      home().catch(e=>{if(active())alert.textContent=e.message})
    },660)
}
