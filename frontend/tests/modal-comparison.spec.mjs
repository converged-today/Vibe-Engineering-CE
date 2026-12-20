import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";

// 在 frontend 用 PowerShell 执行。归档目录包含 manifest、comparison、R04、R05 四个 JSON。
// $env:VE_CE_MODAL_ARCHIVE = 'E:\VibeCAE\outputs\Vibe-Engineering-CE\M0-20261219-Rztnykz9i-Rc5fj00ri'
// npm test -- modal-comparison.spec.mjs
const archive = process.env.VE_CE_MODAL_ARCHIVE;
test.skip(!archive, "请设置 VE_CE_MODAL_ARCHIVE 为实机归档目录，再运行 npm test -- modal-comparison.spec.mjs");
test.use({ viewport: { width: 1440, height: 880 } });

const api = "/api/modal-comparison";
const files = new Map();
const models = {};
let report;
const button = (root, name) => root.getByRole("button", { name, exact: true });
const signed = n => (n > 0 ? "+" : "") + n.toFixed(3);
const count = n => n.toLocaleString("en-US");

test.beforeAll(() => {
  if (!archive) return;
  const read = name => readFileSync(join(archive, name));
  const manifest = JSON.parse(read("manifest.json"));
  for (const stem of ["comparison", "R04", "R05"]) {
    const name = stem + ".json";
    const bytes = read(name);
    expect(createHash("sha256").update(bytes).digest("hex"), name).toBe(manifest.sha256[name]);
    if (stem === "comparison") {
      report = JSON.parse(bytes);
      files.set(api, bytes);
    } else {
      models[stem] = JSON.parse(bytes);
      expect(models[stem].run).toBe(manifest.runs[stem].run_id);
      files.set(api + "/" + stem, bytes);
    }
  }
});

// 全部 API 请求在浏览器内拦截。反例只替换响应，绝不修改实机归档或工程。
async function openComparison(page, overrideR05) {
  await page.route("**/api/**", async route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (request.method() !== "GET" || !files.has(path)) {
      await route.abort();
      throw new Error("非预期接口 " + request.method() + " " + path);
    }
    const override = path === api + "/R05" && overrideR05?.();
    return route.fulfill(override || { contentType: "application/json", body: files.get(path) });
  });
  await page.goto("/tests/verification/");
  await page.locator('.ve-nav [aria-label="版本对比"]').click();
  const shell = page.locator(".mc-shell:visible");
  await expect(shell).toHaveAttribute("data-view", "comparison");
  return shell;
}

