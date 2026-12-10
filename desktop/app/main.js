// 文档工厂 Agent · 桌面窗口（复用 Electron 运行时）
//
// 职责：起本地 Python 服务 → 开窗口 → 退出时收掉服务。
// 注意：本程序是从 DSH 的 Electron 复制出来的，必须用独立 userData，
// 否则会和 DSH 共用 profile、抢单实例锁，表现为"启动即退出"。
const { app, BrowserWindow, shell, Menu, nativeTheme, ipcMain, Tray, nativeImage } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const net = require("net");
const fs = require("fs");
const path = require("path");

const FIXED_PORT = Number(process.env.DOC_FACTORY_PORT || 0);
let PORT = FIXED_PORT;
const ROOT = process.env.DOC_FACTORY_ROOT || path.resolve(__dirname, "..", "..", "..", "..");
const SERVER = path.join(ROOT, "agent", "server.py");
const LOGDIR = path.join(ROOT, "data", "agent");
const LOG = path.join(LOGDIR, "desktop-server.log");
const MAINLOG = path.join(LOGDIR, "desktop-main.log");

try { fs.mkdirSync(LOGDIR, { recursive: true }); } catch {}

function log(msg) {
  try {
    fs.appendFileSync(MAINLOG, `[${new Date().toISOString()}] ${msg}\n`);
  } catch {}
}

process.on("uncaughtException", (err) => {
  log("uncaught: " + (err && err.stack ? err.stack : err));
});
process.on("unhandledRejection", (err) => {
  log("unhandledRejection: " + (err && err.stack ? err.stack : err));
});

// 独立 profile：不跟 DSH 抢锁
const PROFILE = path.join(LOGDIR, "desktop-profile");
try { fs.mkdirSync(PROFILE, { recursive: true }); } catch {}
app.setPath("userData", PROFILE);
app.setPath("sessionData", PROFILE);

let win = null;
let serverProc = null;

function pythonPath() {
  if (process.env.DOC_FACTORY_PYTHON) return process.env.DOC_FACTORY_PYTHON;
  return process.env.USERPROFILE
    ? path.join(process.env.USERPROFILE, ".dsh", "dsh-runtimes", "dsh-primary-runtime",
                "dependencies", "python", "python.exe")
    : "python";
}

function freePort() {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", () => resolve(0));
    srv.listen(0, "127.0.0.1", () => {
      const p = srv.address().port;
      srv.close(() => resolve(p));
    });
  });
}

function probe(timeoutMs = 1200) {
  // 端口上已经有本项目的服务就直接复用，避免多开时抢占
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port: PORT, path: "/api/state", timeout: timeoutMs },
      (res) => {
        let body = "";
        res.on("data", (c) => (body += c));
        res.on("end", () => resolve(res.statusCode === 200 && body.includes("templates")));
      });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

function startServer() {
  try { fs.mkdirSync(LOGDIR, { recursive: true }); } catch {}
  const out = fs.openSync(LOG, "a");
  const py = pythonPath();
  log(`spawn server: ${py} ${SERVER} --port ${PORT}`);
  serverProc = spawn(py, [SERVER, "--port", String(PORT), "--no-browser"], {
    cwd: ROOT,
    windowsHide: true,
    stdio: ["ignore", out, out],
    env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  });
  serverProc.on("error", (e) => log("server spawn error: " + e.message));
  serverProc.on("exit", (code) => log("server exited: " + code));
}

function waitForServer(timeoutMs = 25000) {
  const started = Date.now();
  return new Promise((resolve) => {
    const tick = async () => {
      if (await probe()) return resolve(true);
      if (Date.now() - started > timeoutMs) return resolve(false);
      setTimeout(tick, 400);
    };
    tick();
  });
}

function stopServer() {
  if (!serverProc || serverProc.killed) return;
  try {
    if (process.platform === "win32") {
      spawn("taskkill", ["/PID", String(serverProc.pid), "/T", "/F"], { windowsHide: true });
    } else {
      serverProc.kill("SIGTERM");
    }
    log("server stopped");
  } catch (e) {
    log("stopServer error: " + e.message);
  }
  serverProc = null;
}

