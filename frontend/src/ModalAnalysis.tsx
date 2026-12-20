import { useEffect, useState, type ReactNode } from "react";
import {
  Activity, ArrowLeft, Box, ChartColumn, CheckCircle2, ChevronDown, ChevronRight,
  CircleDot, GitCompare, Grid3x3, History, Home, Layers, ListTree, Maximize,
  Minus, PanelLeft, Pause, Pin, Play, Plus, SlidersHorizontal, X, type LucideIcon
} from "lucide-react";
import ModalViewport, {type Camera} from "./ModalViewport";
import SupportCheck from "./SupportCheck";
import { count, hz, runOf, type Run, type Model, type Comparison, type Rev, type Navigation } from "./modalData";

const initial: Camera = {yaw:-.42,pitch:.76,zoom:1};
const isometric: Camera = {yaw:-Math.PI/4,pitch:Math.acos(1/Math.sqrt(3)),zoom:1};
export function useCamera() {
  const [camera, onCamera] = useState(initial);
  const [wire, mesh] = useState(false);
  const [anchors, mark] = useState(false);
  const [hole,onHole] = useState("");
  const [legend,show] = useState(true);
  const [amplitude, change] = useState(3);
  const [playing, play] = useState(false);
  const [phase, frame] = useState(1);
  useEffect(()=>{
    if (!playing) return;
    const id = window.setInterval(()=>frame(Math.cos(performance.now()*.005)),40);
    return ()=>window.clearInterval(id);
  },[playing]);
  function zoom(f:number){onCamera({...camera,zoom:Math.max(.6,Math.min(4,camera.zoom*f))})}
  const controls = (modes=true) => <div className="mc-controls">
    <button title="恢复初始视角" aria-label="恢复初始视角" onClick={()=>onCamera(initial)}><Home/></button>
    <button title="俯视" aria-label="俯视" onClick={()=>onCamera({yaw:0,pitch:0,zoom:1})}><Layers/></button>
    <button title="适合窗口" aria-label="适合窗口" onClick={()=>onCamera({...camera,zoom:1})}><Maximize/></button>
    <span className="mc-rule"/>
    <button title="网格线" aria-label="网格线" aria-pressed={wire} onClick={()=>mesh(!wire)}><Grid3x3/></button>
    <button title="八孔标注" aria-label="八孔标注" aria-pressed={anchors} onClick={()=>mark(!anchors)}><CircleDot/></button>
    {modes && <button title="色标" aria-label="色标" aria-pressed={legend} onClick={()=>show(!legend)}><ChartColumn/></button>}
  </div>;
  const zoomer = <div className="mc-controls mc-zoom">
    <button onClick={()=>onCamera(isometric)}>等轴测</button>
    <span className="mc-rule"/>
    <button aria-label="缩小" onClick={()=>zoom(.85)}><Minus/></button>
    <span>{Math.round(camera.zoom*100)}%</span>
    <button aria-label="放大" onClick={()=>zoom(1/.85)}><Plus/></button>
  </div>;
  const playback = <>
    <label>显示变形 <select aria-label="显示变形" value={amplitude}
      onChange={e=>{const n=Number(e.target.value);change(n);if (!n) play(false)}}>
      {[0,1,3,6,10].map(v=><option key={v} value={v}>{v ? v+"×" : "原形"}</option>)}
    </select></label>
    <button className="mc-outline" aria-pressed={playing} onClick={()=>{if(!amplitude) change(3);play(!playing)}}>
      {playing?<Pause/>:<Play/>}{playing?"暂停振型":"播放振型"}</button>
  </>;
  return {
    controls, zoomer, playback, mesh, mark, play,
    view: { camera,onCamera,wire,anchors,hole,onHole,legend,scale:amplitude*(playing?phase:1) }
  };
}

