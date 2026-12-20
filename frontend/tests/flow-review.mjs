// node frontend/tests/flow-review.mjs  离线挂载组件，动作只写入页面内存。
import assert from "node:assert/strict";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "vite";
import { chromium } from "@playwright/test";

const root = fileURLToPath(new URL("../", import.meta.url));
const entry = join(root,"flow-review-test.tsx").replaceAll("\\","/");
const result = await build({
  root, publicDir:false, configFile:false, logLevel:"error", cacheDir:join(tmpdir(),"flow-review-test"),
  define:{"process.env.NODE_ENV":JSON.stringify("production")},
  build:{write:false,lib:{entry,formats:["iife"],name:"FlowReviewTest"}},
  plugins:[{
    name:"flow-review-fixture",
    resolveId(id) { if(id.replaceAll("\\","/") === entry) return entry; },
    load(id) {
      if(id !== entry) return;
      return `
        import {createRoot} from "react-dom/client";
        import "./src/style.css";
        import "./src/workbench.css";
        import DecisionPage, {FlowReview} from "./src/DecisionPage";
        const root = createRoot(document.querySelector("#test"));
        window.log=[];
        const hooks = {
          act:async (...args)=>window.log.push(args),
          open:to=>window.log.push(["open",to]),
          onClose:()=>{window.log.push(["close"]);root.render(null);}
        };
        window.display=({flow,...props})=>{
          const Page = flow ? FlowReview : DecisionPage;
          root.render(<Page {...hooks} page="decision" busy={false} error="" eight={null} four={null} {...props}/>);
        };`;
    },
  }],
});
const output = (Array.isArray(result) ? result[0] : result).output;
const browser = await chromium.launch({headless:true});
try {
  const page = await browser.newPage({offline:true, viewport:{width:1440,height:880}});
  const errors = [];
  page.on("pageerror",e=>errors.push(e.message));
  page.setDefaultTimeout(3000);
  await page.setContent('<!doctype html><html lang="zh-CN"><body><div class="ve-app"><div class="ve-page" id="test"></div></div></body></html>');
  await page.addStyleTag({content:output.find(file=>file.fileName.endsWith(".css")).source});
  await page.addScriptTag({content:output.find(file=>file.type==="chunk").code});
  const id = "r-" + "0123456789abcdef".repeat(4);
  const decision = {
    stage:"open",simulated:true,limit_hz:500,four_required:true,worst:"eight",
    blockers:["四孔固定一阶频率缺少运行证据"],can_approve:false,can_merge:false,
    mass:{part_kg:1.418,part_limit_kg:1.5,part_margin_kg:.082,total_kg:22.958,
      total_limit_kg:23.1,total_margin_kg:.142,others_kg:21.54,passed:true},
    metrics:{eight:{required:true,status:"passed",value_hz:512.4,margin_hz:12.4,run_id:"test-eight"},
      four:{required:true,status:"missing",value_hz:null,margin_hz:null,run_id:null}},
  };
  const sources = {proposal_id:"P-test",base_id:"R04",release_id:id,mass_kg:1.418,base_mass_kg:1.36,
    material_revision:"测试材料",eight:{run_id:"test-eight",hz:512.4,simulated:true},four:null};
  const data = {id:sources.proposal_id,version:1,head:"R04",decision,sources,events:[]};
  const display = async (props={})=>{
    await page.evaluate(p=>window.display(p),{data,flow:true,...props});
    await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  };
  const log = () => page.evaluate(()=>window.log);
  const btn = name=>page.getByRole("button",{name,exact:true});
  const click = name=>btn(name).click();
  const dialog = page.getByRole("dialog");
  const shot = async name=>{
    if(process.env.VE_DECISION_OUTPUT) await page.screenshot({path:join(process.env.VE_DECISION_OUTPUT,name+".png")});
  };
  await display();
  const box = await page.getByRole("dialog",{name:"评审合并"}).boundingBox();
  assert.equal(box.width,476);
  assert.ok(Math.abs(box.x + box.width/2 - 720) < 1 && Math.abs(box.y + box.height/2 - 440) < 1);
  const text = await dialog.innerText();
  for(const word of ["四孔固定 · 必验","缺少运行证据","文档样例合计","21.54 kg","不修改已发布总成"]) {
    assert.ok(text.includes(word),word);
  }
  assert.ok(await btn("批准提案").isDisabled());
  await shot("flow-blocked");
  await click("去验证");
  assert.deepEqual(await log(),[["close"],["open","decision"]]);
  await display();
  await click("退回提案");
  assert.ok(await btn("确认退回提案").isDisabled());
  await dialog.locator("textarea").fill("缺四孔证据");
  await click("确认退回提案");
  assert.deepEqual((await log()).at(-1),["return_review",{reason:"缺四孔证据"}]);
  data.version++;
  decision.stage="returned";
  await display();
  await dialog.waitFor({state:"detached"});

  data.version++;
  decision.metrics.four.required=false;
  Object.assign(decision,{four_required:false,stage:"open",blockers:[],can_approve:true});
  await display();
  await shot("flow-ready");
  assert.equal(await btn("去验证").count(),0);
  assert.match(await dialog.innerText(),/必验条件已满足/);
  await click("批准提案");
  assert.equal((await log()).at(-1)[0],"close");
  await click("确认批准提案");
  assert.deepEqual((await log()).at(-1),["approve",{reason:""}]);
  data.version++;
  Object.assign(decision,{can_approve:false,can_merge:true,stage:"approved"});
  await display();
  await dialog.waitFor({state:"detached"});
  await display({readOnly:true});
  assert.equal(await btn("合入主线").count(),0);
  assert.equal(await btn("退回提案").count(),0);
  await display();
  await click("合入主线");
  await click("取消");
  assert.equal((await log()).at(-1)[0],"close");
  await display();
  await click("合入主线");
  assert.match(await dialog.innerText(),/不修改已发布总成/);
  await click("确认合入主线");
  assert.deepEqual((await log()).at(-1),["merge",{reason:""}]);
  data.version++;
  data.head=id;
  Object.assign(decision,{stage:"merged",can_merge:false});
  await display();
  await dialog.waitFor({state:"detached"});
  await display();
  assert.equal(await btn("合入主线").count(),0);
  assert.ok(!(await dialog.innerText()).includes(id));
  assert.equal(await btn("R05").getAttribute("title"),id);
  await click("R05");
  assert.ok((await dialog.innerText()).includes(id));
  await page.keyboard.press("Escape");
  await display({flow:false,initialTab:"质量预算"});
  assert.match(await page.locator("table").innerText(),/文档样例合计/);
  await click("查看来源");
  await display({flow:false,initialTab:"变更历史"});
  assert.equal(await dialog.count(),0);
  assert.equal(await btn("变更历史").getAttribute("aria-pressed"),"true");
  await display({flow:false,initialTab:"验证总览"});
  assert.equal(await btn("R05").getAttribute("title"),id);
  assert.deepEqual(errors,[]);
  console.log("FlowReview and mounted tab navigation passed. Actions captured in memory only.");
} finally {
  await browser.close();
}
