import {fingerprint,getBytes,putBytes} from './portable.js'
import {inspectExternalMesh,maxBytes,parseExternalMesh} from './external-mesh-check.js'
import {markExternalSchema,activeInput,analysisIdentity,analysisSummary} from './external-analysis.js'
import {openExternalBinding} from './external-mesh-binding.js'
import {same} from './mechanics-state.js'
import './external-mesh.css'

const sample='*NODE\n1,0,0,0\n2,1,0,0\n3,0,1,0\n4,0,0,1\n*ELEMENT, TYPE=C3D4\n1,1,2,3,4'
const validFilename=name=>typeof name==='string' && /^[^/\\:\x00-\x1f<>]*\.(?:inp|txt)$/i.test(name)
const unbound='未绑定 CAD。没有区域映射证据，禁止自动换版和求解。'

// 会话按键名排序后写盘。按字段复核集合，避免把对象键序误判为文件变化。
function sameReport({name,source,...stored},check) {
  return check.errors===0 && same(stored,check)
}

function renderReport(view,result,saved=false) {
  const {esc:E}=view
  const {name,unit,points,count,bad,minDet,worst,issues,errors,sets,bounds_mm,source}=result
  const row=(title,value)=>'<div class="ce-row"><span>'+E(title)+'</span><b>'+E(value)+'</b></div>'
  const span=bounds_mm?.slice(3).map((x,i)=>Number((x-bounds_mm[i]).toPrecision(6))).join(' × ')
  const errorsHtml=errors?'<div role="alert" class="ve-red"><b>'+errors+' 项异常 · 禁止保存和绑定</b>'+
    '<ol>'+issues.map(d=>'<li>第 '+d.line+' 行 · '+E(d.message)+'</li>').join('')+'</ol>'+
    (errors>issues.length?'仅列前 '+issues.length+' 项，请修正后重新检查。':'')+'</div>':''
  const regions=sets.map(s=>row(s.kind+' · '+s.name,s.count+' 项 · 第 '+s.line+' 行')).join('')
  const types=result.element_types??[result.element_type]
  const scope=[
    types.includes('C3D4')?'一次四面体按角点检查':'',
    types.includes('C3D10')?'二次四面体按角点检查，并核对六条直边的中点':'',
    types.includes('C3D8')?'六面体检查八个角点、中心和八个高斯点':''
  ].filter(Boolean).join('。')
  return row('来源',name)+errorsHtml+row('节点 / 单元',points+' / '+count)+
    row('单元类型',types.join('、')||'—')+
    row('非正或异常行列式',minDet==null && !bad?'—':bad)+row('最小雅可比行列式',minDet==null?'—':minDet.toPrecision(5)+' '+unit+'³')+
    row('最大边长比',worst==null?'—':worst.toFixed(saved?4:3))+
    '<p>'+(scope?scope+'。':'')+'边长比按单元棱边计算。采样结果不能代替求解器质量报告。</p>'+
    '<details '+(saved?'':'hidden')+'><summary>质量与来源 · '+sets.length+' 个集合</summary>'+
    row('检查范围','直角坐标 · '+unit+' / '+types.join('、'))+row('包围盒 · mm',span||'—')+
    row('最小行列式单元',result.minElement??'—')+row('最大边长比单元',result.worstElement??'—')+
    regions+row('文件 · SHA-256',source.blob_sha256)+'<p>'+unbound+'</p></details>'
}

