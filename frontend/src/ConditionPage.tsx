import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Activity, ArrowLeft, Box, CircleDot, Columns2, FileCheck2, FileText, Grid3x3, History,
  Home, Layers, ListTree, Pin, Play, RotateCcw, X,
} from "lucide-react";
import { reviewKeys, type Precheck, type IterationState } from "./iteration";
import type { ConditionPairing, Source, ValidationProps, Four } from "./validation";
import { Facts, useCamera } from "./ModalAnalysis";
import ModalViewport, { type SurfaceModel } from "./ModalViewport";
import { count, delta, hz, type Model } from "./modalData";
import "./modal.css";
import "./conditionPage.css";

const four = ["H01", "H03", "H05", "H07"];
const eight = Array.from({length: 8}, (_, i) => "H0" + (i + 1));
const released = eight.filter(id => !four.includes(id));
const orders = [1, 2, 3, 4, 5, 6];
type Review = Precheck & {
  step_sha256?: string; mesh_sha256?: string; request?: string; checklist?: string[];
};
type Surface = SurfaceModel & Partial<Omit<Model, keyof SurfaceModel>> & {step_sha256?: string};
type Result = NonNullable<IterationState["result"]>;
type Camera = ReturnType<typeof useCamera>;
type Side = {
  title: string; ids: string[]; model: Surface | null; review: Review | null;
  run: Result | null; missing: string[]; issue: string; fields: number[];
};

function inspect(ids: string[], source: Surface | null, review: Review | null, run: Result | null,
  reference: Source | null, step: string): Side {
  const title = ids === four ? "四孔" : "八孔";
  const side: Side = {title, ids, model:null, review, run:null, missing:ids, issue:"", fields:[]};
  if (!step) return {...side, issue:"未取得 R05 发布件。"};
  if (review && (review.revision !== "R05" || (review.step_sha256 && review.step_sha256 !== step))) {
    return {...side, issue:"冻结输入与 R05 几何不一致。"};
  }
  if (run && review && run.revision === "R05" && run.run_id && run.nodes === review.nodes &&
      run.elements === review.elements && reference?.run_id === run.run_id && reference.review_sha256 === review.sha256 &&
      reference.inp_sha256 === review.inp_sha256 && reference.hz === run.frequencies_hz[0]) side.run = run;
  else if (run) return {...side, issue:"本次运行与工况来源不一致。"};
  if (!source) return {...side, issue:"尚未取得本工况的模型。"};
  const hashes = source.hashes;
  if ((source.revision && source.revision !== "R05") || (source.step_sha256 && source.step_sha256 !== step) ||
      (source.run && source.run !== side.run?.run_id) ||
      (review && (!review.sha256 || !review.inp_sha256 || hashes?.["review.json"] !== review.sha256 ||
        hashes["R05.step"] !== step || hashes["R05.inp"] !== review.inp_sha256 ||
        (review.mesh_sha256 && hashes["mesh.json"] !== review.mesh_sha256)))) {
    return {...side, issue:"模型、复核摘要或运行不匹配，已停止显示。"};
  }
  const {points, triangles, supports, mesh} = source;
  if (!points?.length || !triangles?.length || !supports || triangles.some(tri =>
    tri.length !== 3 || tri.some(i => !points[i]))) return {...side, issue:"外表面数据不完整。"};
  // STEP 预览保留全部安装位置，四孔视图仅标出本工况目标。冻结后另核对实际支承集。
  const nodes = new Set<number>();
  const faces = ids.flatMap(id => mesh?.holes?.[id]?.cad_faces ?? []);
  side.missing = ids.filter(id => {
    const rows = supports[id];
    if (!rows?.length || rows.some(i => !points[i])) return true;
    const labels = rows.map(i => points[i][0]);
    const repeated = labels.some(n => nodes.has(n)) || new Set(labels).size !== labels.length;
    labels.forEach(n => nodes.add(n));
    const h = mesh?.holes?.[id];
    return repeated || (!!review && (!h?.cad_faces?.length || !(h.side_count > 0) || h.node_count !== rows.length ||
      h.cad_faces.some(n => !(n > 0) || faces.indexOf(n) !== faces.lastIndexOf(n))));
  });
  const mapped = ids.filter(id => !side.missing.includes(id));
  side.model = {...source, supports:Object.fromEntries(mapped.map(id => [id, supports[id]]))};
  if (side.missing.length) side.issue = "请核对缺失或冲突的安装位置 " + side.missing.join("、");
  else if (review && (Object.keys(supports).length !== ids.length || Object.keys(mesh?.holes ?? {}).length !== ids.length ||
      nodes.size !== review.fixed_nodes || !review.midpoints || review.midpoints >= review.fixed_nodes)) {
    side.issue = "节点覆盖或中间节点与冻结输入不一致。";
  }
  if (!side.issue && side.run && source.run === side.run.run_id) {
    const result = side.run;
    side.fields = orders.filter(n => {
      const matches = source.fields.filter(f => f.mode === n);
      const field: Partial<Model["fields"][number]> | undefined = matches[0];
      const value = result.frequencies_hz[n - 1];
      return matches.length === 1 && Number.isFinite(value) && field?.vectors?.length === points.length &&
        field.vectors.every(v => v.length === 3 && v.every(Number.isFinite)) &&
        (field.dat_hz == null || Number(field.dat_hz) === value) &&
        (field.covered_nodes == null || field.covered_nodes === result.nodes);
    });
  }
  return side;
}

