const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const fs = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { chromium } = require("playwright");

const root = path.resolve(__dirname, "..");

async function waitForAddress(server, readOutput) {
  for (let i = 0; i < 100; i++) {
    const output = readOutput();
    if (server.exitCode !== null || server.signalCode !== null) break;
    const address = /已启动：(http:\/\/127\.0\.0\.1:\d+)/.exec(output);
    if (address) return address[1];
    await delay(250);
  }
  throw new Error("测试服务未启动\n" + readOutput());
}

async function main() {
  const workspace = await fs.mkdtemp(path.join(os.tmpdir(), "data-workbench-test-"));
  let server;
  let browser;
  let output = "";
  try {
    for (const directory of ["agent", "scripts", "seed"]) {
      await fs.cp(path.join(root, directory), path.join(workspace, directory), { recursive: true });
    }
    server = spawn(process.env.DOC_FACTORY_TEST_PYTHON || "python",
      ["-u", "agent/server.py", "--port", "0", "--no-browser"], {
        cwd: workspace,
        env: { ...process.env, PYTHONUTF8: "1" },
        stdio: ["ignore", "pipe", "pipe"],
        windowsHide: true,
      });
    server.on("error", error => { output += error.message; });
    for (const stream of [server.stdout, server.stderr]) {
      stream.setEncoding("utf8");
      stream.on("data", chunk => { output += chunk; });
    }
    const address = await waitForAddress(server, () => output);
    const channel = process.env.DOC_FACTORY_TEST_BROWSER || undefined;
    browser = await chromium.launch({ channel });
    const page = await browser.newPage({ acceptDownloads: true });
    const pageErrors = [];
    page.on("pageerror", error => pageErrors.push(error.message));
    await page.goto(address);

    const picker = page.getByRole("group", { name: "选择模板" });
    const form = page.locator(".template-form");
    await picker.getByRole("button", { name: "请假条", exact: true }).click();
    await form.getByRole("heading", { name: "请假条" }).waitFor();
    assert.equal(await form.locator("input[name='姓名']").inputValue(), "");
    await form.getByRole("button", { name: "填入示例" }).click();
    const name = await form.locator("input[name='姓名']").inputValue();
    assert.ok(name, "示例应填入姓名");
    await form.getByRole("button", { name: "生成文档" }).click();
    const result = form.getByRole("status");
    await result.getByText("已生成，结构校验通过", { exact: true }).waitFor();
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      result.getByRole("link", { name: "下载文件" }).click(),
    ]);
    assert.match(download.suggestedFilename(), /\.docx$/);
    const bytes = await fs.readFile(await download.path());
    assert.equal(bytes.subarray(0, 4).toString("hex"), "504b0304");

    await result.getByRole("button", { name: "查看文字预览" }).click();
    const preview = page.getByRole("dialog").filter({ visible: true });
    await preview.getByText(name, { exact: false }).first().waitFor();
    await page.locator("#preview-close").click();

    if (process.env.DOC_FACTORY_TEST_LAYOUT === "1") {
      const [response] = await Promise.all([
        page.waitForResponse(response => response.url().endsWith("/api/templates/layout")),
        result.getByRole("button", { name: "对照原件版式" }).click(),
      ]);
      const comparison = await response.json();
      assert.ok(comparison.report, comparison.error || comparison.review_error);
      assert.equal(comparison.report.original_pages, comparison.report.generated_pages);
      for (const title of ["模板原件", "生成件"]) {
        const image = preview.getByRole("img", { name: title + "，第 1 页" });
        await image.waitFor();
        await image.evaluate(element => element.decode());
        assert.ok(await image.evaluate(element => element.naturalWidth > 0));
      }
      for (const url of [comparison.source_url, comparison.target_url]) {
        const pdf = await page.request.get(address + url);
        assert.ok(pdf.ok());
        assert.equal((await pdf.body()).subarray(0, 5).toString(), "%PDF-");
      }
      await page.screenshot({ path: path.join(workspace, "layout-comparison.png") });
      await page.locator("#preview-close").click();
    }

    await picker.getByRole("button", { name: "请假条", exact: true }).click();
    await form.getByRole("button", { name: "带入上次填写" }).waitFor();
    assert.equal(await form.locator("input[name='姓名']").inputValue(), "");
    await form.getByRole("button", { name: "带入上次填写" }).click();
    assert.equal(await form.locator("input[name='姓名']").inputValue(), name);
    assert.deepEqual(pageErrors, []);
    console.log("全新安装的离线模板流程通过：生成、校验、下载、预览和主动复用");
  } catch (error) {
    console.error(output);
    throw error;
  } finally {
    await browser?.close();
    if (server?.pid && server.exitCode === null && server.signalCode === null) {
      const closed = once(server, "close");
      server.kill();
      await closed;
    }
    await fs.rm(workspace, { recursive: true, force: true, maxRetries: 2 });
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
