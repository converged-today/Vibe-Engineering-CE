import { expect, test } from "@playwright/test";

const source = {
  project_id: "front-cover",
  branch: "main",
  position: "motor/front-cover",
  design_revision: "R04",
  analysis_id: "installation-modal",
  condition_id: "eight",
  scheme_id: "modal-01",
  input_version: "I01",
  input_digest: "0123456789abcdef".repeat(4),
};
const A = {
  run_id: "A", source, result_version: "P01", value: "512.4",
  origin: "synthetic", metric: "first_frequency", unit: "Hz",
};
const B = { ...A, run_id: "B", result_version: "P02", value: "498.6" };
const notFound = {
  ok: false,
  error: { code: "NOT_FOUND", reason: "找不到运行 B。", suggestion: "请核对运行号。" },
};
const item = {
  condition_id: "eight", role: "required", accepted_run_id: "A", value: A.value,
  margin: "12.4", candidates: [], conflict_ids: [], verdict: "passed", reason: "",
};
const summary = {
  target_version: 2, limit_hz: "500", items: [item], verdict: "passed", satisfied: 1, total: 1,
};
const previous = {
  ...summary, target_version: 1, limit_hz: "520", verdict: "failed", satisfied: 0,
  items: [{ ...item, margin: "-7.6", verdict: "failed" }],
};
const current = {
  ...summary, verdict: "conflict", satisfied: 0,
  items: [{ ...item, verdict: "conflict", candidates: [{ run_id: "B", margin: "-1.4" }], conflict_ids: ["B"] }],
};
const event = { actor: "human", at: "2026-12-18T10:00:00Z", condition_id: "eight", reason: "" };
const view = {
  revision: 3,
  summary: current,
  project: {
    requirement_id: "REQ-001",
    title: "正常安装一阶固有频率",
    items: [{ name: "八孔固定", role: "required", source }],
    runs: [A, B],
    history: [
      { ...event, revision: 1, action: "accept", run_id: "A", summary: previous },
      { ...event, revision: 2, action: "set_limit", run_id: null, condition_id: null, summary },
      { ...event, revision: 3, action: "record_run", run_id: "B", summary: current },
    ],
  },
};

function snapshot(id, mode, status = "available") {
  const run = id === "A" ? A : B;
  const frequencies = [{ mode: 1, hz: run.value }];
  const archived = status !== "unattached";
  if (archived) frequencies.push({ mode: 4, hz: id === "A" ? "901.004200" : "969.5" });
  const field = status === "available"
    ? { status, sha256: (id.toLowerCase() + mode).repeat(32), size_bytes: 100 + mode }
    : { status, sha256: null, size_bytes: null };
  return { ok: true, data: { run, frequencies, selected_mode: mode, field, archived } };
}

// 拦截整个 API，包括意外写入，避免与共用测试工程互相影响。
async function open(page, respond, state = view) {
  const queries = [];
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const { pathname, searchParams } = new URL(request.url());
    expect(request.method()).toBe("GET");
    if (pathname === "/api/modal-comparison") return route.fulfill({ status: 404, json: {} });
    if (pathname === "/api/status") return route.fulfill({ json: { ok: true, data: state } });
    expect(pathname).toBe("/api/run-evidence");
    const id = searchParams.get("run_id");
    const mode = Number(searchParams.get("mode"));
    queries.push([id, mode]);
    const json = await respond(id, mode);
    await route.fulfill({ status: json.ok ? 200 : 404, json });
  });
  await page.goto("/tests/verification/");
  await page.getByRole("button", { name: "验证", exact: true }).click();
  return queries;
}

const button = (scope, name) => scope.getByRole("button", { name, exact: true });

