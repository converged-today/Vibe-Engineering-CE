import {useState} from 'react'
import {createRoot} from 'react-dom/client'
import ModalViewport from '../ModalViewport'
import {hz, useArchive, runOf, type Rev} from '../modalData'
import './evidence.css'

// 不写入示例的 runs、采用状态或求解队列。只有通过 useArchive 校验的场可以显示。
type LocalTickets = {deck:string; confirm:()=>void} | null

function Evidence({tickets}:{tickets:LocalTickets}) {
  const [revision, setRevision] = useState<Rev>('R04')
  const [mode, setMode] = useState(1)
  const [hole, setHole] = useState('')
  const [wire, setWire] = useState(false)
  const [camera, setCamera] = useState({yaw:0, pitch:0, zoom:1})
  const {record, error, retry} = useArchive('comparison')
  if (error) return <p className="ve-note" role="alert">{error} <button className="btn" onClick={retry}>重试</button></p>
  const model = record?.models[revision]
  if (!record || !model) return <p className="ve-note">正在校验归档与振型…</p>
  const run = runOf(record.data, revision)
  const field = model.fields[mode - 1]
  const support = model.mesh.holes[hole]
  return <div className="ce-record">
    <div className="ve-row">
      <strong>前端盖 · 八孔安装模态</strong>
      <span className="ve-tag">归档只读</span>
      {(['R04', 'R05'] as const).map(r =>
        <button key={r} className={revision === r ? 'primary' : 'btn'} onClick={() => setRevision(r)}>{r}</button>)}
      <div className="ve-fill"/>
      {tickets && revision === 'R05' && run.source_sha256['R05.inp'] === tickets.deck &&
        <button className="primary" onClick={tickets.confirm} title="按 R05 冻结输入运行 CalculiX">运行</button>}
      <button className="btn" aria-pressed={wire} onClick={()=>setWire(!wire)}>{wire?'隐藏网格':'显示网格'}</button>
      <button className="btn" onClick={()=>setCamera({yaw:0, pitch:0, zoom:1})}>还原视角</button>
    </div>
    <div className="ce-field">
      <aside className="ve-scroll">
        <h3>振型</h3>
        {model.fields.map(f => <button key={f.mode} className={mode===f.mode?'ve-q ve-on':'ve-q'}
          onClick={()=>setMode(f.mode)}>第 {f.mode} 阶 <span className="ve-fill"/>{hz(Number(f.dat_hz))} Hz</button>)}
        <h3>安装面</h3>
        {Object.entries(model.mesh.holes).map(([id, group]) =>
          <button className={hole===id?'ve-q ve-on':'ve-q'} key={id} onClick={()=>setHole(hole===id?'':id)}>
            {id}<span className="ve-fill"/>{group.node_count} 节点</button>)}
      </aside>
      <section>
        <ModalViewport key={revision} model={model} mode={mode} camera={camera} onCamera={setCamera}
          wire={wire} anchors hole={hole} scale={1} onHole={setHole}/>
      </section>
      <aside className="ve-scroll" data-evidence={run.run_id}>
        <h3>第 {mode} 阶 · {hz(Number(field.dat_hz))} Hz</h3>
        <p className="ve-note">{model.simulated ? '实机回归 · 模拟复核' : '实机归档'} · 未采信</p>
        <p>运行号　{run.run_id}</p><p>票据　{run.ticket_id}</p>
        <p>结果覆盖　{field.covered_nodes} / {run.nodes} 节点</p>
        {support && <div className="ve-note">
          <b>{hole} · CAD 面 {support.cad_faces.join('、')}</b>
          <p>{support.side_count} 单元面 · {support.node_count} 支承节点</p>
          <details><summary>节点编号</summary>{model.supports[hole].map(index=>model.points[index][0]).join('、')}</details>
        </div>}
        <h3>冻结输入</h3>
        <p>加强筋　{run.rib_mm} mm</p><p>{run.condition.material_name}</p>
        <p>E = {run.condition.material.E_MPa} MPa · ν = {run.condition.material.nu}</p>
        <p>ρ = {run.condition.material.rho_kg_m3} kg/m³</p>
        <p>{run.condition.element_type} · {run.elements} 单元</p>
        <p>{run.condition.solver}</p><p>{run.condition.constraints}</p>
        <details><summary>文件摘要 · SHA-256</summary>
          {Object.entries({...run.source_sha256,...run.result_sha256}).map(([name,digest])=>
            <p key={name}><b>{name}</b><br/>{digest}</p>)}
        </details>
      </aside>
    </div>
  </div>
}

export function mountEvidence(el: HTMLElement & {_dispose?:()=>void}, tickets:LocalTickets) {
  const root = createRoot(el)
  el._dispose = () => root.unmount()
  root.render(<Evidence tickets={tickets}/>)
}
