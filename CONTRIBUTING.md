# 贡献指南

## 环境

- Windows 10/11
- Python 3.11（CI 使用的版本）
- 运行浏览器测试需要 Node.js 22
- 运行桌面窗口需要 Electron
- 可选：LibreOffice（只在 docx→PDF 预览时需要）

## 本地跑起来

```powershell
python -m pip install -r requirements.txt
python scripts/bootstrap.py     # 第一次：把 seed/ 拷到 data/
python agent/server.py          # 起界面 http://127.0.0.1:8765
python tests/run_all.py         # 三套回归
```

## 提交前必做

1. `python tests/run_all.py` 全绿（模板 11 + 格式 24 + Office 24）
2. `python tests/backend_audit.py` 完成后端流程检查
3. 改动网页流程后，运行浏览器测试

```powershell
npm install --no-save --no-package-lock playwright@1.64.1
npx playwright install chromium --only-shell
$env:DOC_FACTORY_TEST_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
node tests/web_onboarding.cjs
```

项目结构和扩展入口见 [开发与扩展](docs/development.md)。

## 代码约定

- 新增 Python 依赖时，请在 PR 里说明原因并更新 `requirements.txt`。
- 中文注释、中文报错信息；报错要写"怎么修"，不只写"哪里错"。
- 路径一律用 `Path`，不要写死绝对路径（仓库要能在任意目录跑）。
- 用户数据只进 `data/`，代码里不出现真实姓名、单位、证件号、key。

## 不要提交

`data/`、`backups/`、`logs/`、`scratch/`、`desktop/runtime/`、`desktop/dist/` 都已在 `.gitignore` 里。
如果你要加示例数据，放 `seed/`，并且**必须是脱敏的空白模板**。

## 提 PR

- 一个 PR 做一件事，标题写清楚改了什么
- 涉及行为变化（比如新的工具、改了返回格式）请同步更新 `README.md` 和 `AGENTS.md`
- 修 bug 请补一条能复现的测试，加进 `tests/`
