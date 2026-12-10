# Windows 桌面版

桌面窗口需要 Electron 运行时和装好项目依赖的 Python。网页端的安装方式见 [快速开始](../README.md#快速开始)。

解压 Windows Electron 运行时后，在仓库目录设置下面两个路径。把 Electron 路径改为实际包含 `electron.exe` 的目录：

```powershell
$env:ELECTRON_HOME = 'C:\path\to\electron'
$env:DOC_FACTORY_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $env:DOC_FACTORY_PYTHON desktop/package.py
.\desktop\runtime\DocFactoryAgent.exe
```

桌面窗口使用同一套本地文档和知识库。托盘、窗口布局及日志保存在 `data/agent/`。退出后可从网页端继续使用同一目录的数据。

维护桌面界面时，运行 `python desktop/package.py --sync` 同步 Electron 外壳文件。排查启动问题可看 `data/agent/desktop-main.log` 和 `data/agent/desktop-server.log`。

使用分发目录的「安装.cmd」可以安装或更新程序，更新前请从托盘退出。卸载会移除应用文件和快捷方式，生成文件、模板和其他本地数据仍保留在安装目录下的 `data/`。
