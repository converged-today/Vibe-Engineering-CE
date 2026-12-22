import {fingerprint, getBytes, getCAD} from './portable.js'

// 干净源码包不随附 R04，保持用户导入和受管历史可独立打开。
const sourceURL=import.meta.glob('./native-revision-A.json',{
  eager:true,query:'?url&no-inline',import:'default'
})['./native-revision-A.json']

export function requireSource() {
  if(!sourceURL)throw Error('此构建未附 A 前端盖 R04 源件。可使用自有模型，或在有权使用原件的环境重新构建。')
}

// scripts/m0_solidcraft.mjs 生成的公开 A 件。只带 R04 源码，摘要限制适配器的
// 适用范围。R05 与两份 STEP 均由当前编辑器生成，不能用摘要代替读回测量。
const build = '0.64.0-4eaee762965508a4'
const pair = {
  R04: {
    rib:4, native:'78c23af60eb371e5fedc1af54e87915d61d9b86b5f89644ee9d005d5017ef429',
    step:'fee62ccb2a84cd143eaf54515682b0da2bac02edb36b434b6445f312a194ebe9',
  },
  R05: {
    rib:5, native:'d8b890cf430ec0296f7e1c5a4450580d92e2ef5629485fce84b1e23126428340',
    step:'14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804',
  },
}
const bytes = text => new TextEncoder().encode(text)
const hash = text => fingerprint(bytes(text))
const close = (a,b) => Number.isFinite(a) && Math.abs(a-b)<=1e-5
// 底板减中心孔与八孔，再加八条等宽筋。与 m0_geometry.py 共用 1e-5 绝对公差。
const volume = rib => (60**2 - 12**2 - 8*4**2)*Math.PI*6 + 8*22*rib*6
const source = pair.R04.native
export const drive = {name:'ribThickness',expression:'5 mm',unit:'mm',source_sha256:source}

export async function loadKernel(view,frame) {
  if (!view.session.hasKit) throw Error('未挂载 SolidCraft，请用 --personal-kit 指定本机 V1 目录。')
  const response = await fetch('/SolidCraft/build.json',{cache:'no-store'})
  if (!response.ok || (await response.json()).version!==build) throw Error('请核对 V1 的 SolidCraft 0.64.0 构建。')
  await view.loadSC()
  if (!frame.isConnected) throw Error('设计页已关闭。')
  return window.mountSolidCraft(frame)
}

export async function readSource() {
  requireSource()
  const response = await fetch(sourceURL,{cache:'no-store'})
  if (!response.ok) throw Error('缺少公开 A 前端盖 R04 源件，请检查工作台安装。')
  // Windows 检出可能使用 CRLF，SolidCraft JSON 导出固定为 LF。
  const text = (await response.text()).replaceAll('\r\n','\n')
  let doc
  try {doc=JSON.parse(text)} catch {throw Error('R04 源件已损坏，请恢复原生文件。')}
  if (doc?.units!=='mm' || doc.params?.[0]?.unit!=='mm') throw Error('源件单位未知或不为 mm，请核对原生文件。')
  if (await hash(text)!==source) throw Error('R04 外部源件已修改，请恢复公开原件后重试。')
  return text
}

function checkBody(body,rib) {
  if (!body?.closed || body.kernel?.shells!==1 || body.faces!==52 || body.face_types?.cylinder!==10) {
    throw Error('端盖未形成完整的闭合实体，请检查筋和孔。')
  }
  const {min,max} = body.bbox
  if (![-60,-60,0,60,60,12].every((v,i)=>close(i<3?min[i]:max[i-3],v))) {
    throw Error('包围盒与源件不符，应为 120 × 120 × 12 mm。')
  }
  if (!close(body.volume_mm3,volume(rib))) throw Error('端盖体积与驱动值不符。')
}

async function inspect(api,rib) {
  const state = await api.inspect({measure:true,timeline:'summary'})
  const params = state.params.filter(p=>p.name===drive.name)
  const p = params[0]
  if (state.units!=='mm' || p?.unit!=='mm') throw Error('原生文档或参数单位未知，应为 mm。')
  if (params.length!==1 || p.error!==null || p.expression!==rib+' mm' || p.value!==rib) {
    throw Error('ribThickness 驱动值回读不一致。')
  }
  if (state.timeline.length!==13 || state.bodies.length!==1) throw Error('重建失败，应有 13 个特征和单一实体。')
  checkBody(state.bodies[0],rib)
  return state.bodies[0]
}

async function reopen(api,text,name,rib) {
  const loaded = await api.request('document.import',{name,text})
  if (loaded?.errors!==0 || loaded.features!==13) throw Error('SolidCraft 重建失败，请核对原生特征。')
  return inspect(api,rib)
}