function frequency(side: Side, mode: number) {
  const value = side.run?.frequencies_hz[mode - 1];
  return value != null && Number.isFinite(value) ? value : null;
}
function Controls({tools}: {tools: Camera}) {
  const {wire, anchors, onCamera} = tools.view;
  return <div className="mc-controls">
    <button aria-label="恢复视角" title="恢复视角" onClick={() => onCamera({yaw:-.42,pitch:.76,zoom:1})}><Home/></button>
    <button aria-label="俯视" title="俯视" onClick={() => onCamera({yaw:0,pitch:0,zoom:1})}><Layers/></button>
    <button aria-label="网格线" title="网格线" aria-pressed={wire} onClick={() => tools.mesh(!wire)}><Grid3x3/></button>
    <button aria-label="支承标注" title="支承标注" aria-pressed={anchors} onClick={() => tools.mark(!anchors)}><CircleDot/></button>
  </div>;
}

function Scene({side, tools, mode, pick}: {side: Side; tools: Camera; mode: number; pick?: (id: string) => void}) {
  if (!side.model || (mode && !side.fields.includes(mode))) return <div className="ccx-empty" role="status">
    {side.issue || (side.run ? "第 " + mode + " 阶振型缺失或与网格不符" : "尚无本工况的运行结果")}
  </div>;
  return <ModalViewport {...tools.view} model={side.model} mode={mode} onHole={pick ?? tools.view.onHole}/>;
}

function Frequencies({side, mode, select}: {side: Side; mode: number; select: (mode: number) => void}) {
  return <div className="mc-freq" role="group" aria-label={side.title + "固有频率"}>{orders.map(n => {
    const f = frequency(side, n);
    return <button key={n} aria-pressed={mode === n} onClick={() => select(n)}>
      <small>第 {n} 阶{side.run && side.model && !side.fields.includes(n) && " · 缺场"}</small>
      <strong>{f == null ? "—" : hz(f)}</strong>
    </button>;
  })}</div>;
}

type ModePair = ConditionPairing["pairs"][number] & {delta_percent?: number | null};

function pairLabel(pair: ModePair, base: number | null) {
  const {mode8, mode4, mac, delta_hz, delta_percent} = pair;
  const percent = delta_percent === undefined && delta_hz != null && base != null && base > 0
    ? 100 * delta_hz / base : delta_percent;
  const label = mode8 + " ↔ " + mode4 + " · MAC " + (mac?.toFixed(6) ?? "未附");
  if (percent == null || !Number.isFinite(percent)) return label;
  return label + " · " + (percent < 0 ? "−" : percent > 0 ? "+" : "") + Math.abs(percent).toFixed(2) + "%";
}

