import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Activity, ArrowLeft, ArrowUpRight, BookOpen, Box, Boxes,
  Check, ChevronDown, ChevronRight, CircleCheck, Crosshair,
  GitBranch, GitCompare, Hand, History, LayoutGrid, ListTree, Maximize, Minus, Monitor,
  MousePointer2, Network, PanelLeft, PanelRight, Plus, RefreshCw, Search,
  Sparkles, Table2, X, type LucideIcon,
} from "lucide-react";
import ModalComparison from "./ModalComparison";
import DesignPage from "./DesignPage";
import DesignEditor from "./DesignEditor";
import RecomputePage from "./RecomputePage";
import IterationComparison from "./IterationComparison";
import DecisionPage, {FlowReview} from "./DecisionPage";
import ProjectGraph, { ProductTree, type GraphSelection } from "./ProjectGraph";
import ConditionPage from "./ConditionPage";
import type {ValidationPage, ValidationProps} from "./validation";
import {useValidation,isValidation} from "./useValidation";
import IterationAgent, {type Focus} from "./IterationAgent";
import { linked, useIteration, useSurface, type Controller } from "./useIteration";
import "./workbench.css";
import { fetchRecord, isOffline, type Rev, type Run as Snapshot } from "./modalData";

type Tool = "comparison" | Rev | "CAD04" | "CAD05" | ValidationPage;
type Page = "flow" | "verification" | Tool;
type Mode = "关系图" | "表格" | "阅读";
type Evidence = Partial<Record<Rev, Snapshot>> & {iteration?:Controller["state"]};
type Item = {
  id: string; name: string; kind: "零件" | "修订" | "设计" | "分析";
  icon: LucideIcon; parent?: string; rev?: Rev; target: Tool;
};

const pages: Record<Page, [string, LucideIcon]> = {
  flow: ["Flow", Network], comparison: ["版本对比", GitCompare],
  CAD04: ["前端盖设计 · R04", Box], CAD05: [linked ? "前端盖设计 · 提案" : "前端盖设计 · R05", Box],
  R04: ["安装模态 · R04", Activity], R05: [linked ? "安装模态 · 提案" : "安装模态 · R05", Activity],
  four: ["四孔固定",Activity], conditions: ["工况对照",GitCompare],decision:["验证与评审",CircleCheck],
  verification: [linked?"合成验证":"验证", CircleCheck],
};
const availablePages = (Object.keys(pages) as Page[]).filter((p) => linked || (!isValidation(p) && (!isOffline || p !== "verification")));
const versions: Rev[] = ["R04", "R05"];
const design = (rev: Rev) => rev === "R04" ? "CAD04" : "CAD05";
const project: Item = { id: "cover", name: "电机前端盖", kind: "零件", icon: Boxes, target: "comparison" };
const items: Item[] = [project];
for (const rev of versions) {
  items.push(
    { id: rev, name: rev === "R04" ? linked?"基线":"主线" : "提案", kind: "修订", icon: GitBranch, parent: project.id, rev, target: "comparison" },
    { id: "cad" + rev, name: "前端盖设计", kind: "设计", icon: Box, parent: rev, rev, target: design(rev) },
    { id: "modal" + rev, name: linked && rev==="R05" ? "八孔固定" : "安装模态", kind: "分析", icon: Activity, parent: rev, rev, target: rev },
  );
}
if(linked) items.push({id:"four",name:"四孔固定",kind:"分析",icon:Activity,parent:"R05",rev:"R05",target:"four"});
const childrenOf = (item: Item) => items.filter((it) => it.parent === item.id);
const ancestors = (item: Item) => item.parent ? (item.parent === project.id ? [project.id] : [project.id, item.parent]) : [];
const branches = [project.id, ...versions];
const label = (item: Item) => item.name + (item.rev && !(linked && item.id==="R05") ? " · " + (linked && item.rev==="R05" ? "提案" : item.rev) : "");
const badge = (item:Item, data:Evidence) => {
  if (!data.iteration || item.rev!=="R05") return item.rev;
  const s=data.iteration;
  if(item.id==="four") return s.validation?.decision.four_required?"必验":"参考";
  if(item.id==="R05" && s.validation?.decision.stage==="merged") return "主线 R05";
  if (item.kind==="分析") return s.adopted ? "R05" : "R04";
  if (item.kind==="修订") return s.id;
  return s.release ? "R05" : s.draft ? "草稿" : "R04";
};
const byId = (id: string) => items.find((item) => item.id === id)!;
const pageItem = (page: Page) => items.find((item) => item.target === page);
const pathTitle = (target: Page) => {
  const item = pageItem(target);
  const branch = item?.rev ? (item.rev === "R05" ? "提案 / " : "基线 / ") : "";
  return "电机前端盖 / " + branch + pages[target][0] + (item?.kind === "分析" && target!=="four" ? " / 八孔固定" : "");
};
const mass = (run: Snapshot) => (run.design_mass_kg * 1000).toFixed(3) + " g";
const first = (run: Snapshot) => run.frequencies_hz[0].toLocaleString("zh-CN", { maximumFractionDigits: 6 }) + " Hz";
const summary = (item: Item, data: Evidence) => {
  const s = data.iteration;
  if (s && !item.rev) return s.validation?.decision.stage==="merged"?"已合入 · 演练主线 R05":"安装模态 · 两个工况";
  if (s && item.rev==="R05") {
    const changed=s.release || s.draft;
    if (item.kind==="修订") return s.validation?.decision.stage==="merged"?"已合入 · 只读":s.release ? "R05 已发布" : s.draft ? "设计待发布" : "基于基线 R04";
    if (item.kind==="设计") return changed ? (changed.design_mass_kg*1000).toFixed(3)+" g · "+changed.rib_mm+" mm" :
      s.phase==="editing" ? "正在重建…" : "改参数 · 4 → 5 mm";
    const metric=s.validation?.decision.metrics[item.id==="four"?"four":"eight"];
    if(metric?.value_hz!=null) return (metric.status==="passed"?"达标 ":"未达标 ")+metric.value_hz.toFixed(3)+" Hz";
    if(metric?.status==="returned") return "已退回 · 待核验";
    if(item.id==="four") return s.validation?.sources.four ? "候选 "+s.validation.sources.four.hz.toFixed(3)+" Hz":
      s.validation?.four.phase==="failed"?"核对作业":!s.release?"待发布":!s.result?"待八孔就绪":s.validation?.four.phase==="prepared"?"待复核":s.validation?.four.phase==="confirmed"?"待提交":s.validation?.four.phase==="running"?"求解中":"待复查四孔";
    if (s.result) return "候选 "+s.result.frequencies_hz[0].toFixed(3)+" Hz";
    if (!s.adopted) return s.release ? "待采用 R05" : "引用主线 · 八孔固定";
    return ({prepared:"待复核",confirmed:"待提交",running:"复算中",preparing:"预检中",failed:"查看失败记录"} as Record<string,string>)[s.phase] || "待复查八孔";
  }
  if (!item.rev) return "2 个修订 · 八孔固定";
  const run = data[item.rev];
  if (item.kind === "修订") return run && Number.isFinite(run.rib_mm) ? "加强筋 " + run.rib_mm + " mm" : "筋宽未附";
  if (item.kind === "设计") return run ? "设计质量 " + mass(run) : "CAD · 记录未附";
  return run ? "一阶 " + first(run) : "八孔固定 · 记录未附";
};