const WINSTATE = path.join(LOGDIR, "window-state.json");

function loadWindowState() {
  try {
    const s = JSON.parse(fs.readFileSync(WINSTATE, "utf8"));
    if (typeof s.width === "number" && s.width >= 980) return s;
  } catch {}
  return { width: 1440, height: 920, maximized: false };
}

function saveWindowState() {
  if (!win) return;
  try {
    const b = win.getNormalBounds ? win.getNormalBounds() : win.getBounds();
    fs.writeFileSync(WINSTATE, JSON.stringify({
      x: b.x, y: b.y, width: b.width, height: b.height,
      maximized: win.isMaximized(),
    }), "utf8");
  } catch (e) {
    log("save window state failed: " + e.message);
  }
}

async function createWindow() {
  log("createWindow");
  const iconPath = path.join(__dirname, "icon.png");
  const st = loadWindowState();
  win = new BrowserWindow({
    width: st.width,
    height: st.height,
    x: typeof st.x === "number" ? st.x : undefined,
    y: typeof st.y === "number" ? st.y : undefined,
    minWidth: 980,
    minHeight: 640,
    title: "文档工厂 Agent",
    backgroundColor: "#151517",
    autoHideMenuBar: true,
    show: false,
    icon: fs.existsSync(iconPath) ? iconPath : undefined,
    // 标题栏跟界面同色：隐藏系统标题栏，用 overlay 保留原生窗口按钮
    titleBarStyle: "hidden",
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      spellcheck: false,
      preload: path.join(__dirname, "preload.js"),
    },
  });

  // 原生「编辑」菜单：即使不显示菜单栏，撤销/重做/剪切/复制/粘贴/全选 的加速键也生效
  const menu = Menu.buildFromTemplate([
    {
      label: "编辑",
      submenu: [
        { role: "undo", label: "撤销" },
        { role: "redo", label: "重做" },
        { type: "separator" },
        { role: "cut", label: "剪切" },
        { role: "copy", label: "复制" },
        { role: "paste", label: "粘贴" },
        { role: "delete", label: "删除" },
        { type: "separator" },
        { role: "selectAll", label: "全选" },
      ],
    },
    {
      label: "视图",
      submenu: [
        { role: "reload", label: "刷新" },
        { role: "toggleDevTools", label: "开发者工具" },
        { type: "separator" },
        { role: "resetZoom", label: "实际大小" },
        { role: "zoomIn", label: "放大" },
        { role: "zoomOut", label: "缩小" },
        { type: "separator" },
        { role: "togglefullscreen", label: "全屏" },
      ],
    },
    {
      label: "窗口",
      submenu: [
        { role: "minimize", label: "最小化" },
        { role: "close", label: "关闭" },
      ],
    },
  ]);
  Menu.setApplicationMenu(menu);
  win.setMenuBarVisibility(false);
  win.once("ready-to-show", () => {
    log("ready-to-show");
    if (st.maximized) win.maximize();
    win.show();
  });
  win.on("maximize", () => win.webContents.send("win:state", true));
  win.on("unmaximize", () => win.webContents.send("win:state", false));
  win.on("close", (e) => {
    saveWindowState();
    if (!app.isQuitting && tray && trayPrefs().closeToTray) {
      e.preventDefault();
      win.hide();
      log("close -> hide to tray");
      return;
    }
    log("close requested");
  });
  win.on("closed", () => { log("window closed"); win = null; });
  // F5 / Ctrl+R 刷新界面（改完样式不用重启整个窗口）
  win.webContents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    const k = (input.key || "").toLowerCase();
    if (k === "f5" || (input.control && k === "r")) {
      win.webContents.reload();
      event.preventDefault();
    }
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("did-fail-load", (_e, code, desc) => log(`did-fail-load ${code} ${desc}`));

  const ok = await waitForServer();
  log("server ready: " + ok);
  if (!ok) {
    await win.loadURL("data:text/html;charset=utf-8," + encodeURIComponent(
      `<body style="background:#151517;color:#e9e9ea;font-family:Segoe UI,Microsoft YaHei;padding:40px;line-height:1.8">
         <h2>界面服务没起来</h2>
         <p>127.0.0.1:${PORT} 无响应。日志：<code>${LOG}</code></p>
         <p>常见原因：Python 路径不对。可设置环境变量 <code>DOC_FACTORY_PYTHON</code> 指向 python.exe。</p>
       </body>`));
    return;
  }
  // 启动时先把标题栏调成上次保存的主题，避免浅色主题下先黑一下再变白
  const bootTheme = readUiState().theme === "light" ? "light" : "dark";
  applyOverlay(bootTheme);
  const bootUrl = process.env.DOC_FACTORY_URL || `http://127.0.0.1:${PORT}`;
  await win.loadURL(bootUrl + (bootUrl.includes("?") ? "&" : "?") + "theme=" + bootTheme);
  log("loaded");

  // 每次加载完都补一次桌面壳标记（刷新后 class 会丢）
  const markDesktop = () => win.webContents
    .executeJavaScript("document.documentElement.classList.add('desktop')")
    .catch((e) => log("inject desktop class failed: " + e.message));
  markDesktop();
  win.webContents.on("did-finish-load", markDesktop);

}

