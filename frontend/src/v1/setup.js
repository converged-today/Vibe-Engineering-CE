// 首次启动只创建用户明确填写的项目。工具可用性以本机服务的启动检查为准。
export function localTool(V,key) {
  const s=V.session, windows=s.platform==='win32', desktop=s.desktop
  const ready=!!({solid:s.hasKit,gmsh:s.hasMesh,ccx:s.hasModels,aba:s.hasAbaqusOdb})[key]
  const invalid=s.unavailable?.includes(key==='solid'?'kit':key)
  const unsupported=key!=='solid'&&s.platform&&!windows
  const label=ready?'已就绪':invalid?'需修复':unsupported?'需 Windows':'未配置'
  const name={solid:'SolidCraft',gmsh:'Gmsh',ccx:'CalculiX',aba:'Abaqus 2026 LE'}[key]
  const task={solid:'原生建模',gmsh:'STEP 划分网格',ccx:'本机求解',aba:'读取本机 ODB'}[key]
  const usage={
    aba:'从「插件与集成 → Abaqus」选择本系统的 ODB，读取末帧位移与反力，或在 CAE 打开副本。此连接不提交求解。',
    solid:'从「＋ → 独立 CAD 设计」打开编辑器，或用 Codex 提议支架尺寸。',
    gmsh:'从「＋ → 打开本地 STEP」生成网格。材料、支承和载荷需单独设置。',
    ccx:'可对已绑定的外部网格进行预检查和求解。STEP 静力分析还需要 Gmsh。'
  }
  const missing={
    aba:'在助手目录中配置 abaqus.json，再到「插件与集成 → Abaqus」测试连接。详见快速开始的 Abaqus 小节。',
    solid:desktop?'将 personal-v1 发布附件 Vibe-Engineering-Personal-V1.zip 放入仓库根目录的 kit 文件夹，退出工作台后重新打开。':'完整解压 personal-v1 发布附件，用 --personal-kit 指定包含 SolidCraft 和手册的目录，重启服务。',
    gmsh:'按快速开始第 3 步准备 Gmsh 4.15.2 环境。'+(desktop?'放在仓库同级 ve-tools/gmsh，退出后重开。':'用 --gmsh-env 指定环境后重启服务。'),
    ccx:'按快速开始第 3 步准备 CalculiX 2.24。'+(desktop?'放在仓库同级 ve-tools/ccx.exe，退出后重开。':'用 --ccx 指定 ccx.exe 后重启服务。')
  }
  if(globalThis.window?.__VE_TAURI__){
    const guide='从系统托盘选「打开工具目录」，'
    missing.aba='从系统托盘选「打开助手目录」，按快速开始的 Abaqus 小节配置 abaqus.json。重新启动后到「插件与集成 → Abaqus」测试连接。'
    missing.solid=guide+'将 personal-v1 发布附件 Vibe-Engineering-Personal-V1.zip 放入其中。选「保存并退出」后重开工作台。'
    missing.gmsh=guide+'按快速开始第 3 步在其中准备 gmsh 目录（4.15.2）。保存退出后重开。'
    missing.ccx=guide+'放入已核验的 CalculiX 2.24，文件名为 ccx.exe。保存退出后重开。'
  }
  const detail=ready?usage[key]:unsupported?'当前版本只接入 Windows 工具链。可在本机准备资料和设计，转到 Windows 继续。':
    (invalid?'启动校验未通过，请先核对文件完整性和版本。':'')+missing[key]
  return {name,task,ready,label,detail,invalid}
}

function nextCode(rows,column,prefix) {
  const used=new Set(rows.map(row=>row[column].toUpperCase()))
  for(let i=1;;i++) {
    const code=prefix+'-'+String(i).padStart(3,'0')
    if(!used.has(code))return code
  }
}

