import {useEffect,useRef,useState} from "react";
import {Activity,ArrowLeft,ArrowUpRight,Box,Boxes,ChartColumn,Check,ChevronDown,ChevronRight,ClipboardCheck,Ellipsis,FileText,GitCompare,Hand,History,Layers,Maximize,Minus,MousePointer2,Plus,Scale,Search,Target,type LucideIcon} from "lucide-react";
import type {Controller} from "./useIteration";
import "./projectGraph.css";
type State=NonNullable<Controller["state"]>;
type Destination="CAD05"|"CAD04"|"R05"|"four"|"conditions"|"decision"|"comparison"|"history"|"budget"|"review"|"up"|"down";
type Props={state:State;go:(target:Destination)=>void;level:number;focus:(item:Node)=>void;selected:string};
type Node={id:string;name:string;desc:string;icon:LucideIcon;x:number;y:number;w:number;parent?:string;to:Destination;kind:string};
export type GraphSelection=Pick<Node,"id"|"name"|"icon"|"to">;
const org=["电驱总成","壳体组件","前端盖"];

export function ProductTree({level,onLevel}:{level:number;onLevel:(n:number)=>void}){
  const [open,set]=useState([true,true]);
  const [query,filter]=useState<string>();
  useEffect(()=>set([true,true]),[level]);
  const accents=[Boxes,Layers,Box];
  return <div className="ve-structure pg-tree">
    <div className="ve-tree-title">
      {query===undefined?<strong>产品结构</strong>:<input aria-label="搜索产品结构" autoFocus value={query}
        onChange={e=>filter(e.target.value)} onKeyDown={e=>{if(e.key==="Escape")filter(undefined)}}/>}
      <button onClick={()=>filter(query===undefined?"":undefined)} title="搜索产品结构"><Search/></button>
    </div>
    <div role="tree" aria-label="产品结构">
      {org.map((name,i)=>{
        const Icon=accents[i];
        if(query ? !name.includes(query) : open.slice(0,i).includes(false))return null;
        return <div key={name} role="treeitem" aria-level={i+1} aria-selected={level===i}
          className="ve-tree-item" style={{paddingLeft:4+18*i}}>
          {i<2?<button className="ve-arrow" aria-expanded={open[i]} aria-label={(open[i]?"收起":"展开")+name}
            onClick={()=>set(open.map((v,j)=>i===j?!v:v))}>{open[i]?<ChevronDown/>:<ChevronRight/>}</button>:<span className="ve-indent"/>}
          <button onClick={()=>onLevel(i)}><Icon/>{name}</button>
        </div>;
      })}
    </div>
  </div>;
}

