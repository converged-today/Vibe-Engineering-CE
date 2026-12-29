// V1 渲染器按依赖顺序注册到同一工作台。应用由本机 API 恢复，不加载离线原型 HTML。
import './base.css'
import './setup.css'
import {installSetup} from './setup.js'
import './directory.css'
import './flow.css'
import './cae.css'
import './library.css'
import './revisions.css'
import './trial_ui.css'
import './assets.js'
import './icons.js'
import './parts.js'
import './shell.js'
import './tab-menu.js'
import './tab-menu.css'
import './catalog.js'
import './directory.js'
import './work.js'
import './records.js'
import './jobs.js'
import './agent.js'
import './plugin-center.js'
import './library.js'
import {assistantClient} from './assistant-client.js'
import {scheduleReviews} from './script-reviews.js'
import './script-reviews.css'
import {caseEvidence} from './external-evidence.js'
import {benchKind,openBench} from './analysis-bench.js'
import {canSimulate,openSimulation} from './analysis-trials.js'
import './cae.js'
import './flow.js'
import './revisions.js'
import './sc_sample.js'
import './native.js'
import './sc_view.js'
import './viewer.js'
import './trials.js'
import './trial_ui.js'
import './trial_panels.js'
import './trial_workspace.js'
import {openSession} from './session.js'
import {recoveryDialog, offerExport} from './recovery.js'
import {connectScheduler} from './scheduler.js'
import {connectTickets} from './tickets.js'
import {installStepMesh} from './step.js'
import {mountEvidence} from './evidence.tsx'
import '@fontsource-variable/inter/index.css'
import '@fontsource-variable/noto-sans-sc/index.css'
import './desktop.css'

const view = window.VE
try {
  view.session = await openSession(view)
  document.documentElement.classList.toggle('ve-desktop',view.session.desktop)
  view.assist = assistantClient(view)
  view.caseEvidence = (node,id,modeIndex,field) => caseEvidence(view,node,id,modeIndex,field)
  view.benchKind = benchKind
  view.openBench = node => openBench(view,node)
  view.canSimulate = node => canSimulate(view,node)
  view.openSimulation = (node,validation=false) => openSimulation(view,node,validation)
  view.recoveryDialog = recoveryDialog
  view.scheduler = connectScheduler(view)
  view.tickets = connectTickets(view)
  installStepMesh(view)
  view.evidence = el => mountEvidence(el, view.tickets)
  view.start(view.session.state)
  await view.session.flush()
  installSetup(view)
  scheduleReviews(view)
} catch (error) {
  const shell = document.getElementById('shell')
  const message = document.createElement('p')
  message.className = 've-note'
  message.setAttribute('role', 'alert')
  message.textContent = '未打开工作台。' + error.message
  const retry = document.createElement('button')
  retry.className = 'btn'
  retry.textContent = '重新打开'
  retry.onclick = () => location.reload()
  message.append(' ', retry)
  shell.replaceChildren(message)
  await offerExport(message,error.archiveScope)
}
