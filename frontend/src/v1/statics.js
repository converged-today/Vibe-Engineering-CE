import {fmt} from './mechanics-fields.js'
import {askUser} from './desktop-dialog.js'
import {drafts,transfers,editing,identity,discardMessage,offerDiscard} from './statics-drafts.js'
import {same,validateSettings} from './mechanics-state.js'
import {faceSelection} from './step-geometry'
import {candidateFaces,checkFrozen,checkSaved,digest,exclusive,faceError,loadError,loadName,totalForce,vector} from './statics-conditions.js'
import {editorTools,loadOf,startDraft} from './statics-editor.js'
import {asDraft,asSettings,assigned,gravityDirection,gravityError,hasCurve,materialError,materialIssues} from './statics-materials.js'
import {materialOf,materialDraft,physicsDraft,applyPhysics,gravityOf} from './statics-material-editor.js'
import {library,versionNotice} from './statics-library.js'
import {header,mountViewport,watchMount} from './statics-viewport.js'
import './statics.css'

export {mountStaticResult} from './statics-result.js'

// 版本对象独占本次会话的工作页草稿。重开不恢复勾选、预检、运行授权或待处理请求。
export function stageTransfer(version,settings) {
  exclusive(version)
  if (version.statics || settings.mesh_id!==version.mesh_id || Object.hasOwn(settings,'confirmed'))
    throw Error('目标工况已有设置或版本不符。')
  const previous=drafts.get(version)
  if (previous && (previous.d || previous.s?.support_faces?.length || previous.s?.loads?.length ||
      previous.s?.materials?.length)) throw Error('目标有未应用的静力草稿，请先处理草稿或新建独立工况。')
  transfers.set(version,structuredClone(settings))
}
const copy=structuredClone
const modeOf=k=>({geometry:'geometry',mesh:'mesh',versions:'mesh',quality:'mesh',run:'solve',results:'result'})[k]||'setup'
const startPanel={geometry:'geometry',setup:'root',mesh:'mesh',solve:'run',result:'results'}