function graph(state:State,level:number):Node[]{
  const current=state.validation, d=current?.decision, design=state.release||state.draft;
  const mass=d?.mass;
  const designLabel=design? (design.design_mass_kg*1000).toFixed(3)+" g":"4 mm · 基线";
  const value=(name:"eight"|"four")=>{
    const metric=d?.metrics[name],run=current?.sources[name];
    if(metric?.value_hz!=null)return (metric.status==="failed"?"不达标 ":"")+metric.value_hz.toFixed(3)+" Hz";
    if(metric?.status==="returned")return "已退回";
    if(run)return "候选 "+run.hz.toFixed(3)+" Hz";
    const stage=name==="eight"?state.phase:current?.four.phase;
    return stage==="confirmed"?"待提交":stage==="prepared"?"待复核":stage==="failed"?"核查作业":stage==="running"?"求解中":name==="four"&&!d?.four_required?"参考 · 待验证":"必验 · 待验证";
  };
  const merged=d?.stage==="merged";
  if(level!==2)return [
    {id:"cover",name:"电驱总成",desc:"装配预算",icon:Boxes,x:42,y:220,w:208,to:"budget",kind:"part"},
    {id:"housing",parent:"cover",name:"壳体组件",desc:"包含前端盖",icon:Layers,x:340,y:220,w:190,to:"down",kind:"design"},
    {id:"part",parent:"housing",name:"前端盖",desc:designLabel,icon:Box,x:625,y:220,w:186,to:"down",kind:"part"},
    {id:"budget",parent:"cover",name:"总成质量预算",desc:mass?mass.total_kg.toFixed(6)+" kg":"≤ 23.10 kg",icon:Scale,x:340,y:118,w:190,to:"budget",kind:"goal"},
    {id:"requirement",parent:"part",name:"一阶固有频率",desc:"≥ "+(d?.limit_hz??500)+" Hz",icon:Target,x:625,y:340,w:186,to:"decision",kind:"goal"}
  ];
  const editable=state.release||state.draft;
  const label=merged?"已合入 · R05":state.release?"提案 · R05":state.draft?"草稿 · 未发布":"基线 · R04";
  return [
    {id:"cover",name:"前端盖",desc:"1 项分析",icon:Box,x:12,y:220,w:186,to:"CAD05",kind:"part"},
    {id:"budget",name:"前端盖质量",desc:mass?(mass.part_kg*1000).toFixed(3)+" g":"≤ 1.50 kg",icon:Target,x:243,y:77,w:175,parent:"cover",to:"budget",kind:"goal"},
    {id:"files",name:"设计与材料",desc:"设计属性",icon:FileText,x:243,y:148,w:175,parent:"cover",to:"CAD05",kind:"doc"},
    {id:"history",name:"模态验证记录",desc:"证据与判定",icon:ClipboardCheck,x:243,y:219,w:175,parent:"cover",to:"history",kind:"doc"},
    {id:"cadR05",name:"加强筋 · "+(editable?.rib_mm??4)+" mm",desc:label,icon:Layers,x:243,y:290,w:175,parent:"cover",to:"CAD05",kind:"design"},
    {id:"cadR04",name:editable?"加强筋 · 4 mm":"设计提案",desc:editable?"基线 · R04":"编辑参数",icon:Layers,x:243,y:361,w:175,parent:"cover",to:editable?"CAD04":"CAD05",kind:"design"},
    {id:"requirement",name:"一阶固有频率",desc:"≥ "+(d?.limit_hz??500)+" Hz",icon:Target,x:473,y:246,w:182,parent:"cadR05",to:"decision",kind:"goal"},
    {id:"analysis",name:"安装模态",desc:"CalculiX",icon:Activity,x:473,y:318,w:182,parent:"cadR05",to:"conditions",kind:"analysis"},
    {id:"modalR05",name:"八孔固定",desc:value("eight"),icon:ChartColumn,x:707,y:281,w:173,parent:"analysis",to:"R05",kind:"analysis"},
    {id:"four",name:"四孔固定",desc:value("four"),icon:ChartColumn,x:707,y:356,w:173,parent:"analysis",to:"four",kind:"analysis"},
  ];
}

