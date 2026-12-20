// 大文档和预览先在工程目录按内容登记。旧浏览器索引只用于读取和迁移。
const base = '/api/personal/'
const digestPattern = /^[0-9a-f]{64}$/
const encode = new TextEncoder()

export async function fingerprint(bytes) {
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2,'0')).join('')
}

async function exchange(workspace, path, body, method='POST') {
  const headers = {'X-VE-Workspace':workspace}
  if (typeof body === 'string') headers['Content-Type'] = 'application/json'
  const response = await fetch(base+path, {
    cache:'no-store', headers, method:body ? method : 'GET', body,
  })
  if (!response.ok) {
    const data = await response.json().catch(()=>({}))
    throw Error(typeof data.detail === 'string' ? data.detail : '无法校验工程文件，请检查本机存储。')
  }
  if (response.headers.get('X-VE-Workspace') !== workspace) throw Error('工程已切换，请重新打开。')
  return response
}

export function putCAD(workspace, text) {
  return putBytes(workspace, encode.encode(text))
}

export async function putBytes(workspace, bytes) {
  const hash = await fingerprint(bytes)
  await exchange(workspace, 'blobs/'+hash, bytes, 'PUT')
  return {blob_sha256:hash}
}

export async function getBytes(workspace, hash) {
  if (!digestPattern.test(hash)) throw Error('CAD 文件索引无效。')
  const response = await exchange(workspace,'blobs/'+hash)
  const bytes = await response.arrayBuffer()
  if (await fingerprint(bytes) !== hash) throw Error('CAD 文件摘要不匹配，已停止打开。')
  return bytes
}

export async function getCAD(workspace, hash) {
  const bytes = await getBytes(workspace,hash)
  return new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes)
}

// 一份原生文档可同时被节点、方案、历史和快照引用。只在备份的副本上替换旧 key。
async function resolveFiles(view, workspace, state, verify) {
  const files = new Set(), legacy = new Map()
  const objects = [state], seen = new Set()
  while (objects.length) {
    const value = objects.pop()
    if (!value || typeof value !== 'object' || seen.has(value)) continue
    seen.add(value)
    if (Object.hasOwn(value,'blob_sha256')) {
      if (!digestPattern.test(value.blob_sha256)) throw Error('CAD 文件索引无效。')
      files.add(value.blob_sha256)
    } else if (Object.keys(value).length === 1 && /^(sc|shot)[a-z0-9]+$/.test(value.key)) {
      const {key} = value
      if (!legacy.has(key)) legacy.set(key, await putCAD(workspace,await view.readLegacyCAD(workspace,key)))
      Object.assign(value,legacy.get(key))
      delete value.key
      files.add(value.blob_sha256)
    } else {
      for (const item of Object.values(value)) objects.push(item)
    }
  }
  if (verify) for (const hash of files) await getBytes(workspace,hash)
  return files.size
}

export async function exportBackup(view, workspace, source, filename) {
  const state = view.exportState(source)
  const count = await resolveFiles(view,workspace,state,false)
  if (!count) {
    view.download(JSON.stringify({format:'VE-P1',state}),filename+'.json')
    return
  }
  const response = await exchange(workspace,'portable/export',JSON.stringify({state}))
  const file = await response.blob()
  const save = () => view.download(file,filename+'.zip','application/zip')
  if (!view.session) {
    save()
    return
  }
  view.modal('导出备份',`
    <div class="ve-row"><b>${view.esc(state.nodes[0].name)}</b><div class="ve-fill"></div>
    <span class="ve-tag">${(file.size/1048576).toFixed(2)} MiB</span></div>
    <p>包含当前系统及 ${count} 份去重的设计文件、网格或预览。请确认设计资料可携出。</p>
    <div class="ve-note">外部链接、实机求解文件、对话和执行授权不随包迁移。建议另存到其他磁盘。</div>
    <div class="ve-act">${view.button('close','取消','','btn')}<button id="save-portable" class="primary">导出备份</button></div>
  `,body=>{
    body.querySelector('#save-portable').onclick = () => {save();view.close()}
  })
}

function validateCopy(value,zip,depth=0) {
  if (!value || typeof value !== 'object') return
  if (depth>60) throw Error('备份层级过深。')
  for (const [key,item] of Object.entries(value)) {
    if (['__proto__','constructor','prototype'].includes(key)) throw Error('备份包含保留字段。')
    if ((key==='key' && /^(sc|shot)[a-z0-9]+$/.test(item) && Object.keys(value).length===1) ||
        (key==='blob_sha256' && !zip)) throw Error('缺少随包 CAD 文件，请从原设备重新导出 ZIP 备份。')
    if (['scDraft','modelRef','preview','ref'].includes(key) && item && typeof item==='object' && Object.hasOwn(item,'key')) {
      throw Error('备份不能直接读取此设备的 CAD 文件。')
    }
    if (typeof item==='string' && /<\s*\/?\s*[a-z][^>]*>/i.test(item) && key!=='text') throw Error('备份包含未经核验的标记。')
    validateCopy(item,zip,depth+1)
  }
}

function validateSystem(state) {
  const parents = new Map()
  for (const node of state.nodes) {
    if (typeof node.name!=='string' || parents.has(node.id) || Object.hasOwn(Object.prototype,node.id)) {
      throw Error('备份中的对象无效或重复。')
    }
    parents.set(node.id,node.parent)
  }
  const done = new Set()
  for (const id of parents.keys()) {
    const chain = new Set()
    for (let at=id;at && !done.has(at);at=parents.get(at)) {
      if (!parents.has(at) || chain.has(at)) throw Error('工程目录缺少上级对象或存在循环引用。')
      chain.add(at)
    }
    for (const key of chain) done.add(key)
  }
  for (const part of Object.values(state.vt?.parts || {})) {
    if (!part.entries || !Object.hasOwn(part.entries,part.active)) throw Error('找不到当前设计方案。')
  }
  delete state.recoveredFrom
  for (const snapshot of state.snaps||[]) validateSystem(snapshot.data)
}

export async function openBackup(view, file) {
  const workspace = view.session.workspace
  const zip = /\.zip$/i.test(file.name)
  let state
  if (zip) {
    const response = await exchange(workspace,'portable/import',file)
    state = (await response.json()).state
  } else {
    if (file.size > 1048576) throw Error('JSON 备份过大，请选择已校验的 ZIP 包。')
    const data = JSON.parse(await file.text())
    if (data.format === 'VE-P1') state = data.state
  }
  if (!Array.isArray(state?.nodes) || state.nodes[0]?.id !== 'engine' ||
      state.nodes.some(n=>!n || !/^[a-zA-Z0-9_-]+$/.test(n.id)) ||
      !Array.isArray(state.runs) || !Array.isArray(state.cadVersions) || !state.enabled) {
    throw Error('备份的工程结构不完整，请选择工作台导出的文件。')
  }
  validateCopy(state,zip)
  validateSystem(state)
  return view.exportState(state)
}

export async function verifyCheckpoint(view,source) {
  await resolveFiles(view,view.session.workspace,source,true)
}
