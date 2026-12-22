// 登记序号独立于保存点。只读续传不改动工程内容，不申领任务。
const url='/api/personal/project-events',limit=30
const labels={
  'session.saved':'工程保存','project.synced':'登记执行记录',
  'job.submitted':'提交作业','job.started':'启动运行','job.stop_requested':'请求停止',
  'job.completed':'执行完成','job.failed':'执行失败','job.incomplete':'输出不完整','job.canceled':'已取消',
  'result.completed':'提取完成','result.incomplete':'提取失败','result.interrupted':'提取中断',
  'mesh.queued':'网格排队','mesh.started':'启动准备','mesh.prepared':'网格准备完成',
  'mesh.failed':'网格准备失败','mesh.canceled':'撤销准备','mesh.target_canceled':'撤销使用'
}
const natural=n=>Number.isSafeInteger(n)&&n>=0
const hash=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x)
function check(ok){
  if(!ok)throw Error('工程、事件或游标不一致，请重新读取。')
}

export function activityClient(view,visible=()=>true){
  const {session}=view,{workspace,projectId}=session
  const headers={'X-VE-Workspace':workspace,'X-VE-Project-Id':projectId}
  const key='ve.project-events.'+workspace+'.'+projectId
  const active=()=>visible()&&session===view.session&&session.workspace===workspace&&session.projectId===projectId
  let generation=0,pending
  async function request(path,init={}){
    check(active()&&workspace&&projectId&&session.hasProjectActivity)
    const n=++generation
    const response=await fetch(url+path,{headers,cache:'no-store',signal:AbortSignal.timeout(20000),...init})
    const data=await response.json()
    check(active()&&generation===n&&response.headers.get('X-VE-Workspace')===workspace)
    if(!response.ok){
      if(response.status===409)throw Error('工程版本、请求或游标已变化，请保留本地编辑后重新核对。')
      throw Error('本机记录暂时无法核验。请检查票据和工程保存点。')
    }
    check(data?.project_id===projectId)
    return data
  }
  function saved(){
    try{
      const point=JSON.parse(sessionStorage.getItem(key))
      if(natural(point?.after)&&hash(point.anchor))return point
    }catch{}
    return {}
  }
  async function read({after,anchor}={}){
    const q=new URLSearchParams({limit})
    if(after!=null)q.set('after',after)
    if(anchor)q.set('anchor',anchor)
    const page=await request('?'+q)
    check(natural(page.head)&&natural(page.revision)&&natural(page.session_cursor)&&page.session_cursor<=page.head&&
      page.after===(after??Math.max(0,page.head-limit))&&page.after<=page.head&&
      page.cursor===Math.min(page.head,page.after+limit)&&page.has_more===(page.cursor<page.head)&&
      Array.isArray(page.events)&&page.events.length===page.cursor-page.after&&
      page.anchor===(page.events.at(-1)?.id??anchor??null))
    const seen=new Set()
    page.events.forEach((e,i)=>{
      check(e?.seq===page.after+i+1&&hash(e.id)&&!seen.has(e.id)&&e.id!==anchor&&Object.hasOwn(labels,e.kind)&&
        natural(e.checkpoint)&&e.checkpoint>0&&e.checkpoint<=page.revision&&Number.isFinite(Date.parse(e.at)))
      if(e.kind==='session.saved')check(Array.isArray(e.systems)&&e.systems.every(x=>typeof x==='string'))
      else if(e.kind==='project.synced')check(natural(e.added))
      else check(e.ticket_id&&e.job_id&&e.request_id&&e.catalog&&e.system_id&&e.node_id&&
        (!e.kind.startsWith('result.')||e.run_id&&e.extraction_id))
      seen.add(e.id)
    })
    return page
  }
  function remember(page){
    check(active()&&page.project_id===projectId)
    try{sessionStorage.setItem(key,JSON.stringify({after:page.cursor,anchor:page.anchor}))}catch{}
  }
  async function sync(){
    pending??={id:crypto.randomUUID(),revision:session.revision}
    const {id,revision}=pending
    const post={method:'POST',headers:{...headers,'Idempotency-Key':id,'Content-Type':'application/json'},
      body:JSON.stringify({command:'project.events.sync',expected_revision:revision})}
    let result=await request('/validate',post)
    const matches=()=>result.request_id===id&&result.checkpoint===revision
    check(matches())
    if(result.kind!=='project.synced'){
      check(natural(result.evidence_count)&&session.revision===revision&&active())
      result=await request('/sync',post)
    }
    check(matches()&&result.kind==='project.synced'&&natural(result.seq)&&hash(result.id)&&natural(result.added))
    pending=null
    return result
  }
  return {active,saved,read,remember,sync}
}

