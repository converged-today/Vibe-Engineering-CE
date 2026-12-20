import { useState } from "react";
import { ArrowLeft, ArrowUpRight, GitBranch, RefreshCw, X } from "lucide-react";
import { count, delta, hz, useArchive, type Comparison, type Navigation, type Run, type Rev, type Model } from "./modalData";
import { AnalysisPage, TwinViewer, RunRecord } from "./ModalAnalysis";
import "./modal.css";

const tabs = ["版本对比","振型对照","配对依据","计算记录"] as const;
type Tab = typeof tabs[number];
const names = (items:number[]) => items.length ? items.join("、") + " 阶" : "未配对";
const freq = (run:Run, items:number[]) => items.map(m=>hz(run.frequencies_hz[m-1])).join(" / ") || "—";

export function Changes({data,inspect}:{data:Comparison;inspect:(a:number,b:number)=>void}) {
  const {r04:a,r05:b} = data;
  const rows:[string,number,number,string,number][] = [
    ["加强筋宽度",a.rib_mm,b.rib_mm," mm",0],
    ["设计质量",a.design_mass_kg*1000,b.design_mass_kg*1000," g",4],
    ["网格质量",a.mesh_mass_kg*1000,b.mesh_mass_kg*1000," g",4],
    ["网格节点",a.nodes,b.nodes,"",0], ["二次四面体",a.elements,b.elements,"",0]
  ];
  return <>
    <h3>前端盖 · 设计与离散模型</h3>
    <table><thead><tr><th>变更项</th><th>基线 R04</th><th>提案 R05</th><th>差值</th></tr></thead>
      <tbody>{rows.map(([name,left,right,unit,dec])=>
        <tr key={name}><td>{name}</td><td>{left.toFixed(dec)}{unit}</td><td>{right.toFixed(dec)}{unit}</td>
          <td>{delta(right-left,unit,dec)}</td></tr>)}</tbody>
    </table>
    <h3>八孔安装模态 · 固有频率 <small>Hz</small></h3>
    <table aria-label="振型配对与频差"><thead><tr><th>对应关系</th><th>R04</th><th>R05</th><th>差值</th><th>相对变化</th><th>相关性</th></tr></thead>
      <tbody>{data.groups.map(group=>{
        const {modes04:l,modes05:r,score,status} = group;
        const pair = data.pairs.find(p=>p.mode04===l[0]);
        return <tr key={l[0]}>
          <td>{r.length ? <button className="mc-link" onClick={()=>inspect(l[0],r[0])}>
            {names(l)}{String(l)!==String(r) && " → "+names(r)}<ArrowUpRight/></button> : names(l)}</td>
          <td>{freq(a,l)}</td><td>{freq(b,r)}</td>
          <td>{delta(pair?.delta_hz??null,"")}</td><td>{delta(pair?.delta_percent??null,"%")}</td>
          <td>{status==="matched"?"MAC ":status==="subspace_only"?"子空间 ":"未配对"}{score?.toFixed(6)}</td>
        </tr>
      })}</tbody>
    </table>
    {data.groups.some(g=>g.status!=="matched") && <p className="mc-note">近重根按振型子空间成组比较。组内频率按各自阶序列出，未确认单阶对应时不计算频差。可点阶号并排查看。</p>}
    <h3>分析输入</h3>
    <table><thead><tr><th>版本</th><th>运行号</th><th>单元</th><th>求解器</th><th>冻结输入 SHA-256</th></tr></thead>
      <tbody>{[a,b].map(x=><tr key={x.revision}><td>{x.revision}</td><td>{x.run_id}</td><td>{x.condition.element_type}</td>
        <td>{x.condition.solver}</td><td title={x.source_sha256[x.revision+".inp"]}>{x.source_sha256[x.revision+".inp"].slice(0,16)}…</td></tr>)}</tbody>
    </table>
    <p className="mc-note">{a.condition.constraints}。{a.condition.material_name} · {a.condition.units} · {a.condition.loads}。两版均使用同一工况。</p>
  </>
}

