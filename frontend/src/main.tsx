import { createRoot } from "react-dom/client";
import { useEffect, useState } from "react";
import { ChevronRight, FileSearch, History, Pencil, Plus, RefreshCw } from "lucide-react";
import { VibeIcon } from "./icons/VibeIcons";
import { Cover } from "./Cover";
import { Badge, InputChange, Review, eventName, eventTime, type Panel, type ReviewDraft } from "./Review";
import { EvidenceDialog } from "./RunEvidence";
import {
  conditionName, hz, lastInputChange, lateRunIds, request, roleName, sameSource,
  type Result, type Source, type View,
} from "./flow";
import "./style.css";
import { Workbench } from "./Workbench";
import OfflineConditions from "./OfflineConditions";

function Workspace({ view, update, refreshing }: {
  view: View; update: (next: View) => void; refreshing: boolean;
}) {
  const [selected, select] = useState("eight");
  const [selection, setSelection] = useState<{ id: string; source: Source; changeRevision?: number }>();
  const [lookup, setLookup] = useState<{ runId: string; conditionId: string }>();
  const [draft, setDraft] = useState<ReviewDraft>();
  const { project, summary } = view;
  const [initial] = project.items;
  const item = project.items.find((it) => it.source.condition_id === selected) ?? initial;
  const result = summary.items.find((row) => row.condition_id === item?.source.condition_id);
  if (!item || !result) return <p role="alert">工况记录不完整，请刷新工作区。</p>;
  const source = item.source;
  const late = lateRunIds(project);
  const related = project.runs.filter((r) => r.source.condition_id === source.condition_id);
  const runs = related.filter((r) => sameSource(r.source, source) && !late.has(r.run_id));
  const pastRuns = related.filter((r) => !sameSource(r.source, source) || late.has(r.run_id));
  const change = lastInputChange(project.history, source.condition_id);
  // 两次刷新间可能已切换输入再切回，不能只比较当前的输入摘要。
  const selectedRun = selection && selection.changeRevision === change?.revision &&
    sameSource(selection.source, source) ? selection.id : undefined;
  const candidates = runs.filter((r) =>
    r.status !== "failed" && result.candidates.some((c) => c.run_id === r.run_id)
  );
  const acceptedRun = runs.find((r) => r.run_id === result.accepted_run_id);
  const run = runs.find((r) => r.run_id === selectedRun)
    ?? (change ? acceptedRun : undefined)
    ?? (candidates.length === 1 ? candidates[0] : undefined)
    ?? acceptedRun
    ?? (runs.length === 1 ? runs[0] : undefined);
  const failed = run?.status === "failed";
  const candidate = run && candidates.includes(run);
  const current = run?.run_id === result.accepted_run_id;
  const returned = project.history.some((e) => e.action === "return" && e.run_id === run?.run_id);
  const eight = source.condition_id === "eight";
  const runPicker = (
    <select
      aria-label="查看运行"
      value={run?.run_id ?? ""}
      onChange={(event) => selectRun(event.target.value)}
    >
      {!run && <option disabled value="">请选择</option>}
      {runs.map((r) => (
        <option key={r.run_id} value={r.run_id}>
          运行 {r.run_id}{r.status === "failed" && " · 失败"}
        </option>
      ))}
    </select>
  );

  const open = (panel: Panel) => {
    if (refreshing && panel !== "history") return;
    // 固定打开时的输入、目标运行与 expected_revision，刷新后不复用表单。
    setDraft({ panel, view, item, run, result });
  };

  function selectRun(id: string) {
    setSelection(id ? { id, source, changeRevision: change?.revision } : undefined);
  }

  function choose(conditionId: string) {
    select(conditionId);
    selectRun("");
  }

  function inspect(runId: string, conditionId: string) {
    setLookup({ runId, conditionId });
  }

  function acceptedValue(row: Result) {
    if (!row.accepted_run_id || row.value === null) return <b>—</b>;
    const accepted = project.runs.find((r) => r.run_id === row.accepted_run_id);
    const condition = project.items.find((it) => it.source.condition_id === row.condition_id);
    if (!accepted || !condition || late.has(accepted.run_id) ||
        accepted.status === "failed" || !sameSource(accepted.source, condition.source)) {
      return <span className="unreviewed">证据待核对</span>;
    }
    return (
      <button
        className="plain accepted-value"
        title={`查看已采信的运行 ${accepted.run_id} 快照`}
        aria-label={`查看${condition.name}采信值 ${hz(row.value)} · 运行 ${accepted.run_id} 快照`}
        onClick={(event) => {
          event.stopPropagation();
          if (source.condition_id !== row.condition_id) choose(row.condition_id);
          inspect(accepted.run_id, row.condition_id);
        }}
      >
        <b>{hz(row.value)}</b><FileSearch aria-hidden />
      </button>
    );
  }

  return (
    <>
      <section className="headline">
        <div>
          <div className="crumbs">
            <VibeIcon name="vw-flow" size={16} /> Flow <ChevronRight /> 需求验证 <ChevronRight />{" "}
            <b>{project.requirement_id}</b>
          </div>
          <div className="title">
            <h1>{project.title}</h1>
            <Badge
              verdict={summary.verdict}
              label={
                summary.items.some((row) => row.role === "required") ? undefined : "待绑定必验工况"
              }
            />
          </div>
        </div>
        <div className="targets">
          <div>
            <small>需求通过</small>
            <b data-testid="rate">
              {summary.satisfied} / {summary.total}
            </b>
          </div>
          <div>
            <small>判据 v{summary.target_version}</small>
            <b>≥ {hz(summary.limit_hz)}</b>
          </div>
          <button disabled={refreshing} onClick={() => open("set_limit")}>
            <Pencil /> 修改下限
          </button>
        </div>
      </section>
      <div className="layout">
        <div className="card drawing">
          <div className="panel-title">
            <h2>
              <VibeIcon name="node-part" />
              前端盖 <b>{source.design_revision}</b>
            </h2>
            <div className="segments" aria-label="选择工况">
              {project.items.map((it) => (
                <button
                  key={it.source.condition_id}
                  aria-pressed={it.source.condition_id === source.condition_id}
                  onClick={() => choose(it.source.condition_id)}
                >
                  {it.name}
                </button>
              ))}
            </div>
          </div>
          <div className="viewport">
            <div className="view-label">
              支承示意图 <span>正视图</span>
            </div>
            <Cover eight={eight} />
            <div className="legend">
              <i /> 固定孔位 <b>{eight ? "8" : "4"}</b>
            </div>
            <small>示意位置 · 未关联实际网格</small>
          </div>
          <div className="panel-title">
            <h2>
              <VibeIcon name="an-modal" />
              工况判定
            </h2>
            <small>仅必验工况计入需求</small>
          </div>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>工况</th>
                  <th>范围</th>
                  <th>采信值</th>
                  <th>余量</th>
                  <th>判定</th>
                </tr>
              </thead>
              <tbody>
                {summary.items.map((row) => (
                  <tr
                    key={row.condition_id}
                    className={source.condition_id === row.condition_id ? "selected" : ""}
                    onClick={() => choose(row.condition_id)}
                  >
                    <td>
                      <button className="plain" aria-label={"查看" + conditionName(project.items, row.condition_id)}>
                        {conditionName(project.items, row.condition_id)}
                      </button>
                    </td>
                    <td>{roleName(row.role)}</td>
                    <td>{acceptedValue(row)}</td>
                    <td>
                      <b className={row.verdict}>{hz(row.margin, true)}</b>
                    </td>
                    <td>
                      <Badge
                        verdict={row.verdict}
                        label={row.verdict === "pending" ? row.reason : undefined}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <aside>
          <div className="card">
            <div className="panel-title">
              <h2>
                <VibeIcon name="gate-fingerprint" />
                运行证据
              </h2>
              <button className="plain" disabled={refreshing} onClick={() => open("record_run")}>
                <Plus /> 追加合成运行
              </button>
            </div>
            <div className="inspector">
              <div className="row">
                <strong>
                  {item.name} <span className="tag">{roleName(item.role)}</span>
                </strong>
                <button className="plain" disabled={refreshing} onClick={() => open("set_role")}>
                  设为{item.role === "reference" ? "必验" : "参考"}
                </button>
              </div>
              {change && <InputChange event={change} />}
              {!run && runs.length > 0 ? (
                <label className="row">
                  选择当前输入的运行
                  {runPicker}
                </label>
              ) : !run ? (
                <div className="well">
                  当前输入 {source.design_revision} · {source.input_version}　{result.reason}
                </div>
              ) : (
                <>
                  <div className="evidence">
                    <div className="row">
                      {runPicker}
                      <span className={failed ? "failed" : candidate ? "unreviewed" : ""}>
                        {failed
                          ? "运行失败"
                          : candidate
                            ? "候选 · 待采信"
                            : current
                              ? "当前已采信"
                              : returned
                                ? "已退回"
                                : "历史记录"}
                      </span>
                    </div>
                    {failed ? (
                      <p className="failure-note">{run.failure_reason || "失败原因未附"}</p>
                    ) : (
                      <div className="reading">
                        <span>一阶固有频率</span>
                        <b>{hz(run.value)}</b>
                      </div>
                    )}
                  </div>
                  <dl>
                    <dt>设计修订</dt>
                    <dd>{run.source.design_revision}</dd>
                    <dt>求解方案</dt>
                    <dd>{run.source.scheme_id}</dd>
                    <dt>输入版本</dt>
                    <dd>{run.source.input_version}</dd>
                    <dt>结果发布版</dt>
                    <dd>{failed ? "未发布" : run.result_version || "记录未附"}</dd>
                  </dl>
                  <div className="evidence-links">
                    <button className="plain" onClick={() => inspect(run.run_id, source.condition_id)}>
                      <FileSearch /> 查看运行快照
                    </button>
                    <details>
                      <summary>查看输入摘要与出处</summary>
                      <p>
                        装配位置　{run.source.position}
                        <br />
                        分析　{run.source.analysis_id}
                        <br />
                        输入摘要 (SHA-256)
                      </p>
                      <code>{run.source.input_digest}</code>
                      <p>来自本地合成样例，仅用于验证判定逻辑。未附真实输入文件、网格与振型。</p>
                    </details>
                  </div>
                  {result.conflict_ids.length > 0 && (
                    <p className="warning">
                      运行 {result.conflict_ids.join("、")} 与已采信结果冲突，请选择对应候选并复核。
                    </p>
                  )}
                  {candidate ? (
                    <div className="actions">
                      <button disabled={refreshing} onClick={() => open("return")}>退回</button>
                      <button className="primary" disabled={refreshing} onClick={() => open("accept")}>
                        采信一阶频率
                      </button>
                    </div>
                  ) : (
                    <div className="well">
                      {failed
                        ? "本次运行未发布结果，仅保留失败记录，不参与判定。"
                        : current
                          ? "修改下限会沿用本次运行，无需重新求解。"
                          : "此记录仅供回看，未用于当前判定。"}
                    </div>
                  )}
                </>
              )}
              {pastRuns.length > 0 && (
                <section className="past-runs" aria-label="历史输入的运行">
                  <div className="row"><strong>历史输入</strong><small>只读 · 不参与当前判定</small></div>
                  {pastRuns.map((past) => (
                    <button
                      key={past.run_id}
                      className="event"
                      aria-label={`查看历史运行 ${past.run_id} 快照`}
                      onClick={() => inspect(past.run_id, source.condition_id)}
                    >
                      <div>
                        <strong>运行 {past.run_id}</strong>
                        {late.has(past.run_id) && <span className="tag">迟到</span>}
                        <small>{past.source.design_revision} · 输入 {past.source.input_version}</small>
                      </div>
                      <span className="past-value">
                        {past.status === "failed" ? "运行失败" : hz(past.value)} <FileSearch aria-hidden />
                      </span>
                    </button>
                  ))}
                </section>
              )}
            </div>
          </div>
          <section className="card timeline">
            <div className="panel-title">
              <h2>
                <History />
                判定历史
              </h2>
              {project.history.length > 0 && (
                <button className="plain" onClick={() => open("history")}>
                  全部记录 ({view.revision}) <ChevronRight />
                </button>
              )}
            </div>
            {project.history.length === 0 ? (
              <p className="empty">采信频率或修改判据后，可在这里回查每次判定。</p>
            ) : (
              project.history
                .slice(-3)
                .reverse()
                .map((event) => (
                  <button className="event" key={event.revision} onClick={() => open("history")}>
                    <div>
                      <strong>
                        {eventName(event)}
                        {project.runs.some((r) => r.run_id === event.run_id && r.status === "failed") &&
                          <span className="failed"> · 失败</span>}
                      </strong>
                      <small>
                        {eventTime(event)} · ≥ {hz(event.summary.limit_hz)}
                      </small>
                    </div>
                    <span className="event-verdict">需求 <Badge verdict={event.summary.verdict} /></span>
                  </button>
                ))
            )}
          </section>
        </aside>
      </div>
      {draft && draft.view === view && draft.item === item && draft.run === run &&
        (!refreshing || draft.panel === "history") && (
        <Review
          {...draft}
          inspect={inspect}
          close={() => setDraft(undefined)}
          saved={(next, createdId) => {
            if (createdId) selectRun(createdId);
            else if (draft.panel === "return") selectRun("");
            update(next);
            setDraft(undefined);
          }}
        />
      )}
      {lookup && (
        <EvidenceDialog
          key={lookup.runId}
          runId={lookup.runId}
          run={project.runs.find((r) =>
            r.run_id === lookup.runId && r.source.condition_id === lookup.conditionId
          )}
          close={() => setLookup(undefined)}
        />
      )}
    </>
  );
}

function Verification() {
  const [view, update] = useState<View>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    try {
      update(await request());
      setError("");
    } catch (e) {
      setError(
        e instanceof Error && !(e instanceof TypeError)
          ? e.message
          : "未连接到本机服务，请检查服务后刷新。",
      );
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);

  return (
    <>
      <div className="wb-sample-bar">
        <VibeIcon name="node-target" /> 验证
        <span>合成样例</span>
        <small>独立工作区 · 不使用实机回归数据</small>
        <button
          className="plain"
          aria-label="刷新工作区"
          title="刷新工作区"
          disabled={loading}
          onClick={load}
        >
          <RefreshCw />
        </button>
      </div>
      <main>
        {error ? (
          <p role="alert">{error}</p>
        ) : view ? (
          <Workspace view={view} update={update} refreshing={loading} />
        ) : (
          <p>正在读取工程…</p>
        )}
      </main>
    </>
  );
}

const conditions=location.protocol==="file:" && document.getElementById("ve-conditions");
createRoot(document.getElementById("root")!).render(
  conditions ? <OfflineConditions node={conditions}/> :
  <Workbench verification={location.protocol === "file:" ? <p>离线快照仅供查阅。</p> : <Verification />} />
);
