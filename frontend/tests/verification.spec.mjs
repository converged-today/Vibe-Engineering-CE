import { expect, test } from "@playwright/test";

test("R04 安装模态的采信、重评与工况隔离", async ({ page }) => {
  const rate = page.getByTestId("rate");
  const eight = page.getByRole("row").filter({ hasText: "八孔固定" });
  const four = page.getByRole("row").filter({ hasText: "四孔固定" });
  const runs = page.getByRole("combobox", { name: "查看运行" });
  const dialog = page.getByRole("dialog");
  const click = (name) => page.getByRole("button", { name, exact: true }).click();

  async function preview(limit) {
    await click("修改下限");
    await dialog.getByLabel("频率下限 (Hz)").fill(limit);
    await click("预览判定");
    await expect(dialog).toContainText(`预览 · 下限 ${limit} Hz`);
    await expect(dialog).toContainText("运行 A");
  }

  await test.step("只有候选时正式值留空，确认采信后通过", async () => {
    await page.goto("/tests/verification/");
    await page.getByRole("button", { name: "验证", exact: true }).click();
    await expect(rate).toHaveText("0 / 1");
    await expect(eight.getByRole("cell")).toHaveText(["八孔固定", "必验", "—", "—", "待采信"]);
    await expect(runs).toHaveValue("A");
    await click("采信一阶频率");
    await expect(dialog).toContainText("512.4 Hz");
    await click("确认采信");
    await expect(rate).toHaveText("1 / 1");
    await expect(eight).toContainText("+12.4 Hz");
  });

  await test.step("取消预览不写入，应用 520 Hz 后仍引用 A", async () => {
    await preview("520");
    await expect(dialog).toContainText("−7.6 Hz");
    await click("取消");
    await page.reload();
    await page.getByRole("button", { name: "验证", exact: true }).click();
    await expect(rate).toHaveText("1 / 1");
    await expect(page.getByText("判据 v1", { exact: true })).toBeVisible();
    await preview("520");
    await click("确认修改");
    await expect(rate).toHaveText("0 / 1");
    await page.reload();
    await page.getByRole("button", { name: "验证", exact: true }).click();
    await expect(eight).toContainText("−7.6 Hz");
    await expect(runs.locator("option")).toHaveText(["运行 A"]);
    await click("全部记录 (2)");
    const history = dialog.getByRole("article");
    await expect(history).toHaveCount(2);
    await expect(history.first()).toContainText("判据 v2");
    await expect(history.first()).toContainText("运行 A");
    await expect(history.first()).toContainText("−7.6 Hz");
    await expect(history.last()).toContainText("判据 v1");
    await expect(history.last()).toContainText("+12.4 Hz");
    await click("关闭");
    await preview("500");
    await click("确认修改");
    await expect(rate).toHaveText("1 / 1");
  });

  await test.step("相反候选阻断通过，退回后仍使用原采信", async () => {
    await click("追加合成运行");
    await dialog.getByLabel("新运行编号").fill("B");
    await dialog.getByLabel("合成一阶频率 (Hz)").fill("498.6");
    await click("确认");
    await expect(runs).toHaveValue("B");
    await expect(rate).toHaveText("0 / 1");
    await expect(eight).toContainText("待复核");
    await expect(eight).toContainText("512.4 Hz");
    await click("退回");
    await dialog.getByLabel("复核理由").fill("保留已核对的运行 A，退回 B 补查。");
    await click("确认退回");
    await expect(rate).toHaveText("1 / 1");
    await expect(runs).toHaveValue("A");
  });

  await test.step("四孔从参考转为必验，八孔采信保持不变", async () => {
    await click("四孔固定");
    await expect(runs).toHaveValue("F");
    await expect(four).toContainText("参考");
    await click("设为必验");
    await click("确认");
    await expect(rate).toHaveText("0 / 1");
    await expect(four).toContainText("待采信");
    await click("采信一阶频率");
    await click("确认采信");
    await expect(four).toContainText("−13.8 Hz");
    await expect(eight).toContainText("+12.4 Hz");
    await expect(rate).toHaveText("0 / 1");
    await click("设为参考");
    await click("确认");
    await expect(rate).toHaveText("1 / 1");
    await expect(four).toContainText("未达标");
  });
});
