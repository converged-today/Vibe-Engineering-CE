// 第 05、09 章 AC-042。只读已归档的 ccx.log，日志级别不参与作业状态判断。
import {same} from './mechanics-state.js'
import {stopped} from './job-stop.js'

const size=50
const levels={info:'信息',warning:'警告',error:'错误'}
const count=n=>Number.isSafeInteger(n)&&n>=0
const digest=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s)

export function logIdentity(job) {
  const {job_id,ticket_id,request_id,run_id,input_sha256}=job
  const log_sha256=job.outputs_sha256?.['ccx.log']??job.log_sha256
  if (job.summary||(!['completed','incomplete','failed'].includes(job.status)&&!stopped(job))||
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

// 段界只取原始行边界，页号、行号和字节位置始终相对整件 ccx.log。
export function checkedSegment(record,prior) {
  const part=record.segment_info,old=prior?.segment_info
  if (!part&&!old)return // 兼容只提供页号的旧服务
  const n=Math.ceil(record.page/10),first=(n-1)*500+1,last=Math.min(n*500,record.total_lines)
  if(!part||part.number!==n||part.first_line!==first||part.last_line!==last||
     !count(part.offset)||!count(part.end_offset)||part.offset<first-1||
     part.end_offset>8*1024**2||part.end_offset-part.offset<last-first+1||
     !digest(part.sha256)||(n===1?part.previous_sha256!==null||part.offset!==0:!digest(part.previous_sha256))||
     n===1&&last===record.total_lines&&part.sha256!==record.log_sha256||
     record.lines.some(r=>r.offset<part.offset+r.line-first||r.offset>=part.end_offset-(last-r.line)||
       r.line===first&&r.offset!==part.offset))
    throw Error('日志片段与原始行号或字节区间不符。')
  if(!old)return
  if(n===old.number){
    if(part.offset!==old.offset||part.previous_sha256!==old.previous_sha256||last<old.last_line||
       (last===old.last_line?!same(part,old):part.end_offset<=old.end_offset||part.sha256===old.sha256))
      throw Error('已读取的日志片段发生变化。')
    return
  }
  const [left,right]=n>old.number?[old,part]:[part,old]
  if(left.end_offset>right.offset||left.number+1===right.number&&left.last_line%500===0&&
     (left.end_offset!==right.offset||left.sha256!==right.previous_sha256))
    throw Error('相邻日志片段未连续。')
}

function checkNotices(record,start) {
  const {error_notices:notices,unlisted_errors:other,error_count:errors,total_lines:total,lines,first_error:first}=record
  // 早期分页服务只返回首错，保留原来的定位入口。
  if (notices===undefined&&other===undefined)return
  if (!Array.isArray(notices)||notices.length>32||!count(other)||other>0&&notices.length!==32||
      Boolean(notices.length)!==Boolean(errors))throw Error('错误提醒列表不完整。')
  let sum=other,last=0
  const positions=new Set()
  for (const item of notices) {
    if (!position(item,total)||!count(item.count)||!item.count||item.line<=last||
        item.page!==Math.ceil(item.line/size)||!count(item.last_line)||item.last_line>total||
        !count(item.last_offset)||item.last_line-item.line<item.count-1||
        item.last_offset-item.offset<item.last_line-item.line||
        item.count===1&&(item.line!==item.last_line||item.offset!==item.last_offset)||
        !last&&['line','offset','text','count','page'].some(k=>first[k]!==item[k]))
      throw Error('错误提醒与原始日志不匹配。')
    const points=[[item.line,item.offset]]
    if (item.count>1)points.push([item.last_line,item.last_offset])
    for (const [line,offset] of points) {
      const row=lines[line-start-1]
      if (positions.has(line)||row&&(row.level!=='error'||row.offset!==offset||
          line===item.line&&row.text!==item.text))throw Error('错误提醒的行号或字节偏移不一致。')
      positions.add(line)
    }
    sum+=item.count
    last=item.line
  }
  if (sum!==errors)throw Error('错误提醒计数不一致。')
}

export function checkedLogPage(identity,record,wanted,previous) {
  if (!identity||!record||Object.keys(identity).some(k=>record[k]!==identity[k])||
      record.source!=='ccx.log'||record.parser_version!==1)throw Error('日志与所选运行不匹配。')
  const {page,pages,total_lines:total,lines,error_count:errors,warning_count:warnings,first_error:first}=record
  const start=(page-1)*size
  if (!count(total)||!total||pages!==Math.ceil(total/size)||!count(page)||!page||page>pages||
      page!==(wanted==='latest'?pages:wanted)||!Array.isArray(lines)||lines.length!==Math.min(size,total-start)||
      !count(errors)||!count(warnings)||errors+warnings>total||
      previous&&['total_lines','first_error','error_count','warning_count','error_notices','unlisted_errors'].some(k=>!same(previous[k],record[k])))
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
  checkNotices(record,start)
  checkedSegment(record,previous)
  return record
}

function checkedExport(identity,page,data,visit) {
  if (!data||data.live||Object.keys(identity).some(k=>data[k]!==identity[k])||data.source!==page.source||
      data.parser_version!==page.parser_version||data.total_lines!==page.total_lines)
    throw Error('日志导出与当前运行不匹配。')
  const {text}=data
  if (typeof text!=='string'||text.length>24*1024**2||!text.endsWith('\n')||
      /[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(text))
    throw Error('日志导出文本无效。')
  // 按行核对分页中已展示的内容。不要把整份日志拆成大量字符串。
  let start=0
  const first=page.lines[0].line
  for (let line=1;line<=data.total_lines;line++) {
    const end=text.indexOf('\n',start)
    if (end<0||end-start>2*2048+8)throw Error('日志导出行无效。')
    if (line>=first&&line<first+page.lines.length&&text.slice(start,end)!==page.lines[line-first].text)
      throw Error('日志导出与当前页不匹配。')
    if (visit)visit(line,text.slice(start,end))
    start=end+1
  }
  if (start!==text.length)throw Error('日志导出行数不一致。')
  return text
}

const controls=canExport=>`<div data-log-tools hidden>
  <p class="ve-sub" data-log-summary></p>
  <div data-log-notices hidden style="max-height:160px;overflow:auto"></div>
  <div class="ve-row">
    <select aria-label="日志级别" data-log-level><option value="">全部级别</option>
      <option value="error">错误</option><option value="warning">警告</option><option value="info">信息</option>
    </select>
    <input class="ve-fill" type="search" aria-label="查找本页" placeholder="查找本页" data-log-search>
    ${canExport?`<button class="btn" type="button" data-log-find disabled>跨页查找</button>`:''}
    <button class="btn" type="button" data-log-first>跳到首错</button>
  </div>
  ${canExport?`<div class="ve-sub" data-log-match role="status"></div>`:''}
  <div class="ve-row" style="margin-top:8px">
    <span class="ve-sub ve-fill" data-log-page aria-live="polite"></span>
    <button class="btn" type="button" data-log-prev>上一页</button>
    <button class="btn" type="button" data-log-next>下一页</button>
    <button class="btn" type="button" data-log-latest>末页</button>
  </div>
  ${canExport?`<div class="ve-row" style="margin-top:8px">
    <span class="ve-sub ve-fill" data-log-export-note role="status"></span>
    <button class="btn" type="button" data-log-part hidden>导出当前片段</button>
    <button class="btn" type="button" data-log-export>导出脱敏日志</button>
  </div>`:''}
</div>`

export function mountJobLog({view,target,job,log,path,request,firstError=false}) {
  const identity=logIdentity(job)
  if (!identity)return
  const {session}=view,workspace=session.workspace
  const text=log.querySelector('pre')
  text.style.maxHeight='300px'
  text.style.overflow='auto'
  const canExport=session.hasJobLogExport===true
  text.insertAdjacentHTML('beforebegin',controls(canExport))
  const field=name=>log.querySelector('[data-log-'+name+']')
  const level=field('level'),search=field('search'),tools=field('tools')
  let record,serial=0
  const active=token=>token===serial&&log.open&&log.isConnected&&target.dataset.id===identity.job_id&&
    view.session===session&&session.workspace===workspace&&session.hasJobLogs&&same(identity,logIdentity(job))
  let match,revision=0
  function resetFind(found) {
    if (!canExport)return
    ++revision
    match=found
    field('find').textContent=found?'下一处':'跨页查找'
    field('find').disabled=!search.value.trim()||!!level.value
    field('match').textContent=found?'脱敏归档 · 第 '+found.index+' / '+found.total+' 处 · 第 '+found.line+' 行':
      level.value?'跨页查找请先选择全部级别。':''
  }
  if (canExport) {
    const find=field('find')
    const archivePath=path+'/log/export/'+identity.run_id+'/'+identity.log_sha256
    find.onclick=async()=>{
      const token=serial,version=revision,query=search.value.toLowerCase()
      const current=()=>active(token)&&version===revision&&session.hasJobLogExport===true&&
        !tools.hidden&&log.closest?.('dialog')?.open!==false&&query===search.value.toLowerCase()&&!level.value
      if (find.disabled||!record||!current()||!query.trim())return
      find.disabled=true
      field('match').textContent='正在查找全部脱敏日志…'
      try {
        const data=await request(archivePath)
        if (!current())return
        // 只记录目标行和首次命中，循环定位时仍按原运行重新核对。
        let first,next,total=0
        checkedExport(identity,record,data,(line,value)=>{
          if (!value.toLowerCase().includes(query))return
          ++total
          first??={line,value,index:total}
          if (line>(match?.line||0))next??={line,value,index:total}
        })
        if (!first) {
          resetFind()
          field('match').textContent='全部脱敏日志中没有匹配行。'
          return
        }
        const found={...(next||first),total}
        const page=Math.ceil(found.line/size)
        if (record.page!==page)return load(page,found.line,found)
        resetFind(found)
        render(found.line)
      } catch {
        if (current()) {
          resetFind()
          field('match').textContent='无法跨页查找，请核对归档日志与当前运行。'
        }
      } finally {
        if (current())find.disabled=false
      }
    }
    search.onkeydown=event=>{
      if (event.key==='Enter'&&!event.isComposing&&!find.disabled) {
        event.preventDefault()
        find.click()
      }
    }
    const button=field('export'),note=field('export-note')
    const partial=field('part')
    partial.onclick=async()=>{
      const token=serial,part=record?.segment_info
      const current=()=>active(token)&&session.hasJobLogExport===true&&!tools.hidden&&log.closest?.('dialog')?.open!==false
      if(!current()||!part||button.disabled||partial.disabled||partial.hidden)return
      partial.disabled=button.disabled=true
      try{
        const rows=[]
        for(let i=Math.ceil(part.first_line/size);i<=Math.ceil(part.last_line/size);i++){
          note.textContent='正在核对片段 '+part.number+' · 第 '+i+' 页…'
          const page=await request(path+'/log/pages/'+i)
          if(!current())return
          if(page.live||!same(part,page.segment_info)||record.page===i&&!same(record.lines,page.lines))throw Error()
          for(const row of checkedLogPage(identity,page,i,record).lines){
            if(row.line!==part.first_line+rows.length||row.text.length>2*2048+8||
               /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(row.text))throw Error()
            rows.push(row.text)
          }
        }
        if(rows.length!==part.last_line-part.first_line+1)throw Error()
        view.download(rows.join('\n')+'\n','ccx-'+identity.run_id+'-lines-'+part.first_line+'-'+part.last_line+'.txt','text/plain;charset=utf-8')
        note.textContent='已请求下载脱敏片段 '+part.number+' · 第 '+part.first_line+' – '+part.last_line+' 行。'
      }catch{
        if(current())note.textContent='无法核验当前片段，未导出。'
      }finally{
        if(token===serial)partial.disabled=button.disabled=false
      }
    }
    button.onclick=async()=>{
      const token=serial
      const current=()=>active(token)&&session.hasJobLogExport===true&&!tools.hidden&&log.closest?.('dialog')?.open!==false
      if (button.disabled||!record||!current())return
      button.disabled=true
      note.textContent='正在核对全部日志…'
      try {
        const data=await request(archivePath)
        if (!current())return
        const content=checkedExport(identity,record,data)
        view.download(content,'ccx-'+identity.run_id+'.txt','text/plain;charset=utf-8')
        note.textContent='已请求下载全部 '+record.total_lines+' 行脱敏日志。'
      } catch {
        if (current())note.textContent='无法导出，请核对归档日志与当前运行。'
      } finally {
        if (token===serial)button.disabled=false
      }
    }
  }
  function renderNotices() {
    const list=field('notices')
    list.hidden=!record.error_notices?.length
    if (list.hidden)return
    list.replaceChildren()
    for (const item of record.error_notices) {
      const row=document.createElement('div')
      row.className='ve-row'
      row.dataset.logNotice=item.line
      const message=document.createElement('span')
      message.className='ve-fill ve-ellipsis'
      message.textContent='错误提醒 · '+item.count+' 次　'+item.text
      message.title=item.text
      row.append(message)
      const point=(label,line,offset)=>{
        const button=document.createElement('button')
        button.type='button'
        button.className='btn'
        button.textContent=label+'第 '+line+' 行'
        button.title='ccx.log · 字节偏移 '+offset
        button.onclick=()=>jumpTo(line)
        row.append(button)
      }
      point(item.count===1?'':'首次 · ',item.line,item.offset)
      if (item.count>1)point('末次 · ',item.last_line,item.last_offset)
      list.append(row)
    }
    if (record.unlisted_errors) {
      const note=document.createElement('p')
      note.className='ve-sub'
      note.textContent='另有 '+record.unlisted_errors+' 行错误未列入提醒，可翻页查看。'
      list.append(note)
    }
  }
  function render(jump=0) {
    const {page,pages,lines,first_error:first}=record
    const query=search.value.toLowerCase()
    const visible=lines.filter(row=>(!level.value||row.level===level.value)&&row.text.toLowerCase().includes(query))
    field('page').textContent=(record.segment_info?'片段 '+record.segment_info.number+' · ':'')+'第 '+page+' / '+pages+' 页 · 显示 '+visible.length+' 行'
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
      if ((jump||first?.line)===row.line) {
        hit=span
        span.dataset.logHit=''
        span.style.background='#613547'
      }
      text.append(span)
    }
    text.scrollTop=0
    if (jump)hit?.scrollIntoView({block:'nearest'})
  }
  async function load(wanted,jump=0,found) {
    const token=++serial
    if (!active(token))return
    tools.hidden=true
    if (canExport) {
      field('export').disabled=false
      field('part').disabled=false
      field('export-note').textContent='导出全部页，保留遮蔽和截断提示。'
    }
    text.textContent='正在核对本次运行…'
    try {
      const data=await request(path+'/log/pages/'+wanted)
      if (!active(token))return
      if (data?.live)throw Error('实时日志不能作为归档读取。')
      const page=checkedLogPage(identity,data,wanted,record)
      if (found&&page.lines.find(row=>row.line===found.line)?.text!==found.value)
        throw Error('查找结果与归档页不匹配。')
      record=page
      if(canExport)field('part').hidden=!page.segment_info||page.pages<=10
      resetFind(found)
      const {total_lines,error_count,warning_count,first_error:first}=record
      field('summary').textContent='ccx.log · 解析器 v1 · 共 '+total_lines+' 行 · 错误 '+error_count+' · 警告 '+warning_count+
        (first?'。首错在第 '+first.line+' 行，字节偏移 '+first.offset+'，同文共 '+first.count+' 次。':'')
      tools.hidden=false
      renderNotices()
      if(firstError){
        firstError=false
        if(first)return jumpTo(first.line)
      }
      render(jump)
      if (wanted==='latest')text.scrollTop=text.scrollHeight
    } catch (error) {
      if (active(token))text.textContent='无法读取归档日志。'+error.message+' 请收起后重新展开。'
    }
  }
  level.onchange=search.oninput=()=>{resetFind();render()}
  field('prev').onclick=()=>load(record.page-1)
  field('next').onclick=()=>load(record.page+1)
  field('latest').onclick=()=>load('latest')
  function jumpTo(line) {
    level.value=search.value=''
    resetFind()
    const page=Math.ceil(line/size)
    if (record.page===page)render(line)
    else return load(page,line)
  }
  field('first').onclick=()=>jumpTo(record.first_error.line)
  log.ontoggle=()=>{
    if (log.open)return load('latest')
    ++serial
    tools.hidden=true
    text.textContent=''
  }
}