export function TwinViewer({data,models,modes,choose}:{data:Comparison;models:Record<Rev,Model>;modes:[number,number];choose:(v:[number,number])=>void}) {
  const tools=useCamera();
  const group=data.groups.find(g=>g.modes04.includes(modes[0]) && g.modes05.includes(modes[1]));
  return <div className="mc-twin">
    <div className="mc-flex"><strong>同步视角</strong>{tools.controls()}<div className="mc-space"/>{tools.playback}</div>
    <div className="mc-split">
      {[data.r04,data.r05].map((run,i)=><div className="mc-side" key={run.revision}>
        <div className="mc-flex"><strong>{run.revision}</strong>
          <select aria-label={run.revision+" 阶次"} value={modes[i]} onChange={e=>{
            const next:[number,number]=[...modes];next[i]=Number(e.target.value);choose(next);
          }}>{run.frequencies_hz.map((f,j)=><option value={j+1} key={j}>第 {j+1} 阶 · {hz(f)} Hz</option>)}</select></div>
        <div className="mc-twin-scene"><ModalViewport model={models[run.revision]} mode={modes[i]} {...tools.view}/></div>
        <small>{run.run_id} · {count(run.nodes)} 节点</small>
      </div>)}
    </div>
    <div className="mc-flex">{tools.zoomer}
      <span>{group?.status==="matched"?"单阶 MAC "+group.score?.toFixed(6):
        group?.status==="subspace_only"?"仅组间对应 · 子空间 "+group.score?.toFixed(6):"自由并排 · 未确认对应"}</span></div>
    <small>各阶位移独立归一化，正负号和组内基底任意。同步播放仅供观察形态，不表示相位、实际振幅或振动速度。</small>
  </div>
}

export function Facts({items}:{items:[string,ReactNode][]}){
  return <div className="mc-facts">{items.map(([k,v])=>
    <div key={k}><span>{k}</span><span>{v}</span></div>)}</div>
}

export function RunRecord({run,model}:{run:Run;model:Model}) {
  return <div className="mc-record">
    <h3>{run.revision} · {run.run_id}</h3>
    <Facts items={[["状态","实机回归 · "+(model.simulated?"模拟复核":"只读")+" · 未采信"],
      ["计算任务",model.job],["队列票据",model.ticket],["求解器",run.condition.solver],
      ["输入版本",run.revision+" · "+run.rib_mm+" mm"],["求解请求",run.condition.request]]}/>
    <table><thead><tr><th>阶次</th><th>DAT · Hz</th><th>FRD · Hz</th><th>覆盖节点</th></tr></thead>
      <tbody>{model.fields.map(f=><tr key={f.mode}><td>{f.mode}</td><td>{hz(Number(f.dat_hz))}</td>
        <td>{Number(f.frd_hz).toFixed(5)}</td><td>{count(f.covered_nodes)}</td></tr>)}</tbody></table>
    {model.warnings?.length>0 && <p role="alert">求解警告 {JSON.stringify(model.warnings)}</p>}
    <details><summary>输入与结果文件 · SHA-256</summary>
      {Object.entries({...model.hashes,...run.result_sha256}).map(([key,digest])=>
        <div key={key}>{key}<code>{digest}</code></div>)}</details>
  </div>
}

