'use strict'
// AC-029/031/037/046 · 通过真实工作台、独立网格与 CCX 验证开合状态和预紧力传递。
const assert=require('node:assert/strict')
const {join}=require('node:path')
const {readFileSync}=require('node:fs')
const {scenario,api,work,read,save,sample,sha}=require('./v1-geometry.cjs')

const close=(x,y,tol=.01)=>assert.ok(Number.isFinite(x)&&Math.abs(x-y)<=tol,x+' 与 '+y+' 不符')
const areaState=(p,open)=>{
  assert.equal(p.contact_points===0,open)
  assert.equal(p.contact_area_mm2===0,open)
  assert.equal(p.contact_force_n===0,open)
  close(Math.hypot(...p.force_n),p.contact_force_n)
}

function inspectGap(text,c,r,variant,vector) {
  const [p]=c.pairs
  assert.ok(p.curved&&p.master_facets!==p.slave_facets)
  assert.ok(p.max_gap_mm>=p.gap_mm&&p.gap_mm>0)
  assert.doesNotMatch(text,/\bADJUST\s*=|^\*EQUATION/im)
  const loads=[...text.matchAll(/^LOAD,(\d),\1,([^\n]+)/gm)]
  assert.equal(r.history.length,10)
  assert.equal(loads.length,r.history.length*3)
  assert.equal(text.match(/^\*STEP\b/gm).length,r.history.length)
  for (const [i,match] of loads.entries()) {
    assert.equal(+match[1],i%3+1)
    close(+match[2],vector[i%3]*(Math.floor(i/3)+1)/10,1e-10)
  }
  const frames=r.history.map((h,i)=>{
    close(h.time,(i+1)/10,1e-6)
    assert.ok(h.balance_error<=.001)
    const [pair]=h.pairs
    areaState(pair,!pair.closed)
    h.vector.forEach((v,j)=>close(v,h.time*vector[j],1e-8))
    return pair.closed
  })
  assert.ok(!frames[0])
  assert.equal(frames.at(-1),variant!=='open')
  if (variant==='open') assert.ok(!frames.some(Boolean))
  else {
    assert.ok(frames.slice(frames.indexOf(true)).every(Boolean))
    assert.ok(r.reaction_n.reduce((dot,f,i)=>dot+f*vector[i],0)<0)
  }
  assert.deepEqual(r.pairs,r.history.at(-1).pairs)
  return [frames.indexOf(true)+1,r.pairs[0].contact_force_n]
}

function inspectClamp(text,m,r,variant,load,preload) {
  const mixed=variant==='mixed'
  const locks=m.settings.connectors.filter(c=>c.preload)
  assert.equal(locks.length,mixed?2:1)
  assert.ok(locks.every(c=>c.enabled))
  assert.deepEqual(locks.map(c=>c.force),mixed?[800,600]:[preload])
  assert.deepEqual(m.active.map(c=>c.id),m.settings.connectors.map(c=>c.id))
  assert.equal(text.match(/^\*STEP\b/gm).length,2)
  assert.match(text,/^\*EQUATION$/m)
  assert.match(text,/^\*ELEMENT,TYPE=SPRING1,/m)
  const [before,after]=text.split('*END STEP')
  const listed=(block,card)=>block.split(card+'\n')[1].split('\n*')[0].trim().split('\n').map(l=>l.split(',').map(Number))
  const adjustments=listed(before,'*CLOAD'),fixed=listed(after,'*BOUNDARY,FIXED')
  const f=r.preload
  locks.forEach((c,i)=>{
    const lock=m.lock_nodes[c.id]
    assert.ok(lock>m.nodes)
    assert.deepEqual(adjustments[i],[lock,1,c.force])
    assert.deepEqual(fixed[i],[lock,1,1])
    close(f.connectors[i].axial_force_n,c.force,.1)
    assert.ok(Number.isFinite(f.connectors[i].adjustment_mm))
    close(r.connectors[i].adjustment_mm,f.connectors[i].adjustment_mm,1e-6)
  })
  const inputs=listed(after,'*CLOAD,OP=NEW')
  assert.ok(inputs.every(([n])=>n<=m.nodes))
  const applied=mixed?[10,-5,load]:[0,0,load]
  applied.forEach((force,i)=>{
    close(inputs.reduce((s,v)=>s+(v[1]===i+1?v[2]:0),0),force,1e-6)
    close(r.reaction_n[i],-force,.1)
  })
  const tension=h=>h.connectors.reduce((sum,t)=>sum+t.axial_force_n,0)
  const pressure=h=>h.pairs[0].contact_force_n
  close(pressure(f),tension(f),.02)
  close(tension(r)-pressure(r),load,.02)
  if (mixed) {
    const pin=r.connectors[2]
    assert.equal(pin.type,'pin')
    close(pin.axial_force_n,pin.axial_displacement_mm*10000,.001)
    assert.ok(Math.abs(pin.axial_force_n)>.01)
  }
  assert.equal(r.pairs[0].separated,variant==='separate')
  areaState(f.pairs[0],false)
  areaState(r.pairs[0],variant==='separate')
  return [tension(f),tension(r),pressure(r)]
}

