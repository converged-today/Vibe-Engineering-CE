import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import {
  Activity, ArrowLeft, ArrowRight, Box, CheckCheck, ChevronDown, ChevronRight, CircleAlert,
  FileCheck2, FileText, GitCompare, Grid3x3, History, Layers, ListTree, LoaderCircle,
  Pin, Play, RotateCcw, SlidersHorizontal, X, type LucideIcon,
} from "lucide-react";
import type { IterationProps, IterationState, Precheck } from "./iteration";
import { reviewKeys } from "./iteration";
import { proposalFacts } from "./IterationAgent";
import { Facts, useCamera } from "./ModalAnalysis";
import ModalViewport, { type SurfaceModel } from "./ModalViewport";
import { count, hz, type Model } from "./modalData";
import "./modal.css";
import "./recompute.css";

type Phase = IterationState["phase"];
type RecomputeProps = IterationProps & {
  focusRequest?: {seq: number; target: "ribs" | "holes" | "supports" | "mesh" | "result"};
};
type Panel = "几何输入" | "分析设置" | "材料" | "边界条件" | "网格" | "预检查与运行" |
  "输入快照" | "作业状态" | "振型结果";
type Key = typeof reviewKeys[number];
// 设计预览只有外表面。m3_result 的运行、复核包和逐阶信息只用于对应的只读记录。
type Surface = SurfaceModel & {step_sha256?: string} & Partial<Pick<Model, "revision" | "hashes" | "run" | "ticket" |
  "job" | "mesh" | "simulated" | "warnings" | "vtu_sha256">>;
type Input = Precheck & {step_sha256?: string; mesh_sha256?: string; geometry_sha256?: string; request?: string; checklist?: string[]};
const positions = Array.from({length: 8}, (_, i) => "H0" + (i + 1));
const modes = [1, 2, 3, 4, 5, 6];
const phaseNames: Record<Phase, string> = {
  base: "基线配置", editing: "CAD 重建中", draft: "草稿未发布", published: "已发布 · 未采用",
  adopted: "待复查选区", preparing: "预检中", prepared: "待人工复核", confirmed: "已签署 · 未提交",
  running: "作业进行中", completed: "复算完成", failed: "作业失败",
};
const request = "第 1–6 阶 · DAT 频率 (Hz) · FRD 振型 U";
const mass = (kg: number) => (kg * 1000).toFixed(4) + " g";
const short = (s: string) => s.slice(0, 12);
function step(phase: Phase): Panel {
  switch (phase) {
    case "adopted": return "边界条件";
    case "preparing": case "prepared": case "confirmed": return "预检查与运行";
    case "running": case "failed": return "作业状态";
    case "completed": return "振型结果";
    default: return "几何输入";
  }
}

function checkSurface(model: Surface | null, state: IterationState) {
  if (!model) return "";
  const {adopted, base, release, result, phase} = state;
  const review: Input | null = state.review;
  const revision = adopted ? "R05" : "R04";
  const run = adopted ? (phase === "completed" ? result?.run_id : null) : base.run_id;
  const hashes = model.hashes;
  if ((model.revision && model.revision !== revision) || (model.run && model.run !== run) ||
      (model.step_sha256 && model.step_sha256 !== (adopted ? release : base)?.step_sha256) ||
      (hashes?.[revision + ".step"] && hashes[revision + ".step"] !== (adopted ? release : base)?.step_sha256) ||
      (adopted && review && hashes && (hashes["review.json"] !== review.sha256 ||
        hashes["R05.inp"] !== review.inp_sha256 || (review.mesh_sha256 && hashes["mesh.json"] !== review.mesh_sha256) ||
        (review.geometry_sha256 && hashes["geometry.json"] !== review.geometry_sha256)))) {
    return "视口资料与当前修订、运行或复核包不符，已停止显示。";
  }
  if (!model.points?.length || !model.triangles?.length || !model.supports ||
      model.points.some(p => p.length !== 4 || !p.every(Number.isFinite)) ||
      model.triangles.some(tri => tri.length !== 3 || tri.some(i => !Number.isInteger(i) || !model.points[i])) ||
      Object.values(model.supports).some(ids => ids.some(i => !Number.isInteger(i) || !model.points[i]))) {
    return "外表面或支承节点索引无效，请核对本次网格。";
  }
  return "";
}