function useEvidence() {
  const [data, setData] = useState<Evidence>({});
  const [busy, setBusy] = useState(true);
  const [reload, refresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    async function read() {
      setBusy(true);
      const next: Evidence = {};
      try {
        const body = await fetchRecord<Record<string, Snapshot>>("", controller.signal);
        for (const rev of versions) {
          if (linked && rev === "R05") continue;
          const entry = body?.[rev.toLowerCase()];
          if (entry?.revision === rev && typeof entry.run_id === "string" && entry.run_id &&
              Number.isFinite(entry.design_mass_kg) && Number.isFinite(entry.mesh_mass_kg) &&
              Number.isInteger(entry.nodes) && Number.isInteger(entry.elements) &&
              Array.isArray(entry.frequencies_hz) && entry.frequencies_hz.length === 6 &&
              entry.frequencies_hz.every(Number.isFinite)) next[rev] = entry;
        }
      } catch {
        // 资料缺失时保留导航和未附标记，绝不读取合成验证的数值。
      } finally {
        if (!controller.signal.aborted) {
          setData(next);
          setBusy(false);
        }
      }
    }
    void read();
    return () => controller.abort();
  }, [reload]);
  return { data, busy, retry: () => refresh((n) => n + 1) };
}

type Navigation = {
  data: Evidence; selected: Item; select: (item: Item) => void; open: (page: Page) => void;
  focus:(target:Focus)=>void;
  showHistory:()=>void;
};
function useBranches() {
  const [expanded, set] = useState<string[]>(branches);
  const toggle = (id: string) => set((old) => old.includes(id) ? old.filter((k) => k !== id) : [...old, id]);
  const reveal = (item: Item) => set((old) => [...new Set([...old, ...ancestors(item)])]);
  const visible = items.filter((item) => ancestors(item).every((id) => expanded.includes(id)));
  return { visible, expanded, toggle, reveal, set };
}
type Branches = ReturnType<typeof useBranches>;

function BranchArrow({ item, tree }: { item: Item; tree: Branches }) {
  if (!childrenOf(item).length) return <span className="ve-indent" />;
  const expanded = tree.expanded.includes(item.id);
  return (
    <button className="ve-arrow" aria-label={(expanded ? "收起" : "展开") + label(item)}
      aria-expanded={expanded} onClick={(event) => { event.stopPropagation(); tree.toggle(item.id); }}
      onDoubleClick={(event) => event.stopPropagation()}>
      {expanded ? <ChevronDown /> : <ChevronRight />}
    </button>
  );
}

function Structure({ tree, selected, select, open, data }: Navigation & { tree: Branches }) {
  const [query, search] = useState<string>();
  const shown = query ? items.filter((item) => label(item).toLowerCase().includes(query.toLowerCase())) : tree.visible;
  return (
    <div className="ve-structure">
      <div className="ve-tree-title">
        {query === undefined ? <strong>产品结构</strong> :
          <input aria-label="搜索工程树" autoFocus placeholder="搜索名称或修订" value={query}
            onChange={(event) => search(event.target.value)} onKeyDown={(e) => { if (e.key === "Escape") search(undefined); }} />}
        <button title={query === undefined ? "搜索工程树" : "结束搜索"} onClick={() => search(query === undefined ? "" : undefined)}>
          {query === undefined ? <Search /> : <X />}
        </button>
      </div>
      <div role="tree" aria-label="产品结构">
        {shown.map((item) => (
          <div key={item.id} className="ve-tree-item" style={{ paddingLeft: 6 + ancestors(item).length * 17 }}
            role="treeitem" aria-level={ancestors(item).length + 1} aria-selected={selected.id === item.id}>
            <BranchArrow item={item} tree={tree} />
            <button onClick={() => select(item)} onDoubleClick={() => open(item.target)}
              onKeyDown={(e) => {
                if (e.key === "Enter") { e.preventDefault(); select(item); open(item.target); }
                if (childrenOf(item).length && (e.key === "ArrowLeft" || e.key === "ArrowRight")
                  && (e.key === "ArrowRight") !== tree.expanded.includes(item.id)) tree.toggle(item.id);
              }}
              title={label(item) + " · 双击打开工作页"}>
              <item.icon />{item.name} {item.rev && <small>{badge(item,data)}</small>}
            </button>
          </div>
        ))}
        {!shown.length && <p>未找到对象</p>}
      </div>
    </div>
  );
}

