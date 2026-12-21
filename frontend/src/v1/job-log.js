// 第 05、09 章 AC-042。只读已归档的 ccx.log，日志级别不参与作业状态判断。
import {same} from './mechanics-state.js'

const size=50
const levels={info:'信息',warning:'警告',error:'错误'}
const count=n=>Number.isSafeInteger(n)&&n>=0
const digest=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s)

export function logIdentity(job) {
  const {job_id,ticket_id,request_id,run_id,input_sha256}=job
  const log_sha256=job.outputs_sha256?.['ccx.log']??job.log_sha256
  if (job.summary||!['completed','incomplete','failed'].includes(job.status)||
      typeof job.finished_at!=='string'||!Number.isFinite(Date.parse(job.finished_at))||
      !['job','ticket','run'].every(k=>typeof job[k+'_id']==='string'&&new RegExp('^'+k+'-[0-9a-f]{32}$').test(job[k+'_id']))||
      typeof request_id!=='string'||!request_id||!digest(input_sha256)||!digest(log_sha256)||
      job.log_sha256!=null&&job.log_sha256!==log_sha256)return null
  return {job_id,ticket_id,request_id,run_id,input_sha256,log_sha256}
}

function position(item,total) {
  return count(item?.line)&&item.line>0&&item.line<=total&&count(item.offset)&&
    (item.line===1?item.offset===0:item.offset>=item.line-1)&&typeof item.text==='string'
}

export function checkedLogPage(identity,record,wanted,previous) {
  if (!identity||!record||Object.keys(identity).some(k=>record[k]!==identity[k])||
      record.source!=='ccx.log'||record.parser_version!==1)throw Error('日志与所选运行不匹配。')
  const {page,pages,total_lines:total,lines,error_count:errors,warning_count:warnings,first_error:first}=record
  const start=(page-1)*size
  if (!count(total)||!total||pages!==Math.ceil(total/size)||!count(page)||!page||page>pages||
      page!==(wanted==='latest'?pages:wanted)||!Array.isArray(lines)||lines.length!==Math.min(size,total-start)||
      !count(errors)||!count(warnings)||errors+warnings>total||
      previous&&['total_lines','first_error','error_count','warning_count'].some(k=>!same(previous[k],record[k])))
    throw Error('日志页码或统计信息不一致。')
  if (errors?!position(first,total)||first.page!==Math.ceil(first.line/size)||
      !count(first.count)||!first.count||first.count>errors||first.line>total-errors+1:first!==null)
    throw Error('无法核对首错位置。')
  const remaining={error:errors,warning:warnings,info:total-errors-warnings}
  for (const [i,row] of lines.entries()) {
    if (!position(row,total)||row.line!==start+i+1||i&&row.offset<=lines[i-1].offset||
        typeof row.level!=='string'||!Object.hasOwn(levels,row.level)||--remaining[row.level]<0||
        first&&(row.line<first.line&&(row.level==='error'||row.offset>=first.offset)||
          row.line===first.line&&(row.level!=='error'||row.text!==first.text||row.offset!==first.offset)||
          row.line>first.line&&row.offset<=first.offset))
      throw Error('日志行号、级别或原文位置不一致。')
  }
  return record
}

const controls=`<div data-log-tools hidden>
  <p class="ve-sub" data-log-summary></p>
  <div class="ve-row">
    <select aria-label="日志级别" data-log-level><option value="">全部级别</option>
      <option value="error">错误</option><option value="warning">警告</option><option value="info">信息</option>
    </select>
    <input class="ve-fill" type="search" aria-label="查找本页" placeholder="查找本页" data-log-search>
    <button class="btn" type="button" data-log-first>跳到首错</button>
  </div>
  <div class="ve-row" style="margin-top:8px">
    <span class="ve-sub ve-fill" data-log-page aria-live="polite"></span>
    <button class="btn" type="button" data-log-prev>上一页</button>
    <button class="btn" type="button" data-log-next>下一页</button>
    <button class="btn" type="button" data-log-latest>末页</button>
  </div>
</div>`

export function mountJobLog({view,target,job,log,path,request}) {
  const identity=logIdentity(job)
  if (!identity)return
  const {session}=view,workspace=session.workspace
  const text=log.querySelector('pre')
  text.style.maxHeight='300px'
  text.style.overflow='auto'
  text.insertAdjacentHTML('beforebegin',controls)
  const field=name=>log.querySelector('[data-log-'+name+']')
  const level=field('level'),search=field('search'),tools=field('tools')
  let record,serial=0
  function render(jump=false) {
    const {page,pages,lines,first_error:first}=record
    const query=search.value.toLowerCase()
    const visible=lines.filter(row=>(!level.value||row.level===level.value)&&row.text.toLowerCase().includes(query))
    field('page').textContent='第 '+page+' / '+pages+' 页 · 显示 '+visible.length+' 行'
    field('prev').disabled=page===1
    field('next').disabled=field('latest').disabled=page===pages
    field('first').hidden=!first
    text.textContent=visible.length?'':'本页没有匹配行。'
    let hit
    for (const row of visible) {
      const span=document.createElement('span')
      span.dataset.logLine=row.line
      span.title='ccx.log · 字节偏移 '+row.offset
      span.textContent=row.line+'  '+levels[row.level]+'  '+row.text+'\n'
      if (row.level==='error')span.style.color='#ffb7b7'
      if (row.level==='warning')span.style.color='#ffdc93'
      if (first?.line===row.line) {
        hit=span
        span.style.background='#613547'
      }
      text.append(span)
    }
    text.scrollTop=0
    if (jump)hit?.scrollIntoView({block:'nearest'})
  }
  async function load(wanted,jump=false) {
    const token=++serial
    const active=()=>token===serial&&log.open&&log.isConnected&&target.dataset.id===identity.job_id&&
      view.session===session&&session.workspace===workspace&&session.hasJobLogs&&same(identity,logIdentity(job))
    if (!active())return
    tools.hidden=true
    text.textContent='正在核对本次运行…'
    try {
      const data=await request(path+'/log/pages/'+wanted)
      if (!active())return
      record=checkedLogPage(identity,data,wanted,record)
      const {total_lines,error_count,warning_count,first_error:first}=record
      field('summary').textContent='ccx.log · 解析器 v1 · 共 '+total_lines+' 行 · 错误 '+error_count+' · 警告 '+warning_count+
        (first?'。首错在第 '+first.line+' 行，字节偏移 '+first.offset+'，同文共 '+first.count+' 次。':'')
      tools.hidden=false
      render(jump)
      if (wanted==='latest')text.scrollTop=text.scrollHeight
    } catch (error) {
      if (active())text.textContent='无法读取归档日志。'+error.message+' 请收起后重新展开。'
    }
  }
  level.onchange=search.oninput=()=>render()
  field('prev').onclick=()=>load(record.page-1)
  field('next').onclick=()=>load(record.page+1)
  field('latest').onclick=()=>load('latest')
  field('first').onclick=()=>{
    level.value=search.value=''
    if (record.page===record.first_error.page)render(true)
    else return load(record.first_error.page,true)
  }
  log.ontoggle=()=>{
    if (log.open)return load('latest')
    ++serial
    tools.hidden=true
    text.textContent=''
  }
}
