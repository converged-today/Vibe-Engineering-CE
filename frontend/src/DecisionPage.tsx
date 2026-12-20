import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft, ArrowRight, Box, ChartColumn, CheckCircle2, ChevronDown, ChevronRight,
  CircleAlert, ClipboardCheck, FileSearch, GitMerge, History, Layers, ListChecks,
  Pencil, Scale, ShieldAlert, Target, X,
} from "lucide-react";
import type { ValidationProps } from "./validation";
import type { Model } from "./modalData";
import { useCamera } from "./ModalAnalysis";
import ModalViewport from "./ModalViewport";
import "./decisionPage.css";

type Data = ValidationProps["data"];
type Snapshot = Pick<Data, "sources" | "decision">;
type EventRecord = Data["events"][number];
const cases = ["eight", "four"] as const;
type Case = typeof cases[number];
type Metric = Snapshot["decision"]["metrics"][Case];
type Tab = "验证总览" | "质量预算" | "变更历史";
type PageProps = ValidationProps & {initialTab?: Tab};
type ReviewAction = "approve" | "return_review" | "merge";
type Action = "policy" | "accept" | "return_metric" | ReviewAction;
type Overlay = Exclude<Action, ReviewAction> | "review" | "evidence" | "mass";
const names = { eight: "八孔固定", four: "四孔固定" };
const stages = { open: "待评审", returned: "已退回", approved: "已批准", merged: "已合入" };
const statuses = { missing: "待验证", candidate: "待采信", returned: "已退回", passed: "达标", failed: "未达标" };
const actions: Record<Action, string> = {
  policy: "修改判据", accept: "采信一阶频率", return_metric: "退回指标",
  approve: "批准提案", return_review: "退回提案", merge: "合入主线",
};
const caption = (key: string) => Object.hasOwn(actions, key) ? actions[key as Action] : key;
const date = (s: string) => Number.isNaN(Date.parse(s)) ? s : new Date(s).toLocaleString("zh-CN", {hour12:false});
const present = (n: unknown): n is number => typeof n === "number" && Number.isFinite(n);
function number(n: number | null, unit: string, signed = false) {
  if (!present(n)) return "—";
  const rounded = Number(n.toFixed(6));
  const value = rounded === 0 && n !== 0 ? n : rounded;
  return (signed && value > 0 ? "+" : "") + String(value).replace(/^-/, "−") + " " + unit;
}
const hz = (n: number | null, signed = false) => number(n, "Hz", signed);
const kg = (n: number | null, signed = false) => number(n, "kg", signed);
const accepted = (metric: Metric) => metric.status === "passed" || metric.status === "failed";
const verdict = (margin: number | null) => !present(margin) ? "missing" : margin >= 0 ? "passed" : "failed";
const simulated = ({decision, sources}: Snapshot) =>
  decision.simulated || cases.some(key => sources[key]?.simulated);
