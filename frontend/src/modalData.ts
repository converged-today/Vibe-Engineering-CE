import { useEffect, useState } from "react";
import type { SurfaceModel } from "./ModalViewport";

export type Rev = "R04" | "R05";
export type Navigation = {
  view: Rev | "comparison";
  onOpen?: (view: Rev | "comparison") => void;
  onCAD?: (revision: Rev) => void;
  onHome?: () => void;
};
type Digests = Record<string, string>;
export type Run = {
  design?: {native_sha256:string;step_sha256:string;parameter:string;rib_mm:number;faces:number;
    feature_count:number;bbox:{min:number[];max:number[]};volume_mm3:number;units:string;build:string};
  native_pair: Record<Rev, {native_sha256:string;step_sha256:string}>;
  revision: Rev; run_id: string; job_id: string; ticket_id:string; review_sha256: string;
  source_sha256: Digests; result_sha256: Digests; rib_mm: number;
  design_mass_kg: number; mesh_mass_kg: number; volume_mm3: number;
  frequencies_hz: number[]; nodes: number; elements: number;
  condition: {
    solver: string; units: string; constraints: string; material_name: string;
    material: { E_MPa:number; nu:number; rho_kg_m3:number; rho_t_mm3:number };
    holes_x_y_radius_mm: Record<string, number[]>; request: string;
    loads: string; element_type:string;
  };
};
export type Comparison = {
  scope: string; r04: Run; r05: Run;
  groups: {modes04:number[]; modes05:number[]; score:number|null;
    status:"matched"|"subspace_only"|"unpaired"}[];
  pairs: {mode04:number; mode05:number|null; mac:number|null;
    delta_hz:number|null; delta_percent:number|null}[];
  mac_matrix: number[][];
  sampling: { points:number; spacing_mm:number; z_mm:number; method:string };
  matching: { min_margin:number; min_score:number; near_gap:number };
};
export type Model = Omit<SurfaceModel,"fields"> & {
  revision:Rev; run:string; job:string; ticket:string; source:string;
  hashes:Digests; simulated:boolean; vtu_sha256:string; warnings:unknown[];
  fields:{mode:number;dat_hz:string;frd_hz:number;covered_nodes:number;vectors:number[][]}[];
  mesh:{gmsh:string;quality:{minDetJac:number;minSICN:number;mesh_volume_mm3:number};
    holes: Record<string, {side_count:number; node_count:number; cad_faces:number[]}>};
};
export const runOf = (data: Comparison, rev: Rev) => rev === "R04" ? data.r04 : data.r05;
export const hz = (n:number) => n.toFixed(3);
export const count = (n:number) => n.toLocaleString("en-US");
export function delta(n:number|null, unit:string, digits=3) {
  if (n == null) return "—";
  return (n>0 ? "+" : "") + n.toFixed(digits) + unit;
}

const offline = location.protocol === "file:" && document.getElementById("ve-offline");
export const isOffline = !!offline;
type OfflineData = Record<string,{base64:string;sha256:string}>;
let embedded: OfflineData | undefined;

export async function fetchRecord<T>(suffix: string, signal: AbortSignal):Promise<T> {
  if (offline) {
    embedded ??= JSON.parse(offline.textContent || "{}") as OfflineData;
    const name = suffix ? suffix.slice(1)+".json" : "comparison.json";
    const item = embedded[name];
    if (!item) throw new Error("离线快照缺少 "+name);
    const bytes = Uint8Array.from(atob(item.base64), ch => ch.charCodeAt(0));
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256",bytes));
    signal.throwIfAborted();
    if (Array.from(hash,b=>b.toString(16).padStart(2,"0")).join("")!==item.sha256) {
      throw new Error("离线快照的文件校验失败，请重新导出。");
    }
    return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
  }
  const response = await fetch("/api/modal-comparison" + suffix, {signal, cache:"no-store"});
  if (!response.ok) throw new Error(response.status === 404
    ? "未挂载实机记录。请使用附有两版运行归档的本地工作台。"
    : "运行归档校验失败，已停止显示。请核对清单与文件摘要。");
  return response.json();
}

export function useArchive(view:Navigation["view"]) {
  const [record, set] = useState<{data:Comparison; models:Partial<Record<Rev,Model>>}>();
  const [error, fail] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const ac = new AbortController();
    const load = async () => {
      const data = await fetchRecord<Comparison>("", ac.signal);
      const revisions: Rev[] = view === "comparison" ? ["R04","R05"] : [view];
      const models:Partial<Record<Rev,Model>> = {};
      await Promise.all(revisions.map(async rev => {
        const run = runOf(data, rev);
        const m = await fetchRecord<Model>("/" + rev, ac.signal);
        if (run.revision!==rev || m.revision!==rev || m.run!==run.run_id || m.job!==run.job_id ||
          m.ticket!==run.ticket_id || m.hashes["review.json"]!==run.review_sha256 ||
          Object.entries(run.source_sha256).some(([name,hash])=>m.hashes[name]!==hash) ||
          !Object.entries(run.result_sha256).some(([name,hash])=>name.endsWith(".vtu") && m.vtu_sha256===hash) ||
          m.fields.length!==6 || m.fields.some((f,i)=>f.mode!==i+1 || Number(f.dat_hz)!==run.frequencies_hz[i] ||
            f.covered_nodes!==run.nodes || f.vectors.length!==m.points.length)) {
          throw new Error(rev+" 的输入、运行或振型与对比记录不一致，已停止显示。");
        }
        models[rev]=m;
      }));
      if (!ac.signal.aborted) set({data,models});
    };
    void load().catch(e => {
      if (!ac.signal.aborted) fail(e instanceof Error ? e.message : "本机运行记录不可用");
    });
    return () => ac.abort();
  }, [view, attempt]);
  return {record, error, retry:()=>{fail("");retry(n=>n+1)}};
}
