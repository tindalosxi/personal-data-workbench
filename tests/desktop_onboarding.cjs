const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { _electron: electron } = require("playwright");

async function main() {
  const root = process.env.DOC_FACTORY_DESKTOP_TEST_ROOT
    || path.resolve(__dirname, "../desktop/dist/DocFactoryAgent");
  assert.equal(fs.existsSync(path.join(root, "data")), false, "分发目录应从空白数据启动");
  const executablePath = path.join(root, "desktop/runtime/DocFactoryAgent.exe");
  const app = await electron.launch({ executablePath, args: [], cwd: root, timeout: 30000 });
  try {
    const window = await app.firstWindow();
    const picker = window.getByRole("group", { name: "选择模板" });
    await picker.getByRole("button", { name: "请假条", exact: true }).click({ timeout: 30000 });
    const form = window.locator(".template-form");
    await form.getByRole("button", { name: "填入示例" }).click();
    await form.getByRole("button", { name: "生成文档" }).click();
    await form.getByRole("status").getByText("已生成，结构校验通过", { exact: true }).waitFor();
    await form.getByRole("button", { name: "查看文字预览" }).click();
    await window.locator("#preview-modal").getByText(/请假条.*\.docx/).waitFor();
    if (process.env.DOC_FACTORY_TEST_LAYOUT === "1") {
      await window.locator("#preview-close").click();
      await form.getByRole("button", { name: "对照原件版式" }).click();
      for (const title of ["模板原件", "生成件"]) {
        const image = window.getByRole("img", { name: title + "，第 1 页" });
        await image.waitFor();
        await image.evaluate(element => element.decode());
        assert.ok(await image.evaluate(element => element.naturalWidth > 0));
      }
    }
    console.log("官方 Electron 桌面包已启动并完成首次文档生成、校验和预览");
  } finally {
    await app.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
