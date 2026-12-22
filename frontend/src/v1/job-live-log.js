// 第 05、09 章 AC-042。实时日志只展示当前受管进程已写完的行，不参与终态或结果判定。
import {checkedLogPage,checkedSegment} from './job-log.js'
import {same} from './mechanics-state.js'

const size=50
const levels={info:'信息',warning:'警告',error:'错误'}
const digest=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s)
const timestamp=s=>typeof s==='string'&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(s)?Date.parse(s):NaN
const equal=(a,b,keys)=>keys.every(k=>same(a[k],b[k]))

export function liveLogIdentity(job) {
  const {job_id,ticket_id,request_id,run_id,input_sha256}=job
  if (job.summary||job.status!=='running'||job.can_read_live_log!==true||job.finished_at!=null||job.exit_code!=null||
      !['job','ticket','run'].every(k=>typeof job[k+'_id']==='string'&&new RegExp('^'+k+'-[a-f0-9]{32}$').test(job[k+'_id']))||
      typeof request_id!=='string'||!request_id||!digest(input_sha256))return null
  return {job_id,ticket_id,request_id,run_id,input_sha256}
}

function checkRecent(record) {
  const {window_seconds:window,recent_errors:items,lines,page,total_lines:total}=record
  if (window===undefined&&items===undefined)return
  const now=timestamp(record.observed_at)
  if (window!==60||!Array.isArray(items)||items.length>32)throw Error('错误提醒时间窗无效。')
  let sum=0
  const seen=new Set()
  for (const item of items) {
    const {line,offset,last_line:last,last_offset:end,count,text}=item
    const firstSeen=timestamp(item.first_seen_at),lastSeen=timestamp(item.last_seen_at)
    if (![line,offset,last,end,count].every(Number.isSafeInteger)||line<1||last>total||count<1||
        last-line<count-1||offset<line-1||end-offset<last-line||item.page!==Math.ceil(line/size)||
        count===1&&(last!==line||end!==offset)||typeof text!=='string'||
        !(now-window*1000<=firstSeen&&firstSeen<=lastSeen&&lastSeen<=now))throw Error('错误提醒记录不一致。')
    for (const [n,pos] of count===1?[[line,offset]]:[[line,offset],[last,end]]) {
      const row=lines[n-1-(page-1)*size]
      if (seen.has(n)||row&&(row.level!=='error'||row.offset!==pos||n===line&&row.text!==text))
        throw Error('错误提醒与实时原文不匹配。')
      seen.add(n)
    }
    sum+=count
  }
  if (sum>record.error_count)throw Error('时间窗错误数超过累计错误数。')
}

function consistent(prior,next) {
  const added=next.total_lines-prior.total_lines
  if (added<0||timestamp(next.observed_at)<timestamp(prior.observed_at)||
      (added===0)!==(prior.log_sha256===next.log_sha256)||
      next.error_count<prior.error_count||next.warning_count<prior.warning_count||
      next.error_count-prior.error_count+next.warning_count-prior.warning_count>added||
      next.unlisted_errors<prior.unlisted_errors)return false
  for (const [i,old] of prior.error_notices.entries()) {
    const item=next.error_notices[i]
    if (!item||!equal(old,item,['line','offset','text','page'])||item.count<old.count||
        (item.count===old.count?!equal(old,item,['last_line','last_offset']):
          item.last_line<=prior.total_lines||item.last_offset<=old.last_offset))return false
  }
  if (next.error_notices.slice(prior.error_notices.length).some(n=>n.line<=prior.total_lines))return false
  if (!prior.lines.length)return true
  if (next.page===prior.page)return prior.lines.every((row,i)=>same(next.lines[i],row))
  return next.page>prior.page?next.lines[0].offset>prior.lines.at(-1).offset:prior.lines[0].offset>next.lines.at(-1).offset
}

