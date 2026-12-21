import {useLayoutEffect,useMemo,useRef,useState} from 'react'
import {ArrowLeft,Check,ChevronLeft,ChevronRight,Download,Focus,ScanSearch,Search,TriangleAlert} from 'lucide-react'
import {Button} from './step-faces-ui'
import {binOf,bins,exportSet,failed,warning} from './mesh-quality-data'
import type {Cell,Mode,Quality} from './mesh-quality-data'
import {QualityViewport} from './mesh-quality-viewport'

const number=(v:number)=>String(Number(v.toPrecision(7)))
const size=30
type Filter='all'|'failed'|'warning'|number
function interval(i:number) {
  if (!i) return '< '+bins[0]
  return i===bins.length-1?'≥ '+bins[i-1]:'['+bins[i-1]+', '+bins[i]+')'
}
function label(c:Cell,t:number) {
  return failed(c)?'不合格':warning(c,t)?'低质量预警':'通过'
}
function Detail({data,selected,threshold,mode}:{data:Quality,selected:Cell|null,threshold:number,mode:Mode}) {
  if (!selected) return <div className="ve-sub" data-quality-detail="">点击列表或拾取可见单元，查看实体、节点和指标。拖动旋转，滚轮缩放。</div>
  const c=selected
  const inside=data.other.subarray(4*(c.id-1),4*c.id).every(Boolean)
  return <div data-quality-detail="" data-id={c.id} data-body={c.body} data-internal={inside}>
    <div className="ve-row"><b>单元 {c.id} · 实体 {c.body}</b>
      <span className={failed(c)?'ve-red':warning(c,threshold)?'ve-orange':'ve-green'}>{label(c,threshold)}</span>
      <span className="ve-sub">{inside?'内部':'外表面'} · {mode==='focus'?'灰线为共角点邻域，仅供参照':mode==='isolate'?'仅显示所选单元':'蓝线穿透显示所选单元'}</span>
    </div>
    <div className="ve-row mq-values">
      <span>minSICN <b>{c.min_sicn}</b></span><span>角点雅可比行列式 <b>{c.det_jac_mm3}</b> mm³</span>
      <span>边长比 <b>{c.edge_ratio??'零边，未定义'}</b></span>
    </div>
    <details><summary>节点号　{c.nodes.join('、')}</summary>
      <table className="ve-table"><thead><tr><th>节点</th><th>X / mm</th><th>Y / mm</th><th>Z / mm</th></tr></thead>
        <tbody>{data.rows[c.id-1].map(i=><tr key={i}>{data.report.points[i].map((v,j)=><td key={j}>{v}</td>)}</tr>)}</tbody>
      </table></details>
  </div>
}