type Section = "几何模型"|"分析设置"|"材料"|"边界条件"|"网格"|"振型结果"|"计算记录";
const entries:[Section,LucideIcon][]=[
  ["几何模型",Box],["分析设置",SlidersHorizontal],["材料",Layers],
  ["边界条件",Pin],["网格",Grid3x3],["振型结果",Activity],["计算记录",History]
];
function Info({section,run,model,hole,pick}:{section:Section;run:Run;model:Model;hole:string;pick:(v:string)=>void}){
  const {condition:c}=run;
  const {quality,holes}=model.mesh;
  const m=c.material;
  switch(section){
    case "计算记录":return <RunRecord {...{run,model}}/>;
    case "几何模型":return <>
      <Facts items={[["设计修订",run.revision],["加强筋",run.rib_mm+" mm"],["设计体积",run.volume_mm3.toFixed(3)+" mm³"],
        ["设计质量",(run.design_mass_kg*1000).toFixed(4)+" g"],["质量状态","未发布"]]} />
      <p>{model.source}。视口取冻结网格的自由外表面，含二次中间节点。</p></>;
    case "材料":return <Facts items={[["材料",c.material_name],["弹性模量",count(m.E_MPa)+" MPa"],
      ["泊松比",m.nu],["密度",m.rho_kg_m3+" kg/m³"],["输入密度",m.rho_t_mm3+" t/mm³"],["单位制",c.units]]}/>;
    case "分析设置":return <>
      <Facts items={[["分析对象","前端盖 · "+run.revision],["分析类型","约束模态"],["目标求解器",c.solver],
        ["约束方式","八孔固定"],["外载",c.loads],["单元技术",c.element_type],["提取阶次","1 – 6"],["输出","固有频率、位移 U"]]} />
      <p>当前查阅本次运行的冻结输入。位移为归一化相对振幅，变形仅用于显示。</p></>;
    case "网格":return <Facts items={[["生成器","Gmsh "+model.mesh.gmsh],["单元类型",c.element_type],
      ["节点",count(run.nodes)],["单元",count(run.elements)],["最小 SICN",quality.minSICN.toFixed(5)],
      ["最小雅可比行列式",quality.minDetJac.toFixed(5)],["网格体积",quality.mesh_volume_mm3.toFixed(3)+" mm³"],
      ["体积偏差","+"+((quality.mesh_volume_mm3/run.volume_mm3-1)*100).toFixed(4)+"%"],
      ["网格质量",(run.mesh_mass_kg*1000).toFixed(4)+" g"]]}/>;
    case "边界条件":{
      const h=holes[hole];
      const xy=c.holes_x_y_radius_mm[hole];
      return <><p>{c.constraints}。共 {count(new Set(Object.values(model.supports).flat()).size)} 个支承节点。</p>
        <div className="mc-holes">{Object.keys(holes).map(id=><button key={id} className="mc-outline" aria-pressed={id===hole}
          onClick={()=>pick(hole===id?"":id)}>{id}</button>)}</div>
        <SupportCheck revision={run.revision} runId={run.run_id} holes={holes} onLocate={pick}/>
        {h ? <Facts items={[["孔号",hole],["中心 x / y",xy.slice(0,2).map(v=>v.toFixed(3)).join(" / ")+" mm"],
          ["半径",xy[2]+" mm"],["CAD 面",h.cad_faces.join("、")],["单元侧",h.side_count],["约束节点",h.node_count]]}/>:
          <p>选择孔号定位支承面，并查看本版几何面与网格节点的对应关系。</p>}
      </>
    }
    default:return null;
  }
}

