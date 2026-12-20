export type Verdict = "passed" | "failed" | "pending" | "conflict";
export type Role = "required" | "reference";
export type Action = "accept" | "return" | "set_limit" | "set_role" | "record_run" | "change_input";

export interface Source {
  project_id: string;
  branch: string;
  position: string;
  design_revision: string;
  analysis_id: string;
  condition_id: string;
  scheme_id: string;
  input_version: string;
  input_digest: string;
}

export interface Item {
  name: string;
  role: Role;
  source: Source;
}

export interface Run {
  run_id: string;
  source: Source;
  status?: "completed" | "failed";
  failure_reason?: string | null;
  result_version: string | null;
  value: string | null;
  origin: "synthetic";
  metric: "first_frequency";
  unit: "Hz";
}

export interface RunEvidence {
  run: Run;
  input_snapshot?: {
    geometry: string;
    materials: string;
    mesh: string;
    solver: string;
    output_requests: string;
    dependencies: string[];
    input_digest: string;
  } | null;
  log?: string | null;
  frequencies: { mode: number; hz: string }[];
  selected_mode: number | null;
  field: {
    status: "available" | "missing" | "unattached";
    sha256: string | null;
    size_bytes: number | null;
  };
  archived: boolean;
}

export interface Result {
  condition_id: string;
  role: Role;
  verdict: Verdict;
  accepted_run_id: string | null;
  value: string | null;
  margin: string | null;
  candidates: { run_id: string; margin: string }[];
  conflict_ids: string[];
  reason: string;
}

export interface Summary {
  target_version: number;
  limit_hz: string;
  items: Result[];
  verdict: Verdict;
  satisfied: number;
  total: number;
}

export interface Decision {
  revision: number;
  action: Action;
  at: string;
  actor: "human";
  condition_id: string | null;
  run_id: string | null;
  previous_source?: Source | null;
  new_source?: Source | null;
  reason: string;
  summary: Summary;
}

export interface View {
  revision: number;
  project: {
    requirement_id: string;
    title: string;
    items: Item[];
    runs: Run[];
    history: Decision[];
  };
  summary: Summary;
}

export class StaleRevision extends Error {}

export async function request(name = "status", args?: object): Promise<View> {
  const response = args
    ? await fetch("/api/commands/" + name, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(args),
      })
    : await fetch("/api/status");
  const result = await response.json();
  if (!response.ok || !result.ok) {
    const err = result.error;
    if (err?.code === "STALE") throw new StaleRevision(err.reason + err.suggestion);
    throw new Error(err ? err.reason + err.suggestion : "请求失败，请刷新工作区。");
  }
  return result.data;
}

export function conditionName(items: Item[], id: string) {
  return items.find((item) => item.source.condition_id === id)?.name ?? id;
}

export function sameSource(a: Source, b: Source) {
  return a.project_id === b.project_id && a.branch === b.branch && a.position === b.position
    && a.design_revision === b.design_revision && a.analysis_id === b.analysis_id
    && a.condition_id === b.condition_id && a.scheme_id === b.scheme_id
    && a.input_version === b.input_version && a.input_digest === b.input_digest;
}

export function lastInputChange(history: Decision[], conditionId: string) {
  return history.reduce<Decision | undefined>((last, event) =>
    event.action === "change_input" && event.condition_id === conditionId &&
    event.revision > (last?.revision ?? 0) ? event : last,
  undefined);
}

// 按登记时的有效输入判断。后续切回同一输入也不改变迟到记录的归属。
export function lateRunIds({ history, runs }: View["project"]) {
  const sources = new Map(runs.map((run) => [run.run_id, run.source]));
  const active = new Map<string, Source>();
  const late = new Set<string>();
  for (const event of [...history].sort((a, b) => a.revision - b.revision)) {
    if (event.action === "change_input" && event.new_source) {
      active.set(event.new_source.condition_id, event.new_source);
    } else if (event.action === "record_run" && event.run_id) {
      const source = sources.get(event.run_id);
      if (!source) continue;
      const current = active.get(source.condition_id);
      if (current && !sameSource(current, source)) late.add(event.run_id);
    }
  }
  return late;
}

export async function requestEvidence(run: Run, mode: number, signal: AbortSignal) {
  const query = new URLSearchParams({ run_id: run.run_id, mode: String(mode) });
  const response = await fetch("/api/run-evidence?" + query, { signal, cache: "no-store" });
  const result = await response.json();
  if (!response.ok || !result?.ok) {
    const error = result?.error;
    throw new Error(error?.reason ? error.reason + (error.suggestion ?? "") : "无法读取运行快照。");
  }
  const data: RunEvidence = result.data;
  const snapshot = data?.input_snapshot;
  const failed = run.status === "failed";
  if (
    data?.run?.run_id !== run.run_id ||
    (data.run.status ?? "completed") !== (run.status ?? "completed") ||
    data.run.result_version !== run.result_version ||
    data.run.value !== run.value ||
    !data.run.source ||
    !sameSource(data.run.source, run.source) ||
    (snapshot != null && (
      snapshot.input_digest !== run.source.input_digest ||
      !Array.isArray(snapshot.dependencies) ||
      !snapshot.dependencies.every((item) => typeof item === "string") ||
      ![snapshot.geometry, snapshot.materials, snapshot.mesh, snapshot.solver, snapshot.output_requests]
        .every((value) => typeof value === "string")
    )) ||
    (data.log != null && typeof data.log !== "string") ||
    !Array.isArray(data.frequencies) ||
    !data.frequencies.every(
      (row) => Number.isSafeInteger(row?.mode) && row.mode > 0 && typeof row.hz === "string",
    ) ||
    (failed
      ? data.selected_mode !== null || data.frequencies.length !== 0 || data.field?.status !== "unattached"
      : data.selected_mode !== mode || !data.frequencies.some((row) => row.mode === mode)) ||
    !["available", "missing", "unattached"].includes(data.field?.status)
  ) {
    throw new Error("快照不完整或与指定运行、阶次不符，请重新核对。");
  }
  return data;
}

export const actions: Record<Action, string> = {
  accept: "采信频率",
  return: "退回候选",
  set_limit: "修改下限",
  set_role: "调整必验范围",
  record_run: "追加合成运行",
  change_input: "切换输入",
};

export function roleName(role: Role) {
  return role === "required" ? "必验" : "参考";
}

export function hz(value: string | null, signed = false) {
  if (value === null) return "—";
  const number = Number(value);
  const formatted = /e/i.test(value) ? number.toFixed(9).replace(/\.?0+$/, "") : value;
  return (signed && number > 0 ? "+" : "") + formatted.replace(/^-/, "−") + " Hz";
}
