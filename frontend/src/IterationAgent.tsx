import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowUp, ArrowUpRight, Crosshair, History, PanelRight, Plus, Sparkles } from "lucide-react";
import type { Controller } from "./useIteration";
import type { IterationState, Precheck } from "./iteration";
import type { Condition, ValidationData, ValidationPage } from "./validation";
import "./iterationAgent.css";

type State = NonNullable<Controller["state"]>;
export type Focus = "ribs" | "holes" | "supports" | "mesh" | "result";
type Target = Focus | ValidationPage | "CAD05" | "R05" | "comparison" | "R04" | "CAD04";
type Answer = {text:string; links:Target[]};
type Exchange = Answer & {question:string; source:string; version:number; snapshot:string};
type Props = {
  state:State; page:string; name:string; icon:ReactNode; main:boolean;
  close:()=>void; go:(target:Target)=>void;
};
const targetNames:Record<Target,string> = {
  CAD05:"打开 CAD", R05:"八孔安装模态", comparison:"对比版本", R04:"基线运行", CAD04:"基线设计",
  four:"四孔固定", conditions:"工况对照", decision:"验证与评审",
  ribs:"定位加强筋", holes:"定位安装孔", supports:"检查支承", mesh:"查看网格", result:"查看振型",
};
const grams = (mass:number) => (mass*1000).toFixed(3)+" g";
const names = {eight:"八孔",four:"四孔"};
const stages = {open:"待评审",returned:"评审已退回",approved:"已批准，尚未合入",merged:"已合入主线"};
const phases = {idle:"尚未预检",preparing:"正在预检",prepared:"待复核",confirming:"正在复核",
  confirmed:"待提交",running:"求解中",completed:"证据待核验",failed:"未完成"};
const metricLabels = {missing:"缺少证据",candidate:"候选 · 未采信",returned:"一阶已退回",
  passed:"一阶已采信 · 达标",failed:"一阶已采信 · 未达标"};

// 只将本提案、本次冻结输入和运行匹配的采信结论带回原工作页。
function evidence(s:IterationState, v:ValidationData, key:Condition) {
  const source=v.sources[key], job=key==="eight" ? s : v.four;
  const metric=v.decision.metrics[key];
  const accepted=metric.status==="passed" || metric.status==="failed";
  if (!source || metric.status==="missing" || job.phase!=="completed" || !job.result || !job.review ||
      job.result.run_id!==source.run_id || metric.run_id!==source.run_id ||
      job.review.sha256!==source.review_sha256 || job.review.inp_sha256!==source.inp_sha256 ||
      job.result.frequencies_hz.length!==6 || !job.result.frequencies_hz.every(Number.isFinite) ||
      job.result.frequencies_hz[0]!==source.hz ||
      (accepted ? metric.value_hz!==source.hz || metric.margin_hz===null :
        metric.value_hz!==null || metric.margin_hz!==null)) return null;
  return source;
}

export function proposalFacts(s:IterationState) {
  const v=s.validation;
  const valid=v && !s.unverified && v.eight.version===s.version && v.sources.release_id===s.release?.id &&
    v.sources.proposal_id===v.id && (!("id" in s) || v.id===s.id) ? v : undefined;
  const stage=valid?.decision.stage;
  const head=stage==="merged" ? (valid?.decision.simulated ? "已合入演练主线" : "已合入主线") :
    !valid ? "基线 R04" : valid.head==="R04" ? "主线 R04" : "主线已推进";
  const eight=!v ? "采信状态未附" : valid && evidence(s,valid,"eight") ?
    metricLabels[valid.decision.metrics.eight.status] : "一阶证据待核验";
  const four=valid && "四孔"+(valid.decision.four_required ? "必验" : "参考")+" · "+
    (evidence(s,valid,"four") ? metricLabels[valid.decision.metrics.four.status] : phases[valid.four.phase]);
  return {valid,head,eight,four};
}

function meshSummary(r:Precheck) {
  return r.constraints+"。共 "+r.fixed_nodes+" 个约束节点，含 "+r.midpoints+" 个中间节点。网格共 "+
    r.nodes+" 个节点、"+r.elements+" 个 C3D10 单元。材料为示例铝，E "+r.material.E_MPa+
    " MPa。输入摘要 "+r.inp_sha256.slice(0,12)+"。";
}