export function QualityPanel({data,back}:{data:Quality,back:()=>void}) {
  const {report,ordered,counts,zero,minJac,maxRatio,nonPositive}=data
  const {cells,points,status,mesh_id,reason,element_type}=report
  const original=status==='accepted' && report.original_worst_element ? cells[report.original_worst_element-1] : null
  const alternate=original && original!==ordered[0] ? original : null
  const [selected,select]=useState<Cell|null>(null)
  const [mode,setMode]=useState<Mode>('all')
  const [filter,setFilter]=useState<Filter>('all')
  const [threshold,setThreshold]=useState(.1)
  const [page,setPage]=useState(0)
  const [query,setQuery]=useState('')
  const [error,setError]=useState('')
  const [reset,setReset]=useState(0)
  const list=useRef<HTMLDivElement>(null)
  const problems=useMemo(()=>ordered.filter(failed),[ordered])
  const warnings=useMemo(()=>ordered.filter(c=>warning(c,threshold)),[ordered,threshold])
  const group=useMemo(()=>filter==='all'?ordered:filter==='failed'?problems:filter==='warning'?warnings:
    ordered.filter(c=>binOf(c)===filter),[ordered,problems,warnings,filter])
  const pages=Math.max(1,Math.ceil(group.length/size))
  const filters=[['all','全部',ordered.length],['failed','不合格',problems.length],['warning','预警',warnings.length]] as const
  const groupName=typeof filter==='number'?'minSICN '+interval(filter):filters.find(f=>f[0]===filter)![1]
  function choose(next:Filter) {
    setFilter(next)
    setQuery('')
    setPage(0)
    setMode('all')
    setError('')
    select(null)
    setReset(r=>r+1)
  }
  function pick(c:Cell,focus=false) {
    let i=group.indexOf(c)
    if (i<0) {
      setFilter('all')
      i=ordered.indexOf(c)
    }
    select(c)
    setQuery(String(c.id))
    setPage(Math.floor(i/size))
    setError('')
    if (focus) {
      setMode('focus')
      setReset(r=>r+1)
    }
  }
  useLayoutEffect(()=>{
    const el=list.current!
    const row=el.querySelector<HTMLElement>('[aria-pressed=true]')
    el.scrollTop=row?row.offsetTop-(el.clientHeight-row.offsetHeight)/2:0
  },[selected,group,page])
  function apply(el:HTMLInputElement) {
    const t=el.valueAsNumber
    if (!Number.isFinite(t) || t<.01 || t>1) {
      el.value=String(threshold)
      setError('预警值须在 0.01 至 1 之间，已恢复原值。')
      return
    }
    setError('')
    if (threshold!==t && filter==='warning') choose(filter)
    setThreshold(t)
  }
  function download() {
    const payload=exportSet(data,threshold,groupName,group,selected)
    const url=URL.createObjectURL(new Blob([JSON.stringify(payload)],{type:'application/json'}))
    const a=document.createElement('a')
    a.download='mesh-quality-'+status+'-'+report.input_sha256.slice(0,12)+'.json'
    a.href=url
    a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <section data-quality-view="" data-ready="true" data-status={status} data-selected={selected?.id??''}
    data-mode={mode} data-count={group.length} className="mq-panel ce-aux">
    {status==='rejected' && <div data-quality-reason="" className="ve-note warn">
      <TriangleAlert size={15}/> <b>网格未通过 · 仅供本次只读诊断</b>　{reason}　未生成可用网格版本。</div>}
    <div className="ce-row mq-meta">
      <span>当前网格　<b title={mesh_id??undefined}>{mesh_id?.slice(0,16)??'未绑定'}</b> · {element_type} · {points.length} 节点 / {cells.length} 单元</span>
      <button className="btn" data-quality-worst="" onClick={()=>pick(ordered[0],true)}>
        <ScanSearch size={16}/>{alternate?'定位重算最低单元':'定位最差单元'} {ordered[0].id} · minSICN {number(ordered[0].min_sicn)}</button>
      {alternate && <><button className="btn" data-quality-original="" onClick={()=>pick(alternate,true)}>
        <ScanSearch size={16}/>定位归档最低单元 {alternate.id}</button>
        <span className="ve-sub" title="INP 坐标舍入后，两处 minSICN 接近，保留生成时的原始编号。">
          近似并列 · 相差 {(alternate.min_sicn-ordered[0].min_sicn).toExponential(2)}</span></>}
    </div>
    <div className="ce-row mq-summary">
      <span>非正雅可比　<b>{nonPositive}</b></span>
      <span>最小角点雅可比行列式　<b>{number(minJac)} mm³</b></span>
      <span>最大边长比　<b>{maxRatio?number(maxRatio):'—'}</b>{zero?' · '+zero+' 个零边单元另计':''}</span>
    </div>
    <div className="mq-grid">
      <main>
        <div className="mq-distribution">
          <b>质量分布<small>minSICN</small></b>
          {counts.map((n,i)=><button key={i} data-quality-bin={i} aria-pressed={filter===i} disabled={!n}
            title={'minSICN '+interval(i)+' · '+n+' 单元'} onClick={()=>choose(i)}>
            <strong>{n}</strong><span><i style={{width:n/Math.max(...counts)*100+'%'}}/></span>{interval(i)}
          </button>)}
        </div>
        <QualityViewport {...{data,group,selected,mode,threshold,reset,pick}} restore={()=>{
          setFilter('all')
          setMode('all')
          setPage(selected?Math.floor(ordered.indexOf(selected)/size):0)
          setReset(r=>r+1)
        }}/>
        <div className="ce-row mq-tools"><span>{groupName} · {group.length} 单元</span>
          <div className="ve-row">
            <button className="btn" disabled={!selected} data-quality-focus="" aria-pressed={mode==='focus'}
              onClick={()=>{setMode('focus');setReset(r=>r+1)}}><Focus size={16}/>定位</button>
            <button className="btn" disabled={!selected} data-quality-isolate="" aria-pressed={mode==='isolate'}
              onClick={()=>{setMode(mode==='isolate'?'all':'isolate');setReset(r=>r+1)}}>{mode==='isolate'?'退出孤立':'孤立显示'}</button>
            {selected && <button onClick={()=>{select(null);setQuery('');setMode('all')}}>清空</button>}
          </div>
        </div>
        <Detail {...{data,selected,threshold,mode}}/>
      </main>
      <aside>
        <form className="mq-search" onSubmit={e=>{
          e.preventDefault()
          const id=Number(query)
          if (!/^\d+$/.test(query.trim()) || !cells[id-1]) setError('请输入 1 到 '+cells.length+' 之间的单元编号。')
          else pick(cells[id-1],true)
        }}>
          <input data-quality-find="" value={query} onChange={e=>setQuery(e.target.value)}
            aria-label="单元编号" inputMode="numeric" placeholder="按单元编号查找"/>
          <button className="btn" data-quality-search=""><Search size={16}/>查找</button>
        </form>
        <label>minSICN 预警值
          <input type="number" min=".01" max="1" step="any" defaultValue="0.1" data-quality-threshold=""
            onChange={e=>{if (e.currentTarget.value && e.currentTarget.validity.valid) apply(e.currentTarget)}}
            onBlur={e=>apply(e.currentTarget)} onKeyDown={e=>{if (e.key==='Enter') e.currentTarget.blur()}}/>
        </label>
        <div className="ve-sub">不合格条件为 minSICN &lt; 0.01 或雅可比行列式 ≤ 0。低于预警值的其余单元只提示，不改变门限。橙色标出这两组单元。</div>
        {error && <div role="alert" className="ve-red">{error}</div>}
        <div className="ds st27 mq-results"><div className="s-area">
          <div className="s-selector">{filters.map(([id,name,count])=>
            <Button key={id} data-quality-filter={id} on={filter===id} onClick={()=>choose(id)}>{name} {count}</Button>)}</div>
          <div className="mq-cols"><span>单元</span><span>实体</span><span>minSICN ↑</span></div>
          <div className="s-pool" ref={list}>
            {group.slice(page*size,(page+1)*size).map(c=>
              <button key={c.id} type="button" className={'s-btn mq-cols'+(selected===c?' on':'')}
                data-quality-row={c.id} aria-pressed={selected===c} onClick={()=>pick(c)}
                title={label(c,threshold)+' · 单元 '+c.id+' · minSICN '+c.min_sicn}>
                <span>{selected===c?<Check size={14}/>:failed(c)||warning(c,threshold)?
                  <TriangleAlert size={14} className={failed(c)?'ve-red':'ve-orange'}/>:null} {c.id}</span>
                <span>{c.body}</span><span>{number(c.min_sicn)}</span>
              </button>)}
            {!group.length && <p className="ve-sub">此组没有单元。可切换到全部查看。</p>}
          </div>
          <div className="mq-pages">
            <Button disabled={!page} title="上一页" onClick={()=>setPage(page-1)}><ChevronLeft size={14}/>上一页</Button>
            <span>{page+1} / {pages}</span>
            <Button disabled={page===pages-1} title="下一页" onClick={()=>setPage(page+1)}>下一页<ChevronRight size={14}/></Button>
          </div>
        </div></div>
      </aside>
    </div>
    <div className="ve-act">
      <details><summary>报告来源与指标说明</summary>
        {mesh_id && <p>网格版本　{mesh_id}</p>}
        <p>输入 SHA-256　{report.input_sha256}</p>{report.mesh_sha256 && <p>网格 SHA-256　{report.mesh_sha256}</p>}
        <p>雅可比行列式取四个角点的有向值。边长比为最长与最短角点边之比。导出包含不合格、预警、当前筛选和所选单元及其节点。</p>
        {status==='accepted' && <p>三档网格收敛请在本机作业的「查看输出」中按同工况、同区域对比。单元质量通过不能证明已收敛。</p>}
      </details>
      <button className="btn" data-quality-export="" onClick={download}><Download size={16}/>导出问题集合 JSON</button>
      <button className="btn primary" data-quality-back="" onClick={back}><ArrowLeft size={16}/>{status==='rejected'?'返回调整网格设置':'返回网格工作页'}</button>
    </div>
  </section>
}
