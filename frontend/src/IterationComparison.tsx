import { useEffect, useRef, useState } from "react";
import { Activity, Box, GitBranch, Link2, X } from "lucide-react";
import type { IterationProps } from "./iteration";
import { proposalFacts } from "./IterationAgent";
import { Basis, Changes } from "./ModalComparison";
import { TwinViewer } from "./ModalAnalysis";
import type { Comparison, Model, Rev, Run } from "./modalData";
import "./modal.css";
import "./iterationComparison.css";

type State = IterationProps["state"];
type Design = NonNullable<State["draft"]>;
type Report = Comparison & { proposal_id: string; version: number };
type Tab = "版本对比" | "输入与来源" | "振型配对" | "振型对照" | "配对依据";
const labels = { matched: "单阶", subspace_only: "仅子空间", unpaired: "未配对" };

async function load<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: "no-store" });
  if (!response.ok) throw new Error("读取失败，请刷新提案并检查对应运行的输入和场文件。");
  return response.json();
}

function sameRun(run: Run, source: State["base"] | NonNullable<State["result"]>) {
  return run.revision === source.revision && run.run_id === source.run_id &&
    run.frequencies_hz.length === 6 && run.frequencies_hz.every((n, i) => n === source.frequencies_hz[i]);
}

function checkReport(data: Report, state: State, id: string) {
  const { base, release, review, result } = state;
  const { r04, r05 } = data;
  if (!release || !review || !result || data.proposal_id !== id || data.version !== state.version ||
      !sameRun(r04, base) || !sameRun(r05, result) || r04.run_id === r05.run_id ||
      ("review_sha256" in base && base.review_sha256 !== r04.review_sha256) ||
      r04.source_sha256["R04.step"] !== base.step_sha256 || r05.source_sha256["R05.step"] !== release.step_sha256 ||
      r05.review_sha256 !== review.sha256 || r05.source_sha256["R05.inp"] !== review.inp_sha256 ||
      r05.nodes !== review.nodes || r05.elements !== review.elements) {
    throw new Error("配对记录与提案、运行或冻结输入不符，已停止显示。");
  }
  // 近频组的分数描述整个子空间，不应把同阶或最高分格子当作确定的单阶对应。
  if (data.mac_matrix.length !== 6 || data.mac_matrix.some(row => row.length !== 6 || !row.every(Number.isFinite)) ||
      data.pairs.length !== 6 || data.pairs.some((pair, i) => {
        const group = data.groups.find(g => g.modes04.includes(i + 1));
        if (pair.mode04 !== i + 1 || !group) return true;
        return group.status === "matched"
          ? group.modes04.length !== 1 || group.modes05.length !== 1 || pair.mode05 !== group.modes05[0]
          : pair.mode05 !== null || pair.delta_hz !== null || pair.delta_percent !== null;
      })) {
    throw new Error("配对依据不完整或与阶次不符，无法核对频差。");
  }
}

function checkModel(run: Run, model: Model) {
  if (model.revision !== run.revision || model.run !== run.run_id || model.job !== run.job_id ||
      model.ticket !== run.ticket_id || model.hashes["review.json"] !== run.review_sha256 ||
      Object.entries(run.source_sha256).some(([name, sha]) => model.hashes[name] !== sha) ||
      !Object.entries(run.result_sha256).some(([name, sha]) => name.endsWith(".vtu") && sha === model.vtu_sha256) ||
      !model.points.length || !model.triangles.length || model.fields.length !== 6 || model.fields.some((field, i) =>
        field.mode !== i + 1 || Number(field.dat_hz) !== run.frequencies_hz[i] ||
        field.covered_nodes !== run.nodes || field.vectors.length !== model.points.length)) {
    throw new Error(run.revision + " 振型与配对记录不符，已停止显示。");
  }
}

function grams(kg: number, signed = false) {
  const value = (kg * 1000).toFixed(4);
  return (signed && Number(value) > 0 ? "+" : "") + value + " g";
}

