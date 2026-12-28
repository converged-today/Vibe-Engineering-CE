// 第 07 章 AC-018、067–069。连接和授权只以本机服务回执为准，不写入工程备份。
const kinds={engineering:['工程工具','check'],skill:['Skill','skill'],mcp:['MCP','mcp'],cli:['CLI','cli']}
const origins={directory:'本地目录',git:'本地 Git 仓库',zip:'ZIP 安装包'}
const digest=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value)
const maxTotal=2*1024*1024
const maxFile=512*1024

async function base64(file) {
  const bytes=new Uint8Array(await file.arrayBuffer())
  if(bytes.length!==file.size)throw Error('文件大小已变化，请重新选择。')
  let raw=''
  for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192))
  return btoa(raw)
}

export async function pluginSource(kind,{path='',commit='',files=[]}) {
  if(kind==='zip'){
    if(files.length!==1||!files[0].size||files[0].size>maxTotal)throw Error('请选择一个不超过 2 MiB 的 ZIP 文件。')
    return {kind,name:files[0].name,data:await base64(files[0])}
  }
  if(kind==='upload'){
    const items=Array.from(files)
    if(!items.length||items.length>64||items.some(f=>f.size>maxFile)||items.reduce((n,f)=>n+f.size,0)>maxTotal)
      throw Error('请选择插件目录。最多 64 个文件，每个不超过 512 KiB，合计不超过 2 MiB。')
    const name=items[0].webkitRelativePath.split('/')[0]
    const names=items.map(f=>f.webkitRelativePath.slice(name.length+1))
    if(!name||!items.every(f=>f.webkitRelativePath.startsWith(name+'/'))||!names.includes('manifest.json')||
        names.some(n=>n.split('/').some(p=>!p||p.startsWith('.'))))throw Error('根目录需要 manifest.json，请移除隐藏文件和无关目录。')
    return {kind:'directory',name,files:await Promise.all(items.map(async(f,i)=>({name:names[i],data:await base64(f)})))}
  }
  path=path.trim()
  if(!['directory','git'].includes(kind)||path.split('/').some(part=>!part||part.startsWith('.')||/[:\\]/.test(part)))
    throw Error('请填写本机插件导入区内的相对路径。')
  if(kind==='directory')return {kind,path}
  commit=commit.trim().toLowerCase()
  if(!/^[0-9a-f]{40}$/.test(commit))throw Error('请输入完整的 40 位 Git 提交号。')
  return {kind,path,commit}
}

export function pluginCard(record) {
  const {manifest:m,source,files,id,digest:sha,enabled,tested}=record
  if(!m||m.id!==id||!Object.hasOwn(kinds,m.kind)||!digest(sha)||!Object.hasOwn(origins,source?.kind)||
      !source.name||!Array.isArray(files)||!files.some(f=>f.name==='manifest.json')||files.some(f=>!digest(f.sha256))||
      !Array.isArray(m.permissions)||!Array.isArray(m.capabilities))throw Error('本机插件清单或文件摘要不完整。')
  const [kind,icon]=kinds[m.kind]
  return {id:'installed-'+sha,key:id,record,icon,cat:'tools',color:'#4258a7',
    name:id==='ce.codex.bracket'&&m.kind==='cli'?'Codex CLI':m.name||id,
    desc:m.description||m.capabilities.join('、')||'查看清单和权限',
    kind:kind+' '+m.version+(record.default?' · 默认':''),access:m.network?'申请联网':'本机',
    readiness:enabled===true?(tested===true?['已连接','on']:['待修复','fix']):['未连接','off'],
    keys:[id,m.name,source.name,kind,m.version,...m.capabilities,...m.permissions].join(' ')}
}

export function pluginCatalog(cards,builtins) {
  const installed=cards.some(p=>p.key==='ce.codex.bracket'&&p.record.manifest.kind==='cli')
  return [...cards,...builtins.filter(p=>p.id!=='cli'||!installed)]
}

const pluginRef=p=>({id:p.key,digest:p.record.digest})
const samePlugin=(item,ref)=>item?.id===ref.id&&item.digest===ref.digest
const labels={probe:'测试连接',enable:'连接到项目',disable:'断开连接',default:'设为默认',uninstall:'卸载插件'}

