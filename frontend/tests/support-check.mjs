// node --test tests/support-check.mjs。仅在内存中挂载组件，无应用服务或工程工作区。
import assert from "node:assert/strict";
import { resolve } from "node:path";
import test from "node:test";
import { chromium, expect } from "@playwright/test";
import { build, normalizePath } from "vite";

const root = resolve(import.meta.dirname, "..");
const entry = normalizePath(resolve(root, "tests/draft-fixture.tsx"));
const fixture = `
  import "../src/style.css";
  import "../src/modal.css";
  import { createRoot } from "react-dom/client";
  import SupportCheck from "../src/SupportCheck";
  const root = createRoot(document.getElementById("draft"));
  window.located = [];
  window.renderDraft = props => {
    for (const h of Object.values(props.holes)) {
      Object.freeze(h.cad_faces);
      Object.freeze(h);
    }
    Object.freeze(props.holes);
    root.render(<SupportCheck {...props} onLocate={hole => {
      window.located.push(hole);
      window.renderDraft(structuredClone(props));
    }} />);
  };
`;

async function mount(page) {
  const bundle = await build({
    root, configFile: false, publicDir: false, logLevel: "error",
    define: { "process.env.NODE_ENV": JSON.stringify("production") },
    plugins: [{
      name: "support-check-fixture",
      resolveId(id) { if (normalizePath(id) === entry) return entry; },
      load(id) { if (id === entry) return fixture; },
    }],
    build: { write: false, lib: { entry, formats: ["iife"], name: "DraftFixture" } },
  });
  const { output } = Array.isArray(bundle) ? bundle[0] : bundle;
  await page.setContent('<div class="mc-shell"><form id="draft" style="width:280px;background:white"></form></div>');
  await page.addStyleTag({ content: output.find(file => file.fileName.endsWith(".css")).source });
  await page.addScriptTag({ content: output.find(file => file.type === "chunk").code });
}

test("八孔试改只影响当前草稿，定位、恢复、取消及换版后无陈旧判定", async t => {
  const browser = await chromium.launch();
  t.after(() => browser.close());
  const page = await browser.newPage({ locale: "zh-CN", offline: true });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => errors.push(request.url()));
  await mount(page);
  assert.deepEqual(errors, []);
  const props = {
    revision: "R04", runId: "sample-A",
    holes: Object.fromEntries(Array.from({ length: 8 }, (_, i) => [
      "H0" + (i + 1), { node_count: 10 + i, side_count: 20 + i, cad_faces: [101 + i] },
    ])),
  };
  const render = () => page.evaluate(value => window.renderDraft(value), props);
  const button = name => page.getByRole("button", { name, exact: true });
  const draft = page.getByRole("group", { name: "本地支承草稿" });
  const result = draft.getByRole("status");
  await render();
  await expect(page.getByRole("button")).toHaveCount(1);
  await button("试改支承").click();
  await expect(draft).toContainText("R04 · sample-A");
  await expect(draft).toContainText("8/8");
  await expect(result).toHaveCount(0);
  await button("预检查").click();
  await expect(result).toContainText("八孔支承指派完整");
  await button("移去 H04").click();
  await expect(result).toHaveCount(0);
  await expect(draft).toContainText("7/8");
  await expect(draft.getByRole("listitem")).toHaveCount(8);
  await expect(draft.getByRole("listitem", { name: "H04 未指派" })).toBeVisible();
  await expect(draft).toContainText("23 个单元侧 · 13 个节点");
  await button("预检查").click();
  await expect(result).toContainText("未指派 H04，请补齐");
  await button("定位").click();
  await expect(draft).toContainText("7/8");
  for (const width of [280, 224]) {
    expect(await draft.evaluate((el, w) => {
      const parent = document.querySelector("#draft");
      parent.style.width = w + "px";
      return parent.scrollWidth <= parent.clientWidth && el.scrollWidth <= el.clientWidth;
    }, width)).toBe(true);
  }
  await button("恢复 H04").click();
  await expect(draft).toContainText("8/8");
  await expect(result).toHaveCount(0);
  await button("预检查").click();
  await expect(result).toContainText("八孔支承指派完整");
  await button("移去 H04").click();
  await button("取消").click();
  await expect(draft).toHaveCount(0);
  await button("试改支承").click();
  await expect(draft).toContainText("8/8");
  await button("移去 H04").click();
  props.runId = "sample-B";
  await render();
  await expect(draft).toHaveCount(0);
  await button("试改支承").click();
  await expect(draft).toContainText("8/8");
  props.revision = "R05";
  await render();
  await expect(draft).toHaveCount(0);

  // 拆分 H01 共计八片面，仍缺 H04。不可据此补齐孔位或生成定位请求。
  props.holes.H01.cad_faces.push(201);
  delete props.holes.H04;
  await render();
  await button("试改支承").click();
  await expect(draft).toContainText("7/8");
  await expect(draft).toContainText("H04 原绑定待核对");
  await expect(button("移去 H04")).toHaveCount(0);
  await button("预检查").click();
  await expect(result).toContainText("无法确认八孔覆盖");
  await expect(button("定位")).toHaveCount(0);
  props.holes.H04 = { node_count: 0, side_count: 8, cad_faces: [104] };
  props.holes.H07.side_count = 0;
  props.holes.H08.cad_faces = [];
  await render();
  await button("试改支承").click();
  await expect(draft).toContainText("5/8");
  await expect(draft).toContainText("H04、H07、H08 原绑定待核对");
  props.holes.H04 = { node_count: 118, side_count: 55, cad_faces: [104] };
  props.holes.H07.side_count = 30;
  props.holes.H08.cad_faces = [104];
  await render();
  await button("试改支承").click();
  await expect(draft).toContainText("6/8");
  await expect(draft).toContainText("H04、H08 原绑定待核对");
  props.holes.H08.cad_faces = [108];
  await render();
  await button("试改支承").click();
  await expect(draft).toContainText("8/8");
  await expect(draft).toContainText("55 个单元侧 · 118 个节点");
  await expect(result).toHaveCount(0);
  assert.deepEqual(await page.evaluate(() => window.located), ["H04"]);
  assert.deepEqual(errors, []);
});
