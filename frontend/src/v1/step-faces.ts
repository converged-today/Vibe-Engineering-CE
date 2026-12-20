import {faceSelection,sideKey} from './step-geometry'
import type {FaceSelection,MeshFace,TetMesh} from './step-geometry'

type NamedSet = {name:string,ids:number[]}
export type FaceOptions = {
  controls?:HTMLElement
  ids?:number[]
  sets?:NamedSet[]
  interceptPick?:(id:number)=>boolean
  onPick?:(id:number,selection:FaceSelection)=>void
  onChange?:(selection:FaceSelection)=>void
  onApply?:(selection:FaceSelection)=>void
  onSaveSet?:(set:NamedSet)=>void
}
export type FaceMode = 'cad'|'element'

export function faceCode(face:MeshFace) {
  const [element,side]=face.sides[0]
  return 'firstTriangle' in face ? 'E'+element+' · S'+side : 'F'+face.id
}
export function faceLabel(face:MeshFace) {
  const body=face.body?'实体 '+face.body+' · ':''
  if ('firstTriangle' in face) return body+'单元面'
  return body+face.kind
}

// 草稿、已应用支承、临时高亮互不覆盖。外部可在 React 下一帧渲染前同步读取草稿。
export function createFacePicker(mesh:TetMesh,options:FaceOptions,render:()=>void) {
  let draft=faceSelection(mesh,options.ids??[])
  let applied=draft
  let sets=(options.sets??[]).map(({name,ids})=>({name,ids:faceSelection(mesh,ids).ids}))
  function modeOf(ids:number[]):FaceMode {
    return !mesh.faces.length || (ids.length && ids.every(id=>'firstTriangle' in mesh.byId.get(id)!))
      ? 'element':'cad'
  }
  let mode=modeOf(draft.ids)
  let body=0, error=''
  const bodies=new Set(mesh.faces.map(f=>f.body))
  const enabled=!!(options.controls||options.onPick||options.interceptPick)
  function displayOf(main:FaceSelection,secondary?:FaceSelection,plane=-1,focus?:MeshFace) {
    const marks=new Map<number,number>()
    for (const side of main.sides) marks.set(sideKey(side),plane>=0?1:2)
    for (const side of secondary?.sides??[]) {
      if (marks.has(sideKey(side))) throw Error('主面和从面不能使用相同单元面。')
      marks.set(sideKey(side),1)
    }
    return {marks,plane,focus,preview:main===draft}
  }
  let display=displayOf(draft)
  function preview() {
    display=displayOf(draft)
    render()
  }
  function setSelection(ids:number[]) {
    draft=faceSelection(mesh,ids)
    error=''
    preview()
  }
  function change(ids:number[]) {
    try {
      setSelection(ids)
      options.onChange?.(faceSelection(mesh,draft.ids))
      return true
    } catch (e) {
      error=(e as Error).message
      render()
      return false
    }
  }
  function toggle(id:number,picked=false) {
    if (picked && (options.interceptPick?.(id) || (!options.controls && !options.onPick))) return
    const {ids}=draft
    if (change(ids.includes(id)?ids.filter(i=>i!==id):[...ids,id]) && picked) {
      options.onPick?.(id,faceSelection(mesh,draft.ids))
    }
  }
  function apply() {
    try {
      options.onApply?.(faceSelection(mesh,draft.ids))
      applied=draft
      error=''
      preview()
    } catch(e) {
      error=(e as Error).message
      render()
    }
  }
  function saveSet(raw:string) {
    const name=raw.trim()
    if (!name || [...name].length>48 || /[<>\p{Cc}]/u.test(raw) || sets.some(s=>s.name===name)) {
      throw Error('请输入 1–48 字的不重复名称，不能包含控制字符或尖括号。')
    }
    if (!draft.ids.length) throw Error('请先选择作用面。')
    options.onSaveSet?.({name,ids:[...draft.ids]})
    sets=[...sets,{name,ids:[...draft.ids]}]
    render()
  }
  function select(index:number) {
    if (index!==-1 && (!Number.isInteger(index) || !mesh.planes[index])) throw Error('未找到边界平面。')
    display=displayOf({ids:[],nodes:[],sides:mesh.planes[index]?.sides??[]},undefined,index)
    render()
  }
  function highlight(ids:number[],secondaryIds:number[]=[]) {
    const main=faceSelection(mesh,ids),secondary=faceSelection(mesh,secondaryIds)
    const focus=bodies.size>1 && !(ids.length && secondaryIds.length)
      ? mesh.byId.get(ids[0]??secondaryIds[0]) : undefined
    display=displayOf(main,secondary,-1,focus)
    render()
  }
  function isolate(next:number) {
    if (next!==0 && !bodies.has(next)) throw Error('未找到指定实体。')
    if (bodies.size<2 || next===body) return
    body=next
    render()
  }
  return {
    mesh,options,enabled,
    get state() {
      const selected=new Set(draft.ids)
      const dirty=applied.ids.length!==selected.size || applied.ids.some(id=>!selected.has(id))
      return {draft,selected,sets,mode,body,error,display,dirty}
    },
    select,highlight,isolate,preview,setSelection,selection:()=>faceSelection(mesh,draft.ids),
    toggle,change,apply,saveSet,cancel:()=>change(applied.ids),
    switchMode(next:FaceMode) { mode=next; error=''; preview() },
    focus(id:number) { display=displayOf(faceSelection(mesh,[id]),undefined,-1,mesh.byId.get(id)); render() },
    recall(index:number) {
      const ids=sets[index].ids
      if (!draft.ids.length) mode=modeOf(ids)
      change([...new Set([...draft.ids,...ids])])
    },
  }
}
export type FacePicker=ReturnType<typeof createFacePicker>