export function mountStatics(view,el,v,mesh,record) {
  const {esc,ico}=view,owner=view.s,node=owner.nodes.find(n=>n.stepMesh===record)
  const version=record.selected,name=node?.name||'STEP',rev='M'+(version+1)
  const origin=identity(record,v,view.session.workspace)
  let baseline=copy(v.statics),disposed=false,busy=false,candidate,verified,revision=0
  const faces=new Map(),multi=v.solids>1,v4=view.session.hasMechanicsV4
  const materialTarget=()=>candidate.bodies.find(id=>!assigned(s,id))??candidate.bodies[0]
  const {btn,kv,item,section,row,edit,coverage}=editorTools(view,mesh,faces)
  el.innerHTML=`<section class="ce-shell vs-statics">${header(view,name,rev+' · '+v.element_type,'CalculiX 2.24',false,v.solids)}
    <div class="ce-body"><div class="ds st27">
    <div class="s-bar">${btn('tree','系统树','list-tree')}${btn('panel','设置','sliders-horizontal')}${btn('objects','对象','layers')}
    <span class="s-divider"></span>${btn('material','材料','layers')}${btn('library','材料库','library')}
    ${btn('support','固定支承','anchor')}${btn('add-load','载荷','plus')}${btn('mesh','网格','grid-3x3')}
    <div class="s-grow"></div>${btn('guide','参考','book-open')}${btn('results','记录','history')}${btn('run','预检查','list-checks','primary')}</div>
    <div class="s-area"><div class="s-left"><nav class="s-tree" aria-label="仿真树"></nav>
    <div class="s-job">${btn('queue','作业状态','list-checks')}${btn('open:run','','chevron-right','','查看检查项')}</div></div>
    <aside class="s-editor" aria-label="对象设置"></aside><section class="s-canvas"></section>
    <div class="s-toast" role="status" hidden></div></div><div class="s-status"></div></div></div></section>`
  const host=el.firstElementChild,q=k=>host.querySelector(k)
  const ds=q('.ds'),tree=q('.s-tree'),editor=q('.s-editor'),stage=q('.s-canvas')
  const versions=versionNotice(view,editor)
  const previous=drafts.get(v)
  const cached=previous && same(previous.origin,origin) && same(previous.baseline,baseline)?previous:null
  const camera=cached?.camera||{}
  const model={frame:mesh.frame,points:mesh.points,triangles:mesh.triangles,fields:[],supports:{}}
  const panelDefault=baseline?'run':'root'
  let s,d,initial,panel=panelDefault,sets=[],folded=new Set(),pool=false,hover=0,body=false,hidden=false
  let drawer='tree',showTree=true,showEditor=true,timer,poolPage=0,flash=0
  const picking=()=>!!d?.ids
  const alive=()=>!disposed && host.isConnected
  function requireVersion() {
    if (!alive() || owner!==view.s || (node && view.node(node.id)!==node) || node?.stepMesh!==record ||
      record.selected!==version || record.versions[version]!==v || !same(origin,identity(record,v,view.session.workspace)) ||
      !same(baseline,v.statics)) throw Error('工程、网格或已应用工况已变化，请重新打开工作页。')
  }
  function editable() {
    requireVersion()
    exclusive(v)
    if (!candidate) throw Error('当前网格尚未通过核对。')
  }
  function notify(text,bad=false) {
    const toast=q('.s-toast')
    clearTimeout(timer)
    toast.hidden=false
    toast.classList.toggle('bad',bad)
    toast.textContent=text
    timer=setTimeout(()=>toast.hidden=true,3600)
  }
  function error(message) {
    const msg=q('.s-error')
    if (msg && !ds.classList.contains('no-editor')) {
      msg.textContent=message
      msg.hidden=false
    } else notify(message,true)
  }
  const faceAt=t=>mesh.elementFaces[Math.floor(t/mesh.trianglesPerSide)]?.cadId||0
  const viewport=mountViewport(view,stage,camera,{bounds:mesh.bounds,frame:mesh.frame,overlay:labels,
    pick:t=>choose(faceAt(t)),objects:()=>togglePool(),
    hover:t=>{
      const next=faceAt(t)
      if (hover!==next) {hover=next;paint()}
    }})
  const side=q('.s-side')
  stage.querySelector('.vs-render').insertAdjacentHTML('afterend','<div class="vs-glyphs" aria-hidden="true"></div>')
  const glyphs=q('.vs-glyphs')
  // 仅为每个参与体的重力方向标注定位。实际分布力按单元体积积分。
  const centers=new Map()
  for (const f of mesh.faces) {
    if (!centers.has(f.body)) centers.set(f.body,[0,0,0,0])
    const sum=centers.get(f.body)
    for (const i of f.nodes) {
      for (let k=0;k<3;k++) sum[k]+=mesh.points[i][k+1]
      sum[3]++
    }
  }
  for (const [id,sum] of centers) centers.set(id,sum.slice(0,3).map(x=>x/sum[3]))
  function labels(project) {
    if (!s || hidden || body || camera.cut) {glyphs.replaceChildren();return}
    const selected=d?.type==='support'?d.ids:s.support_faces
    const loads=[...s.loads]
    if (d?.type==='load') loads[d.index===-1?loads.length:d.index]=loadOf(d)
    const occupied=[],html=[],w=stage.clientWidth,h=stage.clientHeight
    function mark(id,title,dir,load=false,center=faces.get(id)?.center_mm) {
      if (!center || occupied.length>=12) return
      const [x,y]=project([0,...center])
      if (x<0 || x>w || y<0 || y>h) return
      const sx=Math.max(34,Math.min(w-34,x))
      let sy=y-45
      while (occupied.some(([a,b])=>Math.abs(a-sx)<75 && Math.abs(b-sy)<22)) sy-=23
      if (sy>=0) {
        occupied.push([sx,sy])
        html.push(`<span class="${load?'vs-load':''}" style="left:${sx}px;top:${sy}px">${title}${id?' · F'+id:''}</span>`)
      }
      if (!vector(dir) || !Math.hypot(...dir)) return
      const [a,b]=project([0,...center.map((x,i)=>x+dir[i])])
      const n=Math.hypot(a-x,b-y)
      if (n<1e-8) return
      const angle=180*Math.atan2(b-y,a-x)/Math.PI
      html.push(`<svg width="1" height="1" style="left:${x}px;top:${y}px"><g transform="rotate(${angle})">
        <path d="M-32 0 H-4" stroke="white" stroke-width="4"/><path d="M-32 0 H-4" stroke="#c45100" stroke-width="2.5"/>
        <path d="M0 0 L-10 -5 L-9 5Z" fill="#c45100"/></g></svg>`)
    }
    for (const id of selected) mark(id,'固定')
    const gravity=d?.type==='model'?gravityOf(d):s.gravity
    if (gravity && !gravityError(gravity)) {
      const dir=gravityDirection(gravity)
      for (const [id,center] of centers) mark(null,'重力 · 体 '+id,dir,true,center)
    }
    for (const [i,l] of loads.entries()) for (const id of l.faces) {
      const pressure=l.kind==='pressure'
      mark(id,(l.kind?loadName(l):'载荷')+(i+1),pressure?faces.get(id).inward:l.force_n,true)
    }
    glyphs.innerHTML=html.join('')
  }
  function paint() {
    if (!s) return
    const marks=new Uint8Array(mesh.triangles.length)
    const fixed=new Set(d?.type==='support'?d.ids:s.support_faces)
    const loads=new Set(s.loads.flatMap((l,i)=>d?.type==='load'&&d.index===i?[]:l.faces))
    if (d?.type==='load') d.ids.forEach(id=>loads.add(id))
    for (const f of mesh.elementFaces) {
      const id=f.cadId
      const tint=hover===id||flash===id?3:body?(body===true || body===f.body?2:0):fixed.has(id)?2:loads.has(id)?1:0
      if (tint) marks.fill(tint,f.firstTriangle,f.firstTriangle+mesh.trianglesPerSide)
    }
    viewport.tip.textContent=hover?`实体 ${faces.get(hover)?.body} · F${hover} · ${fmt(faces.get(hover)?.area_mm2)} mm² · ${faces.get(hover)?.node_count} 节点`:
      hidden?'模型已隐藏':body===true?'全部参与体':body?'赋材范围 · 实体 '+body:picking()?'点击面添加或移除 · 拖动旋转':'蓝色 · 固定支承　橙色 · 载荷'
    q('.vs-render').hidden=hidden
    viewport.update(model,marks)
  }
  function showFace(id) {
    const f=faces.get(id)
    if (!f) return
    hidden=body=false
    flash=id
    if (Math.hypot(...f.inward)>1e-9) viewport.focus(f.inward.map(x=>-x))
    paint()
  }
  function choose(id,onlyAdd=false) {
    if (!faces.has(id) || busy) return
    if (d?.type==='material') return selectBody(faces.get(id).body)
    if (!picking()) {showFace(id);notify('已定位面 '+id+'。请打开支承或载荷设置后指派。');return}
    if (d.ids.includes(id)) {
      if (!onlyAdd) d.ids=d.ids.filter(i=>i!==id)
    } else d.ids.push(id)
    changed()
    render()
  }
  function showPool() {
    side.hidden=!pool
    if (!pool) return
    const scroll=side.querySelector('.s-pool')?.scrollTop||0
    const size=80,last=Math.ceil(faces.size/size)-1
    const rows=[...faces.values()].slice(poolPage*size,(poolPage+1)*size)
    side.innerHTML=`<div class="s-eh"><b>${picking()?'指派 · 作用面':'模型对象'} · ${faces.size}</b>
    ${btn('close-pool','','x','','关闭列表')}</div><div class="s-pool">${rows.map(f=>`<div class="vs-face">
      <button class="s-btn ${d?.ids?.includes(f.id)?'on':''}" data-face="${f.id}" aria-pressed="${!!d?.ids?.includes(f.id)}">
      <span>实体 ${f.body} · F${f.id} · ${esc(f.kind)} · ${fmt(f.area_mm2)} mm²<br>${f.center_mm.map(fmt).join(' / ')} mm</span></button>
      ${btn('focus-'+f.id,'','scan','','定位面 '+f.id)}</div>`).join('')}</div>
      ${last>0?`<div class="s-foot">${btn('prev','上一页')}${poolPage+1}/${last+1}${btn('next','下一页')}</div>`:''}`
    side.querySelector('.s-pool').scrollTop=scroll
  }
  function togglePool() {
    if (!s) return
    pool=!pool
    if (ds.classList.contains('s-compact')) {drawer=pool?'':d?'editor':'tree';layout()}
    showPool()
  }
  function issues() {
    const out=[]
    try {editable()} catch(e) {out.push(['mesh',e.message])}
    out.push(...materialIssues(s,candidate.bodies))
    for (const body of candidate.bodies) {
      if (!s.support_faces.some(id=>faces.get(id).body===body)) out.push(['support','实体 '+body+' · 请指定固定支承面。'])
    }
    if (!s.loads.length && !s.gravity) out.push(['add-load',v4?'请添加合力、压力或在物理模型中启用重力。':'请添加合力或压力。'])
    for (const [i,l] of s.loads.entries()) {
      const id=l.faces.find(x=>s.support_faces.includes(x))
      if (id) out.push(['load-'+i,`载荷 ${i+1} 与固定支承重复使用面 ${id}。`])
    }
    return out
  }
  function layout() {
    const wide=ds.clientWidth>830
    ds.classList.toggle('s-narrow',!wide)
    ds.classList.toggle('s-compact',ds.clientWidth<630)
    ds.classList.toggle('no-tree',wide?!showTree:drawer!=='tree')
    ds.classList.toggle('no-editor',wide?!showEditor:drawer!=='editor')
  }
  function nav(problems) {
    const old=tree.scrollTop
    const r=(id,name,icon,opts={})=>row(id,name,icon,{current:panel===id,...opts})
    const status=id=>problems.some(([k])=>k===id)?'bad':'good'
    const group=(id,title,icon,sub,add)=>r(id,title,icon,{depth:1,fold:folded.has(id),sub,add})
    tree.innerHTML=`<div class="s-tit">${ico('box')}几何模型 <small>${rev}</small>${btn('hide','',hidden?'eye-off':'eye','','显示或隐藏几何')}</div>
      ${r('geometry',name,'box',{sub:v.solids+' 体'})}
      <div class="s-tit">${ico('activity')}仿真分析</div>
      ${r('root','静力分析','activity',{fold:folded.has('root')})}
      ${folded.has('root')?'':[
        r('coordinates','局部坐标系','axis-3d',{depth:1,sub:'仅全局'}),
        r('contacts','接触','link',{depth:1,sub:'不适用'}),
        r('connectors','连接器','link-2',{depth:1,sub:v.connectors?.length||'0'}),
        r('element','单元技术','box',{depth:1,status:'good',sub:v.element_type}),
        r('model','物理模型','settings-2',{depth:1,status:status('model'),sub:s.gravity?'重力':'线弹性'}),
        group('materials','材料','layers',s.materials.length+'/'+v.solids,'open:material'),
        folded.has('materials')?'':candidate.bodies.map(id=>{
          const m=assigned(s,id),key='material-'+id
          return r(key,m?m.name||m.source:'未赋材','layers',{depth:2,status:status(key),sub:'实体 '+id})
        }).join(''),
        group('bc','边界条件','anchor',String(s.loads.length+Number(!!s.support_faces.length)),'open:add-load'),
        folded.has('bc')?'':r('support','固定支承','anchor',{depth:2,status:status('support'),sub:s.support_faces.length+' 面'})+
          s.loads.map((l,i)=>r('load-'+i,loadName(l)+' '+(i+1),'arrow-down',{depth:2,status:status('load-'+i),sub:l.faces.length+' 面'})).join('')+
          r('add-load','添加载荷','plus',{depth:2,status:!s.loads.length&&!s.gravity?'bad':''}),
        r('solver','数值设置','cpu',{depth:1,status:'good'}),
        r('control','仿真控制','settings-2',{depth:1,status:'good'}),
        group('outputs','结果控制','chart-column','1'),
        folded.has('outputs')?'':r('output','解场 1','chart-column',{depth:2,status:'good'}),
        r('mesh','网格','grid-3x3',{depth:1,status:status('mesh'),sub:rev+' · '+v.element_type}),
        r('versions','网格版本','layers',{depth:2,sub:record.versions.length}),
        r('quality','质量与收敛','list-checks',{depth:2})
      ].join('')}
      ${r('input','输入文件','file-text')}
      <div class="s-tit">${ico('play')}仿真运行</div>
      ${r('run','预检查与运行','list-checks',{status:problems.length?'bad':verified?'good':'wait',sub:problems.length?problems.length+' 项':verified?'已复核':'待复核'})}
      ${r('results','已存结果','history')}`
    tree.scrollTop=old
    tree.querySelectorAll('[data-item] .s-label').forEach(b=>{
      if (!b.dataset.s.startsWith('material-') && b.dataset.s!=='model') b.dataset.s='open:'+b.dataset.s
    })
    q('.s-status').innerHTML=`<span>${rev} · ${v.nodes} 节点 · ${v.elements} 单元 · ${picking()?d.ids.length+' 面已选':'全局 XYZ'}</span>
      <span data-edit-status>${dirty()?'有未应用的更改':verified?'已复核 · 可预检查':same(asSettings(s),baseline)?'已保存 · 需重新复核':'工作页草稿 · 复核后保存'}　拖动旋转 · Ctrl 拖动平移 · 滚轮缩放</span>`
  }

  const clearButton=()=>(window.__VE_TAURI__ && s && modified()?
    '<button class="s-btn" data-s="discard-work">放弃工作页草稿</button>':'')+
    (baseline!=null?'<button class="s-btn danger" data-clear-statics>删除已应用静力条件</button>':'')
  let records=[],recordNote='',recordRequest=0
  const jobs=()=>records.filter(j=>j.mesh_id===v.mesh_id &&
    j.status==='completed' && j.run_id && j.results && baseline && same(j.model?.settings,{...baseline,confirmed:true}))
  async function loadRecords() {
    const token=++recordRequest
    const active=()=>token===recordRequest && alive() && panel==='results'
    records=[]
    recordNote='正在核验本版运行与原始输出…'
    try {
      const list=await view.tickets.staticJobs(v.mesh_id,active)
      if (!active()) return
      requireVersion()
      records=list
      recordNote=''
    } catch (e) {
      if (!active()) return
      recordNote='无法核验本版运行。'+e.message
    }
    render()
  }
  function runContent(problems) {
    const ok=!problems.length
    const ids=s.loads.flatMap(l=>l.faces)
    const repeated=new Set(ids).size!==ids.length
    return section('预检查与运行','求解　/　Preflight',`
      ${problems.map(([id,msg])=>`<button class="s-issue" data-s="open:${id}"><b>定位问题</b><span>${esc(msg)}</span>${ico('chevron-right')}</button>`).join('')}
      ${coverage(s)}
      ${repeated?'<div class="s-note warn">多组载荷在同一面叠加，请核对是否符合预期。</div>':''}
      ${ok?kv('总合力 XYZ · N',totalForce(s,faces).map(fmt).join(' / '))+kv('约束自由度',3*faceSelection(mesh,s.support_faces).nodes.length):''}
      <div class="s-note">${rev} · ${v.element_type} · ${v.nodes} 节点<br>${esc(v.mesh_id)}
      <br>各向同性线弹性 · 小变形 · 全局坐标 · 独立实体，不含接触或连接器。</div>
      ${verified?'<div class="s-note info">已应用并复核。预检查将冻结当前条件，确认运行后才提交。</div>':
        `<label class="vs-review"><input type="checkbox" name="reviewed" ${ok?'':'disabled'}>已逐体核对材料、温度、支承、加载范围、载荷值与方向</label>`}
      ${clearButton()}`,false,`<button class="s-btn" data-validate-statics disabled>应用并保存</button>
      <button class="s-btn primary" data-preflight-statics ${verified && ok?'':'disabled'}>预检查</button>`)
  }
  function content(problems) {
    if (d) return edit(d,sets,s,candidate.bodies)
    switch (panel) {
      case 'geometry':return section('几何输入','几何处理　/　Geometry',
        kv('STEP',name)+kv('源单位',v.source_unit)+kv('参与体',candidate.bodies.map(id=>'实体 '+id).join('、'))+
        kv('包围盒 · mm',mesh.bounds.slice(3).map((x,i)=>fmt(x-mesh.bounds[i])).join(' × '))+
        kv('实体体积 · mm³',fmt(v.volume_mm3))+kv('STEP SHA-256',origin[0])+btn('body','高亮参与体','box')+
        btn('go-mesh','返回网格页','arrow-left'))
      case 'coordinates':return section('坐标系','前处理　/　Coordinates',
        kv('合力分量','全局 X / Y / Z')+kv('正压力','各离散三角面内法线')+
        '<p class="s-hint">本工况仅支持全局分量，不支持局部坐标系。旋转视口不会改变载荷方向。</p>')
      case 'contacts':return section('接触','前处理　/　Contacts',
        kv('参与体',candidate.bodies.map(id=>'实体 '+id).join('、'))+'<p class="s-hint">独立实体分别支承，不传递接触力。此工况不支持相贴、穿透、绑定或自接触。</p>')
      case 'connectors':return section('连接器','前处理　/　Connectors',
        kv('本版连接器',v.connectors?.length??0)+(Array.isArray(v.connectors)?v.connectors:[]).map(c=>kv(c?.name||c?.id,c?.enabled?'已启用':'已停用')).join('')+
        '<p class="s-note">启用连接器会阻止本工况应用及运行。请回网格页核对或选择连接器静力。</p>'+btn('go-mesh','返回网格页','arrow-left'))
      case 'element':return section('单元技术','前处理　/　Element technology',
        kv('单元族','三维实体四面体')+kv('类型',v.element_type)+kv('插值阶次',v.element_type==='C3D10'?'二次 · 直边':'一次')+
        kv('每侧节点',v.element_type==='C3D10'?6:3)+'<div class="s-note">网格由原 STEP 生成。切换单元阶次须另建版本，弯曲问题建议检查二次网格收敛。</div>'+btn('open:mesh','网格设置','grid-3x3'))
      case 'model':return section('物理模型','前处理　/　Physics',
        kv('运动学','小变形')+kv('材料模型','各向同性线弹性')+kv('重力','本机服务不支持')+
        kv('边界条件','固定 XYZ、面合力与压力')+btn('open:material','材料','layers')+btn('open:bc','边界条件','anchor'))
      case 'solver':return section('数值设置','前处理　/　Numerics',
        kv('目标求解器','CalculiX 2.24')+kv('分析方法','静态 · 线性')+kv('单位制','mm · N · MPa')+
        '<div class="s-note">本机静力适配器限定单步线性静力，不接受自定义关键字。输入只由已复核的条件和本版网格生成。</div>'+btn('open:input','输入文件','file-text'))
      case 'control':return section('仿真控制','前处理　/　Simulation control',
        kv('分析步','1 · STATIC')+kv('增量','1')+kv('加载','由零线性加载至指定值')+kv('反力平衡误差上限','0.1 %')+
        btn('open:run','预检查与运行','list-checks'))
      case 'input':return section('输入文件','求解　/　Input',
        kv('STEP SHA-256',origin[0])+kv('网格 SHA-256',origin[2])+kv('面映射 SHA-256',origin[3])+kv('候选 SHA-256',candidate.candidate_sha256)+
        '<p class="s-hint">原生输入由本机服务在预检查时冻结。已完成运行的输入快照可在结果页下载。</p>'+btn('open:run','核对输入','list-checks'))
      case 'versions':return section('网格版本','网格　/　Versions',record.versions.map((x,i)=>
        kv('M'+(i+1)+(x===v?' · 当前':''),x.element_type+' · '+fmt(x.size_mm)+' mm · '+x.elements+' 单元')).join('')+
        '<p class="s-hint">选区与条件按网格版本隔离。请从网格页切换版本。</p>'+btn('go-mesh','返回网格页','arrow-left'))
      case 'quality':
      case 'mesh':return section('网格版本','网格　/　Mesh',kv('版本',rev)+kv('网格工具','Gmsh '+v.gmsh_version)+
        kv('单元技术',v.element_type)+kv('尺寸 · mm',fmt(v.size_mm))+kv('节点',v.nodes)+kv('单元',v.elements)+
        kv(v.quality_metric+' 最小值',fmt(v.min_quality))+kv('最低质量单元',v.worst_element)+
        kv('网格体积 · mm³',fmt(v.mesh_volume_mm3))+kv('网格 SHA-256',origin[2])+kv('面映射 SHA-256',origin[3])+
        '<p class="s-hint">网格仅在此版本有效。收敛需另行比较同工况、同区域的多档网格结果。</p>'+btn('go-mesh','返回网格页','arrow-left')+clearButton())
      case 'bc':return section('边界条件','前处理　/　Boundary conditions',
        item('open:support','固定支承',s.support_faces.length+' 面','anchor')+
        s.loads.map((l,i)=>item('open:load-'+i,loadName(l)+' '+(i+1),l.faces.length+' 面')).join('')+
        btn('open:add-load','添加载荷','plus'))
      case 'guide':return section('参数参考','参考　/　静力分析',`
        <h4>材料</h4><p>输入弹性模量 E（100 至 10⁶ MPa）和泊松比 ν（0 至 0.45）。1 GPa 等于 1000 MPa。</p>
        ${v4?'<h4>温度与重力</h4><p>温度曲线按统一摄氏温度分段线性插值，不外推。温度仅用于取值，不产生热应变。重力等于密度（kg/m³）× 网格体积（mm³）× 10⁻⁹ × 有符号加速度（m/s²）× 归一化方向。</p>':''}
        <h4>固定与加载</h4><p>固定所选面全部节点的三个平移自由度。合力为每组面共同承担的 XYZ 向量，幅值 10⁻⁶ 至 10⁹ N。
        正压力按内法线施加，范围 10⁻⁹ 至 10⁶ MPa。不同组可叠加。</p>
        <h4>离散与判读</h4><p>面载按面积积分。直边二次三角面上，均布面载的等效节点力施加于中间节点。
        应力为节点平均值，请避开固定边缘的局部奇异性并复核收敛。</p>
        <p class="s-hint">Ctrl + Enter 应用当前栏，Esc 取消。作业确认在整体验证和预检查之后。</p>`)
      case 'outputs':
      case 'output':return section('结果控制','前处理　/　Result control',
        kv('位移 U','节点 · mm')+kv('应力 S','外推后节点平均 · MPa')+kv('等效应力','节点 Mises · MPa')+
        kv('支反力 RF','固定端合计 · N')+kv('应变能','线性加载 · J')+btn('open:results','查看本版运行','history'))
      case 'results':return section('已存结果','后处理　/　本版网格',`
        <p class="s-hint">只读回看各次运行，条件以当次冻结输入为准。</p>
        ${jobs().map(j=>`<div class="s-record"><div class="s-path">${esc(j.run_id)}</div>
        ${kv('位移峰值 · mm',fmt(j.results.max_displacement_mm))}${kv('Mises · MPa',fmt(j.results.max_mises_mpa))}
        <button class="s-btn primary" data-result-job="${esc(j.job_id)}">打开结果云图</button></div>`).join('')||
        '<p>'+esc(recordNote||'尚未找到本版可核验的实算。请在作业中检查状态。')+'</p>'}${btn('refresh','刷新','refresh-cw')}${btn('queue','本机作业','list-checks')}`)
      case 'run':return runContent(problems)
      default:return section('静力分析','分析设置　/　Analysis',
        kv('分析对象',name+' · '+rev)+kv('求解器','CalculiX 2.24')+kv('分析步','线性静力 · 小变形')+kv('坐标系','全局 XYZ')+kv('单位制','mm · N · MPa')+
        '<div class="s-note">各实体独立，须分别赋材和固定。不含接触、连接器、大变形或材料非线性。</div>'+
        coverage(s)+btn('open:add-load','添加载荷','plus')+
        '<p class="s-hint">各栏应用到工作页草稿，整体验证后保存到当前网格版本。</p>'+clearButton(),
        false,btn('open:run','预检查与运行','list-checks','primary'))
    }
  }
  function render(reset=false) {
    if (reset && panel==='results') void loadRecords()
    const scroll=reset?0:q('.s-scroll')?.scrollTop||0
    const problems=issues()
    nav(problems)
    editor.innerHTML=content(problems)
    versions.display()
    q('.s-scroll').scrollTop=scroll
    if (reset) tree.querySelector('.s-row.on')?.scrollIntoView({block:'nearest'})
    host.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('is-on',b.dataset.mode===modeOf(panel)))
    layout()
    showPool()
    paint()
  }
  const dirty=()=>!same(initial,d)
  // 面板“应用”只改变 s。整体验证写入 v.statics 后，退出时由宿主统一 flush。
  // 相机、折叠状态、会话选集和确认勾选不属于工程条件。
  const original=()=>baseline??{mesh_id:v.mesh_id,candidate_sha256:candidate.candidate_sha256,support_faces:[],loads:[]}
  const modified=()=>dirty() || !same(asSettings(s),asSettings(asDraft(original())))
  function changed() {
    verified=null
    revision++
    flash=0
    if (d && dirty()) q('[data-edit-status]').textContent='有未应用的更改'
  }
  async function ask(message,accept,input=false) {
    const epoch=revision,draft=d,work=s,tab=panel
    try {
      const answer=await askUser(host,message,input)
      if (answer===false || answer==null || !alive()) return false
      requireVersion()
      if (busy || revision!==epoch || draft!==d || work!==s || panel!==tab)
        throw Error('工作页已变化，请重新核对。')
      accept(answer)
      return true
    } catch (e) {
      if (alive()) error(e.message)
      return false
    }
  }
  function switchPanel(id,after) {
    const change=()=>{open(id);after?.()}
    if (dirty()) return ask('放弃本栏尚未应用的编辑？其他已应用到工作页的条件保留。',change)
    change()
    return true
  }
  function open(id) {
    if (id==='materials' || id==='material') id='material-'+materialTarget()
    q('.s-toast').hidden=true
    panel=id
    pool=hidden=false
    flash=0
    showEditor=true
    drawer='editor'
    body=panel.startsWith('material-')?Number(panel.slice(9)):false
    initial=body?materialDraft(body,assigned(s,body),multi):panel==='model' && v4?physicsDraft(s):startDraft(panel,s)
    d=copy(initial)
    if (panel==='mesh') camera.wire=true
    if (panel!=='root') folded.delete('root')
    if (d && d.type!=='model') folded.delete(body?'materials':'bc')
    render(true)
    if (body) void versions.refresh(d.source)
  }
  function selectBody(id) {
    if (d.body===id || !candidate.bodies.includes(id)) return
    const draft=dirty()?d:null
    const change=()=>{
      open('material-'+id)
      if (draft) {
        d={...draft,body:id}
        changed()
        render()
      }
    }
    if (!draft || !assigned(s,id)) return change()
    const field=editor.querySelector('[name=body]')
    if (field) field.value=String(d.body)
    return ask('实体 '+id+' 已赋材。将当前草稿改指派到该实体？应用后会替换原材料。',change)
  }
  function apply(remove=false) {
    editable()
    if (!d) return
    if (!remove && [...editor.querySelectorAll('input')].some(input=>input.validity.badInput))
      throw Error('请核对数值格式，选填列不使用时须留空。')
    const fixed=d.type==='support'
    if (remove) {
      if (d.type==='material') {
        s.materials=s.materials.filter(m=>m.body!==d.body)
        if (!hasCurve(s)) delete s.temperature_c
      } else if (fixed) s.support_faces=[]
      else s.loads.splice(d.index,1)
    } else if (d.type==='material') {
      const m=materialOf(d),msg=materialError(m,!multi)
      if (msg) throw Error(msg)
      if (!candidate.bodies.includes(m.body)) throw Error('指派实体不属于当前网格。')
      s.materials=[...s.materials.filter(x=>x.body!==m.body),m].sort((a,b)=>a.body-b.body)
      if (!hasCurve(s)) delete s.temperature_c
    } else if (d.type==='model') {
      applyPhysics(s,d)
    } else if (fixed) {
      const msg=faceError(d.ids,faces)
      if (msg) throw Error(msg)
      s.support_faces=[...d.ids]
    } else {
      const load=loadOf(d),msg=loadError(load,faces)
      if (msg) throw Error(msg)
      if (d.index<0 && s.loads.length>=64) throw Error('最多可定义 64 组载荷。')
      s.loads[d.index<0?s.loads.length:d.index]=load
    }
    changed()
    open('root')
    notify('已应用到工作页，请在预检查中复核并保存。')
  }
  async function check(preflight) {
    editable()
    if (panel!=='run'||issues().length || busy) return
    if (!preflight && !q('[name=reviewed]')?.checked) return
    if (preflight && !verified) throw Error('请重新复核条件。')
    const settings=copy(asSettings(s)),spec={...settings,confirmed:true},epoch=revision
    checkSaved(settings,candidate,faces)
    function requireCurrent() {
      editable()
      if (epoch!==revision || dirty() || !same(spec,{...asSettings(s),confirmed:true}) ||
        (preflight && (!same(verified,s) || !same(v.statics,settings)))) throw Error('工况变化或复核已失效，请重新复核。')
    }
    busy=host.inert=true
    try {
      requireCurrent()
      if (!preflight) {
        await validateSettings(view,'statics',spec)
        requireCurrent()
        v.statics=copy(settings)
        baseline=copy(settings)
        view.save()
        verified=copy(s)
        render()
        notify('本版静力条件已应用，运行确认不会保存。')
      } else {
        if (!await view.session.flush()) throw Error('保存设置失败，请重试。')
        requireCurrent()
        const model=await view.tickets.mechanics('statics','/preflight',spec)
        requireCurrent()
        checkFrozen(v,mesh,candidate,faces,spec,model)
        const snapshot=copy(model)
        view.tickets.confirmMechanics('statics',model,()=>{
          try {
            requireCurrent()
            if (!same(model,snapshot)) throw Error('冻结输入已变化。')
          } catch(e) {
            verified=null
            if (alive()) render()
            throw e
          }
        })
      }
    } catch(e) {
      verified=null
      if (alive()) {render();error(e.message)}
    } finally {
      busy=host.inert=false
    }
  }

  function resetWork(prior) {
    s=asDraft(copy(prior?.s??original()))
    sets=prior?.sets??(v.support?.sets||[]).filter(set=>!faceError(set.ids,faces)).map(set=>copy(set))
    folded=new Set(prior?.folded)
    panel=prior?.panel??(baseline?'run':'root')
    d=prior?.d??null
    initial=prior?.initial??null
    drawer=d?'editor':'tree'
    showEditor=showTree=true
    body=d?.type==='material'?d.body:false
    verified=null
    pool=hidden=false
    render(true)
    editing.set(v,modified)
    if (body) void versions.refresh(d.source)
  }
  function clear() {
    requireVersion()
    if (baseline==null) return
    return ask('删除此网格版本已应用的静力条件并清空本页草稿？原始 STEP、网格与历史运行保留。',()=>{
      changed()
      delete v.statics
      baseline=undefined
      drafts.delete(v)
      view.save()
      if (candidate) resetWork()
      else void load()
    })
  }
  function cancel() {
    if (pool) return togglePool()
    const discard=()=>{discardEdit();render()}
    if (dirty()) return ask('放弃当前编辑？已应用的配置不受影响。',discard)
    discard()
  }
  function discardEdit() {
    d=initial=null
    panel='root'
    body=false
    flash=0
    showEditor=false
    drawer=''
  }
  function addSet() {
    if (!d?.ids?.length) throw Error('请先选择作用面。')
    return ask('命名选集 · 本版工作页会话',name=>{
      if (!name.trim() || [...name.trim()].length>48 || /[<>\p{Cc}]/u.test(name) || sets.some(x=>x.name===name.trim()))
        throw Error('请输入 1–48 字的不重复名称，不得含控制字符或尖括号。')
      sets.push({name:name.trim(),ids:[...d.ids]})
      render()
    },true)
  }
  function action(k) {
    if (busy) return
    if (k==='go-mesh') return view.open('stepMesh',node.id)
    if (k==='clear') return clear()
    if (k==='discard-work' && s && modified()) return ask(discardMessage,()=>{
      drafts.delete(v)
      transfers.delete(v)
      changed()
      resetWork()
    })
    if (k==='reload') return void load()
    if (k==='queue') return view.jobs()
    if (!s) return
    if (k==='tree' || k==='panel') {
      if (ds.clientWidth>830) {
        if (k==='tree') showTree=!showTree
        else showEditor=!showEditor
      } else {
        const next=k==='tree'?'tree':'editor'
        drawer=drawer===next?'':next
        pool=false
        showPool()
      }
      layout()
    } else if (k==='cancel') cancel()
    else if (k==='apply' || k==='accept') apply()
    else if (k==='delete') return ask('从当前工作页移除此条件？已冻结输入不变。',()=>apply(true))
    else if (k==='reset') {d=copy(initial);changed();render()}
    else if (k==='hide') {hidden=!hidden;render()}
    else if (k==='body') {body=body?false:d?.body??true;hidden=false;paint()}
    else if (k==='empty') {d.ids=[];changed();render()}
    else if (k==='name') addSet()
    else if (k==='copy-load') {d.index=-1;initial=startDraft('add-load',s);panel='add-load';changed();render()}
    else if (k==='objects' || k==='pick' || k==='close-pool') togglePool()
    else if (k==='prev'||k==='next') {poolPage=Math.max(0,Math.min(Math.ceil(faces.size/80)-1,poolPage+(k==='prev'?-1:1)));showPool()}
    else if (k.startsWith('fold-')) {
      const id=k.slice(5)
      if (folded.has(id)) folded.delete(id)
      else folded.add(id)
      nav(issues())
    } else if (k.startsWith('focus-')) showFace(+k.slice(6))
    else if (k.startsWith('remove-')) choose(+k.slice(7))
    else if (k==='library' || k==='choose-material') {
      const badNumber=[...editor.querySelectorAll('input')].some(input=>input.validity.badInput)
      const current=d?.type==='material'?(badNumber?undefined:materialOf(d)):assigned(s,materialTarget())
      library(view,current,m=>{
        requireVersion()
        const use=()=>{
          d=materialDraft(d.body,m,multi)
          body=d.body
          hidden=false
          drawer='editor'
          showEditor=true
          changed()
          render(true)
        }
        if (d?.type!=='material') return switchPanel('material',use)
        use()
      },!multi,requireVersion,versions.update)
    } else if (k==='curve-add' || k.startsWith('curve-remove-')) {
      if (k==='curve-add') d.curve.push({})
      else d.curve.splice(Number(k.slice(13)),1)
      editedMaterial()
      changed()
      render()
      if (k==='curve-add') q('[name=curve_'+(d.curve.length-1)+'_temperature_c]').focus()
    }
    else if (k==='refresh') render(true)
    else if (k==='preflight' || k==='validate') void check(k==='preflight').catch(e=>error(e.message))
    else switchPanel(k==='version'?'mesh':k.replace(/^open:/,''))
  }
  host.onclick=e=>{
    const b=e.target.closest('button')
    if (!b || b.disabled || busy || b.dataset.tool) return
    const a=b.dataset
    try {
      if (a.face) choose(+a.face)
      else if (a.resultJob) {
        requireVersion()
        const j=jobs().find(j=>j.job_id===a.resultJob)
        if (!j) throw Error('运行不可用，请刷新记录。')
        view.open('staticResult',j.job_id+'~'+j.run_id)
      } else if (a.mode) action(startPanel[a.mode])
      else if (a.s) action(a.s)
      else if ('validateStatics' in a) action('validate')
      else if ('preflightStatics' in a) action('preflight')
      else if ('clearStatics' in a) action('clear')
    } catch(err) {error(err.message)}
  }
  function editedMaterial() {
    if (d.source==='已存工程参数' || d.source==='自定义') d.source='自定义'
    else if (!d.source.endsWith(' · 已编辑')) d.source+=' · 已编辑'
    q('[data-material-source] b').textContent=d.source
  }
  editor.oninput=e=>{
    const {name,value}=e.target
    if (name==='reviewed') {
      q('[data-validate-statics]').disabled=!e.target.checked || !!issues().length
      if (issues().length) render()
    } else if (d && name==='face' && value) choose(+value,true)
    else if (d && name==='recall' && value!=='') {
      d.ids=[...new Set([...d.ids,...sets[+value].ids])]
      changed()
      render()
    } else if (d?.type==='material' && name==='body') selectBody(Number(value))
    else if (d?.type==='material' && name.startsWith('curve_')) {
      const [,i,key]=name.match(/^curve_(\d+)_(.+)$/)
      d.curve[i][key]=value
      editedMaterial()
      changed()
      q('.s-error').hidden=true
    } else if (d && Object.hasOwn(d,name)) {
      d[name]=value
      if (d.type==='material') editedMaterial()
      changed()
      q('.s-error').hidden=true
      if (['kind','material_mode','gravity_mode'].includes(name)) render()
      else if (d.type==='load' || d.type==='model') labels(viewport.project)
    }
  }
  host.onkeydown=e=>{
    if (busy || e.isComposing || e.repeat || !s) return
    const applyKey=(e.ctrlKey||e.metaKey) && e.key==='Enter' && d
    if (applyKey || e.key==='Escape') {
      e.preventDefault()
      e.stopPropagation()
      try {action(applyKey?'apply':'cancel')} catch(err) {error(err.message)}
    }
  }
  const size=new ResizeObserver(layout)
  size.observe(ds)
  async function load() {
    busy=true
    editor.innerHTML=section('静力分析','几何输入','正在核对网格与面映射…')
    try {
      requireVersion()
      if (!v4 && (multi || baseline?.materials)) throw Error('本机服务不支持逐体赋材、温度曲线或重力，请更新后重试。')
      if (!Number.isSafeInteger(v.solids) || v.solids<1 || !['C3D4','C3D10'].includes(v.element_type) || !origin.slice(0,4).every(digest) ||
          mesh.points.length!==v.nodes || !mesh.faces.length) throw Error('请打开具有完整面映射的 STEP 网格。')
      const c=await view.tickets.mechanics('statics','/candidates',{mesh_id:v.mesh_id})
      requireVersion()
      faces.clear()
      for (const [id,f] of candidateFaces(c,v,mesh)) faces.set(id,f)
      candidate=c
      if (baseline!=null) checkSaved(baseline,c,faces)
      const transfer=transfers.get(v)
      if (transfer) {
        transfers.delete(v)
        exclusive(v)
        if (baseline) throw Error('目标已有条件，请重新核对。')
        checkSaved(transfer,c,faces)
        resetWork({s:transfer,panel:'run'})
        notify('已带入映射草稿。请核对后再应用。')
      } else resetWork(cached && drafts.get(v)===cached && same(cached.baseline,baseline) &&
        cached.s.candidate_sha256===c.candidate_sha256?cached:null)
      viewport.rebuild()
    } catch(e) {
      if (!alive()) return
      editing.delete(v)
      s=null
      drawer='editor'
      layout()
      editor.innerHTML=section('静力分析','网格核对',`<div role="alert" class="s-note warn">${esc(e.message)}</div>
        ${btn('reload','重新检查','refresh-cw')}${btn('go-mesh','返回网格页','arrow-left')}${clearButton()}`)
      offerDiscard(view,editor,node)
    } finally {busy=false}
  }
  el._staticDraft={dirty,discard:discardEdit}
  void load()
  return watchMount(host,()=>{
    disposed=true
    delete el._staticDraft
    if (editing.get(v)===modified) editing.delete(v)
    if (s && same(baseline,v.statics)) drafts.set(v,{origin,baseline,s,sets,panel,d,initial,folded,camera,modified:modified()})
    clearTimeout(timer)
    size.disconnect()
    viewport.dispose()
  })
}
