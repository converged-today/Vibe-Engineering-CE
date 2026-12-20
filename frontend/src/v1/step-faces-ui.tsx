import {useLayoutEffect,useRef,useState} from 'react'
import type {ButtonHTMLAttributes,ReactNode} from 'react'
import type {FacePicker} from './step-faces'
import {faceCode,faceLabel} from './step-faces'

// 沿用 V1 cae.js 的图标和 cae.css 的 s-pick、s-side、s-dialog。
const paths={
  face:'M4 8l10-5 7 9-10 8zM4 8l7 12', tree:'M3 4h6v5H3zM14 10h7v4h-7zm0 8h7v4h-7zM6 9v11h8m-8-8h8',
  mesh:'M3 4h18v16H3zM9 4v16m6-16v16M3 9h18M3 15h18M3 4l18 16',
  select:'M5 3l15 10-7 1-3 7z',pan:'M5 13V6a1.5 1.5 0 0 1 3 0v6-8a1.5 1.5 0 0 1 3 0v8-9a1.5 1.5 0 0 1 3 0v9-7a1.5 1.5 0 0 1 3 0v9l3-3c2-2 3 0 2 2l-6 8H9L3 14q-1-3 2-1',
  zoom:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',clip:'M3 5h18l-5 14H2zM13 2 8 22',
  ok:'M4 12l5 5L20 6',x:'M6 6l12 12M18 6 6 18',undo:'M8 4 3 9l5 5M3 9h11a6 6 0 1 1 0 12h-4',
  minus:'M5 12h14',add:'M5 12h14M12 5v14',
}
type ButtonProps=ButtonHTMLAttributes<HTMLButtonElement> & {icon?:keyof typeof paths,on?:boolean}
export function Button({icon,on,children,className='',title,...props}:ButtonProps) {
  return <button type="button" className={'s-btn '+className+(on?' on':'')} title={title}
    aria-label={title} aria-pressed={on} {...props}>
    {icon && <svg className="s-icon" width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[icon]}/></svg>}
    {children && <span>{children}</span>}
  </button>
}

type PanelProps={picker:FacePicker, pool:boolean, setPool:(open:boolean)=>void, activate:()=>void}
function FaceModeButtons({picker,activate}:Pick<PanelProps,'picker'|'activate'>) {
  const {mode}=picker.state
  return <div className="s-selector">
    <Button on={mode==='cad'} icon="face" disabled={!picker.mesh.faces.length}
      onClick={()=>{activate();picker.switchMode('cad')}}>CAD 面</Button>
    <Button on={mode==='element'} icon="mesh"
      onClick={()=>{activate();picker.switchMode('element')}}>单元面</Button>
  </div>
}

// 大型网格保留全部可选项，分批显示，避免“全选”时生成数万个按钮。
function FaceList({count,children}:{count:number, children:(start:number,end:number)=>ReactNode}) {
  const [page,setPage]=useState(0)
  const limit=120, last=Math.max(0,Math.ceil(count/limit)-1), active=Math.min(page,last)
  return <>
    {children(active*limit,(active+1)*limit)}
    {last>0 && <div className="vm-pages">
      <Button className="mini" disabled={!active} onClick={()=>setPage(active-1)}>上一页</Button>
      <small>{active+1} / {last+1}</small>
      <Button className="mini" disabled={active===last} onClick={()=>setPage(active+1)}>下一页</Button>
    </div>}
  </>
}

export function ObjectList({picker,setPool,activate}:PanelProps) {
  const {mode,selected,body}=picker.state
  const all=mode==='cad'?picker.mesh.faces:picker.mesh.elementFaces
  const items=body?all.filter(f=>f.body===body):all
  return <div className="s-side">
    <div className="s-eh"><b>指派 · 作用面</b><Button icon="x" title="关闭列表" onClick={()=>setPool(false)}/></div>
    <FaceModeButtons picker={picker} activate={activate}/>
    <FaceList key={mode+body} count={items.length}>{(start,end)=>
      <div className="s-pool" key={start}>{items.slice(start,end).map(face=>{
        const label=faceCode(face)+'　'+faceLabel(face)
        return <Button key={face.id} data-face-id={face.id} title={label} on={selected.has(face.id)}
          icon={selected.has(face.id)?'ok':mode==='cad'?'face':'mesh'}
          onClick={()=>picker.toggle(face.id)}>{label}</Button>
      })}</div>}
    </FaceList>
    <div className="s-foot">
      <Button onClick={()=>picker.change(items.map(f=>f.id))}>全选</Button>
      <Button onClick={()=>picker.change([])}>清空</Button>
      <Button className="primary" onClick={()=>setPool(false)}>完成</Button>
    </div>
  </div>
}