function Graph({ nav, tree, active }: { nav: Navigation; tree: Branches; active: boolean }) {
  const { data, selected, select, open } = nav;
  const canvas = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const [offset, move] = useState({ x: 0, y: 0 });
  const [size, setSize] = useState({ w: 0, h: 0 });
  const narrow = size.w < 585;
  const w0 = narrow ? 390 : 846, h0 = narrow ? linked?606:510 : linked?462:394;
  const fit = Math.max(.72, Math.min(1.1, (size.w - (narrow ? 6 : 36)) / w0, (size.h - 134) / h0));
  const [zoom, setZoom] = useState(1);
  const [hand, setHand] = useState(false);
  const scale = Math.max(0.4, Math.min(2, zoom * fit));
  const reset = () => { move({ x: 0, y: 0 }); setZoom(1); };
  useEffect(() => {
    const el = canvas.current!;
    let vertical: boolean | undefined;
    const observer = new ResizeObserver(() => {
      if (!el.clientWidth) return;
      const next = el.clientWidth < 585;
      if (vertical !== undefined && vertical !== next) move({ x: 0, y: 0 });
      vertical = next;
      setSize({ w: el.clientWidth, h: el.clientHeight });
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const coords = (it: Item) => {
    if (narrow) {
      if (!it.rev) return { x: 88, y: 51, w: 214 };
      return { x: it.rev === "R04" ? 17 : 207, w: 166, y: it.kind === "修订" ? 198 : it.kind === "设计" ? 331 : it.id==="four"?554:458 };
    }
    if (!it.rev) return { x: 15, y: h0/2, w: 218 };
    if (linked && it.rev==="R05") return it.kind==="修订"? {x:321,y:320,w:186}:
      {x:593,y:it.kind==="设计"?233:it.id==="four"?409:321,w:235};
    const level = (it.rev === "R04" ? 1 : -1);
    const base = 197 - level * 103;
    return it.kind === "修订" ? { x: 321, y: base, w: 186 }
      : { x: 593, y: base + (it.kind === "设计" ? -46 : 46), w: 235 };
  };
  useEffect(() => {
    if (!active || !canvas.current || !tree.visible.includes(selected)) return;
    const { clientWidth, clientHeight } = canvas.current;
    // 首次挂载和左右栏调整时，等画布尺寸与布局一致再计算定位偏移。
    if (!clientWidth || size.w !== clientWidth || size.h !== clientHeight) return;
    const { x, y, w } = coords(selected);
    const dx = (x + w / 2 - w0 / 2) * scale;
    const dy = (y - h0 / 2) * scale;
    move((prev) => {
      const hidden = Math.abs(dx + prev.x) + scale * w / 2 > clientWidth / 2 ||
        Math.abs(dy + prev.y) + scale * 40 > clientHeight / 2 - 58;
      return hidden ? { x: -dx, y: -dy } : prev;
    });
  }, [selected, active, scale, size]);
  return (
    <div className="ve-canvas" aria-label="前端盖关系图" ref={canvas} data-hand={hand}
      onPointerDown={(e) => {
        if (e.button || (e.target as Element).closest("button") || (!hand && (e.target as Element).closest(".ve-node"))) return;
        drag.current = { x: e.clientX - offset.x, y: e.clientY - offset.y };
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => { if (drag.current) move({ x: e.clientX - drag.current.x, y: e.clientY - drag.current.y }); }}
      onLostPointerCapture={() => { drag.current = null; }}>
      <div className="ve-graph-actions">
        <div className="ve-float">
          <button onClick={() => tree.set(branches)}><Plus />全部展开</button>
          <button onClick={() => tree.set([])}><Minus />全部收起</button>
        </div>
        <button className="ve-float" onClick={() => open("comparison")}><GitCompare />版本对比</button>
        {data.iteration && <button className="ve-float" onClick={nav.showHistory}><History/>变更记录</button>}
      </div>
      {data.iteration && size.w>=640 && <div className="ve-graph-quick ve-float">
        <button onClick={()=>open("CAD05")}><Box/>提案设计</button>
        <button onClick={()=>open("conditions")}><Activity/>工况对照</button>
        <button title="定位选择" onClick={()=>{tree.reveal(selected);select(selected); const {x,w,y}=coords(selected);
          move({x:(w0/2-x-w/2)*scale,y:(h0/2-y)*scale});}}><Crosshair/></button>
      </div>}
      <div className="ve-map" style={{ width: w0, height: h0, transform: `translate(-50%, -50%) translate(${offset.x}px, ${offset.y}px) scale(${scale})` }}>
        <svg width={w0} height={h0} aria-hidden>
          {tree.visible.filter((it) => it.parent).map((it) => {
            const a = coords(byId(it.parent!)), b = coords(it);
            if (narrow) {
              const ax = a.x + a.w / 2, bx = b.x + b.w / 2;
              const path = it.kind === "分析"
                ? `M${ax} ${a.y} h-89 V${b.y} H${bx}`
                : `M${ax} ${a.y} C${ax} ${a.y+100} ${bx} ${b.y-100} ${bx} ${b.y}`;
              return <path key={it.id} fill="none" stroke="#8ba6ff" strokeWidth={1.5} d={path} />;
            }
            return <path key={it.id} fill="none" stroke={selected.rev && it.rev !== selected.rev ? "#c6d4ef" : "#8ba6ff"}
              strokeWidth={1.5} d={`M${a.x + a.w},${a.y} C${a.x + a.w + 46},${a.y} ${b.x - 46},${b.y} ${b.x},${b.y}`} />;
          })}
        </svg>
        {tree.visible.map((item) => {
          const { x, y, w } = coords(item);
          const parent = childrenOf(item).length > 0;
          return (
            <div key={item.id} className="ve-node" data-kind={item.kind} data-selected={selected.id === item.id}
              style={{ left: x, top: y, width: w }} onClick={() => select(item)}
              onDoubleClick={() => open(item.target)}>
              {parent && <BranchArrow item={item} tree={tree} />}
              <button className="ve-icon" aria-label={"选中" + label(item)} onClick={() => select(item)}><item.icon /></button>
              <button className="ve-node-name" onClick={() => parent ? tree.toggle(item.id) : open(item.target)}>
                <span><strong>{item.name}</strong> {item.rev && <small>{badge(item,data)}</small>}</span>
                <span>{summary(item, data)}</span>
              </button>
              <button className="ve-go" aria-label={"打开" + label(item)} title={pages[item.target][0]}
                onClick={() => open(item.target)}><ArrowUpRight /></button>
            </div>
          );
        })}
      </div>
      <div className="ve-zoom ve-float">
        <button aria-label="缩小" onClick={() => setZoom(Math.max(.5, zoom / 1.15))}><Minus /></button>
        <button title="适应画布" onClick={reset}>{Math.round(scale * 100)}%</button>
        <button aria-label="放大" onClick={() => setZoom(Math.min(3, zoom * 1.15))}><Plus /></button>
      </div>
      <div className="ve-tools ve-float">
        <button aria-label="选择对象" aria-pressed={!hand} onClick={() => setHand(false)}><MousePointer2 /></button>
        <button aria-label="平移画布" aria-pressed={hand} onClick={() => setHand(true)}><Hand /></button>
        <button aria-label="适应窗口" onClick={reset}><Maximize /></button>
        <button onClick={() => { tree.reveal(selected); select(selected); const { x, w, y } = coords(selected);
          move({ x: (w0 / 2 - x - w / 2) * scale, y: (h0 / 2 - y) * scale }); }}><Crosshair />定位</button>
      </div>
    </div>
  );
}
function Hierarchy({ nav, tree }: { nav: Navigation; tree: Branches }) {
  const { data, selected, select, open } = nav;
  const [query, search] = useState("");
  const filtered = query ? items.filter((item) =>
    [label(item), badge(item,data),summary(item, data), item.rev==="R05" && data.iteration ? data.iteration.result?.run_id : item.rev && data[item.rev]?.run_id].join(" ").toLowerCase().includes(query.toLowerCase())) : tree.visible;
  return (
    <div className="ve-list">
      <div className="ve-list-bar">
        <strong><ListTree />层级表</strong>
        <button onClick={() => tree.set(branches)}>全部展开</button>
        <button onClick={() => tree.set([])}>全部收起</button>
        <input value={query} aria-label="搜索表格" placeholder="搜索名称、版本或运行" onChange={(e) => search(e.target.value)} />
      </div>
      <table aria-label="工程层级表">
        <thead><tr>{["名称", "类型", "当前值", "来源", "查看"].map((name) => <th key={name}>{name}</th>)}</tr></thead>
        <tbody>{filtered.map((item) => {
          const run = item.id==="four" ? data.iteration?.validation?.four.result : item.rev==="R05" && data.iteration ? data.iteration.result : item.rev && data[item.rev];
          return (
            <tr key={item.id} aria-selected={selected === item} onClick={() => select(item)} onDoubleClick={() => open(item.target)}>
              <td style={{ paddingLeft: 8 + ancestors(item).length * 16 }}>
                <BranchArrow item={item} tree={tree} />
                <button onClick={() => select(item)}><item.icon />{label(item)}</button>
              </td>
              <td>{item.kind}</td>
              <td>{summary(item, data)}</td>
              <td>{item.kind === "分析" ? run?.run_id ?? (data.iteration ? "待复算":"记录未附") : item.kind === "设计" ? "CAD" : badge(item,data) ?? "本机"}</td>
              <td><button onClick={() => open(item.target)}>{item.kind === "分析" ? item.id==="four"?"四孔固定":"八孔固定" :
                item.kind === "设计" ? "设计概览" : "版本对比"}<ArrowUpRight /></button></td>
            </tr>
          );
        })}</tbody>
      </table>
      {!filtered.length && <p>未找到匹配项</p>}
    </div>
  );
}

function Reference({ data, selected, open }: Navigation) {
  if (data.iteration) {
    const s=data.iteration;
    return <article className="ve-reading">
      <small>电机前端盖 / 基线 R04 / 提案 {s.id}</small>
      <h1>加强筋改型与安装模态</h1>
      <p>设计以 R04 的 4 mm 加强筋为起点。发布只记录提案设计，分析仍需单独选择采用。复核与提交是两个独立操作。</p>
      <section><h2>提案记录</h2>{s.events.map((event,i)=><p key={i}><small>{new Date(event.time).toLocaleString("zh-CN")}</small>　{event.message}</p>)}
        <div><button onClick={()=>open("CAD05")}>打开设计<ArrowUpRight/></button>
          <button onClick={()=>open("R05")}>进入 CAE<ArrowUpRight/></button>
          <button onClick={()=>open("comparison")}>版本对比<GitCompare/></button></div></section>
      {s.validation && <section><h2>四孔固定与验证</h2>
        <p>四孔{ s.validation.decision.four_required?"必验":"参考" }　{summary(byId("four"),data)}　{s.validation.four.result?.run_id}</p>
        <p>端盖 {(s.validation.decision.mass.part_kg*1000).toFixed(4)} g　总成 {s.validation.decision.mass.total_kg.toFixed(6)} kg</p>
        <p>{s.validation.decision.blockers.join("、") || (s.validation.decision.stage==="merged"?"演练主线已更新":"必验项已满足")}</p>
        <div><button onClick={()=>open("conditions")}>工况对照<GitCompare/></button>
        <button onClick={()=>open("decision")}>验证与评审<ArrowUpRight/></button></div></section>}
    </article>;
  }
  return (
    <article className="ve-reading">
      <small>电机前端盖 / {label(selected)}</small>
      <h1>安装模态 · 八孔固定</h1>
      <p>主线 R04 与提案 R05 分别保留设计质量、网格和运行记录。两版固定八个安装孔的整孔壁，约束三个平移自由度。</p>
      {versions.filter((rev) => !selected.rev || rev === selected.rev).map((rev) => {
        const run = data[rev];
        return <section key={rev}>
          <h2>{label(byId(rev))} · {summary(byId(rev), data)}</h2>
          {run ? <>
            <p>运行 {run.run_id}　·　设计质量 {mass(run)}　·　网格质量 {(run.mesh_mass_kg * 1000).toFixed(3)} g</p>
            <p>{run.nodes.toLocaleString()} 个节点　·　{run.elements.toLocaleString()} 个单元　·　一阶 {first(run)}</p>
          </> : <p>本机未附该修订的完整记录。</p>}
          <div>
            <button onClick={() => open(design(rev))}>设计概览 · {rev}<ArrowUpRight /></button>
            <button onClick={() => open(rev)}>查看安装模态 · {rev}<ArrowUpRight /></button>
          </div>
        </section>;
      })}
      <p>本机自动回归仅模拟复核。实测记录不写入合成验证，振型配对和工程签署须另行核对。</p>
      <button onClick={() => open("comparison")}><GitCompare />版本对比</button>
    </article>
  );
}

function Agent({ nav, page, close, width, resize, node }: {
  node?:GraphSelection;
  nav: Navigation; page: Page; close: () => void; width: number; resize: (width: number) => void;
}) {
  const { selected, data, open } = nav;
  const sample = page === "verification";
  const item = pageItem(page) ?? selected;
  const location = node?.to ?? (page==="flow" && item.rev ? item.target : page);
  const context = location==="budget" || location==="history" ? "decision" :
    location==="up" || location==="down" || location==="review" ? page : location;
  const Icon = node?.icon ?? item.icon;
  const [query, search] = useState("");
  const matches = items.filter((it) => [label(it), summary(it, data), it.rev && data[it.rev]?.run_id]
    .join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  return (
    <div className="ve-agent" style={{ width }} role="complementary" aria-label="Agent 工程助手">
      <div className="ve-resize" role="separator" aria-orientation="vertical" aria-label="调整 Agent 宽度"
        tabIndex={0} aria-valuenow={width} aria-valuemin={270} aria-valuemax={480}
        onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
        onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) resize(innerWidth - e.clientX); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") resize(width + 20);
          if (e.key === "ArrowRight") resize(width - 20);
        }} />
      {data.iteration && !sample ? <IterationAgent key={data.iteration.id} state={data.iteration} page={context}
        name={node?.name ?? (isValidation(page)?pages[page][0]:label(item))} icon={<Icon/>} main={!isValidation(context)&&item.rev==="R04"} close={close}
        go={to=>{if (to==="R04"||to==="CAD04"||to==="R05"||to==="CAD05"||to==="comparison"||isValidation(to)) open(to); else nav.focus(to);}}/> :
      <><div className="ve-agent-title"><Sparkles />Agent <small>本机只读</small>
        <button title="收起 Agent" onClick={close}><PanelRight /></button>
      </div>
      <div className="ve-context">
        <small>{pages[page][0]} / {sample ? "合成样例" : page === "comparison" ? "R04 与 R05" : item.rev === "R05" ? "提案" : "main"}</small>
        <strong><item.icon />{sample ? "需求验证" : label(item)}</strong>
      </div>
      <div className="ve-agent-body">
        <span><Sparkles />工程助手</span>
        {sample ? <p>当前仅核对合成运行和采信记录，实机结果请从版本对比查看。</p> : <>
          <h2>{label(item)}</h2>
          <div className="ve-agent-stats">
            {versions.filter((rev) => !item.rev || rev === item.rev).map((rev) => {
              const record = data[rev];
              return <div key={rev}>
                <strong>{label(byId(rev))}</strong>
                <span>设计质量 <b>{record ? mass(record) : "记录未附"}</b></span>
                <span>一阶频率 <b>{record ? first(record) : "记录未附"}</b></span>
                {record && <span>运行 <b>{record.run_id}</b></span>}
              </div>;
            })}
          </div>
          <p>公开样件 · 八孔固定<br />自动回归模拟复核，尚无工程师签署。</p>
        </>}
        {item.rev && page !== design(item.rev) && !sample &&
          <button onClick={() => open(design(item.rev!))}>打开 {item.rev} 前端盖设计<ArrowUpRight /></button>}
        {(["comparison", ...versions] as const).filter((target) => target !== page).map((target) =>
          <button key={target} onClick={() => open(target)}>
            {target === "comparison" ? "对比两版的质量与频率" : linked && target==="R05" ? "进入提案 CAE" : "查看" + target + " 八孔安装模态"}<ArrowUpRight />
          </button>)}
      </div>
      <div className="ve-search">
        {query.trim() && <div>{matches.length ? matches.map((it) => <button key={it.id} onClick={() => {
          nav.select(it); open(it.target); search("");
        }}>{label(it)}<ArrowUpRight /></button>) : <p>未找到对应对象</p>}</div>}
        <label><Search /><input aria-label="检索本机工程" placeholder="查找修订、分析或运行…" value={query}
          onChange={(e) => search(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") search(""); }} /></label>
        <small>仅检索本机资料 · 未连接模型</small>
      </div></>}
    </div>
  );
}

type Overlay = "projects" | "guide";
function LocalWindow({ mode, data, close, open, controller, switchTo }: {
  mode: Overlay; data: Evidence; close: () => void; open: (page: Page) => void; controller:Controller; switchTo:(key?:string)=>void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  const center = mode === "projects";
  return (
    <dialog ref={ref} className="ve-window" aria-labelledby="ve-overlay-title"
      onCancel={(event) => { event.preventDefault(); close(); }}>
      <div className="ve-window-bar">
        {center ? <LayoutGrid /> : <BookOpen />}
        <h2 id="ve-overlay-title">{center ? "项目中心" : "产品文档"}</h2>
        <small>{center ? linked ? "本机工程" : "本机只读" : "v2.7"}</small>
        <button aria-label="关闭窗口" onClick={close}><X /></button>
      </div>
      {center ? <div className="ve-projects">
        <div>
          <h2>本机项目 <small>1 个工程</small></h2>
          <div className="ve-project-card">
            <div><Boxes /></div>
            <h2>电机前端盖 <small>当前工程</small></h2>
            <p>公开回归件 · {linked?"八孔与四孔固定":"2 个修订 · 八孔固定"}</p>
            <button onClick={() => open("flow")}><ArrowLeft />返回工程</button>
          </div>
        </div>
        <div>
          {data.iteration && <>
            <h2>本机提案</h2>
            {data.iteration.validation?.head && data.iteration.validation.head!=="R04"?<p>演练主线已推进至 R05，保留 R04 基线查阅。</p>:<>
              <p>从 R04 新建提案，单独保存草稿、发布记录与作业。</p>
              <button disabled={controller.busy} onClick={()=>switchTo()}><Plus/>新建提案</button></>}
            {data.iteration.proposals.map(id=><div key={id} className="ve-project-run">
              <button disabled={controller.busy} onClick={()=>switchTo(id)}><GitBranch/>{id}{id===data.iteration?.id && " · 当前提案"}</button>
            </div>)}
            {controller.error && <p role="alert">{controller.error}</p>}
          </>}
          <h2>运行归档</h2>
          {versions.filter(rev=>!linked||rev==="R04").map((rev) => {
            const run = data[rev];
            return <div className="ve-project-run" key={rev}>
              <strong><GitBranch />{label(byId(rev))}</strong>
              <p>{run ? "运行 " + run.run_id + " · 设计质量 " + mass(run) + " · 一阶 " + first(run) : "运行记录未附"}</p>
            </div>;
          })}
          {data.iteration?.result && <p>提案 R05 · 运行 {data.iteration.result.run_id}</p>}
          <p>基线由自动化测试模拟复核。查看数据不会采信结果。</p>
          {!isOffline && <div className="ve-project-sample">
            <h2>独立合成工作区</h2>
            <p>使用合成运行演练逐项采信、退回与门限重评。</p>
            <button onClick={() => open("verification")}>进入合成验证<ArrowUpRight /></button>
          </div>}
        </div>
      </div> : <div className="ve-guide">
        {linked && <><h2>修改加强筋并复算</h2><p>打开提案设计，将加强筋厚度从 4 mm 调到 5 mm，保存草稿，核对后再发布。进入提案 CAE，采用 R05，复查八个孔位并预检。逐项核对冻结输入后，可单独提交计算。项目中心可新建提案或重开历史提案。</p></>}
        <h2>从前端盖查到原运行</h2>
        <p>在 Flow 选中主线 R04 或提案 R05。双击前端盖设计查看对应修订，双击安装模态核对八孔固定和该次振型。点击「＋」可打开其他工作页。</p>
        <p>「版本对比」展示同一安装条件下的两版记录。设计质量和网格质量分别读取，振型仅表示相对形态。工程放行仍需独立参照与人工复核。</p>
        <h2>本地开发文档</h2>
        <p>将下方路径复制到 Windows 文件资源管理器打开。完整阅读器支持用 Ctrl + K 查找章节。</p>
        {["00-文档目录.html", "Vibe-Engineering-产品文档-v2.7.html",
          "产品文档源文件\\Vibe-Engineering-工程空间与工作页-v2.7.md",
          "产品文档源文件\\Vibe-Engineering-MVP开发计划-v2.7.md"].map((file) =>
          <code key={file}>{"E:\\VibeCAE\\vibe-engineering-docs\\docs\\" + file}</code>)}
        <button onClick={close}><ArrowLeft />回到当前工作页</button>
      </div>}
    </dialog>
  );
}

export function Workbench({ verification }: { verification: ReactNode }) {
  const requested = linked ? new URLSearchParams(location.search).get("view") : null;
  const initial = availablePages.find(p=>p===requested) || "flow";
  const [page, setPage] = useState<Page>(initial);
  const [level,setLevel]=useState(2);
  const [review,setReview]=useState(false);
  const [decisionTab,showDecision]=useState<{name:"验证总览"|"变更历史"|"质量预算";n:number}>({name:"验证总览",n:0});
  const [tabs, setTabs] = useState<Page[]>(initial==="flow" ? ["flow"] : ["flow",initial]);
  const [overlay, showOverlay] = useState<Overlay>();
  const [mode, setMode] = useState<Mode>("关系图");
  const [selected, setSelected] = useState(pageItem(initial) || project);
  const [graphNode,pickNode]=useState<GraphSelection>();
  const [agent, setAgent] = useState(() => innerWidth >= 1180);
  const [width, setWidth] = useState(() => Math.round(Math.max(300, Math.min(334, innerWidth * .218))));
  const [sidebar, setSidebar] = useState(() => innerWidth >= 960);
  const [toolsTree, showToolsTree] = useState(false);
  const [menu, showMenu] = useState(false);
  const [intent, setIntent] = useState<{id:string;target:Focus;seq:number}>();
  const sequence = useRef(0);
  const [dirty,markDirty]=useState(false);
  const confirmLeave=useRef<HTMLDialogElement>(null);
  const afterLeave=useRef<()=>void>(()=>{});
  const archive = useEvidence();
  const controller = useIteration();
  const validation = useValidation(controller,page);
  const state = controller.state && {...controller.state,validation:validation.data};
  const merged = !!state?.validation && state.validation.head!=="R04";
  const data:Evidence = {...archive.data,iteration:state};
  const busy = archive.busy || controller.busy || validation.busy;
  const retry = () => { archive.retry(); if (linked) void controller.sync(state?.id); };
  const cad = useSurface(controller,"cad",page==="CAD05");
  const cae = useSurface(controller,"cae",page==="R05");
  const tree = useBranches(), graph = useBranches(), table = useBranches();
  const home = page === "flow";
  const expanded = home ? sidebar : toolsTree;
  const toggle = () => home ? setSidebar(!sidebar) : showToolsTree(!toolsTree);
  function select(item: Item) {
    pickNode(undefined);
    setSelected(item);
    graph.reveal(item);
    table.reveal(item);
    tree.reveal(item);
  }
  function open(next: Page) {
    if (!availablePages.includes(next)) return;
    if(next==="decision" && page!=="decision")showDecision(old=>({name:"验证总览",n:old.n}));
    const item = pageItem(next);
    if (item && next !== "comparison") select(item);
    if (!tabs.includes(next)) setTabs([...tabs, next]);
    showOverlay(undefined);
    showMenu(false);
    setPage(next);
    if (linked) {
      const url=new URL(location.href);
      if (next==="flow") url.searchParams.delete("view");
      else url.searchParams.set("view",next);
      history.replaceState(null,"",url);
    }
    if (innerWidth < 960) { setSidebar(false); showToolsTree(false); }
    if (innerWidth < 900) setAgent(false);
  }
  function close(target: Page) {
    if (target==="CAD05" && dirty) {
      afterLeave.current=()=>closeTab(target);
      confirmLeave.current?.showModal();
      return;
    }
    closeTab(target);
  }
  function closeTab(target:Page) {
    if (target==="CAD05" || target==="R05") setIntent(undefined);
    if (page === target) open("flow");
    setTabs(tabs.filter((t) => t !== target));
  }
  function switchTo(id?:string) {
    if (id && id===state?.id) {open("flow");return;}
    async function changeProposal(){
      if (id ? await controller.sync(id) : await controller.create()) {
        setIntent(undefined);
        setMode("关系图");
        select(project);
        open(id?"flow":"CAD05");
      }
    }
    if (!dirty) {void changeProposal();return;}
    afterLeave.current=()=>void changeProposal();
    confirmLeave.current?.showModal();
  }
  useEffect(() => {
    function collapse() {
      if (innerWidth < 1180) setAgent(false);
      if (innerWidth < 960) { setSidebar(false); showToolsTree(false); }
    }
    window.addEventListener("resize", collapse);
    return () => window.removeEventListener("resize", collapse);
  }, []);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (e.ctrlKey && e.key.toLowerCase() === "j") {
        e.preventDefault();
        setAgent((v) => !v);
      }
      if (e.key === "Escape") showMenu(false);
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    document.querySelector('.ve-tabs [aria-selected="true"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [page]);
  function focus(target:Focus) {
    if (!state) return;
    setIntent({id:state.id,target,seq:++sequence.current});
    open(target==="ribs" || target==="holes" ? "CAD05" : "R05");
  }
  const showHistory=()=>{open("flow");setMode("阅读");};
  const hierarchy=(n:number)=>{setLevel(n);select(project);open("flow");setMode("关系图");};
  function go(target:"up"|"down"|"budget"|"history"|"review"|"CAD05"|"CAD04"|"R05"|"four"|"conditions"|"decision"|"comparison"){
    if(target==="up"||target==="down"){hierarchy(target==="up"?0:2);return;}
    if(target==="review"){
      if(state?.validation) setReview(true);
      else open("decision");
      return;
    }
    if(target==="budget"||target==="history"||target==="decision"){
      if(target==="history"&&!state?.release){showHistory();return;}
      open("decision");
      showDecision(old=>({name:target==="budget"?"质量预算":target==="history"?"变更历史":"验证总览",n:old.n+1}));
      return;
    }
    open(target);
  }
  function validationPage(p:ValidationPage) {
    const data=validation.data;
    if(!state?.release || !data || (p!=="decision" && !data.sources.eight)) {
      const target=!state?.release?"CAD05":!data?"flow":"R05";
      return <div className="mc-status" role="status">{validation.error || (!state?.release?"请先保存设计并发布提案 R05。":!data?"正在核对本次发布与工况…":"本轮复用同一 R05 的实体网格。请先完成八孔分析。")}
        {target!=="flow"?<button className="mc-outline" onClick={()=>open(target)}>{target==="CAD05"?"打开设计":"打开八孔分析"}</button>:
        validation.error && <button className="mc-outline" onClick={retry}>重新核对</button>}</div>;
    }
    const props:ValidationProps={...validation,data,page:p,open:to=>open(to==="Flow"?"flow":to),busy:validation.busy || controller.busy};
    return p==="decision"?<DecisionPage key={decisionTab.n} initialTab={decisionTab.name} {...props}/>:<ConditionPage {...props}/>;
  }
  const nav = { selected, data, select, open,focus,showHistory };
  const props=state ? {state,act:controller.act,busy:controller.busy || !!state.unverified,
    focusRequest:intent?.id===state.id ? intent:undefined,
    onHome:()=>open("flow"),onCAD:()=>open("CAD05"),onCAE:()=>open("R05"),onCompare:()=>open("comparison")} : null;
  if (linked && !state) return <div className="mc-status" role="status">{controller.error || "正在读取本机提案…"}
    {controller.error && <button onClick={()=>void controller.sync()}>重新读取</button>}</div>;
  const activeRev = home ? selected.rev : pageItem(page)?.rev;
  return (
    <div className="ve-app">
      <div className="ve-header">
        <div className="ve-brand"><svg width="28" height="24" viewBox="0 0 28 24" aria-hidden>
          <path fill="#2949cf" d="M0 1h7l7 12 7-12h7L15 24h-3z"/><path fill="#5c7aff" d="M9 1h10l-5 9zM21 1h7L15 24l-3-6z"/>
        </svg><span>Vibe Engineering</span></div>
        <button className="ve-center-button" aria-label="项目中心" onClick={() => { showMenu(false); showOverlay("projects"); }}>
          <LayoutGrid /><span>项目中心</span>
        </button>
        <div className="ve-tabs" role="tablist" aria-label="工作页">
          {tabs.map((target) => {
            const [name, Icon] = pages[target];
            return <div key={target} className="ve-tab" data-active={page === target}>
              <button role="tab" aria-selected={page === target} title={pathTitle(target)}
                onClick={() => open(target)}><Icon />{name}</button>
              {target !== "flow" && <button className="ve-close" aria-label={"关闭" + name} onClick={() => close(target)}><X /></button>}
            </div>;
          })}
        </div>
        <div className="ve-open" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) showMenu(false); }}>
          <button className="ve-add" aria-label="打开工作页" title="打开工作页" aria-expanded={menu} onClick={() => showMenu(!menu)}><Plus /></button>
          {menu && <div className="ve-menu">{availablePages.map((p) => {
            const [name, Icon] = pages[p];
            return <button key={p} onClick={() => open(p)}><Icon />{name}{page === p && <Check />}</button>;
          })}</div>}
        </div>
        <button className="ve-docs" aria-label="产品文档" onClick={() => showOverlay("guide")}><BookOpen /><span>产品文档</span></button>
        {state && page!=="verification" ? <button className="ve-branch" title="切换提案" onClick={()=>showOverlay("projects")}>
          <GitBranch/>{activeRev==="R04"?"基线 R04":state.validation?.decision.stage==="merged"?"演练主线 R05":"提案 · "+state.id}<ChevronDown/></button> :
        <div className="ve-branch"><GitBranch />{page === "verification" ? "合成样例" : activeRev === "R05" ? "提案 · R05" : page === "comparison" ? "R04 / R05" : "main"}</div>}
        {isOffline && !expanded && <small style={{ whiteSpace: "nowrap" }}>离线快照 · 只读</small>}
        <button className="ve-agent-btn" aria-label="Agent" title="Agent · Ctrl + J" aria-pressed={agent}
          onClick={() => setAgent(!agent)}><Sparkles /><span>Agent</span></button>
      </div>
      <div className="ve-body">
        <nav className="ve-nav" aria-label="工程导航" data-expanded={expanded}>
          {expanded && <div className="ve-project"><span className="ve-icon"><Boxes /></span>{linked?"电驱总成":"电机前端盖"}
            <button aria-label="收起工程树" onClick={toggle}><PanelLeft /></button></div>}
          {!expanded && <button title="展开工程树" aria-label="展开工程树" onClick={toggle}><PanelLeft /></button>}
          <button title="工程模型" aria-label="工程模型" aria-current={home ? "page" : undefined} onClick={() => open("flow")}><Network /><span>工程模型</span></button>
          {linked && <><button title="验证与评审" aria-label="验证与评审" aria-current={page==="decision"?"page":undefined} onClick={()=>go("decision")}>
            <LayoutGrid/><span>仪表板</span><small>{expanded?"验证总览":"评审"}</small></button>
            {expanded && <button title="评审合并" aria-label="评审合并" onClick={()=>go("review")}><CircleCheck/><span>评审合并</span><small>{state?.validation ? state.validation.decision.stage==="merged"?"已合入":state.validation.decision.blockers.length?state.validation.decision.blockers.length+" 项阻断":state.validation.decision.can_merge?"已批准":"待评审":"待发布"}</small></button>}
            {expanded && <ProductTree level={level} onLevel={hierarchy}/>}
            <button title="工况对照" aria-label="工况对照" aria-current={page==="conditions"?"page":undefined} onClick={()=>open("conditions")}><GitCompare/><span>工况对照</span>{!expanded&&<small>工况</small>}</button>
            {!expanded&&<button title="四孔固定" aria-label="四孔固定" aria-current={page==="four"?"page":undefined} onClick={()=>open("four")}><Activity/><small>四孔</small></button>}</>}
          {!isOffline && !linked && <button title="验证" aria-label="验证" aria-current={page === "verification" ? "page" : undefined}
            onClick={() => open("verification")}><CircleCheck /><span>验证</span>{expanded && <small>合成样例</small>}</button>}
          <button title="版本对比" aria-label="版本对比" aria-current={page === "comparison" ? "page" : undefined}
            onClick={() => open("comparison")}><GitCompare /><span>版本对比</span></button>
          {expanded && !linked && <Structure {...nav} tree={tree} select={(item) => { select(item); if (!home) open("flow"); }} />}
          {state && expanded && <button onClick={()=>go("history")}><History/><span>变更历史</span></button>}
          {state && expanded && <button onClick={()=>showOverlay("projects")}><GitBranch/><span>切换提案</span><small>{state.id}</small></button>}
          {!expanded && versions.map((rev) => <button key={rev} title={pages[rev][0]} aria-label={pages[rev][0]}
            aria-current={page === rev ? "page" : undefined} onClick={() => open(rev)}><Activity /><small>{linked && rev==="R05" ? "提案":rev}</small></button>)}
          {expanded && <div className="ve-host"><Monitor />{isOffline ? "离线快照 · 只读" : "本机工程"}<span>CE</span></div>}
        </nav>
        <div className="ve-center">
          <div className="ve-page ve-flow" hidden={!home}>
            <div className="ve-toolbar">
              <div className="pg-crumbs"><button aria-label="切换工程树" onClick={toggle}><PanelLeft /></button>
                {linked && level>0 && <><button onClick={()=>hierarchy(level-1)}>{level===2?"壳体组件":"电驱总成"}</button><ChevronRight/></>}
                <strong>{!linked?"电机前端盖":["电驱总成","壳体组件","前端盖"][level]}</strong></div>
              <div className="ve-modes">
                {([["关系图", Network], ["表格", Table2], ["阅读", BookOpen]] as const).map(([name, Icon]) =>
                  <button key={name} aria-pressed={mode === name} onClick={() => setMode(name)}><Icon />{name}</button>)}
              </div>
              <div>
                <button title="刷新对比数据" aria-label="刷新对比数据" disabled={busy} onClick={retry}><RefreshCw /></button>
                {state && !merged && <button className="ve-create" disabled={busy} title="从主线 R04 建立独立提案" onClick={()=>switchTo()}><Plus/>新建提案</button>}
                {state && graphNode && mode==="关系图" ? <button className="ve-launch" onClick={()=>go(graphNode.to)}><ArrowUpRight/>打开{graphNode.name}</button> :
                 state && selected===project ? <button className="ve-launch" onClick={()=>open(state.release?"R05":"CAD05")}><ArrowUpRight/>{state.release ? "进入 CAE" : state.draft ? "查看草稿" : "编辑参数"}</button> :
                <button className="ve-launch" onClick={() => open(selected.target)}><ArrowUpRight />{selected.kind === "分析" ? "打开分析" : selected.kind === "设计" ? "打开设计" : "对比版本"}</button>}
              </div>
            </div>
            {(controller.error || state?.unverified || validation.error) && <div role="alert">{controller.error || state?.error || validation.error}</div>}
            <div hidden={mode !== "关系图"} className="ve-scene">{state?<ProjectGraph state={state} level={level}
              selected={graphNode?.id??selected.id} focus={n=>{select(items.find(item=>item.id===n.id)??project);pickNode(n)}}
              go={go}/>:<Graph nav={nav} tree={graph} active={home && mode === "关系图"} />}</div>
            <div hidden={mode !== "表格"} className="ve-scene"><Hierarchy nav={nav} tree={table} /></div>
            <div hidden={mode !== "阅读"} className="ve-scene"><Reference {...nav} /></div>
          </div>
          {tabs.map((p) => p === "flow" ? null : (
            <div key={p+(state?.id || "")} className={"ve-page " + (p === "verification" ? "ve-verification" : "ve-tool")} hidden={page !== p}>
              {isValidation(p)? validationPage(p) : props && p==="CAD05" ? <DesignEditor {...props} {...cad} onDirtyChange={markDirty}/> :
               props && p==="R05" ? <RecomputePage {...props} {...cae}/> :
               props && p==="comparison" ? <IterationComparison {...props} model={null} error={controller.error}/> :
               p === "verification" ? verification : p === "CAD04" || p === "CAD05" ?
                <DesignPage revision={p === "CAD04" ? "R04" : "R05"} onHome={() => open("flow")} onOpen={open} /> :
                <ModalComparison view={p} onOpen={open} onHome={() => open("flow")} onCAD={(rev: Rev) => open(design(rev))} />}
            </div>
          ))}
        </div>
        {(agent || linked) && <div hidden={!agent} style={agent?{display:"contents"}:undefined}><Agent nav={nav} page={page} node={home && mode==="关系图"?graphNode:undefined} width={width} resize={(n) => setWidth(Math.max(270, Math.min(480, n)))} close={() => setAgent(false)} /></div>}
      </div>
      {overlay && <LocalWindow mode={overlay} data={data} controller={controller} switchTo={switchTo} close={() => showOverlay(undefined)} open={open} />}
      {review && validation.data && <FlowReview {...validation} data={validation.data} page="decision"
        open={to=>open(to==="Flow"?"flow":to)} onClose={()=>setReview(false)}/>}
      {linked && <dialog ref={confirmLeave} className="dcx-dialog" aria-label="未保存的设计参数">
        <h2>放弃未保存的参数修改？</h2>
        <p>5 mm 的修改尚未保存为草稿。回到 CAD 可先保存，主线 R04 不受影响。</p>
        <div className="dcx-dialog-actions"><button className="mc-outline" onClick={()=>{confirmLeave.current?.close(); open("CAD05");}}>返回编辑</button>
          <button className="dcx-danger" onClick={()=>{confirmLeave.current?.close(); afterLeave.current();}}>放弃并继续</button></div>
      </dialog>}
    </div>
  );
}
