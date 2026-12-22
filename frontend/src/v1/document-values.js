// AC-061、062。本机 PDF 接口只接收纯文本或已登记的内容摘要。
async function request(workspace,operation,data){
  const response=await fetch('/api/personal/docs/'+operation,{
    method:'POST',cache:'no-store',
    headers:{'X-VE-Workspace':workspace,'Content-Type':'application/json'},
    body:JSON.stringify(data),
  })
  if(!response.ok){
    const detail=(await response.json().catch(()=>({}))).detail
    throw Error(typeof detail==='string'?detail:detail?.message||'本机 PDF 服务无法处理此文档。')
  }
  if(response.headers.get('X-VE-Workspace')!==workspace)throw Error('工作区已切换，请重新核对。')
  return response
}

export async function exportPdf(workspace,title,body){
  if(title.length>300||body.length>200000)throw Error('PDF 标题最多 300 字符，正文最多 200000 字符。')
  const response=await request(workspace,'pdf',{title,body})
  const data=await response.arrayBuffer()
  const decode=part=>new TextDecoder().decode(part)
  if(!response.headers.get('Content-Type')?.startsWith('application/pdf')||decode(data.slice(0,5))!=='%PDF-'||
    !decode(data.slice(-1024)).includes('%%EOF'))throw Error('服务返回的 PDF 文件不完整。')
  return data
}

export async function pdfPages(workspace,file){
  if(file.kind!=='attachment'||file.attachmentKind!=='pdf'||!file.hash||file.hash!==file.source?.blob_sha256)
    throw Error('请先导入受管 PDF 副本，再提取候选。')
  const result=await (await request(workspace,'text',{blob_sha256:file.hash})).json()
  if(result.blob_sha256!==file.hash||!Array.isArray(result.pages)||result.pages.length>200||
    result.pages.some((p,i)=>!Number.isInteger(p.page)||p.page<=0||i&&p.page<=result.pages[i-1].page||typeof p.text!=='string')||
    result.pages.reduce((sum,p)=>sum+p.text.length,0)>500000)throw Error('PDF 的原件摘要或页码、原文长度不符合要求。')
  return result.pages
}

const quantities={
  GPa:['压力',1e9],MPa:['压力',1e6],kPa:['压力',1e3],Pa:['压力',1],kHz:['频率',1000],Hz:['频率',1],
  mm:['长度',.001],cm:['长度',.01],m:['长度',1],kg:['质量',1],g:['质量',.001],kN:['力',1000],N:['力',1],
  'kg/m³':['密度',1],'g/cm³':['密度',1000],'°C':['温度',1],'℃':['温度',1],'%':['比例',1],
}
const measure=/([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(kg\s*\/\s*m[³3]|g\s*\/\s*cm[³3]|GPa|MPa|kPa|Pa|kHz|Hz|kg|g|mm|cm|m|kN|N|°C|℃|%)(?![A-Za-z0-9/])/g
function property(label){
  const key=label.replace(/[\s:：=,，;；。·|≥≤<>]+/g,'')
  for(const name of ['弹性模量','杨氏模量','密度','屈服强度','抗拉强度','厚度','位移','应力','频率','温度']){
    if(key.includes(name))return name==='杨氏模量'?'弹性模量':name
  }
  return key==='E'?'弹性模量':key
}

// 保留原文位置，单位换算仅用于提示差异，不把候选自动写入材料或求解条件。
export function valueCandidates(pages){
  const rows=[],groups=new Map()
  for(const {page,text} of pages)for(const [i,line] of text.split(/\r\n?|\n/).entries()){
    let start=0,last=''
    for(const match of line.matchAll(measure)){
      const value=Number(match[1]),unit=match[2].replaceAll(/\s/g,'').replace('3','³')
      const name=property(line.slice(start,match.index))||last
      last=name;start=match.index+match[0].length
      if(!Number.isFinite(value))continue
      const row={page,line:i+1,column:match.index+1,text:line,value,unit,name}
      if(name){
        const [dimension,scale]=quantities[unit],normal=value*scale
        const group=groups.get(name)
        if(!group)groups.set(name,{dimension,normal,unit})
        else{
          if(group.dimension!==dimension||group.unit!==unit)group.units=true
          if(group.dimension!==dimension||Math.abs(normal-group.normal)>Math.max(Math.abs(normal),Math.abs(group.normal))*1e-12)
            group.conflict=true
        }
      }
      rows.push(row)
      if(rows.length>500||line.length>4000)throw Error('候选超过 500 项或原文行过长，请缩小资料范围后重试。')
    }
  }
  return rows.map(row=>{
    const group=groups.get(row.name)
    return {...row,conflict:!!group?.conflict,units:!!group?.units}
  })
}
