import {assistantPanel} from './assistant-panel.js'
import {bracketPlan} from './bracket.js'

(function(){
'use strict'
const V=window.VE,{esc:E,ico:I,node:N,button:B,modal:M,open:O,toast:T,close:C,render:R,date:D}=V,$=id=>document.getElementById(id),S=()=>V.s
const suggestions=['把气缸体加强筋改到 5 mm，检查变更影响','给气缸体创建静力与模态分析','一阶频率满足要求吗？','解释作业失败并查看日志']
let granted=''
const panel=assistantPanel(V,agent,memory,()=>{granted=''},()=>!!$('veagent'))
const prompts=()=>panel.builtinCodex()?['四孔双筋支架建模需要哪些尺寸？','如何检查螺栓孔边距与加强筋间隙？','解读模态结果时，需要我提供哪些数据？']:panel.online()?['解释当前对象的配置与待核对项','哪些输入缺失或存在映射歧义？','说明本次调整的影响范围']:!V.isExample()?['查看工程资料','查看插件和求解器','查看作业日志']:N('block')?suggestions:N('cap')?['检查前端盖八孔固定支承','如果只固定四个孔，原结果还适用吗？','给前端盖创建静力与模态分析','解释作业失败并查看日志']:['给当前对象创建静力与模态分析','查看插件和求解器','解释作业失败并查看日志','查看工程资料']
function agent(){
let s=S(),n=N(s.selected)||N('engine'),pane=$('veagent')
if(!pane)return
if(['archive','cadHistory','caeHistory'].includes(V.active()?.k))return
if(['evidence','staticResult'].includes(V.active()?.k)){pane.innerHTML='<div class="ve-note">实机归档只读 · 返回工作区后可继续使用工程助手</div>';return}
if(V.active()?.vtLook){pane.innerHTML='<div class="ve-note">历史只读 · 返回工作区后可继续使用工程助手</div>';return}
const pos=V.selectedPosition?.(s)
if(pos){pane.innerHTML='<div class="ve-note">'+E(pos.name)+' · '+E(pos.rev)+'<br>装配引用只读 · 选择设计节点后可继续使用工程助手</div>';return}
void panel.restoreDefault()
const status=panel.status(),input=$('vask')
const focus=input&&input===document.activeElement?[input.selectionStart,input.selectionEnd]:null
const cli=panel.online(),demo=V.isExample()&&!cli&&!status,auth=demo&&granted===V.sys()
const mode=demo?B('allow',auth?'已授权 · 当前会话':'只读',auth?'shield-check':'lock-keyhole','ve-tag'):
 '<span class="ve-tag">'+I(panel.authorized()?'shield-check':'lock-keyhole')+(panel.authorized()?'本次授权':'只读')+'</span>'
const label={loading:'读取中',retest:'待测试',unavailable:'未连接'}[status]||(demo?'演示':'未连接')
const service=B(panel.available()?'cliServices':demo?'plugins:CLI':'setup',
 'CLI · '+(cli?'已连接 · '+E(panel.name()):label),'terminal',cli?'ve-sub ve-ellipsis':'ve-sub','title="选择助手服务"')
const hint=panel.builtinCodex()?'联网只读 · 仅发送本次问题和固定提示':cli?'只读咨询 · 发送前确认外发范围':({
  loading:'正在读取项目默认 CLI…',
  retest:panel.retestCodex()?'项目默认 Codex 需重新测试。仅核对原连接，不发送问题。':'项目默认 CLI 需要重新测试，请到插件与集成核对。',
  unavailable:'CLI 连接未核实。请检查本机配置或重新选择服务。'
}[status]||(demo?'离线规则演示 · 未接入模型或命令行':'未连接 CLI · 问题保留在本机，手动操作仍可用'))
const connect=!demo&&!cli&&status!=='loading'?
 B(panel.available()?'connectCodex':'setup',panel.available()?panel.retestCodex()?'重新测试 Codex':'连接 Codex':'检查本机配置','terminal','ve-q'):''
const welcome=panel.builtinCodex()?'请在问题中写明尺寸或结果。Codex 不会自动读取工程文件或历史会话。':cli?'先选择工程对象。发送前可核对服务、问题和外发范围。':demo?
 '我可以帮你检查输入、准备方案或核对指标。以下示例在本机演示。':'连接本机 CLI 后可咨询当前工程。连接和发送问题分别确认。'
const actions=cli||demo?prompts().map((x,i)=>B('ask:'+i,x,'arrow-up-right','ve-q')).join(''):
 B('docs','查看工程资料','arrow-up-right','ve-q')+B('plugins','查看插件和求解器','arrow-up-right','ve-q')+B('jobs','查看作业日志','arrow-up-right','ve-q')
pane.innerHTML=`<div class="ve-row"><h3 class="ve-row">${I('sparkles',18)} 工程助手</h3><div class="ve-fill"></div>${!V.isExample()&&panel.available()?B('scriptReviews','脚本复盘','','rsi-entry','title="脚本复盘 · RSI"'):''}${B('memory','','notebook-pen','','title="工程记忆"')}${B('chats','','history','','title="会话记录"')}${B('newchat','','plus','','title="新会话"')}</div>
<div class="ve-row"><span class="ve-tag ve-ellipsis">${I(V.typeIcon[n?.type])}${E(n?.name||'未选择对象')}</span><span class="ve-sub">${E(n?.rev)}</span></div>
<div class="ve-thread">${s.messages.length?'':`<div style="padding:var(--ve-welcome-padding,22px 4px 12px)"><strong>从当前工程开始</strong><p class="ve-sub">${welcome}</p></div>${actions}`}${s.messages.map((m,i)=>`<div class="ve-msg ${m.user?'user':''}">${!m.user?'<span class="ve-sub">工程助手　·　'+E(m.ctx)+'</span><br>':''}${E(m.text)}${m.origin&&!m.user?B('cliReference:'+i,'回看引用与证据','history','ve-q'):''}${!V.isExample()&&bracketPlan(m)?B('cliBracket:'+i,'核对尺寸并建模','box','ve-q'):''}${m.go?B('carry:'+i,E(m.title),'arrow-up-right','ve-q'):''}</div>`).join('')}${panel.controls()}${connect}</div>
<div class="ve-row">${mode}<div class="ve-fill"></div>${service}</div>
<div class="ve-prompt"><textarea id="vask" aria-label="提问" placeholder="${cli||demo?'描述目标，按 Enter 发送…':'写下问题，连接 CLI 后发送…'}"  maxlength="1600" rows="3">${E(s.chatDraft||'')}</textarea><div class="ve-row">${B('find','引用对象','at-sign','ve-sub')}<div class="ve-fill"></div>${B('send',cli||demo?'发送':'选服务','arrow-up','primary')}</div></div><div class="ve-sub">${hint}</div>`
$('vask').oninput=e=>s.chatDraft=e.target.value
if(focus){$('vask').focus({preventScroll:true});$('vask').setSelectionRange(...focus)}
$('vask').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}}
if(s.messages.length||!V.session?.desktop)pane.querySelector('.ve-thread').scrollTop=1e6
}
function send(i){
if(V.selectedPosition?.(S()))return
if(panel.status()==='loading')return T('正在读取项目默认 CLI，请稍后发送。')
if(!panel.online()&&(!V.isExample()||panel.status()))return V.actions.cliServices()
let s=S(),q=i===undefined?$('vask').value.trim():prompts()[+i]
if(!q)return
if(panel.online())return panel.preview(q)
s.chatDraft=''
let selected=N(s.selected),ctx=[selected?.name,selected?.rev].filter(Boolean).join(' '),ans={ctx},m=N('modal'),match=/(\d+(?:\.\d+)?)\s*(?:mm|毫米)/i.exec(q),kinds=V.guess(q)
function go(text,go,title,props){Object.assign(ans,{text,go,title,...props})}
if(!s.enabled.CLI)go('CLI 插件未启用。你仍可在各工作页手动编辑或运行。','plugins:CLI','查看插件')
else if(['archive','cadHistory','caeHistory'].includes(V.active().k))go('当前为只读记录。对比前请先核对当时的几何、设置和网格。','versions','查看版本历史')
else if(N('cap')&&/四个孔|四孔/.test(q))go('R04 八孔固定的 512.4 Hz 不适用于四孔。四孔历史值为 486.2 Hz，以 500 Hz 作比较时低 13.8 Hz。仅作参考时不改变正常安装判定。','req:capModalReq','核对两种工况与判据')
else if(N('cap')&&/支承|固定|八孔|端盖.*检查/.test(q)){let gaps=V.check('capModal');go(gaps.length?'请先复核 '+gaps.join('、'):'当前主工况通过示例预检。可在固定支承中查看 H01 至 H08，编辑后重新预检。','cae:capModal','打开安装模态')}
else if(match&&N('block')&&+match[1]>=1&&+match[1]<=25)go(`当前厚度 ${s.rib} mm。计划将气缸体草稿调整到 ${match[1]} mm，列出受影响的分析。保存新版本和复算均由你选择。`,'editRib','应用草稿并检查影响',{rib:+match[1]})
else if(/创建|新建|建立|配置/.test(q)&&kinds.length)go('已匹配 '+kinds.map(i=>V.kinds[i]).join('、')+'。核对工况、材料和边界后再提交。','prepare','查看预填方案',{kinds,q,parent:q.includes('前端盖')&&N('cap')?'cap':q.includes('气缸体')&&N('block')?'block':selected?.kind?selected.input:['part','assembly'].includes(selected?.type)?selected.id:'engine'})
else if(/作业|日志|失败|收敛/.test(q))go(s.jobs.find(j=>j.status==='failed')?'提取失败。核对输出字段和单位后可单独重试。':'检查任务阶段、输入版本及阻塞原因。','jobs','查看作业监控')
else if(/报告|资料|撰写/.test(q))go('动态报告跟随当前采用的证据。生成快照后可固定当时的数值与来源。',N('doc1')?'docs:doc1':'docs','打开资料')
else if(/对比|比较|差异/.test(q))go('请核对两次输入的几何、网格与边界条件，示例频率差不能单独证明改型收益。','compare','比较记录')
else if(/影响|更新|改型/.test(q)&&N('block'))go('气缸体当前查看 '+s.rev+'，总成仍引用 '+s.assembly+'。可分别勾选分析，不会自动切换总成。','impact','检查变更影响')
else if(/运行|复算|求解/.test(q)&&selected?.kind)go('将按当前已保存配置检查输入。重复运行仅作为对照。','enqueue','预检并提交演示作业',{id:selected.id})
else if(m&&/频率|达标|指标|要求/.test(q))go(`自由模态 ${m.rev} · ${m.value||'暂无有效值'}。按演示下限 ${s.threshold} Hz 单项检查，${!m.value?'待验证':parseFloat(m.value)>=s.threshold?'满足':'未满足'}。完整结论请核对指标页的范围与其他要求。`,'req:req1','核对指标')
else if(/插件|CLI|MCP|工具/i.test(q))go('可查看本机建模、求解、CLI 和扩展的启用状态与授权范围。','plugins','打开插件')
else go('此离线示例支持预填分析、作业查询、插件和报告。可输入“给当前对象创建静力与模态分析”。','help','打开演练说明')
s.messages.push({text:q,user:true},ans);V.save();agent()
if(granted===V.sys()&&ans.go==='editRib'&&!/如果|假设|假如|会怎样|是否|会如何|\?|？/.test(q))carry(s.messages.length-1)
}
function carry(i){
let s=S(),m=s.messages[+i];if(!m)return
if(!V.isExample()||panel.online()||panel.status())return T('仅在内置示例的离线演示中使用此操作。')
if(m.go==='editRib'||m.go==='enqueue'){
if(granted!==V.sys())return allow(i)
if(m.go==='enqueue')return V.run(m.id)
O('cad','block');return V.agentSetRib(m.rib)
}
if(m.go==='prepare')return V.newAnalysis(m.parent,m.kinds,m.q)
V.cmd(m.go)
}
function allow(i){
if(!V.isExample()||panel.online()||panel.status())return T('此授权仅适用于内置示例的离线演示。')
if(granted===V.sys()){granted='';agent();T('已切回只读');return}
const state=S(),session=V.session,system=V.sys()
M('本次会话授权',`<div class="ve-note">范围限于当前工程。${N('block')?'允许试改气缸体厚度并检查影响，或从选定分析提交本机演示作业。':'允许从选定分析提交本机演示作业。'}正式保存、删除、插件安装和访问外部文件均不包含。切换系统、开启新会话或刷新后撤销。</div><p>演示过程中没有外部执行。</p><div class="ve-act">${B('close','保留只读','','btn')}<button class="primary" id="vallow">授权${i!==undefined?'并继续':''}</button></div>`,()=>{$('vallow').onclick=()=>{if(S()!==state||V.session!==session||V.sys()!==system||!V.isExample()||panel.online()||panel.status())return;granted=system;C();agent();if(i!==undefined)carry(i)}})
}
function memory(){M('工程记忆',`<label class="ve-field">本工程常用约定<textarea id="memtxt" rows="7" placeholder="例如，统一使用 mm、N、MPa">${E(S().memory)}</textarea></label><div class="ve-act"><button class="primary" id="memsave">保存记忆</button></div>`,()=>{$('memsave').onclick=()=>{S().memory=$('memtxt').value;V.save();C();T('已保存至当前系统')}})}
function newchat(){panel.reset();let s=S();if(s.messages.length)s.convos.unshift({name:s.messages[0].text,time:D(),messages:s.messages});s.messages=[];s.chatDraft='';granted='';V.save();agent()}
function chats(){let s=S();M('会话记录',s.convos.map((v,i)=>B('resume:'+i,E(v.name+' · '+v.time),'message-square','ve-q')).join('')||'<div class="ve-note">新建会话后可在这里找回之前的内容。</div>')}
function resume(i){let c=S().convos.splice(+i,1)[0];newchat();S().messages=c.messages;C();agent();V.save()}
function help(){
if(!V.isExample())return M('个人开源版 · 使用说明',`<p>在项目中心创建项目并添加系统。进入系统后，可新建节点或导入模型。Ctrl + K 查找对象。</p>
<p>未连接 CLI 时可继续手动工作。连接 Codex 后，每次联网咨询前须核对并确认外发内容。</p>
${B('setup','本机配置','settings','ve-q')}${B('add','新建工程节点','plus','ve-q')}${B('import','导入 STEP','file-input','ve-q')}${B('storage','备份与恢复','hard-drive','ve-q')}
<div class="ve-act">${B('wantreset','重置演示','rotate-ccw','btn')}</div>`)
M('个人开源版 · 示例演练',`<p>从气缸体开始，双击节点进入工作页。Ctrl + K 查找对象。右上角可分屏，底栏可查看作业。</p>`+
[['cad:block','修改加强筋并保存版本','box'],['impact','检查引用，选择性更新并复算','network'],['cae:modal','检查分析树、网格、求解与结果','activity'],['new','批量创建分析','plus'],['req:req1','审查判据与来源','target'],['docs:doc1','生成可追溯的报告','file-text'],['plugins','配置工具与插件','puzzle'],['storage','备份本次演示','hard-drive']].map(([k,t,i])=>B(k,t,i,'ve-q')).join('')+
B('setup','本机配置','settings','ve-q')+
`<div class="ve-note">内置数据、示例作业和离线规则回复用于交互演练。若连接 Codex，确认发送后会真实联网，发送范围以确认页为准。${V.session.hasArchive?'从“＋”打开前端盖实机记录，可只读查证独立归档。':''}</div><div class="ve-act">${B('wantreset','重置演示','rotate-ccw','btn')}${B('storage','备份与恢复','hard-drive','btn')}</div>`,null,530)}
V.agent=agent;V.deauthorize=()=>{granted='';return panel.deauthorize()}
Object.assign(V.actions,{help,memory:panel.memory,chats,newchat,resume,allow:()=>allow(),send:()=>send(),ask:send,carry,wantreset:()=>M('重置当前工作区的示例',`<p>将丢弃内置示例系统中的修改和示例作业，恢复初始样例。自建项目、添加的系统和恢复副本会保留。可先导出备份。</p><div class="ve-act">${B('close','取消','','btn')}${B('reset','清除并重置','rotate-ccw','primary')}</div>`)})
})();
