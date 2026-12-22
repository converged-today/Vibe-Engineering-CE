// 第 08、09 章。独立游标只读保存事件，历史标识不映射到可能已被替换的当前节点。
import {projectActivity} from './project-activity.js'

const labels={'design.promoted':'设计升版','assembly.adopted':'装配采用','result.accepted':'结果采信','report.locked':'报告锁定'}
const size=30
export function operation(row,systems){
  if(!row||!Object.hasOwn(labels,row.kind)||!systems.includes(row.system_id)||!row.object_id||
    typeof row.object_id!=='string'||!/^[0-9a-f]{64}$/.test(row.reference_sha256))
    throw Error('工程操作与保存记录不匹配。')
  return [labels[row.kind],row.system_id,row.object_id,
    row.position?'位置 '+row.position:'',
    row.from_revision&&row.to_revision?row.from_revision+' → '+row.to_revision:'',
    row.source_id?'原文档 '+row.source_id:'',
    row.origin==='demo'?'演示':row.origin==='external'?'外部运行':''].filter(Boolean).join(' · ')
}
export function projectHistory(view){
  const {session,esc}=view,project=session.projectId
  if(!session.hasSessionEvents||!project)return view.toast('请先保存工程后再查阅记录。')
  view.modal('工程变更',`<div class="ve-note">按保存点查阅各系统，最新记录在前。采信记录只表示当时的选择，运行原件需单独核验。</div>
    ${session.hasProjectActivity?'<div class="ve-act"><button class="btn" data-stream>工程事件</button></div>':''}
    <div data-events></div><div class="ve-act">
      <button class="btn" data-prev>更早</button><span role="status"></span>
      <button class="btn" data-next>更新</button></div>`,body=>{
    const list=body.querySelector('[data-events]'),status=body.querySelector('[role=status]')
    const prev=body.querySelector('[data-prev]'),next=body.querySelector('[data-next]')
    body.querySelector('[data-stream]')?.addEventListener('click',()=>projectActivity(view))
    async function load(after){
      prev.disabled=next.disabled=true
      list.replaceChildren()
      status.textContent='正在读取…'
      try{
        const page=await session.readEvents(after,size)
        if(!body.isConnected)return
        if(view.session!==session||session.projectId!==project)throw Error('工程已更换，请重新核对。')
        list.innerHTML=page.events.slice().reverse().map(event=>{
          const actions=(event.domain_changes??[]).map(row=>
            '<p data-operation title="SHA-256 '+esc(row.reference_sha256)+'">'+esc(operation(row,event.systems))+'</p>')
          const stats=[['对象',event.object_changes],['关联',event.relation_changes],['移动',event.movements]]
            .filter(([,rows])=>rows?.length).map(([label,rows])=>label+' '+rows.length+' 项')
          return `<section class="ve-box"><b>保存点 ${esc(event.revision)}</b>　<small class="ve-sub">${esc(event.created_at)}</small>
            <div class="ve-sub">${esc([event.systems.join('、')||'工作台',...stats].join(' · '))}</div>${actions.join('')}</section>`
        }).join('')
        status.textContent=page.events.length?'事件 '+(after+1)+' – '+page.cursor:'暂无已保存的变更'
        prev.disabled=!after
        next.disabled=!page.has_more
        prev.onclick=()=>load(Math.max(0,after-size))
        next.onclick=()=>load(page.cursor)
      }catch(e){status.textContent=e.message}
    }
    void load(Math.floor(Math.max(0,session.eventCursor-1)/size)*size)
  },650)
}
