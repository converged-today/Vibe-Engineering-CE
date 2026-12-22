// 本机登记仅用于定位。详情、运行输出和日志必须走原票据核验。
import {kinds,mechanicsName,same} from './mechanics-state.js'
import {fingerprint} from './portable.js'
import {projectActivity} from './project-activity.js'

const states={queued:'排队',running:'运行中',completed:'执行完成',failed:'失败',
  incomplete:'输出不完整',canceled:'已取消',unknown:'待核实'}
const meshKinds=['contact',...kinds]
const digest=x=>typeof x==='string'&&/^[0-9a-f]{64}$/.test(x)
const valid=(x,prefix)=>typeof x==='string'&&new RegExp('^'+prefix+'-[a-f0-9]{32}$').test(x)
const value=x=>typeof x==='string'&&x.trim().length>0
const positive=x=>Number.isSafeInteger(x)&&x>0
const cursorOk=c=>typeof c==='string'&&/^[a-f0-9]{32}\.(0|[1-9][0-9]{0,8})$/.test(c)
const fail=()=>{throw Error('本机作业与查询范围不符，请刷新后核对。')}
const terminals=['completed','failed','incomplete','canceled']
const stages={submitted:'提交',started:'启动',stop_requested:'请求停止',terminal:'终态'}
const events={submitted:'已提交',started:'已启动',stop_requested:'已请求停止'}
const encoder=new TextEncoder()

// 服务端时间精确到微秒。Date.parse 单独使用会把同毫秒内的多个阶段误作同时发生。
function instant(text){
  const match=typeof text==='string'&&/^(\d{4}-\d\d-\d\d)T([01]\d|2[0-3]):\d\d:\d\d(?:\.(\d{1,6}))?(?:Z|[+-]\d\d:\d\d)$/.exec(text)
  if(!match||!Number.isFinite(Date.parse(text))||new Date(match[1]).toISOString().slice(0,10)!==match[1])fail()
  return BigInt(Date.parse(text))*1000n+BigInt((match[3]||'').padEnd(6,'0').slice(3))
}

async function timelineEvent({source,row,event},stage){
  if(!digest(event?.id)||typeof event.kind!=='string'||!event.kind.startsWith('job.'))fail()
  const kind=event.kind.slice(4),terminal=terminals.includes(kind)
  const phase=terminal?'terminal':kind
  if(!terminal&&!Object.hasOwn(events,kind)||stage&&stage!==phase||terminal&&kind!==row.status)fail()
  const {job_id,ticket_id,request_id,input_sha256,run_id,status,submitted_at,started_at,stop_requested_at,finished_at}=row
  // 旧票据只显示实际记录的时刻。撤销排队和运行中登记停止是两条独立路径。
  if((started_at!=null||stop_requested_at!=null||['running','completed','incomplete'].includes(status))&&!run_id||
      status==='queued'&&run_id||finished_at!=null&&!terminals.includes(status)||
      status==='canceled'&&run_id&&stop_requested_at==null)fail()
  const times=[submitted_at,started_at,stop_requested_at,finished_at]
  const rank=Object.keys(stages).indexOf(phase)
  if(!value(event.at)||times[rank]!==event.at)fail()
  let last
  for(const t of times){
    if(t==null)continue
    const now=instant(t)
    if(last!=null&&now<last)fail()
    last=now
  }
  // 提交事件在启动前已登记，之后产生的运行号不参与该事件的身份。
  const key=[source,job_id,ticket_id,request_id,input_sha256,kind==='submitted'?'':run_id||'',kind,event.at]
  if(await fingerprint(encoder.encode(key.join('\0')))!==event.id)fail()
  return {at:instant(event.at),job_id,rank}
}

function ordered(a,b){
  return a.at>b.at||a.at===b.at&&(a.job_id>b.job_id||a.job_id===b.job_id&&a.rank>b.rank)
}

