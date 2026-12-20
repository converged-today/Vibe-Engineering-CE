import { useState } from "react";
import { Activity, ArrowLeft, Box, Boxes, CircleDot, Eye, FileCheck2, GitCompare, Grid3x3, ListTree, SlidersHorizontal, X } from "lucide-react";
import { Facts, useCamera } from "./ModalAnalysis";
import ModalViewport from "./ModalViewport";
import { runOf, useArchive, type Model, type Rev, type Run } from "./modalData";
import "./design.css";

type Props = {revision:Rev;onHome:()=>void;onOpen:(key:Rev|"comparison")=>void};
type Panel = "设计参数" | "安装区域" | "工程资料";

function Design({revision,onOpen,onHome,run,model}:Props & {run:Run;model:Model}) {
  const [tree,expand]=useState(true);
  const [panel,show]=useState<Panel|null>("设计参数");
  const tools=useCamera();
  const design=run.design;
  const match=design && design.rib_mm===run.rib_mm && design.units==="mm" &&
    design.native_sha256===run.native_pair[revision].native_sha256 &&
    design.step_sha256===run.source_sha256[revision+".step"] &&
    Math.abs(design.volume_mm3-run.volume_mm3)<=1e-5;
  const choose=(next:Panel|null)=>{
    show(next);
    tools.mark(next==="安装区域");
    if(next!=="安装区域") tools.view.onHole("");
  };
  const pick=(id:string)=>{choose("安装区域");tools.view.onHole(id)};
  const id=tools.view.hole;
  const h=model.mesh.holes[id];
  const xy=run.condition.holes_x_y_radius_mm[id];
  if (design && !match) return <div className="mc-status" role="alert">原生件和运行输入不一致，已停止显示。<button onClick={onHome}>返回关系图</button></div>;
  return <div className="mc-analysis dc-page">
    <div className="mc-line">
      <button className="mc-back" onClick={onHome}><ArrowLeft/>返回关系图</button><span className="mc-rule"/>
      <Box/><strong>前端盖</strong><span className="mc-chip">{revision}</span>
      <div className="mc-space"/><small>设计概览 · 只读</small>
      <button className="mc-outline" onClick={()=>onOpen(revision)}><Activity/>进入 CAE</button>
    </div>
    <div className="dc-ribbon">
      <div><small>设计</small>
        <button onClick={()=>expand(!tree)} aria-pressed={tree}><ListTree/>结构</button>
        <button onClick={()=>choose("设计参数")} aria-pressed={panel==="设计参数"}><SlidersHorizontal/>参数</button>
        <button onClick={()=>choose("工程资料")} aria-pressed={panel==="工程资料"}><FileCheck2/>资料</button>
      </div>
      <div><small>显示</small>
        <button onClick={()=>tools.mesh(false)} aria-pressed={!tools.view.wire}><Box/>实体</button>
        <button onClick={()=>tools.mesh(true)} aria-pressed={tools.view.wire}><Grid3x3/>网格</button>
        <button onClick={()=>choose("安装区域")} aria-pressed={panel==="安装区域"}><CircleDot/>孔位</button>
      </div>
      <div><small>检查</small>
        <button onClick={()=>onOpen("comparison")}><GitCompare/>版本对比</button>
        <button onClick={()=>onOpen(revision)}><Activity/>关联分析</button>
      </div>
    </div>
    <div className="mc-layout">
      {tree && <div className="mc-tree mc-surface">
        <button onClick={()=>choose("设计参数")}><Box/><strong>几何模型</strong><div className="mc-space"/><Eye/></button>
        <button className="mc-child" onClick={()=>choose("设计参数")}><Box/>前端盖<div className="mc-space"/><small>{revision}</small></button>
        <button className="mc-group" onClick={()=>choose("设计参数")}><Boxes/><strong>特征与参数</strong><small>{design?.feature_count}</small></button>
        <button className="mc-child" onClick={()=>choose("设计参数")} aria-pressed={panel==="设计参数"}>
          <SlidersHorizontal/>加强筋宽度<div className="mc-space"/><small>{run.rib_mm} mm</small></button>
        <button className="mc-child" onClick={()=>choose("安装区域")} aria-pressed={panel==="安装区域"}>
          <CircleDot/>安装孔<div className="mc-space"/><small>8</small></button>
        <button className="mc-child" onClick={()=>onOpen("comparison")}><GitCompare/>版本对比</button>
        <button className="mc-group" onClick={()=>onOpen(revision)}><Activity/><strong>仿真</strong><small>1</small></button>
        <button className="mc-child" onClick={()=>onOpen(revision)}><Activity/>安装模态</button>
        <button className="mc-group" onClick={()=>choose("工程资料")} aria-pressed={panel==="工程资料"}><FileCheck2/><strong>工程资料</strong></button>
      </div>}
      {panel && <div className="mc-info mc-surface" key={panel}>
        <div className="mc-panel-head"><strong>{panel}</strong><div className="mc-space"/>
          <button title="关闭面板" aria-label="关闭面板" onClick={()=>choose(null)}><X/></button></div>
        <div className="mc-inner">
          <div className="mc-flex"><strong>前端盖 · {revision}</strong><div className="mc-space"/><span className="mc-chip">SolidCraft</span></div>
          {panel==="设计参数" ? <>
            <Facts items={[["加强筋宽度",run.rib_mm+" mm"],["零件材料",run.condition.material_name],
              ["设计密度",run.condition.material.rho_kg_m3+" kg/m³"],["设计质量",(run.design_mass_kg*1000).toFixed(4)+" g"],
              ["发布状态","未发布"]]}/>
            {design && <Facts items={[["原生参数",design.parameter],["重开体积",design.volume_mm3.toFixed(4)+" mm³"],
              ["包围盒",design.bbox.max.map((v,i)=>Number((v-design.bbox.min[i]).toFixed(4))).join(" × ")+" mm"],
              ["几何面",design.faces],["特征",design.feature_count]]}/>}
            <p>设计质量按几何体积与材料密度计算。求解网格的质量只用于模型检查。</p>
          </> : panel==="安装区域" ? <>
            <p>选择孔号查看该修订的几何面与实际固定节点。</p>
            <div className="mc-holes">{Object.keys(model.supports).map(n=>
              <button className="mc-outline" key={n} aria-pressed={id===n} onClick={()=>pick(n)}>{n}</button>)}</div>
            {h && <Facts items={[["孔号",id],["CAD 面",h.cad_faces.join("、")],
              ["中心 x / y",xy.slice(0,2).map(v=>v.toFixed(3)).join(" / ")+" mm"],["直径",2*xy[2]+" mm"],
              ["固定节点",h.node_count],["单元侧",h.side_count]]}/>}
          </> : <div className="mc-record">
            <p>{model.source}</p>
            <Facts items={[["原生版本",design?.build??"未附"],["STEP 体积",run.volume_mm3.toFixed(4)+" mm³"],["关联运行",run.run_id]]}/>
            <h3>原生件 SHA-256</h3><code>{run.native_pair[revision].native_sha256}</code>
            <h3>{revision}.step SHA-256</h3><code>{run.source_sha256[revision+".step"]}</code>
          </div>}
        </div>
        <div className="mc-hint">按修订读取 · 不修改原件</div>
      </div>}
      <div className="mc-main"><div className="mc-scene">
        <ModalViewport model={model} mode={0} {...tools.view} onHole={pick}/>
        <div className="mc-overlay"><strong>前端盖 · {revision}</strong><small>加强筋 {run.rib_mm} mm · 网格外表面</small></div>
        {tools.controls(false)}{tools.zoomer}
      </div></div>
    </div>
    <div className="mc-line mc-bottom">拖动旋转　滚轮缩放　点选孔号<div className="mc-space"/>前端盖 · {revision}　冻结网格预览</div>
  </div>
}

export default function DesignPage(props:Props){
  const {record,error,retry}=useArchive(props.revision);
  return <div className="mc-shell" data-view={"CAD-"+props.revision}>
    {record ? <Design {...props} run={runOf(record.data,props.revision)} model={record.models[props.revision]!}/> :
      <div className="mc-status" role="status">{error||"正在核对设计修订…"}
        {error && <button onClick={retry}>重新读取</button>}
        <button onClick={props.onHome}>返回关系图</button>
      </div>}
  </div>;
}
