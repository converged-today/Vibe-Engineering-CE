import { useEffect, useRef, useState, type FormEvent } from "react";
import { FileSearch, X } from "lucide-react";
import { VibeIcon, type VibeIconName } from "./icons/VibeIcons";
import {
  actions,
  StaleRevision,
  conditionName,
  hz,
  lateRunIds,
  request,
  roleName,
  type Action,
  type Decision,
  type Item,
  type Result,
  type Run,
  type Summary,
  type Verdict,
  type View,
} from "./flow";

const states: Record<Verdict, [VibeIconName, string]> = {
  passed: ["status-passed", "已达标"],
  failed: ["status-failed", "未达标"],
  pending: ["status-unverified", "待验证"],
  conflict: ["status-inconclusive", "待复核"],
};

export function Badge({ verdict, label }: { verdict: Verdict; label?: string }) {
  const [icon, text] = states[verdict];
  return (
    <span className={"badge " + verdict}>
      <VibeIcon name={icon} size={15} />
      {label ?? text}
    </span>
  );
}

export function eventName(event: Decision) {
  if (event.action === "change_input" && event.previous_source && event.new_source) {
    return `切换输入 · ${event.previous_source.input_version} → ${event.new_source.input_version}`;
  }
  return actions[event.action] + (event.run_id ? " · 运行 " + event.run_id : "");
}

export function InputChange({ event }: { event: Decision }) {
  const { previous_source: previous, new_source: next } = event;
  return (
    <div className="well input-change">
      <strong>
        {previous ? `${previous.design_revision} · ${previous.input_version}` : "原输入记录未附"}
        {" → "}
        {next ? `${next.design_revision} · ${next.input_version}` : "新输入记录未附"}
      </strong>
      <p>变更原因　{event.reason || "记录未附"}</p>
      <details>
        <summary>核对输入摘要</summary>
        <small>原输入</small><code>{previous?.input_digest || "记录未附"}</code>
        <small>新输入</small><code>{next?.input_digest || "记录未附"}</code>
      </details>
    </div>
  );
}

