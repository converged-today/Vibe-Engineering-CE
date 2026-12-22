// 第 05 章 §7。演练没有实算票据入口，不接收用户模型、路径或命令。
const id=v=>typeof v==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(v)
const digest=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v)
const bad=()=>{throw Error('演练来源或检查点无法核实，请刷新原工程。')}
const matches=(a,b)=>a&&Object.keys(a).length===Object.keys(b).length&&Object.keys(b).every(k=>a[k]===b[k])
const sample={mass_kg:1,stiffness_n_m:100,x0_m:0.01,v0_m_s:0,dt_s:0.001,steps:500}
const inputHash='6d7e38aa36f1131dcceb2231f4f6731a723ad4051b68b00b5efa7100beba6fc3'

export function restartLimit(job){
  if(job.status==='unknown')return '工程快照和未核实的输出片段不能用于续算。'
  if(['interrupted','failed','incomplete'].includes(job.status))
    return '本机 CalculiX 适配器没有已核验的续算检查点。若须重算，请核对原输入并重新确认，从头生成新作业。'
  return ''
}

function verifyState(point,step){
  // 对照固定输入的离散解，拒绝伪造的结果和错位的步号。
  const phase=2*step*Math.asin(.005)
  if(point?.step!==step||!Number.isFinite(point.x_m)||!Number.isFinite(point.v_m_s)||
      Math.abs(point.x_m-.01*Math.cos(phase))>1e-14||
      Math.abs(point.v_m_s+.1*Math.sqrt(1-.005**2)*Math.sin(phase))>1e-14)bad()
}

function source(original,point){
  return {attempt_id:original.attempt_id,input_sha256:original.input_sha256,
    step:point.step,checkpoint_sha256:point.checkpoint_sha256}
}

export function verifyDrill(data,project,command){
  if(!data||data.project_id!==project||data.adapter!=='drill.verlet/1'||!matches(data.input,sample)||
      !Array.isArray(data.items)||data.items.length>20||command&&data.items.length!==1)bad()
  const known=new Set(),requests=new Set()
  for(const {original,continuations} of data.items){
    if(original?.status!=='interrupted'||original.checkpoints?.length!==2||
        !Array.isArray(continuations)||continuations.length>2)bad()
    const used=new Set()
    for(const [i,p] of original.checkpoints.entries()){
      verifyState(p,[100,250][i])
      if(!digest(p.checkpoint_sha256)||known.has(p.checkpoint_sha256))bad()
      known.add(p.checkpoint_sha256)
    }
    for(const a of [original,...continuations]){
      if(a?.project_id!==project||a.adapter!==data.adapter||a.input_sha256!==inputHash||!digest(a.runtime_sha256)||
          a.runtime_sha256!==original.runtime_sha256||
          !id(a.attempt_id)||known.has(a.attempt_id)||!Number.isFinite(Date.parse(a.created_at))||
          !id(a.command?.request_id)||requests.has(a.command.request_id))bad()
      known.add(a.attempt_id)
      requests.add(a.command.request_id)
      const expected={request_id:a.command.request_id,confirmed:true}
      if(a!==original){
        const point=original.checkpoints.find(p=>p.step===a.command.step)
        if(!point||used.has(point.step)||a.status!=='completed')bad()
        used.add(point.step)
        Object.assign(expected,source(original,point))
        verifyState(a.result,500)
      }
      if(!matches(a.command,expected)||command?.request_id===expected.request_id&&!matches(command,expected))bad()
    }
  }
  if(command&&!requests.has(command.request_id))bad()
  return data.items
}