function Compare({left, right, pairing, assetsPending, error}: {
  left: Side; right: Side; pairing?: ConditionPairing | null; assetsPending: boolean; error: string;
}) {
  const tools = useCamera();
  const [a, setA] = useState(1);
  const [b, setB] = useState(1);
  const [inputs, show] = useState(false);
  const shared = left.run && right.run && left.run.run_id === right.run.run_id;
  const valid = !shared && !left.issue && !right.issue && left.run && right.run && pairing?.run8 === left.run.run_id &&
    pairing.run4 === right.run.run_id && pairing.nodes === left.run.nodes && pairing.nodes === right.run.nodes;
  // 两个场和 MAC 分开返回。资料未齐时不能把空列表解释为未配对。
  const waiting = !left.run || !right.run ? "待回读" : assetsPending ? (error ? "未加载" : "加载中") : "";
  const pairs = orders.map(n => {
    if (!valid) return waiting || "未配对";
    const p = pairing.pairs?.find(item => item.mode8 === n);
    if (!p) return "未附资料";
    if (!p.mode4 || p.status === "unpaired" || p.status === "subspace_only") return "未配对";
    if (p.delta_hz == null || !Number.isFinite(p.delta_hz) ||
        !left.fields.includes(n) || !right.fields.includes(p.mode4)) return "待核验";
    return {...p, mode4:p.mode4, delta_hz:p.delta_hz};
  });
  const first = pairs[0];
  const playable = !shared && !inputs && left.fields.includes(a) && right.fields.includes(b);
  useEffect(() => { if (!playable) tools.play(false); }, [playable, tools.play]);
  function column(side: Side, n: number, select: (n: number) => void) {
    const r = side.review;
    return <section className="mc-side" aria-label={side.title + "固定"}>
      <div className="mc-flex"><strong>{side.title}固定 · R05</strong>
        <small>{side.run?.run_id ?? "未回读"}</small>
        <select aria-label={side.title + "阶次"} value={n} onChange={e => select(Number(e.target.value))}>
          {orders.map(k => <option key={k} value={k}>第 {k} 阶</option>)}
        </select>
      </div>
      <div className="mc-twin-scene">
        {shared ? <div role="alert" className="ccx-empty">两个工况引用了同一运行，请核对来源。</div> :
          <Scene side={side} mode={n} tools={tools}/>}
      </div>
      <small>{side.ids.join(" · ")}　{r ? count(r.fixed_nodes) + " 固定节点" : "待预检"}</small>
      <Frequencies side={side} mode={n} select={select}/>
    </section>;
  }
  const rows: [string, (s: Side) => ReactNode][] = [
    ["运行号", s => s.run?.run_id], ["固定位置", s => s.ids.join("、")],
    ["释放孔位", s => !s.review || s.issue ? "待核验" : s === left ? "无" : released.join("、")],
    ["固定节点 / 中间节点", s => s.review && count(s.review.fixed_nodes) + " / " + count(s.review.midpoints)],
    ["节点 / 单元", s => s.review && count(s.review.nodes) + " / " + count(s.review.elements)],
    ["边界", s => s.review?.constraints], ["单位制", s => s.review?.units],
    ["材料", s => s.review && items(s.review).materials[1]], ["请求", s => s.review?.request],
    ["STEP", s => s.review?.step_sha256],
    ["网格", s => s.review?.mesh_sha256], ["INP", s => s.review?.inp_sha256], ["复核包", s => s.review?.sha256],
  ];
  return <div className="ccx-compare">
    <div className="mc-flex"><strong>同版工况对照</strong><span className="mc-chip">R05 · 5 mm</span>
      <div className="mc-space"/><button className="mc-outline" aria-pressed={inputs} onClick={() => show(!inputs)}>
        {inputs ? <Activity/> : <FileText/>}{inputs ? "返回振型" : "输入与支承"}</button></div>
    {inputs ? <div className="ccx-table"><table aria-label="工况输入对照">
      <thead><tr><th>属性</th><th>八孔固定</th><th>四孔固定</th></tr></thead>
      <tbody>{rows.map(([label, read]) => <tr key={label}><th>{label}</th>
        <td>{read(left) ?? "未附"}</td><td>{read(right) ?? "未附"}</td></tr>)}</tbody>
    </table>
      {valid && pairing.mac_matrix?.length === 6 && <details>
        <summary>全节点 MAC 矩阵 · 行为八孔，列为四孔</summary>
        <table aria-label="全节点 MAC 矩阵">
          <thead><tr><th>八孔 / 四孔</th>{orders.map(n => <th key={n}>{n} 阶</th>)}</tr></thead>
          <tbody>{pairing.mac_matrix.map((row,i) => <tr key={i}><th>{i+1} 阶</th>
            {orders.map(n => <td key={n}>{Number.isFinite(row[n-1]) ? row[n-1].toFixed(5) : "—"}</td>)}</tr>)}</tbody>
        </table>
        <p>按节点编号对齐三向位移，全部节点等权。近频簇内单个相似度仅供查阅。</p>
      </details>}
    </div> : <>
      <div className="mc-flex">同步视角<Controls tools={tools}/>{tools.zoomer}<div className="mc-space"/>
        {playable && tools.playback}</div>
      <div className="mc-split">{column(left, a, setA)}{column(right, b, setB)}</div>
      <div className="ccx-pair-summary" aria-live="polite">
        <span>八孔首阶配对</span>
        <strong>{typeof first !== "string" ? pairLabel(first, frequency(left, first.mode8)) :
          waiting ? "配对资料" + waiting : valid ? "首阶" + first : "请核对运行与配对资料"}</strong>
      </div>
      <div className="ccx-differences">
        <strong>同序差值 · Hz</strong>{orders.map(n => {
          const x = frequency(left, n), y = frequency(right, n);
          return <button key={n} aria-label={"同序第 " + n + " 阶"} aria-pressed={a === n && b === n}
            onClick={() => {setA(n);setB(n);}}><small>{n} 阶</small>
            {!shared && x !== null && y !== null ? delta(y-x, "") : "—"}</button>;
        })}
        <strong>配对频差 · Hz</strong>{orders.map((n, i) => {
          const p = pairs[i];
          if (typeof p === "string") return <span key={n}>{p}</span>;
          const m = p.mode4;
          return <button key={n} title={"全节点 MAC " + (p.mac?.toFixed(6) ?? "未附")}
            aria-pressed={a === n && b === m} onClick={() => {setA(n);setB(m);}}>
            <small>{n} ↔ {m}</small>{delta(p.delta_hz,"")}</button>;
        })}
      </div>
      <small>四孔 − 八孔，频率单位 Hz。近频振型可能换序或混合，同序差值不代表配对。
        {valid && "全节点 MAC · " + count(pairing.nodes) + " 节点，点击已配对的频差查看两阶。"}</small>
    </>}
  </div>;
}

