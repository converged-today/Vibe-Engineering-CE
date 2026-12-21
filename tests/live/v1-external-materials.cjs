'use strict'
// AC-033，S01 的分段材料扩展。使用标准 INP，经用户界面冻结和派发，再从原生文件独立取值。
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const {api,scenario,work,read,save,sha}=require('./v1-geometry.cjs')
const label='external-materials'
const cases=[
  {key:'c3d8',suffix:'',types:['C3D8'],points:44,count:10,supports:4},
  {key:'mixed',suffix:'-mixed',types:['C3D10','C3D4','C3D8'],points:277,count:130,supports:17},
  {key:'c3d10',suffix:'-c3d10',types:['C3D10'],points:189,count:60,supports:9}
]
const file=c=>join(__dirname,'../../examples/personal-v1/external-dual'+c.suffix+'.inp')
const close=(x,y,tol)=>assert.ok(Math.abs(x-y)<=tol,x+' ≠ '+y+' ± '+tol)
const mean=xs=>xs.reduce((x,y)=>x+y,0)/xs.length
const get=async path=>{
  const response=await fetch(api+path)
  assert.ok(response.ok)
  return response.json()
}

// 这三份算例均用连续编号，每段跨五个 10 mm 网格。直接比对原件顺序、连接、单元族和分区。
function measure(c,job) {
  const root=join(work,'model-jobs',job.job_id),original=readFileSync(file(c))
  const source=readFileSync(join(root,'source.inp'),'ascii')
  assert.equal(sha(source),job.input_sha256)
  assert.ok(source.startsWith('** VE EXTERNAL 2 '+sha(original)+' mm\n'))
  const geometry=original.toString('ascii').replaceAll('\r','').split('*NODE\n')[1].split('*NSET')[0]
  const assign=prefix=>geometry.replaceAll('ELSET=LEFT','ELSET='+prefix+'1').replaceAll('ELSET=RIGHT','ELSET='+prefix+'2')
  assert.equal(source.split('*NODE\n')[1].split('*MATERIAL')[0],assign('BODY'))
  const output=name=>{
    const bytes=readFileSync(join(root,'run',name))
    assert.equal(sha(bytes),name==='mod.inp'?job.normalized_sha256:job.outputs_sha256[name])
    return bytes.toString('ascii')
  }
  const inp=output('mod.inp'),frd=output('mod.frd'),dat=output('mod.dat')
  assert.match(output('ccx.log'),/Job finished/)
  const started=read(join('model-jobs',job.job_id,'run','started.json'))
  for (const k of ['job_id','ticket_id','request_id','model_id','input_sha256','normalized_sha256','run_id','pid'])
    assert.equal(started[k],job[k])
  assert.equal(inp.split('*NODE,NSET=ALL\n')[1].split('*MATERIAL')[0],assign('EM'))
  const rows=header=>inp.split(header+'\n')[1].split('*')[0].trim().split('\n').map(s=>s.split(',').map(Number))
  const points=rows('*NODE,NSET=ALL')
  const left=points.filter(([,x])=>x===0).map(([id])=>id)
  assert.equal(left.length,c.supports)
  assert.deepEqual(rows('*BOUNDARY'),left.flatMap(n=>[1,2,3].map(d=>[n,d,d])))
  const values=header=>inp.split(header+'\n').slice(1).map(s=>s.split('\n')[0].split(',').map(Number))
  assert.deepEqual(values('*ELASTIC'),[[200000,0],[100000,0]])
  for (const i of [1,2]) assert.ok(inp.includes('*SOLID SECTION,ELSET=EM'+i+',MATERIAL=M'+i+'\n'))
  if (job.modes) {
    assert.deepEqual(values('*DENSITY'),[[8e-9],[2.7e-9]])
    assert.ok(!inp.includes('*CLOAD'))
    const table=dat.split('(CYCLES/TIME')[1].split('P A R T I C I P A T I O N')[0]
    const hz=table.split(/\r?\n/).slice(1).filter(s=>s.trim()).map(s=>+s.trim().split(/\s+/)[3])
    assert.equal(hz.length,3)
    assert.ok(hz.every(v=>v>0))
    assert.deepEqual(hz,job.frequencies_hz)
    const frames=frd.split(/\r?\n/).filter(s=>s.trimStart().startsWith('100CL'))
    assert.equal(frames.length,3)
    frames.forEach((s,i)=>close(+s.slice(12,24),hz[i],hz[i]*6e-6))
    return {frequencies_hz:hz}
  }
  assert.deepEqual(values('*DENSITY'),[])
  const loads=rows('*CLOAD')
  const raw=frd.split(/ -4\s+DISP/)[1].split(/\r?\n/).filter(s=>s.startsWith(' -1'))
  const ux=new Map(raw.map(s=>[+s.slice(3,13),+s.slice(13,25)]))
  assert.equal(ux.size,c.points)
  const forces=dat.split('forces (fx,fy,fz)')[1].trim().split(/\r?\n/).slice(1).filter(s=>s.trim())
    .map(s=>s.trim().split(/\s+/).map(Number))
  assert.equal(forces.length,c.points)
  const bars={}
  let nodesLoaded=0
  for (const type of c.types) {
    const center=c.key==='mixed'?{C3D4:0,C3D8:20,C3D10:-20}[type]:0
    const bar=points.filter(([,,y])=>Math.abs(y-center)<=5)
    const end=x=>bar.filter(([,u])=>u===x).map(([n])=>n)
    // 每杆独立核对 100 mm² 端面。三角形共享对角线，二阶面只有中点承受等效力。
    let energy_j=0
    for (const [id,x,y,z] of bar) {
      if (x!==100) continue
      const fy=y-center
      const fraction=type==='C3D8'?1/4:type==='C3D4'?(fy===z?1/3:1/6):
        (fy&&z?0:fy||z?1/6:1/3)
      const row=loads.find(([n])=>n===id)
      if (!fraction) {assert.equal(row,undefined);continue}
      assert.equal(row[1],1)
      close(row[2],10000*fraction,1e-8)
      nodesLoaded++
      energy_j+=.5*row[2]*ux.get(id)/1000
    }
    const interface_mm=mean(end(50).map(n=>ux.get(n))),tip_mm=mean(end(100).map(n=>ux.get(n)))
    const stress_mpa=[200000*interface_mm/50,100000*(tip_mm-interface_mm)/50]
    // u = P L / E A 分段累加。使用 S01 的位移、应力 0.5%，能量 1%，反力 0.1%。
    for (const [id,x] of bar) {
      const u=Math.min(x,50)*.0005+Math.max(x-50,0)*.001
      close(ux.get(id),u,.005*u)
    }
    stress_mpa.forEach(s=>close(s,100,.5))
    close(energy_j,.375,.00375)
    const support=end(0),reaction_n=[0,0,0]
    for (const [id,...v] of forces) if (support.includes(id)) v.forEach((f,i)=>{reaction_n[i]+=f})
    reaction_n.forEach((f,i)=>close(f,i?0:-10000,10))
    bars[type]={interface_mm,tip_mm,stress_mpa,energy_j,reaction_n}
  }
  assert.equal(loads.length,nodesLoaded)
  close(job.max_displacement,.075,.075*.005)
  job.reaction_force.forEach((f,i)=>close(f,Object.values(bars).reduce((sum,b)=>sum+b.reaction_n[i],0),1e-7))
  return {bars}
}

