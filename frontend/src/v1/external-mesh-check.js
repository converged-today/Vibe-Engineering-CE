import {checkExternalMidpoints,measureExternalCell} from './external-mesh-geometry.js'

// 只解析自包含网格，不解释求解卡片或访问文件引用。
export const maxBytes=2*1024*1024
const scales=new Map([['mm',1],['m',1000],['cm',10]])
const widths=new Map([['C3D4',4],['C3D8',8],['C3D10',10]])
const parameters=new Map([
  ['HEADING',[]],['NODE',['NSET','SYSTEM']],['ELEMENT',['TYPE','ELSET']],
  ['NSET',['NSET','GENERATE']],['ELSET',['ELSET','GENERATE']],['SURFACE',['TYPE','NAME']]
])
const id=value=>/^\d+$/.test(value)&&Number.isSafeInteger(+value)&&+value>0
const coordinate=value=>{
  if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?$/.test(value)) return NaN
  const x=Number(value.replace(/[dD]/,'E'))
  return x===0 && /[1-9]/.test(value.split(/[eEdD]/)[0])?NaN:x
}
const label=value=>/^[A-Z_][A-Z0-9_.-]{0,79}$/.test(value)

export function inspectExternalMesh(bytes,unit) {
  return parseExternalMesh(bytes,unit).report
}

