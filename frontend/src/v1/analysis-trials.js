// 第 04、05、12 章。与正式工作页共用对象身份，模拟票据仅存在于本机试验归档。
import {benchKind,comparison,download,parameterFields,preview,readParameters} from './analysis-bench.js'
import {samples,compareReadings,readingPair} from './trial-points.js'
import {identity,checkReceipt,checkHistory,checkExtraction} from './trial-evidence.js'
import {mountCurves} from './trial-curves.js'
import {same} from './mechanics-state.js'

export {checkReceipt}
const version=scope=>[scope.revision||'未编号',scope.snapshot_id].filter(Boolean).join(' · ')

export function canSimulate(view,node){
  return !!view.session?.hasAnalysisTrials&&!!benchKind(node.kind)&&
    !node.standalone&&!node.counterpart&&!view.s.systemKey&&!view.s.recoveredFrom&&
    view.db().systems.some(row=>row[0]===view.sys()&&row[6]==='user')
}

export function trialScope(view,node,groupCase){
  const tab=view.active(),part=view.node(node.input),cases=view.flowCases(node)
  const activeId=groupCase||view.s.activeCase?.[node.id]||cases[0]?.id
  const current=cases.find(c=>c.id===activeId)
  if(!canSimulate(view,node)||view.node(node.id)!==node||
      (groupCase?tab?.k!=='flow':tab?.k!=='cae'||tab.id!==node.id)||
      tab.vtLook||tab.readOnly||!part||!current||current.historic||current.readOnly||
      current!==cases[0]&&current.trialCase!==true)throw Error('请在原自建系统打开可编辑的分析工况。')
  return {project_id:view.session.projectId,system_id:view.sys(),object_id:part.id,analysis_id:node.id,
    analysis:benchKind(node.kind),case_id:current.id,revision:node.rev||'',snapshot_id:node.vtSnap||''}
}

export async function trialRequest(session,scope,op,data,check){
  const {workspace}=session
  const writing=['preflight','freeze','submit'].includes(op)
  const headers={'X-VE-Workspace':workspace,'X-VE-Project-Id':scope.project_id,'Content-Type':'application/json'}
  const res=await fetch('/api/personal/analysis-trials/'+op,{method:'POST',headers,
    body:JSON.stringify({scope,revision:session.revision,...data})})
  check()
  if(res.headers.get('X-VE-Workspace')!==workspace)throw Error('工作区已切换。')
  const result=await res.json()
  check()
  if(!res.ok)throw Error(result.detail||'未完成模拟操作，请核对本机服务。')
  if(result.source!=='simulation'||result.adoptable!==false||writing&&!same(scope,result.scope))
    throw Error('返回的工况或模拟来源不符。')
  return result
}

function summary(record,label,E){
  const values=Object.entries(record.params.values).map(([k,v])=>
    '<div class="ce-row"><span>'+label(k)+'</span><b>'+E(JSON.stringify(v))+'</b></div>').join('')
  return values+'<p>输入 SHA-256　'+E(record.input_sha256)+'</p>'
}

function records(rows,E){
  return rows.map((row,i)=>{
    return '<div class="ce-row"><span>'+E(version(row.scope))+' · '+E(row.run_id)+'</span>'+
      '<button type="button" data-extract="'+i+'">提取并核对</button></div>'
  }).join('')||'<p>当前工况还没有模拟票据。</p>'
}

const descriptions={
  harmonic:'单自由度沿 X 接地 · 余弦力峰值 · 相位 0° · 激励表线性插值。',
  transient:'无阻尼单自由度振子 · 固定时间步 · 记录位移、速度和机械能。',
  plastic:'等截面杆 · 理想弹塑性 · 分步加载与卸载，按增量核对残差。',
  buckling:'两端铰支压杆 · 核对预应力来源 · 线性临界力不代表极限载荷。',
  fatigue:'单轴载荷 · 无均值修正 · 按载荷级或雨流循环累计损伤。',
  steady_heat:'等截面一维杆 · 四个单元 · 两端恒温、侧面绝热、无热源。轴向取 +X，两端按外法线计。',
  transient_heat:'核对热源开关、温升与储能，或复核正弦温度场的衰减。',
  thermal_stress:'一维杆 · 核对输入温度场的区域、时刻和来源。分别计算自由膨胀与两端轴向固定。'
}

