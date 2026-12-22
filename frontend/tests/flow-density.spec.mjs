// 第 02、11 章 AC-010、012。每个用例独占内存中的内置发动机，不读写本机工程。
import {test,expect} from '@playwright/test'
import {createHash} from 'node:crypto'

test.use({viewport:{width:1440,height:900}})

async function openExample(page){
 let state=null,revision=0
 const errors=[],unexpected=[]
 page.on('pageerror',e=>errors.push(e.message))
 await page.route('**/api/**',route=>{
  const r=route.request(),path=new URL(r.url()).pathname
  const headers={'X-VE-Workspace':'flow-density'}
  if(path==='/api/personal/session'){
   if(r.method()==='GET')return route.fulfill({headers,json:{revision,state}})
   if(r.method()==='PUT'&&r.postDataJSON().expected_revision===revision){
    state=r.postDataJSON().state
    return route.fulfill({headers,json:{revision:++revision}})
   }
  }
  if(r.method()!=='GET')unexpected.push(r.method()+' '+path)
  return route.fulfill({status:404,headers,json:{}})
 })
 await page.goto('/#flow')
 const plot=page.locator('.fl-plot')
 await expect(plot).toBeVisible()
 const op=(key,id)=>page.locator('[data-fl="'+key+'"]'+(id?'[data-fi="'+id+'"]':''))
 const node=id=>page.locator('[data-nd="'+id+'"]')
 const row=id=>page.locator('[data-row="'+id+'"]')
 const flush=async()=>{
  expect(await page.evaluate(()=>VE.session.flush())).toBe(true)
  expect(errors).toEqual([])
  expect(unexpected).toEqual([])
 }
 return {plot,op,node,row,flush}
}

// 不包含临时布局、焦点和正在查看的方案。归属、依赖、采用版及运行须逐项一致。
const dependencies=page=>page.evaluate(()=>({
 nodes:VE.s.nodes.map(n=>[n.id,n.type,n.parent,n.input,n.counterpart]),
 placements:VE.s.nodes.filter(n=>n.type==='part'&&!n.standalone).map(n=>[n.id,VE.vt.part(n.id).adopted]),
 groups:VE.s.graph.groups.map(g=>[g.id,g.ids,g.members]),
 edges:VE.s.edges,runs:VE.s.runs.map(r=>[r.id,r.node,r.rev,r.caseId,r.vtSnap,r.accepted]),
 jobs:VE.s.jobs.map(j=>j.id),
}))
const hash=data=>createHash('sha256').update(JSON.stringify(data)).digest('hex')
const layout=page=>page.evaluate(()=>{
 const {pos,cam,manual,branchFold}=VE.s.graph
 return {pos,cam,manual,branchFold}
})

