// 在 frontend 下执行 node tests/condition-page.mjs。只在内存中构建和渲染，不访问工作台服务。
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";
import { build, normalizePath } from "vite";

const root = normalizePath(fileURLToPath(new URL("../", import.meta.url)));
const id = root + "condition-test-entry.js";
const source = `
  import React from "react";
  import {createRoot} from "react-dom/client";
  import {flushSync} from "react-dom";
  import "./src/style.css";
  import "./src/workbench.css";
  import Page from "./src/ConditionPage.tsx";
  const root = createRoot(document.getElementById("app"));
  window.actions=[];
  window.render=(data)=>flushSync(()=>root.render(React.createElement(Page,{
    ...data,open(){},act(action,args){window.actions.push({action,args});}
  })));
`;
const bundle = await build({root, configFile:false, envDir:false, publicDir:false, cacheDir:join(tmpdir(),"ccx-vite"),
  logLevel:"error", plugins:[{name:"test-entry",resolveId:s=>s===id?id:null,load:s=>s===id?source:null}],
  build:{write:false,rolldownOptions:{input:id}}});
const ids = Array.from({length:8},(_,i)=>"H0"+(i+1));
const fixed = ids.filter((_,i)=>i%2===0);
const six = [1,2,3,4,5,6];

function sample(kind, phase) {
  const active = kind === "four" ? fixed : ids;
  const frequencies_hz = six.map(i=>100*i + active.length);
  const ready = phase !== "idle";
  const done = phase === "completed";
  const run_id = "UI-only-" + kind;
  const review = {sha256:kind,inp_sha256:kind+"-input",step_sha256:"S",mesh_sha256:"M",revision:"R05",
    nodes:24,elements:12,fixed_nodes:active.length*3,midpoints:active.length,min_sicn:.25,min_det_jac:2,
    material:{E_MPa:70000,nu:.33,rho_kg_m3:2700,rho_t_mm3:2.7e-9},units:"mm-N-MPa",loads:"无外载",
    constraints:active.join("、")+" 整孔壁固定",mesh_volume_delta_percent:.05};
  const state = {phase,review:ready?review:null,reviewer:phase==="confirmed"?"UI-only":null,
    result:done?{run_id,frequencies_hz,nodes:24,elements:12,revision:"R05"}:null};
  const points = ids.flatMap((_,i)=>[0,1,2].map(n=>{
    const a=i*Math.PI/4;
    return [i*3+n+1,45*Math.cos(a)+(n===1?6:0),45*Math.sin(a)+(n===2?6:0),6];
  }));
  const model = {points,triangles:ids.map((_,i)=>[i*3,i*3+1,i*3+2]),revision:"R05",run:done?run_id:null,
    hashes:{"R05.step":"S","mesh.json":"M","R05.inp":review.inp_sha256,"review.json":kind},
    mesh:{holes:Object.fromEntries(active.map((id,i)=>[id,{node_count:3,side_count:1,cad_faces:[i+1]}]))},
    supports:Object.fromEntries(active.map(id=>[id,[0,1,2].map(n=>ids.indexOf(id)*3+n)])),
    fields:done?six.map(mode=>({mode,covered_nodes:24,dat_hz:frequencies_hz[mode-1],vectors:points.map(()=>[0,0,mode/6])})):[]};
  return {state,model:ready?model:null,source:done?{run_id,review_sha256:kind,inp_sha256:review.inp_sha256,hz:frequencies_hz[0]}:null};
}
function fixture(phase="idle",page="four") {
  const a=sample("eight","completed"), b=sample("four",phase);
  return {page,busy:false,error:"",eight:a.model,four:b.model,
    data:{id:"TEST",version:1,head:"R04",events:[],eight:a.state,four:b.state,
      sources:{release_id:"TEST",step_sha256:"S",eight:a.source,four:b.source},decision:{stage:"open",four_required:false}},
    pairing:{nodes:24,run8:a.source.run_id,run4:b.source?.run_id,mac_matrix:six.map(()=>six.map(()=>0)),
      pairs:six.map(mode8=>({mode8,mode4:mode8===1?2:null,mac:mode8===1 ? .99 : null,delta_hz:mode8===1?96:null}))}};
}
const browser = await chromium.launch({headless:true});
try {
  const p=await browser.newPage({offline:true,viewport:{width:1076,height:720}});
  const errors=[];
  p.on("pageerror",e=>errors.push(e.message));
  p.setDefaultTimeout(2500);
  await p.setContent('<div id="app" class="ve-app"></div>');
  for (const item of bundle.output) {
    if (item.type==="chunk") await p.addScriptTag({content:item.code});
    else if (item.fileName.endsWith(".css")) await p.addStyleTag({content:item.source});
  }
  const show=async data=>{await p.evaluate(d=>window.render(d),data);await p.waitForTimeout(60);};
  const button=name=>p.getByRole("button",{name,exact:true}).first();
  const checkbox=id=>p.getByRole("checkbox",{name:"已复查 "+id});
  const prepare=button("四孔预检"), sign=button("签署复核");
  const shot=async name=>{if(process.env.VE_CONDITION_SHOTS)await p.screenshot({path:join(tmpdir(),name+".png")});};
  await show(fixture());
  assert.equal(await p.locator(".mv-hole").count(),4);
  assert.equal(await p.getByRole("checkbox").count(),4);
  await button("H03").click();
  assert.equal(await p.locator("input:checked").count(),0);
  for(const id of ["H07","H03","H01"]) await checkbox(id).check();
  assert(await prepare.isDisabled());
  assert.match(await p.locator(".mc-info").innerText(),/3\/4 · 待查 H05/);
  await shot("support");
  await checkbox("H05").check();
  await prepare.click();
  const broken=fixture();
  delete broken.eight.supports.H03;
  await show(broken);
  assert(await checkbox("H03").isDisabled());
  assert(await prepare.isDisabled());
  await show(fixture("prepared"));
  await shot("review");
  assert.equal(await p.getByRole("checkbox").count(),6);
  for (const c of await p.getByRole("checkbox").all()) await c.check();
  assert(await sign.isDisabled());
  await p.getByPlaceholder("输入复核人姓名").fill("UI-only");
  assert(await sign.isEnabled());
  const changed=fixture("prepared");changed.data.version++;
  await show(changed);
  assert(await sign.isDisabled());
  assert.equal(await p.locator("input:checked").count(),0);
  await show(fixture("confirmed"));
  await button("提交求解").click();
  assert(await p.getByRole("dialog").isVisible());
  await button("取消").click();
  assert(!await p.getByRole("dialog").isVisible());
  const merged=fixture("confirmed");merged.data.decision.stage="merged";
  await show(merged);
  assert(await button("提交求解").count()===0);
  for (const phase of ["idle","prepared","confirmed","failed","completed"]) {
    await show({...fixture(phase),readOnly:true});
    assert.equal(await p.getByRole("checkbox").count(),0);
    assert.equal(await p.getByRole("button",{name:/^(签署复核|提交求解|确认提交求解|返回复查|四孔预检)$/}).count(),0);
    if (phase==="completed") {
      await p.locator(".mc-freq button").nth(3).click();
      assert.equal(await p.getByLabel("第 4 阶归一化振型").count(),1);
    }
  }
  await show(fixture("running"));
  assert.equal(await p.locator(".mc-freq").count(),0);
  const failure=fixture("failed");failure.data.four.error="测试失败";
  failure.data.four.trace={log_tail:"UI-only-log"};
  await show(failure);
  assert(await p.getByText("UI-only-log").isVisible());
  await show(fixture("completed"));
  assert.equal(await p.locator(".mc-freq button").count(),6);
  await shot("field");
  const compare=fixture("completed","conditions");
  compare.readOnly=true;
  await show(compare);
  await shot("compare");
  assert.equal(await p.locator(".mc-freq button").count(),12);
  assert.equal(await p.locator("canvas").count(),2);
  const axes = () => p.locator(".mv-axes").evaluateAll(els=>els.map(e=>e.innerHTML));
  const before = await axes();
  const rect = await p.locator("canvas").first().boundingBox();
  await p.mouse.move(rect.x+80,rect.y+80);
  await p.mouse.down();
  await p.mouse.move(rect.x+140,rect.y+100,{steps:3});
  await p.mouse.up();
  const after = await axes();
  assert.notEqual(before[0],after[0]);
  assert.equal(after[0],after[1]);
  assert.equal(await p.getByText("未配对",{exact:true}).count(),5);
  await p.locator(".ccx-differences button[title]").click();
  assert.equal(await p.getByLabel("四孔阶次").inputValue(),"2");
  await p.getByLabel("八孔阶次").selectOption("4");
  assert.equal(await p.getByLabel("四孔阶次").inputValue(),"2");
  await button("同序第 6 阶").click();
  assert.equal(await p.getByLabel("第 6 阶归一化振型").count(),2);
  await button("输入与支承").click();
  assert(await p.getByRole("table",{name:"工况输入对照"}).isVisible());
  await p.locator(".ccx-table summary").click();
  assert(await p.getByRole("table",{name:"全节点 MAC 矩阵"}).isVisible());
  await button("返回振型").click();
  compare.pairing.run4="stale";
  await show(compare);
  assert.equal(await p.getByText("未配对",{exact:true}).count(),6);
  compare.four.fields.pop();
  await show(compare);
  assert.equal(await p.locator("canvas").count(),1);
  assert.match(await p.locator(".mc-side").last().innerText(),/604\.000/);
  compare.four.run=compare.eight.run;
  await show(compare);
  assert.equal(await p.locator("canvas").count(),1);
  for(const width of [840,620,430]){
    await p.setViewportSize({width,height:640});
    await show(fixture("completed","conditions"));
    await shot("compare-"+width);
    assert(await p.locator(".ccx-root").evaluate(el=>el.scrollWidth<=el.clientWidth));
  }
  assert.deepEqual(await p.evaluate(()=>window.actions),[{action:"prepare",args:{supports:fixed}}]);
  assert.deepEqual(errors,[]);
  console.log("PASS: four supports, review gates, cancellation, logs, six modes, same-order and MAC, missing/stale fields.");
} finally { await browser.close(); }