// 检查摘要与手动绑定分开保存，两者都不写入 STEP 网格版本。
export function openExternalMesh(view,{node,record,version,analysisPage}={}) {
  const owner=view.s,session=view.session
  const identity=analysisPage&&analysisIdentity(view,node)
  const target=identity?activeInput(view,node):node??owner,previous=target.externalMesh
  function sameAnalysis(){
    if(!identity)return true
    try{return analysisPage.isConnected&&target===activeInput(view,node)&&same(identity,analysisIdentity(view,node))}
    catch{return false}
  }
  const current=()=>sameAnalysis() && view.s===owner && view.session===session && (!node||view.node(node.id)===node) &&
    (!record||node?.stepMesh===record) && (!version||record?.versions[record.selected]===version)
  const button=(act,label,icon,primary=false)=>'<button type="button" class="'+(primary?'primary':'btn')+
    '" data-ce="'+act+'">'+view.ico(icon,15)+label+'</button>'
  view.modal('导入外部网格 · 只读检查',
    '<div class="ce-modal ce-aux">'+
    (identity?'<p data-analysis-scope>'+view.esc(analysisSummary(view,node,identity))+'</p>':'')+
    '<p>读取不超过 2 MiB 的 UTF-8 网格文本，支持 C3D4、C3D8、直边 C3D10 及其混合网格。核对节点编号、集合、连接、方向及边长。请按源文件确认长度单位。导入的摘要留在当前'+
    (node?'工况':'系统')+'，未绑定 CAD 区域，禁止自动换版和求解。保存后可重新打开窗口，按集合手动绑定独立工况。</p>'+
    '<input type="file" aria-label="选择 INP 网格" accept=".inp,.txt"><div class="ce-row"><label>长度单位 <select name="unit"><option>mm</option><option>m</option><option>cm</option></select></label>'+
    button('sample','载入单元样例','file')+'</div><article aria-live="polite"></article>'+
    '<div class="ce-row">'+button('quality','查看质量','scan')+button('register','保存检查摘要','check',true)+'</div>'+
    (previous?'<aside data-saved></aside>':'')+'</div>',body=>{
    const q=selector=>body.querySelector(selector)
    const file=q('input'),unit=q('select'),report=q('article'),saved=q('[data-saved]')
    const save=q('[data-ce=register]'),example=q('[data-ce=sample]'),quality=q('[data-ce=quality]')
    let selected,serial=0,inspection,saving=false
    save.disabled=quality.disabled=true
    const active=()=>body.isConnected&&current()
    const fail=message=>{
      report.innerHTML='<div role="alert" class="ve-red"></div>'
      report.firstChild.textContent=message
    }
    async function inspect() {
      const ticket=++serial,item=selected,choice=unit.value
      if (saved) saved.hidden=!!selected || choice!==previous.unit
      inspection=null
      save.disabled=quality.disabled=true
      report.textContent=item?'正在检查网格…':''
      if (!item) return
      try {
        if (!validFilename(item.name)) throw Error('请选择文件名有效的 INP 或 TXT 网格文件。')
        if (!item.size || item.size>maxBytes) throw Error('请选择不超过 2 MiB 的非空网格文件。')
        const bytes=await item.arrayBuffer()
        if (ticket!==serial || !active()) return
        const check=inspectExternalMesh(bytes,choice)
        const hash=await fingerprint(bytes)
        if (ticket!==serial || !active()) return
        const result={name:item.name,source:{blob_sha256:hash},...check}
        report.innerHTML=renderReport(view,result)
        quality.disabled=false
        if (!check.errors) {
          inspection={bytes,result}
          save.disabled=false
        }
      } catch (error) {
        if (ticket===serial && active()) fail(error.message||'无法读取文件。')
      }
    }
    file.onchange=()=>{selected=file.files[0];inspect()}
    unit.onchange=inspect
    example.onclick=()=>{
      file.value=''
      selected=new File([sample],'演示四面体.inp')
      inspect()
    }
    quality.onclick=()=>{
      const details=report.querySelector('details')??saved?.querySelector('details')
      if (details) {
        details.hidden=false
        details.open=true
        details.querySelector('summary').focus()
      }
    }
    save.onclick=async()=>{
      if (saving||save.disabled||!inspection||!active()) return
      const {bytes,result}=inspection
      if (unit.value!==result.unit) return inspect()
      if (identity && target.externalBinding && (previous?.source?.blob_sha256!==result.source.blob_sha256 || previous?.unit!==result.unit)) {
        fail('更换网格或单位前，请先重新打开本页，核对影响并撤销原输入绑定。')
        return
      }
      const live=()=>active() && inspection?.result===result && target.externalMesh===previous
      saving=true
      file.disabled=unit.disabled=example.disabled=save.disabled=true
      try {
        const source=await putBytes(session.workspace,bytes)
        if (!live()||source.blob_sha256!==result.source.blob_sha256) throw Error('来源或当前工况已变化，请重新检查。')
        const binding=target.externalBinding
        const changed=previous?.source?.blob_sha256!==source.blob_sha256 || previous?.unit!==result.unit
        const rollback=markExternalSchema(identity&&node)
        target.externalMesh=result
        if (changed) delete target.externalBinding
        try {
          if (!await session.flush()) throw Error('摘要未保存，请检查本机工作区后重试。')
        } catch (error) {
          if (target.externalMesh===result) {
            rollback()
            if (previous===undefined) delete target.externalMesh
            else target.externalMesh=previous
            if (changed && binding!==undefined) target.externalBinding=binding
            view.save()
          }
          throw error
        }
        if (active()) {
          view.close()
          view.toast(changed && binding?'已更换网格或单位，请重新绑定。':'已保存外部网格检查摘要')
        }
      } catch (error) {
        if (active()) {
          inspection=null
          selected=null
          file.value=''
          quality.disabled=true
          fail(error.message+' 请重新选择文件。')
        }
      } finally {
        saving=false
        file.disabled=unit.disabled=example.disabled=false
        save.disabled=!inspection
      }
    }
    if (previous) {
      unit.value=previous.unit
      saved.textContent='正在复核已保存的外部网格…'
      getBytes(session.workspace,previous.source?.blob_sha256).then(bytes=>{
        if (!active()) return
        const mesh=parseExternalMesh(bytes,previous.unit),check=mesh.report
        if (!validFilename(previous.name) || !sameReport(previous,check)) {
          throw Error('已保存的摘要与原文件不符。')
        }
        saved.innerHTML='<h4>外部网格检查摘要 · 未绑定'+(target.externalBinding?' CAD':'')+'</h4>'+
          renderReport(view,{...check,name:previous.name,source:previous.source},true)+
          '<div class="ce-row"><span>独立工况 · 不映射 CAD</span>'+button('bind','手动绑定','link')+
          (identity&&target.externalBinding?button('detach','撤销输入绑定','unlink'):'')+'</div>'+
          '<div data-binding></div>'
        openExternalBinding(view,{target,analysisNode:identity&&node,mesh,previous,saved,button,current:()=>current()&&target.externalMesh===previous})
        if (!selected) quality.disabled=false
      }).catch(()=>{
        if (active()) saved.textContent='原文件缺失、损坏或摘要不符，请重新检查。'
      })
    }
  },640)
}
