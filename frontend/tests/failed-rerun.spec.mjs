import { expect, test } from "@playwright/test";

test.use({ baseURL: "http://127.0.0.1:14183" });
test.describe.configure({ mode: "serial" });

const statusOf = async (request) => (await (await request.get("/api/status")).json()).data;

async function command(request, name, params) {
  const response = await request.post("/api/commands/" + name, {
    data: { expected_revision: (await statusOf(request)).revision, ...params },
  });
  const body = await response.json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data;
}

const i02 = (source) => ({
  ...source, design_revision: "R05", input_version: "I02", input_digest: "2".repeat(64),
});

test("真实临时工程中 B 重跑失败，采信值仍直达 A 的原输入、第四阶与日志", async ({ page, request }) => {
  const status = async () => (await request.get("/api/status")).json();
  const before = await status();
  expect(before.ok).toBe(true);
  const runs = before.data.project.runs;
  const a = runs.find((run) => run.run_id === "A");
  expect(runs.find((run) => run.run_id === "B")).toMatchObject({
    status: "failed", source: a.source, value: null, result_version: null,
  });
  const writes = [];
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (req) => {
    if (req.url().includes("/api/") && req.method() !== "GET") writes.push(req.url());
  });
  await page.goto("/tests/verification/");
  await page.getByRole("button", { name: "验证", exact: true }).click();
  const selection = page.getByLabel("查看运行", { exact: true });
  const accepted = page.getByRole("button", { name: /八孔固定采信值 512\.4 Hz · 运行 A 快照/ });
  await expect(page.getByTestId("rate")).toHaveText("1 / 1");
  await expect(selection).toHaveValue("A");
  await selection.selectOption("B");
  await expect(page.getByText("运行失败", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "采信一阶频率" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "退回" })).toHaveCount(0);
  await page.getByRole("button", { name: "查看运行快照" }).click();
  const bDialog = page.getByRole("dialog", { name: "运行 B · 只读快照" });
  await expect(bDialog).toContainText("运行失败 · 未发布结果");
  await expect(bDialog).toContainText("运行 B 失败");
  await expect(bDialog.getByRole("table")).toHaveCount(0);
  await expect(bDialog).not.toContainText("运行 A 完成");
  await bDialog.getByRole("button", { name: "关闭快照" }).click();

  await accepted.click();
  const dialog = page.getByRole("dialog", { name: "运行 A · 只读快照" });
  await expect(dialog).toContainText(a.source.input_digest);
  const snapshot = dialog.getByRole("region", { name: "原始输入快照" });
  for (const value of ["前端盖 R04", "材料卡 AL-01", "网格 M01", "方案 modal-01", "第四阶", "H01–H08"]) {
    await expect(snapshot).toContainText(value);
  }
  await expect(dialog.getByRole("region", { name: "运行日志" })).toContainText("运行 A 完成");
  await expect(dialog).not.toContainText("运行 B 失败");
  await dialog.getByRole("button", { name: "第 4 阶" }).click();
  await expect(dialog).toContainText("881.7");
  await expect(dialog).toContainText("19 字节");
  await expect(dialog).toContainText("5e2aa664361173d53e107365a129d2c206f6ef4c496192512fdd159942732e81");
  await dialog.getByRole("button", { name: "关闭快照" }).click();
  await expect(selection).toHaveValue("B");
  await page.reload();
  await page.getByRole("button", { name: "验证", exact: true }).click();
  await expect(accepted).toBeVisible();
  expect(await status()).toEqual(before);
  expect(errors).toEqual([]);
  expect(writes).toEqual([]);
});