export function Basis({data,inspect}:{data:Comparison;inspect:(a:number,b:number)=>void}) {
  const {matching:m,sampling:s} = data;
  return <>
    <h3>位移 MAC 矩阵 <small>行属 R04，列属 R05</small></h3>
    <table aria-label="位移 MAC 矩阵"><thead><tr><th>R04 / R05</th>{data.r05.frequencies_hz.map((_,j)=><th key={j}>{j+1} 阶</th>)}</tr></thead>
      <tbody>{data.mac_matrix.map((row,i)=><tr key={i}><td>{i+1} 阶</td>{row.map((v,j)=>
        <td key={j} style={{backgroundColor:"rgba(54,93,245,"+(.14*v)+")"}}><button className="mc-link" title={"查看 R04 第 "+(i+1)+" 阶与 R05 第 "+(j+1)+" 阶"} onClick={()=>inspect(i+1,j+1)}>{v.toFixed(5)}</button></td>)}</tr>)}</tbody>
    </table>
    <h3>共同采样面</h3>
    <p>在 z = {s.z_mm} mm 处使用 {s.method}，以 {s.spacing_mm} mm 间距取得 {count(s.points)} 个共同位置，每点保留三向相对位移。两版的网格节点号互相独立。该矩阵只描述共同底面，不能代表全体积的质量加权正交性。</p>
    <h3>判读方法</h3>
    <p>两版各自按频率升序分组。相邻频率的相对间距小于 {m.near_gap*100}% 时，比较整组子空间，取最小主角余弦平方。单阶采用位移向量内积的归一化平方。</p>
    <p>仅比较相同维数，双方须互为唯一最佳匹配，得分至少 {m.min_score.toFixed(2)}，领先次选至少 {m.min_margin.toFixed(2)}。组内基底可以旋转，矩阵中的单个数值仅供查阅。上述阈值用于配对，不作为工程验收容差。</p>
  </>
}

function Report({data,models,onOpen,onHome}: Navigation & {data: Comparison; models: Record<Rev,Model>}) {
  const [tab, select] = useState<Tab>("版本对比");
  const [modes, choose] = useState<[number,number]>([1,1]);
  function inspect(l:number,r:number){choose([l,r]);select("振型对照")}
  return <div className="mc-report">
    <div className="mc-card">
      <div className="mc-heading"><GitBranch/><strong>工程版本</strong><span className="mc-chip">R04 / R05</span>
        <div className="mc-space"/>{onHome && <button title="返回关系图" aria-label="返回关系图" onClick={onHome}><X/></button>}</div>
      <div className="mc-tabs">{tabs.map(name=><button key={name} aria-pressed={tab===name} onClick={()=>select(name)}>{name}</button>)}</div>
      <div className={"mc-content"+(tab==="振型对照"?" mc-wide":"")} key={tab}>
        {tab==="版本对比" ? <Changes data={data} inspect={inspect}/> : tab==="配对依据" ? <Basis data={data} inspect={inspect}/> :
          tab==="振型对照" ? <TwinViewer {...{data,models,modes,choose}}/> :
          [data.r04,data.r05].map(run=><RunRecord key={run.revision} run={run} model={models[run.revision]}/>)}
      </div>
      <div className="mc-report-foot"><small>实机回归 · 模拟复核 · 未采信</small><div className="mc-space"/>
        {onOpen && (["R04","R05"] as const).map(rev=><button className="mc-outline" key={rev} onClick={()=>onOpen(rev)}>查看 {rev}<ArrowUpRight/></button>)}</div>
    </div>
  </div>
}

export default function ModalComparison(props:Navigation) {
  const {record,error,retry} = useArchive(props.view);
  return <div className="mc-shell" data-view={props.view}>
    {!record ? <div className="mc-status" role="status">
      {error || "正在读取冻结输入和六阶位移场…"}
      {error && <button className="mc-outline" onClick={retry}><RefreshCw/>重新读取</button>}
      {props.onHome && <button onClick={props.onHome}><ArrowLeft/>返回关系图</button>}
    </div> : props.view==="comparison" ?
      <Report {...props} data={record.data} models={record.models as Record<Rev,Model>}/> :
      <AnalysisPage {...props} data={record.data} model={record.models[props.view]!}/>}
  </div>
}