function Status({ status }: { status: Metric["status"] }) {
  return <span className="vd-status" data-status={status}>{statuses[status]}</span>;
}
function Detail({ label, children }: { label: string; children: ReactNode }) {
  return <div className="vd-detail"><span>{label}</span><span>{children}</span></div>;
}
function Revision({ id }: { id: string }) {
  const [expanded, expand] = useState(false);
  if (!id.startsWith("r-")) return <>{id}</>;
  return <span className="vd-revision">
    <button title={id} aria-expanded={expanded} onClick={() => expand(!expanded)}>
      R05{expanded ? <ChevronDown/> : <ChevronRight/>}
    </button>
    {expanded && <code>{id}</code>}
  </span>;
}
function Digest({ label, value }: { label: string; value: string }) {
  return <div className="vd-digest">{label}<code>{value || "摘要未附"}</code></div>;
}
function Dialog({ title, children, footer, close, busy }: {
  title: string; children: ReactNode; footer?: ReactNode; close: () => void; busy: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className="vd-dialog" aria-labelledby={id}
    onCancel={e => { e.preventDefault(); if (!busy) close(); }}>
    <div className="vd-dialog-head"><strong id={id}>{title}</strong>
      <button className="vd-icon" aria-label="关闭" disabled={busy} onClick={close}><X/></button>
    </div>
    <div className="vd-content">{children}</div>
    {footer && <div className="vd-dialog-foot">{footer}</div>}
  </dialog>;
}

function MassSource({ snapshot }: { snapshot: Snapshot }) {
  const { sources: s, decision: { mass: m } } = snapshot;
  return <>
    <Detail label="设计基线">{s.base_id} · {kg(s.base_mass_kg)}</Detail>
    <Detail label="提案发布件">{s.release_id}</Detail>
    <Detail label="设计材料版本">{s.material_revision}</Detail>
    <Detail label="前端盖设计质量">{kg(m.part_kg)}</Detail>
    <Detail label="其余部件 · 文档样例合计">{kg(m.others_kg)}</Detail>
    <Detail label="总成质量">{kg(m.total_kg)}</Detail>
    <p className="vd-note">按装配位置计重，前端盖只计一次。其余部件采用 PRD §2.1 的样例合计，未附逐件明细。CAE 网格质量不参与设计预算。</p>
    <Digest label="原生件 SHA-256" value={s.native_sha256}/>
    <Digest label="STEP SHA-256" value={s.step_sha256}/>
  </>;
}

function ModePreview({ model }: { model: Model }) {
  const camera = useCamera();
  const [mode, select] = useState(1);
  return <>
    <pre className="vd-frequency">{model.fields.map(f => "第 " + f.mode + " 阶    " + f.dat_hz + " Hz").join("\n")}</pre>
    <div className="vd-modes">{model.fields.map(f =>
      <button key={f.mode} aria-pressed={mode === f.mode} onClick={() => select(f.mode)}>第{f.mode}阶</button>)}</div>
    <div className="vd-preview"><ModalViewport model={model} mode={mode} {...camera.view}/></div>
    <small>归一化振型 · 仅供形态核对。切换阶次不会更改一阶频率的判定。</small>
  </>;
}

function Evidence({ snapshot, condition, model }: { snapshot: Snapshot; condition: Case; model: Model | null }) {
  const { sources, decision } = snapshot;
  const source = sources[condition];
  const metric = decision.metrics[condition];
  if (!source) return <p className="vd-note">当时未附本工况的运行记录。</p>;
  const matched = model && model.run === source.run_id && model.revision === "R05" &&
    model.hashes?.["review.json"] === source.review_sha256 &&
    model.hashes["R05.inp"] === source.inp_sha256 &&
    model.hashes["R05.step"] === sources.step_sha256 && model.simulated === source.simulated &&
    model.fields.length === 6 && model.fields.every((f,i) => f.mode === i+1) &&
    Number(model.fields[0].dat_hz) === source.hz;
  return <>
    <Detail label="提案 / 工况">{sources.proposal_id} · {names[condition]}</Detail>
    <Detail label="发布件">{sources.release_id}</Detail>
    <Detail label="运行号">{source.run_id}</Detail>
    <Detail label="指标 / 判据">一阶固有频率 ≥ {hz(decision.limit_hz)}</Detail>
    <Detail label="运行读数">{hz(source.hz)}</Detail>
    <Detail label="当时判定"><Status status={metric.status}/></Detail>
    <Detail label="复核来源">{source.simulated ? "模拟复核 · 仅限隔离演练" : "人工复核"}</Detail>
    <Digest label="复核输入 SHA-256" value={source.review_sha256}/>
    <Digest label="求解文件 SHA-256" value={source.inp_sha256}/>
    {matched ? <ModePreview model={model}/> :
      <p className="vd-note">未附与该运行及其输入匹配的六阶场。仅展示本条记录中的一阶读数与摘要。</p>}
  </>;
}

function ReviewSummary({ snapshot, head, compact, verify }: {
  snapshot: Snapshot; head?: string; compact?: boolean; verify?: () => void;
}) {
  const { decision: d, sources: s } = snapshot;
  return <>
    <Detail label="当前基线 → 演练主线">{s.base_id} → R05 · {s.proposal_id}</Detail>
    {head && (!compact || head !== s.base_id) && <Detail label="主线当前版本"><Revision id={head}/></Detail>}
    <Detail label="前端盖质量">{kg(d.mass.part_kg)} <Status status={verdict(d.mass.part_margin_kg)}/></Detail>
    <Detail label="其余部件 · 文档样例合计">{kg(d.mass.others_kg)}</Detail>
    <Detail label="总成预算">{kg(d.mass.total_kg)} <Status status={verdict(d.mass.total_margin_kg)}/></Detail>
    {cases.map(key => {
      const metric = d.metrics[key];
      return <Detail key={key} label={names[key] + (metric.required ? " · 必验" : " · 参考")}>
        {hz(metric.value_hz)} <Status status={metric.status}/>
      </Detail>;
    })}
    {compact ? <Detail label={"一阶下限 ≥ " + hz(d.limit_hz)}>评审状态 · {stages[d.stage]}</Detail> :
      <><Detail label="一阶下限">≥ {hz(d.limit_hz)}</Detail><Detail label="评审状态">{stages[d.stage]}</Detail></>}
    {!!d.blockers.length && <div className="vd-blockers">
      <ul>{d.blockers.map((text,i) => <li key={i}>{text}</li>)}</ul>
      {verify && <button className="vd-link" onClick={verify}>去验证<ArrowRight/></button>}
    </div>}
  </>;
}

function Budget({ data, inspect, cad }: { data: Data; inspect: () => void; cad: () => void }) {
  const { decision: { mass: m }, sources: s } = data;
  const complete = present(m.total_kg) && present(m.part_kg) && present(m.others_kg);
  return <>
    <div className="vd-subhead"><Scale/><strong>总成质量预算</strong>
      <span className="vd-spacer"/><button onClick={inspect}><FileSearch/>查看来源</button>
    </div>
    <div className="vd-scroll">
      <table aria-label="质量预算明细">
        <thead><tr><th>装配位置</th><th>来源</th><th>质量上限</th><th>设计质量</th><th>余量</th><th>状态</th></tr></thead>
        <tbody>
          <tr className="vd-total"><td><Layers/>总成</td><td>按位置汇总</td><td>≤ {kg(m.total_limit_kg)}</td>
            <td>{complete ? kg(m.total_kg) : "—"}</td><td>{complete ? kg(m.total_margin_kg,true) : "—"}</td>
            <td>{complete ? <Status status={verdict(m.total_margin_kg)}/> : "汇总不完整"}</td></tr>
          <tr><td className="vd-nested"><Box/>前端盖</td><td><button className="vd-link" onClick={inspect}>CAD R05</button></td>
            <td>≤ {kg(m.part_limit_kg)}</td><td>{kg(m.part_kg)}</td><td>{kg(m.part_margin_kg,true)}</td>
            <td><Status status={verdict(m.part_margin_kg)}/></td></tr>
          <tr><td className="vd-nested">其余部件合计</td><td>文档样例合计</td><td>—</td><td>{kg(m.others_kg)}</td>
            <td>—</td><td>{present(m.others_kg) ? "未附分项" : "缺少质量"}</td></tr>
        </tbody>
      </table>
    </div>
    <div className="vd-section">
      <h3>前端盖 · 设计变更</h3>
      <Detail label="基线 R04">{kg(s.base_mass_kg)}</Detail>
      <Detail label="提案 R05">{kg(s.mass_kg)}</Detail>
      <Detail label="质量变化">{present(s.mass_kg) && present(s.base_mass_kg) ? kg(s.mass_kg-s.base_mass_kg,true) : "—"}</Detail>
      <Detail label="材料版本">{s.material_revision}</Detail>
      <p className="vd-note">设计质量按已发布的 CAD 修订计入。八孔和四孔共用同一前端盖，分析次数不增加总重。</p>
      <button className="vd-link" onClick={cad}>查看提案设计<ArrowRight/></button>
    </div>
  </>;
}

function Timeline({ events, inspect }: {
  events: EventRecord[]; inspect: (item: EventRecord, condition?: Case) => void;
}) {
  const [selected, select] = useState<number>();
  const list = events.slice().reverse();
  const event = list.find(e => e.seq === selected) ?? list[0];
  if (!event) return <div className="vd-section">暂无评审记录。后续判据和评审操作将保留当时的来源与结论。</div>;
  return <div className="vd-split">
    <div className="vd-scroll">
      <table aria-label="变更历史">
        <thead><tr><th>操作</th><th>记录时间</th><th>评审状态</th></tr></thead>
        <tbody>{list.map(e => <tr key={e.seq} aria-selected={e.seq === event.seq} onClick={() => select(e.seq)}>
          <td><button className="vd-link" onClick={() => select(e.seq)}>#{e.seq}　{caption(e.action)}</button></td>
          <td>{date(e.time)}</td><td>{stages[e.decision.stage]}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <div className="vd-inspect" key={event.seq}>
      <div className="vd-kicker"><History/>历史快照 · 只读</div>
      <h2>#{event.seq}　{caption(event.action)}</h2>
      <small>{date(event.time)}</small>
      {event.activity ? <>
        <Detail label={event.activity.source==="automation"?"自动化演练":"本机账户"}>{event.activity.actor}</Detail>
        <Detail label="验证版本">v{event.activity.before} → v{event.activity.after}</Detail>
        {event.activity.metric && <Detail label="指标">一阶固有频率 · {event.activity.unit}</Detail>}
      </> : <Detail label="操作来源">记录未附</Detail>}
      {simulated(event) && <p className="vd-note">隔离演练 · 模拟复核</p>}
      {typeof event.args.reason === "string" && event.args.reason && <p className="vd-note">{event.args.reason}</p>}
      {typeof event.args.run_id === "string" && <Detail label="操作运行">{event.args.run_id}</Detail>}
      <ReviewSummary snapshot={event}/>
      <h3>当时的证据</h3>
      {cases.map(c => <div key={c}>
        {event.sources[c] ? <button className="vd-link" onClick={() => inspect(event,c)}>
          <ChartColumn/>{names[c]} · {event.sources[c].run_id}<ArrowRight/></button> :
          <Detail label={names[c]}>未附运行</Detail>}
      </div>)}
      <button className="vd-link" onClick={() => inspect(event)}><Scale/>当时的质量来源<ArrowRight/></button>
    </div>
  </div>;
}

function canRecord(data: Data, key: Case) {
  const item = data.decision.metrics[key], source = data.sources[key];
  return data.decision.stage !== "merged" && !!source && source.run_id === item.run_id &&
    present(source.hz) && item.status === "candidate";
}

function Overview({ data, open, choose, selected, show, busy, locked }: Pick<ValidationProps,"data"|"open"|"busy"> & {
  selected: Case; choose: (key: Case) => void; show: (type: Overlay, condition?: Case) => void; locked: boolean;
}) {
  const [expanded, expand] = useState(true);
  const { decision: d, sources: s } = data;
  const m = d.mass, metric = d.metrics[selected], source = s[selected];
  const worst = d.worst && d.metrics[d.worst];
  const passed = cases.filter(c => d.metrics[c].required).every(c => d.metrics[c].status === "passed");
  const frequency = (key: Case) => {
    const value = d.metrics[key], run = s[key];
    return <tr key={key} aria-selected={key === selected} onClick={() => choose(key)}>
      <td className="vd-nested"><button className="vd-item" onClick={() => choose(key)}><ChartColumn/>{names[key]}</button></td>
      <td>{value.required ? "必验" : "参考"}</td><td>≥ {hz(d.limit_hz)}</td>
      <td>{hz(value.value_hz)}</td><td>{hz(value.margin_hz,true)}</td>
      <td><Status status={value.status}/></td>
      <td>{run ? <button className="vd-link" onClick={() => show("evidence",key)}>{run.run_id}</button> : "—"}</td>
    </tr>;
  };
  return <div className="vd-split">
    <div className="vd-main">
      <div className="vd-subhead"><ListChecks/><strong>必验与参考</strong><span className="vd-spacer"/>
        {!locked && <button disabled={busy} onClick={() => show("policy")}><Pencil/>修改判据</button>}
        <button onClick={() => open("conditions")}>对比工况<ArrowRight/></button>
      </div>
      <div className="vd-scroll">
        <table aria-label="验证总览">
          <thead><tr><th>名称</th><th>类型</th><th>目标</th><th>当前值</th><th>余量</th><th>状态</th><th>来源</th></tr></thead>
          <tbody>
            <tr><td><Box/>前端盖质量</td><td>需求</td><td>≤ {kg(m.part_limit_kg)}</td>
              <td>{kg(m.part_kg)}</td><td>{kg(m.part_margin_kg,true)}</td><td><Status status={verdict(m.part_margin_kg)}/></td>
              <td><button className="vd-link" onClick={() => show("mass")}>CAD R05</button></td></tr>
            <tr><td><Scale/>总成预算</td><td>需求</td><td>≤ {kg(m.total_limit_kg)}</td>
              <td>{kg(m.total_kg)}</td><td>{kg(m.total_margin_kg,true)}</td><td>{present(m.total_kg) ?
                <Status status={verdict(m.total_margin_kg)}/> : "汇总不完整"}</td>
              <td><button className="vd-link" onClick={() => show("mass")}>装配汇总</button></td></tr>
            <tr className="vd-total"><td><button className="vd-item" aria-expanded={expanded} onClick={() => expand(!expanded)}>
              {expanded ? <ChevronDown/> : <ChevronRight/>}一阶固有频率</button></td>
              <td>需求</td><td>≥ {hz(d.limit_hz)}</td>
              <td>{hz(worst?.value_hz ?? null)}</td><td>{hz(worst?.margin_hz ?? null,true)}</td>
              <td><Status status={passed ? "passed" : cases.some(c => d.metrics[c].required && d.metrics[c].status === "failed") ? "failed" : "missing"}/></td>
              <td>{d.worst ? names[d.worst] : "—"}</td></tr>
            {expanded && cases.map(frequency)}
          </tbody>
        </table>
      </div>
      <div className="vd-section">
        <h3>{d.blockers.length ? <CircleAlert/> : <CheckCircle2/>}合入检查
          <span className="vd-spacer"/><small>{stages[d.stage]}</small></h3>
        <Detail label="设计版本">基线 R04 → 提案 R05</Detail>
        <Detail label="主线当前版本"><Revision id={data.head}/></Detail>
        {d.blockers.length ? <ul className="vd-blockers">{d.blockers.map((b,i) => <li key={i}>{b}</li>)}</ul> :
          <p className="vd-note">{d.stage === "merged" ? "本提案已合入，可在变更历史中查看当时的判定。" :
            locked ? "离线查阅仅显示导出时的评审状态。" :
            d.can_merge ? "已批准，合入前需再次核对主线版本。" : "当前没有阻断项。批准与合入需要分别确认。"}</p>}
      </div>
    </div>
    <div className="vd-inspect" key={selected}>
      <div className="vd-kicker"><Target/>需求 · {metric.required ? "必验" : "参考"}</div>
      <h2>一阶固有频率</h2>
      <small>前端盖 / {names[selected]}</small>
      <div className="vd-switch">{cases.map(c => <button key={c} aria-pressed={c === selected}
        onClick={() => choose(c)}>{names[c]}</button>)}</div>
      <Detail label="目标">≥ {hz(d.limit_hz)}</Detail>
      <Detail label="当前值">{hz(metric.value_hz)}</Detail>
      <Detail label="余量">{hz(metric.margin_hz,true)}</Detail>
      <Detail label="状态"><Status status={metric.status}/></Detail>
      <h3>{source && metric.status === "candidate" ? "候选证据" : "运行证据"}</h3>
      {source ? <>
        <Detail label={metric.status === "candidate" ? "候选值" : "运行读数"}>{hz(source.hz)}</Detail>
        <button className="vd-link" onClick={() => show("evidence")}><FileSearch/>查看证据 {source.run_id}<ArrowRight/></button>
        {source.simulated && <p className="vd-note">模拟复核，仅限演练。不能用于正式工程采信。</p>}
        {!locked && canRecord(data,selected) && <div className="vd-actions">
          <button className="vd-primary" disabled={busy} onClick={() => show("accept")}>
            {source.simulated ? "演练采信一阶频率" : "采信一阶频率"}</button>
          <button disabled={busy} onClick={() => show("return_metric")}>退回指标</button>
        </div>}
      </> : <p className="vd-note">该工况暂无可用运行，当前值和余量留空。</p>}
      <button className="vd-link" onClick={() => open(selected === "four" ? "four" : "R05")}>
        进入{names[selected]}分析<ArrowRight/></button>
    </div>
  </div>;
}

function PolicyPreview({ data, limit, required }: { data: Data; limit: number; required: boolean }) {
  return <div className="vd-policy">
    <strong>拟定判据下的余量</strong>
    {cases.map(key => {
      const item = data.decision.metrics[key], source = data.sources[key];
      const candidate = item.status === "candidate";
      const value = candidate ? source?.hz : item.value_hz;
      const role = key === "eight" || required ? "必验" : "参考";
      return <Detail key={key} label={names[key] + " · " + role}>
        {present(value) && present(limit) && limit >= 0 ?
          <>{candidate ? "候选" : "已采信"} {hz(value)}　{hz(value-limit,true)}</> :
          accepted(item) || candidate ? "—" : statuses[item.status]}
      </Detail>;
    })}
    <small>候选不计入正式值。调整判据只追加判定，不启动计算。</small>
  </div>;
}

function Confirm({ action, condition, close, data, busy, error, act }: {
  action: Action; condition?: Case; close: () => void;
} & Pick<ValidationProps, "data" | "act" | "busy" | "error">) {
  const { decision: d, sources } = data;
  const source = condition && sources[condition];
  const [reason, write] = useState("");
  const [limit, edit] = useState(String(d.limit_hz));
  const [required, requireFour] = useState(d.four_required);
  const [sending, setSending] = useState(false);
  const [failure, fail] = useState("");
  const lock = useRef(false);
  const policy = action === "policy";
  const metric = action === "accept" || action === "return_metric";
  const needsReason = action === "return_metric" || action === "return_review";
  const proposed = limit.trim() ? Number(limit) : NaN;
  const valid = present(proposed) && proposed >= 0;
  const disabled = busy || sending || d.stage === "merged" || (needsReason && !reason.trim()) ||
    (metric && (!condition || !canRecord(data,condition))) || (action === "merge" && !d.can_merge) ||
    (action === "approve" && !d.can_approve) ||
    (policy && (!valid || (proposed === d.limit_hz && required === d.four_required)));
  async function submit() {
    if (lock.current || disabled) return;
    const args = policy ? { limit_hz: proposed, four_required: required } :
      metric ? { condition, run_id: source!.run_id, reason: reason.trim() } : { reason: reason.trim() };
    lock.current = true;
    setSending(true);
    fail("");
    try {
      await act(action,args);
      // 仅在控制器回读到新版本时卸载确认窗，错误时保留已填意见。
    } catch (e) {
      fail(e instanceof Error ? e.message : "未能保存本次操作。请刷新核对提案。");
    } finally {
      lock.current = false;
      setSending(false);
    }
  }
  const training = simulated(data);
  return <Dialog title={actions[action] + " · " + data.id} close={close} busy={busy || sending} footer={<>
    <button disabled={busy || sending} onClick={close}>取消</button>
    <button className="vd-primary" disabled={!!disabled} onClick={() => void submit()}>
      {sending ? "正在保存…" : "确认" + actions[action]}</button>
  </>}>
    {training && <p className="vd-notice"><ShieldAlert/>隔离演练 · 模拟复核仅用于演练，不产生正式工程采信或放行。</p>}
    {policy ? <>
      <label className="vd-field">一阶频率下限 (Hz)
        <input type="number" step="any" min="0" value={limit} onChange={e => edit(e.target.value)}/>
      </label>
      {!valid && <p role="alert">请输入非负且有限的频率下限。</p>}
      <label className="vd-check"><input type="checkbox" checked={required} onChange={e => requireFour(e.target.checked)}/>
        四孔固定列为必验</label>
      <PolicyPreview data={data} limit={proposed} required={required}/>
    </> : <>
      {metric && condition && source ? <>
        <Detail label="指标">{names[condition]} · 一阶固有频率</Detail>
        <Detail label="提案发布件">{sources.release_id}</Detail>
        <Detail label="来源运行">{source.run_id}</Detail>
        <Detail label="候选值">{hz(source.hz)}</Detail>
        <Detail label="判据">≥ {hz(d.limit_hz)}</Detail>
        <Detail label="采信后余量">{hz(source.hz - d.limit_hz,true)}</Detail>
        <Digest label="复核输入 SHA-256" value={source.review_sha256}/>
        <Digest label="求解文件 SHA-256" value={source.inp_sha256}/>
        <p className="vd-note">{action === "accept" ?
          source.hz < d.limit_hz ? "该读数低于下限。采信后将保留这次运行并判为未达标。" :
            "仅采信该运行的一阶频率。其他工况与阶次不受影响。" :
          "退回本条候选，保留原始运行和本次说明。"}</p>
      </> : <>
        <ReviewSummary snapshot={data} head={data.head}/>
        <Detail label="发布件"><Revision id={sources.release_id}/></Detail>
        <p className="vd-note">{action === "merge" ? "确认后仅更新演练主线，提案转为只读，保留历史判定与来源运行。" :
          action === "approve" ? "批准当前版本后仍需单独确认合入。" : "退回提案并保留已有证据与意见。"}不修改已发布总成。</p>
      </>}
      <label className="vd-field">{needsReason ? "退回理由（必填）" : "说明（选填）"}
        <textarea value={reason} required={needsReason} onChange={e => write(e.target.value)}/></label>
    </>}
    {d.stage === "approved" && action !== "merge" && <p className="vd-notice">该操作将使当前批准失效。</p>}
    {(failure || error) && <p role="alert">{failure || error}</p>}
  </Dialog>;
}

type ReviewProps = Pick<ValidationProps, "data" | "act" | "busy" | "error" | "readOnly"> & {
  onClose: () => void;
  verify: () => void;
};

function ReviewDialog({ data, busy, error, readOnly, act, onClose, verify }: ReviewProps) {
  const { decision: d } = data;
  const locked = !!readOnly || d.stage === "merged";
  const [pending, setPending] = useState<{action: ReviewAction; version: number}>();
  const request = (action: ReviewAction) => setPending({action,version:data.version});
  const needsEvidence = cases.some(key => d.metrics[key].required && !accepted(d.metrics[key]));
  // 当前提案更新后，不能用旧版本中打开的确认窗提交。
  const stale = pending && pending.version !== data.version;
  useEffect(() => {
    if (stale) onClose();
  }, [stale,onClose]);
  if (stale) return null;
  if (pending && !locked) return <Confirm action={pending.action}
    close={onClose} {...{data,busy,error,act}}/>;
  return <Dialog title="评审合并" busy={false} close={onClose} footer={<>
    <button onClick={onClose}>{locked ? "关闭" : "取消"}</button>
    {!locked && <>
      <button disabled={busy} onClick={() => request("return_review")}>退回提案</button>
      {d.stage === "approved" ?
        <button className="vd-primary" disabled={busy || !d.can_merge} onClick={() => request("merge")}><GitMerge/>合入主线</button> :
        <button className="vd-primary" disabled={busy || !d.can_approve} onClick={() => request("approve")}>批准提案</button>}
    </>}
  </>}>
    {readOnly && <p className="vd-note">离线查阅 · 导出时的评审记录</p>}
    <div className="vd-review">
      <ReviewSummary compact snapshot={data} head={data.head} verify={needsEvidence ? verify : undefined}/>
      {!d.blockers.length && <p className="vd-passed">
        {d.stage === "merged" ? "已合入演练主线，保留运行历史。" :
          d.can_merge ? "必验条件已满足，已批准。合入后保留运行历史。" :
          "必验条件已满足。批准与合入需分别确认。"}</p>}
      <small>{simulated(data) ? "隔离演练 · 模拟复核仅供演练，" : "仅更新演练记录，"}不修改已发布总成。</small>
    </div>
  </Dialog>;
}

export function FlowReview({ onClose, open, ...props }: ValidationProps & {onClose: () => void}) {
  return <div className="vd-page vd-flow-review">
    <ReviewDialog key={props.data.id + (props.readOnly ? "-offline" : "-online")} {...props}
      onClose={onClose} verify={() => { onClose(); open("decision"); }}/>
  </div>;
}

export default function DecisionPage(props: PageProps) {
  return <DecisionWorkspace key={props.data.id + (props.readOnly ? "-offline" : "-online")} {...props}/>;
}

function DecisionWorkspace({ data, open, eight, four, busy, error, act, readOnly, initialTab = "验证总览" }: PageProps) {
  const { decision: d } = data;
  const [tab, switchTo] = useState<Tab>(initialTab);
  const [selected, choose] = useState<Case>("eight");
  const [dialog, setDialog] = useState<{ type: Overlay; key: Case; event?: EventRecord; version: number }>();
  useEffect(() => {
    switchTo(initialTab);
    setDialog(undefined);
  }, [initialTab]);
  const show = (type: Overlay, key = selected, event?: EventRecord) =>
    setDialog({ type, key, event, version: data.version });
  const close = () => setDialog(undefined);
  const modal = dialog?.version === data.version ? dialog : undefined;
  const snapshot = modal?.event ?? data;
  const locked = !!readOnly || d.stage === "merged";
  const training = simulated(data);
  return <div className="vd-page">
    <div className="vd-toolbar">
      <button className="vd-link" onClick={() => open("Flow")}><ArrowLeft/>返回提案</button>
      <strong>前端盖</strong><ChevronRight/><span title={data.id}>{data.id}</span>
      <div className="vd-tabs">
        <button aria-pressed={tab === "验证总览"} onClick={() => switchTo("验证总览")}><ListChecks/>验证总览</button>
        <button aria-pressed={tab === "质量预算"} onClick={() => switchTo("质量预算")}><Scale/>质量预算</button>
        <button aria-pressed={tab === "变更历史"} onClick={() => switchTo("变更历史")}><History/>变更历史</button>
      </div>
      <button className="vd-primary" onClick={() => show("review")}><ClipboardCheck/>{locked ? "查看评审" : "评审与合入"}</button>
    </div>
    {readOnly && <div className="vd-offline"><FileSearch/>离线查阅 · 仅显示导出时的记录，所有操作只读。</div>}
    {training && <div className="vd-training"><ShieldAlert/>隔离演练 · 模拟复核记录仅限演练，不作为真实工程采信或放行依据。</div>}
    {error && <div role="alert" className="vd-error">{error}</div>}
    <div className="vd-body" key={tab}>
      {tab === "验证总览" ? <Overview {...{data,open,busy,selected,choose,show,locked}}/> :
        tab === "质量预算" ? <Budget data={data} inspect={() => show("mass")} cad={() => open("CAD05")}/> :
          <Timeline events={data.events} inspect={(item,key) => show(key ? "evidence" : "mass",key,item)}/>}
    </div>
    {modal && (modal.type === "evidence" || modal.type === "mass" ?
      <Dialog title={(modal.event ? "历史 #" + modal.event.seq + " · " : "") +
        (modal.type === "mass" ? "质量来源" : names[modal.key] + " · 运行证据")} busy={false} close={close}>
        {modal.type === "mass" ? <MassSource snapshot={snapshot}/> :
          <Evidence snapshot={snapshot} condition={modal.key} model={modal.key === "eight" ? eight : four}/>}
      </Dialog> : modal.type === "review" ?
      <ReviewDialog {...{data,busy,error,act,readOnly}} onClose={close} verify={() => {
        close();
        choose(cases.find(c => d.metrics[c].required && !accepted(d.metrics[c])) ?? "eight");
        switchTo("验证总览");
      }}/> :
      !locked && <Confirm key={modal.type} action={modal.type} condition={modal.key} {...{data,busy,error,act,close}}/>)}
  </div>;
}