function complete(run: State["base"] | State["result"]) {
  return run && run.run_id.trim() && Array.isArray(run.frequencies_hz) && run.frequencies_hz.length === 6 &&
    run.frequencies_hz.every(n => Number.isFinite(n) && n >= 0);
}

function nextStep(phase: State["phase"], published: boolean, ready: boolean) {
  switch (phase) {
    case "base": return "在 CAD 中修改加强筋厚度，保存提案草稿。";
    case "editing": return "正在生成设计草稿。";
    case "draft": return "核对草稿的几何与质量，再发布修订。";
    case "published": return "在 CAE 中让八孔分析采用新修订。";
    case "adopted": return "生成新网格，核对八孔支承。";
    case "preparing": return "正在准备八孔分析输入。";
    case "prepared": return "核对冻结输入，完成复核签署。";
    case "confirmed": return "已签署。请在 CAE 中单独提交计算。";
    case "running": return "复算进行中，可在 CAE 中查看进度。";
    case "completed": return ready ? "已回读六阶。请在 CAE 中核对振型。" : "运行与输入记录不完整，请核对来源。";
    case "failed": return published ? "本次复算未完成，请核对分析记录。" : "改型未完成，请核对设计记录。";
  }
}

function DesignRow({ name, record, base }: { name: string; record: Design | null; base: State["base"] }) {
  return (
    <tr>
      <td>{name}</td>
      <td>{record ? record.rib_mm + " mm" : "—"}</td>
      <td>{record ? grams(record.design_mass_kg) : "—"}</td>
      <td>{record ? grams(record.design_mass_kg - base.design_mass_kg, true) : "—"}</td>
    </tr>
  );
}

function DesignSource({ title, record }: { title: string; record: State["base"] | Design }) {
  return (
    <>
      <h3>{title}</h3>
      <dl className="ic-source">
        {"id" in record && <>
          <dt>记录号</dt><dd>{record.id}</dd>
          {record.draft_id && <><dt>来源草稿</dt><dd>{record.draft_id}</dd></>}
          <dt>材料版本</dt><dd>{record.material_revision}</dd>
        </>}
        <dt>实体体积</dt><dd>{record.volume_mm3.toFixed(3)} mm³</dd>
        <dt>原生件 SHA-256</dt><dd>{record.native_sha256}</dd>
        <dt>STEP SHA-256</dt><dd>{record.step_sha256}</dd>
      </dl>
    </>
  );
}

export default function IterationComparison(props: IterationProps) {
  const { state } = props;
  const id = "id" in state && typeof state.id === "string" ? state.id : "";
  // 换提案、换输入或换运行时同时卸载视口，迟到的读取不得覆盖新提案。
  const key = [id, state.version, state.base.run_id, state.release?.id, state.review?.sha256, state.result?.run_id].join("/");
  return <Proposal key={key} {...props} id={id} />;
}

