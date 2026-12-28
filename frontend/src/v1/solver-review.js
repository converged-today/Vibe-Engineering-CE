// 第 04 章 AC-053。只比较工作台字段，不将通用设置冒充原生求解器输入。
import {benchKind} from './analysis-bench.js'

export function solverIssue(view, solver) {
  if (solver==='Abaqus'&&view.session?.hasAbaqusOdb)
    return '本机 Abaqus 已接入 ODB 读取。当前分析还不能直接提交到 Abaqus。'
  if (!['CalculiX','Abaqus','疲劳计算'].includes(solver))
    return '该求解器仅保留历史配置，尚未接入。'
  if (view.s.enabled?.[solver]!==true)
    return '请在插件页启用 '+solver
  return ''
}

export function capability(view,solver,kind) {
  if (solver==='Abaqus'&&view.session?.hasAbaqusOdb)
    return '本机 Abaqus 2026 LE 可在插件页读取 ODB 并在 CAE 打开副本。此处的原厂编辑和回传仍为演练。'
  const enabled=view.s.enabled?.[solver]===true
  const plugin=enabled?'插件已启用':'插件未启用'
  if (solver==='Abaqus')
    return plugin+' · 仅演练原厂交接。软件版本、许可、CAE 依赖和 ODB 读取未验证，不能实算。'
  const validation=view.session?.hasValidationRuns&&benchKind(kind)
  if (solver==='疲劳计算'&&validation==='fatigue')
    return plugin+' · 自建系统支持单轴载荷级和应力历程的算例实算。未接入工程寿命场。'
  if (solver!=='CalculiX') return solverIssue(view,solver)||plugin
  const local=view.session?.hasModels
  const supported=['静力分析','模态分析'].includes(kind)
  if (local&&validation&&validation!=='fatigue')
    return plugin+' · 自建系统支持 CalculiX 2.24 算例实算。只运行白名单算例，不转换当前 CAD 或外部 INP。'
  return plugin+' · '+(local?'本机服务提供 CalculiX 2.24 自包含 INP':'本机未配置 CalculiX 服务')+
    (supported?' · 静力和模态须单独绑定、预检和冻结。':' · 当前类型没有可用的 INP 转换。')
}

const text=value=>value===undefined?'未提供':value===''?'未填写':
  typeof value==='boolean'?(value?'是':'否'):typeof value==='object'?JSON.stringify(value):String(value)

function fields(cfg,defs) {
  const map=new Map()
  for (const node of cfg?.nodes||[]) {
    const schema=defs[node.id]
    for (const [key,v] of Object.entries(node.v||{})) {
      if (node.id==='root'&&key==='solver') continue
      const f=schema?.fields.find(item=>item.id===key)
      const unit=f?.unit?' '+f.unit:''
      const category=!f?'native':node.id==='numerics'||node.id==='control'||node.disabled||
        f.type==='pick'||f.type==='ref'||schema.group==='output'?'check':'common'
      const name=(node.name||node.id)+(node.disabled?'（停用）':'')+' · '+(f?.label||key)
      map.set(node.uid+'.'+key,{name,value:text(v)+unit,category})
    }
  }
  if (cfg?.vendor) {
    const vendor=cfg.vendor.review||cfg.vendor
    for (const [key,value] of Object.entries(vendor))
      if (key!=='source') map.set('vendor.'+key,{name:'Abaqus · '+key,value:text(value),category:'native'})
  }
  return map
}

export function difference(from,to,defs) {
  const a=fields(from,defs),b=fields(to,defs)
  const groups={common:[],check:[],native:[]}
  for (const key of new Set([...a.keys(),...b.keys()])) {
    const left=a.get(key),right=b.get(key),entry=left||right
    const before=left?.value??'未提供',after=right?.value??'未提供'
    const group=entry.category==='native'?'native':
      before!==after||left?.category==='check'||right?.category==='check'?'check':'common'
    groups[group].push([entry.name,before,after])
  }
  return groups
}

// 确认时重新读取两个方案。版本号相同但字段、工况或软件开关已改变也要重新预览。
export function reviewSolver(view,{node,defs,mode,read,commit}) {
  const project=view.s
  const snapshot=()=>{
    if (project!==view.s || view.node(node.id)!==node) return null
    const data=read()
    if (!data) return null
    const {from,to}=data,owner=view.node(node.input),active=view.active?.()
    return {...data,project:view.session?.projectId,system:view.sys?.(),active:[active?.key,active?.id,active?.vtLook],
      owner:[owner?.rev,owner?.vtSnap],inputVersion:node.inputVersion,
      id:node.id,source:node.input,rev:node.rev,snapshot:node.vtSnap,kind:node.kind,
      caseId:project.activeCase?.[node.id]||node.cases?.[0]?.id||'default',
      current:capability(view,from.solver,node.kind),next:capability(view,to.solver,node.kind)}
  }
  const state=snapshot()
  const stale=()=>view.toast('工况、输入版本或求解器状态已变化，请重新核对。')
  if (!state) return stale()
  const expected=JSON.stringify(state)
  const {from,to}=state
  const blocked=mode!=='select'&&from.cfg.vendor?.status==='editing'
  const groups=difference(from.cfg,to.cfg,defs)
  const e=x=>view.esc(String(x))
  const version=p=>[p.name,p.solver,p.rev||'未附版本',p.cfg?.version?'D'+p.cfg.version:'待配置',p.cfg?.mesh||'未绑定网格'].map(e).join(' · ')
  const rows=(key,label)=>'<details '+(key==='native'?'open':'')+'><summary>'+label+' · '+groups[key].length+
    '</summary>'+groups[key].map(([name,a,b])=>'<div class="ce-row"><b>'+e(name)+'</b><span>'+e(a)+
    (a===b?' · 保留':' → '+e(b))+'</span></div>').join('')+'</details>'
  const label={apply:'确认切换并应用',copy:'确认复制方案',select:'打开所选方案'}[mode]
  const note=mode==='select'?'仅查看目标方案，不覆盖任一方案。':
    '保留原始配置。通用设置只在工作台内复用，单位、选区、算法和输出须复核。原厂项没有转换，禁止作为目标软件的原生输入导出。'
  const disabled=solverIssue(view,to.solver)
  view.modal('求解器切换 · 核对差异','<section class="ce-modal" data-solver-review style="overflow-wrap:anywhere">'+
    '<p>工况 '+e(state.caseId)+' · '+e(node.kind)+'</p><b>'+version(from)+'</b><p>'+e(state.current)+'</p>'+
    '<b>→ '+version(to)+'</b><p>'+e(state.next)+'</p><p>'+note+'</p>'+
    (disabled?'<p class="ce-warn">'+e(disabled)+'。只能配置，不能提交，不会自动替换软件。</p>':'')+
    (blocked?'<p class="ce-warn">原厂编辑中，请先回传或放弃副本。</p>':'')+
    rows('native','原厂专属或未识别项')+rows('check','差异与待补、待复核项')+rows('common','工作台通用项')+
    '<div class="ce-row"><button class="btn" data-review-cancel>取消</button>'+
    (blocked?'':'<button class="primary" data-review-ok>'+label+'</button>')+'</div></section>',box=>{
    box.querySelector('[data-review-cancel]').onclick=()=>view.close()
    const ok=box.querySelector('[data-review-ok]')
    if (ok&&!blocked) ok.onclick=()=>{
      ok.onclick=null
      const valid=expected===JSON.stringify(snapshot())
      view.close()
      if (!valid) return stale()
      commit()
    }
  },680)
}