export function eventTime(event: Decision) {
  return new Date(event.at).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

type Inspect = (runId: string, conditionId: string) => void;

function RunLink({ id, condition, inspect }: { id: string; condition: string; inspect: Inspect }) {
  const label = "查看运行 " + id + " 快照";
  return (
    <button className="plain" aria-label={label} title={label} onClick={() => inspect(id, condition)}>
      <FileSearch /> 运行 {id} 快照
    </button>
  );
}

function Breakdown({
  summary,
  items,
  inspect,
}: {
  summary: Summary;
  items: Item[];
  inspect?: Inspect;
}) {
  return (
    <div className="breakdown">
      {summary.items.map((row) => (
        <div key={row.condition_id}>
          <span>
            {conditionName(items, row.condition_id)} · {roleName(row.role)}
          </span>
          {row.accepted_run_id && inspect ? (
            <RunLink id={row.accepted_run_id} condition={row.condition_id} inspect={inspect} />
          ) : (
            <span>{row.accepted_run_id ? "运行 " + row.accepted_run_id : "未采信"}</span>
          )}
          <b>{hz(row.margin, true)}</b>
          <Badge verdict={row.verdict} label={row.verdict === "pending" ? row.reason : undefined} />
        </div>
      ))}
    </div>
  );
}

function History({ view, inspect }: { view: View; inspect: Inspect }) {
  const { history, items, runs } = view.project;
  const late = lateRunIds(view.project);
  return (
    <div className="history">
      {history
        .slice()
        .reverse()
        .map((event) => {
          const run = runs.find((r) =>
            r.run_id === event.run_id && (!event.condition_id || r.source.condition_id === event.condition_id)
          );
          // 退回或追加的运行可能与判定采用的运行不同。
          const accepted = event.summary.items.some((row) => row.accepted_run_id === event.run_id);
          const actionLink =
            run && !accepted ? (
              <RunLink id={run.run_id} condition={event.condition_id ?? run.source.condition_id} inspect={inspect} />
            ) : null;
          return (
            <article key={event.revision}>
              <div className="row">
                <strong>
                  #{event.revision}　{eventName(event)}
                </strong>
                <span>本机用户 · {eventTime(event)}</span>
              </div>
              <div className="row">
                <span>
                  下限 <b>≥ {hz(event.summary.limit_hz)}</b> · 判据 v{event.summary.target_version}
                </span>
                <span className="event-verdict">需求 <Badge verdict={event.summary.verdict} /></span>
              </div>
              <Breakdown summary={event.summary} items={items} inspect={inspect} />
              {event.action === "change_input" && (
                <>
                  <strong>{conditionName(items, event.condition_id ?? "工况未附")}</strong>
                  <InputChange event={event} />
                </>
              )}
              {run ? (
                <p>
                  {run.source.design_revision} ·{" "}
                  {conditionName(items, run.source.condition_id)}
                  {" · "}
                  {actionLink ?? "运行 " + run.run_id}
                  {" · "}
                  {run.status === "failed"
                    ? <span className="failed">运行失败 · {run.failure_reason || "原因未附"}</span>
                    : <>{hz(run.value)} · 结果 {run.result_version}</>}
                  {" · "}输入 {run.source.input_version}
                  {late.has(run.run_id) && " · 旧输入迟到，仅留历史"}
                </p>
              ) : (
                event.run_id && <p>运行 {event.run_id} · 记录未附</p>
              )}
              {event.action !== "change_input" && event.reason && <p>理由　{event.reason}</p>}
            </article>
          );
        })}
    </div>
  );
}

export type Panel = Exclude<Action, "change_input"> | "history";
export type ReviewDraft = {
  panel: Panel;
  view: View;
  item: Item;
  run?: Run;
  result: Result;
};
type Props = ReviewDraft & {
  inspect: Inspect;
  close: () => void;
  saved: (next: View, createdId?: string) => void;
};

export function Review({ panel, view, item, run, result, inspect, close, saved }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [value, setValue] = useState(panel === "set_limit" ? view.summary.limit_hz : "");
  const [runId, setRunId] = useState("");
  const [reason, setReason] = useState("");
  const [preview, setPreview] = useState<Summary>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);
  const nextRole = item.role === "required" ? "reference" : "required";
  const conflict = run && result.conflict_ids.includes(run.run_id);
  const title = panel === "history" ? "判定历史" : actions[panel];

  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || stale || panel === "history") return;
    setBusy(true);
    setError("");
    const args = {
      set_limit: { limit_hz: value },
      set_role: { condition_id: item.source.condition_id, role: nextRole },
      record_run: {
        run: {
          origin: "synthetic",
          result_version: "P01",
          metric: "first_frequency",
          unit: "Hz",
          source: item.source,
          run_id: runId,
          value,
        },
      },
      accept: { run_id: run?.run_id, reason },
      return: { run_id: run?.run_id, reason },
    }[panel];
    try {
      const isPreview = panel === "set_limit" && !preview;
      const next = await request(isPreview ? "preview_limit" : panel, {
        expected_revision: view.revision,
        ...args,
      });
      if (isPreview) setPreview(next.summary);
      else saved(next, panel === "record_run" ? runId.trim() : undefined);
    } catch (e) {
      if (e instanceof StaleRevision) {
        setStale(true);
        setPreview(undefined);
      }
      setError(e instanceof Error ? e.message : "未能保存，请刷新后核对。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={dialog}
      aria-labelledby="dialog-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="panel-title">
        <h2 id="dialog-title">{title}</h2>
        <button className="plain" aria-label="关闭" disabled={busy} onClick={close}>
          <X size={18} strokeWidth={1.5} />
        </button>
      </div>
      {panel === "history" ? (
        <History view={view} inspect={inspect} />
      ) : (
        <form onSubmit={submit}>
          {panel === "set_limit" ? (
            <>
              <p>
                {view.project.title} · 当前下限 <b>{hz(view.summary.limit_hz)}</b>
              </p>
              <p>调整后将沿用原运行，重新判定所有工况。</p>
            </>
          ) : (
            <p>
              前端盖 {item.source.design_revision}　/　{item.name}　/　输入{" "}
              {item.source.input_version}
            </p>
          )}
          {run && (panel === "accept" || panel === "return") && (
            <>
              <div className="well row">
                <span>运行 {run.run_id} · 一阶频率</span>
                <b>{hz(run.value)}</b>
              </div>
              {panel === "accept" && (
                <p>
                  采信后将使用该值按当前下限 {hz(view.summary.limit_hz)} 判定。
                  {result.accepted_run_id && "原采信值保留在历史中。"}
                </p>
              )}
              {conflict && <p className="warning">候选与原采信值的结论相反，请核对输入和来源。</p>}
              {(panel === "return" || conflict) && (
                <label>
                  复核理由
                  <textarea
                    required
                    disabled={busy || stale}
                    maxLength={500}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                  />
                </label>
              )}
            </>
          )}
          {panel === "set_role" && (
            <p>
              将{item.name}由「{roleName(item.role)}」改为「{roleName(nextRole)}」。
              {nextRole === "required"
                ? "该工况必须有已采信且达标的证据，需求才能通过。"
                : "该工况将单独展示，不计入本需求的达标判定。"}
            </p>
          )}
          {panel === "record_run" && (
            <>
              <p>仅向当前输入追加合成候选，不启动求解器。原运行和采信记录将保留。</p>
              <label>
                新运行编号
                <input
                  required
                  disabled={busy || stale}
                  maxLength={32}
                  value={runId}
                  placeholder="例如 B"
                  onChange={(e) => setRunId(e.target.value)}
                />
              </label>
            </>
          )}
          {(panel === "set_limit" || panel === "record_run") && (
            <label>
              {panel === "set_limit" ? "频率下限 (Hz)" : "合成一阶频率 (Hz)"}
              <input
                required
                disabled={busy || stale}
                inputMode="decimal"
                autoComplete="off"
                value={value}
                onChange={(e) => {
                  setValue(e.target.value);
                  setPreview(undefined);
                  setError("");
                }}
              />
            </label>
          )}
          {preview && (
            <div aria-live="polite">
              <div className="row">
                <strong>预览 · 下限 {hz(preview.limit_hz)}</strong>
                <Badge verdict={preview.verdict} />
              </div>
              <Breakdown summary={preview} items={view.project.items} />
              {preview.items.some((row) => row.candidates.length > 0) && (
                <div className="provisional">
                  <small>候选余量 · 仅供比较，不计入采信值</small>
                  {preview.items.map((row) =>
                    row.candidates.map((candidate) => (
                      <div className="row" key={candidate.run_id}>
                        <span>
                          {conditionName(view.project.items, row.condition_id)} · 运行 {candidate.run_id}
                        </span>
                        <b>{hz(candidate.margin, true)}</b>
                      </div>
                    )),
                  )}
                </div>
              )}
            </div>
          )}
          {error && <p role="alert">{error}</p>}
          <footer>
            <button type="button" onClick={close} disabled={busy}>
              取消
            </button>
            <button className="primary" disabled={busy || stale}>
              {busy
                ? "处理中…"
                : panel === "set_limit"
                  ? preview
                    ? "确认修改"
                    : "预览判定"
                  : panel === "accept"
                    ? "确认采信"
                    : panel === "return"
                      ? "确认退回"
                      : "确认"}
            </button>
          </footer>
        </form>
      )}
    </dialog>
  );
}
