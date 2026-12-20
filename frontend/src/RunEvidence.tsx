import { Fragment, useEffect, useRef, useState } from "react";
import { RefreshCw, X } from "lucide-react";
import { requestEvidence, type Run, type RunEvidence } from "./flow";
import { VibeIcon } from "./icons/VibeIcons";

function InputReference({ evidence }: { evidence: RunEvidence }) {
  const { run, archived } = evidence;
  const { source } = run;
  const references = [
    ["项目", source.project_id],
    ["分支", source.branch],
    ["装配位置", source.position],
    ["设计修订", source.design_revision],
    ["分析", source.analysis_id],
    ["工况", source.condition_id],
    ["求解方案", source.scheme_id],
    ["输入版本", source.input_version],
  ];
  return (
    <section className="reference">
      <div className="row">
        <strong>输入引用</strong>
        <small>合成样例 · {archived ? "已归档" : run.status === "failed" ? "未归档" : "未归档，仅记录一阶频率"}</small>
      </div>
      <dl>
        {references.map(([name, value]) => (
          <Fragment key={name}>
            <dt>{name}</dt>
            <dd>{value || "记录未附"}</dd>
          </Fragment>
        ))}
      </dl>
      <small>输入摘要 (SHA-256)</small>
      <code>{source.input_digest || "记录未附"}</code>
    </section>
  );
}

function FrozenInput({ snapshot }: { snapshot: RunEvidence["input_snapshot"] }) {
  return (
    <section className="frozen" aria-label="原始输入快照">
      <strong>原始输入快照</strong>
      {!snapshot ? (
        <p className="well">记录未附原始输入快照。</p>
      ) : (
        <dl>
          <dt>几何</dt><dd>{snapshot.geometry || "记录未附"}</dd>
          <dt>材料</dt><dd>{snapshot.materials || "记录未附"}</dd>
          <dt>网格</dt><dd>{snapshot.mesh || "记录未附"}</dd>
          <dt>求解配置</dt><dd>{snapshot.solver || "记录未附"}</dd>
          <dt>输出请求</dt><dd>{snapshot.output_requests || "记录未附"}</dd>
          <dt>依赖</dt><dd>{snapshot.dependencies.join("、") || "记录未附"}</dd>
        </dl>
      )}
    </section>
  );
}

function Field({ field }: { field: RunEvidence["field"] }) {
  if (field.status === "missing") {
    return <p className="warning">场文件缺失。仍可核对本次运行的频率表。</p>;
  }
  if (field.status === "unattached") return <p className="well">本阶记录未附场文件。</p>;
  return (
    <div className="evidence">
      <div className="row">
        <strong>场文件可用</strong>
        <b>{field.size_bytes === null ? "大小未记录" : field.size_bytes + " 字节"}</b>
      </div>
      <small>场文件摘要 (SHA-256)</small>
      <code>{field.sha256 ?? "记录未附"}</code>
    </div>
  );
}

export function EvidenceDialog({ runId, run, close }: { runId: string; run?: Run; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState({ mode: 1 });
  const [evidence, setEvidence] = useState<RunEvidence>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    return () => el.close();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    if (!run) return;
    requestEvidence(run, query.mode, signal)
      .then((data) => {
        if (!signal.aborted) setEvidence(data);
      })
      .catch((e) => {
        if (signal.aborted) return;
        setError(
          e instanceof Error && !(e instanceof TypeError || e instanceof SyntaxError)
            ? e.message
            : "无法读取运行快照，请检查本机服务后重试。",
        );
      })
      .finally(() => {
        if (!signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [run, query]);

  function select(mode: number) {
    setLoading(true);
    setError("");
    setQuery({ mode });
  }

  const notice = loading ? (
    <p className="well" role="status">
      {run?.status === "failed" ? "正在读取失败记录…" : `正在读取第 ${query.mode} 阶证据…`}
    </p>
  ) : error ? (
    <div role="alert" className="row">
      {error}
      <button onClick={() => select(query.mode)}>
        <RefreshCw /> 重试
      </button>
    </div>
  ) : null;

  return (
    <dialog ref={dialog} className="snapshot" aria-labelledby="snapshot-title" onCancel={close}>
      <div className="panel-title">
        <h2 id="snapshot-title">
          <VibeIcon name="gate-fingerprint" />
          运行 {runId} · 只读快照
        </h2>
        <button className="plain" aria-label="关闭快照" onClick={close}>
          <X />
        </button>
      </div>
      <div className="snapshot-body">
        {!run ? (
          <p role="alert">当前工况未附此运行，无法核对快照。</p>
        ) : !evidence ? notice : (
          <>
            <div className="snapshot-input">
              <InputReference evidence={evidence} />
              <FrozenInput snapshot={evidence.input_snapshot} />
            </div>
            {evidence.run.status === "failed" ? (
              <section className="failed-run">
                <strong>运行失败 · 未发布结果</strong>
                <p>{evidence.run.failure_reason || "失败原因未附"}</p>
              </section>
            ) : (
              <>
                <div className="row">
                  <strong>固有频率</strong>
                  <small>结果发布版 <b>{evidence.run.result_version || "记录未附"}</b></small>
                </div>
                <div className="modes">
                  <div className="table-scroll">
                    <table aria-label="固有频率表">
                      <thead>
                        <tr>
                          <th>阶次</th>
                          <th>频率 (Hz)</th>
                        </tr>
                      </thead>
                      <tbody>
                        {evidence.frequencies.map(({ mode, hz }) => (
                          <tr
                            key={mode}
                            className={query.mode === mode ? "selected" : ""}
                            onClick={() => select(mode)}
                          >
                            <td>
                              <button className="plain" aria-pressed={query.mode === mode}>
                                第 {mode} 阶
                              </button>
                            </td>
                            <td><b>{hz}</b></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <section aria-live="polite">
                    <strong>第 {query.mode} 阶场文件</strong>
                    {notice ?? <Field field={evidence.field} />}
                  </section>
                </div>
                <small>合成场仅供核对文件大小与摘要，不显示振型。</small>
              </>
            )}
            <section className="run-log" aria-label="运行日志">
              <strong>运行日志</strong>
              <p>{evidence.log || "记录未附运行日志。"}</p>
            </section>
          </>
        )}
      </div>
    </dialog>
  );
}
