// AC-011。画布按节点摆放，组内模拟按分析、工况和方案执行。无工程求解入口。
import {same} from './mechanics-state.js'
import {checkReceipt,trialRequest,trialScope} from './analysis-trials.js'

export function availableTrials(view,ids){
  return [...new Set(ids)].flatMap(id=>{
    const node=view.node(id)
    if(!node||!view.canSimulate?.(node))return []
    return view.flowCases(node).filter(c=>!c.historic&&!c.readOnly&&c.trialValues).map(c=>({
      id,caseId:c.id,strategyId:c.strategyId||node.strategyId||id,
      label:node.name+' · '+c.name,params:c.trialValues
    }))
  })
}

export function trialPlan(view,group){
  const choices=availableTrials(view,group.ids)
  const seen=new Set()
  if(!group.trials||group.members?.length<2||!same([...new Set(group.members.map(m=>m.id))].sort(),[...group.ids].sort()))
    throw Error('工况组已变化，请重新打组。')
  return group.members.map(member=>{
    const selected=choices.find(c=>c.id===member.id&&c.caseId===member.caseId&&c.strategyId===member.strategyId)
    if(!selected||seen.has(selected))throw Error('工况或方案已变化，请核对分组。')
    seen.add(selected)
    const node=view.node(member.id)
    const scope=trialScope(view,node,member.caseId)
    return {scope,params:structuredClone(selected.params),label:selected.label}
  })
}

export function runTrials(view,group,mode){
  const {session,s,esc:E}=view,tab=view.active()
  const initial=trialPlan(view,group)
  view.modal('模拟工况组 · '+group.name,'<section data-trial-group><p>正在核对已保存的工况…</p></section>',async body=>{
    const box=body.querySelector('[data-trial-group]')
    const rows=structuredClone(initial)
    const check=()=>{
      if(!box.isConnected||s!==view.s||session!==view.session||view.active()!==tab||
        !s.graph.groups.includes(group)||!same(initial,trialPlan(view,group)))throw Error('分组或工程已变化，请重新预览。')
    }
    const request=(row,op,data)=>trialRequest(session,row.scope,op,{group_id:group.id,...data},check)
    const summary=mode==='summary'
    let frozen=false,busy=false,stop=false
    function render(message=''){
      const pending=rows.filter(r=>!r.done)
      box.innerHTML='<p>仅处理所列 '+rows.length+' 个工况 · SI 单位 · 本机合成验证，不派发工程求解，不参与采信。</p>'+
        rows.map(r=>'<article><b>'+E(r.label)+'</b><p>'+E(r.status)+'</p>'+
          '<details><summary>核对参数与输入摘要</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+E(JSON.stringify(r.params,null,2))+
          '</pre><p>'+E(r.digest)+'</p></details></article>').join('')+
        '<p role="alert">'+E(message)+'</p><div class="ve-act">'+
        (!summary&&pending.length?'<button data-execute class="primary">'+
         (frozen?(rows.some(r=>r.request)?'继续未完成的模拟':'确认模拟'):'冻结输入')+' · '+pending.length+' 项</button>':'')+
        '<button data-finish>关闭</button></div>'
      box.querySelector('[data-finish]').onclick=view.close
      const next=box.querySelector('[data-execute]')
      if(!next)return
      next.onclick=async()=>{
        if(busy)return
        busy=true
        stop=false
        next.disabled=true
        const cancel=box.querySelector('[data-finish]')
        cancel.textContent='停止后续项'
        cancel.onclick=()=>{stop=true;cancel.disabled=true}
        try{
          check()
          if(!await session.flush())throw Error('工程保存失败。')
          check()
          for(const row of pending){
            if(stop)break
            check()
            if(!frozen){
              if(row.freeze)continue
              const result=await request(row,'freeze',{params:row.params,input_sha256:row.digest})
              if(result.input_sha256!==row.digest||!result.freeze_id||!same(result.params.values,row.params))
                throw Error('冻结输入与预览不符。')
              row.freeze=result.freeze_id
              row.status='已冻结 · '+row.freeze
            }else{
              row.request??=crypto.randomUUID()
              const ticket=await request(row,'submit',{confirmed:true,freeze_id:row.freeze,input_sha256:row.digest,request_id:row.request})
              checkReceipt(ticket)
              if(ticket.request_id!==row.request||ticket.input_sha256!==row.digest||ticket.freeze_id!==row.freeze)
                throw Error('原请求与模拟回执不匹配。')
              row.done=true
              row.status='已模拟 · '+ticket.run_id
            }
          }
          frozen=pending.every(r=>r.freeze)
          render(stop?'已停止后续项，已提交的记录保留。':'')
        }catch(e){if(box.isConnected)render(e.message)}
        finally{busy=false}
      }
    }
    try{
      if(!await session.flush())throw Error('请先保存工程。')
      check()
      for(const row of rows){
        const result=await request(row,'preflight',{params:row.params})
        if(!same(result.params.values,row.params))throw Error('工况与保存参数不符。')
        row.digest=result.input_sha256
        row.status='预检查通过'
        if(mode==='all')continue
        const {tickets}=await request(row,'history',{})
        const prior=tickets.find(t=>t.input_sha256===row.digest&&same(t.scope,row.scope))
        if(!prior){row.status='当前输入无完成记录';continue}
        checkReceipt(prior)
        const {scope,...proof}=prior
        const rec=await request(row,'extract',proof)
        if(rec.prior||!same(rec.scope,scope)||Object.keys(proof).some(k=>proof[k]!==rec[k]))
          throw Error('工况与原运行不符。')
        row.done=true
        row.status=rec.run_id+' · '+(rec.comparison.passed?'读数在算例容差内':'读数存在偏差')
      }
      render()
    }catch(e){if(box.isConnected)box.textContent=e.message}
  },680)
}
