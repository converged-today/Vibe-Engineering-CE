// 第 05 章。历史从本机票据重建。浏览器只保留本机偏好，不将名称和提醒写入项目。
const active=new Set(['queued','starting','running'])
const terminal=new Set(['failed','interrupted','incomplete','canceled','completed','unknown'])
const key=j=>JSON.stringify([j.job_id,j.ticket_id,j.request_id,j.input_sha256,j.model_id,j.analysis,j.submitted_at])
const transition=j=>JSON.stringify([key(j),j.run_id,j.status])

export function observeJobs(){
  const watching=new Map(),seen=new Set()
  return rows=>{
    const ended=[]
    for(const j of rows){
      const id=key(j)
      if(active.has(j.status)){
        watching.set(id,j.run_id||null)
        continue
      }
      if(!terminal.has(j.status))continue
      const before=watching.get(id)
      watching.delete(id)
      const tag=transition(j)
      if(before!==undefined&&(!before||before===j.run_id)&&!seen.has(tag))ended.push(j)
      seen.add(tag)
    }
    return ended
  }
}

export function jobInbox(view,list,describe,open){
  const {workspace}=view.session,{esc}=view
  const storage='ve.job-notifications.'+workspace
  const observe=observeJobs()
  const preferences=()=>{
    let value
    try{value=JSON.parse(localStorage.getItem(storage))}catch{}
    return {mute:value?.mute===true,private:value?.private!==false,system:value?.system===true}
  }
  const title=(item,p)=>p.private?'本机作业':item.name||'前端盖 · 八孔固定'
  const select=row=>{
    const matches=list().filter(item=>key(item)===key(row)&&transition(item)===transition(row))
    if(matches.length!==1)return view.toast('原运行暂不可核验，请重新查看本机作业。')
    open(matches[0])
  }
  function update(rows){
    const ended=observe(rows),p=preferences()
    if(!ended.length||p.mute)return
    const j=ended[0],message=ended.length===1?title(j,p)+' · '+describe(j):
      '本机作业 · '+ended.length+' 项状态更新，'+ended.filter(row=>row.status!=='completed').length+' 项未正常完成'
    if(!document.hidden){
      if(!document.querySelector('dialog[open]'))view.toast(message)
      return
    }
    if(!p.system||window.Notification?.permission!=='granted')return
    try{
      const notification=new window.Notification('Vibe Engineering',{body:message,tag:'ve.'+workspace+'.'+j.ticket_id})
      notification.onclick=()=>{
        notification.close()
        window.focus()
        if(view.session.workspace!==workspace)return
        if(document.querySelector('dialog[open]'))return view.toast('当前窗口有未关闭的操作，请稍后从本机作业查看通知。')
        if(ended.length===1)select(j)
        else show()
      }
    }catch{} // 系统通知不可用不影响应用内查询
  }
  function show(){
    const p=preferences()
    view.modal('作业通知',`<div class="ve-row">
      <label><input data-mute type="checkbox" ${p.mute?'checked':''}> 静音</label>
      <label><input data-private type="checkbox" ${p.private?'checked':''}> 隐藏名称</label>
      <button class="btn" data-system></button></div>
      <p data-hint class="ve-sub"></p>
      <p class="ve-sub">仅在工作台打开且位于后台时发送系统通知。静音仍保留本机票据。点击记录核对原运行与日志。</p>
      <div data-list></div><button class="btn" data-more hidden>显示更多</button>`,body=>{
      const el=k=>body.querySelector('[data-'+k+']')
      const api=window.Notification
      let limit=30
      function render(){
        const rows=list().filter(row=>terminal.has(row.status))
        el('system').textContent=p.system?'关闭系统通知':'开启系统通知'
        el('system').disabled=!api&&!p.system
        el('hint').textContent=!api?'此浏览器不支持系统通知。':api.permission==='denied'?
          '浏览器已拒绝通知权限，仍可在这里查看。':p.system&&api.permission==='granted'?'已允许系统通知。':'系统通知未开启。'
        el('list').innerHTML=rows.slice(0,limit).map((j,i)=>`<button type="button" class="ve-row btn" data-notice="${i}"
          style="width:100%;margin:6px 0;justify-content:space-between">
          <span class="ve-ellipsis">${esc(title(j,p))} · ${esc(describe(j))}</span>
          <small title="${esc(j.ticket_id)}">${esc(j.run_id||j.ticket_id)}</small></button>`).join('')||
          '<p class="ve-note">还没有可核对的终态记录。</p>'
        el('more').hidden=rows.length<=limit
        for(const button of body.querySelectorAll('[data-notice]'))button.onclick=()=>select(rows[+button.dataset.notice])
      }
      function save(){
        render()
        try{localStorage.setItem(storage,JSON.stringify(p))}
        catch{el('hint').textContent='偏好未能保存，原设置不变。'}
      }
      for(const k of ['mute','private'])el(k).onchange=()=>{p[k]=el(k).checked;save()}
      el('more').onclick=()=>{limit+=30;render()}
      el('system').onclick=async()=>{
        el('system').disabled=true
        try{
          const allow=!p.system&&(api.permission==='granted'||api.permission==='default'&&await api.requestPermission()==='granted')
          if(!body.isConnected||view.session.workspace!==workspace)return
          p.system=allow
          save()
        }catch{render();el('hint').textContent='系统通知授权未成功。'}
      }
      render()
    },660)
  }
  return {show,update}
}
