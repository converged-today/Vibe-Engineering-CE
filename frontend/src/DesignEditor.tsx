import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Activity, ArrowLeft, Box, BoxSelect, Check, ChevronDown, ChevronRight,
  CircleDot, Columns3, Eye, EyeOff, FileCheck2, GitBranch, Grid3x3, Hand,
  History, Layers, Maximize, PanelLeft, PanelRight, Pencil, Redo2, RotateCcw,
  Save, ScanLine, Undo2, Upload, X,
} from "lucide-react";
import type { IterationProps, IterationState } from "./iteration";
import { proposalFacts } from "./IterationAgent";
import { Facts, useCamera } from "./ModalAnalysis";
import ModalViewport, { type SurfaceModel } from "./ModalViewport";
import "./modal.css";
import "./designEditor.css";

type Panel = "设计参数" | "操作历史" | "版本对比" | "变更影响" | "模型与摘要" | "安装孔";
type Decision = "publish" | "discard" | "leave";
type DesignEditorProps = IterationProps & {
  onDirtyChange?:(pending:boolean)=>void;
  focusRequest?: { seq: number; target: "ribs" | "holes" | "supports" | "mesh" | "result" };
};
const homeView = { yaw: -.42, pitch: .76, zoom: 1 };
const mass = (kg: number) => Number.isFinite(kg) ? (kg * 1000).toFixed(4) + " g" : "未附";
const volume = (mm3: number) => Number.isFinite(mm3) ? mm3.toFixed(4) + " mm³" : "未附";
const proposal = (state: IterationState) => "id" in state && typeof state.id === "string" ? state.id : "";

// 只裁剪显示面。保留原点行号，切边共用交点，不产生封口、支承或求解节点。
function section(model: SurfaceModel, axis: number, position: number): SurfaceModel {
  const points = model.points.slice();
  const triangles: number[][] = [];
  const edges = new Map<number, number>();
  for (const triangle of model.triangles) {
    const polygon: number[] = [];
    triangle.forEach((a, i) => {
      const b = triangle[(i + 1) % 3];
      const da = points[a][axis] - position, db = points[b][axis] - position;
      if (da <= 0) polygon.push(a);
      if (da * db >= 0) return;
      const key = Math.min(a, b) * model.points.length + Math.max(a, b);
      let cut = edges.get(key);
      if (cut == null) {
        const index = points.length;
        cut = index;
        const t = da / (da - db);
        points.push(points[a].map((v, k) => k === 0 ? -index : v + (points[b][k] - v) * t));
        edges.set(key, cut);
      }
      polygon.push(cut);
    });
    for (let i = 2; i < polygon.length; i++) triangles.push([polygon[0], polygon[i - 1], polygon[i]]);
  }
  return { points, triangles, fields: [], supports: {} };
}