function describe(s:State,v:ValidationData,key:Condition) {
  const metric=v.decision.metrics[key], source=evidence(s,v,key);
  const title=names[key]+(metric.required ? "必验" : "参考");
  if (!source) return title+"，"+(key==="four" ? phases[v.four.phase] :
    s.phase==="completed" ? "证据待核验" : "暂无已核对的运行")+"。";
  const run=title+" · "+source.run_id+(source.simulated ? "（模拟）" : "");
  if (metric.value_hz===null || metric.margin_hz===null) {
    return run+"，一阶 "+source.hz.toFixed(3)+" Hz，"+metricLabels[metric.status]+"，无正式值。";
  }
  return run+"，"+metricLabels[metric.status]+"，"+metric.value_hz.toFixed(3)+" Hz，余量 "+
    (metric.margin_hz>0 ? "+" : "")+metric.margin_hz.toFixed(3)+" Hz。";
}

function validationAnswer(q:string,s:State,v:ValidationData,page:string):Answer {
  const {decision:d,four}=v;
  const ask4=/四孔|四个孔|4\s*孔/.test(q) || q===four.result?.run_id;
  const ask8=/八孔|八个孔|8\s*孔/.test(q) || q===s.result?.run_id;
  const current=page==="four" ? "four" : page==="R05" ? "eight" : null;
  const key=ask4 && ask8 ? null : ask4 ? "four" : ask8 ? "eight" : current;
  const job=key==="four" ? four : s;
  const link=key==="four" ? "four" : "R05";
  if (/质量|预算|重量/.test(q) && !/网格/.test(q)) {
    const m=d.mass;
    return {text:"R05 前端盖设计质量 "+grams(m.part_kg)+"，上限 "+grams(m.part_limit_kg)+"，余量 "+
      grams(m.part_margin_kg)+"。总成质量 "+m.total_kg.toFixed(6)+" kg，上限 "+m.total_limit_kg.toFixed(2)+
      " kg，余量 "+grams(m.total_margin_kg)+"。质量预算"+(m.passed?"达标。":"超限。"),links:["decision","comparison"]};
  }
  if (key && /网格|约束|支承|支撑|边界|预检|材料|孔位|哪些孔/.test(q)) {
    return {text:names[key]+"安装模态。"+(job.phase==="failed" ? job.error || "本次操作未完成。" :
      job.review ? meshSummary(job.review) : "本提案尚无冻结输入，请先在对应工况核对支承。"),
      links:key==="four" ? ["four"] : ["supports","mesh"]};
  }
  const n=Number(/([1-6])\s*阶/.exec(q)?.[1]);
  if (key && n>1 && job.result && evidence(s,v,key)) {
    return {text:names[key]+" · 运行 "+job.result.run_id+" 的第 "+n+" 阶为 "+
      job.result.frequencies_hz[n-1].toFixed(3)+" Hz。仅一阶频率参与本项判定。",links:[link,"conditions"]};
  }
  const review=/合入|合并|审批|评审|批准|主线|阻断/.test(q) || (page==="decision" && !key);
  const both=review || !key || /比较|对比|最差|最不利/.test(q);
  let text="一阶频率下限 "+d.limit_hz+" Hz。";
  if (both || key==="eight") text+=describe(s,v,"eight");
  if (both || key==="four") text+=describe(s,v,"four");
  if (both && d.worst && evidence(s,v,d.worst)) text+="已采信的必验工况中，"+names[d.worst]+"余量最小。";
  if (/模态|振型/.test(q)) text+="振型仅表示相对形态，近频组请核对子空间。";
  if (review) {
    const missing=(["eight","four"] as const).some(k=>d.metrics[k].required && !evidence(s,v,k));
    if (v.head==="R04") text+="当前主线为 R04。";
    text+=(d.simulated ? "模拟流程，" : "")+stages[d.stage]+"。";
    if (d.blockers.length) text+=d.blockers.join("，")+"。";
    else if (missing) text+="必验运行证据不完整，请先核对来源。";
    else if (d.can_merge) text+="可在评审页确认合入。";
    else if (d.can_approve) text+="可在评审页核对并批准。";
  }
  return {text,links:review ? ["decision","conditions"] : both ? ["conditions","decision"] : [link,"decision"]};
}

