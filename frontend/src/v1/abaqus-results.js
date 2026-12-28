// Only local service receipts establish readiness. No client-supplied launcher or file paths.
export function abaqusResults(V,{dialog,pgDialog,pgInfo,pgHint,B,refresh}) {
  const {esc:E,assist,session}=V, scope=assist.scope()
  const row=V.db().systems.find(r=>r[0]===V.db().index)
  const heading=pgInfo('当前项目 / 系统',row[1]+' / '+row[3])
  const back=B('close','返回')
  const test=B('testOdb','测试连接')
  const current=()=>V.assist===assist&&V.session===session&&scope===assist.scope()
  let status,selected='',reading
  function draw() {
    const files=status?.files||[]
    if (!files.includes(selected)) selected=files[0]||''
    const choices=files.length?'<label class="pg-setup">当前系统的 ODB 文件<select data-odb>'+
      files.map(name=>'<option '+(selected===name?'selected':'')+'>'+E(name)+'</option>').join('')+
      '</select></label>':'<p>该目录暂时没有可读取的 ODB。</p>'
    const source=status?.folder?choices+
      '<details><summary>添加本机结果</summary><p>将可信的 .odb 文件复制到下方目录，单个不超过 512 MiB，随后点刷新。</p>'+
      '<code style="overflow-wrap:anywhere;user-select:all">'+E(status.folder)+'</code>'+B('reloadOdb','刷新')+'</details>':
      status?.ready?pgHint('请先打开自建项目的系统，再读取本机结果。'):''
    const result=reading?'<h3>已读回 · '+E(reading.name)+'</h3>'+pgHint(E(reading.detail),'ok')+
      '<details><summary>文件 SHA-256</summary><code style="overflow-wrap:anywhere">'+E(reading.digest)+'</code></details>'+
      '<p>读取摘要已登记到本系统的脚本复盘。打开 CAE 将在本机创建独立副本，原件保持只读。</p>':''
    const about=status?pgHint(E(status.message),status.ready?'ok':'err'):'正在读取本机连接…'
    const guide=status&&!status.ready?'<p>请核对 Windows 本机助手目录中的 abaqus.json，配置方法见快速开始的 Abaqus 小节。</p>':''
    pgDialog('Abaqus · 本机结果',heading+about+guide+source+result+
      '<p class="pg-muted">仅打开已有结果。这里不提交新作业，也不会把读数自动采信为当前模型的结论。</p>'+
      '<p role="status" data-odb-status hidden></p>',
      back+test+(selected?B('readOdb','读取 ODB',reading?'btn':'pri'):'')+
      (reading?B('openOdb','在 CAE 打开副本','pri'):''),action)
    const panel=dialog.querySelector('.pg-scroll')
    const input=panel.querySelector('[data-odb]')
    if(input)input.onchange=()=>{selected=input.value;reading=undefined;draw()}
    let busy=false
    async function action(key) {
      const live=()=>dialog.open&&panel.isConnected&&current()
      if(busy||!live())return
      const notice=panel.querySelector('[data-odb-status]')
      notice.hidden=false
      notice.className='pg-hint'
      notice.textContent=key==='openOdb'?'正在核对副本…':key==='readOdb'?'正在读取最后一帧…':'正在检查本机服务…'
      busy=true
      if(input)input.disabled=true
      try {
        if(key==='openOdb'&&reading) {
          const reply=await assist.request('abaqus-open',{name:selected,digest:reading.digest,confirmed:true})
          if(live()&&reply.launched)notice.textContent='已请求本机 CAE 打开副本，请在独立窗口核对云图。'
          return
        }
        if(key==='readOdb') {
          const result=await assist.request('abaqus-read',{name:selected})
          if(!live()||result.name!==selected)return
          reading=result
        }else{
          const result=await assist.request(key==='testOdb'?'abaqus-check':'abaqus-list')
          if(!live())return
          reading=undefined
          status=result
          session.hasAbaqusOdb=status.ready
          refresh()
        }
        draw()
      }catch(error){
        if(live()){
          notice.className='pg-hint err'
          notice.textContent=error.message
        }
      }finally{
        busy=false
        if(input)input.disabled=false
      }
    }
    if(!status)void action('reloadOdb')
  }
  draw()
}