test("同输入重跑后，历史的判据和操作分别锁定采信 A 和候选 B，缺场仍保留 A 的频率", async ({ page }) => {
  let missing = false;
  const queries = await open(page, (id, mode) =>
    snapshot(id, mode, missing && id === "A" && mode === 4 ? "missing" : "available"),
  );
  const a = page.getByRole("dialog", { name: "运行 A · 只读快照" });
  const b = page.getByRole("dialog", { name: "运行 B · 只读快照" });
  const history = page.getByRole("dialog", { name: "判定历史" });
  await expect(page.getByLabel("查看运行", { exact: true })).toHaveValue("B");
  await button(page, "查看运行快照").click();
  await button(b, "第 4 阶").click();
  await expect(b).toContainText("b4".repeat(32));
  await expect(b).toContainText("969.5");
  await expect(b).toContainText("P02");
  await button(b, "关闭快照").click();

  await button(page, "全部记录 (3)").click();
  const changed = history.getByRole("article").filter({ hasText: "修改下限" });
  await button(changed, "查看运行 A 快照").click();
  await expect(button(a, "第 1 阶")).toHaveAttribute("aria-pressed", "true");
  for (const ref of Object.values(source)) await expect(a).toContainText(ref);
  await expect(a).toContainText("P01");
  await button(a, "第 4 阶").click();
  await expect(a).toContainText("a4".repeat(32));
  await expect(a).toContainText("104 字节");
  await expect(a.getByRole("cell")).toHaveText(["第 1 阶", "512.4", "第 4 阶", "901.004200"]);
  await page.keyboard.press("Escape");

  const recorded = history.getByRole("article").filter({ hasText: "追加合成运行" });
  await button(recorded, "查看运行 B 快照").click();
  await expect(b).toContainText("b1".repeat(32));
  await button(b, "关闭快照").click();
  missing = true;
  await button(recorded, "查看运行 A 快照").click();
  await button(a, "第 4 阶").click();
  await expect(a).toContainText("场文件缺失");
  await expect(a).toContainText("901.004200");
  await expect(a).not.toContainText("场文件可用");
  await expect(a).not.toContainText("969.5");
  await button(a, "关闭快照").click();
  await button(history, "关闭").click();
  await expect(page.getByLabel("查看运行", { exact: true })).toHaveValue("B");
  expect(queries).toEqual([["B", 1], ["B", 4], ["A", 1], ["A", 4], ["B", 1], ["A", 1], ["A", 4]]);
});

test("退回 B 后即使 B 无法读取，仍可从同一条历史查 A 的第四阶", async ({ page }) => {
  const returned = { ...event, revision: 4, action: "return", run_id: "B", reason: "退回补查", summary };
  const state = {
    revision: 4,
    summary,
    project: { ...view.project, history: [...view.project.history, returned] },
  };
  const queries = await open(page, (id, mode) => id === "A" ? snapshot(id, mode) : notFound, state);
  const runs = page.getByLabel("查看运行", { exact: true });
  await expect(runs).toHaveValue("A");
  await runs.selectOption("B");
  await button(page, "全部记录 (4)").click();
  const record = page.getByRole("article").filter({ hasText: "退回补查" });
  await button(record, "查看运行 B 快照").click();
  await expect(page.getByRole("alert")).toContainText("找不到运行 B");
  await button(page, "关闭快照").click();
  await button(record, "查看运行 A 快照").click();
  await button(page, "第 4 阶").click();
  const dialog = page.getByRole("dialog", { name: "运行 A · 只读快照" });
  await expect(dialog).toContainText("a4".repeat(32));
  await expect(dialog).toContainText("901.004200");
  expect(queries).toEqual([["B", 1], ["A", 1], ["A", 4]]);
});

test("查不到运行或响应错配时可原位重试，未归档只列接口提供的一阶", async ({ page }) => {
  const replies = [
    notFound,
    snapshot("A", 1),
    snapshot("B", 4),
    snapshot("B", 1, "unattached"),
  ];
  const queries = await open(page, () => replies.shift());
  const dialog = page.getByRole("dialog");
  await button(page, "查看运行快照").click();
  await expect(dialog.getByRole("alert")).toContainText("找不到运行 B。请核对运行号。");
  for (let i = 0; i < 2; i++) {
    await button(dialog, "重试").click();
    await expect(dialog.getByRole("alert")).toContainText("与指定运行、阶次不符");
  }
  await button(dialog, "重试").click();
  await expect(dialog).toContainText("未归档");
  await expect(dialog).toContainText("记录未附原始输入快照");
  await expect(dialog).toContainText("记录未附运行日志");
  await expect(dialog).toContainText("未附场文件");
  await expect(dialog.getByRole("cell")).toHaveText(["第 1 阶", "498.6"]);
  expect(queries).toEqual(Array(4).fill(["B", 1]));
});