test('AC-010 七项需求与七条连线，拖动和缩放后整理还原，展开方案不复制对象与依赖',async({page},info)=>{
 const {plot,op,node,row,flush}=await openExample(page)
 const initial=await dependencies(page),ids=[]
 const dialog=page.locator('dialog[open]')
 for(let i=1;i<=7;i++){
  await op('add').click()
  await dialog.locator('#vobj').selectOption('block')
  await dialog.locator('#nkind').selectOption('req')
  const name='缸体密集验证 '+i
  await dialog.locator('#nname').fill(name)
  await dialog.locator('#nconfirm').click()
  await expect(dialog.locator('[name=parent]')).toHaveValue('block')
  await dialog.locator('[type=submit]').click()
  await expect(page.locator('.lib-tabs')).toContainText(name)
  ids.push(await page.evaluate(()=>VE.active().id))
  await page.locator('[data-ve="tab:flow:"]').click()
 }
 expect(new Set(ids).size).toBe(7)
 await op('fit').click()
 for(const [i,id] of ids.entries()){
  await expect(node(id)).toHaveCount(1)
  if(i===0)await node('modal').locator('[data-port]').dragTo(node(id))
  else{
   await node('modal').locator('[data-port]').click()
   await page.locator('.fl-menu [data-fl=link]').click()
   await dialog.locator('#fl-other').selectOption(id)
   await dialog.locator('[data-flok]').click()
  }
  await expect(dialog.locator('[name=fl-kind][value=reference]')).toBeChecked()
  await dialog.locator('#fl-note').fill('验证依据 '+(i+1))
  await dialog.locator('[data-flok]').click()
  await expect(dialog).toHaveCount(0)
 }
 const before=await dependencies(page),digest=hash(before)
 expect(before.nodes).toHaveLength(initial.nodes.length+7)
 expect(before.edges.slice(initial.edges.length).map(e=>[e.a,e.b,e.kind])).toEqual(ids.map(id=>['modal',id,'reference']))
 expect(before.edges.filter(e=>e.kind==='data')).toEqual(initial.edges.filter(e=>e.kind==='data'))
 const tags=page.locator('button.fl-tag[data-wire]')
 await expect(tags).toHaveCount(before.edges.length)
 await op('hide').click()
 await expect(tags).toHaveCount(0)
 await op('table').click()
 await page.locator('.fl-search input').fill('密集验证 4')
 await expect(row(ids[3])).toHaveCount(1)
 await row(ids[3]).locator('[data-fl=find]').click()
 await expect(node(ids[3])).toHaveClass(/fl-picked/)
 await op('fit').click()
 await op('fold','first').click()
 await op('wires').click()
 const search=dialog.locator('[data-wire-search]')
 await search.fill('缸体密集验证 4')
 await expect(dialog.locator('li')).toHaveCount(1)
 const wire=dialog.locator('li').filter({hasText:'缸体密集验证 4'})
 await expect(wire).toContainText('验证依据 4')
 await wire.locator('[data-fl=wireFind]').click()
 await expect(node('modal')).toHaveClass(/fl-neighbor/)
 await expect(node(ids[3])).toHaveClass(/fl-neighbor/)
 await expect(tags).toHaveCount(before.edges.length)
 await expect(tags.and(page.locator('.fl-active'))).toHaveAttribute('data-owner',ids[3])
 await op('wires').click()
 await search.fill(ids[3])
 await expect(wire).toBeVisible()
 await search.press('Home')
 await search.press('Delete')
 await expect(search).toHaveValue(ids[3].slice(1))
 await dialog.locator('[data-ve=close]').click()
 expect(hash(await dependencies(page))).toBe(digest)
 await op('unlink').click()
 await expect.poll(async()=> (await dependencies(page)).edges.length).toBe(before.edges.length-1)
 await op('undo').click()
 await expect.poll(async()=>hash(await dependencies(page))).toBe(digest)
 await op('fit').click()
 const id=ids[3],old=await layout(page)
 const rect=await node(id).boundingBox()
 const x=rect.x+rect.width/2,y=rect.y+rect.height/2
 await page.mouse.move(x,y)
 await page.mouse.down()
 await page.mouse.move(x+38,y-12,{steps:6})
 await page.mouse.up()
 const moved=await layout(page)
 expect(moved.pos[id]).not.toEqual(old.pos[id])
 expect(moved.manual).toContain(id)
 const bounds=await plot.boundingBox()
 await page.mouse.move(bounds.x+bounds.width/2,bounds.y+bounds.height/2)
 await page.mouse.wheel(0,-100)
 await expect.poll(async()=> (await layout(page)).cam?.k).toBeGreaterThan(moved.cam.k)
 const manual=await layout(page)
 await op('tidy').click()
 await expect(page.locator('.fl-strip')).toContainText('整理预览')
 expect((await layout(page)).pos[id]).not.toEqual(manual.pos[id])
 await op('restore').click()
 expect(await layout(page)).toEqual(manual)
 await op('vtExpand','block').click()
 const cards=page.locator('.fl-vt-card')
 expect(await cards.evaluateAll(list=>list.map(e=>e.dataset.key))).toEqual(['V8','V8-T1','V8-T2'])
 await expect(node('block')).toHaveCount(1)
 await expect(tags).toHaveCount(before.edges.length)
 expect(hash(await dependencies(page))).toBe(digest)
 await op('vtExpand','block').click()
 await expect(cards).toHaveCount(0)
 expect(await layout(page)).toEqual(manual)
 await flush()
 await page.reload()
 await expect(plot).toBeVisible()
 const restored=await layout(page),after=await dependencies(page)
 await info.attach('graph.json',{body:JSON.stringify({manual,restored,before:digest,after:hash(after)}),contentType:'application/json'})
 expect(restored).toEqual(manual)
 expect(after).toEqual(before)
 await flush()
})

