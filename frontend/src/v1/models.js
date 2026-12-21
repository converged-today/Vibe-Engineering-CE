import {isMechanics,mechanicsName,describeMechanics} from './mechanics-results.js'
import {fingerprint} from './portable.js'
import {isContact,describeContact} from './contact-results.js'

export const analysisName = model => isMechanics(model)?mechanicsName(model.analysis):isContact(model) ? '接触静力' : model.analysis === 'static' ? '静力分析' : '模态分析'

export function selectModel(view, request, confirm) {
  view.modal('运行 · 本地 INP',`
    <label class="ve-field">选择完整的 CalculiX 输入文件
      <input id="model-file" type="file" accept=".inp" aria-label="选择 INP 模型">
    </label>
    <div class="ve-note">支持 C3D4、C3D8、C3D10 线弹性实体的模态或静力分析，限 2 MiB。请核对材料、支承和单位制。导入只检查并冻结输入，独立实算不会改变当前分析或已采用结果。</div>
    <p role="alert" class="ve-red"></p>
    <div class="ve-act">${view.button('close','取消','','btn')}<button id="model-check" class="primary" disabled>检查输入</button></div>
  `,body=>{
    const file = body.querySelector('#model-file')
    const go = body.querySelector('#model-check')
    const status = body.querySelector('[role=alert]')
    file.onchange = () => {go.disabled = !file.files.length;status.textContent = ''}
    go.onclick = async () => {
      const source = file.files[0]
      if (go.disabled || !source) return
      go.disabled = file.disabled = true
      status.textContent = ''
      go.textContent = '正在检查…'
      try {
        if (!/\.inp$/i.test(source.name) || source.size > 2*1024*1024) throw Error('请选择不超过 2 MiB 的 .inp 文件。')
        const bytes = await source.arrayBuffer()
        const content = new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes)
        const hash = await fingerprint(bytes)
        if (!body.isConnected) return
        const model = await request('/models',{name:source.name,content})
        if (!body.isConnected) return
        if (!model.model_id || model.input_sha256 !== hash) throw Error('冻结的输入与所选文件不一致。')
        confirm(model)
      } catch (error) {
        status.textContent = error.message
        file.disabled = go.disabled = false
        go.textContent = '检查输入'
      }
    }
  },520)
}

export function describeModel(model,esc) {
  if (isMechanics(model)) return describeMechanics(model,esc)
  if (isContact(model)) return describeContact(model,esc)
  const mesh = Number.isInteger(model.nodes) && Number.isInteger(model.elements)
    ? model.nodes+' 个节点 · '+model.elements+' 个单元 · ' : ''
  const types = model.element_types?.join('、') || ''
  const modes = model.analysis === 'frequency' && model.modes ? ' · '+model.modes+' 阶' : ''
  return `<div class="ve-row"><b class="ve-ellipsis">${esc(model.name)}</b><span class="ve-tag">本机实算</span></div>
    <p>${mesh}${analysisName(model)}${esc(modes)} · CalculiX 2.24</p>
    ${types?`<p class="ve-sub">${esc(types)} · ${esc(model.constrained_dofs)} 个约束自由度</p>`:''}
    ${model.materialSummary?`<p class="ve-sub" data-modal-source>${esc(model.materialSummary)}</p>`:''}
    ${model.ignored_materials?.length?`<p class="ve-note" data-unassigned>未指派材料 · ${esc(model.ignored_materials.slice(0,10).join('、'))}${model.ignored_materials.length>10?' 等 '+model.ignored_materials.length+' 项':''}。不参与本次计算。</p>`:''}
    ${model.supportSummary?`<p>${esc(model.supportSummary)}</p>`:''}
    <div class="ve-note">按文件中的单位制运行冻结模型。独立保存本次输出，未与当前设计建立区域映射，不自动采信。</div>
    <p class="ve-sub" style="overflow-wrap:anywhere">输入 SHA-256　${esc(model.input_sha256)}</p>
    <p class="ve-sub" style="overflow-wrap:anywhere">求解文件 SHA-256　${esc(model.normalized_sha256)}</p>`
}
