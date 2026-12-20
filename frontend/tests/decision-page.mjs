// 仅运行浏览器组件，所有动作只记入内存。无服务、工程工作区或求解器。
// node frontend/tests/decision-page.mjs
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { build } from "vite";
import { chromium } from "@playwright/test";

const root = fileURLToPath(new URL("../",import.meta.url));
const entry = join(root,"decision-test.tsx").replaceAll("\\","/");
const result = await build({
  configFile:false, root, publicDir:false, logLevel:"error", cacheDir:join(tmpdir(),"decision-vite"),
  define:{ "process.env.NODE_ENV": JSON.stringify("production") },
  build:{ write:false, lib:{ entry, formats:["iife"], name:"DecisionTest" } },
  plugins:[{
    name:"decision-test",
    resolveId(id) { if (id.replaceAll("\\","/") === entry) return entry; },
    load(id) {
      if (id !== entry) return;
      return `
        import {createRoot} from "react-dom/client";
        import "./src/style.css";
        import "./src/workbench.css";
        import DecisionPage from "./src/DecisionPage";
        const root = createRoot(document.getElementById("view"));
        window.actions=[];
        const act = async (action, args) => { window.actions.push([action,args]); };
        const open = page => window.actions.push(["open",page]);
        window.renderDecision = props => root.render(
          <DecisionPage act={act} open={open} eight={null} four={null} page="decision"
            busy={false} error="" {...props}/>
        );`;
    },
  }],
});
const output = (Array.isArray(result) ? result[0] : result).output;
const browser = await chromium.launch({headless:true});
try {
  const page = await browser.newPage({offline:true,viewport:{width:916,height:665}});
  const errors = [];
  page.on("pageerror",e=>errors.push(e.message));
  page.setDefaultTimeout(2500);
  await page.setContent('<!doctype html><html lang="zh-CN"><body><div class="ve-app"><div class="ve-page" id="view"></div></div></body></html>');
  await page.addStyleTag({content:output.find(f=>f.fileName.endsWith(".css")).source});
  await page.addScriptTag({content:output.find(f=>f.type==="chunk").code});
  const source = (run_id,hz) => ({run_id,hz,review_sha256:"a".repeat(64),inp_sha256:"b".repeat(64),simulated:true});
  const sources = {proposal_id:"P-test",release_id:"R05-test",base_id:"R04",base_mass_kg:1.36,mass_kg:1.418,
    material_revision:"演练材料",step_sha256:"c".repeat(64),native_sha256:"d".repeat(64),
    eight:source("EIGHT-A",512.4),four:source("FOUR-B",486.2)};
  const decision = {limit_hz:500,four_required:false,stage:"open",simulated:true,worst:null,
    blockers:["八孔固定一阶频率待采信"],can_approve:false,can_merge:false,
    mass:{part_kg:1.418,part_limit_kg:1.5,part_margin_kg:.082,others_kg:21.54,total_kg:22.958,
      total_limit_kg:23.1,total_margin_kg:.142,passed:true},
    metrics:{eight:{required:true,status:"candidate",value_hz:null,margin_hz:null,run_id:"EIGHT-A"},
      four:{required:false,status:"candidate",value_hz:null,margin_hz:null,run_id:"FOUR-B"}}};
  const data = {id:"P-test",version:1,head:"R04",sources,decision,events:[]};
  const render = async (other={}) => {
    await page.evaluate(props=>window.renderDecision(props),{data,...other});
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
  };
  const shot = async name => {
    if (process.env.VE_DECISION_OUTPUT) await page.screenshot({path:join(process.env.VE_DECISION_OUTPUT,name+".png")});
  };
  const btn = (name,root=page) => root.getByRole("button",{name,exact:true});
  const dialog = page.getByRole("dialog");
  const click = name => btn(name).first().click();
  const cancel = () => btn("取消",dialog).click();
  const actions = () => page.evaluate(()=>window.actions);
  const last = async () => (await actions()).at(-1);
  await render();
  await shot("overview");
  assert.match(await page.locator(".vd-page").innerText(),/隔离演练/);
  assert.doesNotMatch(await page.locator("table").innerText(),/512\.4/);
  await click("评审与合入");
  assert.ok(await btn("批准提案",dialog).isDisabled());
  await click("退回提案");
  assert.ok(await btn("确认退回提案",dialog).isDisabled());
  await dialog.locator("textarea").fill("需补证据");
  await btn("确认退回提案",dialog).click();
  assert.deepEqual(await last(),["return_review",{reason:"需补证据"}]);
  await cancel();
  await click("演练采信一阶频率");
  await shot("accept");
  await cancel();
  assert.equal((await actions()).length,1);
  await click("演练采信一阶频率");
  await click("确认采信一阶频率");
  assert.deepEqual(await last(),["accept",{condition:"eight",run_id:"EIGHT-A",reason:""}]);
  data.version++;
  await render();
  assert.equal(await dialog.count(),0);
  await btn("四孔固定",page.locator(".vd-switch")).click();
  await click("退回指标");
  await dialog.locator("textarea").fill("  ");
  assert.ok(await btn("确认退回指标",dialog).isDisabled());
  await dialog.locator("textarea").fill(" 核对边界 ");
  await click("确认退回指标");
  assert.deepEqual(await last(),["return_metric",{condition:"four",run_id:"FOUR-B",reason:"核对边界"}]);
  await cancel();
  await click("修改判据");
  assert.ok(await btn("确认修改判据",dialog).isDisabled());
  await dialog.getByRole("spinbutton").fill("520");
  await dialog.getByRole("checkbox").check();
  assert.match(await dialog.innerText(),/−7.6 Hz/);
  await shot("policy");
  await click("确认修改判据");
  assert.deepEqual(await last(),["policy",{limit_hz:520,four_required:true}]);
  data.version++;
  const prior=structuredClone({decision,sources});
  prior.decision.metrics.four.status="returned";
  data.events=[{seq:1,time:"2026-12-19T12:20:00Z",action:"return_metric",
    args:{condition:"four",run_id:"FOUR-B",reason:"核对边界"},...prior}];
  sources.four=source("FOUR-C",490);
  decision.metrics.four.run_id="FOUR-C";
  Object.assign(decision.metrics.eight,{status:"passed",value_hz:512.4,margin_hz:12.4});
  Object.assign(decision,{worst:"eight",blockers:[],can_approve:true});
  await render();
  await click("变更历史");
  await shot("history");
  await click("四孔固定 · FOUR-B");
  assert.match(await dialog.innerText(),/486.2 Hz/);
  assert.doesNotMatch(await dialog.innerText(),/FOUR-C/);
  await shot("evidence");
  await page.keyboard.press("Escape");
  await click("质量预算");
  await shot("budget");
  assert.match(await page.locator("table").innerText(),/22.958 kg/);
  await click("查看来源");
  assert.match(await dialog.innerText(),/演练材料/);
  await page.keyboard.press("Escape");
  await click("评审与合入");
  await shot("review");
  await click("批准提案");
  assert.equal((await actions()).length,4);
  await render({readOnly:true});
  assert.equal(await dialog.count(),0);
  assert.match(await page.locator(".vd-page").innerText(),/离线查阅/);
  assert.equal(await btn("修改判据").count(),0);
  await btn("四孔固定",page.locator(".vd-switch")).click();
  assert.equal(await btn("演练采信一阶频率").count(),0);
  assert.equal(await btn("退回指标").count(),0);
  await click("查看评审");
  assert.equal(await btn("退回提案",dialog).count(),0);
  assert.equal(await btn("批准提案",dialog).count(),0);
  assert.doesNotMatch(await dialog.innerText(),/已合入/);
  await page.keyboard.press("Escape");
  await click("变更历史");
  await click("四孔固定 · FOUR-B");
  assert.match(await dialog.innerText(),/486.2 Hz/);
  await page.keyboard.press("Escape");
  await click("质量预算");
  await click("查看来源");
  assert.match(await dialog.innerText(),/演练材料/);
  await page.keyboard.press("Escape");
  assert.equal((await actions()).length,4);
  await render();
  await click("评审与合入");
  await click("批准提案");
  await click("确认批准提案");
  assert.deepEqual(await last(),["approve",{reason:""}]);
  data.version++;
  Object.assign(decision,{stage:"approved",can_approve:false,can_merge:true});
  await render({readOnly:true});
  await shot("offline");
  await click("查看评审");
  assert.equal(await btn("合入主线",dialog).count(),0);
  await page.keyboard.press("Escape");
  await render();
  await click("评审与合入");await click("合入主线");await cancel();
  assert.equal((await actions()).length,5);
  await click("评审与合入");await click("合入主线");await click("确认合入主线");
  assert.deepEqual(await last(),["merge",{reason:""}]);
  data.version++;data.head=sources.release_id;
  Object.assign(decision,{stage:"merged",can_merge:false});
  await render();await click("验证总览");
  assert.equal(await btn("修改判据").count(),0);
  assert.equal(await btn("演练采信一阶频率").count(),0);
  await page.setViewportSize({width:660,height:680});await shot("small");
  // 用独立的三角形测试阶次切换与来源校验，不读取工程模型。
  const eight = {
    revision:"R05",run:sources.eight.run_id,simulated:true,
    hashes:{"review.json":sources.eight.review_sha256,"R05.inp":sources.eight.inp_sha256,"R05.step":sources.step_sha256},
    points:[[1,0,0,0],[2,1,0,0],[3,0,1,0]],triangles:[[0,1,2]],supports:{},
    fields:Array.from({length:6},(_,i)=>({mode:i+1,dat_hz:String(sources.eight.hz+i),vectors:[[1,0,0],[0,1,0],[0,0,1]]})),
  };
  await render({eight,readOnly:true});
  await click("EIGHT-A");
  await btn("第6阶",dialog).click();
  assert.equal(await btn("第6阶",dialog).getAttribute("aria-pressed"),"true");
  await page.keyboard.press("Escape");
  eight.hashes["R05.inp"]="e".repeat(64);
  await render({eight,readOnly:true});
  await click("EIGHT-A");
  assert.equal(await btn("第6阶",dialog).count(),0);
  assert.match(await dialog.innerText(),/未附与该运行及其输入匹配的六阶场/);
  assert.equal((await actions()).length,6);
  assert.deepEqual(errors,[]);
  console.log("DecisionPage UI passed. All six commands were intercepted in memory.");
} finally {
  await browser.close();
}