function Geometry({ model, camera, focus, cut, pan, setPan, onHole, locate }: {
  model: SurfaceModel; camera: ReturnType<typeof useCamera>; focus: "solid" | "holes" | "ribs";
  cut: boolean; pan: boolean; setPan: (pan: boolean) => void; onHole: (id: string) => void; locate?: number;
}) {
  const [axis, setAxis] = useState(1);
  const [position, move] = useState(0);
  const [offset, shift] = useState({ x: 0, y: 0 });
  const drag = useRef<{ id: number; x: number; y: number } | null>(null);
  const wheel = useRef<{ x: number; y: number } | null>(null);
  const surface = useMemo(() => {
    if (cut) return section(model, axis, position);
    if (focus !== "ribs") return model;
    // 公开模板的盘面在 Z = 6 mm。只查看原表面中高于盘面的筋面。
    const triangles = model.triangles.filter(tri => tri.some(i => model.points[i][3] > 6.0001));
    return { points: model.points, triangles, supports: {}, fields: [] };
  }, [model, focus, cut, axis, position]);
  const { view } = camera;
  function reset() { shift({ x: 0, y: 0 }); }
  useEffect(() => {
    if (locate != null) reset();
  }, [locate]);
  return <>
    <div className="dcx-geometry" data-pan={pan} data-focus={focus} tabIndex={-1}
      onWheelCapture={e => {
        if (!(e.target instanceof HTMLCanvasElement)) return;
        const box = e.target.getBoundingClientRect();
        wheel.current = { x: e.clientX - box.left - box.width / 2, y: e.clientY - box.top - box.height / 2 };
      }}
      onPointerDownCapture={e => {
        if ((!pan && !e.ctrlKey) || !e.isPrimary || e.button || !(e.target instanceof HTMLCanvasElement)) return;
        e.preventDefault();
        e.stopPropagation();
        e.currentTarget.focus({ preventScroll: true });
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { id: e.pointerId, x: e.clientX - offset.x, y: e.clientY - offset.y };
      }}
      onPointerMove={e => {
        const d = drag.current;
        if (d?.id !== e.pointerId) return;
        shift({ x: e.clientX - d.x, y: e.clientY - d.y });
      }}
      onLostPointerCapture={() => { drag.current = null; }}>
      <div className="dcx-plane" style={{ transform: "translate(" + offset.x + "px," + offset.y + "px)" }}>
        <ModalViewport model={surface} mode={0} {...view} anchors={focus === "holes"} onHole={onHole}
          onCamera={next => {
            // 复用视口的缩放上下限，补偿光标与投影中心之间的距离。
            if (wheel.current && next.zoom !== view.camera.zoom) {
              const ratio = 1 - next.zoom / view.camera.zoom;
              shift({ x: offset.x + ratio * wheel.current.x, y: offset.y + ratio * wheel.current.y });
            }
            wheel.current = null;
            view.onCamera(next);
          }}/>
      </div>
    </div>
    <div className="mc-controls dcx-view-tools">
      <button title="恢复初始视角" aria-label="恢复初始视角" onClick={() => {
        reset(); view.onCamera(homeView);
      }}><RotateCcw/></button>
      <button title="俯视" aria-label="俯视" onClick={() => {
        reset(); view.onCamera({ yaw: 0, pitch: 0, zoom: 1 });
      }}><Layers/></button>
      <span className="mc-rule"/>
      <button title="平移" aria-label="平移" aria-pressed={pan} onClick={() => setPan(!pan)}><Hand/></button>
      <button title="适合窗口" aria-label="适合窗口" onClick={() => {
        reset(); view.onCamera({ ...view.camera, zoom: 1 });
      }}><Maximize/></button>
    </div>
    {cut && <div className="dcx-cut mc-surface">
      <select aria-label="剖切方向" value={axis} onChange={e => {
        const next = Number(e.target.value);
        setAxis(next);
        move(next === 3 ? 9 : 0);
      }}>
        <option value={1}>X</option><option value={2}>Y</option><option value={3}>Z</option>
      </select>
      <input aria-label="剖切位置" type="range" min={axis === 3 ? 0 : -59} max={axis === 3 ? 12 : 59}
        step={0.5} value={position} onChange={e => move(Number(e.target.value))}/>
      <span>{position} mm</span>
    </div>}
    {camera.zoomer}
  </>;
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(true);
  return <div className="dcx-group">
    <button aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? <ChevronDown/> : <ChevronRight/>}<strong>{title}</strong>
    </button>
    {open && children}
  </div>;
}

function Summary({ state }: { state: IterationState }) {
  const { base, draft, release } = state;
  const design = release ?? draft;
  const record = design ?? base;
  return <div className="dcx-record">
    <Facts items={[
      [release ? "发布编号" : draft ? "草稿编号" : "基线", design?.id ?? base.revision],
      ["加强筋厚度", (design?.rib_mm ?? 4) + " mm"],
      ["体积", volume(record.volume_mm3)], ["设计质量", mass(record.design_mass_kg)],
      ["设计材料", "示例铝"],
    ]}/>
    {design && <Facts items={[["材料版本", design.material_revision || "未附"]]}/>}
    <strong>文件摘要 · SHA-256</strong>
    <div>SolidCraft 原生件<code>{record.native_sha256 || "未附"}</code></div>
    <div>STEP 几何快照<code>{record.step_sha256 || "未附"}</code></div>
    {design && <div>来源 · 基线 R04<code>{design.base_sha256 || "未附"}</code></div>}
  </div>;
}

