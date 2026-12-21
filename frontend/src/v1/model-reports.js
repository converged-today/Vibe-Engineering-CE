// 仅从用户确认的独立 INP 作业读取报告项。预览不提交，结果留在原票据。
import {same} from './mechanics-state.js'

const names={displacement:'最大位移',reaction:'支承反力合计',frequencies:'模态频率'}
const choices=analysis=>analysis==='static'?['displacement','reaction']:['frequencies']
const digest=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value)
const mismatch=()=>Error('报告计划、输入或运行身份不一致，请刷新核对原票据。')

function checkPlan(model,targets,plan) {
  if (!plan||!digest(plan.plan_sha256)||!Array.isArray(targets)||!targets.length||
      !same(targets,plan.targets)||new Set(targets).size!==targets.length||
      !targets.every(key=>choices(model.analysis).includes(key))||
      ['input_sha256','normalized_sha256','model_id'].some(key=>model[key]!==plan[key])) throw mismatch()
}

// 确认后锁定选项。网络重送沿用原计划和请求号，不能退回普通提交。
export function prepareReport(body,model,request,previous,saved) {
  const go=body.querySelector('#ccx-confirm')
  const box=document.createElement('div')
  go.closest('.ve-act').before(box)
  box.innerHTML='<div class="ve-row">报告项（可选）'+choices(model.analysis).map(key=>
    '<label><input type="checkbox" data-target="'+key+'"> '+names[key]+'</label>').join('')+
    '</div><p class="ve-sub" data-plan></p>'
  const inputs=[...box.querySelectorAll('[data-target]')]
  const info=box.querySelector('[data-plan]')
  const selected=()=>inputs.filter(x=>x.checked).map(x=>x.dataset.target)
  let plan=saved,sequence=0
  const preview=()=>{info.textContent='一次求解 → '+selected().map(key=>names[key]).join('、')+'。可单独撤销报告项，结果未采信。'}
  async function change() {
    const seq=++sequence,targets=selected()
    plan=null
    info.textContent=''
    go.disabled=!!targets.length
    if (!targets.length)return
    info.textContent='正在核对报告计划…'
    const {model_id,input_sha256,normalized_sha256}=model
    try {
      const data=await request('/models/'+encodeURIComponent(model_id)+'/report-plan',{input_sha256,normalized_sha256,targets})
      if (seq!==sequence||!box.isConnected)return
      checkPlan(model,targets,data)
      plan=data
      preview()
      go.disabled=false
    } catch (error) {
      if (seq===sequence)info.textContent=error.message
    }
  }
  for (const input of inputs) {
    input.disabled=!!previous
    input.checked=!!saved?.targets?.includes(input.dataset.target)
    input.onchange=change
  }
  if (saved)preview()
  return ()=>{
    const targets=selected()
    if (targets.length||plan)checkPlan(model,targets,plan)
    inputs.forEach(x=>{x.disabled=true})
    return plan
  }
}

export function checkReport(job,data) {
  checkPlan(job,job.report_targets,{...job,targets:job.report_targets,plan_sha256:job.report_plan_sha256})
  if (data?.plan_sha256!==job.report_plan_sha256||
      ['job_id','ticket_id','request_id','model_id','input_sha256','normalized_sha256','run_id','extraction_id']
        .some(k=>data[k]!==job[k])||!Array.isArray(data.items)||!same(data.items.map(i=>i.target),job.report_targets)||
      !Array.isArray(job.canceled_targets)||!job.canceled_targets.every(k=>job.report_targets.includes(k))) throw mismatch()
  for(const item of data.items) {
    const expected=job.canceled_targets.includes(item.target)?'canceled':
      ['queued','running'].includes(job.status)?'waiting':job.status==='completed'?'ready':'missing'
    if (item.status!==expected)throw mismatch()
    if (expected!=='ready') {
      if (item.value!==null)throw mismatch()
      continue
    }
    const v=item.value
    if (!/^run-[a-f0-9]{32}$/.test(job.run_id)||!/^extract-[a-f0-9]{32}$/.test(job.extraction_id)||
        (item.target==='displacement'? !Number.isFinite(v)||v<0||v!==job.max_displacement:
          !Array.isArray(v)||!v.length||!v.every(Number.isFinite)||
          (item.target==='reaction'?v.length!==3||!same(v,job.reaction_force):
            v.length!==job.modes||!v.every(n=>n>=0)||!same(v,job.frequencies_hz))))throw mismatch()
  }
}