test('AC-012 图树表选择独立方案，筛选排序保留焦点，定位只展开目标路径',async({page},info)=>{
 const {op,row,node,flush}=await openExample(page)
 const before=await dependencies(page)
 const tree=page.locator('.ve-tree')
 for(const key of ['engine','blockGroup','block','grp_first','vt-dir-block','vt-choice-block-V8']){
  const entry=tree.locator('[data-dir="'+key+'"]')
  if(await entry.getAttribute('aria-expanded')==='false')await entry.locator(':scope > .ve-leaf .ve-tog').click()
 }
 const verify=async(key,locate)=>{
  const title=key.replace('-',' · ')
  await expect(tree.locator('[data-ve="vtPick:block"]')).toHaveText(title)
  await expect(tree.locator('[data-ve="vtSwitch:block:'+key+'"]')).toHaveAttribute('aria-current','true')
  await expect(locate('block')).toHaveCount(1)
  await expect(locate('block').locator('.fl-vt-pick')).toHaveText(title)
  for(const id of ['modal','stress','buckling']){
   await expect(locate(id).locator('.fl-vt-input')).toHaveText(title)
   await expect(tree.locator('[data-dir="'+id+'"] > .ve-leaf .ve-rev')).toHaveText(title)
  }
  expect(await dependencies(page)).toEqual(before)
 }
 await tree.locator('[data-ve="vtSwitch:block:V8-T1"]').click()
 await verify('V8-T1',node)
 await expect(node('modal')).toContainText('待复算')
 await op('table').click()
 await verify('V8-T1',row)
 await row('block').locator('[data-fl=vtPick]').click()
 await page.locator('dialog[open] [data-ve="vtSwitch:block:V8-T2"]').click()
 await verify('V8-T2',row)
 await expect(row('block').locator('.fl-cell-rev')).toContainText('采用 V8')
 await expect(row('modal')).toContainText('651.5 Hz')
 await op('graph').click()
 await verify('V8-T2',node)
 await op('fit').click()
 await op('fold','first').click()
 await op('collapseAll').click()
 const closed=(await layout(page)).branchFold
 await op('table').click()
 await op('flat').click()
 const kind=page.locator('[data-filter=kind]'),query=page.locator('.fl-search input')
 const keys=()=>page.locator('[data-row]:not(.fl-context)').evaluateAll(items=>items.map(n=>n.dataset.row))
 await kind.selectOption('part')
 expect((await keys()).sort()).toEqual(before.placements.map(([id])=>id).sort())
 const versions=()=>page.locator('[data-row] .fl-cell-rev .fl-vt-pick').allInnerTexts()
 const original=await versions(),collator=new Intl.Collator('zh-CN',{numeric:true})
 expect(original).toHaveLength(before.placements.length)
 for(const order of [1,-1,0]){
  await op('sort','rev').click()
  expect(await versions()).toEqual([...original].sort((a,b)=>order*collator.compare(a,b)))
 }
 await op('tree').click()
 await kind.selectOption('analysis')
 await page.locator('[data-filter=filter]').selectOption('ok')
 for(const spelling of ['v8 t2','V8 · T2','V8-T2']){
  await query.fill(spelling)
  expect(await keys()).toEqual(['modal'])
 }
 await op('sort','name').click()
 await row('modal').locator('[data-fl=find]').click()
 await expect(node('modal')).toHaveClass(/fl-picked/)
 await expect(page.locator('[data-box=first]')).not.toHaveClass(/fl-closed/)
 expect((await layout(page)).branchFold).toEqual(closed.filter(id=>!['engine','blockGroup','block'].includes(id)))
 await verify('V8-T2',node)
 await op('table').click()
 await expect(query).toHaveValue('V8-T2')
 await expect(op('sort','name').locator('..')).toHaveAttribute('aria-sort','ascending')
 await op('reset').click()
 await query.fill('裸缸体自由模态')
 await row('@case/modal/0').locator('[data-fl=find]').click()
 await expect(page.locator('[data-case=bare].fl-picked')).toHaveCount(1)
 await expect(tree.locator('[data-dir=case_modal_bare] > .ve-on')).toHaveCount(1)
 const located=await page.evaluate(()=>({id:VE.s.selected,caseId:VE.s.activeCase.modal,folds:VE.s.graph.branchFold}))
 expect(located).toEqual({id:'modal',caseId:'bare',folds:closed.filter(id=>!['engine','blockGroup','block','modal'].includes(id))})
 await info.attach('table-focus.json',{body:JSON.stringify({located,placements:before.placements}),contentType:'application/json'})
 await op('vtReset').click()
 await verify('V8',node)
 await flush()
})