const stages: Record<Four["phase"], string> = {
  idle:"复查四孔", preparing:"预检中", prepared:"待人工复核", confirming:"复核中", confirmed:"已复核 · 待提交",
  running:"运行中", completed:"已回读", failed:"未完成",
};
type Key = typeof reviewKeys[number];
type Panel = "固定支承" | "复核与运行" | "输入快照" | "网格" | "振型结果" | "作业状态";

function items(r: Review): Record<Key, [string, string]> {
  const m = r.material;
  return {
    units:["单位制", r.units],
    materials:["材料", "示例铝 · 单实体 · E " + count(m.E_MPa) + " MPa · ν " + m.nu + " · " + m.rho_kg_m3 + " kg/m³"],
    loads:["载荷与作用区域", r.loads],
    constraints:["约束", r.constraints + " · " + count(r.fixed_nodes) + " 节点，含 " + count(r.midpoints) + " 中间节点"],
    mesh_quality:["网格质量", count(r.nodes) + " 节点 · " + count(r.elements) + " C3D10 · 最小 SICN " +
      r.min_sicn.toPrecision(5) + " · 最小 det J " + r.min_det_jac.toPrecision(5)],
    conversion:["转换核对", m.rho_t_mm3 + " t/mm³ · 网格体积偏差 " + r.mesh_volume_delta_percent.toFixed(5) + "%"],
  };
}