export function pluginCenter(V,{el,dialog,B,pgMark,pgIntro,pgInfo:info,pgHint:hint,pgDialog,dependencies,update}) {
  const {assist,esc,session}=V,workspace=session?.workspace,state=V.s,frame=el.querySelector('.pg-frame')
  const db=V.db(),system=db.index,project=db.systems.find(row=>row[0]===system)?.[1]
  const owner=db.catalog.find(row=>row[0]===project)?.[1]||project
  let scope=assist.scope()
  const visible=()=>frame.isConnected&&V.s===state&&V.assist===assist&&V.session===session&&session?.workspace===workspace&&assist.available()&&V.db().index===system&&
    V.db().systems.some(row=>row[0]===system&&row[1]===project)
  const active=()=>visible()&&assist.scope()===scope
  const json=v=>'<pre class="ve-codebox" style="white-space:pre-wrap;overflow-wrap:anywhere">'+esc(JSON.stringify(v,null,2))+'</pre>'
  const detailJSON=(name,v)=>'<details><summary>'+esc(name)+'</summary>'+json(v)+'</details>'
  const heading=()=>info('当前项目',owner)
  const back=B('back','返回详情'),close=B('close','返回目录')
  let cards=[],events=[],serial=0
  async function load(){
    if(!active())return false
    const version=++serial
    try {
      if(V.session&&!V.session.projectId){
        if(!await V.session.flush())throw Error('工程尚未保存，请先核对保存状态。')
        if(!visible()||version!==serial)return false
        scope=assist.scope()
      }
      const result=await assist.request('list')
      if(!active()||version!==serial)return false
      if(!Array.isArray(result?.plugins)||!Array.isArray(result.activity))throw Error('服务返回的插件目录不完整。')
      cards=result.plugins.map(pluginCard)
      events=result.activity.slice(0,40)
      update(cards,'已安装 '+cards.length+' 个本机插件。项目“'+owner+'”内的系统共享连接与默认项。内置示例只展示适用范围。')
      return true
    }catch(error){
      if(active()&&version===serial){
        cards=[];events=[]
        update([],'本机插件目录暂不可读。'+error.message+' 请通过“最近活动”重新读取。')
      }
      return false
    }
  }

  // 每次授权都属于当前抽屉。关闭、切换系统或替换页面后不提交下一步，也不展示迟到结果。
  function draw(title,html,footer,commands){
    if(!active())return
    let busy=false
    const current=()=>active()&&dialog.open&&panel.isConnected
    pgDialog(title,html+'<p role="alert" class="pg-hint err" hidden></p>',footer,async(key,button)=>{
      if(busy||!current()||!button.isConnected||!Object.hasOwn(commands,key))return
      const alert=panel.querySelector('[role=alert]')
      alert.hidden=true
      busy=button.disabled=true
      panel.setAttribute('aria-busy','true')
      try {
        await commands[key](current,panel)
      }catch(error){
        if(current()){
          alert.hidden=false
          alert.textContent=error.message
          alert.scrollIntoView({block:'nearest'})
        }
      }finally{
        busy=false
        if(current()){
          panel.removeAttribute('aria-busy')
          button.disabled=['invoke','install'].includes(key)
        }
      }
    })
    const panel=dialog.querySelector('.pg-scroll')
    panel.style.overflowWrap='anywhere'
    return panel
  }

  function metadata(item){
    const {manifest:m,source,files}=item
    return info('标识',item.id)+info('版本',m.version)+info('类型',kinds[m.kind][0])+
      info('来源',(source.uploaded?'上传目录':origins[source.kind])+' · '+source.name)+(source.commit?info('Git 提交',source.commit):'')+
      (source.sha256?info('原包 SHA-256',source.sha256):'')+info('插件 SHA-256',item.digest)+
      '<h3>能力与权限</h3>'+info('能力',m.capabilities.join('、')||'无')+info('申请权限',m.permissions.join('、')||'无')+
      info('网络',m.network?'申请联网':'不申请联网')+info('入口',m.entry||'本机适配器')+
      detailJSON('输入与输出声明',{inputs:m.inputs,outputs:m.outputs,tools:m.tools})+
      '<details><summary>文件与摘要 · '+files.length+' 个</summary>'+files.map(f=>info(f.name+' · '+f.size+' B',f.sha256)).join('')+'</details>'
  }
  function logs(p){
    const rows=p?events.filter(item=>item.id===p.key).slice(0,3):events
    return rows.map(item=>{
      const plugin=cards.find(c=>c.key===item.id)
      return '<div class="pg-event">'+pgMark(plugin||{id:'removed',color:'#4258a7'})+'<div><b>'+esc(plugin?.name||item.id)+'</b> · '+
        esc(item.action)+' · '+esc(item.status)+(item.detail?'<div>'+esc(item.detail)+'</div>':'')+
        '<small>'+esc(item.time)+' · '+esc(owner)+'</small></div></div>'
    }).join('')||'<p class="pg-muted">当前项目暂无操作记录。</p>'
  }
  async function activity(){
    const panel=draw('最近活动','<p>正在读取本机记录…</p>',close,{})
    if(!panel)return
    const ok=await load()
    if(active()&&panel.isConnected)panel.innerHTML=ok?heading()+hint('仅显示当前项目最近 40 条记录。')+logs():hint('无法读取当前项目的活动记录。','err')
  }
  function install(){
    const panel=draw('添加插件',heading()+
      '<label class="pg-setup">来源<select name="source"><option value="directory">本地目录</option>'+
      '<option value="upload">选择目录上传</option><option value="zip">本地安装包 · ZIP</option><option value="git">Git 仓库</option></select></label>'+
      '<div data-source-fields></div>'+hint('只读检查根目录的 manifest.json 和文件摘要。安装前可核对权限差异，安装不会自动启用或执行插件。'),
      close+B('preview','检查清单','pri'),{
        preview:async(current,box)=>{
          const read=name=>box.querySelector('[name='+name+']')
          const source=await pluginSource(read('source').value,{path:read('path')?.value,commit:read('commit')?.value,files:read('files')?.files})
          if(!current())return
          const preview=await assist.request('preview',{source})
          if(!current())return
          const p=pluginCard(preview)
          if(preview.source.kind!==source.kind||preview.source.name!==(source.path||source.name)||(preview.source.commit??undefined)!==source.commit)
            throw Error('清单来源与选择不一致，请重新检查。')
          const diff=(preview.previous_version?info('上版',preview.previous_version+' · '+preview.previous_source.name):'')+info('上版摘要',preview.previous_digest||'首次安装')+
            info('新增权限',preview.added_permissions.join('、')||'无')+info('移除权限',preview.removed_permissions.join('、')||'无')+
            info('变更文件',preview.changed_files.join('、')||'无')+
            (preview.network_changed?hint('网络权限发生变化，请重新核对。','err'):'')
          draw('核对插件清单',heading()+'<h3>'+esc(p.name)+'</h3>'+metadata(preview)+'<h3>安装差异</h3>'+diff+
            hint('安装仅登记本机快照。更新不会替换已连接的旧版本，新版本需单独测试和启用。'),
            B('edit','重选来源')+B('install','确认安装','pri'),{
              edit:install,install:async ready=>{
                const result=await assist.request('install',{source,digest:preview.digest})
                if(!samePlugin(result,pluginRef(p)))throw Error('安装回执与预览不一致，请刷新目录核对。')
                await reload(p,ready,'已安装。请核对连接状态。')
              },
            })
        },
      })
    if(!panel)return
    const select=panel.querySelector('[name=source]')
    select.onchange=()=>{
      const kind=select.value,folder=kind==='upload'
      panel.querySelector('[data-source-fields]').innerHTML=folder||kind==='zip'?
        '<label class="pg-setup">'+(folder?'选择插件目录':'选择 ZIP 安装包')+'<input type="file" name="files" '+
        (folder?'webkitdirectory multiple':'accept=".zip"')+'></label><p>最多 64 个文件，每个不超过 512 KiB，合计不超过 2 MiB。</p>':
        '<label class="pg-setup">导入区相对路径<input name="path" placeholder="例如 sample" autocomplete="off"></label>'+
        '<p>仅支持本机服务插件 imports 目录内的来源。</p>'+
        (kind==='git'?'<label class="pg-setup">完整提交号<input name="commit" maxlength="40" placeholder="40 位十六进制提交号"></label>':'')
    }
    select.onchange()
  }

  async function reload(p,current,note,op='install'){
    const ok=await load()
    if(!current())return
    if(!ok)throw Error('未能核对连接状态，请通过最近活动重新读取。')
    const card=cards.find(c=>c.id===p.id&&c.key===p.key)
    if(op==='uninstall'&&!card){
      draw('插件已卸载',heading()+info('本机已移除',p.key)+info('版本摘要',p.record.digest),close,{})
      return
    }
    if(!card||op==='uninstall'||op==='probe'&&!card.record.tested||op==='enable'&&!card.record.enabled||
        op==='disable'&&card.record.enabled||op==='default'&&!card.record.default)
      throw Error('插件状态已变化，请返回目录重新核对。')
    if(card.record.manifest.kind==='cli'){
      if(op==='default'||(op==='probe'&&card.record.default))V.selectAssistantCLI?.(card.record,op==='probe')
      else if(op==='disable'||op==='enable')V.invalidateAssistantCLI?.(card.key)
    }
    detail(card,note)
  }

  function detail(p,note=''){
    const {enabled,tested,manifest:m}=p.record
    const next={cli:'打开 Agent',skill:'查看方法说明',mcp:'选择查询工具',engineering:'检查安装孔支承'}[m.kind]
    const use=enabled?B('use',next,'pri','',!tested):B('enable',labels.enable,'pri','',!tested)
    const stateLabel=enabled?'已启用'+(p.record.default?' · 默认':''):'未启用'
    const help=m.kind==='cli'?(m.network?'联网只读咨询。每次发送前核对并确认外发范围。':'在 Agent 选择该服务，核对上下文后再发送。')+'登录请在本机客户端完成。':
      m.kind==='mcp'?'先选择本次查询的工具并填写关键词，确认后仅发送查询文本。':
      m.kind==='skill'?'只读方法说明，内容不会自动执行。':'选取包含孔、网格和支承摘要的 JSON 文件，检查结果只供复核。'
    const actions=B('probe',labels.probe)+(enabled?B('disable',labels.disable,'link pg-danger'):'')+
      (enabled&&!p.record.default?B('default',labels.default,'link','',!tested):'')+
      B('uninstall',labels.uninstall,'link pg-danger','',enabled)
    draw('插件详情',pgIntro(p)+heading()+info('本项目',stateLabel)+info('服务测试',tested?'已通过':enabled?'需重新测试':'尚未测试')+
      (note?hint(esc(note),'ok'):'')+hint((tested?'':'请先测试此版本。服务重启后需重新测试。')+help)+
      '<div class="pg-row pg-options" style="flex-wrap:wrap">'+actions+'</div>'+
      '<h3>插件清单</h3>'+metadata(p.record)+'<h3>最近活动 · 同一插件所有版本</h3>'+logs(p),close+use,{
        probe:async current=>{
          const result=await assist.request('probe',pluginRef(p))
          if(result?.logged_in!==true||result.version!==m.version||!Array.isArray(result.capabilities)||
            result.capabilities.length!==m.capabilities.length||!m.capabilities.every(x=>result.capabilities.includes(x)))
            throw Error('测试回执与版本或声明能力不一致，请核对本机服务。')
          await reload(p,current,'测试通过 · '+result.version+' · '+result.capabilities.join('、'),'probe')
        },
        enable:()=>tested&&!enabled&&manage(p,'enable'),
        disable:()=>enabled&&manage(p,'disable'),
        default:()=>enabled&&tested&&!p.record.default&&manage(p,'default'),
        uninstall:()=>!enabled&&manage(p,'uninstall'),
        use:()=>enabled&&tested&&prepare(p),
      })
  }

  function manage(p,op){
    const other=cards.find(c=>c.key===p.key&&c.id!==p.id&&c.record.enabled)
    const help={
      enable:'启用后，本项目下的系统可使用此版本。每次调用需另行确认。'+(other?'将断开同一插件原版本并撤回其待用授权。':''),
      disable:'本项目下的系统将无法再调用此版本。撤回其待用授权并请求取消进行中的调用，保留历史记录。',
      default:'将此版本设为本项目同类插件的默认项。不会自动发起调用。',
      uninstall:'此操作移除本机安装的该版本。若其他项目仍在使用，需先在相应项目断开。保留历史记录。',
    }
    const refs=dependencies(p).map(n=>n.name)
    draw(labels[op],pgIntro(p)+heading()+hint(help[op])+
      (op==='enable'&&other?info('将断开的版本',other.record.manifest.version)+info('原版本摘要',other.record.digest):'')+
      info('本系统直接引用',refs.join('、')||'无')+metadata(p.record),
      back+B('confirm','确认'+labels[op],['disable','uninstall'].includes(op)?'pri pg-stop':'pri'),{
        back:()=>detail(p),confirm:async current=>{
          const ref=pluginRef(p),result=await assist.request(op,ref)
          if(!samePlugin(result,ref))throw Error('插件回执不一致，请重新核对当前项目与版本。')
          await reload(p,current,labels[op]+'成功。',op)
        },
      })
  }

  function prepare(p){
    const m=p.record.manifest
    if(m.kind==='cli'){V.selectAssistantCLI?.(p.record);V.close();V.open('flow');V.refreshAgent();return}
    if(m.kind==='skill')return authorize(p,'read.method',{})
    const mcp=m.kind==='mcp',tools=(m.tools||[]).filter(t=>m.capabilities.includes(t.name))
    const input=mcp?'<label class="pg-setup">工具<select name="tool">'+tools.map(t=>
      '<option value="'+esc(t.name)+'">'+esc(t.name)+' · '+esc(t.unit)+'</option>').join('')+'</select></label>'+
      '<label class="pg-setup">查询内容<input name="query" maxlength="4096" autocomplete="off"></label>'+hint('请勿输入本机路径或凭据。'):
      '<label class="pg-setup">安装孔检查输入<input name="coverage" type="file" accept=".json,application/json"></label>'+
      hint('选择含 expected、mesh、constraints 的 JSON 文件。仅读取选定的摘要，不修改模型与约束。')
    draw(mcp?'查询工具':'检查安装孔支承',pgIntro(p)+heading()+input,back+B('prepare','核对调用范围','pri'),{
      back:()=>detail(p),
      prepare:async(current,box)=>{
        if(mcp){
          const tool=box.querySelector('[name=tool]').value,query=box.querySelector('[name=query]').value.trim()
          if(!query||!tools.some(t=>t.name===tool))throw Error('请选择已声明的工具并填写查询内容。')
          authorize(p,tool,{query})
        }else{
          const file=box.querySelector('[name=coverage]').files[0]
          if(!file?.size||file.size>maxTotal)throw Error('请选择不超过 2 MiB 的 JSON 输入文件。')
          const raw=await file.text()
          if(!current())return
          let args
          try{args=JSON.parse(raw)}catch{throw Error('无法读取 JSON，请核对文件内容。')}
          if(Object.keys(args||{}).sort().join(',')!=='constraints,expected,mesh'||!args.expected||!args.mesh||!args.constraints)
            throw Error('输入需要且仅包含 expected、mesh 和 constraints 三项摘要。')
          authorize(p,'inspect.supportCoverage',args)
        }
      },
    })
  }

  function authorize(p,tool,args){
    const m=p.record.manifest,unit=m.tools?.find(t=>t.name===tool)?.unit
    if(!m.capabilities.includes(tool))throw Error('该工具未在清单中声明。')
    const request_id=crypto.randomUUID()
    draw('核对调用范围',pgIntro(p)+heading()+info('工具',tool)+info('插件摘要',p.record.digest)+
      info('申请权限',m.permissions.join('、')||'无')+info('网络',m.network?'申请联网':'不申请联网')+
      (unit?info('输出单位',unit):'')+info('请求号',request_id)+
      hint('仅授权本次读取。返回内容只供核对，不会自动修改工程或发起求解。')+
      (m.kind==='engineering'?info('对象',args.expected.object_id)+info('工况',args.constraints.case_id)+
        info('网格',args.mesh.mesh_revision)+detailJSON('本次发送的完整输入',args):
        m.kind==='mcp'?info('查询内容',args.query):info('输入','无工程输入')),
      back+B('invoke','确认并调用','pri'),{
        back:()=>detail(p),
        invoke:()=>invoke(p,{...pluginRef(p),tool,arguments:args,confirmed:true,request_id},unit),
      })
  }

  async function invoke(p,body,unit){
    const m=p.record.manifest
    let pending=true
    const panel=draw('等待插件返回',heading()+info('工具',body.tool)+info('请求号',body.request_id)+
      hint('关闭后可通过最近活动核对状态。'),close+(m.kind==='mcp'?B('cancel','取消调用','btn pg-stop'):''),{
        cancel:async current=>{
          if(!pending)return
          const result=await assist.request('cancel',{request_id:body.request_id})
          if(current()&&result?.cancelled===true)draw('取消调用',hint('已请求取消，请通过最近活动核对。'),close,{})
          else throw Error('未能确认取消，请核对最近活动。')
        },
      })
    const current=()=>active()&&dialog.open&&panel?.isConnected
    let output,failure=false
    try{
      const result=await assist.request('invoke',body)
      if(!current())return
      output=renderResult(p,body,result,unit)
    }catch(error){
      if(!current())return
      failure=true
      output=hint(esc(error.message),'err')
    }finally{
      pending=false
    }
    const ok=await load()
    if(!current())return
    const item=ok&&cards.find(c=>samePlugin(c.record,body))
    draw(failure?'调用未完成':'调用结果',heading()+info('插件',p.key+' · '+m.version)+info('插件摘要',body.digest)+
      info('工具',body.tool)+info('请求号',body.request_id)+output+
      (item?'<h3>最近活动 · 同一插件所有版本</h3>'+logs(item):hint('插件目录已变化，请返回目录重新核对。')),
      (item?back:'')+close,{back:()=>detail(item)})
  }

  function renderResult(p,body,result,unit){
    const m=p.record.manifest
    if(m.kind==='skill'&&typeof result?.text==='string'&&result.text.trim())
      return '<h3>方法说明</h3><div style="white-space:pre-wrap">'+esc(result.text)+'</div>'
    if(m.kind==='mcp'&&unit&&result?.unit===unit&&(Number.isFinite(result.value)||unit==='1'&&typeof result.value==='string'))
      return info('查询',body.arguments.query)+info('返回值',result.value)+info('单位',unit)
    if(m.kind==='engineering'&&checkedCoverage(p,body.arguments,result)){
      const r=result,l=r.location
      return '<h3>安装孔支承检查</h3>'+info('支承覆盖',r.coverage)+info('缺少支承',r.missing.join('、')||'无')+
        info('候选待核对',r.ambiguous.join('、')||'无')+info('对象与版本',l.object_id+' · '+l.design_revision)+
        info('实例与实体',l.instance_id+' · '+l.body_id)+info('网格与工况',l.mesh_revision+' · '+l.case_id)+
        info('输入摘要',r.input_sha256)+info('输出摘要',r.output_sha256)+
        r.holes.map(hole=>detailJSON(hole.hole_id+' · '+hole.status,hole)).join('')+detailJSON('完整检查结果',r)
    }
    throw Error('回执与本次调用的类型、单位或输入不一致，不展示结果。')
  }

  return {load,install,detail,activity}
}