test("快速切阶取消旧请求，切阶失败时保留频率表并重试指定阶次", async ({ page }) => {
  const delayed = Promise.withResolvers();
  let fourth = 0;
  const queries = await open(page, (id, mode) => {
    if (mode === 4) {
      fourth++;
      if (fourth === 1) return delayed.promise;
      if (fourth === 2) {
        return { ok: false, error: { code: "READ_ERROR", reason: "读取失败。", suggestion: "请重试。" } };
      }
    }
    return snapshot(id, mode);
  });
  const dialog = page.getByRole("dialog");
  await button(page, "查看运行快照").click();
  const isFourth = (request) => new URL(request.url()).searchParams.get("mode") === "4";
  const started = page.waitForRequest(isFourth);
  const cancelled = page.waitForEvent("requestfailed", isFourth);
  await button(dialog, "第 4 阶").click();
  await started;
  await expect(dialog.getByRole("status")).toContainText("正在读取第 4 阶");
  await expect(dialog).not.toContainText("b1".repeat(32));
  await button(dialog, "第 1 阶").click();
  await expect(dialog).toContainText("b1".repeat(32));
  delayed.resolve(snapshot("B", 4));
  await cancelled;
  await expect(dialog).not.toContainText("b4".repeat(32));

  await button(dialog, "第 4 阶").click();
  await expect(dialog.getByRole("alert")).toContainText("读取失败");
  await expect(dialog).toContainText("969.5");
  await expect(dialog).not.toContainText("场文件可用");
  await button(dialog, "重试").click();
  await expect(dialog).toContainText("b4".repeat(32));
  expect(queries).toEqual([["B", 1], ["B", 4], ["B", 1], ["B", 4], ["B", 4]]);
});

test("工况和判定顺序不一致时，采信值按工况号锁定 A，错配的输入摘要不能显示", async ({ page }) => {
  const four = { ...source, condition_id: "four", input_digest: "f".repeat(64) };
  const f = { ...A, source: four, run_id: "F", value: "486.2" };
  const reference = {
    ...item, role: "reference", condition_id: "four", accepted_run_id: "F",
    value: "486.2", margin: "-13.8", verdict: "failed",
  };
  const state = {
    ...view,
    summary: { ...current, items: [...current.items, reference] },
    project: {
      ...view.project,
      items: [{ name: "四孔固定", role: "reference", source: four }, ...view.project.items],
      runs: [B, A, f],
    },
  };
  let invalid = true;
  const queries = await open(page, (id, mode) => {
    const reply = snapshot(id, mode);
    reply.data.input_snapshot = {
      input_digest: invalid ? four.input_digest : source.input_digest,
      geometry: invalid ? "不应显示的四孔记录" : "合成 R04 几何",
      materials: "合成铝材", solver: "合成求解配置", mesh: "八孔合成网格",
      dependencies: [], output_requests: "四阶频率",
    };
    return reply;
  }, state);
  await expect(page.getByRole("row").filter({ hasText: "四孔固定" })).toContainText("486.2 Hz");
  await button(page, "四孔固定").click();
  await expect(page.getByRole("combobox")).toHaveValue("F");
  await page.getByRole("button", { name: /八孔固定采信值 512\.4 Hz/ }).click();
  const dialog = page.getByRole("dialog", { name: "运行 A · 只读快照" });
  await expect(dialog.getByRole("alert")).toContainText("与指定运行、阶次不符");
  await expect(dialog).not.toContainText("四孔记录");
  invalid = false;
  await button(dialog, "重试").click();
  await expect(dialog).toContainText("八孔合成网格");
  await button(dialog, "关闭快照").click();
  await expect(button(page, "八孔固定")).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("combobox")).toHaveValue("B");
  expect(queries).toEqual([["A", 1], ["A", 1]]);
});

test("同一设计修订只更新输入时，旧候选不能混入当前输入的运行列表", async ({ page }) => {
  const newSource = { ...source, input_version: "I02", input_digest: "e".repeat(64) };
  const newRun = { ...A, run_id: "D", source: newSource, value: "517.6" };
  const currentItem = {
    ...item, verdict: "pending", value: null, margin: null, accepted_run_id: null,
    reason: "待采信", candidates: [{ run_id: "D", margin: "17.6" }],
  };
  const updated = { ...summary, items: [currentItem], verdict: "pending", satisfied: 0 };
  const state = {
    revision: 4, summary: updated,
    project: {
      ...view.project, items: [{ name: "八孔固定", role: "required", source: newSource }],
      runs: [newRun, B, A],
      history: [...view.project.history, {
        ...event, revision: 4, action: "change_input", run_id: null, reason: "仅更新输入",
        previous_source: source, new_source: newSource, summary: updated,
      }],
    },
  };
  await open(page, (id, mode) => snapshot(id, mode), state);
  await expect(page.getByRole("combobox")).toHaveValue("D");
  await expect(page.getByRole("combobox").locator("option")).toHaveText(["运行 D"]);
  await expect(page.getByText("R04 · I01 → R04 · I02")).toBeVisible();
  const history = page.getByRole("region", { name: "历史输入的运行" });
  await expect(history.getByRole("button")).toHaveCount(2);
  await expect(history).not.toContainText("迟到");
  await history.getByRole("button", { name: "查看历史运行 A 快照" }).click();
  await expect(page.getByRole("dialog")).toContainText(source.input_digest);
  await button(page, "关闭快照").click();
  await expect(page.getByRole("combobox")).toHaveValue("D");
});
