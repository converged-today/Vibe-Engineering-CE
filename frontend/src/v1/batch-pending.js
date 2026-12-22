// 第 05 章。只缓存查回执所需的标识。恢复后须重新核对原批次，不能从这里取得执行许可。
const fallback=new Map()
const limit=20
const batch=id=>typeof id==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(id)
const key=id=>typeof id==='string'&&id.length<=256&&id.trim()&&!/[\x00-\x1f]/.test(id)

function indexRow(command,system,stored=false){
  if(!command||typeof command!=='object'||Array.isArray(command))return
  const {batch_id,system_id,targets,retry_of=null,plan_sha256,revision}=command
  if(!batch(batch_id)||system_id!==system||!Number.isSafeInteger(revision)||revision<1||
    typeof plan_sha256!=='string'||!/^[a-f0-9]{64}$/.test(plan_sha256)||
    !Array.isArray(targets)||targets.length<1||targets.length>8||
    retry_of!==null&&(!batch(retry_of)||retry_of===batch_id||targets.length!==1))return
  const selected=[],seen=new Set()
  for(const item of targets){
    if(!key(item?.analysis_id)||!key(item?.case_id)||stored&&Object.keys(item).length!==2)return
    const target={analysis_id:item.analysis_id,case_id:item.case_id}
    const id=JSON.stringify(target)
    if(seen.has(id))return
    seen.add(id)
    selected.push(target)
  }
  const row={batch_id,system_id,targets:selected,retry_of,plan_sha256,revision}
  if(stored&&Object.keys(command).some(k=>!Object.hasOwn(row,k)))return
  return row
}

export function pendingBatches(session,system_id){
  const {workspace,projectId}=session
  const active=()=>key(workspace)&&key(projectId)&&key(system_id)&&
    session.workspace===workspace&&session.projectId===projectId
  const id=active()?'ve.pending-batches.'+JSON.stringify([workspace,projectId,system_id]):''
  function read(){
    if(!active())return []
    const retained=fallback.get(id)
    let raw=retained?.raw
    if(!retained?.dirty){
      try{
        raw=sessionStorage.getItem(id)
        fallback.delete(id)
      }catch{ /* 存储权限可能在本页打开后才被撤销 */ }
    }
    try{
      if(!raw||raw.length>262144)return []
      const rows=JSON.parse(raw)
      if(!Array.isArray(rows)||rows.length>limit)return []
      const seen=new Set(),result=[]
      for(const item of rows){
        const row=indexRow(item,system_id,true)
        if(!row)continue
        if(seen.has(row.batch_id))return []
        seen.add(row.batch_id)
        result.push(row)
      }
      if(!retained?.dirty)fallback.set(id,{raw:JSON.stringify(result)})
      return result
    }catch{return []}
  }
  function replace(rows){
    const raw=JSON.stringify(rows)
    try{
      if(rows.length)sessionStorage.setItem(id,raw)
      else sessionStorage.removeItem(id)
      if(rows.length)fallback.set(id,{raw})
      else fallback.delete(id)
    }catch{
      // 配额不足或浏览器禁用了会话存储。清空失败时也要遮住旧记录。
      fallback.set(id,{raw,dirty:true})
    }
  }
  function save(command){
    if(!active())return false
    const row=indexRow(command,system_id)
    if(!row)return false
    const rows=read(),old=rows.find(item=>item.batch_id===row.batch_id)
    if(old)return JSON.stringify(old)===JSON.stringify(row)
    replace([row,...rows].slice(0,limit))
    return true
  }
  function clear(batch_id){
    if(!batch(batch_id)||!active())return
    const rows=read(),next=rows.filter(item=>item.batch_id!==batch_id)
    if(next.length!==rows.length)replace(next)
  }
  return {save,read,clear}
}