function supportInfo(surface: Surface | null) {
  const holes = surface?.mesh?.holes;
  const nodes = new Set<number>();
  const faces = positions.flatMap(id => holes?.[id]?.cad_faces ?? []);
  const missing = positions.filter(id => {
    const indices = surface?.supports[id] ?? [];
    // supports 存的是外表面行号，第一列才是求解器节点号。
    const labels = surface ? indices.map(i => surface.points[i][0]) : [];
    const overlap = labels.some(n => nodes.has(n));
    labels.forEach(n => nodes.add(n));
    const h = holes?.[id];
    return !labels.length || overlap || new Set(labels).size !== labels.length || (holes && (
      !h?.cad_faces?.length || !Number.isInteger(h.side_count) || h.side_count <= 0 || h.node_count !== labels.length ||
      h.cad_faces.some(n => !Number.isInteger(n) || n <= 0 || faces.indexOf(n) !== faces.lastIndexOf(n))));
  });
  return {missing, total: nodes.size, coverage: (8 - missing.length) + "/8"};
}

function Geometry({state, open}: {state: IterationState; open: (p: Panel) => void}) {
  const {base, release, adopted} = state;
  const {head,four}=proposalFacts(state);
  const design = adopted ? release : base;
  return <>
    <Facts items={[["分析对象", "前端盖 · 单实体"], ["当前算例", adopted ? "R05 · 5 mm" : "R04 · 4 mm"],
      ["提案设计", release ? "R05 · 已发布" : "R04"], ["设计质量", design && mass(design.design_mass_kg)]]}/>
    {release ? <>
      <h3>换版影响</h3>
      <div className="rcx-change"><span>R04　4 mm</span><ArrowRight/><strong>R05　{release.rib_mm} mm</strong></div>
      <Facts items={[["设计质量", mass(base.design_mass_kg) + " → " + mass(release.design_mass_kg)],
        ["八孔安装模态", adopted ? phaseNames[state.phase] : "待采用 · 需复算"],
        ["版本关系", head]]}/>
      {four && <p className="rcx-note">{four}</p>}
      <p className="rcx-note">{adopted ? "八孔工况已采用 R05。原网格、复核和运行记录仍归 R04。" :
        "仅更新提案中的八孔安装模态。采用后需复查八孔并重新划网，R04 结果留在原运行。"}</p>
    </> : <p className="rcx-note">在 CAD 中将加强筋从 4 mm 改为 5 mm 并发布到提案。保存草稿不会更新算例。</p>}
    {adopted ? <details><summary>R04 基线频率 · 只读</summary>
      <p>{base.run_id}</p>
      <Facts items={base.frequencies_hz.map((value, i) => ["第 " + (i + 1) + " 阶", hz(value) + " Hz"])}/>
    </details> : <button className="mc-outline" onClick={() => open("振型结果")}><History/>查看 R04 结果</button>}
    {design && <details><summary>当前几何 · SHA-256</summary>
      原生件<code>{design.native_sha256}</code>STEP<code>{design.step_sha256}</code>
    </details>}
  </>;
}

function Boundary({surface, support, review, hole, pick, checked, change, disabled}: {
  surface: Surface | null; support: ReturnType<typeof supportInfo>; review: Precheck | null;
  hole: string; pick: (id: string) => void;
  checked: string[] | null; change: (ids: string[]) => void; disabled: boolean;
}) {
  const binding = surface?.mesh?.holes[hole];
  const rows = binding && surface?.supports[hole];
  const known = !!surface;
  return <>
    <Facts items={[["支承范围", "H01–H08 · 整孔壁"], ["固定自由度", "平移 1、2、3"],
      [surface?.mesh ? "网格孔位" : "几何孔位", known ? support.coverage : "待核对"],
      ["约束节点", review ? count(review.fixed_nodes) : surface?.mesh ? count(support.total) : "待核对"]]}/>
    <p>{checked ? "点孔号定位孔壁，逐孔勾选已复查的位置。" : "点选孔号定位安装面，支承分配保持不变。"}</p>
    <div className="mc-holes" role="group" aria-label="八孔选区">{positions.map(id =>
      <div className="rcx-hole" key={id} data-missing={known && support.missing.includes(id)}>
        {checked && <input type="checkbox" aria-label={"已复查 " + id} checked={checked.includes(id)}
          disabled={disabled || !known || support.missing.includes(id)}
          onChange={e => {
            change(e.target.checked ? [...checked, id] : checked.filter(n => n !== id));
            pick(id);
          }}/>}
        <button aria-pressed={hole === id} onClick={() => pick(hole === id ? "" : id)}>{id}</button>
      </div>)}</div>
    {checked && <p aria-live="polite">已复查 {checked.length}/8
      {checked.length < 8 && " · 待查 " + positions.filter(id => !checked.includes(id)).join("、")}</p>}
    {known && !!support.missing.length && <p role="alert" className="rcx-alert">
      {support.coverage} · {support.missing.join("、")} 缺失或映射不一致，请复查安装面。
    </p>}
    {hole && surface?.mesh && <>
      <h3>{hole} · 映射</h3>
      <Facts items={[["CAD 面", binding?.cad_faces.join("、") || "待核对"],
        ["单元侧", binding?.side_count ?? "待核对"], ["节点数", rows?.length ?? "待核对"]]}/>
      {surface && !!rows?.length && <details><summary>查看 {hole} 节点号</summary>
        <code>{rows.map(i => surface.points[i][0]).join(" · ")}</code></details>}
    </>}
    <p className="rcx-note">{review?.constraints ?? (surface?.mesh ? "只读基线 · 点选孔号核对本次支承集。" :
      "先核对安装位置。预检生成实际网格后，再核对单元侧与含中间节点的支承集。")}</p>
    {!surface?.mesh && <small>STEP 显示面仅用于定位，未附逐孔求解节点。</small>}
  </>;
}