function createProject(V) {
  const db=V.db(), project=nextCode(db.catalog,0,'P'), system=nextCode(db.systems,3,'SYS')
  V.modal('新建项目和第一个系统',`
    <form class="ve-setup" data-quick-project>
      <p>项目用来组织工作，系统是实际编辑的装配或产品。以后可以继续添加系统。</p>
      <label class="ve-field">项目名称<input name="project" required maxlength="34" placeholder="例如 工装设计"></label>
      <label class="ve-field">系统名称<input name="system" required maxlength="34" placeholder="例如 夹紧机构"></label>
      <details><summary>编号　${project} · ${system}</summary>
        <div class="ve-setup-pair">
          <label class="ve-field">项目编号<input name="projectCode" value="${project}" maxlength="34"></label>
          <label class="ve-field">系统编号<input name="systemCode" value="${system}" maxlength="34"></label>
        </div>
      </details>
      <div role="alert" class="ve-red"></div>
      <div class="ve-act"><button type="button" class="btn" data-ve="setup">返回</button>
        <button type="submit" class="primary">创建并打开</button></div>
    </form>`,body=>{
    const form=body.querySelector('form'), error=form.querySelector('[role=alert]')
    const code=()=>['projectCode','systemCode'].map(k=>form.elements[k].value.trim())
    form.oninput=()=>{form.querySelector('summary').textContent='编号　'+code().join(' · ')}
    form.elements.project.focus()
    let busy=false
    form.onsubmit=async e=>{
      e.preventDefault()
      if(busy||!form.isConnected||V.db()!==db)return
      const name=form.elements.project.value.trim(), part=form.elements.system.value.trim(), [p,c]=code()
      if(!name||!part) {error.textContent='请填写项目和系统名称。';return}
      if(![p,c].every(v=>/^[\w-]+$/.test(v))||
        db.catalog.some(row=>row[0].toUpperCase()===p.toUpperCase())||
        db.systems.some(row=>row[3].toUpperCase()===c.toUpperCase())){
        form.querySelector('details').open=true
        error.textContent='编号需在各自列表中唯一，可用字母、数字、下划线或短横线。'
        return
      }
      busy=true
      const id=V.uid('sys')
      const opened=await V.switchSystem(id,()=>{
        db.catalog.push([p,name,'user'])
        db.systems.push([id,p,part,c,'blank',0,'user'])
      })
      if(!opened){busy=false;return}
      V.modal('正在保存项目','<p role="status" data-saving-project>正在写入本机工作区…</p>')
      const saving=document.querySelector('[data-saving-project]')
      const saved=await V.session.flush()
      if(!saving?.isConnected||V.db()!==db||db.index!==id)return
      if(!saved){
        V.close()
        return V.toast('工程尚未保存。请先核对保存提示，暂不连接助手。')
      }
      showSetup(V,true)
    }
  },480)
}