test('AC-009/012 搜索和保存遵循工作页、弹窗和文本输入焦点，支持 Mac 组合键',async({page})=>{
 const {op,row,flush}=await openExample(page)
 const before=await dependencies(page)
 for(const key of ['Control','Meta']){
  await page.keyboard.press(key+'+k')
  const search=page.locator('#vsearch')
  await expect(search).toBeFocused()
  await search.fill('modal')
  await expect(page.locator('#vlist [data-ve="goto:modal"]')).toBeVisible()
  await search.fill('不存在的对象')
  await expect(page.locator('#vlist button:visible')).toHaveCount(0)
  await search.press('Enter')
  await expect(search).toBeVisible()
  await search.fill('modal')
  await search.press('ArrowDown')
  await expect(search).toBeFocused()
  await search.press('Tab')
  await expect(page.locator('#vlist [data-ve="goto:modal"]')).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(search).toHaveCount(0)
  await page.keyboard.press(key+'+s')
  await expect(page.locator('#toast')).toHaveText('已保存工作草稿')
 }
 await op('table').click()
 const input=page.locator('.fl-search input')
 await input.fill('裸缸体自由模态')
 await input.press('ArrowLeft')
 await input.press('Control+k')
 await expect(page.locator('#vsearch')).toHaveCount(0)
 await input.fill('裸缸体自由模态')
 const target=row('@case/modal/0')
 await target.focus()
 await page.keyboard.press('ArrowUp')
 await expect(row('modal')).toBeFocused()
 await page.keyboard.press('ArrowDown')
 await expect(target).toBeFocused()
 expect(await dependencies(page)).toEqual(before)
 await flush()
})

test('AC-009/010 作业、弹窗与侧栏不触发画布解组，Ctrl/Cmd+Shift+Z 不误撤销',async({page})=>{
 const {op,flush}=await openExample(page)
 const before=await dependencies(page)
 await op('fit').click()
 const group=page.locator('[data-box="first"]')
 await group.locator('[data-group="first"] b').click()
 await expect(group).toHaveClass(/fl-mark/)
 await page.locator('#veside [data-ve="pick:block"]').press('Delete')
 await expect(group).toHaveClass(/fl-mark/)
 await page.keyboard.press('Control+k')
 await page.locator('#vlist [data-ve="goto:modal"]').press('Delete')
 await page.keyboard.press('Escape')
 await expect(group).toHaveClass(/fl-mark/)
 await page.locator('.ve-foot [data-ve=jobs]').click()
 const pause=page.locator('#jlayer [data-ve=pause]')
 await pause.press('Backspace')
 await expect(group).toHaveClass(/fl-mark/)
 await pause.press('Escape')
 await expect(pause).toHaveCount(0)
 expect(await dependencies(page)).toEqual(before)
 // 点击画布工具，重绘移走焦点后仍应接收工具键。
 await op('fit').click()
 await expect(group).toHaveClass(/fl-mark/)
 await page.keyboard.press('Delete')
 await expect(group).toHaveCount(0)
 for(const key of ['Control','Meta']){
  await page.keyboard.press(key+'+Shift+z')
  await expect(group).toHaveCount(0)
 }
 await page.keyboard.press('Control+z')
 await expect(group).toBeVisible()
 expect(await dependencies(page)).toEqual(before)
 await flush()
})

test('AC-012 列菜单先消费 Escape 并归还焦点，下一次才关闭作业层',async({page})=>{
 const {op,flush}=await openExample(page)
 await op('table').click()
 await page.locator('.ve-foot [data-ve=jobs]').click()
 const pause=page.locator('#jlayer [data-ve=pause]')
 await expect(pause).toBeVisible()
 await op('columns').click()
 const checkbox=page.locator('.fl-cols-menu input[value=mass]')
 await checkbox.check()
 await checkbox.press('Escape')
 await expect(page.locator('.fl-cols-menu')).toHaveCount(0)
 await expect(op('columns')).toBeFocused()
 await expect(pause).toBeVisible()
 await page.keyboard.press('Escape')
 await expect(pause).toHaveCount(0)
 await expect(page.locator('[data-row=block] .fl-cell-mass')).toContainText('28.4 kg')
 await flush()
})
