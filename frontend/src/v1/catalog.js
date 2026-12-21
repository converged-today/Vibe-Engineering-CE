(function(){
'use strict'
const V=window.VE
const defs=[['engine','直列四缸发动机','assembly','','V3'],['block','气缸体','part','engine','V8'],['head','气缸盖','part','engine','V6'],['modal','自由模态分析','analysis','block','V8','模态分析','638 Hz'],['stress','静强度分析','analysis','block','V8','静力分析','174 MPa'],['buckling','屈曲分析','analysis','block','V8','屈曲分析',''],['engmode','整机模态分析','analysis','engine','V3','模态分析','318 Hz'],['req1','一阶频率要求','req','engine','V1'],['doc1','结构验证报告','doc','engine','V1']]
const catalog=[['ICE','发动机开发'],['E01','新能源动力平台'],['T02','整车热管理'],['P03','工业泵站']]
const systems=[['ice','ICE','直列四缸发动机','ICE-01','engine',1],['edu','E01','电驱总成','EDU-01','drive',1],['bat','E01','动力电池包','BAT-02','battery'],['th','T02','热管理系统','THM-01','thermal'],['pm','P03','离心泵机组','PMP-01','pump']]

// 来源在目录中保留，单系统备份不携带可重置权限。旧工作区只认完整的内置目录身份。
function identify(db){
 for(const row of db.catalog){
  const original=catalog.find(([key,name])=>key===row[0]&&name===row[1])
  const restored=/^P-[a-f0-9]{12}$/.test(row[0])&&db.systems.some(x=>x[1]===row[0]&&x[0].startsWith('restore'))
  row[2]??=original?'builtin':restored?'restored':'user'
  if(row[2]==='builtin'&&!original)row[2]='user'
 }
 for(const row of db.systems){
  const [key,project]=row,st=db.states[key]
  const original=systems.find(sys=>sys.slice(0,5).every((value,i)=>value===row[i]))
  const trusted=original&&db.catalog.some(p=>p[0]===project&&p[2]==='builtin')&&
   (!st||st.systemKey===key&&!st.recoveredFrom)
  if(row[6]==null||row[6]==='builtin'){
   row[6]=trusted?'builtin':key.startsWith('restore')||st?.recoveredFrom?'restored':'user'
  }
 }
}
function create(){
 const db={index:'ice',catalog:structuredClone(catalog),systems:structuredClone(systems),states:{}}
 identify(db)
 db.states.ice=seed(db.systems[0])
 return db
}
function reset(db,dispose){
 identify(db)
 const examples=db.systems.filter(row=>row[6]==='builtin')
 for(const row of examples){
  const id=row[0]
  row[5]=systems.find(x=>x[0]===id)[5]??0
  // 未打开的系统继续按需初始化。其他系统保留对象身份和引用。
  if(db.states[id])dispose?.(db.states[id])
  if(id===db.index)db.states[id]=seed(row)
  else delete db.states[id]
 }
 return examples.map(row=>row[0])
}
function seed(sys){
 const [key,,name]=sys, builtin=sys[6]==='builtin'
 // engine 是现有便携格式的根对象 ID。空白装配首次保存原生设计时再生成版本。
 const state={
  nodes:[{id:'engine',name,type:'assembly',parent:'',rev:''}],selected:'engine',
  edges:[],jobs:[],runs:[],cae:{},templates:[],lib:{},cadDirty:false,cadVersions:[],
  enabled:{SolidCraft:true,Gmsh:true,CalculiX:true,Abaqus:false,CLI:true,Skill:true,MCP:false,'疲劳计算':true},
  tabs:[{k:'flow',id:'',key:'flow:'}],active:'flow:',snaps:[],history:[],messages:[],convos:[],
  memory:'',mode:'只读',fold:{},jobsConfig:{max:2,cpu:8,mem:16,notify:true,tray:true},log:[],paused:false,
 }
 if(!builtin)return hydrate(state,null,true)
 const demo=key==='ice'
 state.nodes=defs.slice(0,demo?defs.length:1).map(([id,name,type,parent,rev,kind,value])=>({
  id,name,type,parent,rev,kind,value,...(kind?{input:parent,solver:'CalculiX',status:value?'已完成':'待配置'}:{})
 }))
 state.nodes[0].name=name
 Object.assign(state,{
  baselinePending:demo,selected:demo?'block':'engine',rev:'V8',rib:4,assembly:'V8',threshold:620,
  edges:demo?[{a:'modal',b:'doc1',kind:'data',label:'一阶频率'}]:[],
  runs:state.nodes.filter(n=>n.value).map((n,i)=>({
   id:['ENG-502','ENG-505','ENG-503'][i],node:n.id,rev:n.rev,solver:n.solver,value:n.value,
   mesh:'M5',time:'2026/12/16',accepted:true
  })),
  cadVersions:[{rev:'V8',rib:4,mass:28.40,note:'基准设计',time:'2026/12/16'}],
 })
 return hydrate(state,key,true)
}
V.projectCatalog={identify,create,reset,seed}
const extra={
ice:[
['headThermal','缸盖热分析','head','稳态传热','缸盖峰值温度','°C',240,'满负荷稳态',226,'ENG-507','部分负荷稳态',194],
['crankTorsion','曲轴扭振分析','crank','谐响应分析','曲轴扭转振幅','°',0.5,'转速扫描',0.42,'ENG-509'],
['valveSpring','气门弹簧强度分析','springs','静力分析','弹簧最大切应力','MPa',710,'最大升程',654,'ENG-510'],
['pumpFlowB','叶轮静强度分析','waterPump','静力分析','叶轮峰值应力','MPa',150,'额定负载',113.1,'ENG-514']],
edu:[['capModal','安装模态分析','cap','模态分析','一阶固有频率','Hz',500,'八孔固定',512.4,'CAP-04-8','四孔固定',486.2]],
bat:[['trayStress','下箱体静力分析','batTray','静力分析','箱底挠度','mm',2.4,'垂向加载',2.65,'BAT-201','模组自重',1.28,'前排偏载',2.13]],
pm:[['shaftStress','轴系静力分析','pmAxle','静力分析','径向挠度','mm',0.12,'峰值载荷',0.117,'PMP-403','额定载荷',0.076,'偏载工况',0.101]]
}
const exampleDocs=[
['engSystem','直列四缸发动机装配说明','engine','DOC-501','整机由机体组、曲柄连杆机构、配气机构、进排气系统、润滑与冷却系统构成。共 30 个代表件。\\n\\n基准装配 V3 按实例汇总为 102.25 kg，多个分析方案不会重复计重。'],
['engRib','气缸体加强筋变更单','block','DOC-502','设计建议将加强筋厚度由 4 mm 增至 5 mm。先复核缸体模态与静强度，再独立选择是否更新总成。\\n\\n初始 V8 为 28.40 kg，候选方案为 28.65 kg。'],
['engVerification','气缸体 V8 验证记录','block','DOC-503','V8 基准记录。模态采用首阶弹性频率。静强度核对峰值缸压与螺栓预紧两个工况。\\n\\n|项目|判据|V8 示例|\\n|---|---|---|\\n|气缸体模态|≥ 620 Hz|638 Hz|\\n|峰值缸压|≤ 185 MPa|174 MPa|\\n|螺栓预紧|≤ 185 MPa|126 MPa|\\n|整机模态|≥ 300 Hz|318 Hz|'],
['engThermal','缸盖热分析边界说明','head','DOC-504','使用独立缸盖模型，气门参与传热。水套换热作为边界条件。\\n\\n满负荷稳态为 226 °C，部分负荷稳态为 194 °C，核对上限 240 °C。']
]
function hydrate(s,key,fresh=false){
s.activeCase??={};s.fold??={};s.lib??={};s.treeTab??=0
const groups=key&&window.VE_PARTS[key]
if(!groups||s.catalogV===27)return s
const find=id=>s.nodes.find(n=>n.id===id)
function add(n){if(find(n.id))return find(n.id);s.nodes.push(n);return n}
const root=find('engine');if(!root)return s
s.catalogV=27;s.systemKey=key
let number=({ice:501,edu:101,bat:201,th:301,pm:401})[key]
root.code='PRT-'+number++;root.mass=0
const nodes=[root],rev=v=>typeof v==='number'?'V'+v:v
for(const [id,name,ver,parts] of groups){
let kg=parts.reduce((a,r)=>a+Math.round(r[3]*1000),0)/1000
root.mass+=kg
let g=add({id,name,parent:'engine',type:'assembly',rev:rev(ver),mass:kg,code:'PRT-'+number++})
nodes.push(g)
for(let [part,title,r,mass] of parts){
let n=add({id:part,name:title,type:'part',rev:rev(r),parent:id})
if(n.parent==='engine')n.parent=id
n.code='PRT-'+number++;n.mass=mass
nodes.push(n)
}
s.fold[id]??=id!==groups[0][0]
}
root.mass=+root.mass.toFixed(3)
if(key==='ice'){
const modal=find('modal'),stress=find('stress'),engineAnalysis=find('engmode')
if(modal)modal.cases??=[{id:'bare',name:'裸缸体自由模态',rev:modal.rev,value:modal.value}]
if(stress)stress.cases??=[{id:'pressure',name:'峰值缸压',rev:stress.rev,value:stress.value},{id:'preload',name:'螺栓预紧',rev:'V8',value:'126 MPa',historic:true}]
if(engineAnalysis)engineAnalysis.cases??=[{id:'engine-free',name:'整机自由模态',rev:engineAnalysis.rev,value:engineAnalysis.value}]
s.lib.docs??={}
for(let [id,name,parent,code,body] of exampleDocs){
add({id,name,type:'doc',parent,rev:'V1',code})
s.lib.docs[id]??={kind:'md',body:`# ${name}\n\n${body.replace(/\\n/g,'\n')}\n\n来源 · V2.7 离线演示资料 ${code}`,version:1,changes:[],parent}
}
if(find('req1')?.parent==='engine')find('req1').parent='block'
}
s.lib.req??={}
function requirement(id,name,unit,lo,scope){
const n=find(id);if(!n)return
let rid=id+'Req',mode=unit==='Hz'?'下限':'上限'
add({id:rid,type:'req',name:name+'要求',parent:n.parent,rev:'V1',forAnalysis:id,goal:(mode==='上限'?'≤ ':'≥ ')+lo+' '+unit})
s.lib.req[rid]??={desc:'核对'+scope+'的'+name+'。',list:[{id:'m'+id,name,unit,mode,lo,scope,sources:[{id:'s'+id,key:id,kind:'CAE',role:'必验'}]}]}
}
if(key==='ice'){
s.lib.req.req1??={list:[{id:'base',name:'一阶弹性频率',unit:'Hz',mode:'下限',lo:s.threshold??620,scope:'气缸体 · 裸缸体自由模态',sources:[{id:'b1',key:'modal',kind:'CAE',role:'必验'}]}],desc:'检查裸缸体自由模态下的一阶弹性频率，避免与工作频段重叠。'}
requirement('stress','缸体最大等效应力','MPa',185,'峰值缸压')
requirement('engmode','整机一阶弹性频率','Hz',300,'整机自由模态')
}
for(let [id,name,parent,kind,metric,unit,threshold,first,num,runId,...rest] of extra[key]||[]){
let owner=find(parent),value=num+' '+unit,v=owner.rev,cases=[{id:id+'C1',name:first,value,rev:v}]
for(let i=0;i<rest.length;i+=2)cases.push({id:id+'C'+(cases.length+1),name:rest[i],value:rest[i+1]+' '+unit,rev:v,historic:true})
const n=add({id,name,parent,kind,metric,solver:'CalculiX',value,type:'analysis',input:parent,rev:v,status:'已完成',cases,exampleValue:value})
if(!s.runs.some(r=>r.id===runId))s.runs.push({id:runId,node:id,caseId:cases[0].id,rev:v,solver:n.solver,value,mesh:'示例网格',time:'2026/12/16',accepted:true})
requirement(id,metric,unit,threshold,owner.name+' · '+first)
}
s.nodes=nodes.concat(s.nodes.filter(n=>!nodes.includes(n)))
for(let run of s.runs){let n=find(run.node);if(n?.cases)run.caseId??=n.cases[0].id}
if(fresh&&key!=='ice')s.selected=key==='edu'?'cap':groups[0][0]
if(!fresh&&s.graph?.pos){s.graph.preUpgrade={pos:s.graph.pos,cam:s.graph.cam};s.graph.cam=null}
return s
}
V.hydrate=hydrate
})();