// 每次刷新建立新的列表快照。翻回同一页可以重复读取，其他位置不能再出现同一事件。
function checkPage(previous,params,token,offset,items,order,revision){
  const {cursor,...filters}=params
  const snapshot=cursor?previous:{token,filters,revision,ids:new Map(),tickets:new Map(),pages:new Map()}
  if(!snapshot||token!==snapshot.token||revision!==snapshot.revision||!same(filters,snapshot.filters)||
      !items.length&&cursor)fail()
  const {ids,tickets,pages}=snapshot
  const before=pages.get(offset-Number(params.limit)),after=pages.get(offset+Number(params.limit))
  if(before&&!ordered(before.end,order[0])||after&&!ordered(order.at(-1),after.start))fail()
  const stored=pages.get(offset),keys=items.map(item=>item.event.id)
  if(stored&&!same(keys,stored.keys))fail()
  const additions=new Map(),references=new Map()
  items.forEach(({row,origin,event},i)=>{
    if(i&&!ordered(order[i-1],order[i]))fail()
    const evidence={row,origin}
    const prior=tickets.get(row.ticket_id)||additions.get(row.ticket_id)
    if(prior&&!same(evidence,prior))fail()
    additions.set(row.ticket_id,evidence)
    for(const key of [row.job_id,row.request_id,row.run_id,event.id]){
      if(!key)continue
      const owner=key===event.id?offset+i:row.ticket_id
      const old=ids.get(key)??references.get(key)
      if(old!=null&&old!==owner)fail()
      references.set(key,owner)
    }
  })
  pages.set(offset,{keys,start:order[0],end:order.at(-1)})
  for(const [id,owner] of references)ids.set(id,owner)
  for(const [id,evidence] of additions)tickets.set(id,evidence)
  return snapshot
}

function summary(source,t){
  if(!valid(t?.job_id,'job')||!valid(t.ticket_id,'ticket')||!value(t.request_id)||!digest(t.input_sha256)||
    !Number.isFinite(Date.parse(t.submitted_at))||!Object.hasOwn(states,t.status)||
    (t.run_id!=null&&!valid(t.run_id,'run'))||t.status==='completed'&&!t.run_id)fail()
  const {job_id,ticket_id,request_id,input_sha256,submitted_at,run_id,status,stop_requested_at}=t
  const row={summary:true,job_id,ticket_id,request_id,input_sha256,submitted_at,run_id,status,stop_requested_at}
  const {model_id,normalized_sha256,name,analysis,mesh_id,candidate_sha256,report_plan_sha256}=t
  if(source==='r05'){
    if(model_id!=null||mesh_id!=null)fail()
    return row
  }
  if(source==='inp'){
    if(!valid(model_id,'model')||!digest(normalized_sha256)||!value(name)||!['static','frequency'].includes(analysis)||
        mesh_id!=null||report_plan_sha256!=null&&!digest(report_plan_sha256))fail()
    return {...row,model_id,normalized_sha256,name,analysis,report_plan_sha256}
  }
  if(!meshKinds.includes(source)||!model_id?.startsWith(source+'-')||!digest(model_id.slice(source.length+1))||
    !digest(mesh_id)||!digest(candidate_sha256))fail()
  return {...row,model_id,candidate_sha256,mesh_id,analysis:source,name:mechanicsName(source)+' · '+model_id.slice(-8)}
}

