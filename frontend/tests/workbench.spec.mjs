import { expect, test } from "@playwright/test";

const tab = (page, name) => page.getByRole("tab", { name, exact: true });
const button = (page, name) => page.getByRole("button", { name, exact: true });

// 独立合成响应仅核对导航和修订归属。CAE 页不提供伪造振型。
async function openFlow(page, mismatch = false) {
  const calls = [];
  const sample = (revision, value) => ({
    revision, run_id: "sample-" + revision, design_mass_kg: value / 1000, mesh_mass_kg: value / 990,
    nodes: 1024, elements: 256, frequencies_hz: [value, 501, 502, 503, 504, 505],
  });
  await page.route("**/api/**", (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    calls.push([req.method(), path]);
    if (path === "/api/modal-comparison") {
      return route.fulfill({ json: { r04: sample("R04", 311.7), r05: sample(mismatch ? "R04" : "R05", 315.8) } });
    }
    return route.fulfill({ status: 404, json: {} });
  });
  await page.goto("/tests/verification/");
  await expect(tab(page, "Flow")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByLabel("前端盖关系图")).toContainText("311.7 Hz");
  return calls;
}

test("工程树、关系图、表格和阅读同步定位，标签按版本复用", async ({ page }) => {
  const calls = await openFlow(page);
  const tree = page.getByRole("tree", { name: "产品结构" });
  const canvas = page.getByLabel("前端盖关系图");
  const agent = page.getByRole("complementary", { name: "Agent 工程助手" });
  await expect(tab(page, "版本对比")).toHaveCount(0);
  for (const name of ["选中电机前端盖", "打开安装模态 · R05", "打开前端盖设计 · R04"]) {
    await expect(button(canvas, name)).toBeInViewport({ ratio: 0.95 });
  }
  await expect(button(page, "关闭Flow")).toHaveCount(0);
  await expect(page.getByRole("tab")).toHaveCount(1);
  await expect(agent).toContainText("sample-R05");
  await button(tree, "收起提案 · R05").click();
  await expect(button(canvas, "选中安装模态 · R05")).toBeVisible();
  await button(tree, "展开提案 · R05").click();
  await button(canvas, "收起提案 · R05").click();
  await expect(button(canvas, "选中安装模态 · R05")).toHaveCount(0);
  await tree.getByRole("button", { name: /安装模态.*R05/ }).click();
  await expect(button(canvas, "选中安装模态 · R05")).toBeVisible();
  await expect(agent).toContainText("sample-R05");
  await expect(agent).not.toContainText("sample-R04");
  await button(canvas, "打开安装模态 · R05").click();
  await expect(tab(page, "安装模态 · R05")).toHaveAttribute("aria-selected", "true");
  await expect(button(page, "展开工程树")).toBeVisible();
  await expect(agent).toBeVisible();
  await expect(page.getByRole("status")).toContainText("未挂载");
  await button(page, "返回关系图").click();
  await expect(tree.getByRole("treeitem", { selected: true })).toContainText("R05");
  await button(page, "表格").click();
  const table = page.getByRole("table", { name: "工程层级表" });
  await expect(table.getByRole("row", { selected: true })).toContainText("sample-R05");
  await table.getByRole("row").filter({ hasText: "sample-R04" }).dblclick();
  await expect(tab(page, "安装模态 · R04")).toHaveAttribute("aria-selected", "true");
  await expect(agent).toContainText("sample-R04");
  await expect(page.getByRole("tab")).toHaveCount(3);
  await tab(page, "Flow").click();
  await expect(table.getByRole("row", { selected: true })).toContainText("sample-R04");
  await button(page, "阅读").click();
  await expect(page.getByRole("article")).toContainText("sample-R04");
  await expect(page.getByRole("article")).not.toContainText("sample-R05");
  await button(page.getByRole("article"), "版本对比").click();
  await expect(tab(page, "版本对比")).toHaveAttribute("aria-selected", "true");
  await button(page, "关闭版本对比").click();
  await expect(tab(page, "Flow")).toHaveAttribute("aria-selected", "true");
  await expect(tab(page, "版本对比")).toHaveCount(0);
  await button(page.getByRole("navigation"), "版本对比").click();
  await expect(tab(page, "版本对比")).toHaveCount(1);
  expect(calls.every(([method, path]) => method === "GET" && path.startsWith("/api/modal-comparison"))).toBe(true);
});

test("错版数据保持空白，Agent 可调整宽度和收起，窄窗口保留导航", async ({ page }) => {
  await openFlow(page, true);
  const canvas = page.getByLabel("前端盖关系图");
  await expect(canvas).toContainText("记录未附");
  await expect(canvas).not.toContainText("315.8");
  const agent = page.getByRole("complementary", { name: "Agent 工程助手" });
  const splitter = page.getByRole("separator", { name: "调整 Agent 宽度" });
  const originalWidth = Number(await splitter.getAttribute("aria-valuenow"));
  await splitter.press("ArrowLeft");
  await expect(splitter).toHaveAttribute("aria-valuenow", String(originalWidth + 20));
  await page.keyboard.press("Control+j");
  await expect(agent).toHaveCount(0);
  await button(page, "Agent").click();
  await expect(agent).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(agent).toHaveCount(0);
  await expect(button(page, "展开工程树")).toBeVisible();
  await button(page, "展开工程树").click();
  await expect(page.getByRole("tree")).toBeVisible();
  await button(page, "收起工程树").click();
  await expect(canvas).toBeVisible();
  for (const name of ["选中电机前端盖", "打开安装模态 · R05", "打开前端盖设计 · R04"]) {
    await expect(button(canvas, name)).toBeInViewport({ ratio: 0.95 });
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});

test("项目中心与本地说明保持只读，按需打开两个设计修订并复用已有标签", async ({ page }) => {
  const calls = await openFlow(page);
  await button(page, "项目中心").click();
  const project = page.getByRole("dialog", { name: "项目中心" });
  await expect(project).toContainText("sample-R04");
  await expect(project).toContainText("sample-R05");
  await expect(button(project, "进入合成验证")).toBeVisible();
  await button(project, "返回工程").click();
  await button(page, "产品文档").click();
  const guide = page.getByRole("dialog", { name: "产品文档" });
  await expect(guide).toContainText("Vibe-Engineering-工程空间与工作页-v2.7.md");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("tab")).toHaveCount(1);
  await button(page, "打开工作页").click();
  await button(page, "前端盖设计 · R04").click();
  await expect(tab(page, "前端盖设计 · R04")).toHaveAttribute("aria-selected", "true");
  await tab(page, "Flow").click();
  await button(page, "打开前端盖设计 · R05").click();
  await expect(tab(page, "前端盖设计 · R05")).toHaveAttribute("aria-selected", "true");
  await tab(page, "Flow").click();
  await button(page, "表格").click();
  const row = page.getByRole("row").filter({ hasText: "前端盖设计 · R05" });
  await button(row, "设计概览").click();
  await expect(page.getByRole("tab")).toHaveCount(3);
  await expect(tab(page, "前端盖设计 · R05")).toHaveAttribute("aria-selected", "true");
  await tab(page, "Flow").click();
  await page.getByRole("tree").getByRole("button", { name: /前端盖设计.*R04/ }).dblclick();
  await expect(tab(page, "前端盖设计 · R04")).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab")).toHaveCount(3);
  expect(calls.every(([method, path]) => method === "GET" && path.startsWith("/api/modal-comparison"))).toBe(true);
});
