import { useEffect, useRef, useState } from "react";
import type { Controller } from "./useIteration";
import type { Model } from "./modalData";
import type { ConditionPairing, ValidationData, ValidationPage } from "./validation";

export const isValidation = (page:string):page is ValidationPage =>
  page==="decision" || page==="conditions" || page==="four";

async function request<T>(url:string, options?:RequestInit):Promise<T> {
  const res=await fetch("/api/iteration/validation"+url,{cache:"no-store",...options});
  const body=await res.json();
  if (!res.ok) throw new Error(body.detail || body.error?.message || "工况或评审资料不可用");
  return body;
}
const message=(e:unknown)=>e instanceof Error ? e.message : "本机服务未响应";
const active=(d?:ValidationData)=>!!d && ["preparing","confirming","running"].includes(d.four.phase);
type Assets = {key:string; eight?:Model; four?:Model; pairing?:ConditionPairing; error?:string};

export function useValidation(controller:Controller,page:string) {
  const {state:s,nonce}=controller;
  const key=s?.release && !s.unverified ? [s.id,s.release.id,s.version,nonce].join("/") : "";
  const [snapshot,set]=useState<{key:string;data:ValidationData}>();
  const [assets,show]=useState<Assets>();
  const [error,tell]=useState("");
  const [waiting,wait]=useState(false);
  const ticket=useRef(0);
  const lock=useRef(false);
  const data=key && snapshot?.key===key ? snapshot.data:undefined;
  const busy=waiting || active(data);
  const current=useRef(key);
  current.current=key;

  async function sync(){
    if (!key || !s || lock.current) return;
    const t=++ticket.current;
    try {
      const next=await request<ValidationData>("?id="+s.id);
      if (t!==ticket.current || current.current!==key || lock.current) return;
      if(next.id!==s.id || next.eight.version!==s.version || next.sources.release_id!==s.release?.id) {
        void controller.sync(s.id);
        return;
      }
      set({key,data:next});
      tell("");
    } catch(e) {
      if(t===ticket.current) {set(undefined); tell(message(e));}
    }
  }
  useEffect(()=>{
    tell("");
    if(key) void sync(); else set(undefined);
    return ()=>{ticket.current++};
  },[key]);
  useEffect(()=>{
    if(!key) return;
    const refresh=()=>{if (!document.hidden && !lock.current) void sync();};
    const timer=active(data) && !waiting ? setInterval(refresh,1600):undefined;
    document.addEventListener("visibilitychange",refresh);
    return ()=>{clearInterval(timer);document.removeEventListener("visibilitychange",refresh);};
  },[key,data?.four.phase,waiting]);

  async function act(action:string,args:Record<string,unknown>={}){
    if (!s || !data || busy || lock.current) return;
    lock.current=true; wait(true); tell("");
    const t=++ticket.current;
    const body=JSON.stringify({...args,id:data.id,version:data.version,release_id:data.sources.release_id,
      ...(["confirm","run"].includes(action) ? {sha256:data.four.review?.sha256} : {})});
    try{
      const next=await request<ValidationData>("/"+action,{method:"POST",headers:{"Content-Type":"application/json"},body});
      if(t===ticket.current && current.current===key) set({key,data:next});
    }catch(e){
      // 无论通信在哪一步中断都不重发写请求。
      try{
        const next=await request<ValidationData>("?id="+s.id);
        if(t===ticket.current && current.current===key) set({key,data:next});
      }catch{if(t===ticket.current) set(undefined);}
      if(t===ticket.current) tell(message(e));
      throw e;
    }finally{
      lock.current=false;wait(false);
    }
  }

  const activePage=isValidation(page);
  const modelKey=data ? [key,data.eight.review?.sha256,data.sources.eight?.run_id,
    data.four.phase,data.four.review?.sha256,data.sources.four?.run_id].join("/"):"";
  const pair=page==="conditions";
  useEffect(()=>{
    if(!data || !activePage || active(data) || !modelKey) return;
    const abort=new AbortController();
    const signal=abort.signal;
    const names:("eight"|"four"|"pairing")[]=[];
    if(data.sources.eight) names.push("eight");
    if(data.four.review && data.four.phase!=="failed") names.push("four");
    if(data.sources.four && pair) names.push("pairing");
    for(const name of names) {
      if(assets?.key===modelKey && assets[name] && !assets.error) continue;
      request<Model|ConditionPairing>("/"+name+"?id="+data.id+"&version="+data.version,{signal})
        .then(value=>{
          if(signal.aborted) return;
          show(old=>({...(old?.key===modelKey?old:{}),key:modelKey,[name]:value}));
        }).catch(e=>{if(!signal.aborted) show(old=>({...(old?.key===modelKey?old:{}),key:modelKey,error:message(e)}))});
    }
    return ()=>abort.abort();
  },[activePage,modelKey,data?.version,pair]);
  const found=assets?.key===modelKey ? assets : undefined;
  return {data,busy,error:error || found?.error || data?.four.error || "",act,sync,
    eight:found?.eight || null,four:found?.four || null,pairing:found?.pairing || null};
}
