import {previewCleanup} from './cleanup.js'
import {projectHistory} from './project-history.js'
import {openObjectHistory} from './object-history.js'
import {exportBackup,openBackup} from './portable.js'

;(function(){
const V=window.VE,{esc:E,ico:I,node:N,button:B,modal:M,open:O,toast:T,close:C,render:R,date:D,uid:U}=V,$=id=>document.getElementById(id),S=()=>V.s
const act=(name,txt,ic='check',cls='primary')=>B(name,txt,ic,'btn '+cls),footer=body=>`<div class="ve-act">${body}</div>`,note=s=>`<div class="ve-note">${s}</div>`,field=(t,el)=>`<label class="ve-field">${t}${el}</label>`,pic=id=>!V.isExample()?I('boxes',62):`<img class="ve-picture" src="${V.img(id)}" alt="模型示意">`
const kinds=['静力分析','模态分析','谐响应分析','瞬态动力学','非线性力学','屈曲分析','疲劳分析','稳态传热','瞬态传热','热应力分析','自定义分析']
V.kinds=kinds
const info=['应力、位移及安全系数','固有频率与振型','扫频与振动响应','冲击、时程与初始条件','接触、塑性与大变形','临界载荷与失稳模态','载荷谱与寿命评估','温度场与热流密度','温度随时间的变化','温度载荷与结构响应','按目标选择分析方法']
const marks=['move-down','activity','waves','timer','spline','move-vertical','chart-no-axes-combined','thermometer','flame','sun','sparkles']
const objs=()=>S().nodes.filter(x=>['assembly','part'].includes(x.type)&&!x.standalone)
const objSelect=id=>`<select id="vobj">${objs().map(x=>`<option value="${x.id}" ${id===x.id?'selected':''}>${E([V.objectLabel(x),x.rev].filter(Boolean).join(' · '))}</option>`).join('')}</select>`
function defaultPart(){const n=N(S().selected);return ['assembly','part'].includes(n?.type)?n.id:n?.parent||'engine'}
function addNode(parent=defaultPart()){
const s=S()
M('新建工程节点',`${field('所属对象',objSelect(parent))}${field('节点类型','<select id="nkind"><option value="part">零件</option><option value="assembly">子总成</option><option value="analysis">仿真分析</option><option value="plugin">工具插件</option><option value="req">工程需求</option><option value="doc">工程资料</option></select>')}${field('节点名称','<input id="nname" placeholder="输入名称或采用默认值" maxlength="60">')}${footer(act('close','取消','','')+'<button class="btn primary" id="nconfirm">继续</button>')}`,()=>{
$('nconfirm').onclick=()=>{let kind=$('nkind').value,owner=$('vobj').value,name=$('nname').value.trim()||$('nkind').selectedOptions[0].text+' '+s.nodes.length
if(kind==='analysis')return newAnalysis(owner,[],'',false,$('nname').value.trim())
if(kind==='req')return V.newRequirement(owner,name)
if(kind==='doc')return V.newDocument(owner,name)
if(kind==='plugin')return O('plugins')
let id=U('p');s.nodes.push({id,name,type:kind,parent:owner,rev:'V1'});s.selected=id;O('flow');V.locate?.(id);T('已新建 '+name)}
})
}
function newAnalysis(parent=defaultPart(),preset=[],request='',alone=false,initialName=''){
let s=S(),sel=new Set(preset.length?preset:[0]),owner=N(parent)?parent:defaultPart()
M('新建分析',`<div class="ve-types"><div><div class="ve-row">${alone?'<span class="ve-tag">独立分析 · 稍后加入 Flow</span>':objSelect(owner)}<div class="ve-fill"></div><span class="ve-sub">可多选</span></div><input id="vsearchType" style="width:100%;margin:14px 0" placeholder="搜索结构、热力或分析名称"><div class="ve-grid" style="grid-template-columns:repeat(2,minmax(0,1fr));gap:8px" id="vtypes">${kinds.map((k,i)=>`<button class="ve-choice" data-aidx="${i}">${I(marks[i],19)}<div><strong>${k}</strong><small>${info[i]}</small></div></button>`).join('')}</div></div>
<div>${field('复用已有配置',`<select id="vtemplate"><option value="">新配置</option>${s.templates.map((x,i)=>`<option value="t${i}">模板 · ${E(x.name)}</option>`).join('')}${s.nodes.filter(n=>n.kind).map(n=>`<option value="n${n.id}">复制 · ${E(n.name)}</option>`).join('')}</select>`)}${field('名称或批次前缀','<input id="anname" placeholder="根据对象和类型自动生成">')}${field('目标与附加要求',`<textarea rows="3" id="vdesc" placeholder="例：自由模态，提取前 6 阶弹性振型">${E(request)}</textarea>`)}${field('关注指标','<input id="ametric" placeholder="可选，留空使用默认输出">')}${field('优先使用的求解器','<select id="asolver"><option>CalculiX</option><option>Abaqus</option></select>')}<label><input type="checkbox" id="batchgroup" checked> 多项时在画布分组</label>${note('自动带入对象与几何版本。附加要求会保留原文。进入 VibeCAE 核对解析的参数、材料与选区后再运行。')}<span id="aerr" class="ve-red"></span></div></div>${footer(B('find','查找已有分析','search')+'<div class="ve-fill"></div>'+act('close','取消','','')+'<button id="amake" class="btn primary"></button>')}`,body=>{
$('anname').value=initialName
const set=()=>{for(let b of body.querySelectorAll('[data-aidx]')){b.classList.toggle('on',sel.has(+b.dataset.aidx));b.setAttribute('aria-pressed',String(sel.has(+b.dataset.aidx)))}$('amake').textContent=`创建 ${sel.size} 项并打开 CAE`; $('amake').disabled=!sel.size}
body.querySelectorAll('[data-aidx]').forEach(b=>b.onclick=()=>{let i=+b.dataset.aidx;sel.has(i)?sel.delete(i):sel.add(i);set()})
$('vsearchType').oninput=e=>body.querySelectorAll('[data-aidx]').forEach(b=>{let i=+b.dataset.aidx;b.hidden=!(b.innerText+(i<7?'结构':i<10?'热力':'自定义')).includes(e.target.value.trim())})
$('vtemplate').onchange=e=>{let v=e.target.value,kind=v[0]==='t'?s.templates[+v.slice(1)]?.kind:N(v.slice(1))?.kind;if(kind){sel=new Set([kinds.indexOf(kind)<0?0:kinds.indexOf(kind)]);set()}}
set()
$('amake').onclick=()=>{
let desc=$('vdesc').value.trim(),prefix=$('anname').value.trim(),solver=$('asolver').value,parent=$('vobj')?.value||owner,src=$('vtemplate').value
if(sel.has(10)&&!desc){$('aerr').textContent='请描述自定义分析的目的。';return}
let ids=[],config=src[0]==='t'?s.templates[+src.slice(1)].config:src?V.caeTemplate?.(src.slice(1)):null
for(let i of sel){
let kind=kinds[i];if(i===10)kind=kinds[guess(desc)[0]]||kind
let id=U('ana'),base=prefix?(sel.size===1?prefix:prefix+' · '+kind):N(parent).name+kind,name=base,seq=2;while(s.nodes.some(n=>n.name===name))name=base+' '+seq++
s.nodes.push({id,name,parent,type:'analysis',input:parent,rev:N(parent).rev,kind,solver:kind==='疲劳分析'?'疲劳计算':solver,value:'',status:'待配置',desc,metric:$('ametric').value,standalone:alone})
if(config&&s.nodes.at(-1).kind===(src[0]==='t'?s.templates[+src.slice(1)].kind:N(src.slice(1))?.kind))s.cae[id]={template:structuredClone(config)}
if(!alone)s.edges.push({a:parent,b:id,kind:'data',label:'几何输入'});ids.push(id)
}
if(ids.length>1&&!alone&&$('batchgroup').checked)V.group?.(ids,prefix||'联合验证')
O('cae',ids[0]);T('已创建 '+ids.length+' 项分析，尚未求解')
}
},932)
}
function guess(q){return [/静力|应力|静强度/,/模态|固有/,/谐响|扫频/,/瞬态动力|冲击/,/非线性|塑性/,/屈曲/,/疲劳/,/稳态传热/,/瞬态传热/,/热应力/].flatMap((r,i)=>r.test(q)?[i]:[]).filter(i=>!(i===0&&q.includes('热应力')&&!q.includes('静')))}
function detail(id){const n=N(id);if(!n)return
let s=S(),ana=n.type==='analysis',rel=s.nodes.filter(x=>x.kind&&(x.parent===id||x.id===id||id==='block'&&x.id==='engmode'))
M(n.name+' · 对象概览',`<div class="ve-grid"><div>${pic(ana?'result':id)}</div><div><span class="ve-tag">${E(n.rev)}</span><h3>${E(n.name)}</h3>${ana?'当前输入　'+E(N(n.input)?.name)+'<br>结果　'+E(n.value||n.status):id==='block'?`加强筋　${s.cadVersions.at(-1).rib} mm<br>质量　${Number(s.cadVersions.at(-1).mass).toFixed(2)} kg<br>总成采用　${s.assembly}`:'所属　'+E(N(n.parent)?.name||'工程根节点')}<div class="ve-row" style="margin-top:16px">${act('goto:'+id,ana?'打开 CAE':'打开对象','arrow-up-right')}${B((ana?'analysisVersions:':'modelVersions:')+id,'版本历史','history')}</div></div></div>${rel.length?'<h3>相关分析</h3>':''}${rel.map(x=>B('cae:'+x.id,E(x.name)+'　'+E(x.rev)+'　'+E(x.value||x.status),'activity','ve-q')).join('')}${footer((V.session?.hasObjectHistory?B('objectHistory:'+id,'对象变更','history'):'')+B('impact','变更影响','git-compare')+B('compare','版本对比','columns-2')+B('docs:'+(s.nodes.find(x=>x.type==='doc'&&x.parent===id)?.id||''),'工程资料','files'))}`,null,665)
}
function cad(el,id){
const s=S(),n=N(id);if(!n)return
let main=id==='block',rib=main?s.rib:n.rib||4,entity='face',selected='',mesh=false,wire=false
let pid=main?'block':id==='cap'?'cap':id==='head'?'head':id==='engine'?'drive':id
el.innerHTML=`<div class="ve-ca"><div class="ve-ca-tools">${B('flow','返回 Flow','arrow-left')}<b>${E(n.name)} · ${E(n.rev)}</b><span class="ve-tag">联动示例</span><div class="ve-fill"></div>${B('anof:'+id,'新建分析','plus')}${main?B('impact','变更影响','network'):''}${act('cadver:'+id,'保存版本','save')}</div>
<div class="ve-ca-main" style="display:flex;min-height:0;flex:1"><div class="ve-ca-aside"><div class="ve-row"><b>模型与场景</b><div class="ve-fill"></div>${B('import','STEP','file-input')}</div><div class="ve-sep"></div><details open><summary>${E(n.name)} · ${E(n.rev)}</summary>${['主体','加强筋','安装孔','顶面'].map((k,i)=>`<button data-feat="F${i+1}" class="ve-q">${I(i===0?'box':'layers',14)}${k}</button>`).join('')}</details>
${field(main?'加强筋厚度 / mm':'特征尺寸 / mm',`<input type="number" min="1" max="25" step="0.5" value="${rib}" data-rib>`)}<div class="ve-row">${[4,5,6].map(x=>`<button data-mm="${x}" class="btn">${x} mm</button>`).join('')}</div><p data-mass class="ve-sub"></p><div class="ve-row"><button class="btn" data-undo>撤销试改</button><button class="btn" data-preview>预览</button></div>${main?`<h3>几何准备</h3>${['删除小圆角','保留孔位选集','载荷分割面'].map((x,i)=>`<p><label><input type="checkbox" data-step="${i}" ${(s.ops||[1,1,0])[i]?'checked':''}> ${x}</label></p>`).join('')}${act('impact','更新与试算','play')}`:''}
${note('演示参数联动和选区操作。这里仅演练几何准备和试算。编辑模型请返回 SolidCraft。')}<div data-pick></div></div><div class="ve-ca-view"><canvas></canvas><div class="ve-row" style="position:absolute;top:10px;left:12px;right:12px">
${['等轴测','正视','俯视','右视','线框','网格','适应'].map((k,i)=>`<button class="btn" data-pose="${i}">${k}</button>`).join('')}</div>
<div style="position:absolute;left:12px;bottom:14px" class="ve-tag" data-draft></div></div></div></div>`
const $e=k=>el.querySelector(k)
let v
const pick=f=>{selected=f;$e('[data-pick]').textContent='选区 · '+f;v?.set({selected:[f]})}
const update=()=>{$e('[data-rib]').value=rib;$e('[data-draft]').textContent=E(n.rev)+' · '+rib+' mm'+(main&&s.cadDirty?' · 仅草稿':'')+'　拖动旋转 / 滚轮缩放';$e('[data-mass]').textContent=main?`示例质量 ${(28.4+(rib-4)*.25).toFixed(2)} kg · ${s.cadDirty?'可试算':'已保存'}`:'参数化示例';v?.set({rib,wire,mesh})}
function edit(x){if(!Number.isFinite(x)||x<1||x>25){T('示例尺寸为 1–25 mm');update();return}rib=x;if(main){s.rib=x;s.cadDirty=x!==s.cadVersions.at(-1).rib}else n.rib=x
update();V.save();V.agent?.()}
if(window.VEView27){v=window.VEView27.mount($e('canvas'),{pid,rib,entity,onPick:pick});el._dispose=()=>v.dispose()}
else $e('.ve-ca-view').style.background=`#f2f5f8 url("${V.img(id)}") center/contain no-repeat`
$e('[data-rib]').onchange=e=>edit(+e.target.value)
if(n.imported){el.querySelectorAll('[data-rib],[data-mm],[data-undo]').forEach(b=>b.disabled=true);$e('.ve-ca-aside .ve-note').textContent='STEP 来源示意 · 不含原始参数历史。尺寸仅为占位，未解析真实几何。'}
el.querySelectorAll('[data-mm]').forEach(b=>b.onclick=()=>edit(+b.dataset.mm))
el.querySelectorAll('[data-step]').forEach(b=>b.onchange=()=>{(s.ops??=[1,1,0])[+b.dataset.step]=+b.checked;V.save()})
el.querySelectorAll('[data-feat]').forEach(b=>b.onclick=()=>{pick(b.dataset.feat);v?.focus(selected)})
el.querySelectorAll('[data-pose]').forEach(b=>b.onclick=()=>{const i=+b.dataset.pose;if(i<4)v?.set({pose:['iso','front','top','right'][i]});else if(i===6)v?.fit();else{if(i===4)wire=!wire;else mesh=!mesh;update()}})
$e('[data-undo]').onclick=()=>edit(main?s.cadVersions.at(-1).rib:4)
$e('[data-preview]').onclick=()=>{V.s.request='';T('草稿已保存，尚未修改分析输入');if(main)pick('F2')}
update()
}
function commit(id='block'){
const s=S(),n=N(id)
if(id==='block'&&!s.cadDirty){T('当前设计已保存，可修改厚度后再升版');return}
M('保存 '+n.name+' 的新版本',field('变更摘要',`<input id="vsummary" value="${id==='block'?`加强筋厚度改为 ${s.rib} mm`:'更新模型参数'}">`)+note('新版本对已完成运行、其他分析输入和总成配置均无自动覆盖。')+footer('<button class="btn primary" id="vnewrev">保存新版本</button>'),()=>{$('vnewrev').onclick=()=>{
let rev=n.rev[0]+String(parseInt(n.rev.slice(1))+1).padStart(n.rev[0]==='R'?2:1,'0');n.rev=rev
if(id==='block'){s.rev=rev;s.cadDirty=false;n.mass=28.4+(s.rib-4)*.25;s.cadVersions.push({rev,rib:s.rib,mass:28.4+(s.rib-4)*.25,note:$('vsummary').value,time:D()})}
C();R();if(id==='block')impact();else T('已保存 '+rev)
}})
}
function impact(){
let s=S(),block=N('block');if(!block)return M('变更影响',note('当前系统没有可检查的关联设计变更。'))
const trial=V.vt?.current('block')?.trial
let target=trial?s.rev:s.cadDirty?`草稿-${s.rib}mm`:s.rev
const list=s.nodes.filter(n=>n.kind&&(n.input==='block'||n.parent==='block')&&!n.standalone)
let positions
try{positions=V.vt.positions('block')}catch{positions=[]}
const assembly=!trial&&positions.some(p=>p.rev!==s.rev)
const adopted=positions.map(p=>'位置 '+p.number+' · '+E(p.rev)).join('，')||'装配位置待核对'
let checks=new Set(list.filter(n=>(trial&&!n.value||n.rev!==target&&n.value)&&n.id!=='buckling'&&!n.counterpart).map(n=>n.id))
let issue=!!N('stress')?.mappingIssue,repaired=false
M('变更影响 · 气缸体',`<div class="ve-row"><span class="ve-tag">${E(target)} · 加强筋 ${s.rib} mm</span><span class="ve-sub">仅检查真实引用及受影响的装配位置</span><div class="ve-fill"></div>${B('cad:block','打开 CAD','box')}</div><div class="ve-grid" style="margin:12px 0"><div>${pic('block')}</div><div><b>换版检查</b><p>实体映射　<span class="ve-green">1 / 1</span></p><p>命名选集　<span id="mapstat" class="ve-green">已匹配</span></p><p>几何处理历史　${(s.ops||[1,1,0]).filter(Boolean).length} 项可重放</p><label><input type="checkbox" id="maperr"> 演练静强度支承 H04 丢失</label><div id="mapfix"></div></div></div>
<table class="ve-table"><thead><tr><th>零件分析</th><th>当前输入</th><th>已有结果</th><th>更新计划</th></tr></thead><tbody>${list.map(n=>`<tr><td><label><input type="checkbox" data-ci="${n.id}" ${checks.has(n.id)?'checked':''}> ${E(n.name)}</label></td><td>${E(n.rev)}</td><td>${E(n.value||'—')}</td><td>${n.rev===target?(n.value?'输入一致':'待复算'):`采用 ${E(target)} · 复核网格`}</td></tr>`).join('')}</tbody></table>
<div class="ve-box"><div class="ve-row"><b>总成 ${N('engine').rev} · ${adopted}</b><div class="ve-fill"></div>${positions.length?B('adopt',assembly&&!s.cadDirty?'核对总成采用':'装配位置','layers','btn'):''}</div><div class="ve-sub">总成采用后再复核整机分析。仅更新零件不会改变总成引用。</div></div><div id="viwarn" class="ve-red"></div>${footer(act('close','取消','','')+'<button id="vapply" class="btn">仅更新输入</button><button id="vcalc" class="btn primary">更新并复算</button>')}`,el=>{
$('maperr').onchange=e=>{issue=e.target.checked;repaired=false
$('mapstat').textContent=issue?'7/8 · H04 需重选':'已匹配';$('mapfix').innerHTML=issue?'<button class="btn" id="remap">核对 Agent 候选 H09</button>':''
if(issue)$('remap').onclick=()=>{$('mapfix').innerHTML='<p>示例映射 H04 → H09，请确认安装位置一致。</p><button id="mapconfirm" class="btn">确认替换</button>';$('mapconfirm').onclick=()=>{repaired=true;$('mapstat').textContent='8/8 已重选';$('mapfix').textContent='运行前复查网格节点覆盖'}}}
if(issue){$('maperr').checked=true;$('maperr').dispatchEvent(new Event('change'))}
function apply(run){
const ids=Array.from(el.querySelectorAll('[data-ci]:checked')).map(i=>i.dataset.ci)
if(!ids.length){$('viwarn').textContent='请先勾选要更新的分析';return}
if(s.cadDirty&&!trial){if(!run)return;V.tryDraft(ids,{rev:target,rib:s.rib,source:s.rev,missing:issue&&!repaired,ops:[...(s.ops||[1,1,0])],time:D()});T('已冻结试算。正式分析输入、采用结果和总成引用保留。');return}
const ok=[]
for(const id of ids){let n=N(id)
if(n.rev!==target){n.rev=target;n.vtSnap=block.vtSnap;delete n.vtRun;n.value='';n.status='待复算';n.mesh='待重划';n.inputVersion=(n.inputVersion||0)+1}
if(id==='stress'){if(issue||n.mappingIssue){n.value='';n.inputVersion=(n.inputVersion||0)+1;n.mesh='待重划'}n.mappingIssue=issue&&!repaired;n.status=n.mappingIssue?'待复核':n.status}
if(n.cases?.[0])Object.assign(n.cases[0],{rev:n.rev,value:n.value})
if(!n.mappingIssue){if(n.status==='待复核')n.status='待复算';ok.push(id)}}
s.log.push(D()+'　'+target+' 更新 '+ids.length+' 项，需复核 '+(ids.length-ok.length)+' 项');C();R()
if(run&&ok.length)V.run(ok)
T(`${ok.length} 项可继续，${ids.length-ok.length} 项待复核。旧结果可在版本历史查看。`)
}
if(s.cadDirty&&!trial){$('vapply').hidden=true;$('vcalc').textContent='冻结草稿并试算';$('viwarn').outerHTML='<div class="ve-note">草稿试算只生成单独记录，不切换正式分析的输入与判据。</div><div id="viwarn" class="ve-red"></div>'}
$('vapply').onclick=()=>apply(false);$('vcalc').onclick=()=>apply(true)
},780)
}
function adopt(){let s=S(),m=N('engine'),newRev='V'+(parseInt(m.rev.slice(1))+1)
M('总成配置差异',note(`${m.rev} → ${newRev} · 气缸体装配位 01 · ${s.assembly} → ${s.rev}。其他零件不变。`)+`<label><input type="checkbox" id="eupdate"> 同时将整机模态输入改为 ${newRev}，待复算</label>`+footer('<button class="btn primary" id="adoptconfirm">采用并保存配置</button>'),()=>{$('adoptconfirm').onclick=()=>{s.assembly=s.rev;m.rev=newRev;let g=N('blockGroup'),v=s.cadVersions.at(-1);if(g){g.rev='V'+(parseInt(g.rev.slice(1))+1);g.mass=+(50.63+v.mass-28.40).toFixed(3)}m.mass=+(102.25+v.mass-28.40).toFixed(3);if($('eupdate').checked&&N('engmode'))Object.assign(N('engmode'),{rev:newRev,value:'',status:'待复算'});C();R();T('总成配置已更新，旧运行已保留')}})}
function versions(el){
if(!N("block"))return V.systemHistory(el)
let s=S()
el.innerHTML=`<div class="ve-scroll"><div class="ve-page"><div class="ve-row"><h1>版本历史</h1><div class="ve-fill"></div>${act('compare','版本对比','columns-2','')}${act('snapshot','保存工程快照','camera')}</div>${note('Ctrl+S 更新当前草稿。保存设计或用新几何求解会保留设计记录。选定 T 中的一次设计后，可生成下一个正式版。')}<div class="vt-bar">${B('vtPick:block','气缸体 · '+E(V.vt.current('block').label),'chevron-down','btn primary')}${B('vtHistory:block','设计与分析历史','history','btn')}${B('vtCompare:block','方案对比','columns-2','btn')}<span class="ve-sub">装配采用 ${E(s.assembly)}</span></div><h3>气缸体 · 正式设计</h3>${s.cadVersions.slice().reverse().map(v=>`<div class="ve-box ve-row">${B('archive:cad-'+v.rev,E(v.rev),'lock-keyhole','btn')}<span>${E(v.note)}　${Number(v.mass).toFixed(2)} kg</span><div class="ve-fill"></div><span class="ve-sub">${E(v.time)}</span>${B('derive:'+v.rev,'从此继续','git-fork','btn')}</div>`).join('')}<h3>运行历史</h3>${s.runs.map(r=>B('record:'+r.id,E(r.id+' · '+(N(r.node)?.name||r.node)+' · '+r.rev+' · '+r.value+'　'+r.solver),'lock-keyhole','ve-q')).join('')||note('尚无已完成的运行')}<h3>工程快照</h3>${s.snaps.map(x=>B('snapview:'+x.id,E(x.name+'　'+x.time),'camera','ve-q')).join('')||note('可按需保存整个工程当时的设计、分析、判据、结果和资料。')}<h3>操作记录</h3>${s.log.slice(-12).reverse().map(x=>`<p>${E(x)}</p>`).join('')}</div></div>`
}
function compare(el,id){
if(!N('block')&&!N(id)?.kind){el.innerHTML=note('当前系统暂无两份可供对比的设计或运行记录。')+B('versions','版本历史','history','btn');return}
let s=S(),vs=s.cadVersions,latest=vs.at(-1),n=N(id),runs=s.runs.filter(r=>n?.kind?(N(r.node)?.counterpart||r.node)===(n.counterpart||id):r.node==='modal'),byRun=!!n?.kind
let vs2=byRun?runs.map(r=>({rev:r.id,note:`${r.solver} / ${r.rev}`,value:r.value,mesh:r.mesh})).reverse():vs.map(v=>({...v,value:V.vt.results('block',v.rev).find(t=>t.id==='modal')?.value}))
if(!byRun&&s.cadDirty)vs2.push({rev:'当前草稿',rib:s.rib,mass:28.4+(s.rib-4)*.25,note:'未保存为版本'})
if(!vs2.length){el.innerHTML=note('此分析还没有可比较的运行。');return}
let choices=[0,vs2.length-1]
function view(){el.innerHTML=`<div class="ve-scroll"><div class="ve-page"><div class="ve-row"><h1>${byRun?'运行对比 · '+E(n.name):'版本对比 · 气缸体'}</h1><div class="ve-fill"></div>${byRun?'':B('vtCompare:block','方案对比','columns-2','btn primary')}${B('versions','版本历史','history','btn')}${B('impact','变更影响','network','btn')}</div>${note(vs2.length<2?'当前仅有一份记录。试改气缸体或完成另一次运行后可对照。':'分别指定两侧的记录，缺失结果保留为空。频率比较前请核对振型、几何、网格及工况。')}<div class="ve-grid">${choices.map((idx,i)=>{let v=vs2[idx];return `<div class="ve-box"><select style="width:100%" data-vside="${i}">${vs2.map((x,j)=>`<option value="${j}" ${idx===j?'selected':''}>${E(x.rev)}</option>`).join('')}</select><p>${E(v.note)}</p>${pic(byRun?'result':'block')}<p>${byRun?'网格 '+E(v.mesh):`加强筋 ${v.rib} mm　质量 ${v.mass.toFixed(2)} kg`}</p><b>${byRun?'结果':'一阶弹性频率'}　${E(v.value||'— 暂无对应运行')}</b></div>`}).join('')}</div><div id="ve-delta"></div>${B('cad:block','进入 CAD','box','btn')}</div></div>`
el.querySelectorAll('[data-vside]').forEach(x=>x.onchange=()=>{choices[+x.dataset.vside]=+x.value;view()})
let [a,b]=choices.map(i=>vs2[i]);el.querySelector('#ve-delta').innerHTML=note(`${byRun?'':`厚度变化 ${(b.rib-a.rib).toFixed(2)} mm　质量变化 ${(b.mass-a.mass).toFixed(2)} kg。`}${a.value&&b.value&&a.value.endsWith('Hz')&&b.value.endsWith('Hz')?`频率差 ${(parseFloat(b.value)-parseFloat(a.value)).toFixed(1)} Hz，仅列差值。`:'结果按各自来源列示。'}`)}
view()
}
function record(id){let r=S().runs.find(r=>r.id===id);if(!r)return
M('只读运行 · '+r.id,`${pic('result')}<h3>${E(N(r.node)?.name)}　${E(r.value)}</h3>${note(`几何 ${E(r.rev)} · ${E(r.mesh)} · ${E(r.solver)} · ${E(r.time)}<br>仅展示该次记录。图为离线示意，未存字段不从当前配置补齐。`)}<pre class="ve-codebox">${E(JSON.stringify(r.input||{来源:'历史示例，未附完整输入'},null,2).slice(0,1450))}</pre>${footer(act('compare:'+r.node,'运行对比','columns-2','')+act('cae:'+r.node,'打开当前设置','activity'))}`,null,600)}
// 运行请求和票据属于原工作区，方案记录中的节点副本也要清理。
function removeLocalReceipts(state){
 const stack=[state],seen=new Set()
 while(stack.length){
  const value=stack.pop()
  if(!value||typeof value!=='object'||seen.has(value))continue
  seen.add(value)
  delete value.externalSubmissions
  // 固定报告保留正文、运行号、提取号和摘要。便携副本不得持有可重送的本机身份。
  if(value.scope?.input_sha256&&value.run_id&&value.outputs_sha256){
    delete value.request_id
    delete value.ticket_id
    delete value.job_id
  }
  for(const child of Object.values(value))if(child&&typeof child==='object')stack.push(child)
 }
}
function strip(x){
 for(const k of ['chatDraft','memory','messages','convos','jobs','request'])delete x[k]
 x.mode='只读'
 if(x.lib){x.lib.extConfig={};x.lib.plugEvents=[]}
 x.enabled=Object.fromEntries(['SolidCraft','Gmsh','CalculiX','Abaqus','CLI','Skill','MCP'].map(key=>[key,false]))
 return x
}
function saveSnapshot(){let s=S();M('保存工程快照',field('快照名称',`<input id="snapname" value="工程快照 ${s.snaps.length+1}">`)+note('按当前状态固定设计、结果、资料及判据，不复制运行中的任务或授权。')+footer('<button class="btn primary" id="makesnap">保存</button>'),()=>{$('makesnap').onclick=()=>{let data=Object.fromEntries(Object.entries(s).filter(([k])=>!['snaps','jobs','messages','memory','convos','mode'].includes(k)));s.snaps.unshift({id:U('snap'),name:$('snapname').value,time:D(),data:V.exportState(data)});C();R();T('快照已保存')}})}
function snapview(id){let sn=S().snaps.find(x=>x.id===id);if(!sn)return
let d=sn.data;M(sn.name,note(`${E(sn.time)}${d.rev?' · '+E(d.rev):''}${d.threshold!=null?' · 一阶频率下限 '+E(d.threshold)+' Hz':''}`)+d.nodes.filter(x=>x.kind).map(x=>`<p>${E(x.name)}　${E(x.rev)}　${E(x.value||'—')}</p>`).join('')+footer('<button id="copySnap" class="btn primary">创建独立工程副本</button>'),()=>{$('copySnap').onclick=()=>importState({...d,snaps:[],jobs:[],mode:'只读',memory:'',convos:[],messages:[]},sn.name)},600)}
V.exportState=data=>{
 const copy=structuredClone(data)
 removeLocalReceipts(copy)
 const items=[copy]
 while(items.length){
  const item=strip(items.pop())
  for(const snap of item.snaps||[])items.push(snap.data)
 }
 return copy
}
async function importState(data,name,origin){
let db=V.db(),newid=U('restore'),sys=db.systems.find(z=>z[0]===db.index)
let copy=V.exportState(data);Object.assign(copy,{messages:[],convos:[],memory:'',chatDraft:''});for(let n of copy.nodes)if(['运行中','已排队'].includes(n.status))n.status='待复核'
copy.tabs=[{k:'flow',id:'',key:'flow:'}];copy.active='flow:';copy.split=null;copy.mode='只读';copy.nodes[0].name=name+' · 副本';copy.jobs=[];copy.paused=true
if(origin)copy.recoveredFrom=origin
const base=copy.nodes[0].name
for(let i=2;db.systems.some(a=>a[1]===sys[1]&&a[2]===copy.nodes[0].name);i++)copy.nodes[0].name=base+' '+i
const row=[newid,sys[1],copy.nodes[0].name,newid.slice(-7),'blank',0,'restored']
// 增量会话只发送目录元数据与新增副本，最终请求大小仍由本机服务验证。
const {states,index,...metadata}=db
const payload={...metadata,index,systems:[...db.systems,row],
 states:V.session?.supportsPatch?{[newid]:copy}:{...states,[newid]:copy}}
if(new Blob([JSON.stringify(payload)]).size>1048500){
 const message='副本超出会话容量，原工程保留。请在空工作区恢复。'
 if(origin)throw Error(message)
 T(message);return
}
db.systems.push(row);db.states[newid]=copy
if(V.session&&!await V.session.flush()){
 db.systems=db.systems.filter(item=>item!==row)
 delete db.states[newid]
 V.save()
 const message='副本未保存，请检查工作区状态或导出独立备份。'
 if(origin)throw Error(message)
 T(message);return
}
if(db!==V.db()||db.index!==sys[0])return
V.cmd('sys:'+newid);T('已打开独立副本，原工程保留')
}
function download(txt,name,mime='application/json'){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([txt],{type:mime}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000)}
function storage(el){
let s=S(),size=(JSON.stringify(s).length/1024).toFixed(1)
el.innerHTML=`<div class="ve-scroll"><div class="ve-page"><h1>本地存储与恢复</h1>${note('工程保存在本机。可从保存点或 ZIP / JSON 备份恢复为副本，原工程保留。大型 CAD 文档和预览随 ZIP 备份迁移。实机求解文件与执行授权不随副本迁移。')}<h3>当前工程 · ${E(s.nodes[0].name)}</h3><div class="ve-box"><div class="ve-row"><b>${size} K 字符</b><span class="ve-sub">${s.cadVersions.length} 设计版本 · ${s.runs.length} 运行记录 · ${s.snaps.length} 工程快照</span><div class="ve-fill"></div>${act('backup','导出备份','download')}<button id="impbk" class="btn">恢复为副本</button><input type="file" accept=".zip,.json" id="vfile" hidden></div></div><h3>空间管理</h3><div class="ve-box"><div class="ve-row">按工作区复查保存点和未引用文件<div class="ve-fill"></div>${V.session.hasCleanup?B('cleanup','预览清理','trash-2','btn'):'本机服务未开放清理'}</div></div>${V.session.hasSessionEvents?B('projectHistory','工程变更','list','btn'):''} ${B('versions','查看历史','history','btn')} ${B('snapshot','保存工程快照','camera','btn')}</div></div>`
const f=el.querySelector('#vfile')
el.querySelector('#impbk').onclick=()=>V.session.hasRecovery?V.recoveryDialog(V,()=>f.click(),importState):f.click()
f.onchange=async()=>{
 const file=f.files[0];f.value=''
 if(!file)return
 try{
  const x=await openBackup(V,file)
  if(!el.isConnected||S()!==s)return
  M('恢复为副本',note('仅恢复自己导出的可信文件，副本不接管旧作业或执行授权。')+
    '<p>'+E(x.nodes[0].name)+' · '+x.nodes.length+' 个对象</p><div role="alert" class="ve-red"></div>'+
    footer('<button class="btn primary" id="confirmimport">恢复到新副本</button>'),body=>{
     const button=body.querySelector('#confirmimport')
     button.onclick=async()=>{
      button.disabled=true
      try{await importState(x,x.nodes[0].name)}
      catch(error){body.querySelector('[role=alert]').textContent=error.message}
      finally{button.disabled=false}
     }
    })
 }catch(e){T(e instanceof SyntaxError?'备份格式错误，请选择工作台导出的文件。':e.message)}
}
}
async function backup(){
 const source=S()
 try{
  for(const node of source.nodes)if(V.hasCAD(node.id))await V.flushCAD(node.id)
  if(source!==S())throw Error('工程已切换，请重新导出。')
  await exportBackup(V,V.session.workspace,source,'VE-工程备份')
 }catch(e){T('导出失败 · '+e.message)}
}
function plus(){V.actionsList('新建与打开',[['standcad','独立 CAD 设计','box','先编辑工作副本，之后加入 Flow'],['standcae','独立 CAE 分析','activity','选择分析类型，之后加入 Flow'],['new','创建关联分析','plus','预设、批量创建、自定义或复制'],['import','打开本地 STEP','file-input','记录文件来源和单位'],['find','打开已有工作','search','搜索零件、分析或文档'],['docs','工程文档','files','新建、阅读与生成报告'],...(V.session.hasArchive?[['evidence','前端盖 · 实机记录','file-search','只读查证本机归档的振型、安装孔与冻结输入']]:[])])}
function independent(file){let id=U('cad');S().nodes.push({id,type:'part',name:file||'独立设计',imported:!!file,standalone:true,rev:'V1',parent:'engine'});O('cad',id)}
function join(id){
  const owner=S(),n=N(id)
  if(!n?.standalone)return
  M('加入 VibeFlow',field('挂接位置',objSelect(defaultPart()))+
    note('保留工作页与已有运行，新建实际关联。未绑定要求时标记为未关联。')+
    footer('<button class="btn primary" id="vattach">加入工程</button>'),()=>{
    const attach=$('vattach'),parent=$('vobj')
    attach.onclick=async()=>{
      if(attach.disabled||!attach.isConnected||owner!==S()||N(id)!==n||!n.standalone)return
      if(!objs().some(p=>p.id===parent.value))return T('请选择当前工程中的挂接位置。')
      const previous=n.parent
      attach.disabled=parent.disabled=true
      n.standalone=false
      n.parent=parent.value
      if(n.kind){
        if(n.input!==n.parent){n.rev=N(n.parent).rev;n.value='';n.status='待复核'}
        n.input=n.parent
        owner.edges.push({a:n.parent,b:n.id,kind:'data',label:'几何输入'})
      }
      if(n.stepMesh && !await V.session.flush()){
        n.parent=previous
        n.standalone=true
        attach.disabled=parent.disabled=false
        V.save()
        return T('工程未保存，已保留独立工作页。请重试。')
      }
      if(owner!==S()||N(id)!==n)return
      if(attach.isConnected)C()
      R()
      T('已加入当前工程')
    }
  })
}
Object.assign(V,{addNode,newAnalysis,detail,cad,impact,versions,compare:id=>O('compare',id||''),comparePage:compare,storage,guess,download})
Object.assign(V.actions,{plus,objectHistory:id=>openObjectHistory(V,id),new:()=>newAnalysis(),anof:id=>newAnalysis(id),impact,adopt,cadver:commit,snapshot:saveSnapshot,snapview,record,standcad:()=>independent(),standcae:()=>newAnalysis('block',[0],'',true),join,
import:()=>!V.isExample()||V.session.hasKit||V.session.hasMesh||S().nodes.some(n=>n.stepMesh)?V.openStep(independent):M('导入 STEP · 来源演示',`<input id="stepfile" type="file" accept=".step,.stp">${note('只读取文件名并建立演示工作副本。正式版测量与直接编辑需要实体内核验证。')}`,()=>{$('stepfile').onchange=()=>{if($('stepfile').files[0])independent($('stepfile').files[0].name)}}),
derive:rev=>{let s=S(),v=s.cadVersions.find(x=>x.rev===rev);if(!v)return;M('基于 '+rev+' 继续设计',note('将把当前设计复制为独立工作副本，原设计、草稿和历史不变。')+footer('<button class="btn primary" id="fromold">创建工作副本</button>'),()=>{$('fromold').onclick=()=>{let id=U('cad');s.nodes.push({id,name:'气缸体 · 派生自 '+rev,type:'part',rev:'V1',parent:'engine',rib:v.rib,source:rev,standalone:true});O('cad',id)}})},
backup,
projectHistory:()=>projectHistory(V),cleanup:()=>previewCleanup(V)
})
})();
