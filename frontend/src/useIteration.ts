import { useEffect, useRef, useState } from "react";
import type { IterationAction, IterationState } from "./iteration";
import type { SurfaceModel } from "./ModalViewport";

type State = IterationState & {id: string; proposals: string[]};
type Resource = {key: string; model?: SurfaceModel; error?: string};
export const linked = !!document.querySelector('meta[name="ve-iteration"]');
const inProgress = (s?: State) => !!s && ["editing","preparing","running"].includes(s.phase);
const message = (e: unknown) => e instanceof Error ? e.message : "本机服务不可用";
async function read<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/iteration" + url, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.detail || body.error?.message || "请求未完成");
  return body;
}

export function useIteration() {
  const [state, setState] = useState<State>();
  const [error, notify] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [nonce, reload] = useState(0);
  const lock = useRef(false);
  const serial = useRef(0);
  const busy = waiting || inProgress(state);

  function accept(next: State) {
    setState(next);
    // 刷新和返回同一工作台时保留本页选定的提案。
    const url = new URL(location.href);
    url.searchParams.set("proposal",next.id);
    history.replaceState(null, "", url);
  }
  async function sync(id?: string) {
    if (lock.current) return false;
    const ticket = ++serial.current;
    try {
      const next = await read<State>(id ? "?id="+encodeURIComponent(id) : "");
      if (ticket !== serial.current) return;
      accept(next);
      notify("");
      reload(c => c+1);
      return true;
    } catch(e) { if (ticket === serial.current) notify(message(e)); return false; }
  }
  useEffect(() => {
    if (linked) void sync(new URLSearchParams(location.search).get("proposal") || undefined);
    return () => { serial.current++; };
  }, []);
  useEffect(() => {
    if (!inProgress(state) || waiting) return;
    const timer = setInterval(() => void sync(state?.id), 1500);
    return () => clearInterval(timer);
  }, [state?.id,state?.phase,waiting]);

  async function act(action: IterationAction, data: Record<string, unknown> = {}) {
    if (!state || busy || lock.current) return;
    lock.current = true;
    const ticket = ++serial.current;
    setWaiting(true);
    notify("");
    const payload = { ...data, id:state.id, version:state.version,
      ...(["discard","publish"].includes(action) ? {draft_id:state.draft?.id} : {}),
      ...(["adopt","prepare"].includes(action) ? {release_id:state.release?.id} : {}),
      ...(["confirm","run"].includes(action) ? {sha256:state.review?.sha256} : {}) };
    try {
      const next = await read<State>("/"+action, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)});
      if (ticket===serial.current) accept(next);
    } catch(e) {
      // 写请求中断时只查询状态，绝不自动重交。
      try {
        const next = await read<State>("?id="+state.id);
        if (ticket===serial.current) accept(next);
      } catch { /* 保留写请求提示 */ }
      notify(message(e));
    } finally {
      lock.current = false;
      setWaiting(false);
    }
  }
  async function create() {
    if (!state || busy || lock.current) return false;
    lock.current=true;
    ++serial.current;
    setWaiting(true);
    try {
      const body=JSON.stringify({id:state.id,version:state.version});
      const next=await read<State>("/new",{method:"POST",headers:{"Content-Type":"application/json"},body});
      accept(next);
      notify("");
      return true;
    } catch(e) {notify(message(e));return false;}
    finally {lock.current=false;setWaiting(false);}
  }
  return {state, error, busy, act, sync, create, nonce};
}

export type Controller = ReturnType<typeof useIteration>;

export function useSurface(controller:Controller, kind:"cad"|"cae", active:boolean) {
  const {state:s, nonce} = controller;
  const [entry, set] = useState<Resource>();
  const key = s && !s.unverified && !inProgress(s) ? [s.id,s.version,nonce,kind].join("/") : "";
  useEffect(() => {
    if (!s || !active || !key || (entry?.key === key && entry.model)) return;
    const abort = new AbortController();
    read<SurfaceModel>("/model/"+kind+"?id="+s.id+"&version="+s.version, {signal:abort.signal})
      .then(model=>{ if (!abort.signal.aborted) set({key,model}); })
      .catch(e=>{ if (!abort.signal.aborted) set({key,error:message(e)}); });
    return () => abort.abort();
  }, [active,key]);
  return {model: entry?.key===key ? entry.model ?? null : null,
    error: (entry?.key===key && entry.error) || (s?.unverified && s.error) || controller.error};
}