export function checkedCoverage(p,{expected,mesh,constraints},result){
  const r=result,l=r?.location
  return !!l&&r.type==='engineering.checkResult'&&r.unit==='1'&&r.plugin_id===p.key&&
    r.plugin_digest===p.record.digest&&r.plugin_version===p.record.manifest.version&&
    digest(r.input_sha256)&&digest(r.output_sha256)&&digest(r.constraints_sha256)&&
    digest(r.mesh_sha256)&&r.mesh_sha256===constraints.mesh_sha256&&digest(r.expected_sha256)&&r.expected_sha256===mesh.expected_sha256&&
    ['project_id','instance_id','assembly_revision','object_id','design_revision','body_id'].every(k=>l[k]&&l[k]===expected[k])&&
    l.mesh_revision===mesh.mesh_revision&&l.case_id===constraints.case_id&&l.constraint_revision===constraints.revision&&
    l.mode===constraints.mode&&l.element_type===mesh.element_type&&
    Array.isArray(r.holes)&&r.holes.length===expected.holes.length&&r.holes.every((h,i)=>h.hole_id===expected.holes[i].hole_id)&&
    Array.isArray(r.missing)&&Array.isArray(r.ambiguous)&&typeof r.coverage==='string'
}

if(typeof window!=='undefined'&&window.VE)window.VE.pluginCenter=pluginCenter
