// 并发与中断：同一会话同时发两条 / 中途断开
const { chromium } = require("playwright");

(async () => {
  const b = await chromium.launch({
    executablePath: "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    headless: true,
  });
  const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
  await p.goto("http://127.0.0.1:8765/", { waitUntil: "networkidle" });

  // 并发两条
  const res = await p.evaluate(async () => {
    const body = (msg) => JSON.stringify({ session_id: "", message: msg });
    const run = (msg) => fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: body(msg) })
      .then(async (r) => {
        const t = await r.text();
        return { status: r.status, len: t.length, done: t.includes('"done"') };
      }).catch((e) => ({ status: 0, err: String(e) }));
    return Promise.all([run("用一句话说明什么是模板"), run("用一句话说明什么是收藏夹")]);
  });

  // 中断：读完前几帧就 abort
  const aborted = await p.evaluate(async () => {
    const ctrl = new AbortController();
    const r = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: "", message: "写一段长一点的话，越多越好" }),
      signal: ctrl.signal,
    });
    const reader = r.body.getReader();
    await reader.read();
    ctrl.abort();
    return "aborted";
  });
  await p.waitForTimeout(1500);

  // 中断后服务还能用吗
  const alive = await p.evaluate(async () => {
    const r = await fetch("/api/state").then((x) => x.json()).catch(() => null);
    return !!r && r.online !== undefined;
  });

  console.log(JSON.stringify({ res, aborted, alive }));
  await b.close();
})();