function Mesh({review}: {review: Input}) {
  return <Facts items={[
    ["二次四面体", "C3D10"], ["节点 / 单元", count(review.nodes) + " / " + count(review.elements)],
    ["固定节点", count(review.fixed_nodes)], ["其中中间节点", count(review.midpoints)],
    ["最小 SICN", review.min_sicn], ["最小雅可比行列式", review.min_det_jac],
    ["网格体积偏差", review.mesh_volume_delta_percent.toFixed(5) + "%"],
  ]}/>;
}

function Fingerprints({review}: {review: Input}) {
  return <details><summary>冻结文件 · SHA-256</summary>
    {review.geometry_sha256 && <>geometry.json<code>{review.geometry_sha256}</code></>}
    {review.step_sha256 && <>R05.step<code>{review.step_sha256}</code></>}
    {review.mesh_sha256 && <>mesh.json<code>{review.mesh_sha256}</code></>}
    R05.inp<code>{review.inp_sha256}</code>复核包<code>{review.sha256}</code>
  </details>;
}

function reviewItems(r: Input): Record<Key, [string, string]> {
  const m = r.material;
  return {
    units: ["单位制", r.units],
    materials: ["材料", "单实体 · 示例铝 · E " + count(m.E_MPa) + " MPa · ν " + m.nu + " · " + m.rho_kg_m3 + " kg/m³"],
    loads: ["载荷与作用区域", r.loads],
    constraints: ["约束", r.constraints + " · " + count(r.fixed_nodes) + " 节点，含 " + count(r.midpoints) + " 中间节点"],
    mesh_quality: ["网格质量", "C3D10 · " + count(r.nodes) + " 节点 · " + count(r.elements) + " 单元 · 最小 SICN " +
      r.min_sicn.toPrecision(5) + " · 最小 det J " + r.min_det_jac.toPrecision(5)],
    conversion: ["转换核对", "密度 " + m.rho_t_mm3 + " t/mm³ · 网格体积偏差 " +
      r.mesh_volume_delta_percent.toFixed(5) + "% · INP " + short(r.inp_sha256)],
  };
}

function inputIssue(r: Input | null, state: IterationState, surface: Surface | null, support: ReturnType<typeof supportInfo>) {
  if (!state.adopted || state.release?.status !== "published" || state.release.rib_mm !== 5 ||
      !r || r.revision !== state.release.revision || !r.sha256 || !r.inp_sha256 ||
      (r.step_sha256 && r.step_sha256 !== state.release.step_sha256)) return "缺少与 R05 匹配的冻结输入。";
  const list = r.checklist;
  if (list && (list.length !== reviewKeys.length || reviewKeys.some(k => !list.includes(k)))) {
    return "复核清单与冻结输入不符。";
  }
  if (surface?.revision !== "R05" || !surface.mesh?.holes || surface.hashes?.["review.json"] !== r.sha256 ||
      surface.hashes["R05.step"] !== state.release.step_sha256) {
    return "请先读取与本次复核包匹配的实体网格和输入。";
  }
  if (support.missing.length || support.total !== r.fixed_nodes || Object.keys(surface.supports).length !== 8) {
    return "八孔映射或支承节点不完整，请复查边界条件。";
  }
  if (![r.nodes, r.elements, r.fixed_nodes, r.midpoints, r.min_sicn, r.min_det_jac,
    r.material?.E_MPa, r.material?.rho_kg_m3, r.material?.rho_t_mm3].every(n => Number.isFinite(n) && n > 0) ||
    r.midpoints >= r.fixed_nodes || r.fixed_nodes > r.nodes || !Number.isFinite(r.material?.nu) ||
    !Number.isFinite(r.mesh_volume_delta_percent) || !r.units || !r.loads || !r.constraints) {
    return "材料、约束或网格参数不完整，请检查预检记录。";
  }
  return "";
}