test("实测单阶频差、近重根子空间和 MAC 矩阵均能打开对应的两版振型", async ({ page }) => {
  const shell = await openComparison(page);
  const rows = shell.getByRole("table", { name: "振型配对与频差" }).locator("tbody tr");
  await expect(rows).toHaveCount(report.groups.length);
  const single = report.groups.findIndex(g => g.status === "matched");
  const near = report.groups.findIndex(g => g.status === "subspace_only");
  expect(single).toBeGreaterThanOrEqual(0);
  expect(near).toBeGreaterThanOrEqual(0);
  for (const [i, group] of report.groups.entries()) {
    const cells = rows.nth(i).getByRole("cell");
    const values = (run, modes) => modes.map(m => run.frequencies_hz[m - 1].toFixed(3)).join(" / ") || "—";
    await expect(cells.nth(1)).toHaveText(values(report.r04, group.modes04));
    await expect(cells.nth(2)).toHaveText(values(report.r05, group.modes05));
    if (group.status === "matched") {
      const a = report.r04.frequencies_hz[group.modes04[0] - 1];
      const b = report.r05.frequencies_hz[group.modes05[0] - 1];
      await expect(cells.nth(3)).toHaveText(signed(b - a));
      await expect(cells.nth(4)).toHaveText(signed((b - a) / a * 100) + "%");
      await expect(cells.nth(5)).toHaveText("MAC " + group.score.toFixed(6));
    } else {
      await expect(cells.nth(3)).toHaveText("—");
      await expect(cells.nth(4)).toHaveText("—");
    }
  }
  const pair = report.groups[single], group = report.groups[near];
  const twin = shell.locator(".mc-twin");
  await rows.nth(single).getByRole("button").click();
  await expect(twin).toContainText("单阶 MAC " + pair.score.toFixed(6));
  await button(shell, "版本对比").click();
  await rows.nth(near).getByRole("button").click();
  await expect(twin).toContainText("仅组间对应 · 子空间 " + group.score.toFixed(6));
  await button(shell, "配对依据").click();
  const matrix = shell.getByRole("table", { name: "位移 MAC 矩阵" });
  await expect(matrix.getByRole("button")).toHaveText(report.mac_matrix.flat().map(v => v.toFixed(5)));
  const left = group.modes04[0], right = group.modes05[1];
  await matrix.getByTitle("查看 R04 第 " + left + " 阶与 R05 第 " + right + " 阶").click();
  await expect(twin.getByLabel("R04 阶次")).toHaveValue(String(left));
  await expect(twin.getByLabel("R05 阶次")).toHaveValue(String(right));
  await expect(twin).toContainText("仅组间对应");
  await twin.getByLabel("R04 阶次").selectOption(String(pair.modes04[0]));
  await expect(twin).toContainText("自由并排 · 未确认对应");
  await expect(twin.locator(".mc-side > small")).toContainText([report.r04.run_id, report.r05.run_id]);

  // 两个视口旋转后必须同时变化且方向一致。只检查缩放数字无法发现相机未同步。
  const axes = () => twin.locator(".mv-axes").evaluateAll(nodes => nodes.map(n => n.innerHTML));
  const original = (await axes())[0];
  const canvas = twin.locator("canvas");
  await expect(canvas).toHaveCount(2);
  await canvas.first().hover();
  await page.mouse.down();
  const box = await canvas.first().boundingBox();
  await page.mouse.move(box.x + box.width / 2 + 35, box.y + box.height / 2 + 25);
  await page.mouse.up();
  await expect.poll(axes).not.toEqual([original, original]);
  const [a, b] = await axes();
  expect(a).toBe(b);
  await button(twin, "八孔标注").click();
  const positions = () => twin.locator(".mv-hole").evaluateAll(nodes => nodes.map(n => n.style.left));
  const before = await positions();
  expect(before).toHaveLength(16);
  await canvas.last().hover();
  await page.mouse.wheel(0, -120);
  await expect.poll(positions).not.toEqual(before);
  const after = await positions();
  expect(after.slice(0, 8)).not.toEqual(before.slice(0, 8));
  expect(after.slice(8)).not.toEqual(before.slice(8));
  await button(shell, "计算记录").click();
  await expect(shell.locator(".mc-record h3")).toHaveText(["R04 · " + report.r04.run_id, "R05 · " + report.r05.run_id]);
});