test("仅八孔换版，I01 迟到的 C 保留历史，四孔和 A 的归档独立", async ({ page, request }, testInfo) => {
  const before = await statusOf(request);
  const eight = (state) => state.summary.items.find((row) => row.condition_id === "eight");
  const four = (state) => state.summary.items.find((row) => row.condition_id === "four");
  const source = before.project.runs.find((r) => r.run_id === "A").source;
  const next = i02(source);
  expect(eight(before).accepted_run_id).toBe("A");
  await page.goto("/tests/verification/");
  await page.getByRole("button", { name: "验证", exact: true }).click();
  await page.getByRole("combobox").selectOption("B");
  const reason = "合成回归，仅八孔改用 5 mm 筋";
  await command(request, "change_input", { condition_id: "eight", source: next, reason });
  const recorded = await command(request, "record_run", { run: {
    run_id: "C", source, result_version: "P03", value: "541.9", status: "completed",
    origin: "synthetic", metric: "first_frequency", unit: "Hz",
  } });
  expect(eight(recorded)).toMatchObject({ accepted_run_id: null, value: null, candidates: [] });
  expect(four(recorded)).toEqual(four(before));

  await page.getByRole("button", { name: "刷新工作区" }).click();
  const history = page.getByRole("region", { name: "历史输入的运行" });
  await expect(history).toBeVisible();
  await expect(page.getByText("R04 · I01 → R05 · I02", { exact: true })).toBeVisible();
  await expect(page.getByText(reason, { exact: false })).toBeVisible();
  await expect(page.getByText(/当前输入 R05 · I02/)).toBeVisible();
  await expect(page.getByRole("button", { name: "采信一阶频率" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "退回" })).toHaveCount(0);
  await expect(page.getByRole("combobox")).toHaveCount(0);
  await expect(history.getByRole("button", { name: "查看历史运行 C 快照" })).toContainText("迟到");
  await expect(history.getByRole("button", { name: "查看历史运行 A 快照" })).not.toContainText("迟到");
  await page.screenshot({ path: testInfo.outputPath("input-change.png"), fullPage: true });
  await history.getByRole("button", { name: "查看历史运行 C 快照" }).click();
  const c = page.getByRole("dialog", { name: "运行 C · 只读快照" });
  await expect(c).toContainText("未归档");
  await expect(c).toContainText("541.9");
  await expect(c).toContainText("记录未附原始输入快照");
  await expect(c).toContainText("记录未附运行日志");
  await c.getByRole("button", { name: "关闭快照" }).click();

  await history.getByRole("button", { name: "查看历史运行 A 快照" }).click();
  const a = page.getByRole("dialog", { name: "运行 A · 只读快照" });
  await a.getByRole("button", { name: "第 4 阶" }).click();
  for (const value of ["R04", "I01", source.input_digest, "网格 M01", "881.7", "19 字节", "运行 A 完成"]) {
    await expect(a).toContainText(value);
  }
  await expect(a).not.toContainText("R05");
  await page.screenshot({ path: testInfo.outputPath("original-A.png") });
  await a.getByRole("button", { name: "关闭快照" }).click();
  await page.getByRole("button", { name: /全部记录/ }).click();
  const changes = page.getByRole("article").filter({ hasText: "切换输入" });
  await expect(changes).toContainText(reason);
  await changes.getByText("核对输入摘要").click();
  await expect(changes).toContainText(source.input_digest);
  await expect(changes).toContainText(next.input_digest);
  await expect(page.getByRole("article").filter({ hasText: "运行 C" })).toContainText("旧输入迟到");
  await page.getByRole("button", { name: "关闭", exact: true }).click();
  expect(await statusOf(request)).toEqual(recorded);

  // 保持同一页面和八孔选区，避免切工况或整页重载主动清空之前选的 B。
  const restored = await command(request, "change_input", {
    condition_id: "eight", source, reason: "切回原 I01 核对采信 A",
  });
  expect(eight(restored)).toMatchObject({ accepted_run_id: "A", candidates: [] });
  await page.getByRole("button", { name: "刷新工作区" }).click();
  await expect(page.getByText("R05 · I02 → R04 · I01", { exact: true })).toBeVisible();
  const selection = page.getByRole("combobox");
  await expect(selection).toHaveValue("A");
  await expect(selection.locator("option")).toHaveText(["运行 A", "运行 B · 失败"]);
  await expect(page.getByText("当前已采信", { exact: true })).toBeVisible();
  await expect(history.getByRole("button")).toHaveCount(1);
  const late = history.getByRole("button", { name: "查看历史运行 C 快照" });
  await expect(late).toContainText("迟到");
  await late.click();
  await expect(c).toContainText("541.9");
  await c.getByRole("button", { name: "关闭快照" }).click();
  await expect(selection).toHaveValue("A");
  await expect(page.getByRole("button", { name: "采信一阶频率" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "退回" })).toHaveCount(0);
  await page.getByRole("button", { name: "四孔固定", exact: true }).click();
  await expect(page.getByRole("combobox")).toHaveValue("F");
  await expect(history).toHaveCount(0);
  expect(await statusOf(request)).toEqual(restored);
});

test("另一窗口换至 I02 后，旧草稿失效，延迟刷新期间不能开启编辑", async ({ page, request }) => {
  const before = await statusOf(request);
  const source = before.project.runs.find((r) => r.run_id === "A").source;
  const button = (name) => page.getByRole("button", { name, exact: true });
  const editor = page.getByRole("dialog", { name: "追加合成运行" });
  await page.goto("/tests/verification/");
  await page.getByRole("button", { name: "验证", exact: true }).click();
  await page.getByRole("combobox").selectOption("B");
  await button("追加合成运行").click();
  await expect(editor).toContainText("输入 I01");
  await editor.getByLabel("新运行编号").fill("D");
  await editor.getByLabel("合成一阶频率 (Hz)").fill("520.1");
  const changed = await command(request, "change_input", {
    condition_id: "eight", source: i02(source), reason: "模拟另一窗口在编辑期间换版",
  });
  const attempted = page.waitForResponse("**/api/commands/record_run");
  await button("确认").click();
  const response = await attempted;
  expect(response.request().postDataJSON()).toMatchObject({
    expected_revision: before.revision, run: { source, run_id: "D" },
  });
  expect(response.status()).toBe(409);
  await expect(editor.getByRole("alert")).toContainText("其他窗口更新");
  await expect(button("确认")).toBeDisabled();
  await button("取消").click();

  // 仅延迟请求放行，仍由真实后端返回 /api/status。
  const waiting = Promise.withResolvers();
  const resume = Promise.withResolvers();
  await page.route("**/api/status", async (route) => {
    waiting.resolve();
    await resume.promise;
    await route.continue();
  }, { times: 1 });
  await button("刷新工作区").click();
  await waiting.promise;
  try {
    for (const name of ["刷新工作区", "追加合成运行", "修改下限", "设为参考"]) {
      await expect(button(name)).toBeDisabled();
    }
    await button("追加合成运行").press("Enter");
    await expect(editor).toHaveCount(0);
    await button("四孔固定").click();
    await expect(button("采信一阶频率")).toBeDisabled();
    await expect(button("退回")).toBeDisabled();
    await button("八孔固定").click();
  } finally {
    resume.resolve();
  }
  await expect(page.getByText(/当前输入 R05 · I02/)).toBeVisible();
  await button("追加合成运行").click();
  await expect(editor).toContainText("输入 I02");
  await expect(editor.getByLabel("新运行编号")).toHaveValue("");
  await expect(editor.getByLabel("合成一阶频率 (Hz)")).toHaveValue("");
  await button("取消").click();
  expect(await statusOf(request)).toEqual(changed);
});
