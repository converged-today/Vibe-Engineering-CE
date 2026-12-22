// 第 05 章。保存确认身份后才能派发。历史回看和重连只读取原批次。
import {checkReceipt,verifyRequest} from './external-analysis.js'
import {pendingBatches} from './batch-pending.js'
import {hostGuard} from './host-guard.js'
import {bindingMaterials} from './external-mesh-deck.js'
import {same} from './mechanics-state.js'

const kinds={'静力分析':'static','模态分析':'frequency'}
const targetOf=({analysis_id,case_id})=>({analysis_id,case_id})
const sha=x=>typeof x==='string'&&/^[0-9a-f]{64}$/.test(x)
const invalid=()=>{throw Error('批次与原工程、工况或冻结输入不符，请重新核对。')}

export function batchChoices(view){
  const rows=[]
  if(view.s.enabled?.CalculiX===false)return rows
  for(const node of view.s.nodes){
    if(node.type!=='analysis'||!kinds[node.kind]||node.standalone||node.counterpart)continue
    const part=view.node(node.input)
    if(!part||node.input!==node.parent||!node.rev||node.rev!==part.rev||(node.vtSnap||'')!==(part.vtSnap||''))continue
    for(const [index,c] of view.flowCases(node).entries()){
      const owner=index?c:node
      const binding=owner.externalBinding,mesh=owner.externalMesh
      if(index&&!c.externalCase||view.flowInputIssue?.(view.s,node,c.id)||[part,node,c].some(x=>x.historic||x.readOnly||x.mappingIssue||x.flowMissing?.length)||
        (owner.solver||node.solver)!=='CalculiX'||!binding?.model||!mesh?.source||binding.analysis!==kinds[node.kind]||
        mesh.source.blob_sha256!==binding.source_sha256||mesh.unit!==binding.unit)continue
      const scope={project_id:view.session.projectId,system_id:view.sys(),object_id:part.id,analysis_id:node.id,
        case_id:c.id,revision:node.rev,snapshot_id:node.vtSnap||'',analysis:binding.analysis,
        source_sha256:binding.source_sha256,unit:binding.unit,model_id:binding.model.model_id,
        input_sha256:binding.model.input_sha256,normalized_sha256:binding.model.normalized_sha256}
      rows.push({node,owner,scope,binding:structuredClone(binding),name:mesh.name,
        label:[part.name,node.name,c.name,node.kind,node.rev].join(' · ')})
    }
  }
  return rows
}

export async function verifyBatch(data,selection,project,receipt=false){
  if(!data||data.project_id!==project||data.batch_id!==selection.batch_id||data.system_id!==selection.system_id||
    !Array.isArray(data.members)||!data.members.length||data.members.length>8||!sha(data.plan_sha256)||
    !sha(data.solver_sha256)||!same(data.targets,data.members.map(m=>targetOf(m.scope)))||
    selection.targets&&(!same(selection.targets,data.targets)||(selection.retry_of??null)!==(data.retry_of??null))||
    selection.plan_sha256&&selection.plan_sha256!==data.plan_sha256||
    receipt&&(!Array.isArray(data.jobs)||data.jobs.length!==data.members.length))invalid()
  const seen=new Set(),ids=new Set()
  if(receipt&&(!Number.isSafeInteger(data.revision)||data.revision<1||
     selection.revision&&data.revision!==selection.revision))invalid()
  for(const [i,m] of data.members.entries()){
    const key=JSON.stringify(targetOf(m.scope))
    if(seen.has(key)||m.scope.project_id!==project||m.scope.system_id!==data.system_id||
       m.request_id?.split('.')[1]!==data.batch_id||!sha(m.mesh_key)||!sha(m.settings_sha256)||
       ['analysis','model_id','normalized_sha256','input_sha256'].some(k=>m.scope[k]!==m.model?.[k]))invalid()
    seen.add(key)
    await verifyRequest(m)
    if(receipt){
      const job=data.jobs[i]
      checkReceipt(m,job)
      const prior=selection.jobs?.[i]
      if(job.name!==m.model.name||job.report_plan_sha256!=null||ids.has(job.job_id)||ids.has(job.ticket_id)||
        !['queued','running','completed','failed','incomplete','unknown','canceled'].includes(job.status)||
        !Number.isFinite(Date.parse(job.submitted_at))||prior&&(
          ['request_id','job_id','ticket_id','submitted_at'].some(k=>prior[k]!==job[k])||
          prior.run_id&&job.run_id!==prior.run_id))invalid()
      ids.add(job.job_id)
      ids.add(job.ticket_id)
    }
  }
}