export function jobQuery(view){
  const {session,s}=view,{workspace,projectId}=session,system=view.sys()
  const catalog=view.db().systems.find(xs=>xs[0]===system)?.[1]
  const active=()=>session===view.session&&s===view.s&&session.workspace===workspace&&session.projectId===projectId&&
    system===view.sys()&&catalog===view.db().systems.find(xs=>xs[0]===system)?.[1]
  let sequence=0,snapshot
  async function read(params){
    if(!active()||!workspace||!projectId||!catalog)fail()
    const timeline=params.mode==='timeline'
    if(params.stage!=null&&(!timeline||!Object.hasOwn(stages,params.stage)))fail()
    const n=++sequence,q=new URLSearchParams(params)
    const res=await fetch('/api/personal/job-browser?'+q,{
      headers:{'X-VE-Workspace':workspace,'X-VE-Project-Id':projectId},
      cache:'no-store',signal:AbortSignal.timeout(20000)})
    const data=await res.json()
    if(n!==sequence||!active())return null
    if(res.headers.get('X-VE-Workspace')!==workspace)fail()
    if(!res.ok)throw Error(typeof data?.detail==='string'?data.detail:'本机作业暂不可查询，请刷新。')
    const limit=Number(params.limit),offset=Number(params.cursor?.split('.')[1]||0)
    const token=(params.cursor||data?.cursor)?.split('.')[0]
    if(data?.project_id!==projectId||data.mode!==params.mode||!positive(data.revision)||
       !Array.isArray(data.items)||data.items.length>limit||
       data.cursor!==null&&(!cursorOk(data.cursor)||data.cursor!==token+'.'+(offset+limit)||data.items.length!==limit)||
       (data.previous_cursor??null)!==(offset?token+'.'+(offset-limit):null))fail()
    const seen=new Set()
    const items=data.items.map(({source,ticket,origin,event})=>{
      const row=summary(source,ticket)
      if(!timeline&&seen.has(row.ticket_id)||params.status&&row.status!==params.status)fail()
      seen.add(row.ticket_id)
      if(params.mode==='unassigned'){
        if(origin!==null)fail()
      }else if(source==='r05'||!positive(origin?.checkpoint)||origin.checkpoint>data.revision||!value(origin.revision)||
        !/^(inp|step)\.[a-f0-9-]{36}\.[a-f0-9]{64}$/.test(row.request_id)||
        ['catalog','system','node','case_id'].some(k=>!value(origin[k])||params[k]&&origin[k]!==params[k])||
        row.request_id.startsWith('inp.')&&(source!=='inp'||!value(origin.object_id))||
        row.request_id.startsWith('step.')&&(!digest(origin.mesh_id)||!value(origin.strategy_id)||
          source==='inp'&&row.analysis!=='frequency'||row.mesh_id&&row.mesh_id!==origin.mesh_id))fail()
      if(params.mode==='events'&&(!digest(event?.id)||!Number.isFinite(Date.parse(event.at))||
         event.kind!=='job.'+row.status||!terminals.includes(row.status)))fail()
      if(timeline)Object.assign(row,{started_at:ticket.started_at,finished_at:ticket.finished_at})
      return {row,origin,event:timeline||params.mode==='events'?event:null}
    })
    if(timeline){
      const order=await Promise.all(items.map((item,i)=>timelineEvent({...item,source:data.items[i].source},params.stage)))
      if(n!==sequence||!active())return null
      snapshot=checkPage(snapshot,params,token,offset,items,order,data.revision)
    }else snapshot=null
    return {items,revision:data.revision,cursor:data.cursor,previous:data.previous_cursor}
  }
  return {catalog,system,read,active}
}