function RecordPanel({state, surface, review, status, runId}: {
  state: IterationState; surface: Surface | null; review: Input | null; status: string; runId?: string;
}) {
  return <>
    <Facts items={[["作业状态", status], ["输入版本", state.adopted ? "R05" : "R04"],
      ["复核人", state.trace?.simulated ? "自动化模拟复核" : state.reviewer || "未附"], ["任务", state.trace?.job_id || surface?.job || "未附"],
      ["队列票据", state.trace?.ticket_id || surface?.ticket || "未附"], ["运行号", runId || "未附"]]}/>
    {state.trace && <>
      <details><summary>提案与运行来源</summary>
        <p>{state.trace.proposal_id}　·　{state.trace.material_revision}</p>
        发布编号<code>{state.trace.release_id}</code>
        作业目录编号<code>{state.trace.attempt}</code>
        复核摘要<code>{state.trace.review_sha256}</code>
      </details>
      {state.trace.log_tail && <details><summary>CalculiX 日志摘要</summary>
        <code style={{whiteSpace:"pre-wrap"}}>{state.trace.log_tail}</code></details>}
      <details><summary>已核对文件 · {Object.keys(state.trace.hashes).length} 项</summary>
        {Object.entries(state.trace.hashes).map(([name,sha])=><div key={name}>{name}<code>{sha}</code></div>)}
      </details>
    </>}
    {state.phase === "running" && <p className="rcx-note">可以离开此页。返回提案后从作业状态继续查看，离开不会停止作业。</p>}
    {review && <Fingerprints review={review}/>}
    {surface?.vtu_sha256 && <details><summary>振型文件 · SHA-256</summary><code>{surface.vtu_sha256}</code></details>}
    {surface?.warnings?.length ? <p className="rcx-alert">求解警告　{JSON.stringify(surface.warnings)}</p> : null}
    <h3>提案记录</h3>
    {state.events.length ? <ol className="rcx-events">{[...state.events].reverse().map((e, i) =>
      <li key={i}><small>{e.time} · {e.action}</small><div>{e.message}</div></li>)}</ol> : <small>暂无记录</small>}
  </>;
}

function readFields(surface: Surface | null, run: IterationState["result"] | IterationState["base"] | null, review: Input | null) {
  if (!run || !surface || !surface.run || surface.run !== run.run_id || surface.revision !== run.revision ||
      (run.revision === "R05" && (!review || surface.hashes?.["review.json"] !== review.sha256))) return [];
  return modes.filter(n => {
    const fields = surface.fields.filter(f => f.mode === n);
    const f = fields[0] as Partial<Model["fields"][number]> | undefined;
    return Number.isFinite(run.frequencies_hz[n - 1]) && fields.length === 1 && f?.vectors?.length === surface.points.length &&
      f.vectors.every(v => v.length === 3 && v.every(Number.isFinite)) &&
      (f.dat_hz == null || Number(f.dat_hz) === run.frequencies_hz[n - 1]) &&
      (run.revision !== "R05" || f.covered_nodes == null || f.covered_nodes === run.nodes);
  });
}

export default function RecomputePage(props: RecomputeProps) {
  // 序号属于工作页。换版重建下方的复核表时，不能再次定位到旧请求。
  const lastFocus = useRef(-Infinity);
  const {version, phase, base, release, review, result} = props.state;
  // 与服务端的输入一起更换复核表、提交确认框及视口，旧勾选不会带入下一次操作。
  const key = ["id" in props.state && props.state.id, version, phase, base.run_id, release?.id,
    release?.step_sha256, review?.sha256, review?.inp_sha256, (review as Input | null)?.mesh_sha256,
    props.state.reviewer, result?.run_id].join("/");
  return <Analysis key={key} {...props} lastFocus={lastFocus}/>;
}