export function checkedLivePage(identity,record,wanted,head,visible) {
  if (!identity||!record||record.live!==true||record.stage!=='solve'||!Number.isFinite(timestamp(record.observed_at))||
      !equal(identity,record,Object.keys(identity))||!digest(record.log_sha256)||
      record.segment!==Math.max(1,Math.ceil(record.page/10))||!Array.isArray(record.error_notices))
    throw Error('实时日志与当前运行或采集片段不匹配。')
  // 空前缀没有归档页。其余页面使用归档接口相同的行号、偏移和首错校验。
  if (record.total_lines===0) {
    if (wanted!=='latest'||record.source!=='ccx.log'||record.parser_version!==1||record.page!==0||record.pages!==0||
        !same(record.lines,[])||record.error_count!==0||record.warning_count!==0||record.first_error!==null||
        record.error_notices.length||record.unlisted_errors!==0||
        record.log_sha256!=='e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855')
      throw Error('空日志的页码或统计信息不一致。')
  } else checkedLogPage(identity,record,wanted)
  if (head?.segment_info)checkedSegment(record,head)
  if (visible?.segment_info&&visible!==head)checkedSegment(record,visible)
  checkRecent(record)
  if (head&&!consistent(head,record)||visible&&visible!==head&&!consistent(visible,record))
    throw Error('实时日志已回退或已读取的内容发生变化。')
  return record
}

const controls=`<p class="ve-sub" data-log-state role="status"></p>
<div data-log-tools hidden>
  <p class="ve-sub" data-log-summary></p>
  <select data-log-window aria-label="错误提醒范围" hidden>
    <option value="recent">最近 60 秒</option><option value="all">本次累计</option>
  </select>
  <div data-log-notices hidden style="max-height:135px;overflow:auto"></div>
  <div class="ve-row">
    <select data-log-level aria-label="日志级别">
      <option value="">全部级别</option><option value="error">错误</option>
      <option value="warning">警告</option><option value="info">信息</option>
    </select>
    <input type="search" data-log-search class="ve-fill" placeholder="查找本页" aria-label="查找本页">
    <button type="button" class="btn" data-log-pause>暂停滚动</button>
  </div>
  <div class="ve-row" style="margin-top:8px">
    <span data-log-page class="ve-sub ve-fill"></span>
    <button type="button" class="btn" data-log-resume hidden>续读新增</button>
    <button type="button" class="btn" data-log-prev>上一页</button>
    <button type="button" class="btn" data-log-next>下一页</button>
  </div>
  <pre class="ve-codebox" style="max-height:280px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere"></pre>
</div>`