function answer(q:string,s:State,main:boolean,page:string):Answer {
  const {valid,head,four}=proposalFacts(s);
  const d=s.release || s.draft;
  const ref=s.adopted ? "R05":"R04";
  const run=main ? s.base:s.result;
  if (/执行|帮我改|签署|删除|移除|取消|提交|^(请|帮我|确认|立即|直接)+(采信|合并|批准|合入|退回)|^(采信|合并|批准|合入|退回)($|本|该|八孔|四孔)/.test(q)) {
    return {text:"本机咨询只读取资料。写入、复核与提交都需在工作页中单独操作，本次没有改动。",
      links:valid ? ["decision","conditions"] : ["CAD05","R05"]};
  }
  if (page==="four" || page==="conditions" || page==="decision" ||
    /四孔|四个孔|4\s*孔|工况|门限|下限|采信|评审|批准|合并|合入|审批|预算|余量|达标|必验|参考|主线/.test(q) ||
    q===valid?.four.result?.run_id || q===valid?.eight.result?.run_id ||
    (!main && valid && /频率|模态|结果|运行|阶|计算|求解/.test(q))) {
    if (!valid) return {text:"尚无可核对的提案验证资料，无法确认工况、采信或合入状态。",links:["CAD05","R05"]};
    return validationAnswer(q,s,valid,page);
  }
  if (/影响|改版|改为|改成|改到|5\s*mm/i.test(q)) {
    return {text:"筋厚改为 5 mm 后，需发布 R05，再由分析明确采用，重新核对孔位、网格和输入。八孔分析引用 "+ref+"。"+
      (four ? four+"。" : "")+head+"。",links:["CAD05","R05","comparison"]};
  }
  if (/定位|特征|几何|筋|孔位/.test(q)) {
    return main ? {text:"基线 R04 的加强筋为 4 mm，八个安装孔用于固定支承。",links:["CAD04","R04"]} :
      {text:"打开设计可单独查看加强筋或标出 H01–H08。几何定位不会确认计算支承。",links:["ribs","holes","supports"]};
  }
  if (/网格|支承|支撑|边界|约束|预检|材料|孔/.test(q)) {
    if (main) return {text:"基线 R04 固定八个安装孔的整孔壁。具体材料、网格与运行记录可从基线查阅。",links:["R04"]};
    const r=s.review;
    if (s.phase==="failed") return {text:s.error || "请先检查本次操作记录。",links:["R05"]};
    return r ? {text:meshSummary(r),links:["supports","mesh"]} :
      {text:s.adopted ? "八孔分析已换至 R05。尚无已冻结的新网格，请逐孔复查并预检。" : "分析仍引用 R04。R05 尚未用于本分析。",links:["R05","supports"]};
  }
  if (/频率|振型|模态|结果|运行|阶|计算|求解/.test(q) || run && q.trim()===run.run_id) {
    const n=Number(/([1-6])\s*阶/.exec(q)?.[1] || 1);
    return run ? {text:run.revision+" · 运行 "+run.run_id+" 的第 "+n+" 阶为 "+run.frequencies_hz[n-1].toFixed(3)+" Hz。振型仅表示相对形态，近频组请核对子空间。",links:main ? ["R04"]:["result","comparison"]} :
      {text:"尚未回读本提案的新运行。基线运行号为 "+s.base.run_id+"。",links:["R04","R05"]};
  }
  if (/质量|体积|版本|对比|修订/.test(q)) {
    return {text:"基线 R04 设计质量 "+grams(s.base.design_mass_kg)+"。"+(d ? (s.release?"已发布的 R05":"草稿")+" 为 "+grams(d.design_mass_kg)+"，增加 "+grams(d.design_mass_kg-s.base.design_mass_kg)+"。":"提案暂未保存改动。"),links:["comparison","CAD05"]};
  }
  return {text:"本机可查询改版影响、加强筋、安装孔、质量、网格和运行频率。当前没有连接外部模型。",links:["CAD05","R05"]};
}

