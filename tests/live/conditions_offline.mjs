// 断网加载导出的 HTML。独立断言运行和频率，确保没有借用同目录的静态资源。
import {chromium,expect} from "../../frontend/node_modules/@playwright/test/index.mjs";
import {createHash} from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import {pathToFileURL} from "node:url";
import assert from "node:assert/strict";

const file=path.resolve(process.argv[2]);
const output=path.resolve(process.argv[3]);
fs.mkdirSync(output);
const html=fs.readFileSync(file);
const digest=createHash("sha256").update(html).digest("hex");
const url=pathToFileURL(file).href;
const browser=await chromium.launch({args:["--enable-unsafe-swiftshader"]});
const page=await browser.newPage({offline:true,locale:"zh-CN",viewport:{width:1480,height:924}});
const req=[],errors=[];
page.on("request",r=>req.push(r.url()));
page.on("pageerror",r=>errors.push(r.message));
page.on("console",msg=>{if(msg.type()==="error") errors.push(msg.text())});
const tab=name=>page.getByRole("tab",{name,exact:true}).click();
const snap=name=>page.screenshot({path:path.join(output,name+".png")});
const click=name=>page.getByRole("button",{name,exact:true}).click();
const onlyRead=async()=>{
  const buttons=page.getByRole("button",{name:/^(确认采信|演练采信|退回指标|退回提案|批准提案|合入主线|确认提交|修改判据|签署复核)/});
  assert.equal(await buttons.count(),0);
};
try {
  await page.goto(url);
  await expect(page.locator(".ccx-differences [title*='0.960729']")).toBeVisible();
  const frames=page.locator(".mc-side");
  const runs=["R01w3zf7t","Rfukhnj88"];
  const values=[[5723.870,10373.790,10383.070,16827.910,16834.200,19483.160],[4574.842,5198.598,5470.868,5472.393,5950.745,9256.640]];
  for(let c=0;c<2;c++){
    const f=frames.nth(c);
    await expect(f).toContainText(runs[c]);
    for(const x of values[c])await expect(f).toContainText(x.toFixed(3));
  }
  for(let n=1;n<=6;n++){
    await click("同序第 "+n+" 阶");
    for (const f of await frames.all()) {
      await expect(f.locator("select")).toHaveValue(String(n));
      await expect(f.locator("canvas")).toBeVisible();
    }
  }
  await snap("OfflineComparison");
  await click("输入与支承");
  await page.locator("summary").filter({hasText:"MAC 矩阵"}).click();
  await expect(page.getByRole("table",{name:"全节点 MAC 矩阵"}).locator("td")).toHaveCount(36);
  await tab("四孔模态");
  await expect(page.locator(".ccx-root")).toContainText("Rfukhnj88");
  await onlyRead();
  await tab("八孔模态");
  await expect(page.locator("body")).toContainText("R01w3zf7t");
  await onlyRead();
  await tab("设计来源");
  await expect(page.locator("canvas")).toBeVisible();
  await snap("OfflineDesign");
  await tab("验证与评审");
  await expect(page.locator(".vd-page")).toContainText("已合入");
  await onlyRead();
  await click("质量预算");
  await expect(page.locator(".vd-page")).toContainText("21.723631");
  await click("变更历史");
  await snap("OfflineHistory");
  await click("查看评审");
  await onlyRead();
  await page.keyboard.press("Escape");
  await tab("Flow");
  await expect(page.locator("body")).toContainText("Rfukhnj88");
  assert.deepEqual(req,[url]);
  assert.deepEqual(errors,[]);
  const proof={digest,chromium:browser.version(),runs,values,errors,req};
  fs.writeFileSync(path.join(output,"browser-check.json"),JSON.stringify(proof,null,2));
  console.log(proof);
}catch(e){
  console.error(e.message,errors,(await page.locator("body").innerText()).slice(0,450));
  await snap("OfflineFailure");
  process.exitCode=1;
} finally {await browser.close()}