export function jobBrowser(view,open){
  if(!view.session.hasJobBrowser)return {launch:()=>''}
  const {esc:E}=view
  const option=(id,name)=>'<option value="'+E(id)+'">'+E(name)+'</option>'
  const options=map=>Object.entries(map).map(([id,name])=>option(id,name)).join('')
  function show(){
    const query=jobQuery(view),db=view.db()
    view.modal('本机作业查询',
      '<form data-job-browser><div class="ve-row" style="flex-wrap:wrap">'+
      '<select aria-label="查询范围" name="mode">'+options({jobs:'已关联作业',timeline:'作业时间线',events:'终态事件',unassigned:'工作区未关联'})+'</select>'+
      '<select aria-label="事件阶段" name="stage" hidden disabled>'+option('','全部阶段')+options(stages)+'</select>'+
      '<select aria-label="作业状态" name="status">'+option('','全部状态')+options(states)+'</select>'+
      '<button class="btn" type="submit">刷新</button>'+
      (view.session.hasProjectActivity?'<button class="btn" type="button" data-stream>工程事件</button>':'')+'</div>'+
      '<div class="ve-row" data-scope style="flex-wrap:wrap;margin-top:8px">'+
      '<select aria-label="目录项目" name="catalog">'+option('','所有项目')+db.catalog.map(([id,name])=>option(id,name+' · '+id)).join('')+'</select>'+
      '<select aria-label="所属系统" name="system"></select>'+
      '<input name="node" aria-label="对象编号" placeholder="对象编号" size="12">'+
      '<input name="case_id" aria-label="工况编号" placeholder="工况编号" size="12"></div></form>'+
      '<p class="ve-sub" data-summary></p><div data-results></div>'+
      '<div class="ve-act"><button class="btn" data-prev>上一页</button><button class="btn" data-next>下一页</button></div>',body=>{
        const el=k=>body.querySelector('[data-'+k+']'),form=el('job-browser'),fields=form.elements
        el('stream')?.addEventListener('click',()=>query.active()&&projectActivity(view))
        const systems=()=>{
          fields.system.innerHTML=option('','全部系统')+db.systems.filter(xs=>!fields.catalog.value||xs[1]===fields.catalog.value)
            .map(([id,,name])=>option(id,name+' · '+id)).join('')
        }
        fields.catalog.value=query.catalog
        systems()
        fields.system.value=query.system
        let generation=0
        const filters=()=>{
          const args={mode:fields.mode.value,limit:'10'}
          if(args.mode==='timeline'&&fields.stage.value)args.stage=fields.stage.value
          for(const k of ['status','catalog','system','node','case_id']){
            if(k!=='status'&&args.mode==='unassigned')continue
            const v=fields[k].value.trim()
            if(v)args[k]=v
          }
          return args
        }
        async function load(cursor=null,number=1){
          const gen=++generation,params=filters(),key=JSON.stringify(params)
          const valid=()=>gen===generation&&body.isConnected&&query.active()&&key===JSON.stringify(filters())
          const timeline=params.mode==='timeline'
          fields.stage.hidden=fields.stage.disabled=!timeline
          el('scope').hidden=params.mode==='unassigned'
          el('summary').textContent='正在核对本机票据与保存点…'
          el('results').replaceChildren()
          el('prev').disabled=el('next').disabled=true
          try{
            const page=await query.read(cursor?{...params,cursor}:params)
            if(!valid()||!page)return
            el('summary').textContent='第 '+number+' 页 · 保存点 '+page.revision+' · '+
              (timeline?'按发生时间倒序。作业状态以查询时为准，停止请求需核对最终回执。':
               params.mode==='events'?'仅列已登记结束时间的关联票据，结果需另行核验。':
               params.mode==='jobs'?'按提交时的工程与工况查询，点击票据复核原运行。':'仅工作区可见，缺少可核验来源，不计入任何项目。')
            if(!page.items.length)el('results').textContent=timeline?'没有匹配的事件。':'没有匹配的作业。'
            for(const {row,origin,event} of page.items){
              const line=document.createElement('div')
              line.className='ve-box'
              line.dataset.job=row.job_id
              if(event)line.dataset.event=event.kind
              const state=row.status==='canceled'?(row.run_id?'已停止':'已撤销排队'):states[row.status]
              const label=timeline?(events[event.kind.slice(4)]||state):''
              const source=origin?[origin.catalog,origin.system,origin.node,'工况 '+origin.case_id,
                origin.strategy_id?'方案 '+origin.strategy_id:'',origin.revision,origin.snapshot_id,'保存点 '+origin.checkpoint].filter(Boolean).join(' · '):'未关联'
              line.innerHTML='<div class="ve-row" style="flex-wrap:wrap"><b class="ve-ellipsis">'+E(row.name||'R05')+'</b>'+
                (timeline?'<strong>事件 · '+E(label)+'</strong>':'')+'<span class="ve-tag">'+
                E(timeline?'当前 · '+state:states[row.status])+'</span><span class="ve-fill"></span><button class="btn" data-ticket>原票据</button></div>'+
                '<p style="overflow-wrap:anywhere">'+E(source)+'</p><span class="ve-sub" style="overflow-wrap:anywhere">'+
                E([timeline?event.at:new Date(event?.at||row.submitted_at).toLocaleString(),row.ticket_id,
                  timeline&&event.kind==='job.submitted'?null:row.run_id].filter(Boolean).join(' · '))+'</span>'
              line.querySelector('[data-ticket]').onclick=()=>valid()?open(row):view.toast('查询条件已变化，请刷新。')
              el('results').append(line)
            }
            el('prev').disabled=!page.previous
            el('next').disabled=!page.cursor
            el('prev').onclick=()=>valid()&&load(page.previous,number-1)
            el('next').onclick=()=>valid()&&load(page.cursor,number+1)
          }catch(error){if(valid())el('summary').textContent=error.message}
        }
        form.onsubmit=e=>{e.preventDefault();void load()}
        form.onchange=e=>{
          if(e.target.tagName!=='SELECT')return
          if(e.target===fields.catalog)systems()
          void load()
        }
        form.oninput=e=>{
          if(e.target.tagName!=='INPUT')return
          generation++
          el('results').replaceChildren()
          el('prev').disabled=el('next').disabled=true
          el('summary').textContent='按回车或刷新查询。'
        }
        void load()
      },750)
  }
  view.actions.jobBrowser=show
  return {launch:()=>view.button('jobBrowser','作业查询','search')}
}