scenario(label,async({page,act,shot,flush,submits,restart,backup})=>{
  const dialog=page.locator('#vedlg')
  const button=k=>dialog.locator('[data-ce="'+k+'"]')
  const field=k=>dialog.locator('[name="'+k+'"]')
  const fill=(name,value)=>field(name).fill(String(value))
  const state=()=>page.evaluate(()=>JSON.parse(JSON.stringify({mesh:VE.s.externalMesh,binding:VE.s.externalBinding})))
  const frozen=[],rejected={}
  page.on('request',r=>{
    if (r.method()==='POST' && r.url()===api+'models') frozen.push(sha(r.postDataJSON().content))
  })
  async function open() {
    await act('plus')
    await act('import')
    await page.click('[data-external-import]')
    await button('register').waitFor()
  }
  async function post(path,action) {
    const pending=page.waitForResponse(r=>r.url()===api+path && r.request().method()==='POST')
    await action()
    const response=await pending,body=await response.json()
    assert.ok(response.ok(),body.detail)
    return body
  }
  if (restart) {
    const {runs,saved}=read(label+'.json')
    assert.deepEqual(await state(),saved)
    assert.equal((await get('model-jobs')).jobs.length,runs.length)
    for (const {key,job,measured} of runs) {
      assert.deepEqual(await get('model-jobs/'+job.job_id),job)
      assert.deepEqual(measure(cases.find(c=>c.key===key),job),measured)
    }
    await open()
    const prior=dialog.locator('[data-binding]'),last=runs.at(-1).job
    await prior.filter({hasText:last.job_id}).waitFor()
    const text=await prior.textContent()
    for (const v of [last.model_id,'LEFT','RIGHT','8000','2700','Hz']) assert.ok(text.includes(v),v)
    for (const {job} of runs.slice(0,-1)) assert.ok(!text.includes(job.job_id))
    assert.equal(await dialog.locator('[name=review]:checked,#ccx-confirm').count(),0)
    await prior.locator('button').scrollIntoViewIfNeeded()
    await shot('restart')
    await prior.locator('button').click()
    await dialog.locator('[data-mode="3"]').waitFor()
    assert.ok((await dialog.textContent()).includes(last.run_id))
    assert.deepEqual(await state(),saved)
    assert.deepEqual(frozen,[])
    assert.deepEqual(submits,[])
    save(label+'-restart.json',{saved,frozen,submits})
    console.log('PASS',label,'重启复核 6 份原生结果，仅显示当前绑定，零重冻、零重派')
    return
  }
  const runs=[],layout=[]
  async function run(c,mesh,modal) {
    const analysis=modal?'frequency':'static',tag=c.key+'-'+analysis,prior=runs.length
    const force=c.types.length*10000
    const before=await state()
    const reject=async(reason,pattern)=>{
      await button('check-binding').click()
      const message=await dialog.locator('[role=alert]').textContent()
      assert.match(message,pattern)
      assert.ok(await button('freeze').isDisabled())
      assert.equal(frozen.length,prior)
      assert.equal(submits.length,prior)
      assert.deepEqual(await state(),before)
      rejected[reason]=message
      await shot('reject-'+reason)
    }
    await open()
    await button('bind').click()
    await field('analysis').selectOption(analysis)
    assert.equal(await field('elset').inputValue(),'')
    await field('fixed').selectOption('NSET:FIXED')
    await field('elset').selectOption('LEFT')
    await fill('young_mpa',200000)
    await fill('poisson',0)
    if (modal) {
      await fill('density_kg_m3',8000)
      await fill('modes',3)
    } else {
      await field('load').selectOption('SURFACE:TIP')
      await fill('fx',force)
      await fill('fy',0)
      await fill('fz',0)
    }
    if (!prior) await reject('missing',/覆盖|遗漏/)
    await button('add-material').click()
    assert.equal(await field('elset_2').inputValue(),'')
    await fill('young_mpa_2',100000)
    await fill('poisson_2',0)
    if (!prior) {
      await field('elset_2').selectOption('LEFT')
      await reject('overlap',/重叠/)
    }
    await field('elset_2').selectOption('RIGHT')
    if (modal) {
      if (c.key==='c3d8') {
        await reject('density',/密度/)
        await fill('density_kg_m3_2',-1)
        await reject('negative',/密度/)
      }
      await fill('density_kg_m3_2',2700)
    }
    if (tag==='mixed-static') {
      const values=()=>dialog.locator('form').evaluate(form=>Object.fromEntries(new FormData(form)))
      const draft=await values()
      for (const width of [720,1440]) {
        await page.setViewportSize({width,height:900})
        await dialog.locator('.ve-dbody').evaluate(el=>{el.scrollTop=0})
        const sizes=await dialog.evaluate(el=>[el,el.querySelector('.ve-dbody'),el.querySelector('form')]
          .map(item=>({client:item.clientWidth,scroll:item.scrollWidth})))
        assert.ok(sizes.every(s=>s.client>0 && s.scroll<=s.client+1),JSON.stringify(sizes))
        layout.push({width,sizes})
        await shot(tag+'-'+width)
        assert.deepEqual(await values(),draft)
        assert.deepEqual(await state(),before)
        assert.equal(frozen.length,prior)
        assert.equal(submits.length,prior)
        assert.ok(await button('freeze').isDisabled())
      }
    }
    async function check() {
      await button('check-binding').click()
      await field('review').waitFor()
      assert.ok(!await field('review').isChecked())
      assert.ok(await button('freeze').isDisabled())
      await field('review').check()
    }
    await check()
    if (!prior) {
      await fill('young_mpa_2',99999)
      assert.ok(!await field('review').isChecked())
      assert.ok(await button('freeze').isDisabled())
      await check()
      await button('remove-material').click()
      assert.equal(await field('elset_2').count(),0)
      assert.ok(!await field('review').isChecked())
      assert.ok(await button('freeze').isDisabled())
      await button('add-material').click()
      assert.equal(await field('young_mpa_2').inputValue(),'')
      await field('elset_2').selectOption('RIGHT')
      await fill('young_mpa_2',100000)
      await fill('poisson_2',0)
      await check()
    }
    await shot(tag+'-check')
    assert.equal(frozen.length,prior)
    const model=await post('models',()=>button('freeze').click())
    await button('run').waitFor()
    await flush()
    const materials=[{elset:'LEFT',young_mpa:200000,poisson:0},{elset:'RIGHT',young_mpa:100000,poisson:0}]
    if (modal) {
      materials[0].density_kg_m3=8000
      materials[1].density_kg_m3=2700
    }
    const binding={schema:2,source_sha256:mesh.source.blob_sha256,unit:'mm',analysis,materials,fixed:'NSET:FIXED',
      model,...modal?{modes:3}:{load:'SURFACE:TIP',force_n:[force,0,0]}}
    assert.deepEqual(await state(),{mesh,binding})
    assert.equal(model.input_sha256,frozen[prior])
    assert.equal(model.nodes,c.points)
    assert.equal(model.elements,c.count)
    assert.deepEqual(model.element_types,c.types)
    assert.equal(model.constrained_dofs,c.supports*3)
    await shot(tag+'-frozen')
    await button('run').click()
    await page.locator('#ccx-confirm').waitFor()
    const summary=await dialog.locator('[data-modal-source]').textContent()
    for (const v of ['LEFT','RIGHT','200000','100000',...modal?['8000','2700']:[]]) assert.ok(summary.includes(v),v)
    assert.equal(submits.length,prior)
    const ticket=await post('models/'+model.model_id+'/jobs',()=>page.click('#ccx-confirm'))
    const row=page.locator('[data-real-job="'+ticket.job_id+'"]')
    await row.and(page.locator(':is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])')).waitFor({timeout:85000})
    const job=await get('model-jobs/'+ticket.job_id)
    assert.equal(job.status,'completed',job.message)
    for (const [k,v] of Object.entries(model)) assert.deepEqual(job[k],v)
    for (const k of ['request_id','ticket_id','job_id']) assert.equal(job[k],ticket[k])
    assert.ok(job.run_id)
    const measured=measure(c,job)
    await act('ccxResult:'+job.job_id)
    const monitor=dialog.locator('#ticket-monitor')
    await monitor.locator(modal?'[data-mode="3"]':'[data-reaction]').waitFor()
    const text=await monitor.textContent()
    for (const k of ['model_id','job_id','ticket_id','run_id','request_id','input_sha256','normalized_sha256'])
      assert.ok(text.includes(job[k]),k)
    if (modal) {
      for (const f of job.frequencies_hz) assert.ok(text.includes(f.toFixed(3)+' Hz'))
    } else {
      assert.ok(text.includes(job.max_displacement.toPrecision(7)))
      assert.ok(text.includes(job.reaction_force.map(f=>f.toPrecision(5)).join(' / ')))
    }
    await shot(tag+'-result')
    await page.keyboard.press('Escape')
    if (await page.evaluate(()=>VE.jobsShown)) await act('jobs')
    runs.push({key:c.key,mesh,binding,job,measured})
    if (tag==='mixed-static') {
      await act('tab:flow:')
      await act('storage')
      await act('backup')
      const zip=page.waitForEvent('download')
      await page.click('#save-portable')
      await (await zip).saveAs(join(work,label+'-mixed-static.zip'))
      await flush()
    }
    console.log('PASS',tag,job.run_id,JSON.stringify(measured))
  }
  const invalid={
    c3d8:['1,1,2,3,4,5,6,7,8','1,2,1,3,4,5,6,7,8',/单元 1 .*反向/],
    mixed:['57,S1','57,S6',/单元 57 .*C3D4.*S1 至 S4/],
    c3d10:['45,0,0,-5','45,0,0.02,-5',/中间节点 45 .*中点/]
  }
  for (const c of cases) {
    const before=await state()
    await open()
    // 仅改变本次上传缓冲区。异常选件不得覆盖上一次的原件和冻结记录。
    const [from,to,diagnosis]=invalid[c.key]
    const buffer=Buffer.from(readFileSync(file(c),'ascii').replace(from,to))
    const choose=dialog.getByLabel('选择 INP 网格')
    await choose.setInputFiles({name:c.key+'-bad.inp',mimeType:'text/plain',buffer})
    const alert=dialog.locator('article [role=alert]').filter({hasText:diagnosis})
    await alert.waitFor()
    assert.ok(await button('register').isDisabled())
    assert.deepEqual(await state(),before)
    rejected[c.key]=await alert.innerText()
    await shot('reject-'+c.key)
    await choose.setInputFiles(file(c))
    await field('unit').selectOption('mm')
    await button('quality').click()
    await shot(c.key+'-quality')
    await button('register').click()
    await dialog.waitFor({state:'hidden'})
    await flush()
    const {mesh,binding}=await state()
    assert.ok(!binding)
    assert.equal(mesh.source.blob_sha256,sha(readFileSync(file(c))))
    assert.deepEqual(mesh.element_types,c.types)
    assert.equal(mesh.element_type,c.types.length===1?c.types[0]:'MIXED')
    assert.equal(mesh.mapped,false)
    assert.equal(mesh.bound,false)
    assert.equal(mesh.bad,0)
    const original=await fetch(api+'blobs/'+mesh.source.blob_sha256)
    assert.deepEqual(Buffer.from(await original.arrayBuffer()),readFileSync(file(c)))
    await run(c,mesh,false)
    await run(c,mesh,true)
  }
  for (const k of ['job_id','ticket_id','run_id','request_id','model_id','input_sha256','normalized_sha256'])
    assert.equal(new Set(runs.map(x=>x.job[k])).size,runs.length)
  assert.equal(frozen.length,runs.length)
  await backup()
  save(label+'.json',{runs,saved:await state(),frozen,submits,rejected,layout})
},cases.length*2).catch(e=>{console.error(e);process.exitCode=1})