export default function IterationAgent({state:s,page,name,icon,main,close,go}:Props) {
  const [threads,save]=useState<Exchange[][]>([[]]);
  const [current,select]=useState(0);
  const [history,show]=useState(false);
  const [input,write]=useState("");
  const feed=useRef<HTMLDivElement>(null);
  const thread=threads[current];
  const {valid,head,eight,four}=proposalFacts(s);
  const check=page==="four" || page==="conditions" || page==="decision" ? page : undefined;
  const snapshot=[s.id,s.version,s.validation?.version,s.validation?.head,valid?.decision.stage].join("/");
  const reviewStatus=!valid ? "验证资料未附" : valid.decision.stage==="merged" ? head :
    head+" · "+stages[valid.decision.stage];
  const design=main ? null : s.release || s.draft;
  const cad=page.startsWith("CAD"), cae=page==="R05" || page==="R04" || page==="four";
  const rev=check ? s.release?.revision || "待发布" : main ? "R04" : cae ? (s.adopted ? "R05" : "R04") : s.release ? "R05" : s.draft ? "草稿" : "R04";
  const source=(cad ? "CAD" : cae ? "CAE" : "Flow")+" / "+(main && !check ? "基线" : s.id)+" · "+rev;
  const prompts=page==="four" ? ["检查四孔约束和网格","四孔一阶频率是否达标？","对比两种工况"] :
    check ? ["对比八孔和四孔的采信与余量","核对前端盖和总成质量预算","当前能否批准或合入？"] :
    cad ? ["加强筋改为 5 mm 有何影响？","定位加强筋和安装孔","如何核对几何版本？"] :
    cae ? ["解释模态结果和频率","检查网格和边界条件","查看计算记录"] :
    ["端盖改版影响哪些分析？","定位加强筋和安装孔","对比设计质量"];
  useEffect(()=>{const el=feed.current;if (el) el.scrollTop=el.scrollHeight;},[thread,history]);
  function ask(value:string) {
    const question=value.trim();
    if (!question) return;
    const entry={question,source:source+" · "+name,version:s.version,snapshot,...answer(question,s,main,page)};
    save(threads.map((t,i)=>i===current ? [...t,entry] : t));
    write("");show(false);
  }
  return <>
    <div className="ve-agent-title ia-title"><Sparkles/>Agent <small>本机只读</small>
      <button title="新对话" onClick={()=>{if(thread.length){save([...threads,[]]);select(threads.length);} write("");show(false);}}><Plus/></button>
      <button title="历史对话" aria-pressed={history} onClick={()=>show(!history)}><History/></button>
      <button title="收起 Agent" onClick={close}><PanelRight/></button>
    </div>
    <div className="ve-context">
      <small>{source}</small>
      <strong>{icon}{name}<button title="定位当前对象" onClick={()=>go(check ?? (main ? (cae?"R04":"CAD04") : cae?"R05":"CAD05"))}><Crosshair/></button></strong>
      <small>{check ? reviewStatus :
        main ? "R04 基线 · 只读" : valid ? head : s.events.at(-1)?.message}</small>
    </div>
    <div className="ve-agent-body ia-feed" ref={feed}>
      {history ? <><h2>历史对话</h2>{threads.map((t,i)=><button key={i} onClick={()=>{select(i);show(false);}}>
        {t[0]?.question || "新对话"}<small>{t.length} 条</small></button>)}<p>仅保留本页会话，刷新或切换提案后清空。</p></> :
        thread.length ? thread.map((row,i)=><div key={i} className="ia-row">
          <small>{row.source} · v{row.version}</small>
          <p>{row.question}</p><strong><Sparkles/> 工程助手</strong>
          <p>{row.text}</p>
          {row.snapshot===snapshot ? row.links.map(to=><button key={to} onClick={()=>go(to)}>{targetNames[to]}<ArrowUpRight/></button>) :
            <small>提案已更新，历史引用仅供查阅。请用当前版本重新提问。</small>}
        </div>) : <>
          <span><Sparkles/>工程助手</span><h2>{name}</h2>
          <div className="ve-agent-stats">
            {check ? valid ? <>
              <span>一阶频率下限 <b>{valid.decision.limit_hz} Hz</b></span>
              <span>八孔必验 <b>{s.phase==="completed" ? eight : "暂无已核对的运行"}</b></span>
              <span>{four}</span>
              <span>质量预算 <b>{valid.decision.mass.passed ? "达标" : "超限"}</b></span>
            </> : <span>暂无可核对的提案验证资料。</span> :
            cae ? <><span>几何输入 <b>{rev}</b></span>
              <span>网格 <b>{main ? "基线" : s.review ? s.review.elements+" 个 C3D10":"未生成新网格"}</b></span>
              <span>运行 <b>{main ? s.base.run_id : s.result?.run_id || "无新运行"}</b></span></> :
              <><span>加强筋 <b>{design?.rib_mm || 4} mm</b></span>
                <span>设计质量 <b>{grams((design || s.base).design_mass_kg)}</b></span>
                <span>关联分析 <b>{valid && !main ? "八孔、四孔安装模态" : "八孔安装模态"}</b></span></>}
          </div>
          <p>{check ? "可核对工况与评审记录。采信、批准和合入需在工作页确认。" :
            cae?"可核对本次边界条件、计算输入和结果。": "可以定位设计特征，或核对改版后需要复算的分析。"}</p>
          {prompts.map(q=><button key={q} onClick={()=>ask(q)}>{q}<ArrowUpRight/></button>)}
        </>}
    </div>
    <div className="ia-compose">
      <div><textarea aria-label="询问当前对象" placeholder="询问当前对象或描述需要核对的内容…" value={input}
        maxLength={600} rows={2} onChange={e=>write(e.target.value)}
        onKeyDown={e=>{if(e.key==="Enter" && !e.shiftKey && !e.nativeEvent.isComposing){e.preventDefault();ask(input);}}}/>
        <div><span>Ask 咨询</span><small>本机规则</small>
          <button title="发送" disabled={!input.trim()} onClick={()=>ask(input)}><ArrowUp/></button></div>
      </div><small>Enter 发送 · Shift + Enter 换行</small>
    </div>
  </>;
}