export default function ProjectGraph({state,level,go,focus,selected}:Props){
  const nodes=graph(state,level);
  const ref=useRef<HTMLDivElement>(null), drag=useRef<[number,number]|null>(null);
  const [size,resize]=useState([900,620]);
  const [offset,pan]=useState([0,0]);
  const [zoom,update]=useState(1);
  const [closed,collapse]=useState<string[]>([]);
  const [hand,grab]=useState(false);
  const [menu,show]=useState(false);
  const chosen=nodes.find(n=>n.id===selected)??nodes[0];
  const byId=(id:string)=>nodes.find(n=>n.id===id)!;
  const visible=(n:Node):boolean=>!n.parent || (!closed.includes(n.parent) && visible(byId(n.parent)));
  const list=nodes.filter(visible);
  const fit=Math.min(1.14,(size[0]-36)/892,(size[1]-128)/405);
  const scale=Math.min(2.3,Math.max(.39,fit*zoom));
  const reset=()=>{pan([0,0]);update(1)};
  useEffect(()=>{
    if(!ref.current)return;
    const obs=new ResizeObserver(([e])=>{const {width,height}=e.contentRect;if(width && height)resize([width,height]);});
    obs.observe(ref.current);return ()=>obs.disconnect();
  },[]);
  useEffect(()=>{reset();collapse([]);},[level,state.id]);
  const parents=nodes.filter(n=>nodes.some(c=>c.parent===n.id));
  const changeDepth=(more:boolean)=>{
    if(!more){
      const lowest=parents.filter(n=>visible(n)&&!closed.includes(n.id)&&!parents.some(p=>p.parent===n.id&&!closed.includes(p.id)));
      collapse([...closed,...lowest.map(n=>n.id)]);
    }else collapse(closed.filter(id=>!visible(byId(id))));
  };
  return <div ref={ref} className="ve-canvas pg-canvas" aria-label="前端盖关系图" data-hand={hand}
    onPointerDown={e=>{if(e.button || (e.target as Element).closest("button,.pg-node,.pg-menu"))return;
      show(false);drag.current=[e.clientX-offset[0],e.clientY-offset[1]];e.currentTarget.setPointerCapture(e.pointerId);}}
    onPointerMove={e=>{if(drag.current)pan([e.clientX-drag.current[0],e.clientY-drag.current[1]]);}}
    onLostPointerCapture={()=>drag.current=null}>
    <div className="ve-graph-actions">
      <div className="ve-float">
        <button onClick={()=>go(level===2?"up":"down")}><ArrowLeft/>{level===2?"返回总成":"进入前端盖"}</button>
        <button onClick={()=>changeDepth(true)} disabled={!closed.length}><Plus/>展开一级</button>
        <button onClick={()=>changeDepth(false)} disabled={closed.includes("cover")}><Minus/>收起一级</button>
      </div>
      <button className="ve-float" aria-label="更多关系图操作" aria-expanded={menu} onClick={()=>show(!menu)}><Ellipsis/></button>
      {menu&&<div className="ve-float pg-menu">
        <button onClick={()=>{show(false);collapse([]);reset();}}>展开全部</button>
        <button onClick={()=>{show(false);go("comparison");}}>版本对比</button>
        <button onClick={()=>{show(false);go("history");}}>变更历史</button>
      </div>}
    </div>
    <div className="ve-map" style={{width:892,height:440,transform:"translate(-50%,-50%) translate("+offset[0]+"px,"+offset[1]+"px) scale("+scale+")"}}>
      <svg width="892" height="440">{list.map(n=>{
        if(!n.parent)return null;
        const a=byId(n.parent),x=a.x+a.w,y=a.y;
        return <path key={n.id} d={a.x===n.x?"M"+(n.x+n.w/2)+" "+y+" V"+n.y:n.y===y?"M"+x+" "+y+" H"+n.x:
          "M"+x+" "+y+" C"+(x+21)+" "+y+" "+(n.x-24)+" "+n.y+" "+n.x+" "+n.y}
          fill="none" stroke="#7c97fe" strokeWidth="1.15"/>;
      })}</svg>
      {list.map(n=><div key={n.id} className="pg-node" data-selected={n===chosen} data-kind={n.kind}
        style={{left:n.x,top:n.y,width:n.w}} onDoubleClick={()=>go(n.to)}>
        <button className="pg-label" onClick={()=>focus(n)} aria-label={"选中"+n.name}>
          <span><n.icon/></span><div><strong>{n.name}</strong><small>{n.desc}</small></div>
        </button>
        <button className="pg-open" aria-label={"打开"+n.name} onClick={()=>go(n.to)}><ArrowUpRight/></button>
        {parents.includes(n)&&<button className="pg-toggle" aria-expanded={!closed.includes(n.id)} aria-label={(closed.includes(n.id)?"展开":"收起")+n.name}
          onClick={()=>collapse(closed.includes(n.id)?closed.filter(k=>k!==n.id):[...closed,n.id])}>
          {closed.includes(n.id)?<ChevronRight/>:<ChevronDown/>}</button>}
      </div>)}
    </div>
    <div className="ve-zoom ve-float"><button aria-label="缩小" onClick={()=>update(Math.max(.5,zoom/1.15))}><Minus/></button>
      <button title="适应画布" onClick={reset}>{Math.round(scale*100)}%</button>
      <button aria-label="放大" onClick={()=>update(Math.min(4,zoom*1.15))}><Plus/></button></div>
    <div className="ve-float pg-dock">
      <button aria-label="选择对象" aria-pressed={!hand} onClick={()=>grab(false)}><MousePointer2/></button>
      <button aria-label="平移画布" aria-pressed={hand} onClick={()=>grab(true)}><Hand/></button>
      <button aria-label="适应窗口" onClick={reset}><Maximize/></button>
      <button title="工况对照" onClick={()=>go("conditions")}><GitCompare/></button>
      <button title="变更历史" onClick={()=>go("history")}><History/></button>
      <button onClick={()=>go(chosen.to)}><ArrowUpRight/>进入{chosen.kind==="goal"?"需求":chosen.kind==="analysis"?"分析":"详情"}</button>
    </div>
    {dStatus(state)}
  </div>;
}
function dStatus(state:State){
  return state.validation?.decision.stage==="merged"?<div className="pg-status"><Check/>已合入 · 演练主线 R05</div>:null;
}
