// 第 08 章 AC-072。只显示本机服务核对过的孤立对象，确认时不接受客户端文件列表。
const positive=n=>Number.isSafeInteger(n)&&n>=0
const bytes=n=>n.toLocaleString('zh-CN')+' 字节'
export function previewCleanup(view){
  const {session,esc:E}=view,workspace=session.workspace,owner=view.s
  if(!session.hasCleanup)return view.toast('本机服务未开放清理预览。')
  view.modal('空间管理 · 清理预览','<section data-cleanup aria-live="polite">正在复核保存点和文件摘要…</section>',async body=>{
    const box=body.querySelector('[data-cleanup]')
    const current=()=>box.isConnected&&session===view.session&&session.workspace===workspace&&view.s===owner
    let project
    function check(){
      if(!current()||project&&session.projectId!==project)throw Error('工程已切换，请重新预览。')
    }
    async function call(op,params){
      check()
      if(!await session.flush()||!session.projectId)throw Error('请先保存工程并解决冲突。')
      check()
      project=session.projectId
      const r=await fetch('/api/personal/cleanup/'+op,{method:'POST',headers:{'Content-Type':'application/json',
        'X-VE-Workspace':workspace,'X-VE-Project-Id':project},body:JSON.stringify(params||{revision:session.revision})})
      const data=await r.json()
      check()
      if(r.headers.get('X-VE-Workspace')!==workspace)throw Error('工作区不符，请重新预览。')
      if(!r.ok)throw Error(data.detail||'无法核对清理范围，请重新预览。')
      if(data.project_id!==project||!/^cleanup-[a-f0-9]{32}$/.test(data.preview_id)||
        ![data.revision,data.bytes,data.skipped].every(positive))throw Error('清理回执与工程不符。')
      return data
    }
    const error=e=>{if(box.isConnected)box.textContent=e.message}
    try{
      const p=await call('preview')
      if(p.revision!==session.revision||![p.protected,p.staged].every(positive)||
        !Array.isArray(p.candidates)||p.candidates.some(c=>!positive(c.bytes)||!/^[a-f0-9]{64}$/.test(c.sha256))||
        new Set(p.candidates.map(c=>c.sha256)).size!==p.candidates.length||
        p.bytes!==p.candidates.reduce((sum,c)=>sum+c.bytes,0))throw Error('预览明细与当前保存点不符，请重新核对。')
      box.innerHTML='<h3>未引用的工程保存文件 · '+p.candidates.length+' 个 · '+bytes(p.bytes)+'</h3>'+
        '<p>保存点 '+p.revision+' · 已保护 '+p.protected+' 个 · 暂存 '+p.staged+' 个 · 跳过 '+p.skipped+' 个</p>'+
        '<p>仅处理已写入本机且未被任何保存点引用的工程文件。暂存文件、CAD、附件、运行和归档均保留。确认前将复查引用。</p>'+
        (p.candidates.length?'<details><summary>查看文件摘要和大小</summary><div style="max-height:240px;overflow:auto;overflow-wrap:anywhere">'+
          p.candidates.map(c=>'<p>'+E(c.sha256)+' · '+bytes(c.bytes)+'</p>').join('')+'</div></details>'+
          '<div class="ve-act">'+view.button('close','取消','','btn')+'<button type="button" data-remove>确认永久删除以上未引用文件</button></div>':
          '<p>本次没有可以清理的文件。</p>')
      const go=box.querySelector('[data-remove]')
      if(go)go.onclick=async()=>{
        if(go.disabled)return
        go.disabled=true
        try{
          const r=await call('confirm',{preview_id:p.preview_id,confirmed:true})
          if(r.preview_id!==p.preview_id||!positive(r.removed)||r.removed>p.candidates.length||r.bytes>p.bytes)
            throw Error('请重新预览核对清理结果。')
          box.textContent='已删除 '+r.removed+' 个，释放 '+bytes(r.bytes)+'，跳过 '+r.skipped+' 个。'
        }catch(e){error(e)}
      }
    }catch(e){error(e)}
  },610)
}