// 单实例：重复双击只聚焦已有窗口（userData 已独立，不会再跟 DSH 抢锁）
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.show();
      win.focus();
      // 再次双击启动器 = 想看最新界面：重载一次，否则会一直停在旧样式
      win.webContents.reload();
    }
  });
}

app.whenReady().then(async () => {
  log("app ready");
  nativeTheme.themeSource = "dark";   // 原生菜单/对话框也走深色
  app.setAppUserModelId("com.local.docfactory");
  if (!PORT) {
    PORT = (await freePort()) || 8765;
    log("picked free port: " + PORT);
  }
  if (await probe()) {
    log("reuse existing server");
  } else {
    startServer();
  }
  await createWindow();
  buildTray();
  if (trayPrefs().autoStart) applyAutoStart(true);
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
}).catch((e) => log("whenReady failed: " + (e && e.stack)));

// 界面偏好（主题、上次会话）：端口每次不同，localStorage 会随 origin 失效，所以存文件
const UI_STATE = path.join(LOGDIR, "ui-state.json");

function readUiState() {
  try {
    return JSON.parse(fs.readFileSync(UI_STATE, "utf8").replace(/^\uFEFF/, "")) || {};
  } catch {
    return {};
  }
}

function writeUiState(patch) {
  const cur = readUiState();
  const next = { ...cur, ...(patch || {}) };
  try {
    fs.writeFileSync(UI_STATE, JSON.stringify(next, null, 2), "utf8");
  } catch (err) {
    log("write ui-state failed: " + err.message);
  }
  return next;
}

function applyOverlay(theme) {
  if (!win) return;
  const light = theme === "light";
  const color = light ? "#f3f3f4" : "#1d1d1f";
  const symbolColor = light ? "#4a4a51" : "#c9c9cf";
  try {
    if (typeof win.setBackgroundColor === "function") {
      win.setBackgroundColor(color);
    }
    log("titlebar theme -> " + color);
  } catch (err) {
    log("titlebar theme failed: " + err.message);
  }
}

ipcMain.on("win:min", () => { if (win) win.minimize(); });
ipcMain.on("win:max", () => {
  if (!win) return;
  if (win.isMaximized()) win.unmaximize();
  else win.maximize();
});
ipcMain.on("win:close", () => { if (win) win.close(); });

