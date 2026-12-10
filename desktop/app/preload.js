// 预加载：只暴露窗口外观与偏好读写的最小接口，不给页面任何 Node 能力
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("desktop", {
  // 主题变化时同步窗口底色
  setTitleBar: (color, symbolColor) =>
    ipcRenderer.send("titlebar:theme", { color, symbolColor }),

  // 界面偏好：端口每次启动不同，localStorage 会丢，所以存到主进程的文件里
  ui: {
    get: () => ipcRenderer.invoke("ui:get"),
    set: (patch) => ipcRenderer.send("ui:set", patch),
  },

  // 桌面偏好：关闭到托盘、开机自启
  app: {
    prefs: () => ipcRenderer.invoke("app:prefs"),
    setPref: (patch) => ipcRenderer.invoke("app:set-pref", patch),
  },

  // 用系统默认程序打开产出文件
  open: (rel) => ipcRenderer.invoke("file:open", rel),
  // 在资源管理器里定位产出文件
  reveal: (rel) => ipcRenderer.invoke("file:reveal", rel),

  // 自绘窗口按钮（最小化 / 最大化 / 关闭）
  windowControls: {
    min: () => ipcRenderer.send("win:min"),
    max: () => ipcRenderer.send("win:max"),
    close: () => ipcRenderer.send("win:close"),
    onState: (cb) => ipcRenderer.on("win:state", (_e, isMax) => cb(isMax)),
  },
});