export function FaceDialog({picker,close,discard=false}:{picker:FacePicker,close:()=>void,discard?:boolean}) {
  const dialog=useRef<HTMLDialogElement>(null)
  const [error,setError]=useState('')
  const {draft,sets}=picker.state
  useLayoutEffect(()=>{
    dialog.current?.showModal()
    dialog.current?.querySelector('input')?.select()
  },[])
  const title=discard?'放弃当前编辑？':'保存命名选集'
  return <dialog ref={dialog} className="s-dialog" aria-label={title} onCancel={close}
    onKeyDown={e=>e.stopPropagation()}>
    {discard ? <>
      <div className="s-eh"><b>{title}</b></div>
      <div className="s-dialogbody">已应用的配置不受影响。</div>
      <div className="s-foot"><Button onClick={close}>取消</Button>
        <Button className="primary" onClick={()=>{picker.cancel();close()}}>放弃</Button></div>
    </> :
    <form onSubmit={event=>{
      event.preventDefault()
      try {
        picker.saveSet(event.currentTarget.querySelector('input')!.value)
        close()
      } catch(e) { setError((e as Error).message) }
    }}>
      <div className="s-eh"><b>{title}</b><Button icon="x" title="关闭" onClick={close}/></div>
      <div className="s-dialogbody">
        <label>选集名称<input className="s-text" defaultValue={'面选集 '+(sets.length+1)}
          onInput={()=>setError('')}/></label>
        <div className="s-note">{draft.ids.length} 个面，绑定当前网格版本。</div>
        {error && <div className="s-error" role="alert">{error}</div>}
      </div>
      <div className="s-foot"><Button onClick={close}>取消</Button><Button type="submit" className="primary">保存</Button></div>
    </form>}
  </dialog>
}

export function FaceControls({picker,pool,setPool,activate}:PanelProps) {
  const {draft,dirty,sets,mode,display,error}=picker.state
  const [naming,setNaming]=useState(false)
  const target=useRef<HTMLDivElement>(null)
  const {ids}=draft
  function edit(ids:number[]) {
    // 清空会禁用按钮，移除会销毁按钮，先把快捷键焦点还给当前编辑器。
    target.current?.focus({preventScroll:true})
    picker.change(ids)
  }
  return <div className="st27 vm-faces">
    <div className="s-area" tabIndex={-1} ref={target}>
      <div className={'s-pick'+(display.preview?' active':'')}>
        <div>
          <Button title="拾取作用面" icon={mode==='cad'?'face':'mesh'}
            onClick={()=>{activate();picker.preview()}}>{mode==='cad'?'作用面':'作用单元面'} ({ids.length})</Button>
          <Button className="mini" disabled={!ids.length} onClick={()=>edit([])}>清空</Button>
        </div>
        <FaceList count={ids.length}>{(start,end)=>
          <div className="s-chips" key={start}>
            {ids.slice(start,end).map(id=>{
              const face=picker.mesh.byId.get(id)!, code=faceCode(face)
              return <div key={id}>
                <Button title={'高亮 '+code} onClick={()=>picker.focus(id)}>{code}　{faceLabel(face)}</Button>
                <Button title={'移除 '+code} icon="x" onClick={()=>edit(ids.filter(item=>item!==id))}/>
              </div>
            })}
            {!ids.length && <small>点选模型上的面，或从对象列表添加</small>}
          </div>}
        </FaceList>
        <div>
          <Button className="mini" icon="tree" title="列出可用面"
            onClick={()=>{activate();picker.preview();setPool(!pool)}}>从列表选</Button>
          <Button className="mini" disabled={!ids.length} onClick={()=>setNaming(true)}>保存选集</Button>
        </div>
        {!!sets.length && <select aria-label="使用命名选集" value="" onChange={e=>{
          e.currentTarget.focus({preventScroll:true})
          if (e.target.value) picker.recall(+e.target.value)
        }}>
          <option value="">添加命名选集…</option>
          {sets.map((s,i)=><option key={s.name} value={i}>{s.name}</option>)}
        </select>}
      </div>
      {ids.length>0 && <div className="s-hint">{draft.sides.length} 个单元面 · {draft.nodes.length} 节点</div>}
      {error && <div role="alert" className="s-error">{error}</div>}
      <div className="s-foot">
        <small role="status" className={dirty?'ve-orange':''}>{dirty?'未应用':ids.length?'已应用':'未选择'}</small>
        <Button disabled={!dirty && display.preview} onClick={()=>{setPool(false);picker.cancel()}}>取消</Button>
        <Button className="primary" aria-keyshortcuts="Control+Enter Meta+Enter" disabled={!dirty && !ids.length}
          onClick={()=>{setPool(false);picker.apply()}}>应用</Button>
      </div>
      {naming && <FaceDialog picker={picker} close={()=>setNaming(false)}/>}
    </div>
  </div>
}