// 只对指定的参考工况断言数值门限，其他步距仍允许导出超限记录。
function checkReference(table,gap,variant,sizes,graded,balanced) {
  const reference=balanced?(balanced==='fine'?'1.4,1.3,1.2':'2,1.8,1.6'):graded?(gap?'1.2,1,0.8':'1.6,1.5,1.4'):(gap?'1.21,1.01,0.87':'1.8,1.7,1.6')
  if (balanced) assert.equal(variant+'-'+sizes.join(','),'flanges-'+reference)
  if (variant!==(gap?'cylinder':'flanges')||sizes.join(',')!==reference) return
  const rows=Object.fromEntries(table.rows.map(row=>[row.key,row]))
  const bounds=gap?{local_pressure_mpa:10,max_pressure_mpa:10,contact_area_mm2:5,contact_force_n:3}:
    {peak:5,head_peak:5,probe:5,axial:1,contact:1,area:5}
  for (const [key,limit] of Object.entries(bounds)) {
    const {values,differences}=rows[key]
    assert.equal(values.length,3)
    assert.ok(values.every(x=>Number.isFinite(x)&&x>0))
    for (const i of [0,1]) {
      const pct=100*Math.abs(values[i]-values[i+1])/values[i+1]
      close(differences[i].percent,pct,1e-8)
      assert.ok(pct<=limit,key+' 变化 '+pct+'% 超过 '+limit+'%')
    }
  }
  if (gap) assert.deepEqual(rows.first_closed_step.values,[8,8,8])
  else {
    assert.ok(rows.balance.values.every(x=>x>=0&&x<=.1))
    const vectors=[0,1,2].map(i=>['x','y','z'].map(axis=>rows['probe_'+axis].values[i]))
    for (const [i,v] of vectors.entries()) {
      close(Math.hypot(...v),rows.probe.values[i],1e-10)
      if (!i) continue
      const pct=100*Math.hypot(...v.map((x,j)=>x-vectors[i-1][j]))/Math.hypot(...v)
      close(rows.vector_change.differences[i-1].percent,pct,1e-8)
      assert.ok(pct<=5,'定点位移向量变化 '+pct+'% 超过 5%')
    }
  }
  assert.equal(table.status,'stable')
}