function Analysis({state, model, act, onCAD, onCompare, onHome, busy, error, focusRequest, lastFocus}:
  RecomputeProps & {lastFocus: RefObject<number>}) {
  const {base, adopted, phase, release, result, reviewer} = state;
  const {head,eight,four}=proposalFacts(state);
  const review: Input | null = adopted ? state.review : null;
  const current = step(phase);
  const revision = adopted ? "R05" : "R04";
  const design = adopted ? release : base;
  const published = release?.status === "published" && release.revision === "R05" && release.rib_mm === 5;
  const run = !adopted ? base : phase === "completed" && published && review?.revision === "R05" &&
    review.sha256 && review.inp_sha256 && (!review.step_sha256 || review.step_sha256 === release.step_sha256) &&
    result?.revision === "R05" && result.run_id && result.run_id !== base.run_id &&
    result.nodes === review.nodes && result.elements === review.elements ? result : null;
  const mismatch = useMemo(() => checkSurface(model, state), [model, state]);
  const surface: Surface | null = mismatch ? null : model;
  const support = useMemo(() => supportInfo(surface), [surface]);
  const fields = useMemo(() => readFields(surface, run, review), [surface, run, review]);
  const issue = inputIssue(review, state, surface, support);
  const [panel, show] = useState<Panel | null>(current);
  const root = useRef<HTMLDivElement>(null);
  const [width, measure] = useState(0);
  const [treeChoice, expand] = useState<boolean>();
  useLayoutEffect(() => {
    const el = root.current!;
    const resize = () => { if (el.clientWidth) measure(el.clientWidth); };
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    resize();
    return () => observer.disconnect();
  }, []);
  const [analysis, unfold] = useState(true);
  const [mode, select] = useState(1);
  const [checked, change] = useState<string[]>([]);
  const supports = positions.filter(id => checked.includes(id) && !support.missing.includes(id));
  const [checks, tick] = useState<Key[]>([]);
  const [name, enter] = useState("");
  const [pending, wait] = useState<Parameters<IterationProps["act"]>[0]>();
  const [failure, fail] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const sending = useRef(false);
  const tools = useCamera();
  useEffect(() => { tools.mark(panel === "边界条件"); }, [panel, tools.mark]);
  const showing = panel === "振型结果";
  const panelOpen = panel && !showing;
  const floating = width <= 610;
  const tree = !(width <= 835 && panelOpen) && (treeChoice ?? !floating);
  const field = showing && fields.includes(mode);
  const open = (next: Panel | null) => {
    if (floating) expand(false);
    tools.mark(next === "边界条件");
    tools.mesh(next === "网格" && !!surface?.mesh);
    if (next !== "边界条件") tools.view.onHole("");
    if (next !== "振型结果") tools.play(false);
    show(next);
  };
  const locate = useEffectEvent(open);
  useEffect(() => {
    if (!focusRequest || !Number.isFinite(focusRequest.seq) || focusRequest.seq <= lastFocus.current) return;
    lastFocus.current = focusRequest.seq;
    switch (focusRequest.target) {
      case "supports": locate("边界条件"); break;
      case "mesh": locate("网格"); break;
      case "result": locate("振型结果"); break;
    }
  }, [focusRequest, lastFocus]);
  const pick = (id: string) => {
    open("边界条件");
    tools.view.onHole(id);
  };
  const disabled = busy || !!pending;
  const all = reviewKeys.every(k => checks.includes(k)) && !!name.trim();
  const canRun = !disabled && phase === "confirmed" && !!reviewer?.trim() && !issue && !error;
  const send: IterationProps["act"] = async (action, payload) => {
    if (disabled || sending.current) return;
    sending.current = true;
    wait(action);
    fail("");
    try { await act(action, payload); }
    catch (e) { fail(e instanceof Error ? e.message : "操作未完成，请查阅作业状态。"); }
    finally { sending.current = false; wait(undefined); }
  };
  const message = failure || error || state.error || mismatch ||
    (phase === "completed" && !run ? "本次运行与 R05 冻结输入不匹配，结果待核验。" : "");
  const submitting = pending === "run";
  const status = submitting ? "正在提交并等待回读" : pending === "prepare" ? "正在划网并预检" :
    pending === "confirm" ? "正在核验复核回执" : phase === "completed" && (!run || fields.length < 6) ?
      "振型待核验" : phaseNames[phase];
  const material = review?.material;
  const info = review && material && review.inp_sha256 ? reviewItems(review) : null;
  const simulation = surface?.simulated || reviewer?.startsWith("PYTEST-SIMULATION-ONLY");
  const job = phase === "running" || phase === "preparing" || submitting || pending === "prepare";
  const focusLabel = current === "振型结果" ? "查看振型" : current === "边界条件" ? "复查选区" :
    current === "几何输入" ? "几何输入" : current === "作业状态" ? "作业状态" :
    phase === "confirmed" ? "查看已签输入" : phase === "prepared" ? "人工复核" : "预检查";
  const focus = <button className="mc-primary" onClick={() => open(current)}>
    {job ? <LoaderCircle className="rcx-spin"/> : <CheckCheck/>}{focusLabel}</button>;
  const snapshot = <button className="mc-outline" onClick={() => open("输入快照")}><FileText/>输入快照</button>;

  function content(): ReactNode {
    switch (panel) {
      case "几何输入": return <Geometry state={state} open={open}/>;
      case "分析设置": return <>
        <Facts items={[["分析对象", "前端盖 · " + revision], ["分析类型", "八孔约束模态"],
          ["数值设置", "CalculiX · *FREQUENCY"], ["单元技术", "C3D10 · 二阶"],
          ["仿真控制", "最低 6 阶"], ["结果控制", "频率表与振型 U"]]}/>
        <p className="rcx-note">本次复算只更新八孔工况。{four && four+"。"}</p>
      </>;
      case "材料": return <>
        <Facts items={[["设计材料", "示例铝"], ["作用区域", "前端盖 · 整体"],
          ["设计质量", design && mass(design.design_mass_kg)]]}/>
        {material ? <Facts items={[["弹性模量", count(material.E_MPa) + " MPa"], ["泊松比", material.nu],
          ["密度", material.rho_kg_m3 + " kg/m³"], ["输入密度", material.rho_t_mm3 + " t/mm³"]]}/> :
          <p>{adopted ? "预检后核对本次计算物性与密度换算。" : "当前查阅 R04 设计，计算物性记录未附。"}</p>}
      </>;
      case "边界条件": return <Boundary {...{surface, support, review, pick, change, disabled}}
        checked={phase === "adopted" ? supports : null} hole={tools.view.hole}/>;
      case "网格": return <>
        {review ? <>
          {surface?.mesh?.gmsh && <Facts items={[["生成器", "Gmsh " + surface.mesh.gmsh]]}/>}
          <Mesh review={review}/>
        </> : surface?.mesh ?
          <Facts items={[["生成器", "Gmsh " + surface.mesh.gmsh], ["最小 SICN", surface.mesh.quality.minSICN],
            ["最小雅可比行列式", surface.mesh.quality.minDetJac]]}/> :
          <p>当前没有可查的实体网格。预检会调用 Gmsh 生成 C3D10 实体网格。</p>}
        <p className="rcx-note">{surface?.mesh ? "视口为当前网格外表面。打开边界条件可定位支承节点。" :
          "视口仅为 STEP 几何显示面，网格线只显示三角剖分。"}</p>
      </>;
      case "输入快照": return <>
        <Facts items={[["算例", revision + " · 八孔安装模态"], ["运行号", run?.run_id ?? "未附"],
          ["复核人", reviewer || "未附"]]}/>
        {review && info ? <>
          <Facts items={[["结果请求", review.request || request], ...reviewKeys.map(k => info[k])]}/>
          <Mesh review={review}/><Fingerprints review={review}/>
        </> : <p>{adopted ? "尚无可核对的冻结输入。" : "未附完整基线快照，请查阅 R04 原运行。"}</p>}
      </>;
      case "作业状态": return <RecordPanel {...{state, review, surface, status}} runId={run?.run_id}/>;
      case "预检查与运行": return <>
        <div className="rcx-row"><strong>{revision} · 八孔固定</strong><span className="mc-space"/><small>{status}</small></div>
        {review && info ? <>
          <p>{review.request || request}</p>
          {issue && <p className="rcx-alert" role="alert">{issue}</p>}
          {phase === "prepared" ? <>
            <div className="rcx-row"><strong>逐项人工复核</strong><div className="mc-space"/>{checks.length}/6</div>
            <div className="rcx-checks" role="group" aria-label="逐项人工复核">
              {reviewKeys.map(k => <label key={k}>
                <input type="checkbox" checked={checks.includes(k)} disabled={disabled || !!issue}
                  aria-label={info[k][0]} onChange={e => tick(e.target.checked ? [...checks, k] : checks.filter(i => i !== k))}/>
                <span><strong>{info[k][0]}</strong><small>{info[k][1]}</small></span>
              </label>)}
            </div>
            <label className="rcx-name">复核人<input value={name} maxLength={80} placeholder="输入复核人姓名" autoComplete="off"
              disabled={disabled} onChange={e => enter(e.target.value)}/></label>
            <p className="rcx-note">签署仅适用于这份冻结输入。签署后需单独确认提交。</p>
          </> : <>
            <Facts items={[["复核人", reviewer || "未附"], ["复核摘要", short(review.sha256)],
              ["INP 摘要", short(review.inp_sha256)]]}/>
            {phase === "confirmed" && <p className="rcx-note">{submitting ?
              "正在等待本机回执。可离开此页，返回后查看作业状态。" :
              "尚未入队。提交前请再次核对目标修订和复核摘要。"}</p>}
          </>}
          <Fingerprints review={review}/>
        </> : phase === "preparing" ? <p>正在划网、核对支承节点并冻结输入。可离开后返回查看。</p> :
          <p>{adopted ? "请先核对八孔位置，再生成网格并预检。此步会冻结输入，不会签署或启动求解。" : "请先发布 R05，再由本项明确采用。"}</p>}
      </>;
    }
  }

  function actions() {
    if (current !== panel) return <button className="mc-primary" onClick={() => open(current)}>
      返回{focusLabel}<ArrowRight/></button>;
    switch (phase) {
      case "published": return <button className="mc-primary" disabled={disabled || !published || adopted}
        onClick={() => void send("adopt")}>仅八孔采用 R05<ArrowRight/></button>;
      case "adopted": return <button className="mc-primary"
        disabled={disabled || !adopted || !published || !surface || supports.length !== positions.length}
        onClick={() => void send("prepare", {supports})}><Grid3x3/>生成网格并预检</button>;
      case "prepared": return <>{snapshot}<button className="mc-primary" disabled={disabled || !all || !!issue || !!error}
        onClick={() => void send("confirm", {reviewer: name.trim(), checklist: reviewKeys.filter(k => checks.includes(k))})}>
        <FileCheck2/>签署复核</button></>;
      case "confirmed": return <>{snapshot}<button className="mc-primary" disabled={!canRun}
        onClick={() => dialog.current?.showModal()}><Play/>提交求解</button></>;
      case "failed": return adopted ? <button className="mc-outline" disabled={disabled}
        onClick={() => void send("retry")}><RotateCcw/>返回复查</button> :
        <button className="mc-outline" onClick={onCAD}>回到 CAD</button>;
      case "running": case "preparing": return <button className="mc-outline" onClick={onHome}>返回提案</button>;
      default: return <button className="mc-primary" onClick={onCAD}>前往 CAD<ArrowRight/></button>;
    }
  }

  function entry(target: Panel, Icon: LucideIcon, caption: string = target, note?: string) {
    return <button className={note !== undefined ? "mc-child" : undefined} aria-pressed={panel === target}
      onClick={() => open(target)}><Icon/>{caption}
      {note && <><span className="mc-space"/><small>{note}</small></>}</button>;
  }
  const modeText = (n: number) => {
    const f = run?.frequencies_hz[n - 1];
    return f != null && Number.isFinite(f) ? hz(f) : "缺值";
  };
  const label = adopted ? "R05 · 5 mm" : "R04 · 4 mm";
  const evidenceLabel = !adopted ? "R04 基线" : state.validation || fields.length === 6 ? eight : "仅供核对";
  const viewKind = surface?.mesh ? "求解网格外表面" : "STEP 几何预览";
  const holes = surface ? support.coverage : "待核对";
  return <div className="mc-shell rcx-root" ref={root} data-view="CAE-iteration" data-phase={phase}>
    <div className="mc-analysis">
      <div className="mc-line">
        <button className="mc-back" onClick={onHome}><ArrowLeft/>返回提案</button>
        <span className="mc-rule"/><Activity/><strong>前端盖安装模态</strong>
        <span className="mc-chip">{label}</span>
        <span className={phase === "completed" && fields.length === 6 ? "mc-chip" : "mc-warn"} role="status">{status}</span>
        {simulation && <span className="mc-warn">模拟复核</span>}
        <div className="mc-space"/><small>CalculiX</small>
        <button className="mc-outline" onClick={onCAD}><Box/>打开 CAD</button>
        <button className="mc-outline" onClick={onCompare}><GitCompare/>版本对比</button>
      </div>
      <div className="mc-line mc-bar">
        <button onClick={() => { if (panelOpen && width <= 835) open(null); expand(!tree); }} aria-pressed={tree}><ListTree/>系统树</button>
        {entry("分析设置", SlidersHorizontal, "设置")}{entry("几何输入", Box, "对象")}
        <span className="mc-rule"/>{entry("材料", Layers)}{entry("边界条件", Pin, "边界")}{entry("网格", Grid3x3)}
        <span className="mc-space"/>{entry("作业状态", History, "记录")}{focus}
      </div>
      {message && <div className="rcx-error" role="alert"><CircleAlert/>{message}</div>}
      <div className="mc-layout">
        {tree && <div className="rcx-nav">
          <div className="mc-tree mc-surface">
            <button onClick={() => open("几何输入")} aria-pressed={panel === "几何输入"}>
              <Box/><strong>几何模型</strong><small>{revision}</small></button>
            {entry("几何输入", Box, "前端盖", "1 体")}
            <button className="mc-group" onClick={() => unfold(!analysis)} aria-expanded={analysis}>
              <Activity/><strong>仿真分析</strong><span className="mc-space"/>{analysis ? <ChevronDown/> : <ChevronRight/>}
            </button>
            {analysis && <>
              {entry("分析设置", Activity, "八孔安装模态")}
              {entry("材料", Layers, "材料", "示例铝")}
              {entry("边界条件", Pin, "固定支承", phase === "adopted" ? "复查 " + supports.length + "/8" : holes)}
              {entry("分析设置", SlidersHorizontal, "数值设置", "CalculiX")}
              {entry("分析设置", Play, "仿真控制", "6 阶")}
              {entry("分析设置", FileText, "结果控制", "Hz · U")}
              {entry("网格", Grid3x3, "网格", review || surface?.mesh ? "C3D10" : adopted ? "待生成" : "记录未附")}
            </>}
            <button className="mc-group" onClick={() => open("作业状态")}><Play/><strong>仿真运行</strong></button>
            {entry("预检查与运行", FileCheck2, "预检查与运行", phase === "prepared" ? checks.length + "/6" : "")}
            {entry("输入快照", FileText, "输入快照", review ? "只读" : "")}
            {entry("振型结果", Activity, "振型结果", run ? !adopted && !fields.length ? "基线频率" : fields.length + "/6" : "未回读")}
          </div>
          <button className="mc-surface rcx-job" onClick={() => open("作业状态")} aria-pressed={panel === "作业状态"}>
            {job ? <LoaderCircle className="rcx-spin"/> : <History/>}作业状态<span className="mc-space"/>
            <small>{status}</small><ChevronRight/></button>
        </div>}
        {panelOpen && <div key={panel} className="mc-info mc-surface rcx-panel">
          <div className="mc-panel-head"><strong>{panel}</strong><span className="mc-space"/>
            <button aria-label="关闭设置" title="关闭设置" className="mc-outline" onClick={() => open(null)}><X/></button>
          </div>
          <div className="mc-inner">{content()}</div>
          <div className="rcx-actions">{actions()}</div>
        </div>}
        <div className="mc-main">
          <div className="mc-scene">
            {surface && (!showing || field) ? <>
              <ModalViewport model={surface} mode={field ? mode : 0} {...tools.view} onHole={pick}/>
              {tools.controls(field)}{tools.zoomer}
            </> : <div className="mc-status" role="status">
              {busy || (!model && !message) ? "正在读取本次资料…" : mismatch ? "请核对模型来源" : showing && !adopted && !fields.length ?
                "仅附 R04 频率表。振型请从 R04 基线原运行查阅。" : showing ?
                run ? "第 " + mode + " 阶振型缺失或与本次输入不符" : revision + " 暂无本次可用结果" :
                "当前模型未读取，请核对设计资料。"}
              {showing && !run && <button className="mc-outline" onClick={() => open(current === "振型结果" ? "作业状态" : current)}>
                {current === "振型结果" ? "查看作业状态" : focusLabel}</button>}
            </div>}
            <div className="mc-overlay">
              {showing && run ? <>
                <span title={run.run_id}>{run.run_id} · {evidenceLabel}</span>
                <strong>第 {mode} 阶　{modeText(mode)} Hz</strong>
                {field && <small>归一化相对位移</small>}
              </> : <><strong>前端盖 · {label}</strong>
                <small>{surface && viewKind}{panel === "边界条件" && " · " + holes}</small></>}
            </div>
          </div>
          {showing && run && <div className="mc-results mc-surface">
            <div className="mc-flex"><Activity/><strong>固有频率</strong><small>Hz</small>
              <span className="mc-chip">{evidenceLabel}</span>
              <div className="mc-space"/>{field && tools.playback}
              <button className="mc-outline" onClick={() => open("作业状态")}><History/>运行记录</button>
            </div>
            <div className="mc-freq">{modes.map(n => <button key={n} aria-pressed={n === mode}
              onClick={() => { if (!fields.includes(n)) tools.play(false); select(n); }}>
              <small>第 {n} 阶{!fields.includes(n) && (model || message) && " · 缺场"}</small><strong>{modeText(n)}</strong>
            </button>)}</div>
            <small>{run.run_id} · {revision}　振型与倍率仅供观察，不能用于读取实际位移。</small>
          </div>}
        </div>
      </div>
      <div className="mc-line mc-bottom">
        拖动旋转　滚轮缩放　点选孔号<span className="mc-space"/>
        {disabled && <LoaderCircle className="rcx-spin"/>}八孔固定　设计 {release ? "R05" : "R04"} · 算例 {revision} · {head}
      </div>
    </div>
    {phase === "confirmed" && review && <dialog className="rcx-dialog" ref={dialog} aria-label="确认提交求解">
      <h2>提交八孔安装模态求解</h2>
      <p>将向本机 CalculiX 提交已签署的 R05 输入。提交后可离开页面，返回作业状态查看进度。</p>
      <Facts items={[["提案几何", "R05 · 5 mm"], ["复核人", reviewer], ["计算范围", request]]}/>
      <p>复核包 SHA-256</p><code>{review.sha256}</code>
      <div className="rcx-actions">
        <button className="mc-outline" onClick={() => dialog.current?.close()}>取消</button>
        <button className="mc-primary" disabled={!canRun} onClick={() => {
          if (!canRun || !dialog.current?.open) return;
          dialog.current.close();
          void send("run");
        }}>确认提交求解</button>
      </div>
    </dialog>}
  </div>;
}