export function AnalysisPage({data,model,onHome,onOpen,onCAD}:Navigation & {data:Comparison;model:Model}) {
  const run=runOf(data,model.revision);
  const [tree,expand]=useState(true);
  const [analysis,unfold]=useState(true);
  const [section,select]=useState<Section>("振型结果");
  const [mode,change]=useState(1);
  const tools=useCamera();
  const result=section==="振型结果" || section==="计算记录";
  const choose=(next:Section)=>{
    select(next);
    tools.mesh(next==="网格");
    tools.mark(next==="边界条件");
    if(next!=="边界条件") tools.view.onHole("");
    if(next!=="振型结果") tools.play(false);
  };
  const pick=(h:string)=>{
    tools.mark(true);tools.view.onHole(h);
    if(section!=="边界条件"){select("边界条件");tools.play(false)}
  };
  function action(key: Section, caption:string, Icon: LucideIcon) {
    return <button key={key} onClick={()=>choose(key)} aria-pressed={section===key}><Icon/>{caption}</button>
  }
  return <div className="mc-analysis">
    <div className="mc-line">
      {onHome && <button className="mc-back" onClick={onHome}><ArrowLeft/>返回关系图</button>}
      <span className="mc-rule"/><Activity/><strong>前端盖安装模态</strong>
      <span className="mc-chip">{run.revision} · {run.rib_mm} mm</span>
      <span className="mc-warn">模拟复核</span>
      <div className="mc-space"/><small>{run.condition.solver}</small>
      {onCAD && <button className="mc-outline" onClick={()=>onCAD(run.revision)}><Box/>打开 CAD</button>}
      {onOpen && <button className="mc-outline" onClick={()=>onOpen("comparison")}><GitCompare/>版本对比</button>}
    </div>
    <div className="mc-line mc-bar">
      <button onClick={()=>expand(!tree)} aria-pressed={tree}><ListTree/>系统树</button>
      {action("分析设置","设置",SlidersHorizontal)}{action("几何模型","对象",Box)}
      <span className="mc-rule"/>{action("材料","材料",Layers)}{action("边界条件","边界",Pin)}{action("网格","网格",Grid3x3)}
      <div className="mc-space"/>{action("计算记录","记录",History)}
      <button className="mc-primary" onClick={()=>choose("振型结果")}><Activity/>查看振型</button>
    </div>
    <div className="mc-layout">
      {tree && <div className="mc-tree mc-surface">
        <button onClick={()=>choose("几何模型")} aria-pressed={section==="几何模型"}><Box/><strong>几何模型</strong><small>{run.revision}</small></button>
        <button className="mc-child" onClick={()=>choose("几何模型")}><Box/>前端盖<div className="mc-space"/><small>1 体</small></button>
        <button className="mc-group" aria-expanded={analysis} onClick={()=>unfold(!analysis)}><Activity/><strong>仿真分析</strong>
          <div className="mc-space"/>{analysis?<ChevronDown/>:<ChevronRight/>}</button>
        {analysis && <>
          <button onClick={()=>choose("分析设置")} aria-pressed={section==="分析设置"}><ChevronDown/><Activity/>约束模态</button>
          {entries.slice(2,6).map(([k,Icon])=>
            <button key={k} className="mc-child" onClick={()=>choose(k)} aria-pressed={section===k}><Icon/>{k}
              <div className="mc-space"/><small>{k==="边界条件"?"8":k==="材料"?"1":k==="振型结果"?"6":run.condition.element_type}</small></button>)}
        </>}
        <button className="mc-group" onClick={()=>choose("计算记录")} aria-pressed={section==="计算记录"}><History/><strong>仿真运行</strong><small>1</small></button>
        <button className="mc-child" onClick={()=>choose("计算记录")}><CheckCircle2/>{run.run_id}</button>
        <button className="mc-group" onClick={()=>expand(false)}><PanelLeft/>收起系统树</button>
      </div>}
      {section!=="振型结果" && <div className="mc-info mc-surface" key={section}>
        <div className="mc-panel-head"><strong>{section}</strong><div className="mc-space"/>
          <button title="关闭设置" aria-label="关闭设置" onClick={()=>choose("振型结果")}><X/></button></div>
        <div className="mc-inner"><Info {...{section,run,model,pick}} hole={tools.view.hole}/></div>
        <div className="mc-hint">原运行输入 · 只读</div>
      </div>}
      <div className="mc-main">
        <div className="mc-scene">
          <ModalViewport {...tools.view} model={model} mode={result?mode:0} onHole={pick}/>
          <div className="mc-overlay"><span>{run.run_id} · 未采信</span>
            <strong>{result?"第 "+mode+" 阶　"+hz(run.frequencies_hz[mode-1])+" Hz":"前端盖 · "+run.revision}</strong>
            <small>{result?"归一化相对位移":"冻结网格 · mm"}</small></div>
          {tools.controls(result)}
          {tools.zoomer}
        </div>
        {section==="振型结果" && <div className="mc-results mc-surface">
          <div className="mc-flex"><Activity/><strong>固有频率</strong><small>Hz</small>
            <div className="mc-space"/>{tools.playback}
            <button className="mc-outline" onClick={()=>choose("计算记录")}><History/>运行证据</button></div>
          <div className="mc-freq">{run.frequencies_hz.map((f,i)=>
            <button key={i} aria-pressed={i+1===mode} onClick={()=>change(i+1)}>
              <small>第 {i+1} 阶</small><strong>{hz(f)}</strong></button>)}</div>
          <small>{run.run_id} · {run.revision} · {count(model.fields[mode-1].covered_nodes)} 节点　振幅与播放速度仅供显示</small>
        </div>}
      </div>
    </div>
    <div className="mc-line mc-bottom">拖动旋转　滚轮缩放　点选孔号<div className="mc-space"/>实机回归 · 未签署　{run.revision} · {run.run_id}</div>
  </div>
}