module.exports=(kind,sizes,graded=false,balanced='')=>{
  const gap=kind==='gap'
  const variant=gap?process.env.VE_V1_GAP||'cylinder':process.env.VE_V1_CLAMP||'flanges'
  assert.ok((gap?['cylinder','open','sphere','freeform','bushing']:['flanges','separate','reduced','mixed']).includes(variant))
  const label=kind+'-'+(balanced?balanced+'-series':graded?'graded-series':sizes?'series':variant)
  const mixed=variant==='mixed'
  const file=mixed?'clamp-bridge':gap?'gap-'+(variant==='open'?'cylinder':variant):'clamp-flanges'
  const load=variant==='separate'?1500:200
  const preload=variant==='reduced'?500:1000
  const vector=variant==='bushing'?[.138,0,0]:mixed?[10,-5,load]:[0,0,gap?variant==='open'?-.02:-.05:load]
  const endpoint=api+kind+'/'
  const receipt=async()=>sha(await (await fetch(endpoint+'jobs')).text())
  const post=async (suffix,body,status)=>{
    const res=await fetch(endpoint+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
    const data=await res.json()
    assert.equal(res.status,status,data.detail)
    return data
  }
  return scenario(label,async({page,act,shot,mesh,backup,flush,submits,restart})=>{
    const output=async job=>{
      await act('ccxResult:'+job.job_id)
      const scope=page.locator('#ticket-monitor')
      await scope.locator('[data-mechanics-output]').waitFor()
      assert.ok((await scope.innerText()).includes(job.run_id))
      if (gap) {
        await scope.locator('summary').filter({hasText:'闭合历程'}).click()
        assert.equal(await scope.locator('[data-increment]').count(),job.results.history.length)
      } else {
        assert.equal(await scope.locator('[data-clamp-step]').count(),2)
        assert.equal(await scope.locator('[data-connector-output]').count(),mixed?6:2)
      }
      await shot(restart?'reopened':'results')
      await scope.locator('#ccx-log summary').click()
      await page.waitForFunction(()=>document.querySelector('#ccx-log pre')?.textContent.includes('Job finished'))
      await act('close')
    }
    if (sizes) page.setDefaultTimeout(90000)
    const compare=async records=>{
      const scoped=records.slice(-3)
      const job=scoped[2].job
      await act('jobs')
      await act('ccxResult:'+job.job_id)
      await page.click('[data-convergence]')
      const button=page.locator('[data-compare]')
      assert.ok(await button.isDisabled())
      if (!restart) {
        await page.click('[data-single]')
        await page.locator('[data-verdict=single]').waitFor({timeout:240000})
        assert.equal(await page.locator('[data-metric]').count(),gap?5:10)
        await shot('single')
      }
      await page.selectOption('[data-other-run="1"]',scoped[1].job.job_id)
      await page.selectOption('[data-other-run="2"]',scoped[1].job.job_id)
      assert.ok(await button.isDisabled())
      await page.selectOption('[data-other-run="2"]',scoped[0].job.job_id)
      const url=endpoint+'convergence'
      const waiting=page.waitForResponse(url,{timeout:250000})
      await button.click()
      const reply=await waiting,table=await reply.json()
      assert.ok(reply.ok(),table.detail)
      await page.locator('[data-verdict]').waitFor()
      assert.equal(await page.locator('[data-verdict]').getAttribute('data-verdict'),table.status)
      assert.equal(await page.locator('[data-metric]').count(),gap?5:11)
      assert.deepEqual(table.runs.map(r=>r.run_id),scoped.map(rec=>rec.job.run_id))
      for (const [i,{info,job}] of scoped.entries()) {
        const r=table.runs[i]
        assert.equal(r.mesh_id,info.mesh_id)
        assert.equal(r.mesh_size_mm,info.size_mm)
        assert.equal(r.input_sha256,job.input_sha256)
        assert.equal(table.rows.find(r=>r.key===(gap?'contact_area_mm2':'area')).values[i],job.results.pairs[0].contact_area_mm2)
        if (!gap) close(table.rows[0].values[i],job.results.max_displacement_mm,1e-9)
      }
      if (!restart) {
        const download=page.waitForEvent('download')
        await page.click('[data-export-convergence]')
        await (await download).saveAs(join(work,label+'-report.json'))
        await page.locator('[data-verdict]').evaluate(el=>el.scrollIntoView({block:'start'}))
        await shot('compare')
      }
      assert.deepEqual(table,read(label+'-report.json'))
      checkReference(table,gap,variant,sizes,graded,balanced)
      console.log('PASS',label,restart?'重启':'实算',table.status,table.rows.map(r=>[r.key,r.passed]))
      await act('close')
      await act('jobs')
    }
    if (restart) {
      const data=read(label+'.json')
      assert.equal(await receipt(),data.digest)
      if (sizes) return compare(data.records)
      await act('jobs')
      await output(data.job)
      console.log('PASS ·',label,'重启回读原票据与日志，零重发')
      return
    }
    async function run(index) {
      const version=()=>page.evaluate(()=>{
        const record=VE.s.nodes.find(n=>n.stepMesh).stepMesh
        return record.versions[record.selected]
      })
      const send=async(url,click)=>{
        const wait=page.waitForResponse(r=>r.url()===url&&r.request().method()==='POST')
        await click()
        const response=await wait,data=await response.json()
        assert.ok(response.ok(),data.detail)
        return data
      }
      const profile=balanced?'clamp-balanced':sizes?kind+(graded?'-graded':'-refined'):''
      const {info}=await mesh(index?null:sample(file),sizes?.[index]??(gap?1.5:3),1,profile)
      if (balanced) {
        assert.ok(info.elements<=30000 && info.size_mm===sizes[index])
        const quality=page.waitForResponse(r=>r.url().endsWith('/quality'))
        await page.click('[data-mesh-quality]')
        const report=await (await quality).json()
        assert.equal(report.mesh_id,info.mesh_id)
        const worst=report.cells.reduce((a,b)=>a.min_sicn<=b.min_sicn?a:b)
        const original=report.cells[info.worst_element-1]
        close(original.min_sicn,worst.min_sicn,1e-10)
        await page.click('[data-quality-worst]')
        await page.locator('[data-quality-trace="'+worst.id+'"]').waitFor()
        if (original.id!==worst.id) {
          await page.click('[data-quality-original]')
          await page.locator('[data-quality-trace="'+original.id+'"]').waitFor()
          if (index===2) await shot('quality-tie')
        }
        await page.click('[data-quality-back]')
      }
      await page.selectOption('[data-contact-kind]',kind)
      if (!gap) {
        await page.click('[data-inspect-contact]')
        await page.locator('[data-contact-error]').filter({hasText:'启用螺栓预紧'}).waitFor()
        const root=page.locator('[data-connectors]')
        const press=k=>root.locator('[data-s="'+k+'"]').first().click()
        const field=k=>root.locator('[data-f="'+k+'"]')
        const choose=async(key,...ids)=>{
          await press('pool:'+key)
          const pool=page.locator('.vm-connector-pool')
          for (const id of ids) await pool.locator('[data-s="select:'+id+'"]').click()
          await pool.locator('[aria-label="完成"]').click()
        }
        const applyConnector=async()=>{
          const data=await send(api+'connectors/validate',()=>press('apply'))
          await root.locator('.s-editor').waitFor({state:'detached'})
          await flush()
          return data.connectors.at(-1)
        }
        const bolts=mixed?[['27:30','7:13',800],['29:32','9:15',600]]:[['11:12','5:6',preload]]
        for (const [head,nut,force] of bolts) {
          await press('plus:connectors')
          await press('add:bolt')
          await field('behavior').selectOption('RBE3')
          for (const [key,id] of [['head',head],['nut',nut]]) {
            await field(key+'Mode').selectOption('edge')
            await choose(key+'Edge',id)
          }
          await root.locator('[data-unit=diameter]').selectOption('mm')
          await field('diameter').fill(mixed?'5':'6')
          await field('preload').check()
          await root.locator('[data-unit=force]').selectOption('kN')
          await field('force').fill(String(force/1000))
          await shot('preload')
          assert.equal((await applyConnector()).force,force)
        }
        if (mixed) {
          await press('plus:connectors')
          await press('add:pin')
          await field('behavior').selectOption('RBE2')
          await field('rotation').selectOption('free')
          await field('axial').selectOption('spring')
          await root.locator('[data-unit=stiffness]').selectOption('N/mm')
          await field('stiffness').fill('10000')
          await choose('faces','17:0','34:0')
          assert.equal((await applyConnector()).stiffness,1e7)
        }
        assert.equal(await page.locator('[data-contact-kind]').inputValue(),'clamp')
        assert.ok(!await page.locator('[data-inspect-joint]').count())
      }
      const c=await send(endpoint+'candidates',()=>page.click('[data-inspect-contact]'))
      assert.equal(c.mesh_id,info.mesh_id)
      assert.equal(c.pairs.length,1)
      await page.locator('[data-ce=contact0]').waitFor()
      await shot('candidates')
      await page.click('[data-ce=contact0]')
      const editor=page.locator('[data-contact-editor]')
      const field=k=>editor.locator('[name="'+k+'"]')
      const check=editor.locator('[data-check-contact]'),apply=editor.locator('[data-apply-contact]')
      assert.ok(await check.isDisabled()&&await field('pair0').isDisabled())
      for (const side of ['master','slave']) {
        await editor.locator('[data-side='+side+']').click()
        if (side==='master') assert.ok(await field('pair0').isDisabled())
      }
      await field('pair0').check()
      await editor.locator('[data-all]').click()
      const faces=variant==='bushing'?[1,8]:mixed?[5,20]:gap?variant==='freeform'?[6,12]:[5,9]:[2,8]
      for (const [i,k] of ['support_face','load_face'].entries()) {
        assert.equal(await field(k).inputValue(),'')
        await field(k).selectOption(String(faces[i]))
      }
      for (const [i,k] of ['x','y','z'].entries()) await field('vector_'+k).fill(String(vector[i]))
      await field('young_mpa').fill('210000')
      await field('poisson').fill('.3')
      await field('reviewed').check()
      const axis=vector[0]?'vector_x':'vector_z'
      const original=vector[0]||vector[2]
      await field(axis).fill(String(original/2))
      assert.ok(await apply.isDisabled()&&!await field('reviewed').isChecked())
      await field(axis).fill(String(original))
      await field('reviewed').check()
      const spec=await send(endpoint+'validate',()=>apply.click())
      await page.waitForFunction(()=>document.querySelector('[data-check-contact]')?.disabled===false)
      await flush()
      const v=await version()
      const saved=v[kind]
      assert.ok(!JSON.stringify(saved).includes('"confirmed"')&&!saved.connectors)
      assert.deepEqual(spec[gap?'vector':'force_n'],vector)
      if (!gap) assert.deepEqual(spec.connectors,v.connectors)
      const bad=structuredClone(spec)
      bad.pairs[0].confirmed=false
      await post('preflight',bad,422)
      await post('validate',gap?{...spec,load_face:spec.support_face}:{...spec,connectors:[]},422)
      await shot('applied')
      const model=await send(endpoint+'preflight',()=>check.click())
      assert.deepEqual(model.settings,spec)
      await page.locator('#ccx-confirm').waitFor()
      assert.equal(submits.length,index)
      await shot('freeze')
      await page.click('#ccx-confirm')
      await page.waitForFunction(index=>document.querySelectorAll('[data-real-job]:is([data-status=completed],[data-status=failed],[data-status=incomplete],[data-status=unknown])').length===index+1,index,{timeout:180000})
      const {jobs}=await (await fetch(endpoint+'jobs')).json()
      assert.equal(jobs.length,index+1)
      const job=jobs.find(j=>j.model_id===model.model_id)
      assert.equal(job.status,'completed',job.message)
      assert.deepEqual(job.model,model)
      const dir=join(work,kind+'-jobs',job.job_id,'run')
      const raw=readFileSync(join(dir,'mod.inp'))
      assert.equal(sha(raw),model.input_sha256)
      for (const [name,hash] of Object.entries(job.outputs_sha256)) assert.equal(sha(readFileSync(join(dir,name))),hash)
      const text=raw.toString('ascii').replaceAll('\r','')
      assert.equal(text.match(/^\*CONTACT PAIR/gm).length,1)
      assert.doesNotMatch(text,/^\*TIE/im)
      const r=job.results
      assert.ok(job.run_id && r.balance_error<=.001 && r.max_displacement_mm>0)
      const values=gap?inspectGap(text,c,r,variant,vector):inspectClamp(text,model,r,variant,load,preload)
      const path='models/'+model.model_id+'/jobs'
      assert.equal(submits.at(-1),endpoint+path)
      assert.deepEqual(await post(path,{request_id:job.request_id},200),job)
      await output(job)
      await act('jobs')
      console.log('PASS ·',label,info.size_mm,job.run_id,values,r.balance_error)
      return {info,candidate:c,model,job}
    }
    const records=[]
    for (let i=0;i<(sizes?.length??1);i++) {
      records.push(await run(i))
      save(label+'.json',{...(sizes?{records}:records[0]),digest:await receipt()})
    }
    if (sizes) await compare(records)
    await backup()
  },sizes?.length??1)
}