export function projectActivity(view){
  const E=view.esc
  view.modal('工程事件',
    '<div class="ve-note">按登记序号查看，显示原始发生时间。登记执行记录只收录本机已核验来源的票据和提取尝试，不启动任务。网格准备和提取完成均需另行复核。</div>'+
    '<div class="ve-act"><button class="btn" data-sync>登记执行记录</button><button class="btn" data-latest>重新读取</button></div>'+
    '<p role="status" class="ve-sub"></p><div data-activity></div>'+
    '<div class="ve-act"><button class="btn" data-earlier>更早</button><button class="btn" data-later>更新</button></div>',body=>{
      const button=name=>body.querySelector('[data-'+name+']')
      const list=button('activity'),status=body.querySelector('[role=status]')
      const client=activityClient(view,()=>body.isConnected&&body.closest('dialog')?.open!==false)
      let page,busy=false,timer
      function display(){
        list.innerHTML=page.events.slice().reverse().map(e=>{
          const info=e.kind==='session.saved'?e.systems.join('、'):e.kind==='project.synced'?'新增 '+e.added+' 条':
            [e.catalog,e.system_id,e.node_id,e.case_id,e.target,e.ticket_id,e.run_id,e.extraction_id].filter(Boolean).join(' · ')
          const name=e.kind==='job.canceled'&&!e.run_id?'已撤销排队':labels[e.kind]
          return '<section class="ve-box" data-event="'+e.kind+'"><b>#'+e.seq+' · '+E(name)+'</b>　<small>'+
            E(e.at)+'</small><div class="ve-sub" style="overflow-wrap:anywhere">保存点 '+e.checkpoint+'　'+E(info)+'</div></section>'
        }).join('')
      }
      async function load(point={},action='read'){
        if(busy||!client.active())return
        busy=true
        clearTimeout(timer)
        for(const el of body.querySelectorAll('button'))el.disabled=true
        try{
          if(action==='sync'){
            status.textContent='正在核对已登记票据…'
            await client.sync()
            button('sync').textContent='登记执行记录'
          }
          let next=await client.read(point)
          if(!client.active())return
          if(!next.events.length&&!page&&point.after)next=await client.read()
          if(!client.active())return
          if(next.events.length||action!=='poll'||!page){
            page=next
            display()
            if(action!=='history')client.remember(page)
          }
          status.textContent=page.head?'工程序号 '+(page.after+1)+' – '+page.cursor+' / '+page.head+
            (page.has_more?' · 还有更新':' · 已连接，只读续传'):'暂无记录'
        }catch(e){
          if(action==='sync')button('sync').textContent='核对并重试登记'
          status.textContent=e.message+(action==='poll'?' · 将自动重连':'')
        }finally{
          busy=false
          if(client.active()){
            button('sync').disabled=button('latest').disabled=false
            button('earlier').disabled=!page?.after
            button('later').disabled=!page?.has_more
            if(page&&!page.has_more)timer=setTimeout(()=>{
              if(client.active())void load({after:page.cursor,anchor:page.anchor},'poll')
            },6000)
          }
        }
      }
      button('sync').onclick=()=>load({},'sync')
      button('latest').onclick=()=>load()
      button('earlier').onclick=()=>load({after:Math.max(0,page.after-limit)},'history')
      button('later').onclick=()=>load({after:page.cursor,anchor:page.anchor})
      void load(client.saved())
    },740)
}
