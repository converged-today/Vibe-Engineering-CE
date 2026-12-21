import {createElement} from 'react'
import {createRoot} from 'react-dom/client'
import {flushSync} from 'react-dom'
import {watchMount} from './statics-viewport.js'
import {prepare} from './mesh-quality-data'
import {QualityPanel} from './mesh-quality-panel'
import './mesh-quality.css'

// 入口只接收同一响应的已验报告。选择、预警、相机与导出均限于本次弹窗。
export function openMeshQuality(view,report,onBack) {
  const title='网格质量与收敛'
  const back=()=>{view.close();onBack()}
  let data
  try {
    data=prepare(report)
  } catch (error) {
    view.modal(title,`<div role="alert" class="ve-red" data-quality-error>无法显示网格质量。已停止读取报告。${view.esc(error.message)}</div>
      <div class="ve-act"><button class="btn" data-quality-back>${view.ico('arrow-left')}返回网格设置</button></div>`,
    body=>{body.querySelector('[data-quality-back]').onclick=back})
    return
  }
  view.modal(title,'<div class="mq-host"></div>',body=>{
    const host=body.querySelector('.mq-host')
    const root=createRoot(host)
    watchMount(host,()=>root.unmount())
    flushSync(()=>root.render(createElement(QualityPanel,{data,back})))
  },1160)
}