// 复用监控页的票据轮询。内存只保留当前视图和最新一次采集，翻页不会重放之前的提醒。
export function mountLiveLog({view,target,identity,log,path,request}) {
  const {session}=view,workspace=session.workspace
  log.insertAdjacentHTML('beforeend',controls)
  const field=name=>log.querySelector('[data-log-'+name+']')
  const search=field('search'),level=field('level'),pause=field('pause'),range=field('window'),text=log.querySelector('pre')
  let head,visible,following=true,pending=false,offline=false,serial=0,shown=0
  let through=0,skip=0
  const resume=field('resume')
  const active=()=>!offline&&log.open&&log.isConnected&&target.dataset.id===identity.job_id&&
    session===view.session&&session.hasJobLiveLogs&&session.workspace===workspace
  function notices() {
    const list=field('notices')
    list.replaceChildren()
    list.hidden=!head.error_count
    range.hidden=list.hidden||!head.recent_errors
    if (list.hidden)return
    const recent=!range.hidden&&range.value==='recent'
    const items=recent?head.recent_errors:head.error_notices
    for (const note of items) {
      const row=document.createElement('div')
      row.className='ve-row'
      row.dataset.logNotice=note.line
      const message=document.createElement('span')
      message.className='ve-fill ve-ellipsis'
      message.textContent='错误提醒 · '+note.count+' 次　'+note.text
      message.title=note.text
      row.append(message)
      function link(title,line,offset) {
        const button=document.createElement('button')
        button.type='button'
        button.className='btn'
        button.textContent=title+'第 '+line+' 行'
        button.title='ccx.log · 字节偏移 '+offset
        button.onclick=()=>{level.value=search.value='';return load(Math.ceil(line/size),line)}
        row.append(button)
      }
      link(note.count===1?'':'首次 · ',note.line,note.offset)
      if (note.count>1)link('末次 · ',note.last_line,note.last_offset)
      list.append(row)
    }
    if (recent&&!items.length)list.append('最近 60 秒无新增错误。')
    if (!recent&&head.unlisted_errors)list.append('另有 '+head.unlisted_errors+' 行错误未列入提醒。')
  }
  function status() {
    const delta=head.total_lines-visible.total_lines
    field('state').textContent=following?'正在跟随末尾':'滚动已暂停，仍在采集'+(delta?' · 新增 '+delta+' 行':'')
    field('summary').textContent='ccx.log · 求解中 · 解析器 v1 · 共 '+head.total_lines+' 行 · 错误 '+head.error_count+
      ' · 警告 '+head.warning_count+' · 采集时间 '+new Date(head.observed_at).toLocaleTimeString()
    pause.textContent=following?'暂停滚动':'跟随末尾'
    resume.hidden=following||through>=head.total_lines
    resume.textContent='续读新增 · 第 '+(through+1)+' 行'
    field('page').textContent=visible.page?'片段 '+visible.segment+' · 第 '+visible.page+' / '+head.pages+' 页 · 显示 '+shown+' 行':'等待首行'
    field('prev').disabled=visible.page<=1
    field('next').disabled=!visible.page||visible.page>=head.pages
  }
  function render(jump=0) {
    if (!visible)return
    const query=search.value.toLowerCase()
    const lines=visible.lines.filter(row=>row.line>skip&&(!level.value||level.value===row.level)&&row.text.toLowerCase().includes(query))
    shown=lines.length
    text.textContent=lines.length?'':visible.page?'本页没有匹配行。':'等待完整日志行…'
    let hit
    for (const row of lines) {
      const span=document.createElement('span')
      span.dataset.logLine=row.line
      span.title='ccx.log · 字节偏移 '+row.offset
      span.textContent=row.line+'  '+levels[row.level]+'  '+row.text+'\n'
      if (row.level==='warning')span.style.color='#ffdc93'
      if (row.level==='error')span.style.color='#ffb7b7'
      if (jump===row.line) {
        span.dataset.logHit=''
        span.style.background='#613547'
        hit=span
      }
      text.append(span)
    }
    text.scrollTop=following?text.scrollHeight:0
    hit?.scrollIntoView({block:'nearest'})
  }
  async function load(wanted,jump=0,continuation=false,tail=false) {
    if (!active())return
    const token=++serial
    pending=true
    if (wanted!=='latest')following=false
    if (!head)field('state').textContent='正在核对本次运行…'
    try {
      const raw=await request(path+'/log/live/'+identity.run_id+'/'+wanted)
      if (!active()||serial!==token)return
      const record=checkedLivePage(identity,raw,wanted,head,visible)
      // 断线或一次跨过多页时，不能只用最新 50 行覆盖尚未展示的中间行。
      if(following&&!tail&&through&&record.lines[0]?.line>through+1)following=false
      if(continuation&&!record.lines.some(row=>row.line===through+1))throw Error('续读行号不连续。')
      const update=!head||!equal(record,head,['error_notices','unlisted_errors','recent_errors'])
      head=record
      field('tools').hidden=false
      if (update)notices()
      if (!visible||following||wanted!=='latest') {
        const changed=!visible||!same(visible.lines,record.lines)||skip
        skip=continuation?through:0
        if(continuation)level.value=search.value=''
        if(following||continuation||record.lines[0]?.line<=through+1)
          through=Math.max(through,record.lines.at(-1)?.line||0)
        visible=record
        if (changed||jump||wanted!=='latest')render(jump)
      }
      status()
    } catch (error) {
      if (active()&&serial===token)field('state').textContent='暂时无法核实实时日志。'+error.message+(head?' 保留上次核实的内容。':'')
    } finally {
      if (serial===token)pending=false
    }
  }
  const poll=()=>{if (!pending&&active())return load('latest')}
  range.onchange=notices
  level.onchange=search.oninput=()=>{if (active()&&visible){render();status()}}
  field('prev').onclick=()=>load(visible.page-1)
  field('next').onclick=()=>load(visible.page+1)
  resume.onclick=()=>{
    if(!resume.hidden)return load(Math.ceil((through+1)/size),through+1,true)
  }
  pause.onclick=()=>{
    following=!following
    status()
    if (following) {
      text.scrollTop=text.scrollHeight
      return load('latest',0,false,true)
    }
  }
  log.ontoggle=()=>{
    ++serial
    pending=false
    if (log.open)return poll()
  }
  return {
    poll(){offline=false;return poll()},
    suspend(){
      ++serial
      offline=true
      pending=false
      field('tools').hidden=true
      field('state').textContent='暂时无法核实运行，已暂停读取日志。'
    },
  }
}
