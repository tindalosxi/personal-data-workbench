# 使用与命令行

## 网页端

- **复用模板**：在首页选模板，填写必填字段并生成。点击「带入上次填写」可以复用历史值，表单会标注来源。
- **管理产出**：在「生成记录」中预览、收藏或下载文档。已生成的文件保存在 `data/outputs/`。
- **整理资料**：把资料放进 `data/inbox/`，在对话中输入「入库」。输入「查 关键词」查看片段和来源路径。
- **配置模型**：在模型设置中填写兼容接口地址、模型和 API Key。配置前请看 [安全策略](../SECURITY.md)。

预览默认显示文字。安装 LibreOffice 后，可以尝试在 Office 文档的预览窗口中打开「看真实版式」。

## 备份和恢复

在「设置 → 数据」创建备份或选择已有备份。恢复前会另存当前数据。恢复以备份中的文件覆盖同名文件，保留后来新增的文件。

备份会包含个人资料、模板和知识库。生成结果 `data/outputs/`、待入库文件 `data/inbox/` 和模型配置需另行保存。备份文件应存放在私人位置。

## 命令行

先按 [快速开始](../README.md#快速开始) 安装依赖。在仓库目录运行：

```powershell
.\.venv\Scripts\python.exe scripts/bootstrap.py
.\.venv\Scripts\python.exe scripts/factory.py list
.\.venv\Scripts\python.exe scripts/factory.py ask 请假条
.\.venv\Scripts\python.exe scripts/ingest.py data/inbox
.\.venv\Scripts\python.exe scripts/find.py 年假
```

为自建模板建立校验基线时，使用 `scripts/factory.py baseline <模板名>`。结构校验的结果应与文件内容的人工核对一起使用。

新编译的 Office 模板只会修改含槽位的文档部件，其他部件按原字节保留。Excel 会对可能溢出的普通文本单元格尝试缩小文字，保留列宽和行高。超长或已有特殊对齐的单元格，以及明显长于示例的 Word、PowerPoint 字段，会提示检查真实版式。原模板中的字体、打印区域和分页设置会影响最终显示。

旧版编译过的模板可使用原始文件重新编译，以获得新版的部件保留和长文本处理。旧版在编译时已丢失的原文结构，不能从生成结果中恢复。

按写作规范生成文档时，可参考 [Word 示例](写作规范示例.md)、[Excel 示例](写作规范-Excel示例.md)、[PowerPoint 示例](写作规范-PPT示例.md) 和 [格式规范字段](格式规范-schema.md)。

## 核对打印版式

安装 LibreOffice 后，可以用同一个渲染器对照原模板和生成件。先装版式检查所需的 PDF 库，再把模板名、生成文件和需要完整显示的文字传入命令。

从网页或桌面端的模板表单生成文档后，点击「对照原件版式」可同时打开两份 PDF。安装可选 PDF 库后，界面会显示页数、关键文字、可匹配文字的位置变化，以及新增的文字重叠提示。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-layout.txt
.\.venv\Scripts\python.exe scripts/factory.py layout-check 对账样本 .\生成件.xlsx --expect-text "鹭岛交付测试"
```

可重复使用 `--expect-text` 核对多个字段。命令报告分页、纸张尺寸、方向、指定文字、位置变化及可能新增的重叠。退出码 `0` 表示已执行的检查通过，`1` 表示需要复核，`2` 表示无法运行检查。位置检查以同一页能唯一匹配的文字为基准。重叠检查针对 PDF 文字框，图表、绘图与文字之间的遮挡请在预览中检查。