ipcMain.handle("ui:get", () => readUiState());
ipcMain.handle("file:open", async (_e, rel) => {
  try {
    const target = path.resolve(process.cwd(), String(rel || ""));
    if (!target.startsWith(process.cwd()) || !fs.existsSync(target)) return false;
    const err = await shell.openPath(target);
    if (err) log("open failed: " + err);
    return !err;
  } catch (err) {
    log("open failed: " + err.message);
    return false;
  }
});
ipcMain.handle("file:reveal", (_e, rel) => {
  try {
    const target = path.resolve(process.cwd(), String(rel || ""));
    if (!target.startsWith(process.cwd())) return false;
    if (!fs.existsSync(target)) return false;
    shell.showItemInFolder(target);
    return true;
  } catch (err) {
    log("reveal failed: " + err.message);
    return false;
  }
});
ipcMain.on("ui:set", (_e, patch) => {
  const next = writeUiState(patch);
  if (patch && patch.theme) applyOverlay(patch.theme);
  return next;
});

// 主题联动：渲染进程切深浅色时，同步系统标题栏（窗口按钮区）颜色
ipcMain.on("titlebar:theme", (_e, payload) => {
  if (!win || !payload) return;
  const color = String(payload.color || "#1d1d1f");
  const symbolColor = String(payload.symbolColor || "#c9c9cf");
  try {
    if (typeof win.setBackgroundColor === "function") {
      win.setBackgroundColor(color);
    }
    log("titlebar theme -> " + color);
  } catch (err) {
    log("titlebar theme failed: " + err.message);
  }
});

app.on("before-quit", () => { app.isQuitting = true; log("before-quit"); });
app.on("window-all-closed", () => {
  log("window-all-closed");
  if (!trayPrefs().closeToTray) app.quit();
});
app.on("quit", stopServer);

// ---------------------------------------------------------------- 托盘
let tray = null;

function trayPrefs() {
  const s = readUiState();
  return { closeToTray: s.closeToTray !== false, autoStart: !!s.autoStart };
}

function applyAutoStart(on) {
  try {
    app.setLoginItemSettings({ openAtLogin: !!on, path: process.execPath });
  } catch (err) {
    log("setLoginItemSettings failed: " + err.message);
  }
}

function showWindow() {
  if (!win) return createWindow();
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function buildTray() {
  if (tray) return;
  try {
    const iconPath = path.join(__dirname, "icon.png");
    let image = nativeImage.createFromPath(iconPath);
    if (image.isEmpty()) image = nativeImage.createEmpty();
    tray = new Tray(image.resize({ width: 16, height: 16 }));
  } catch (err) {
    log("tray create failed: " + err.message);
    tray = null;
    return;
  }
  tray.setToolTip("文档工厂 Agent");
  const refresh = () => {
    const p = trayPrefs();
    tray.setContextMenu(Menu.buildFromTemplate([
      { label: "显示窗口", click: showWindow },
      { label: "新建会话", click: () => { showWindow(); win && win.webContents.reload(); } },
      { type: "separator" },
      {
        label: "关闭窗口时最小化到托盘",
        type: "checkbox",
        checked: p.closeToTray,
        click: (item) => {
          writeUiState({ closeToTray: item.checked });
          refresh();
        },
      },
      {
        label: "开机自启",
        type: "checkbox",
        checked: p.autoStart,
        click: (item) => {
          writeUiState({ autoStart: item.checked });
          applyAutoStart(item.checked);
          refresh();
        },
      },
      { type: "separator" },
      { label: "退出", click: () => { app.isQuitting = true; app.quit(); } },
    ]));
  };
  refresh();
  tray.on("click", () => {
    if (win && win.isVisible() && !win.isMinimized()) win.hide();
    else showWindow();
  });
  tray.on("double-click", showWindow);
}

ipcMain.handle("app:prefs", () => trayPrefs());
ipcMain.handle("app:set-pref", (_e, patch) => {
  const next = writeUiState(patch || {});
  if (patch && "autoStart" in patch) applyAutoStart(!!patch.autoStart);
  if (tray) buildTray();
  return { closeToTray: next.closeToTray !== false, autoStart: !!next.autoStart };
});
process.on("exit", stopServer);