function reading({target,status,value}) {
  if(status==='waiting')return '等候本次求解'
  if(status==='canceled')return '已撤销'
  if(status==='missing')return '缺少可核验的原始结果'
  if(target==='displacement')return value+' · 输入长度单位'
  if(target==='reaction')return value.join(' / ')+' · X / Y / Z · 输入力单位'
  return value.map((v,i)=>'第 '+(i+1)+' 阶 '+v+' Hz').join('、')
}

export function showReport(view,expected,readTicket,request,refresh) {
  const {esc}=view
  view.modal('本机报告项','正在核对本次作业…',async body=>{
    const path='/model-jobs/'+encodeURIComponent(expected.job_id)
    try {
      const job=await readTicket(expected)
      const report=await request(path+'/report')
      if (!body.isConnected)return
      checkReport(job,report)
      const remaining=report.items.filter(i=>i.status==='waiting').map(i=>i.target)
      const canCancel=job.status==='queued'||(job.status==='running'&&remaining.length>1)
      body.innerHTML='<b>'+esc(job.name)+'</b><p class="ve-sub">本次求解 → 报告项 · 未采信</p>'+
        '<pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc([
          '票据　'+job.ticket_id,'运行　'+(job.run_id||'尚未启动'),'输入　'+job.input_sha256,
          '提取　'+(job.extraction_id||'无记录')].join('\n'))+'</pre>'+
        report.items.map(item=>'<div class="ve-job" data-report-item="'+item.target+'"><b>'+names[item.target]+
          '</b><span class="ve-fill"></span><span>'+esc(reading(item))+'</span>'+
          (canCancel&&item.status==='waiting'?'<button class="btn" data-detach="'+item.target+'">撤销此项</button>':'')+'</div>').join('')+
        '<div data-impact></div><p class="ve-red" role="alert"></p>'+
        '<div class="ve-act"><button class="btn" data-refresh>刷新</button></div>'
      const redraw=()=>showReport(view,job,readTicket,request,refresh)
      body.querySelector('[data-refresh]').onclick=redraw
      const impact=body.querySelector('[data-impact]')
      for(const button of body.querySelectorAll('[data-detach]'))button.onclick=()=>{
        const target=button.dataset.detach
        const keep=remaining.filter(k=>k!==target)
        impact.innerHTML='<p class="ve-note">撤销「'+names[target]+'」。'+(keep.length?
          '保留「'+keep.map(k=>names[k]).join('、')+'」，共享求解继续。':'这是最后一项，将同时撤销尚未领取的求解。')+
          '</p><div class="ve-act"><button class="btn" data-back>返回</button><button class="primary" data-confirm>确认撤销</button></div>'
        impact.querySelector('[data-back]').onclick=()=>impact.replaceChildren()
        impact.querySelector('[data-confirm]').onclick=async()=>{
          if(!body.isConnected)return
          body.querySelectorAll('button').forEach(b=>{b.disabled=true})
          const {ticket_id,request_id,input_sha256,normalized_sha256,model_id}=job
          try {
            const result=await request(path+'/cancel-target',{ticket_id,request_id,input_sha256,normalized_sha256,
              model_id,plan_sha256:report.plan_sha256,target,remaining})
            if (['job_id','ticket_id','request_id','model_id','input_sha256','normalized_sha256','report_plan_sha256']
              .some(k=>job[k]!==result[k])||!result.canceled_targets?.includes(target))throw mismatch()
            if (body.isConnected)redraw()
          }catch(error){
            if (body.isConnected) {
              body.querySelector('[role=alert]').textContent=error.message
              body.querySelector('[data-refresh]').disabled=false
            }
          }finally{void refresh()}
        }
      }
    }catch(error){if(body.isConnected)body.textContent=error.message}
  },560)
}