export function restartDrill(view){
  const {session,esc:E}=view
  const available=()=>session===view.session&&session.hasRestartDrill&&session.workspace&&session.projectId
  const launch=()=>available()?view.button('restartDrill','断点演练','flask-conical'):''
  view.actions.restartDrill=()=>{
    if(!available())return
    const {workspace,projectId}=session,s=view.s
    view.modal('断点续算演练',
      '<p class="ve-note">独立演练 · 不调用 CalculiX，不读取真实作业或工程模型，不能采信演练结果。</p>'+
      '<p>单自由度无阻尼振子 · 1 kg · 100 N/m · 初始位移 10 mm · 初速 0 · 时间步 1 ms · 共 500 步。Verlet v1 在第 100 和 250 步保存检查点后中断。</p>'+
      '<div data-restart-drill style="overflow-wrap:anywhere"></div><p class="ve-red" role="alert"></p>',body=>{
      const panel=body.querySelector('[data-restart-drill]'),alert=body.querySelector('[role=alert]')
      const active=()=>panel.isConnected&&available()&&view.s===s&&workspace===session.workspace&&projectId===session.projectId
      const btn=(op,title,primary=false)=>'<button class="btn'+(primary?' primary':'')+'" data-drill="'+op+'">'+title+'</button>'
      let busy=false,actions={}
      function render(items){
        actions={refresh:()=>post('history'),start:()=>confirm()}
        let html='<div class="ve-act">'+btn('start','新建中断演练')+btn('refresh','刷新历史')+'</div>'
        if(!items.length)html+='<p class="ve-sub">本工程暂无演练记录。</p>'
        for(const {original:a,continuations:children} of items){
          html+='<h4>演练已中断 · '+E(new Date(a.created_at).toLocaleString())+'</h4><p class="ve-sub">原尝试 '+E(a.attempt_id)+'</p>'
          for(const p of a.checkpoints){
            const after=children.find(c=>c.command.step===p.step)
            const op=a.attempt_id+'-'+p.step
            html+='<div class="ve-job">第 '+p.step+' 步 · '+(p.x_m*1000).toPrecision(6)+' mm<span class="ve-fill"></span>'
            if(after)html+='已续算至第 500 步 · '+(after.result.x_m*1000).toPrecision(6)+' mm</div><p class="ve-sub">新尝试 '+E(after.attempt_id)+'</p>'
            else{
              html+=btn(op,'选择检查点')+'</div>'
              actions[op]=()=>confirm(a,p)
            }
          }
        }
        panel.innerHTML=html
      }
      function confirm(a,p){
        const command={request_id:crypto.randomUUID(),confirmed:true,...(p?source(a,p):{})}
        actions={back:()=>post('history'),confirm:()=>post(p?'resume':'begin',command)}
        panel.innerHTML=(p?'<h4>从第 '+p.step+' 步派生新尝试</h4><p>保留原尝试 '+E(a.attempt_id)+'</p>'+
          '<p class="ve-sub">冻结输入 '+E(a.input_sha256)+'<br>运行环境 '+E(a.runtime_sha256)+'<br>检查点 '+E(p.checkpoint_sha256)+'</p>':
          '<p>将为预置振子新建独立尝试，第 250 步后中断。</p>')+
          '<div class="ve-act">'+btn('back','返回')+btn('confirm',p?'确认续算演练':'确认开始演练',true)+'</div>'
      }
      async function post(op,command){
        const response=await fetch('/api/personal/restart-drill/'+op,{method:'POST',cache:'no-store',
          headers:{'Content-Type':'application/json','X-VE-Workspace':workspace,'X-VE-Project-Id':projectId},
          body:JSON.stringify(command||{})})
        const data=await response.json()
        if(!active())return
        if(response.headers.get('X-VE-Workspace')!==workspace)bad()
        if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'请核对演练记录。')
        render(verifyDrill(data,projectId,command))
      }
      async function run(action){
        if(!active()||busy||!action)return
        busy=true
        alert.textContent=''
        try{await action()}
        catch(err){if(active())alert.textContent=err.message}
        finally{busy=false}
      }
      panel.onclick=e=>{
        const op=e.target.closest('[data-drill]')?.dataset.drill
        if(op&&Object.hasOwn(actions,op))return run(actions[op])
      }
      render([])
      return run(actions.refresh)
    })
  }
  return {launch}
}