function Proposal({ state, id, onHome, onCAD, onCAE, error }: IterationProps & { id: string }) {
  const [tab, select] = useState<Tab>("版本对比");
  const [data, setData] = useState<Report>();
  const [models, setModels] = useState<Record<Rev, Model>>();
  const [modes, choose] = useState<[number, number]>([1, 1]);
  const [failure, fail] = useState("");
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  const { base, phase, adopted, result } = state;
  const { head, eight, four } = proposalFacts(state);
  const draft = state.draft?.status === "draft" && state.draft.base_sha256 === base.native_sha256 ? state.draft : null;
  const release = state.release?.status === "published" && state.release.revision === "R05" &&
    state.release.base_sha256 === base.native_sha256 ? state.release : null;
  const reference = adopted ? release?.revision : base.revision;
  const input = state.review;
  const review = adopted && release && input?.revision === release.revision && input.sha256 && input.inp_sha256 &&
    (!("step_sha256" in input) || input.step_sha256 === release.step_sha256) ? input : null;
  const mismatch = (state.draft && !draft) || (state.release && !release) || (input && !review);
  const alert = error || state.error || (mismatch && "提案修订或冻结输入与当前引用不符，请核对来源。");
  // 仅使用本提案回读的运行。相同的 R05 修订名不能证明是同一份输入。
  const current = phase === "completed" && review && result && result.revision === review.revision &&
    result.nodes === review.nodes && result.elements === review.elements && complete(result) ? result : null;
  const original = complete(base) ? base : null;
  const available = !!(id && current && original && !alert);
  const tabs: Tab[] = ["版本对比", "输入与来源"];
  if (available) tabs.push("振型配对", "振型对照", "配对依据");
  const selected = tabs.includes(tab) ? tab : "版本对比";
  const summary = data && Object.entries(labels).flatMap(([status, label]) => {
    const count = data.groups.filter(g => g.status === status).length;
    return count ? [label + " " + count + " 组"] : [];
  }).join(" · ");

  async function open(next: Tab) {
    request.current?.abort();
    select(next);
    fail("");
    if (!available || next === "版本对比" || next === "输入与来源") return;
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    const query = new URLSearchParams({ id, version: String(state.version) });
    try {
      const report = data ?? await load<Report>("/api/iteration/matching?" + query, signal);
      if (signal.aborted) return;
      checkReport(report, state, id);
      setData(report);
      if (next !== "振型对照" || models) return;
      const [R04, R05] = await Promise.all([
        load<Model>("/api/modal-comparison/R04", signal),
        load<Model>("/api/iteration/model/cae?" + query, signal),
      ]);
      if (signal.aborted) return;
      checkModel(report.r04, R04);
      checkModel(report.r05, R05);
      setModels({ R04, R05 });
    } catch (e) {
      if (signal.aborted) return;
      fail(e instanceof Error && !(e instanceof TypeError || e instanceof SyntaxError)
        ? e.message : "配对或振型资料不完整，请核对本次运行。");
    }
  }

  function inspect(left: number, right: number) {
    choose([left, right]);
    void open("振型对照");
  }
  const status = phase === "failed" ? "未完成" : phase === "completed" ? "资料待核验" :
    phase === "running" ? "复算中" : !release ? "未发布" : !adopted ? "未采用" :
    phase === "prepared" ? "待复核" : phase === "confirmed" ? "待提交" : "待复算";
  const cad = <button className={release ? "mc-outline" : "ic-next"} onClick={onCAD}><Box />打开 CAD</button>;
  const cae = <button className={release ? "ic-next" : "mc-outline"} onClick={onCAE}><Activity />进入 CAE</button>;
  return (
    <div className="mc-shell ic-root" data-phase={phase}>
      <div className="mc-report">
        <div className="mc-card">
          <div className="mc-heading">
            <GitBranch /><strong>工程版本</strong><span className="mc-chip">前端盖 · 本地提案 {id} · {head}</span>
            <div className="mc-space" />
            <button aria-label="返回关系图" title="返回关系图" onClick={onHome}><X /></button>
          </div>
          <div className="mc-tabs">
            {tabs.map(name => <button key={name} aria-pressed={selected === name}
              onClick={() => void open(name)}>{name}</button>)}
          </div>
          <div className={"mc-content" + (selected === "振型对照" ? " mc-wide" : "")} key={selected}>
            {alert && <p className="ic-error" role="alert">{alert}</p>}
            {selected === "版本对比" ? <>
              <h3>前端盖 · 设计变更</h3>
              <div className="ic-scroll">
                <table aria-label="提案设计与质量差">
                  <thead><tr><th>设计版本</th><th>加强筋厚度</th><th>设计质量</th><th>质量差（相对 R04）</th></tr></thead>
                  <tbody>
                    <tr><td>基线 · {base.revision}</td><td>4 mm</td><td>{grams(base.design_mass_kg)}</td><td>—</td></tr>
                    <DesignRow name={"当前草稿 · " + (draft ? "已保存" : phase === "editing" ? "生成中" : "无")} record={draft} base={base} />
                    <DesignRow name={"发布修订 · " + (release?.revision ?? "未发布")} record={release} base={base} />
                  </tbody>
                </table>
              </div>
              <div className="ic-reference">
                <Link2 />八孔实际引用<strong>{reference ?? "待核验"}</strong>
                {release && !adopted && <span>R05 已发布，尚未采用</span>}
                {adopted && release && <span>{current ? eight : "八孔分析已采用新几何"}</span>}
                {four && <span>{four}</span>}
              </div>
              <h3 className="ic-modes">八孔安装模态 · 固有频率 <small>Hz</small>
                {available && <span className="mc-chip">{summary ?? "可核对振型配对"}</span>}
              </h3>
              <div className="ic-scroll">
                <table aria-label="八孔安装模态六阶频率">
                  <thead><tr><th>阶次</th><th>原运行 · R04</th><th>新运行 · R05</th></tr></thead>
                  <tbody>
                    <tr><td>运行号</td><td>{base.run_id || "记录未附"}</td><td>{current?.run_id ?? status}</td></tr>
                    {Array.from({ length: 6 }, (_, i) => (
                      <tr key={i}>
                        <td>第 {i + 1} 阶</td>
                        <td>{original?.frequencies_hz[i].toFixed(3) ?? "—"}</td>
                        <td>{current?.frequencies_hz[i].toFixed(3) ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="mc-note">{current
                ? "此表按各次运行的阶次并列。单阶频差以振型配对为准，近频组只比较子空间。"
                : "新运行完成且六阶回读齐全后显示本次频率。原运行保留在 R04 基线。"}</p>
            </> : selected === "输入与来源" ? <>
              <DesignSource title={"基线 · " + base.revision} record={base} />
              {draft && <DesignSource title="当前草稿" record={draft} />}
              {release && <DesignSource title={"发布修订 · " + release.revision} record={release} />}
              <h3>八孔分析 · 输入与运行</h3>
              <dl className="ic-source">
                <dt>实际引用</dt><dd>{reference ?? "待核验"}</dd>
                <dt>R04 原运行</dt><dd>{base.run_id || "记录未附"}</dd>
                <dt>R05 新运行</dt><dd>{current?.run_id ?? status}</dd>
                {review && <>
                  <dt>R05 网格</dt><dd>{review.nodes} 节点 · {review.elements} 单元</dd>
                  <dt>安装约束</dt><dd>{review.constraints}</dd>
                  <dt>复核包 SHA-256</dt><dd>{review.sha256}</dd>
                  <dt>输入 SHA-256</dt><dd>{review.inp_sha256}</dd>
                </>}
              </dl>
            </> : failure ? <div className="mc-status">
              <p className="ic-error" role="alert">{failure}</p>
              <button className="mc-outline" onClick={() => void open(selected)}>重新读取</button>
            </div> : !data || (selected === "振型对照" && !models) ?
              <div className="mc-status" role="status">{data ? "正在读取两次运行的六阶振型…" : "正在核对冻结输入并计算振型配对…"}</div>
              : selected === "振型配对" ? <>
                <p className="mc-note">{summary}。近频组仅核对子空间，组内各阶不计算频差。</p>
                <div className="ic-scroll"><Changes data={data} inspect={inspect} /></div>
              </> : selected === "配对依据" ? <Basis data={data} inspect={inspect} />
              : models && <TwinViewer {...{ data, models, modes, choose }} />}
          </div>
          <div className="mc-report-foot">
            <small role="status">{available && data
              ? "R04 · " + base.run_id + "　/　R05 · " + current.run_id + "　八孔 · " + eight
              : nextStep(phase, !!release, !!current)}</small>
            <div className="mc-space" />
            {release ? <>{cad}{cae}</> : <>{cae}{cad}</>}
          </div>
        </div>
      </div>
    </div>
  );
}