function showSetup(V,created=false) {
  const {session:s,button:B,esc:E,ico:I}=V, db=V.db(), system=db.systems.find(row=>row[0]===db.index)
  const project=db.catalog.find(row=>row[0]===system[1])
  const own=!V.isExample(), first=!db.systems.some(row=>row[6]!=='builtin')
  const row=(icon,title,caption,status,action,detail,key,tone)=>`
    <div class="ve-setup-tool" data-local-tool="${key}">
      <span class="ve-setup-icon">${I(icon,19)}</span>
      <div><b>${title}</b><div class="ve-sub">${caption}</div></div>
      <span class="ve-tag" role="status" data-state="${tone}">${status}</span>${action}
      <div hidden class="ve-setup-detail" id="tool-${key}">${detail}</div>
    </div>`
  const tools=['solid','gmsh','ccx',...(s.platform==='win32'?['aba']:[])].map((key,i)=>{
    const t=localTool(V,key)
    const toggle=`<button type="button" class="btn" data-guide="${key}" aria-expanded="false" aria-controls="tool-${key}">${t.ready?'使用说明':'如何配置'}</button>`
    const resource=key==='solid'&&!t.ready?`<p>下载地址</p><input readonly aria-label="个人版发布页地址" value="https://github.com/converged-today/vibe-engineering-docs/releases/tag/personal-v1">`:''
    return row(['box','boxes','activity','file'][i],t.name,t.task,t.label,toggle,E(t.detail)+resource,key,
      t.ready?'ready':t.invalid?'check':'idle')
  }).join('')
  const title=first?'开始使用 Vibe Engineering':'本机配置'
  V.modal(title,`<section class="ve-setup" data-workbench-setup>
    <div class="ve-setup-start"><div><h2>${own?E(project[1]):first?'从自己的项目开始':'当前为内置示例'}</h2>
      <p>${own?E(project[0]+' · '+system[2]+' · '+system[3]):'创建一个空白系统，无需先安装建模软件或求解器。'}</p></div>
      ${own?B('projects','切换项目','layout-grid','btn'):B('quickProject','新建项目','plus','primary')}</div>
    ${created?'<p class="ve-setup-saved" role="status">已保存。现在可以连接助手，或直接进入空白工作台。</p>':''}
    <h3>本机工具</h3>
    ${row('terminal','Codex CLI','工程咨询与支架设计',s.hasAssistant?(own?'待检测':'按项目连接'):'服务未开放',
      own&&s.hasAssistant?B('connectCodex','连接 Codex','','btn'):'<button class="btn" data-guide="cli" aria-controls="tool-cli" aria-expanded="false">如何连接</button>',
      s.hasAssistant?'请先新建或打开自己的项目。在本机安装 Codex CLI 并登录，连接时会检查登录状态。':'请升级并重启本机服务。','cli',s.hasAssistant?'available':'idle')}
    ${tools}
    <p class="ve-sub">连接助手不会发送工程。提问、创建模型和提交计算需要分别确认。</p>
    <div class="ve-act">${own?B('quickProject','新建项目','plus','btn'):B('projects','项目中心','layout-grid','btn')}
      ${B('close',own?'进入工作台':'查看内置示例','arrow-right',own?'primary':'btn')}</div>
    </section>`,body=>{
    const panel=body.querySelector('[data-workbench-setup]')
    for(const b of panel.querySelectorAll('[data-guide]')) b.onclick=()=>{
      const detail=panel.querySelector('#tool-'+b.dataset.guide)
      detail.hidden=!detail.hidden
      b.setAttribute('aria-expanded',String(!detail.hidden))
    }
    for(const field of panel.querySelectorAll('input[readonly]'))field.onclick=()=>field.select()
    if(!own||!V.assist?.available())return
    const cli=panel.querySelector('[data-local-tool=cli]'), status=cli.querySelector('[data-state]')
    const scope=V.assist.scope()
    status.textContent='正在检测'
    V.assist.request('codex-status',{}).then(info=>{
      if(!panel.isConnected||scope!==V.assist.scope())return
      const connected=info.enabled&&info.tested&&info.default&&['available','configured'].includes(info.state)
      status.dataset.state=connected?'ready':info.state==='available'?'available':'check'
      status.textContent=connected?'已连接':({missing:'未安装','signed-out':'未登录',available:'已登录',configured:'手动配置',error:'需修复'})[info.state]||'待核对'
      const button=cli.querySelector('button')
      if(connected){
        button.textContent='打开助手'
        button.dataset.ve='setupAgent'
      }else if(info.state==='available'&&info.enabled&&info.default){
        status.dataset.state='check'
        status.textContent='待测试'
        button.textContent='重新测试 Codex'
      }else if(info.state!=='available'){
        const detail=cli.querySelector('.ve-setup-detail')
        detail.hidden=false
        detail.textContent=({missing:'请在终端安装 npm install -g @openai/codex，执行 codex login 后重开工作台。','signed-out':'请在终端执行 codex login，完成登录后点「连接 Codex」。'})[info.state]||info.message||'请在插件与集成中核对服务。'
        if(info.state==='configured'){button.dataset.ve='plugins';button.textContent='打开插件'}
      }
    }).catch(()=>{
      if(!panel.isConnected)return
      status.dataset.state='check'
      status.textContent='未能检测'
    })
  },580)
}

export function installSetup(V) {
  V.actions.setup=()=>{if(document.querySelector('.ve-pcards'))V.cmd('back');V.jobsShown=false;V.jobRender?.();showSetup(V)}
  V.actions.quickProject=()=>createProject(V)
  V.actions.setupAgent=()=>{V.close();V.open('flow');V.refreshAgent()}
  V.toolStatus=key=>localTool(V,key)
  const key='ve.start.'+V.session.workspace
  if(location.hash==='#setup')return V.actions.setup()
  if(!V.session.desktop||location.hash||!V.isExample()||V.db().systems.some(row=>row[6]!=='builtin'))return
  try {if(localStorage.getItem(key)==='seen')return} catch {}
  V.actions.setup()
  try {localStorage.setItem(key,'seen')} catch {}
}
