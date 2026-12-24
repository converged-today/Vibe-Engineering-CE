// 独立模型仅有离散采样，线段用于辨认趋势。探针、导出和比较均使用原点。
import {header} from './trial-points.js'

const defaults={harmonic:'amplitude_m',transient:'displacement_m',plastic:'stress_pa',buckling:'shape',
  fatigue:'damage',steady_heat:'temperature_k',thermal_stress:'free_m'}
const format=x=>String(Number(x.toPrecision(5)))
const colors=['#076ca9','#bc5608']

export function curveChoices(kind,series){
  const {fields,rows}=series
  if(!rows.length)return []
  if(kind==='buckling')return [...new Set(rows.map(row=>row[0]))].flatMap(mode=>
    ['shape','scaled_rotation'].filter(k=>fields.includes(k)).map(field=>({
      field,mode,x:'position_m',rows:rows.filter(r=>r[0]===mode)
    })))
  const first=defaults[kind]||(fields.includes('center_k')?'center_k':'temperature_k')
  const candidates=fields.filter((k,i)=>i&&!k.endsWith('_index')&&k!=='increment')
  return [first,...candidates.filter(k=>k!==first)].map(field=>({
    field,rows,x:kind==='plastic'?(field==='stress_pa'?'strain':'sample'):fields[0]
  }))
}

export function mountCurves(box,series,records,label,save,side='A'){
  const kind=records[0].observed.kind,choices=curveChoices(kind,series[0])
  if(!choices.length){box.textContent='本次记录没有可绘制的采样点。';return}
  const name=key=>key==='sample'?'顺序增量号':header(label,key)
  const title=c=>c.mode?'第 '+c.mode+' 阶 · '+name(c.field):name(c.field)
  const multiple=records.length===2
  box.innerHTML='<div class="ve-act" style="flex-wrap:wrap;justify-content:flex-start">'+
    choices.map((c,i)=>'<button class="btn" data-curve="'+i+'">'+title(c)+'</button>').join('')+
    '</div><p data-caption></p><div data-chart></div>'+
    '<div class="ve-row"><input type="range" min="1" value="1" style="min-width:50px;flex:1" aria-label="原始采样点">'+
    '<button class="btn" data-svg>导出曲线图</button></div><output data-sample style="overflow-wrap:anywhere"></output>'+
    '<p>拖动滑块或点击曲线附近读取原采样点。连线表示趋势，未插值。'+
    (multiple?'蓝色实线为 A，橙色虚线为 B。':'')+'</p>'
  const q=k=>box.querySelector(k),slider=q('input'),canvas=q('[data-chart]')
  const buttons=[...box.querySelectorAll('[data-curve]')]
  function show(choice,index){
    buttons.forEach((btn,i)=>btn.setAttribute('aria-pressed',String(i===index)))
    const {field,x,rows}=choice
    const xIndex=series[0].fields.indexOf(x),yIndex=series[0].fields.indexOf(field)
    const xs=rows.map((r,i)=>xIndex===-1?i+1:r[xIndex])
    const ys=[rows,...series.slice(1).map(s=>s.rows)].map(table=>table.map(row=>row[yIndex]))
    const xmin=Math.min(...xs),xmax=Math.max(...xs)
    const ymin=Math.min(...ys.flat()),ymax=Math.max(...ys.flat())
    const px=xs.map(v=>xmax===xmin?350:90+504*(v-xmin)/(xmax-xmin))
    const py=ys.map(values=>values.map(v=>ymax===ymin?86:147-120*(v-ymin)/(ymax-ymin)))
    const caption=title(choice)+' / '+name(x)+' · '+rows.length+' 个采样点'
    const height=196+(multiple?17:0)
    q('[data-caption]').innerHTML=caption
    canvas.innerHTML='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 620 '+height+
      '" width="100%" role="img" aria-label="'+caption+'" style="display:block;cursor:crosshair;background:white">'+
      '<g font-size="11" fill="#334155"><text x="90" y="16">'+(records[0].source==='validation'?'算例实算':'独立模拟')+' · '+caption+'</text>'+
      '<path d="M90 26V147H596" fill="none" stroke="#98adbf"/>'+
      '<text x="85" y="32" text-anchor="end">'+format(ymax)+'</text>'+
      '<text x="85" y="147" text-anchor="end">'+format(ymin)+'</text>'+
      '<text x="90" y="163">'+format(xmin)+'</text><text x="594" y="163" text-anchor="end">'+format(xmax)+'</text>'+
      py.map((v,i)=>'<polyline fill="none" stroke="'+colors[i]+'" stroke-width="2" '+(i?'stroke-dasharray="5 3"':'')+
        ' points="'+v.map((y,j)=>px[j]+','+y).join(' ')+'"/><circle fill="'+colors[i]+'" r="4"/>'+
        '<text x="90" y="'+(183+i*17)+'" fill="'+colors[i]+'">'+(i?'B':side)+' · '+records[i].run_id+
        ' · 输出 '+records[i].output_sha256.slice(0,12)+'</text>').join('')+'</g></svg>'
    const svg=q('svg'),markers=svg.querySelectorAll('circle')
    function locate(i){
      slider.value=i+1
      markers.forEach((dot,k)=>{
        dot.setAttribute('cx',px[i])
        dot.setAttribute('cy',py[k][i])
      })
      const extra=kind==='plastic'?' · 第 '+rows[i][0]+' 步 / 增量 '+rows[i][1]:
        kind==='thermal_stress'?' · 热场节点下标 '+rows[i][2]+'、'+rows[i][3]:''
      q('[data-sample]').innerHTML='第 '+(i+1)+' 点 · '+name(x)+' = '+xs[i]+extra+'<br>'+
        ys.map((values,k)=>(multiple?(k?'B　':'A　'):'')+title(choice)+' = '+values[i]).join('<br>')
    }
    slider.max=rows.length
    slider.oninput=()=>locate(slider.valueAsNumber-1)
    locate(Math.min(rows.length,slider.valueAsNumber)-1)
    svg.onclick=event=>{
      const p=new DOMPoint(event.clientX,event.clientY).matrixTransform(svg.getScreenCTM().inverse())
      let best=Infinity,pick=0
      for(const values of py)for(let i=0;i<xs.length;i++){
        const d=Math.hypot(px[i]-p.x,values[i]-p.y)
        if(d<best){best=d;pick=i}
      }
      locate(pick)
    }
    q('[data-svg]').onclick=()=>{
      const copy=svg.cloneNode(true)
      copy.setAttribute('width','1240')
      copy.setAttribute('height',String(2*height))
      const meta=document.createElementNS(svg.namespaceURI,'metadata')
      meta.textContent=JSON.stringify({source:records[0].source,adoptable:false,field,x,mode:choice.mode,
        sample:Number(slider.value),runs:records.map(({scope,ticket_id,request_id,run_id,input_sha256,output_sha256})=>
          ({scope,ticket_id,request_id,run_id,input_sha256,output_sha256}))})
      copy.prepend(meta)
      save(new XMLSerializer().serializeToString(copy),records.map(r=>r.run_id).join('-')+'-'+field+
        (choice.mode?'-'+choice.mode:'')+'.svg','image/svg+xml;charset=utf-8')
    }
  }
  choices.forEach((choice,i)=>buttons[i].onclick=()=>show(choice,i))
  show(choices[0],0)
}