for (const revision of ["R04", "R05"]) {
  test(revision + " 六阶振型、H04 约束、实际网格和原运行记录与 Flow 选择一致", async ({ page }) => {
    const shell = await openComparison(page);
    const model = models[revision], run = report[revision.toLowerCase()];
    await button(shell, "查看 " + revision).click();
    await expect(shell).toHaveAttribute("data-view", revision);
    const modes = shell.locator(".mc-freq button");
    await expect(modes).toHaveCount(6);
    for (const [i, field] of model.fields.entries()) {
      await modes.nth(i).click();
      await expect(modes.nth(i)).toHaveAttribute("aria-pressed", "true");
      await expect(shell.locator(".mc-overlay")).toContainText(run.run_id);
      await expect(shell.locator(".mc-overlay strong")).toHaveText(
        "第 " + field.mode + " 阶 " + Number(field.dat_hz).toFixed(3) + " Hz",
      );
      await expect(shell.getByLabel("第 " + field.mode + " 阶归一化振型")).toBeVisible();
    }
    await button(shell, "色标").click();
    await expect(shell.locator(".mv-legend")).toHaveCount(0);
    await button(shell, "色标").click();
    await expect(shell.locator(".mv-legend")).toContainText("无量纲");
    await button(shell, "边界").click();
    await expect(shell.locator(".mv-hole")).toHaveCount(8);
    await button(shell.locator(".mv-root"), "H04").click();
    const panel = shell.locator(".mc-info");
    await expect(button(panel, "H04")).toHaveAttribute("aria-pressed", "true");
    const wall = model.mesh.holes.H04;
    const fact = (key, value) => expect(panel.locator(".mc-facts > div").filter({
      has: page.getByText(key, { exact: true }),
    }).locator("span").last()).toHaveText(String(value));
    await fact("CAD 面", wall.cad_faces.join("、"));
    await fact("约束节点", wall.node_count);
    await fact("单元侧", wall.side_count);
    await button(shell.locator(".mc-bar"), "网格").click();
    await expect(button(shell, "网格线")).toHaveAttribute("aria-pressed", "true");
    await expect(shell.getByLabel("实际网格，坐标单位 mm")).toBeVisible();
    await fact("节点", count(run.nodes));
    await fact("单元", count(run.elements));
    await fact("最小 SICN", model.mesh.quality.minSICN.toFixed(5));
    await button(shell, "记录").click();
    await expect(panel.locator("h3")).toHaveText(revision + " · " + run.run_id);
    await expect(panel.locator("tbody tr")).toHaveCount(6);
    await panel.locator("summary").click();
    await expect(panel.locator("details")).toContainText(run.review_sha256);
    await expect(panel.locator("details")).toContainText(model.vtu_sha256);
    await button(shell, "返回关系图").click();
    await expect(page.getByRole("tab", { name: "Flow" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("treeitem", { selected: true })).toContainText("安装模态 " + revision);
    await page.getByRole("tab", { name: "安装模态 · " + revision }).click();
    await button(shell, "查看振型").click();
    await expect(modes.last()).toHaveAttribute("aria-pressed", "true");
  });
}

test("同版 CAD 来源、八孔草稿和原运行证据相互隔离", async ({page}) => {
  const shell = await openComparison(page);
  for (const rev of ["R05", "R04"]) {
    const run = report[rev.toLowerCase()];
    await button(shell, "查看 " + rev).click();
    await button(shell, "打开 CAD").click();
    await expect(shell).toHaveAttribute("data-view", "CAD-" + rev);
    await expect(shell.locator(".mc-info")).toContainText((run.design_mass_kg * 1000).toFixed(4));
    if (run.design) await expect(shell.locator(".mc-info")).toContainText(run.design.parameter);
    await button(shell, "资料").click();
    await expect(shell.locator(".mc-info")).toContainText(run.native_pair[rev].native_sha256);
    await expect(shell.locator(".mc-info")).toContainText(run.source_sha256[rev + ".step"]);
    await button(shell, "进入 CAE").click();
    await button(shell, "边界").click();
    await button(shell, "试改支承").click();
    const draft = shell.locator(".sc-root");
    await expect(draft).toContainText(run.run_id);
    await button(draft, "移去 H04").click();
    await button(draft, "预检查").click();
    await expect(draft).toContainText("7/8");
    await button(draft, "定位").click();
    await expect(shell.locator(".mv-hole[aria-pressed=true]")).toHaveText("H04");
    await button(draft, "恢复 H04").click();
    await button(draft, "预检查").click();
    await expect(draft).toContainText("八孔支承指派完整");
    await button(draft, "取消").click();
    await button(shell, "记录").click();
    await expect(shell.locator(".mc-record")).toContainText(run.review_sha256);
    await button(shell, "版本对比").click();
  }
});

test("归档校验失败、错运行、错场文件和第四阶缺场均停止显示，重新读取完整包后恢复", async ({ page }) => {
  const model = models.R05;
  const responses = [
    { status: 409, json: {} },
    { json: { ...model, run: models.R04.run } },
    { json: { ...model, vtu_sha256: models.R04.vtu_sha256 } },
    { json: { ...model, fields: model.fields.map(f => f.mode === 4 ? { ...f, vectors: [] } : f) } },
  ];
  let attempt = 0;
  const shell = await openComparison(page, () => responses[attempt]);
  while (attempt < responses.length) {
    await expect(shell.getByRole("status")).toContainText(attempt ? "R05 的输入、运行或振型" : "运行归档校验失败");
    await expect(shell.locator(".mc-report, canvas, table")).toHaveCount(0);
    await expect(shell).not.toContainText(report.r05.frequencies_hz[0].toFixed(3));
    attempt++;
    const next = page.waitForResponse("**" + api + "/R05");
    await button(shell, "重新读取").click();
    await next;
  }
  await expect(shell.getByRole("table", { name: "振型配对与频差" })).toBeVisible();
});