// 仅在当前窗口使用解析出的原始编号、连接和集合，不把可变映射存入检查摘要。
export function parseExternalMesh(bytes,unit) {
  const scale=scales.get(unit)
  if (!scale) throw Error('请选择长度单位 mm、m 或 cm。')
  if (!bytes.byteLength || bytes.byteLength>maxBytes) throw Error('请选择不超过 2 MiB 的非空网格文件。')
  let text
  try { text=new TextDecoder('utf-8',{fatal:true}).decode(bytes) }
  catch { throw Error('无法按 UTF-8 读取文件，请核对编码。') }
  const nodes=new Map(),elements=new Map(),groups=new Map(),connections=new Map(),issues=[]
  let errors=0,members=0
  function issue(line,message) {
    errors++
    if (issues.length<50) issues.push({line,message:message.length<=240?message:message.slice(0,240)+'…'})
  }
  function add(group,key,line) {
    // 限制 GENERATE 的总展开量，避免少量文本无限扩张。
    if (++members>500000) throw Error('第 '+line+' 行 · 集合成员总量超过 500000。')
    if (!group.items.has(key)) group.items.set(key,line)
  }
  const types=new Set()
  let section,group,generate,header,hasData,type,pending
  function finish() {
    if (pending) {
      issue(pending.line,'C3D10 单元连接续行不完整。')
      pending=undefined
    }
    if (section && section!=='HEADING' && !hasData) {
      issue(header,group?'空集 · '+group.kind+' '+group.name:'*'+section+' 数据段为空。')
    }
  }
  function open(line,fields) {
    finish()
    section=undefined
    group=undefined
    header=line
    hasData=false
    const kind=fields[0].slice(1).toUpperCase()
    const allowed=parameters.get(kind)
    if (!allowed) return issue(line,'不支持 *'+kind+'。请提供仅含网格的自包含 INP。')
    const options=new Map()
    for (const field of fields.slice(1)) {
      const [key,value,extra]=field.toUpperCase().split('=').map(s=>s.trim())
      if (!allowed.includes(key)||options.has(key)||extra!==undefined||
          (key==='GENERATE'?value!==undefined:!value)) return issue(line,'*'+kind+' 参数无效或重复 · '+field)
      options.set(key,value)
    }
    if (kind==='NODE' && (options.get('SYSTEM')??'R')!=='R') return issue(line,'仅支持直角坐标。')
    type=options.get('TYPE')
    if (kind==='ELEMENT' && !widths.has(type)) {
      return issue(line,'不支持的单元类型 · '+(type??'未指定')+'，仅支持 C3D4、C3D8 和 C3D10。')
    }
    if (kind==='SURFACE' && (options.get('TYPE')??'ELEMENT')!=='ELEMENT') return issue(line,'仅支持单元表面。')
    const setKind=kind==='NODE'?'NSET':kind==='ELEMENT'?'ELSET':kind
    const name=options.get(setKind==='SURFACE'?'NAME':setKind)
    if (name!==undefined || ['NSET','ELSET','SURFACE'].includes(kind)) {
      if (!name||!label(name)) return issue(line,setKind+' 集合名缺失或无效。')
      const key=setKind+':'+name
      if (!groups.has(key)) {
        if (groups.size>=256) throw Error('第 '+line+' 行 · 集合数超过 256。')
        groups.set(key,{kind:setKind,name,line,items:new Map()})
      }
      group=groups.get(key)
    }
    section=kind
    generate=options.has('GENERATE')
  }
  function entry(line,fields) {
    const [key,...values]=fields
    if (section==='NODE'||section==='ELEMENT') {
      const point=section==='NODE',table=point?nodes:elements,title=point?'节点':'单元'
      if (!id(key)) return issue(line,title+'编号须为正整数。')
      const prior=table.get(+key)
      if (prior) return issue(line,title+'编号重复 · '+key+'，首次在第 '+prior.line+' 行。')
      if (point) {
        const xyz=values.map(coordinate)
        if (xyz.length!==3 || xyz.some(x=>!Number.isFinite(x*scale))) return issue(line,'节点 '+key+' 的三维坐标无效。')
        nodes.set(+key,{xyz,line})
      } else {
        const refs=values.map(Number),width=widths.get(type)
        if (refs.length!==width || !values.every(id) || new Set(refs).size!==width) {
          return issue(line,type+' 单元 '+key+' 须连接'+(width===4?'四':width)+'个不同的有效节点号。')
        }
        const signature=refs.slice(0,type==='C3D8'?8:4).sort((a,b)=>a-b).join(',')
        if (connections.has(signature)) {
          issue(line,'单元 '+key+' 连接重复，首次在第 '+connections.get(signature)+' 行。')
        } else connections.set(signature,line)
        elements.set(+key,{type,refs,line})
        types.add(type)
      }
      if (group) add(group,+key,line)
    } else if (section==='SURFACE') {
      if (values.length!==1||!/^S[1-6]$/i.test(values[0])||(!id(key)&&!label(key.toUpperCase()))) {
        return issue(line,'表面 '+group.name+' 须指定单元号或单元集，四面体 S1 至 S4，六面体 S1 至 S6。')
      }
      add(group,(id(key)?Number(key):key.toUpperCase())+','+values[0].toUpperCase(),line)
    } else if (generate) {
      const [start,end,step=1]=fields.map(Number)
      if (![2,3].includes(fields.length)||!fields.every(id)||end<start||(end-start)%step) {
        return issue(line,group.name+' 的 GENERATE 范围或步长无效。')
      }
      const n=(end-start)/step+1
      if (n>500000-members) throw Error('第 '+line+' 行 · 集合生成范围过大。')
      for (let i=0;i<n;i++) add(group,start+i*step,line)
    } else {
      for (const value of fields) {
        if (!id(value)) return issue(line,group.name+' 仅接受正整数编号。')
        add(group,+value,line)
      }
    }
  }
  const lines=text.split(/\r\n?|\n/)
  for (let i=0;i<lines.length;i++) {
    const raw=lines[i].trim(),line=i+1
    if (!raw||raw.startsWith('**')) continue
    if (raw.length>8192 || /[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(raw)) {
      throw Error('第 '+line+' 行 · 行过长或含非法控制字符。')
    }
    const fields=raw.replace(/,$/,'').split(',').map(s=>s.trim())
    if (raw.startsWith('*')) open(line,fields)
    else if (!header) issue(line,'数据前缺少 INP 关键字。')
    else if (section && section!=='HEADING') {
      hasData=true
      if (section==='ELEMENT' && type==='C3D10') {
        const row=pending??{line,fields:[]}
        row.fields.push(...fields)
        if (raw.endsWith(',') && row.fields.length<11) {
          pending=row
          continue
        }
        pending=undefined
        entry(row.line,row.fields)
      } else entry(line,fields)
    }
  }
  finish()
  if (!errors && (!nodes.size || !elements.size)) issue(header||1,'未找到有效的 *NODE 和 *ELEMENT 记录。')
  const sets=[],tetraInSet=new Map()
  // S5 和 S6 要求目标全为六面体。每组至多查一次，避免反复展开大型 ELSET。
  function tetrahedron(target) {
    if (id(target)) return elements.get(+target)?.type!=='C3D8'?+target:undefined
    if (!tetraInSet.has(target)) {
      let found
      for (const n of groups.get('ELSET:'+target).items.keys()) if (elements.get(n)?.type!=='C3D8') {
        found=n
        break
      }
      tetraInSet.set(target,found)
    }
    return tetraInSet.get(target)
  }
  for (const {kind,name,line,items} of groups.values()) {
    sets.push({kind,name,line,count:items.size})
    for (const [item,row] of items) {
      if (kind==='SURFACE') {
        const [target,side]=item.split(',')
        if (id(target)?!elements.has(+target):!groups.get('ELSET:'+target)?.items.size) {
          issue(row,'表面 '+name+' 引用缺失单元或空单元集 '+target+'。')
        } else if (side==='S5'||side==='S6') {
          const n=tetrahedron(target)
          if (n && elements.has(n)) issue(row,'表面 '+name+' 的单元 '+n+' 为 '+elements.get(n).type+'，仅支持 S1 至 S4。')
        }
      } else if (!(kind==='NSET'?nodes:elements).has(item)) {
        issue(row,kind+' '+name+' 引用缺失'+(kind==='NSET'?'节点':'单元')+' '+item+'。')
      }
    }
  }
  const low=[Infinity,Infinity,Infinity],high=[-Infinity,-Infinity,-Infinity]
  for (const {xyz} of nodes.values()) {
    for (let i=0;i<3;i++) {
      low[i]=Math.min(low[i],xyz[i]*scale)
      high[i]=Math.max(high[i],xyz[i]*scale)
    }
  }
  let minDet=Infinity,worst=0,bad=0,minElement,worstElement
  if (types.has('C3D10')) checkExternalMidpoints(elements,nodes,issue)
  for (const [key,{type,refs,line}] of elements) {
    const missing=refs.filter(x=>!nodes.has(x))
    if (missing.length) {
      issue(line,'单元 '+key+' 引用缺失节点 '+missing.join('、')+'。')
      continue
    }
    const {det,ratio}=measureExternalCell(type,refs.map(x=>nodes.get(x).xyz))
    if (!Number.isFinite(det*scale**3)||!Number.isFinite(ratio)||det<=0) {
      bad++
      issue(line,'单元 '+key+(det<0?' 方向反向，雅可比行列式为负。':det===0?' 退化，雅可比行列式为零。':' 尺度或行列式异常。'))
    }
    if (det<minDet) {minDet=det;minElement=key}
    if (ratio>worst) {worst=ratio;worstElement=key}
  }
  const span=high.map((x,i)=>x-low[i])
  if (nodes.size && !span.every(Number.isFinite)) issue(1,'坐标范围异常，请检查单位与尺度。')
  const elementTypes=[...types].sort()
  const report={unit,points:nodes.size,count:elements.size,element_type:types.size>1?'MIXED':elementTypes[0]??'',bad,
    minDet:Number.isFinite(minDet)?minDet:null,minElement,worst:Number.isFinite(worst)&&worst>0?worst:null,
    worstElement,bounds_mm:nodes.size?[...low,...high]:null,sets,issues,errors,bound:false,mapped:false}
  if (types.size!==1||!types.has('C3D4')) report.element_types=elementTypes
  return {report,nodes,elements,groups,scale}
}
