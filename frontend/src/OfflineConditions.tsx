import { useEffect, useState } from "react";
import { Activity, Box, CircleCheck, Columns2, FileCheck2, Network } from "lucide-react";
import ConditionPage from "./ConditionPage";
import DecisionPage from "./DecisionPage";
import RecomputePage from "./RecomputePage";
import ModalViewport from "./ModalViewport";
import { useCamera, Facts } from "./ModalAnalysis";
import type { Model } from "./modalData";
import type { ConditionPairing, ValidationData, ValidationProps } from "./validation";

type Page=Parameters<ValidationProps["open"]>[0];
type Pack={state:ValidationData;eight:Model;four:Model;pairing:ConditionPairing};
const tabs=[["Flow","Flow",Network],["CAD05","设计来源",Box],["R05","八孔模态",Activity],
  ["four","四孔模态",Activity],["conditions","工况对照",Columns2],["decision","验证与评审",CircleCheck]] as const;

async function load(node:HTMLElement):Promise<Pack>{
  const blobs=JSON.parse(node.textContent||"{}");
  const read=async (key:string)=>{
    const row=blobs[key];
    const raw=Uint8Array.from(atob(row.base64),c=>c.charCodeAt(0));
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",raw)),
      x=>x.toString(16).padStart(2,"0")).join("");
    if(sha!==row.sha256) throw new Error("摘要不符");
    return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(raw));
  };
  const state:ValidationData=await read("state");
  const pack:Pack={state,eight:await read("eight"),four:await read("four"),pairing:await read("pairing")};
  for(const name of ["eight","four"] as const){
    const entry=state[name], m=pack[name], src=state.sources[name];
    if(!src?.simulated || !entry.result || entry.phase!=="completed" || m.run!==src.run_id ||
        entry.result.run_id!==src.run_id || m.run!==pack.pairing[name==="four"?"run4":"run8"] ||
        m.hashes["review.json"]!==src.review_sha256 || m.hashes["R05.inp"]!==src.inp_sha256 ||
        m.hashes["R05.step"]!==state.sources.step_sha256 || m.vtu_sha256!==entry.trace?.hashes["model.vtu"] ||
        m.fields.length!==6 || m.fields.some((v,i)=>v.mode!==i+1 || Number(v.dat_hz)!==entry.result!.frequencies_hz[i] ||
          v.vectors.length!==m.points.length || v.covered_nodes!==pack.pairing.nodes))
      throw new Error("场与指定运行不符");
  }
  if(pack.eight.run===pack.four.run || pack.eight.hashes["mesh.json"]!==pack.four.hashes["mesh.json"])
    throw new Error("输入来源不符");
  return pack;
}
function Design({pack,open}:{pack:Pack;open:(page:Page)=>void}){
  const tools=useCamera(),s=pack.state.sources;
  return <div className="mc-shell"><div className="mc-analysis">
    <div className="mc-line"><strong>前端盖 · R05</strong>冻结网格外表面
      <div className="mc-space"/><button onClick={()=>open("decision")}>验证与评审</button></div>
    <div className="mc-body" style={{display:"flex",flex:1,minHeight:0}}>
      <section className="mc-surface" style={{width:345,padding:16,overflow:"auto",overflowWrap:"anywhere"}}>
        <h3>SolidCraft 发布记录</h3>
        <Facts items={[["提案",s.proposal_id],["加强筋","5 mm"],["设计质量",(s.mass_kg*1000).toFixed(5)+" g"],
          ["材料",s.material_revision],["发布编号",s.release_id],["原生件 SHA-256",s.native_sha256],["STEP SHA-256",s.step_sha256]]}/>
      </section>
      <div className="mc-scene" style={{flex:1}}><ModalViewport model={pack.eight} mode={0} {...tools.view}/>
        {tools.controls(false)}{tools.zoomer}</div>
    </div></div></div>;
}

export default function OfflineConditions({node}:{node:HTMLElement}){
  const [pack,show]=useState<Pack>();
  const [failed,fail]=useState(false);
  const [page,open]=useState<Page>("conditions");
  useEffect(()=>{void load(node).then(show).catch(()=>fail(true));},[node]);
  if(!pack) return <div className="mc-status">{failed?"工况资料缺失或校验失败，请重新导出。":"正在校验两次运行、输入与六阶场…"}</div>;
  const {state:data,eight,four,pairing}=pack;
  const inert=async()=>{throw new Error("离线记录只读");};
  const props:ValidationProps={data,eight,four,pairing,busy:false,error:"",readOnly:true,act:inert,open,
    page:page==="four"||page==="conditions"?page:"decision"};
  return <div className="ve-app">
    <div className="ve-header">
      <div className="ve-brand"><FileCheck2/><span>Vibe Engineering</span></div>
      <div className="ve-tabs" role="tablist">{tabs.map(([id,label,Icon])=>
        <div key={id} className="ve-tab" data-active={page===id}><button role="tab" aria-selected={page===id}
          onClick={()=>open(id)}><Icon/>{label}</button></div>)}</div>
      <div className="ve-branch">离线查阅 · {data.id}</div>
    </div>
    <div className="ve-body"><div className="ve-center"><div className="ve-page ve-tool">
      {page==="conditions"||page==="four"?<ConditionPage {...props}/>:
       page==="decision"?<DecisionPage {...props}/>:
       page==="R05"?<RecomputePage state={{...data.eight,validation:data}} model={eight} act={inert} busy={false}
          error="" onHome={()=>open("Flow")} onCAD={()=>open("CAD05")} onCAE={()=>open("R05")} onCompare={()=>open("conditions")}/>:
       page==="CAD05"?<Design pack={pack} open={open}/>:
       <article className="ve-reading"><small>公开回归 · 模拟复核 · 只读</small><h1>前端盖安装模态</h1>
        <p>电驱总成 › 壳体组件 › 前端盖　{data.id} · R05 · 加强筋 5 mm</p>
        {(["eight","four"] as const).map(c=><section key={c}><h2>{c==="four"?"四孔固定":"八孔固定"} · {data.decision.metrics[c].required?"必验":"参考"}</h2>
          <p>{data.sources[c]!.run_id}　{data[c].review?.constraints}　{data[c].review?.fixed_nodes} 个固定节点</p>
          <p>一阶实测 {data.sources[c]!.hz.toFixed(3)} Hz　演练采信值 {data.decision.metrics[c].value_hz??"—"} Hz</p>
          <button onClick={()=>open(c==="four"?"four":"R05")}>查看本次运行</button></section>)}
        <section><h2>设计与预算</h2><p>前端盖 {(data.sources.mass_kg*1000).toFixed(5)} g　总成 {data.decision.mass.total_kg.toFixed(6)} kg，含样例其余部件 21.54 kg。</p>
          <button onClick={()=>open("decision")}>查看评审记录</button></section></article>}
    </div></div></div>
  </div>;
}