export async function preview(api,base,rev) {
  await reopen(api,base,rev,4)
  if (rev==='R05') {
    const {name,unit,expression} = drive
    const change = await api.execute('parameters.change',{name,unit,expression}).catch(error=>{
      throw Error('加强筋重建失败 · '+(error.message || String(error)))
    })
    if (change?.errors?.length || change?.value!==5) throw Error('加强筋重建失败，请重试。')
    await inspect(api,5)
  }
  return exportNative(api,rev)
}

async function exportNative(api,rev) {
  const doc = await api.request('document.export')
  if (doc.format!=='json' || await hash(doc.text)!==pair[rev].native) {
    throw Error('原生件与选定的端盖版本不一致，请重新打开。')
  }
  return doc.text
}

// 在页内卷重新插入刚写出的 STEP。按回执中的新实体名定位，不能误读原生实体。
// 后面重新打开纯原生件，绝不把临时插入特征写入历史。
async function exchange(api,rev,body) {
  const meta = await api.execute('file.export_step',{path:rev+'.step'})
  if (meta.format!=='Step' || meta.skipped?.length || meta.warnings?.length) throw Error('STEP 导出不完整。')
  const added = await api.execute('file.insert_step',{path:meta.path,reader:'solidcraft',link:false})
  const state = await api.inspect({measure:true,timeline:'summary'})
  if (added.warnings?.length || added.created_bodies?.length!==1 || state.bodies.length!==2 ||
      added.created_bodies[0]===body.name) throw Error('STEP 回读未得到单一独立实体。')
  const imported = state.bodies.find(b=>b.name===added.created_bodies[0])
  checkBody(imported,pair[rev].rib)
  if (!close(imported.volume_mm3,body.volume_mm3)) throw Error('STEP 与原生实体体积不一致。')
  const doc = await api.request('document.export')
  const text = JSON.parse(doc.text).features.at(-1).step
  if (!text?.includes('SI_UNIT(.MILLI.,.METRE.)')) throw Error('STEP 长度单位未知，应为 mm。')
  const step = bytes(text)
  if (step.length!==meta.bytes || await fingerprint(step)!==added.content_sha256 ||
      added.content_sha256!==pair[rev].step) throw Error('STEP 内容与当前端盖版本不一致。')
  return {step,stepVolume:imported.volume_mm3}
}

export async function verify(api,text,rev) {
  const {rib,native,step:expected} = pair[rev]
  if (await hash(text)!==native) throw Error('端盖原生文件与设计索引不符。')
  const body = await reopen(api,text,rev,rib)
  const {step,stepVolume} = await exchange(api,rev,body)
  await reopen(api,text,rev,rib)
  await exportNative(api,rev)
  const size = body.bbox.max.map((v,i)=>+(v-body.bbox.min[i]).toFixed(6))
  const metadata = {
    kind:'solidcraft-cover-v1',name:'A 前端盖',rev,rib,units:'mm',
    native_sha256:native,step_sha256:expected,source_sha256:source,
    volume_mm3:body.volume_mm3,size_mm:size,solids:1,build,
  }
  return {metadata,step,stepVolume}
}

export function checkIndex(cover) {
  const {records,draft} = cover ?? {}
  if (!Array.isArray(records) || records.length>2) throw Error('端盖设计索引异常，请核对备份。')
  for (const [i,row] of records.entries()) {
    const m = row?.metadata, rev = i?'R05':'R04', entry = pair[rev]
    if (m?.rev!==rev || m.kind!=='solidcraft-cover-v1' || m.name!=='A 前端盖' ||
        m.rib!==entry.rib || m.units!=='mm' || m.build!==build || m.source_sha256!==source ||
        m.native_sha256!==entry.native || row.native?.blob_sha256!==entry.native ||
        m.step_sha256!==entry.step || row.step?.blob_sha256!==entry.step ||
        m.solids!==1 || !close(m.volume_mm3,volume(entry.rib)) || JSON.stringify(m.size_mm)!=='[120,120,12]') {
      throw Error(rev+' 设计索引与原生件或 STEP 不符，请核对工程备份。')
    }
  }
  if (draft!=null && (records.length!==1 || !Object.entries(drive).every(([k,v])=>draft[k]===v))) {
    throw Error('草稿输入或来源不符，请检查 ribThickness 和单位。')
  }
}

export async function savedFiles(workspace,row) {
  const text = await getCAD(workspace,row.native.blob_sha256)
  const step = await getBytes(workspace,row.step.blob_sha256)
  return {text,step}
}
