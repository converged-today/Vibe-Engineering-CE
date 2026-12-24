// AC-044～051 的独立 SI 算例。只比较本次读数，不接入工程作业或采信记录。
const kinds=new Map([
  ['谐响应分析','harmonic'],['瞬态动力学','transient'],['非线性力学','plastic'],['屈曲分析','buckling'],
  ['疲劳分析','fatigue'],['稳态传热','steady_heat'],['瞬态传热','transient_heat'],['热应力分析','thermal_stress']
])
export const benchKind=name=>kinds.get(name)
const number=x=>Number.isFinite(x)?String(Number(x.toPrecision(7))):'—'

export function parameterFields(values,label,E){
  return Object.entries(values).map(([key,value])=>{
    const complex=typeof value==='object'
    return '<label class="ve-field" style="min-width:0;'+(complex?'grid-column:1/-1':'')+'">'+label(key)+
      (complex?'<textarea name="'+key+'" rows="2" required>'+E(JSON.stringify(value))+'</textarea>':
        '<input name="'+key+'" required '+(typeof value==='number'?'type="number" step="any"':'type="text"')+
        ' value="'+E(String(value))+'">')+'</label>'
  }).join('')
}

export function readParameters(form,values,labels){
  const params={}
  for(const [key,value] of Object.entries(values)){
    const field=form.querySelector('[name='+key+']')
    try{params[key]=typeof value==='object'?JSON.parse(field.value):typeof value==='number'?field.valueAsNumber:field.value}
    catch{throw Error('请检查 '+(labels[key]||key)+' 的 JSON 格式。')}
  }
  return params
}

function chartData(r) {
  const curve=(x,y)=>[x,y,r.curve.map(row=>row[x]),r.curve.map(row=>row[y])]
  switch(r.kind){
    case 'harmonic':return curve('frequency_hz','amplitude_m')
    case 'transient':return curve('time_s','displacement_m')
    case 'plastic':return curve('strain','stress_pa')
    case 'buckling':return ['positions_m','一阶归一化横移',r.positions_m,r.curve[0].shape]
    case 'fatigue':return ['载荷段序号','累计损伤',r.cycles.map((_,i)=>i+1),
      r.cycles.reduce((a,row)=>{a.push((a.at(-1)||0)+row.damage);return a},[])]
    case 'steady_heat':return ['x_m','temperature_k',r.field.x_m,r.field.temperature_k]
    case 'transient_heat':return ['time_s',r.center_k?'center_k':'temperature_k',r.time_s,r.center_k||r.temperature_k]
    case 'thermal_stress':return ['x_m','自由端轴向位移（m）',r.x_m,r.free.displacement_x_m]
  }
}

export function preview(result,label,escape) {
  const r=result.observed||result.reference
  const title=result.observed?(result.source==='validation'?'实算回读':'模拟回读'):'解析参考'
  const [x,y,xs,ys]=chartData(r)
  const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys)
  const points=xs.map((v,i)=>[80+502*(v-xmin)/(xmax-xmin||1),132-117*(ys[i]-ymin)/(ymax-ymin||1)].join(',')).join(' ')
  const caption=label(y)+' / '+label(x)+' · '+xs.length+' 个采样点'
  const svg='<svg viewBox="0 0 620 158" role="img" aria-label="'+caption+'" style="display:block;width:100%">'+
    '<path d="M80 14V132H584" fill="none" stroke="#98adbf"/><polyline points="'+points+'" fill="none" stroke="#0879bd" stroke-width="2"/>'+
    '<g font-size="11" fill="currentColor"><text x="75" y="18" text-anchor="end">'+number(ymax)+'</text>'+
    '<text x="75" y="136" text-anchor="end">'+number(ymin)+'</text><text x="80" y="149">'+number(xmin)+'</text>'+
    '<text x="582" y="149" text-anchor="end">'+number(xmax)+'</text></g></svg>'
  const values=Object.entries(r).filter(([key,value])=>key!=='revision'&&Number.isFinite(value))
  if(r.kind==='buckling')for(const m of r.curve)values.push(['第 '+m.mode+' 阶临界力（N）',m.critical_load_n])
  if(r.fixed)values.push(['两端固定轴向应力（Pa）',r.fixed.stress_x_pa],['自由端位移（m）',ys.at(-1)])
  if(r.time_s)values.push(['末时刻温度（K）',ys.at(-1)])
  const cycles=r.cycles?'<h4>'+escape(r.counting)+'</h4>'+
    r.cycles.map((row,i)=>'<div class="ce-row"><span>第 '+(i+1)+' 段 · 幅值 '+number(row.amplitude_pa)+' Pa · '+
      number(row.count)+' 次 / 允许 '+number(row.allowed_cycles)+' 次</span><b>损伤 '+number(row.damage)+'</b></div>').join('')+
    '<p>'+escape(r.safety_status)+'</p>':''
  return '<h4>'+title+' · '+escape(r.model)+'</h4>'+
    (result.observed?'<section data-curves></section>':xs.length?'<p>'+caption+'</p>'+svg:'')+cycles+
    values.map(([k,v])=>'<div class="ce-row"><span>'+label(k)+'</span><b>'+number(v)+'</b></div>').join('')+
    '<details><summary>冻结输入与全部'+title+'</summary><p>SHA-256　'+escape(result.input_sha256)+'</p>'+
    '<pre style="max-height:240px;overflow:auto">'+escape(JSON.stringify(r,null,2))+'</pre></details>'
}

