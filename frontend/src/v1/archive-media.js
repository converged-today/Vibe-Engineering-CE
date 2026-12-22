// 第 08 章 AC-072。只补回工程已登记的受管附件，不接管历史会话或作业。
import {fingerprint} from './portable.js'

const roles={document:'工程副本',version:'历史修订',report:'固定报告'}
const status={available:'已核验',offline:'已离线',damaged:'原件异常，保留原件，不能覆盖',disconnected:'内容库未连接，请接回原介质'}
const hex=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s)
const valid=row=>row&&hex(row.record_sha256)&&hex(row.sha256)&&
  Object.hasOwn(roles,row.role)&&Object.hasOwn(status,row.status)&&
  [row.system_id,row.document_id,row.source_id,row.filename].every(s=>typeof s==='string'&&s.trim())&&
  Number.isSafeInteger(row.version)&&row.version>0&&Number.isSafeInteger(row.bytes)&&row.bytes>0&&row.bytes<=16*1024*1024

async function exchange(scope,path,active,body){
  const {workspace,projectId,revision}=scope
  const headers={'X-VE-Workspace':workspace,'X-VE-Project-Id':projectId}
  if(body)headers['Content-Type']='application/octet-stream'
  if(!active())throw Error('工程已切换。')
  const res=await fetch('/api/personal/archive-media/'+revision+path,
    {method:body?'PUT':'GET',headers,body,cache:'no-store'})
  const data=await res.json().catch(()=>null)
  if(!active()||res.headers.get('X-VE-Workspace')!==workspace)throw Error('工作区已切换，请重新打开。')
  if(!res.ok)throw Error(typeof data?.detail==='string'?data.detail:'无法核对归档介质，请检查本机服务。')
  if(data?.project_id!==projectId||data.revision!==revision)throw Error('归档清单与原工程或保存点不符。')
  return data
}

export async function readMedia(scope,offset,active){
  const data=await exchange(scope,'?offset='+offset,active)
  if(data.offset!==offset||typeof data.has_more!=='boolean'||!Array.isArray(data.records)||
    data.records.length>20||data.has_more&&!data.records.length||!data.records.every(valid)||
    new Set(data.records.map(r=>r.record_sha256)).size!==data.records.length)
    throw Error('归档清单条目异常，请检查保存点。')
  return data
}

export async function reconnect(scope,row,file,active){
  if(!active()||!valid(row)||row.status!=='offline')throw Error('请刷新清单后重新选择离线原件。')
  if(file.size!==row.bytes)throw Error('长度不符，原引用保留。')
  const bytes=await file.arrayBuffer()
  if(bytes.byteLength!==row.bytes||await fingerprint(bytes)!==row.sha256)
    throw Error('内容摘要不符，原引用保留。请选择当时归档的原件。')
  const result=await exchange(scope,'/'+row.record_sha256,active,bytes)
  if(result.status!=='available'||Object.keys(row).some(k=>k!=='status'&&result[k]!==row[k]))
    throw Error('补回回执与原附件不符，请刷新清单。')
}

function element(tag,text,cls){
  const node=document.createElement(tag)
  if(text)node.textContent=text
  if(cls)node.className=cls
  return node
}

function button(text,action){
  const btn=element('button',text,'btn')
  btn.type='button'
  btn.onclick=action
  return btn
}

export function offerMedia(container,scope,current=()=>true,recheck){
  if(!scope?.workspace||!scope.projectId||!Number.isSafeInteger(scope.revision)||scope.revision<1)return
  const panel=element('section',null,'ve-box')
  panel.style.overflowWrap='anywhere'
  container.append(panel)
  let generation=0
  async function load(offset=0,notice=''){
    const id=++generation,active=()=>id===generation&&panel.isConnected&&current()
    const line=element('p','正在核对归档介质…')
    line.setAttribute('role','status')
    panel.replaceChildren(line)
    try{
      const {records,has_more}=await readMedia(scope,offset,active)
      if(!active())return
      if(!records.length){panel.remove();return}
      const actions=element('div',null,'ve-row')
      actions.append(button('刷新清单',()=>load(offset)))
      if(recheck)actions.append(button('复核保存点',recheck))
      if(offset)actions.append(button('上一页',()=>load(Math.max(0,offset-20))))
      if(has_more)actions.append(button('下一页',()=>load(offset+records.length)))
      panel.prepend(element('b','保存点 '+scope.revision+' · 工程内容库与归档附件'),actions)
      line.textContent=notice||'请接回存放原件的归档盘，或从独立备份逐项补回缺失文件。只核对原始字节，不更改保存点。'
      for(const row of records){
        const item=element('div',null,'ve-note'+(row.status==='available'?'':' warn'))
        const name=row.filename+' · D'+row.version
        item.append(element('b',name+' · '+status[row.status]),
          element('div','系统 '+row.system_id+' · '+roles[row.role]+' '+row.document_id+
            (row.role==='report'?' · 原资料 '+row.source_id:'')+' · '+row.bytes+' 字节'),
          element('div','SHA-256 '+row.sha256))
        if(row.status==='offline'){
          const file=element('input')
          file.type='file'
          file.hidden=true
          const choose=button('选择原件补回',()=>{file.value='';file.click()})
          const result=element('span')
          result.setAttribute('role','status')
          file.onchange=async()=>{
            if(!file.files[0]||!active()||choose.disabled)return
            choose.disabled=true
            result.textContent='正在核对原件…'
            try{
              await reconnect(scope,row,file.files[0],active)
              if(active())await load(offset,name+' 已按原摘要补回。请继续核对其他原件，再'+(recheck?'复核保存点。':'重新打开工程。'))
            }catch(err){
              if(active()){result.textContent=err.message;choose.disabled=false}
            }
          }
          item.append(file,choose,result)
        }
        panel.append(item)
      }
    }catch(err){
      if(active()){line.textContent=err.message;panel.append(button('刷新清单',()=>load(offset)))}
    }
  }
  return load()
}