function checkCurrent(view,chosen){
  const rows=batchChoices(view)
  for(const row of chosen){
    const current=rows.find(entry=>same(row.scope,entry.scope))
    if(current?.node!==row.node||current.owner!==row.owner||current.name!==row.name||!same(row.binding,current.binding))invalid()
  }
}

function details(row){
  const b=row.binding
  const values=bindingMaterials(b).map(m=>m.elset+' · '+m.young_mpa+' MPa · ν '+m.poisson+
    (b.analysis==='frequency'?' · '+m.density_kg_m3+' kg/m³':''))
  return [row.name+' · '+b.unit,...values,'固定 '+b.fixed,b.analysis==='frequency'?b.modes+' 阶':
    '加载 '+b.load+' · 合力 ['+b.force_n.join(', ')+'] N'+(b.stress?' · 输出应力':'')].join('　')
}

export function modelBatches(view,monitor,refresh,describe){
  if(!view.session.hasModelBatches)return {launch:()=>''}
  const {esc:E}=view
  const custom=()=>view.db().systems.some(xs=>xs[0]===view.sys()&&xs[6]==='user')&&!view.s.systemKey&&!view.s.recoveredFrom
  const editable=()=>custom()&&view.active()?.k==='flow'&&!view.active().vtLook&&!view.active().readOnly&&!view.active().historic
  function show(){
    const {session,s}=view,{workspace,projectId}=session,system_id=view.sys()
    if(!projectId||!custom())return view.toast('请先保存并打开自建系统。')
    const pending=pendingBatches(session,system_id),host=hostGuard(view)
    view.modal('批量实算 · 外部网格',
      '<div data-model-batches style="overflow-wrap:anywhere"></div><p role="alert" class="ve-red"></p>',body=>{
        const panel=body.querySelector('[data-model-batches]'),error=body.querySelector('[role=alert]')
        const el=name=>panel.querySelector('[data-batch-'+name+']')
        const active=()=>panel.isConnected&&view.session===session&&session.workspace===workspace&&
          session.projectId===projectId&&view.s===s&&view.sys()===system_id&&custom()
        function guard(write=false){
          if(!active())throw Error('原工程或系统已关闭。')
          if(write&&!editable())throw Error('请回到当前可编辑 Flow 核对工况。')
        }
        async function post(op,payload){
          guard(['plan','submit','cancel'].includes(op))
          if((op==='plan'||op==='submit')&&s.enabled?.CalculiX===false)throw Error('当前工程已停用 CalculiX。')
          const response=await fetch('/api/personal/model-batches/'+op,{method:'POST',cache:'no-store',
            headers:{'Content-Type':'application/json','X-VE-Workspace':workspace,'X-VE-Project-Id':projectId},
            body:JSON.stringify(payload)})
          guard()
          if(response.headers.get('X-VE-Workspace')!==workspace)invalid()
          const data=await response.json()
          if(!response.ok){
            const err=Error(typeof data.detail==='string'?data.detail:'本机服务未能核对批次。')
            err.status=response.status
            throw err
          }
          return data
        }
        let busy=false
        function bind(action,fn){
          panel.querySelectorAll('[data-batch-'+action+']').forEach((btn,i)=>{
            btn.onclick=async()=>{
              if(busy||!btn.isConnected||btn.disabled)return
              busy=true
              btn.disabled=true
              error.textContent=''
              try{guard();await fn(i,btn)}
              catch(e){if(active())error.textContent=e.message}
              finally{busy=false;btn.disabled=false}
            }
          })
        }
        function back(){
          panel.insertAdjacentHTML('beforeend','<div class="ve-act"><button class="btn" data-batch-back>返回批次列表</button></div>')
          bind('back',home)
        }
        async function home(){
          const rows=batchChoices(view),waiting=pending.read()
          const recovery=waiting.map(item=>'<p><button class="btn" data-batch-pending>回查待核实批次 · '+E(item.batch_id)+'</button></p>').join('')
          panel.innerHTML=recovery+(s.enabled?.CalculiX===false?'<p>当前工程已停用 CalculiX，可回查原批次。</p>':editable()&&rows.length?
            '<p>选择已手动绑定并冻结的工况，最多 8 项。</p>'+
            rows.map((r,i)=>'<p><label><input type="checkbox" data-batch-target value="'+i+'"> '+E(r.label)+'</label></p>').join('')+
            '<div class="ve-act"><button class="btn primary" data-batch-preview>预览批次</button></div>':
            '<p class="ve-note">请在自建系统绑定并冻结静力或模态外部网格，再回到 Flow 预览。</p>')+
            '<hr><b>本系统最近 20 个批次</b><div data-batch-list>正在核对…</div>'
          const list=el('list')
          bind('pending',i=>read(waiting[i],null,true))
          bind('preview',()=>preview([...panel.querySelectorAll('[data-batch-target]:checked')].map(input=>rows[Number(input.value)])))
          const result=await post('history',{system_id})
          if(!list.isConnected)return
          list.innerHTML=result.batches.map(r=>'<p><button class="btn" data-batch-history>'+E(r.submitted_at)+' · '+
            E(r.batch_id)+' · '+r.members.length+' 项</button></p>').join('')||'<p class="ve-sub">尚无登记。</p>'
          bind('history',i=>read(result.batches[i]))
        }
        async function preview(chosen,retry_of=null){
          guard(true)
          if(!chosen.length||chosen.length>8)throw Error('请选择 1 至 8 项已冻结工况。')
          checkCurrent(view,chosen)
          if(!await session.flush())throw Error('无法保存原工程，未派发。')
          guard(true)
          const selection={batch_id:crypto.randomUUID(),system_id,targets:chosen.map(r=>targetOf(r.scope)),retry_of}
          const plan=await post('plan',{...selection,revision:session.revision})
          await verifyBatch(plan,selection,projectId)
          guard(true)
          checkCurrent(view,chosen)
          const groups=[...new Set(plan.members.map(m=>m.mesh_key))]
          panel.innerHTML='<p>CalculiX 2.24 · '+groups.length+' 份网格准备 · '+chosen.length+' 次独立求解</p>'+
            '<p class="ve-sub">每项调度估算 1 线程、2048 MiB 内存、128 MiB 磁盘。原件、单位和设计一致时共用几何检查。</p>'+
            plan.members.map((m,i)=>{
              const row=chosen[i]
              if(!same(m.scope,row.scope)||!same(m.model,row.binding.model))invalid()
              return '<p><b>准备 '+(groups.indexOf(m.mesh_key)+1)+' · '+E(row.label)+'</b></p><p>'+E(details(row))+'</p>'+
                '<details><summary>原件、输入与请求号</summary><p>原件 '+E(m.scope.source_sha256)+'</p><p>输入 '+
                E(m.scope.input_sha256)+'</p><p>求解文件 '+E(m.scope.normalized_sha256)+'</p><p>'+E(m.request_id)+'</p></details>'
            }).join('')+'<p class="ve-sub">计划 SHA-256　'+E(plan.plan_sha256)+'</p>'+
            '<div class="ve-act"><button class="btn primary" data-batch-confirm>'+
            (retry_of?'确认仅重试此项':'确认并提交本机实算')+'</button></div>'
          back()
          bind('confirm',async()=>{
            guard(true)
            checkCurrent(view,chosen)
            const records=plan.members.map((m,i)=>{
              const row=chosen[i],entries=row.node.externalSubmissions||[]
              if(entries.some(e=>e.request_id===m.request_id))invalid()
              const record={scope:structuredClone(m.scope),request_id:m.request_id}
              if(!entries.some(e=>e.archive&&e.scope?.model_id===m.scope.model_id))
                record.archive={source:{blob_sha256:m.scope.source_sha256},name:row.name,binding:structuredClone(row.binding)}
              return record
            })
            records.forEach((r,i)=>(chosen[i].node.externalSubmissions??=[]).push(r))
            if(!await session.flush()){
              for(const [i,record] of records.entries()){
                const entries=chosen[i].node.externalSubmissions
                const index=entries?.indexOf(record)
                if(index>=0)entries.splice(index,1)
              }
              throw Error('无法保存批次确认，未派发。')
            }
            guard(true)
            checkCurrent(view,chosen)
            const command={...selection,confirmed:true,plan_sha256:plan.plan_sha256,revision:session.revision}
            await send(command,{records,chosen})
          })
        }
        async function send(command,origin){
          guard(true)
          pending.save(command)
          host.submitting(true)
          panel.innerHTML='<p>正在登记批次…</p>'
          try{
            const result=await post('submit',command)
            await receive(result,command,origin)
          }catch(e){
            guard()
            panel.innerHTML='<p>未核实整批回执，请先查询原批次。</p><p>'+E(command.batch_id)+'</p>'+
              '<button class="btn" data-batch-read>回查原批次</button>'
            bind('read',()=>read(command,origin))
            back()
            throw e
          }finally{
            host.submitting(false)
            void refresh()
          }
        }
        async function recover(ref){
          guard(true)
          const rows=batchChoices(view)
          const chosen=ref.targets.map(t=>rows.find(r=>same(targetOf(r.scope),t)))
          const records=[]
          for(const row of chosen){
            if(!row)invalid()
            const matches=(row.node.externalSubmissions||[]).filter(r=>same(row.scope,r.scope)&&
              r.request_id?.split('.')[1]===ref.batch_id)
            if(matches.length!==1||matches[0].job_id||matches[0].ticket_id)invalid()
            await verifyRequest(matches[0])
            records.push(matches[0])
          }
          guard(true)
          checkCurrent(view,chosen)
          return {records,chosen}
        }
        async function read(ref,origin=null,reconnect=false){
          const {batch_id}=ref
          let result
          try{result=await post('read',{system_id,batch_id})}
          catch(e){
            if(e.status===404&&(origin||reconnect)&&editable()){
              if(session.revision!==ref.revision){
                pending.clear(batch_id)
                throw Error('工程已更新，原批次尚未登记。请重新预览并确认。')
              }
              origin=await recover(ref)
              panel.innerHTML='<p>原批次尚未登记。请复核以下输入，重送将使用原请求号。</p>'+
                origin.chosen.map(r=>'<p><b>'+E(r.label)+'</b></p><p>'+E(details(r))+'</p>').join('')+
                '<p>计划 SHA-256　'+E(ref.plan_sha256)+'</p>'+
                '<button class="btn primary" data-batch-resend>确认并重送原批次</button>'
              bind('resend',async()=>{
                guard(true)
                checkCurrent(view,origin.chosen)
                if(!await session.flush()||session.revision!==ref.revision)throw Error('工程已更新，请重新预览。')
                return send({...ref,confirmed:true},origin)
              })
              back()
              return
            }
            throw e
          }
          if(reconnect&&editable()&&session.revision===ref.revision&&s.enabled?.CalculiX!==false)
            origin=await recover(ref)
          await receive(result,ref,origin)
        }
        async function receive(result,ref,origin){
          await verifyBatch(result,ref,projectId,true)
          guard()
          if(origin){
            guard(true)
            const {records,chosen}=origin
            records.forEach((r,i)=>{
              if(!s.nodes.includes(chosen[i].node)||!chosen[i].node.externalSubmissions?.includes(r)||
                 !same(r.scope,result.members[i].scope))invalid()
              checkReceipt(r,result.jobs[i])
            })
            records.forEach((r,i)=>{
              const {job_id,ticket_id,run_id}=result.jobs[i]
              Object.assign(r,{job_id,ticket_id},run_id?{run_id}:{})
            })
            if(!await session.flush())throw Error('已登记，回执未写回工程，请回查原票据。')
            guard()
          }
          pending.clear(result.batch_id)
          void refresh()
          panel.innerHTML='<p>'+E(result.batch_id)+'</p><button class="btn" data-batch-refresh>刷新批次</button>'+
            result.jobs.map((job,i)=>'<div data-batch-ticket><p><b>'+E(result.members[i].name)+'</b> · '+
              E(describe({...job,summary:true}))+'</p><p class="ve-sub">'+E(job.ticket_id)+'</p>'+
              '<button class="btn" data-batch-monitor>作业监控</button> '+
              (job.status==='queued'&&view.session.hasJobCancel&&editable()?'<button class="btn" data-batch-cancel="'+i+'">撤销此项排队</button>':'')+
              (job.status==='failed'&&editable()?'<button class="btn" data-batch-retry="'+i+'">仅重试此项</button>':'')+
              (job.status==='incomplete'?'<p>请在作业监控中核对原件并重提取。</p>':'')+'</div>').join('')
          const queued=result.jobs.filter(j=>j.status==='queued'&&!j.run_id)
          if(queued.length&&session.hasJobCancel&&editable()){
            panel.insertAdjacentHTML('beforeend','<p><button class="btn" data-batch-impact>撤销本批排队…</button></p>')
            bind('impact',()=>{
              panel.innerHTML='<b>撤销排队的影响</b>'+result.jobs.map((job,i)=>'<p>'+
                (queued.includes(job)?'撤销排队 · ':job.status==='running'?'继续执行 · ':'保留记录 · ')+
                E(result.members[i].name)+' · '+E(job.ticket_id)+'</p>').join('')+
                '<p>撤销项不产生新结果。保留共用网格检查、旧运行和其他批次，已启动的作业须逐项停止。</p>'+
                '<button class="btn" data-batch-return>返回</button> '+
                '<button class="btn primary" data-batch-withdraw>确认撤销 '+queued.length+' 项排队</button>'
              bind('return',()=>read(result))
              bind('withdraw',async()=>{
                guard(true)
                const {batch_id,plan_sha256}=result
                if(!await session.flush())throw Error('工程尚未保存，未撤销。')
                const canceled=await post('cancel',{system_id,batch_id,plan_sha256,revision:session.revision,
                  ticket_ids:queued.map(j=>j.ticket_id),confirmed:true})
                await receive(canceled,result)
              })
            })
          }
          bind('refresh',()=>read(result))
          bind('monitor',i=>monitor({...result.jobs[i],summary:true}))
          bind('cancel',async(_,btn)=>{
            const job=result.jobs[Number(btn.dataset.batchCancel)]
            await refresh()
            guard(true)
            view.actions.ccxCancel(job.job_id,()=>session===view.session&&session.projectId===projectId&&workspace===session.workspace&&s===view.s&&system_id===view.sys()&&editable())
          })
          bind('retry',(_,btn)=>{
            const m=result.members[Number(btn.dataset.batchRetry)]
            const row=batchChoices(view).find(r=>same(r.scope,m.scope))
            if(!row)invalid()
            return preview([row],result.batch_id)
          })
          back()
        }
        home().catch(e=>{if(active())error.textContent=e.message})
      },620)
  }
  view.actions.modelBatches=show
  return {launch:()=>custom()?view.button('modelBatches','批量实算','layers'):''}
}