export function comparison(report,label,escape) {
  const rows=report.differences.map(d=>{
    const position=d.path|| (Number.isInteger(d.index)?'第 '+(d.index+1)+' 点':'')
    return '<tr class="'+(d.passed?'':'ve-red')+'"><td>'+label(d.field)+'<small>'+escape(position)+'</small></td>'+
      '<td>'+number(d.reference)+'</td><td>'+number(d.observed)+'</td><td>'+number(d.error)+'</td>'+
      '<td>'+(d.strict?'&lt;':'≤')+number(d.limit)+'</td><td>'+(d.passed?'通过':'偏差')+'</td></tr>'
  })
  return '<h4>'+(report.passed?'读数在算例容差内':'核对未通过')+'</h4>'+
    (report.last_converged?'<p>最后收敛于第 '+report.last_converged.step+' 步、第 '+report.last_converged.increment+' 个增量。</p>':'')+
    report.reasons.map(s=>'<p class="ve-red">'+escape(s)+'</p>').join('')+
    (rows.length?'<div class="vs-table"><table><thead><tr><th>各量代表点</th><th>参考</th><th>回读</th><th>绝对差</th><th>限值</th><th>判定</th></tr></thead>'+
    '<tbody>'+rows.join('')+'</tbody></table></div>':'')
}

export function download(result){
  const link=document.createElement('a')
  const url=URL.createObjectURL(new Blob([JSON.stringify(result)],{type:'application/json'}))
  link.href=url
  link.download=(result.run_id||result.kind+'-'+result.input_sha256.slice(0,12))+'.json'
  link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}

export function openBench(view,node){
  const {esc:E,session}=view,kind=benchKind(node.kind),tab=view.active(),workspace=session.workspace
  if(!kind||!session.hasAnalysisBench||tab?.vtLook||tab?.k!=='cae'||tab.id!==node.id)return
  view.modal('验证算例 · '+node.kind,'<section class="ce-modal" data-bench>正在读取算例…</section>',body=>{
    const box=body.querySelector('[data-bench]'),find=q=>box.querySelector(q)
    let version=0
    const valid=id=>version===id&&box.isConnected&&view.active()===tab&&view.node(node.id)===node&&session.workspace===workspace
    async function request(path='',data,digest){
      const headers={'X-VE-Workspace':workspace}
      if(data)headers['Content-Type']='application/json'
      if(digest)headers['X-VE-Input']=digest
      const res=await fetch('/api/personal/analysis-bench/'+kind+path,{method:data?'POST':'GET',headers,body:data})
      if(res.headers.get('X-VE-Workspace')!==workspace)throw Error('本机工作区已切换，请重开算例。')
      const result=await res.json()
      if(!res.ok)throw Error(result.detail||'算例核对失败。')
      if(result.kind!==kind||digest&&result.input_sha256!==digest)throw Error('回读与当前算例不符。')
      return result
    }
    request().then(presets=>{
      if(!valid(0))return
      const label=k=>E(presets.labels[k]||k)
      if(kind==='fatigue'){
        const {levels,...sn}=presets.chapter12
        presets.history={...sn,history:[[0,100e6],[1,-100e6],[2,100e6]]}
      }
      box.innerHTML='<p>独立小模型 · SI 单位。此处只计算解析参考、比较读数，不启动工程求解，不写入需求或报告。</p>'+
        '<div class="ce-row"><select aria-label="算例参数"><option value="params">第 10 章 · 验收参数</option>'+
        '<option value="chapter12">第 12 章 · 复核参数</option>'+
        (presets.history?'<option value="history">第 12 章 · 雨流计数</option>':'')+
        '</select><button data-reset>恢复参数</button></div>'+
        '<form><div class="ve-grid" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:0 12px"></div>'+
        '<div class="ve-act"><button type="submit" class="primary">冻结并计算参考值</button></div></form>'+
        '<div role="alert" class="ve-red"></div><div data-reference class="ce-aux" aria-live="polite"></div>'
      const choice=find('select'),form=find('form'),out=find('[data-reference]'),err=find('[role=alert]')
      const reset=()=>{version++;out.replaceChildren();err.textContent=''}
      function populate(){
        reset()
        find('.ve-grid').innerHTML=parameterFields(presets[choice.value],label,E)
      }
      find('[data-reset]').onclick=choice.onchange=populate
      populate()
      form.oninput=reset
      form.onsubmit=async event=>{
        event.preventDefault()
        reset()
        const id=version
        try{
          const params=readParameters(form,presets[choice.value],presets.labels)
          out.textContent='正在计算…'
          const frozen=await request('/freeze',JSON.stringify({params}))
          if(!valid(id))return
          out.innerHTML=preview(frozen,label,E)+
            '<div class="ce-row"><button data-download>导出输入与参考值</button><label>核对回读文件<input type="file" accept=".json,application/json"></label></div>'+
            '<p>回读 JSON 保留 schema、kind、params 和 input_sha256，用同结构的独立读数 observed 替换 reference。上限 2 MiB。仅核对读数，不验证运行来源。</p>'+
            '<section data-comparison aria-live="polite"></section>'
          find('[data-download]').onclick=()=>download(frozen)
          const target=find('[data-comparison]')
          find('[type=file]').onchange=async e=>{
            const file=e.target.files[0],revision=++version
            e.target.value=''
            if(!file)return
            target.textContent='正在核对…'
            try{
              if(!file.size||file.size>2*1024*1024)throw Error('请选择 2 MiB 以内的非空回读文件。')
              const report=await request('/verify',file,frozen.input_sha256)
              if(valid(revision))target.innerHTML=comparison(report,label,E)
            }catch(error){if(valid(revision))target.textContent=error.message}
          }
          out.scrollIntoView({block:'nearest'})
        }catch(error){if(valid(id)){out.replaceChildren();err.textContent=error.message}}
      }
    }).catch(error=>{if(valid(0))box.textContent=error.message})
  },720)
}
