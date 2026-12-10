// 大文件分片上传：8.6MB 文件走 chunk 接口
const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require("playwright");

(async () => {
  const big = path.join(os.tmpdir(), "大文件测试.txt");
  if (!fs.existsSync(big)) fs.writeFileSync(big, "测试内容行\n".repeat(600000), "utf8");
  const sizeMB = (fs.statSync(big).size / 1048576).toFixed(1);

  const b = await chromium.launch({
    executablePath: "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    headless: true,
  });
  const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const errs = [];
  const posts = [];
  p.on("pageerror", (e) => errs.push(String(e)));
  p.on("request", (r) => {
    if (r.url().includes("/api/upload")) posts.push(r.url().split("/api/")[1]);
  });
  await p.goto("http://127.0.0.1:8765/", { waitUntil: "networkidle" });
  await p.setInputFiles("#file-input", [big]);
  await p.waitForTimeout(12000);
  const pending = await p.evaluate(() => ({
    text: document.querySelector("#pending")?.innerText?.slice(0, 100),
    hidden: document.querySelector("#pending")?.hidden,
    items: document.querySelectorAll("#pending .p-item, #pending .pi, #pending > *").length,
  }));
  console.log(JSON.stringify({ sizeMB, requests: posts, pending, errs: errs.slice(0, 3) }));
  await b.close();
})();