function Record({data, side}: {data: ValidationProps["data"]; side: Side}) {
  const {trace, reviewer} = data.four;
  return <>
    <Facts items={[["作业状态", stages[data.four.phase]], ["复核人", trace?.simulated ? "自动化模拟复核" : reviewer || "未附"],
      ["任务", trace?.job_id || side.model?.job || "未附"], ["票据", trace?.ticket_id || side.model?.ticket || "未附"],
      ["运行号", side.run?.run_id || trace?.run_id || "未附"]]}/>
    {trace?.log_tail ? <details open><summary>CalculiX 日志</summary><pre>{trace.log_tail}</pre></details> :
      <p>本次暂未附求解日志。</p>}
    {!!side.model?.warnings?.length && <p role="alert">求解警告　{JSON.stringify(side.model.warnings)}</p>}
    <strong>提案操作记录</strong>
    {[...data.events].reverse().map(e => <p key={e.seq}><small>{e.time}</small><br/>{e.action} · {e.seq}</p>)}
  </>;
}

function FourPage({data, act, busy, error, side, readOnly}: ValidationProps & {side: Side}) {
  const {phase, reviewer, trace} = data.four;
  const {review:r, model, missing, issue, run} = side;
  const locked = !!readOnly || data.decision.stage === "merged";
  const task: Panel = phase === "idle" ? "固定支承" : phase === "completed" ? "振型结果" :
    phase === "prepared" || phase === "confirmed" ? "复核与运行" : "作业状态";
  const [panel, show] = useState<Panel | null>(task);
  const root = useRef<HTMLDivElement>(null);
  const [compact, compactMode] = useState(false);
  const [tree, expand] = useState(true);
  useEffect(() => {
    const el = root.current!;
    const resize = () => { if (el.clientWidth) compactMode(el.clientWidth <= 760); };
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    resize();
    return () => observer.disconnect();
  }, []);
  useEffect(() => { expand(!compact); }, [compact]);
  function openPanel(next: Panel | null) {
    if (compact) expand(false);
    show(next);
  }
  const [mode, select] = useState(1);
  const [selected, choose] = useState<string[]>([]);
  const [checks, check] = useState<Key[]>([]);
  const [name, enter] = useState("");
  const [pending, wait] = useState("");
  const [failed, fail] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const sending = useRef(false);
  const tools = useCamera();
  const viewing = panel === "振型结果";
  const field = viewing && side.fields.includes(mode);
  useEffect(() => { if (!field) tools.play(false); }, [field,tools.play]);
  const supports = four.filter(id => selected.includes(id) && !missing.includes(id));
  const remaining = four.filter(id => !supports.includes(id));
  const checked = phase === "idle" ? supports.join("、") || "尚未核对" :
    r && model && !issue ? Object.keys(model.supports).sort().join("、") : "待核验";
  const prerequisite = data.eight.phase !== "completed" || !data.sources.eight;
  const disabled = locked || prerequisite || busy || !!pending;
  const summary = r?.material && items(r);
  const invalid = !summary || !!issue || !!error || !r || !r.sha256 || !r.inp_sha256 ||
    !r.units || !r.constraints || !r.loads || !Number.isFinite(r.mesh_volume_delta_percent) || !Number.isFinite(r.material?.nu) ||
    (r.checklist && (r.checklist.length !== 6 || reviewKeys.some(k => !r.checklist!.includes(k)))) ||
    ![r.nodes,r.elements,r.min_sicn,r.min_det_jac,r.material.E_MPa,r.material.rho_t_mm3,r.material.rho_kg_m3]
      .every(n => Number.isFinite(n) && n > 0);
  const canRun = phase === "confirmed" && !disabled && !invalid && !!reviewer?.trim();
  useEffect(() => {
    tools.mark(panel === "固定支承");
    tools.mesh(panel === "网格");
  }, [panel, tools.mark, tools.mesh]);
  async function send(action: string, args?: Record<string, unknown>) {
    if (disabled || sending.current) return;
    sending.current = true;
    wait(action);
    fail("");
    try { await act(action, args); }
    catch (e) { fail(e instanceof Error ? e.message : "操作失败，请核对作业状态。"); }
    finally { sending.current = false; wait(""); }
  }
  function pick(id: string) { tools.view.onHole(id); openPanel("固定支承"); }
  const hole = tools.view.hole;
  const binding = model?.mesh?.holes?.[hole];
  const entry = (p: Panel, icon: ReactNode, note?: string) =>
    <button aria-pressed={p === panel} onClick={() => openPanel(p)}>{icon}{p}
      {note && <><span className="mc-space"/><small>{note}</small></>}</button>;
  function primary() {
    if (panel !== task) return <button className="mc-primary" onClick={() => show(task)}>返回{task}</button>;
    if (locked) return <small>只读记录</small>;
    switch (phase) {
      case "idle": return <button className="mc-primary" disabled={disabled || !!issue || !!remaining.length || !!error}
        onClick={() => void send("prepare",{supports})}><Grid3x3/>四孔预检</button>;
      case "prepared": return <button className="mc-primary"
        disabled={disabled || invalid || !name.trim() || !reviewKeys.every(k => checks.includes(k))}
        onClick={() => void send("confirm",{reviewer:name.trim(),checklist:reviewKeys.filter(k => checks.includes(k))})}>
        <FileCheck2/>签署复核</button>;
      case "confirmed": return <button className="mc-primary" disabled={!canRun}
        onClick={() => dialog.current?.showModal()}><Play/>提交求解</button>;
      case "failed": return <button className="mc-outline" disabled={disabled}
        onClick={() => void send("retry")}><RotateCcw/>返回复查</button>;
      default: return <small>可离开页面，返回后查看作业记录。</small>;
    }
  }
  function content() {
    switch (panel) {
      case "固定支承": return <>
        <Facts items={[["支承方式","四孔 · 三向平移固定"],["映射覆盖",(4-missing.length)+"/4"],
          ["固定节点",r ? count(r.fixed_nodes) : "待预检"]]}/>
        <p>{phase === "idle" && !locked ? "点孔号定位，逐项勾选已复查的安装面。" : "点孔号查看本工况的支承映射。"}</p>
        <div className="ccx-holes">{four.map(id => <div key={id}>
          {phase === "idle" && !locked && <input type="checkbox" aria-label={"已复查 " + id} disabled={disabled || missing.includes(id)}
            checked={supports.includes(id)} onChange={e => {
              choose(e.target.checked ? [...supports,id] : supports.filter(p => p !== id)); pick(id);
            }}/>}
          <button aria-pressed={hole === id} onClick={() => pick(id)}>{id}</button>
        </div>)}</div>
        {phase === "idle" && !locked && <p role="status">已复查 {supports.length}/4{remaining.length > 0 && " · 待查 " + remaining.join("、")}</p>}
        <div className="ccx-supports" aria-live="polite">
          <Facts items={[["已核对孔位", checked],
            ["已释放孔位", r && issue ? "待核验" : released.join("、") + (r ? "" : "（预览）")]]}/>
        </div>
        {r && binding && model && <><Facts items={[["孔位",hole],["CAD 面",binding.cad_faces.join("、")],
          ["单元侧",binding.side_count],["节点数",binding.node_count]]}/>
          <details><summary>节点号</summary><code>{model.supports[hole]?.map(i => model.points[i][0]).join(" · ")}</code></details></>}
        <p className="ccx-note">{r ? r.constraints : "沿用 R05 几何，预览仅标出四个目标孔。预检会生成独立输入，八孔工况保持原样。"}</p>
      </>;
      case "网格": return r ? <Facts items={[["类型","C3D10"],["节点",count(r.nodes)],["单元",count(r.elements)],
        ["固定节点",count(r.fixed_nodes)],["含中间节点",count(r.midpoints)],["最小 SICN",r.min_sicn],
        ["最小雅可比行列式",r.min_det_jac],["体积偏差",r.mesh_volume_delta_percent.toFixed(5)+"%"]]}/> :
        <p>四孔网格尚未核验。请先复查支承并预检。</p>;
      case "作业状态": return <Record data={data} side={side}/>;
      case "复核与运行": case "输入快照": return !r || !summary ? <p>四孔输入尚未冻结。请先复查支承并预检。</p> : <>
        <strong>R05 · 四孔固定 · CalculiX</strong>
        <p>{r.request || "提取前六阶固有频率和归一化振型 U"}</p>
        {panel === "复核与运行" && phase === "prepared" && !locked ? <>
          <strong>人工复核　{checks.length}/6</strong>
          {reviewKeys.map(k => <label className="ccx-check" key={k}>
            <input type="checkbox" aria-label={summary[k][0]} checked={checks.includes(k)} disabled={disabled || invalid}
              onChange={e => check(e.target.checked ? [...checks, k] : checks.filter(c => c !== k))}/>
            <span><strong>{summary[k][0]}　</strong>{summary[k][1]}</span>
          </label>)}
          <label className="ccx-name">复核人<input maxLength={80} autoComplete="off" value={name} disabled={disabled}
            placeholder="输入复核人姓名" onChange={e => enter(e.target.value)}/></label>
          <p className="ccx-note">仅签署这份四孔输入，提交求解需另行确认。</p>
        </> : <Facts items={[["运行号", run?.run_id || "未附"],["复核人",trace?.simulated ? "自动化模拟复核" : reviewer || "未附"],
          ...reviewKeys.map(k => summary[k])]}/>}
        <details><summary>冻结文件 · SHA-256</summary>STEP<code>{r.step_sha256 ?? "未附"}</code>
          网格<code>{r.mesh_sha256 ?? "未附"}</code>INP<code>{r.inp_sha256}</code>复核包<code>{r.sha256}</code></details>
      </>;
    }
  }
  const value = frequency(side, mode);
  const warning = failed || data.four.error || error || (prerequisite ? "请先在八孔模态完成 R05 运行，再复查四孔。" :
    model || r ? issue : "");
  const metric = data.decision.metrics?.four;
  const evidence = run && metric && metric.run_id === run.run_id ?
    ({missing:"待验证",candidate:"候选 · 待采信",returned:"已退回",passed:"已采信 · 达标",failed:"已采信 · 未达标"} as const)[metric.status] :
    "一阶来源待核对";
  return <>
    <div className="mc-line mc-bar">
      <button aria-pressed={tree} onClick={() => {if (!tree && compact) show(null);expand(!tree);}}><ListTree/>系统树</button>
      {entry("固定支承", <Pin/>)}{entry("输入快照", <FileText/>)}{entry("网格", <Grid3x3/>)}
      <span className="mc-space"/>{entry("作业状态", <History/>)}
      <button className="mc-primary" onClick={() => openPanel(task)}>{stages[phase]}</button>
    </div>
    {warning && <div role="alert" className="ccx-error">{warning}</div>}
    <div className="mc-layout" ref={root}>
      {tree && <div className="mc-tree mc-surface">
        <button onClick={() => openPanel("输入快照")}><Box/><strong>前端盖 · R05</strong><small>1 体</small></button>
        <button className="mc-group" onClick={() => openPanel(task)}><Activity/><strong>四孔安装模态</strong></button>
        {entry("固定支承",<Pin/>,phase === "idle" ? supports.length + "/4" : (4-missing.length) + "/4")}
        {entry("网格",<Grid3x3/>,r ? "C3D10" : "待预检")}{entry("输入快照",<FileText/>,r ? "只读" : "未生成")}
        {entry("复核与运行",<FileCheck2/>,stages[phase])}{entry("振型结果",<Activity/>,side.fields.length+"/6")}
        {entry("作业状态",<History/>)}
      </div>}
      {panel && !viewing && <div className="mc-info mc-surface" key={panel}>
        <div className="mc-panel-head"><strong>{panel}</strong><span className="mc-space"/>
          <button aria-label="关闭设置" onClick={() => show(null)}><X/></button></div>
        <div className="mc-inner">{content()}</div>
        <div className="ccx-actions">{pending && <small>等待本机回执…</small>}{primary()}</div>
      </div>}
      <div className="mc-main">
        <div className="mc-scene">
          <Scene side={side} mode={viewing ? mode : 0} tools={tools} pick={pick}/>
          <div className="mc-overlay"><span>{run?.run_id || "R05 · 四孔固定"}</span>
            <strong>{viewing && value !== null ? "第 " + mode + " 阶　" + hz(value) + " Hz" :
              r ? "四孔冻结输入" : "四孔支承预览"}</strong></div>
          <Controls tools={tools}/>{tools.zoomer}
        </div>
        {viewing && run && <div className="mc-surface mc-results">
          <div className="mc-flex"><Activity/><strong>固有频率</strong><small>Hz</small>
            <span className="mc-chip">一阶 · {evidence}</span>
            <div className="mc-space"/>{field && tools.playback}
            <button className="mc-outline" onClick={() => show("作业状态")}><History/>运行记录</button></div>
          <Frequencies side={side} mode={mode} select={select}/>
          <small>R05 · {run.run_id}　各阶振型独立归一化，倍率仅影响显示。</small>
        </div>}
      </div>
    </div>
    {phase === "confirmed" && !locked && r && <dialog ref={dialog} aria-label="确认提交四孔求解">
      <h2>确认提交四孔求解</h2><p>R05 · H01、H03、H05、H07 · CalculiX 前六阶</p>
      <p>复核人　{reviewer}</p>复核包 SHA-256<code>{r.sha256}</code>
      <div className="ccx-actions"><button onClick={() => dialog.current?.close()}>取消</button>
        <button className="mc-primary" disabled={!canRun} onClick={() => {
          if (!canRun || !dialog.current?.open) return;
          dialog.current.close(); void send("run");
        }}>确认提交求解</button></div>
    </dialog>}
  </>;
}

