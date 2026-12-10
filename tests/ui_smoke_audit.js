// 收尾冒烟：四个面板 + 附件上传 + 无报错
const { chromium } = require("playwright");

(async () => {
  const b = await chromium.launch({
    executablePath: "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    headless: true,
  });
  const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = [];
  p.on("pageerror", (e) => errs.push(String(e)));
  await p.goto("http://127.0.0.1:8765/", { waitUntil: "networkidle" });

  const opened = {};
  for (const [name, sel, panel] of [
    ["settings", "#open-settings-2", "#settings-modal"],
    ["outputs", "#open-outputs", "#outputs-modal"],
    ["favorites", "#open-favorites", "#fav-modal"],
    ["model", "#model-chip", "#model-pop"],
  ]) {
    await p.click(sel);
    await p.waitForTimeout(500);
    opened[name] = await p.evaluate((s) => !document.querySelector(s).hidden, panel);
    await p.keyboard.press("Escape");
    await p.waitForTimeout(200);
  }

  // 小文件单传
  const fs = require("fs");
  const os = require("os");
  const path = require("path");
  const small = path.join(os.tmpdir(), "冒烟附件.md");
  fs.writeFileSync(small, "# 冒烟\n测试内容\n", "utf8");
  await p.setInputFiles("#file-input", [small]);
  await p.waitForTimeout(2500);
  const uploaded = await p.evaluate(() => document.querySelector("#pending")?.innerText?.slice(0, 60));

  console.log(JSON.stringify({ opened, uploaded, errs: errs.slice(0, 3) }));
  await b.close();
})();