export function openSimulation(view,node){
  const {session,esc:E}=view,tab=view.active(),workspace=session.workspace
  const kind=benchKind(node.kind)
  view.modal('工况模拟 · '+node.kind,'<section class="ce-modal" data-simulation>正在读取当前工况…</section>',body=>{
    const box=body.querySelector('[data-simulation]'),find=selector=>box.querySelector(selector)
    let scope,form,selection,labels,defaults,busy=false
    const alive=()=>box.isConnected&&view.active()===tab&&session===view.session&&session.workspace===workspace
    const label=key=>E(labels[key]||key)
    function check(){
      if(!alive()||!same(scope,trialScope(view,node)))throw Error('工程、对象或工况已变化，请重开模拟。')
    }
    function reset(){
      selection=null
      find('[data-stage]').replaceChildren()
      find('[data-output]').replaceChildren()
      find('[role=alert]').textContent=''
    }
    async function action(work){
      if(busy)return
      box.inert=busy=true
      const error=find('[role=alert]')
      if(error)error.textContent=''
      try{await work()}
      catch(e){
        if(alive())(find('[role=alert]')||box).textContent=e.message
      }finally{box.inert=busy=false}
    }
    async function request(op,data={}){
      check()
      const writing=['preflight','freeze','submit'].includes(op)
      if(writing){
        const issue=view.flowInputIssue?.(view.s,node,view.flowCases(node)[0].id)
        if(issue)throw Error(issue)
      }
      if(!await session.flush())throw Error('工程保存失败，未发送模拟请求。')
      check()
      return trialRequest(session,scope,op,data,check)
    }
    async function history(){
      const list=find('[data-tickets]')
      list.replaceChildren()
      const {tickets}=await request('history')
      checkHistory(scope,tickets)
      list.innerHTML=records(tickets,E)
      async function read(prior){
        const record=await request('extract',identity(prior))
        return checkExtraction(scope,prior,record)
      }
      async function recheck(record){
        if(!same(await read(record),record))throw Error('模拟原件或回读结果已变化，请重新提取。')
      }
      for(const button of list.querySelectorAll('[data-extract]')){
        button.onclick=()=>action(async()=>{
          reset()
          const index=Number(button.dataset.extract)
          const record=await read(tickets[index])
          const out=find('[data-output]'),points=samples(record,label)
          const save=rows=>(...args)=>action(async()=>{
            for(const row of rows)await recheck(row)
            view.download(...args)
          })
          const options=tickets.map((row,i)=>i===index?'':'<option value="'+i+'">'+E(version(row.scope))+' · '+E(row.run_id)+'</option>').join('')
          out.innerHTML='<hr><h4>'+(record.prior?'旧版记录 · 只读':'本次模拟 · 只读')+' · '+E(version(record.scope))+'</h4>'+
            '<p>票据 '+E(record.ticket_id)+'<br>运行 '+E(record.run_id)+'<br>请求 '+E(record.request_id)+
            '<br>冻结 '+E(record.freeze_id)+' · '+E(record.params.adapter)+' · SI'+
            '<br>原始输出 SHA-256　'+E(record.output_sha256)+'</p>'+
            preview(record,label,E)+points.table+comparison(record.comparison,label,E)+
            '<div class="ve-act"><button data-export>导出模拟记录</button><button data-csv>导出读数 CSV</button>'+
            '<button data-load>从原输入继续</button></div>'+
            (options?'<div class="ve-act"><select aria-label="对比运行">'+options+'</select><button data-diff>对比运行</button></div><section data-delta></section>':'')
          mountCurves(find('[data-curves]'),[points],[record],label,save([record]))
          if(options){
            const diff=find('[data-delta]'),select=out.querySelector('select')
            select.onchange=()=>diff.replaceChildren()
            find('[data-diff]').onclick=()=>action(async()=>{
              diff.replaceChildren()
              await recheck(record)
              const other=await read(tickets[Number(select.value)])
              const pair=readingPair(record,other),both=[record,other]
              diff.innerHTML=compareReadings(record,other,label,E,pair)+
                (pair.csv?'<section data-overlay></section><button data-delta-csv>导出对比 CSV</button>':
                  '<h4>B · 独立读数</h4><section data-other></section>')+
                '<button data-pair-json>导出两次模拟记录</button>'
              if(pair.csv){
                mountCurves(find('[data-overlay]'),[pair.x,pair.y],both,label,save(both))
                find('[data-delta-csv]').onclick=()=>save(both)(pair.csv(),record.run_id+'-'+other.run_id+'.csv','text/csv;charset=utf-8')
              }else mountCurves(find('[data-other]'),[pair.y],[other],label,save([other]),'B')
              find('[data-pair-json]').onclick=()=>save(both)(JSON.stringify({source:'simulation',adoptable:false,
                comparable:!!pair.csv,reason:pair.reason||'',runs:both}),record.run_id+'-'+other.run_id+'.json')
              diff.scrollIntoView({block:'nearest'})
            })
          }
          find('[data-export]').onclick=()=>action(async()=>{await recheck(record);download(record)})
          find('[data-csv]').onclick=()=>save([record])(points.csv(),record.run_id+'.csv','text/csv;charset=utf-8')
          find('[data-load]').onclick=()=>{fill(record.params.values);form.scrollIntoView({block:'nearest'})}
          out.scrollIntoView({block:'start'})
        })
      }
    }
    function fill(values){
      reset()
      defaults=values
      find('.ve-grid').innerHTML=parameterFields(values,label,E)
    }
    async function saveCase(duplicate){
      check()
      const params=readParameters(form,defaults,labels)
      if(!selection||!same(selection.params.values,params))throw Error('参数已变化，请重新预检查。')
      const prior=node.cases,cases=view.flowCases(node),state=view.s
      const name=find('[data-case-title]').value.trim()
      if(!name||name.length>60||/[<>\p{Cc}]/u.test(name)||cases.some(c=>(duplicate||c.id!==scope.case_id)&&c.name===name))
        throw Error('请填写不重复的工况名。')
      const values={name,trialValues:structuredClone(params)}
      const active=state.activeCase?.[node.id]
      const id=duplicate?view.uid('case'):scope.case_id
      const updated=duplicate?[...cases,{id,...values,trialCase:true,rev:node.rev||'',status:'待模拟'}]:
        cases.map(c=>c.id===id?{...c,...values}:c)
      node.cases=updated
      state.activeCase??={}
      state.activeCase[node.id]=id
      try{
        if(!await session.flush())throw Error('工况未保存，请核对本地保存点。')
      }catch(error){
        if(node.cases===updated)node.cases=prior
        if(state.activeCase[node.id]===id)state.activeCase[node.id]=active
        view.save()
        throw error
      }
      if(!alive())return
      view.close()
      view.render()
      view.toast('工况已保存。可在关系图中按工况打组。')
    }
    function draw(){
      const stage=find('[data-stage]'),frozen=!!selection.freeze_id
      const heading=frozen?'输入已冻结':'预检查通过'
      stage.innerHTML='<article><h4>'+heading+' · '+E(selection.params.adapter)+'</h4>'+
        summary(selection,label,E)+(frozen?'<p>冻结号　'+E(selection.freeze_id)+'</p>':'')+
        '<div class="ve-act"><button type="button" class="primary" data-next>'+
        (frozen?'确认模拟':'冻结输入')+'</button></div>'+
        (frozen?'':'<label class="ve-field">工况名称<input data-case-title maxlength="60" value="'+
          E(view.flowCases(node).find(c=>c.id===scope.case_id).name)+'"></label>'+
          '<div class="ve-act"><button data-store-case>保存工况参数</button><button data-copy-case>另存为新工况</button></div>')+'</article>'
      if(!frozen){
        find('[data-store-case]').onclick=()=>action(()=>saveCase(false))
        find('[data-copy-case]').onclick=()=>action(()=>saveCase(true))
      }
      const next=find('[data-next]')
      next.onclick=()=>action(async()=>{
        const params=readParameters(form,defaults,labels)
        if(!same(params,selection.params.values)){reset();throw Error('输入已改变，请重新预检查。')}
        const {input_sha256,freeze_id}=selection
        if(!frozen){
          const result=await request('freeze',{params,input_sha256})
          if(!result.freeze_id||result.input_sha256!==input_sha256||!same(result.params,selection.params))
            throw Error('冻结前后输入不符。')
          selection=result
          draw()
          return
        }
        const request_id=selection.requestId??=crypto.randomUUID()
        next.textContent='重送原请求'
        const ticket=await request('submit',{freeze_id,input_sha256,request_id,confirmed:true})
        checkReceipt(ticket)
        if(ticket.freeze_id!==freeze_id||ticket.input_sha256!==input_sha256||ticket.request_id!==request_id)
          throw Error('回执与本次请求不符。')
        delete selection.requestId
        next.textContent='确认重新模拟'
        stage.querySelector('[data-receipt]')?.remove()
        const receipt=document.createElement('p')
        receipt.dataset.receipt=''
        receipt.textContent='模拟完成 · '+ticket.run_id+'。请选择票据提取原始输出。'
        stage.append(receipt)
        await history()
      })
      next.scrollIntoView({block:'nearest'})
    }
    action(async()=>{
      if(!await session.flush()||!session.projectId)throw Error('请先保存工程。')
      scope=trialScope(view,node)
      check()
      const res=await fetch('/api/personal/analysis-bench/'+kind,{headers:{'X-VE-Workspace':workspace}})
      if(!res.ok||res.headers.get('X-VE-Workspace')!==workspace)throw Error('无法读取模拟参数。')
      const preset=await res.json()
      check()
      if(preset.kind!==kind)throw Error('模拟参数与当前分析类型不符。')
      labels=preset.labels
      if(kind==='fatigue'){
        const {levels,...rest}=preset.chapter12
        preset.history={...rest,history:[[0,100e6],[1,-100e6],[2,100e6]]}
      }
      const current=view.flowCases(node).find(c=>c.id===scope.case_id)
      const context=[view.node(scope.object_id).name,node.name,current.name,version(scope)]
      box.innerHTML='<h4>'+E(context.join(' · '))+'</h4>'+
        '<p>本机合成验证 · SI 单位。使用独立小模型，不读取 CAD，不启动工程求解。模拟记录不参与采信。</p>'+
        '<p>'+descriptions[kind]+'</p>'+
        '<form><div class="ve-grid" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:0 12px"></div>'+
        '<div class="ve-act"><button type="button" data-preset="params">第 10 章参数</button>'+
        '<button type="button" data-preset="chapter12">第 12 章参数</button>'+
        (kind==='fatigue'?'<button type="button" data-preset="history">雨流计数</button>':'')+
        '<button type="submit" class="primary">预检查</button></div></form>'+
        '<div role="alert" class="ve-red"></div><div class="ce-aux" data-stage aria-live="polite"></div>'+
        '<hr><h4>本工况模拟记录 · 最近 100 条</h4><div data-tickets class="ce-aux"></div>'+
        '<section data-output class="ce-aux" aria-live="polite"></section>'
      form=find('form')
      const saved=current.trialValues
      const allowed=[preset.params,preset.chapter12,preset.history].some(p=>p&&saved&&same(Object.keys(p).sort(),Object.keys(saved).sort()))
      fill(allowed?saved:preset.params)
      if(saved&&!allowed)find('[role=alert]').textContent='已保存的参数字段无法匹配。当前显示参考参数，请核对后再使用。'
      for(const button of form.querySelectorAll('[data-preset]'))button.onclick=()=>fill(preset[button.dataset.preset])
      form.oninput=reset
      form.onsubmit=event=>{
        event.preventDefault()
        action(async()=>{
          reset()
          const params=readParameters(form,defaults,labels)
          const result=await request('preflight',{params})
          if(!same(result.params.values,params))throw Error('预检查返回的参数不一致。')
          selection=result
          draw()
        })
      }
      await history()
    })
  },720)
}