function Comparison({ state, pending }: { state: IterationState; pending: boolean }) {
  const { base, draft, release } = state;
  const next = release ?? draft;
  return <>
    <strong>提案基线 R04</strong>
    <Facts items={[["加强筋厚度", "4 mm"], ["设计质量", mass(base.design_mass_kg)],
      ["体积", volume(base.volume_mm3)]]}/>
    <div className="dcx-divider"/>
    <strong>{release ? "提案 R05" : draft ? "已保存草稿" : pending ? "拟改参数" : "当前提案"}</strong>
    {next ? <>
      <Facts items={[["加强筋厚度", next.rib_mm + " mm"], ["设计质量", mass(next.design_mass_kg)],
        ["体积", volume(next.volume_mm3)], ["质量变化",
          (next.design_mass_kg > base.design_mass_kg ? "+" : "") + mass(next.design_mass_kg - base.design_mass_kg)]]}/>
      {draft && !release && <p>草稿尚未发布，质量仅供核对。</p>}
    </> : <p>{pending ? "拟改为 5 mm。保存草稿并重建后可核对体积和质量。" : "当前仍为 4 mm，尚无设计变更。"}</p>}
  </>;
}

function DecisionDialog({ decision, state, cancel, apply, leave }: {
  decision: Decision; state: IterationState; cancel: () => void;
  apply: () => void; leave: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  const publishing = decision === "publish";
  const leaving = decision === "leave";
  return <dialog ref={dialog} className="dcx-dialog" aria-labelledby="dcx-question" onCancel={cancel}>
    <h2 id="dcx-question">{publishing ? "发布 R05 到" + (proposal(state) ? "提案 " + proposal(state) : "当前提案") + "？" :
      leaving ? "保存本次参数修改？" : "放弃已保存的草稿？"}</h2>
    {publishing ? <>
      <p>前端盖加强筋从 4 mm 改为 5 mm。发布仅更新提案，安装模态仍需到 CAE 单独采用新版。</p>
      <Summary state={state}/>
    </> : <p>{leaving ? "5 mm 尚未重建。可保存为提案草稿后返回，或放弃本次修改。" :
      "将移除草稿 " + state.draft?.id + "，提案返回 4 mm。主线和历史记录保持不变。"}</p>}
    <div className="dcx-dialog-actions">
      <button className="mc-outline" onClick={cancel}>取消</button>
      {leaving && <button onClick={leave}>放弃修改并返回</button>}
      <button className={decision === "discard" ? "dcx-danger" : "mc-primary"} onClick={apply}>
        {publishing ? "确认发布 R05" : leaving ? "保存草稿并返回" : "确认放弃草稿"}
      </button>
    </div>
  </dialog>;
}

export default function DesignEditor(props: DesignEditorProps) {
  const { state } = props;
  return <Editor key={proposal(state) || state.base.native_sha256} {...props}/>;
}

function Editor({ state, act, onHome, onCAE, onCompare, model, busy, error, focusRequest, onDirtyChange }: DesignEditorProps) {
  const { base, draft, release, adopted, phase, version } = state;
  const { valid, head, eight, four } = proposalFacts(state);
  const budget = valid?.decision.mass;
  const design = release ?? draft;
  const shell = useRef<HTMLDivElement>(null);
  const [compact, setCompact] = useState(false);
  const [tree, showTree] = useState(true);
  const [scene, showScene] = useState(true);
  const [panel, show] = useState<Panel | null>("设计参数");
  const [trial, setTrial] = useState<"none" | "proposed" | "undone">("none");
  const [question, ask] = useState<{ decision: Decision; version: number; id?: string }>();
  const [writing, setWriting] = useState<"edit" | "discard" | "publish" | "retry">();
  const [failure, setFailure] = useState("");
  const [returnOnSave, setReturnOnSave] = useState(false);
  const lock = useRef(false);
  const camera = useCamera();
  const previousDesign = useRef(design?.id);
  const lastRequest = useRef(-Infinity);
  const [locate, setLocate] = useState<number>();
  const [focus, setFocus] = useState<"solid" | "ribs" | "holes">("solid");
  const [hidden, hide] = useState(false);
  const [pan, setPan] = useState(false);
  const [cut, setCut] = useState(false);
  const rebuilding = phase === "editing" || writing === "edit";
  const blocked = busy || !!writing || rebuilding;
  const failed = phase === "failed" && !release;
  const editable = !design && (phase === "base" || phase === "editing");
  const pending = editable && trial === "proposed";
  const rib = design?.rib_mm ?? 4;
  const label = release ? release.revision : draft ? "提案草稿" : base.revision;
  const caeRev = adopted ? release?.revision ?? "待核对" : base.revision;
  // CAD 接口在 SurfaceModel 之外附带修订和 STEP 摘要。不得将同名的历史 R05 当成当前草稿。
  const mismatch = !!model && (!("revision" in model) || model.revision !== (design ?? base).revision ||
    !("step_sha256" in model) || model.step_sha256 !== (design ?? base).step_sha256);
  const ready = !mismatch && !!model?.triangles.length && !!model.points.length;
  const holes = ready ? Object.keys(model.supports).filter(k => model.supports[k].length) : [];
  const issue = failure || error || (mismatch ? "显示面的修订或 STEP 摘要缺失或不符，已停止显示。" : null) ||
    (failed ? state.error : null);
  const availableDraft = !!draft && !release && phase === "draft";
  const complete = availableDraft && draft.status === "draft" && draft.revision === "R05" &&
    draft.rib_mm === 5 && !!draft.id && draft.base_sha256 === base.native_sha256 && !!draft.native_sha256 && !!draft.step_sha256 &&
    !!draft.material_revision && Number.isFinite(draft.volume_mm3) && draft.volume_mm3 > 0 &&
    Number.isFinite(draft.design_mass_kg) && draft.design_mass_kg > 0;

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) setCompact(entry.contentRect.width < 820);
    });
    observer.observe(shell.current!);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    showTree(!compact);
    showScene(!compact);
  }, [compact]);
  useEffect(() => {
    if (previousDesign.current === design?.id) return;
    previousDesign.current = design?.id;
    if (design) setTrial("none");
    setFocus("solid");
    camera.view.onHole("");
    hide(false);
    setCut(false);
  }, [design?.id]);
  useEffect(() => {
    // 只消费新定位指令。刷新模型、切回标签、手工切换场景均不重放。
    if (!focusRequest || focusRequest.seq <= lastRequest.current) return;
    const { seq, target } = focusRequest;
    lastRequest.current = seq;
    if (target !== "ribs" && target !== "holes") return;
    select(target);
    show(target === "ribs" ? "设计参数" : "安装孔");
    if (compact) showTree(false);
    showScene(!compact);
    setPan(false);
    camera.view.onHole("");
    camera.view.onCamera(homeView);
    setLocate(seq);
  }, [focusRequest, compact]);
  useEffect(() => {
    ask(undefined);
  }, [version, draft?.id]);
  useEffect(() => {
    if (!returnOnSave || blocked || (!issue && !failed && !availableDraft)) return;
    setReturnOnSave(false);
    if (availableDraft && !issue) onHome();
  }, [returnOnSave, blocked, failed, availableDraft, issue, onHome]);
  useEffect(() => {
    onDirtyChange?.(pending);
    return ()=>onDirtyChange?.(false);
  },[pending,onDirtyChange]);
  useEffect(() => {
    if (!pending) return;
    const protect = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = true; };
    window.addEventListener("beforeunload", protect);
    return () => window.removeEventListener("beforeunload", protect);
  }, [pending]);

  function choose(next: Panel | null) {
    if (compact) showTree(false);
    show(next);
    if (next === "安装孔") select("holes");
  }
  function select(next: typeof focus) {
    setFocus(next);
    hide(false);
    setCut(false);
    if (next !== "holes") camera.view.onHole("");
  }
  function request(decision: Decision) {
    ask({ decision, version, id: draft?.id });
  }
  function leave() {
    setTrial("none");
    setReturnOnSave(false);
    ask(undefined);
    onHome();
  }
  async function write(action: NonNullable<typeof writing>, thenHome = false) {
    if (blocked || lock.current || (action === "retry" ? !failed : action === "edit" ? !pending : !availableDraft) ||
        (action === "publish" && (!complete || !ready))) return;
    lock.current = true;
    ask(undefined);
    setFailure("");
    setWriting(action);
    setReturnOnSave(thenHome);
    show("设计参数");
    try {
      if (action === "edit") await act("edit", { rib_mm: 5 });
      else await act(action);
    } catch (reason) {
      setFailure(reason instanceof Error ? reason.message : "设计操作失败，请核对当前版本。");
      setReturnOnSave(false);
    } finally {
      lock.current = false;
      setWriting(undefined);
    }
  }

  const message = failed ? "改型未完成" : rebuilding ? "SolidCraft 正在重建 5 mm 草稿…" :
    writing === "publish" ? "正在发布 R05…" : writing === "discard" ? "正在放弃草稿…" :
    release ? "提案 R05 已发布" : draft ? "提案草稿已保存" : pending ? "5 mm 未保存" : "本地提案";
  const hint = failed ? "请先恢复编辑，再重新保存 5 mm 草稿。" :
    rebuilding ? "重建完成后可检查模型与文件摘要。" :
    release ? adopted ? "八孔安装模态已采用 R05。请在 CAE 中核对分析状态。" :
      "安装模态仍用 R04。进入 CAE 后，单独确认采用 R05。" :
    draft ? !complete ? "草稿资料不完整，请核对模型与摘要。" :
      "草稿仅保存在当前提案。核对模型和摘要后可发布 R05。" :
    pending ? "拟改为 5 mm。保存草稿后重建，当前模型与质量仍为 R04。" :
      "选择 5 mm 试改加强筋。保存草稿不会更改主线。";
  const toggle = (name: Panel) => choose(panel === name ? null : name);
  const row = (name: Panel, icon: ReactNode, text: string, value?: string | number) =>
    <button className="dcx-row" onClick={() => choose(name)} aria-pressed={panel === name}>
      {icon}{text}<span className="mc-space"/><small>{value}</small>
    </button>;
  const canUndo = editable && pending && !blocked;
  const canRedo = editable && trial === "undone" && !blocked;
  const change = (five: boolean) => {
    setReturnOnSave(false);
    setTrial(five ? "proposed" : "undone");
    show("设计参数");
  };
  const scoping = (name: typeof focus, title: string, icon: ReactNode) =>
    <button className="dcx-row" aria-pressed={!hidden && name === focus && !cut} onClick={() => {
      select(name);
      if (name === "holes") show("安装孔");
      else if (name === "ribs" || panel === "安装孔") show("设计参数");
    }}>{icon}{title}</button>;

  return <div ref={shell} className="mc-shell dcx-shell" data-view="CAD-iteration">
    <div className="mc-analysis dcx-page" onKeyDown={e => {
      if (e.key === "Escape") setPan(false);
      if (!e.ctrlKey || question || e.target instanceof HTMLInputElement) return;
      if (e.key.toLowerCase() === "z" && !e.shiftKey && canUndo) { e.preventDefault(); change(false); }
      if ((e.key.toLowerCase() === "y" || (e.shiftKey && e.key.toLowerCase() === "z")) && canRedo) {
        e.preventDefault(); change(true);
      }
    }}>
      <div className="mc-line dcx-bar">
        <button className="mc-back" disabled={!!writing || rebuilding} aria-label="返回关系图"
          onClick={() => pending ? request("leave") : onHome()}>
          <ArrowLeft/><span>返回关系图</span>
        </button>
        <span className="mc-rule"/><Box/><strong>前端盖</strong><span className="mc-chip">{head}</span>
        {proposal(state) && <span className="dcx-proposal"><GitBranch/>{proposal(state)}</span>}
        <span className="mc-space"/>
        <span className="dcx-state" role="status">{message}</span>
        {failed && <button className="mc-primary" disabled={blocked} onClick={() => void write("retry")}>
          <RotateCcw/>恢复编辑</button>}
        {editable && <button className="mc-primary" disabled={blocked || !pending}
          title="选择 5 mm 后由 SolidCraft 生成草稿" onClick={() => void write("edit")}><Save/>保存草稿</button>}
        {availableDraft && <button className="mc-primary" disabled={blocked || !complete || !ready}
          onClick={() => request("publish")}><Upload/>发布 R05</button>}
        {release && <button className="mc-primary" onClick={onCAE}><Activity/>进入 CAE</button>}
      </div>
      <div className="dcx-ribbon">
        <div><small>设计</small>
          <button aria-pressed={panel === "设计参数"} onClick={() => toggle("设计参数")}><Pencil/>参数</button>
          <button title="撤销试改 (Ctrl+Z)" disabled={!canUndo} onClick={() => change(false)}><Undo2/>撤销</button>
          <button title="重做试改 (Ctrl+Y)" disabled={!canRedo} onClick={() => change(true)}><Redo2/>重做</button>
          <button aria-pressed={panel === "操作历史"} onClick={() => toggle("操作历史")}><History/>历史</button>
        </div>
        <div><small>显示</small>
          <button aria-pressed={!camera.view.wire} onClick={() => camera.mesh(false)}><Box/>实体</button>
          <button aria-pressed={camera.view.wire} onClick={() => camera.mesh(true)}><Grid3x3/>线框</button>
          <button disabled={!ready} aria-pressed={cut} onClick={() => { select("solid"); setCut(!cut); }}><ScanLine/>剖切</button>
        </div>
        <div><small>检查</small>
          <button aria-pressed={panel === "版本对比"} onClick={() => toggle("版本对比")}><Columns3/>版本对比</button>
          <button aria-pressed={panel === "模型与摘要"} onClick={() => toggle("模型与摘要")}><FileCheck2/>模型与摘要</button>
          <button aria-pressed={panel === "变更影响"} onClick={() => toggle("变更影响")}><GitBranch/>变更影响</button>
        </div>
        <span className="mc-space"/>
        <button title="特征树" aria-label="特征树" aria-pressed={tree} onClick={() => showTree(!tree)}><PanelLeft/></button>
        <button title="场景树" aria-label="场景树" aria-pressed={scene} onClick={() => showScene(!scene)}><PanelRight/></button>
      </div>
      {issue && <div className="dcx-error" role="alert">{issue}</div>}
      <div className="mc-layout">
        {tree && <div className="dcx-tree">
          <div className="mc-surface">
            <Group title="几何模型">
              <button className="dcx-row" onClick={() => { select("solid"); choose("设计参数"); }}>
                <Box/>前端盖<span className="mc-space"/><small>{label}</small>
              </button>
            </Group>
            <Group title="特征与历史">
              {row("设计参数", <Pencil/>, "加强筋厚度", (pending ? 5 : rib) + " mm")}
              {row("操作历史", <History/>, "操作历史", state.events.length)}
              {row("版本对比", <Columns3/>, "版本对比", release ? "R04 / R05" : draft ? "R04 / 草稿" : "R04")}
            </Group>
            <Group title="仿真 (1)">
              {row("变更影响", <Activity/>, "八孔安装模态", caeRev)}
            </Group>
            <Group title="工程资料">
              {row("模型与摘要", <FileCheck2/>, "模型与摘要")}
            </Group>
          </div>
          <div className="mc-surface">
            <Group title="操作状态">
              <button className="dcx-row" onClick={() => choose("操作历史")}><History/>{rebuilding ? "正在重建草稿…" : message}</button>
            </Group>
          </div>
        </div>}
        {panel && <div className="mc-info mc-surface dcx-panel">
          <div className="mc-panel-head">
            {panel === "设计参数" ? <Pencil/> : <FileCheck2/>}<strong>{panel}</strong>
            <span className="mc-space"/>
            {panel === "设计参数" && editable &&
              <button className="mc-primary" aria-label="保存为提案草稿" title="保存为提案草稿"
                disabled={blocked || !pending} onClick={() => void write("edit")}><Check/></button>}
            <button aria-label={panel === "设计参数" && pending ? "放弃本次修改" : "关闭面板"}
              title={panel === "设计参数" && pending ? "放弃本次修改" : "关闭面板"}
              onClick={() => {
                if (panel === "设计参数" && canUndo) change(false);
                else show(null);
              }}><X/></button>
          </div>
          <div key={panel} className={panel === "设计参数" ? "mc-inner dcx-parameters" : "mc-inner"}>
            {panel === "设计参数" ? <>
              <div className="mc-flex"><strong>前端盖</strong><span className="mc-space"/>
                <span className="mc-chip">SolidCraft</span></div>
              <Facts items={[
                ["设计来源", "提案基线 R04"],
                ["零件材料", "示例铝"],
                ["加强筋厚度", editable ? <span className="dcx-choice" title="ribThickness · 驱动加强筋宽度">
                  {[4, 5].map(n => <button className="mc-outline" key={n} aria-pressed={n === (pending ? 5 : 4)}
                    disabled={blocked} onClick={() => { if ((n === 5) !== pending) change(n === 5); }}>{n} mm</button>)}
                </span> : rib + " mm"],
                [pending ? "R04 质量" : draft && !release ? "草稿质量" : "设计质量", mass((design ?? base).design_mass_kg)],
              ]}/>
              {design && <Facts items={[["质量变化", (design.design_mass_kg > base.design_mass_kg ? "+" : "") +
                mass(design.design_mass_kg - base.design_mass_kg)]]}/>}
              <p className="dcx-note">{hint}</p>
              <div className="dcx-divider"/>
              <strong>特征范围</strong>
              <button className="dcx-locate" disabled={!ready} aria-pressed={focus === "ribs" && !hidden}
                onClick={() => select(focus === "ribs" && !hidden ? "solid" : "ribs")}>
                <BoxSelect/>加强筋<span className="mc-space"/><small>{focus === "ribs" && !hidden ? "显示整件" : "单独查看"}</small><ChevronRight/>
              </button>
            </> : panel === "版本对比" ? <>
              <Comparison state={state} pending={pending}/>
              {design && <button className="mc-outline" onClick={onCompare}><Columns3/>打开提案对比</button>}
            </> : panel === "模型与摘要" ? <Summary state={state}/> :
            panel === "变更影响" ? <>
              <strong>八孔安装模态</strong>
              <Facts items={[["当前 CAD", label], ["分析输入", caeRev], ["提案基线", base.revision]]}/>
              <p>{release ? adopted ? phase==="completed" ? "八孔 · "+eight : "已采用 R05，请在 CAE 核对材料、孔位和网格。" :
                "R05 已发布。进入 CAE 后可选择是否更新这一项分析。" :
                "设计草稿不会改动分析输入。发布后可单独更新八孔安装模态。"}</p>
              {four && <p>{four}</p>}
              <strong>设计质量与总成预算</strong>
              <p>基线设计质量 {mass(base.design_mass_kg)}。{release ?
                "提案设计质量 " + mass(release.design_mass_kg) + (budget ? "。" : "，总成预算需另行核对。") :
                "未发布的改动不计入预算。"}</p>
              {budget && <Facts items={[["零件质量余量", mass(budget.part_margin_kg)],
                ["总成质量余量", mass(budget.total_margin_kg)], ["质量预算", budget.passed ? "达标" : "超限"]]}/>}
              {release && <button className="mc-outline" onClick={onCAE}><Activity/>进入 CAE</button>}
            </> : panel === "安装孔" ? <>
              <strong>{label} · 孔位浏览</strong>
              <p>选中孔号仅高亮对应孔壁。实际支承与节点覆盖在 CAE 中复核。</p>
              <div className="mc-holes">{holes.map(id =>
                <button key={id} className="mc-outline" aria-pressed={camera.view.hole === id && focus === "holes"}
                  onClick={() => { select("holes"); camera.view.onHole(id); }}>{id}</button>)}</div>
              {!holes.length && <p>当前模型未附孔位标注。</p>}
            </> : <>
              {!state.events.length && <p>当前提案暂无操作记录。</p>}
              {state.events.slice().reverse().map((item, index) => <div className="dcx-event" key={index}>
                <small>{item.time}</small><div>{item.message || item.action}</div>
              </div>)}
            </>}
          </div>
          {availableDraft && <div className="dcx-actions">
            <button disabled={blocked} onClick={() => request("discard")}>放弃草稿</button>
            {panel !== "模型与摘要" && <button className="mc-outline" onClick={() => show("模型与摘要")}>检查摘要</button>}
          </div>}
        </div>}
        <div className="mc-main">
          <div className="mc-scene">
            {ready && model && !hidden ? <Geometry model={model} camera={camera} focus={focus} pan={pan} cut={cut} locate={locate}
              setPan={setPan} onHole={id => { camera.view.onHole(id); show("安装孔"); }}/> :
              <div className="mc-status">{hidden ? <button onClick={() => hide(false)}><Eye/>显示前端盖</button> :
                !model && !issue ? "正在读取模型…" : "模型表面不可用，请核对设计资料。"}</div>}
            <div className="mc-overlay">
              <strong>前端盖 · {label}</strong>
              <small>加强筋 {rib} mm{cut ? " · 表面剖切，未封口" : focus === "ribs" ? " · 仅显示筋面" :
                focus === "holes" ? " · 安装孔" : ""}</small>
            </div>
            {scene && <div className="dcx-scene mc-surface">
              <div className="mc-flex"><button onClick={() => showScene(false)}><ChevronDown/><strong>场景树</strong></button>
                <span className="mc-space"/>
                <button aria-label={hidden ? "显示模型" : "隐藏模型"} onClick={() => hide(!hidden)}>
                  {hidden ? <EyeOff/> : <Eye/>}
                </button>
              </div>
              {scoping("solid", "前端盖", <Box/>)}
              {ready && <>
                <small>特征与区域</small>
                {scoping("ribs", "加强筋", <BoxSelect/>)}
                {!!holes.length && scoping("holes", "安装孔 (" + holes.length + ")", <CircleDot/>)}
              </>}
            </div>}
          </div>
        </div>
      </div>
      <div className="mc-line mc-bottom">
        <Hand/><span className="dcx-gestures">{pan ? "拖动平移　Esc 退出平移" : "拖动旋转　Ctrl + 拖动平移　滚轮缩放"}</span>
        <span className="mc-space"/>前端盖 · {label}　CAD 几何预览　|　CAE 输入 {caeRev}
      </div>
    </div>
    {question && question.version === version && question.id === draft?.id && !blocked &&
      <DecisionDialog state={state} decision={question.decision} cancel={() => ask(undefined)} leave={leave}
        apply={() => question.decision === "leave" ? void write("edit", true) : void write(question.decision)}/>}
  </div>;
}
