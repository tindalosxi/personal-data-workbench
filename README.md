# 个人数据中枢 · Personal Data Workbench

[![CI](https://github.com/tindalosxi/personal-data-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/tindalosxi/personal-data-workbench/actions/workflows/ci.yml)
[![MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

在本机整理和检索个人资料，复用常用格式，生成 Word、Excel 和 PowerPoint 文档。内置请假条、周报、报销单和项目汇报四种模板。

> A local workspace for organizing knowledge, reusing templates, and generating Office documents.

## 快速开始

准备 Windows 10/11 和 Python 3.11。在 PowerShell 中运行：

```powershell
git clone https://github.com/tindalosxi/personal-data-workbench.git
cd personal-data-workbench
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe agent/server.py
```

浏览器会打开 `http://127.0.0.1:8765`。选「请假条」→「填入示例」→「生成文档」，然后查看校验结果、预览文字或下载。也可以输入「查 年假」试用知识库检索。

## 功能截图

以下画面用的是内置示例。模板生成和知识库检索都可以离线使用。

| 填写模板并生成 | 本地知识检索 |
| --- | --- |
| ![使用示例值生成并校验文档](docs/screenshots/templates.png) | ![检索示例休假制度](docs/screenshots/knowledge-search.png) |

![生成的请假条文字预览](docs/screenshots/document-preview.png)

## 数据和能力边界

- 模板、知识库、配置和生成结果保存在 `data/`。首次启动会用 `seed/` 补齐示例。备份和恢复在「设置 → 数据」。
- 结构校验覆盖支持的版式项，例如字体、表格结构和幻灯片占位符。文字预览适合核对内容，检查完整排版时请打开原文件。
- 扫描件和带宏文档不在内置流程的支持范围内。复杂报表和自由排版演示稿需要人工复核。
- 在设置中接入模型后，对话可能把任务相关内容发送到所选模型接口。相关说明见 [安全策略](SECURITY.md)。

[使用与命令行](docs/usage.md) · [桌面版](docs/desktop.md) · [贡献指南](CONTRIBUTING.md) · [更新日志](CHANGELOG.md)