export default function ConditionPage(props: ValidationProps) {
  const {data, page, open, pairing} = props;
  const {sources, decision, four:f, eight:e} = data;
  const left = useMemo(() => inspect(eight, props.eight, e.review, e.phase === "completed" ? e.result : null,
    sources.eight, sources.step_sha256), [props.eight,e,sources]);
  const right = useMemo(() => {
    // 预检前只复用同版位置，绝不带入八孔位移场、运行号或票据。
    const preview = f.phase === "idle" && left.model ? {
      points:left.model.points, triangles:left.model.triangles, supports:left.model.supports, fields:[],
    } : null;
    const side = inspect(four, f.phase === "idle" ? preview : props.four, f.review,
      f.phase === "completed" ? f.result : null, sources.four, sources.step_sha256);
    const r = side.review, base = left.review;
    if (r && base && (r.sha256 === base.sha256 || r.inp_sha256 === base.inp_sha256 ||
        (r.mesh_sha256 && base.mesh_sha256 && r.mesh_sha256 !== base.mesh_sha256) ||
        (side.run && side.run.run_id === left.run?.run_id))) {
      return {...side, model:null, run:null, fields:[], issue:"请核对独立的四孔输入、运行号和同版网格。"};
    }
    return side;
  }, [props.four, f, left, sources]);
  const key = [data.id, data.version, sources.release_id, sources.step_sha256, f.phase, f.attempt,
    f.review?.sha256, f.review?.inp_sha256, f.result?.run_id].join("/");
  return <div className="mc-shell ccx-root" data-view={page}>
    <div className="mc-analysis">
      <div className="mc-line ccx-bar">
        <button onClick={() => open("Flow")}><ArrowLeft/>返回 Flow</button>
        <strong>前端盖 · R05</strong><span className="mc-chip">CalculiX</span>
        <button onClick={() => open("R05")}><Activity/>八孔模态</button>
        <button aria-pressed={page === "four"} onClick={() => open("four")}><Activity/>四孔模态</button>
        <span className="mc-warn">{decision.four_required ? "四孔必验" : "四孔参考"}</span>
        {(decision.simulated || sources.four?.simulated || f.trace?.simulated) && <small>模拟复核</small>}
        {(decision.stage === "merged" || props.readOnly) && <span className="mc-chip">
          {decision.stage === "merged" ? "已合入 · 只读" : "只读"}</span>}
        <div className="mc-space"/>
        <button aria-pressed={page === "conditions"} onClick={() => open("conditions")}><Columns2/>工况对照</button>
        <button className="mc-outline" onClick={() => open("decision")}>验证与评审</button>
      </div>
      {page === "conditions" ? <>
        {props.error && <div role="alert" className="ccx-error">{props.error}</div>}
        <Compare key={key} {...{left, right, pairing}} assetsPending={!props.eight || !props.four || !pairing}
          error={props.error}/>
      </> : <FourPage key={key} {...props} side={right}/>}
    </div>
  </div>;
}
