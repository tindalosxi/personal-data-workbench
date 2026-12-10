# 个人数据中枢 · Personal Data Workbench

[![CI](https://github.com/tindalosxi/personal-data-workbench/actions/workflows/ci.yml/badge.svg)](https://github.com/tindalosxi/personal-data-workbench/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

在本机整理和检索个人资料，把常用的 Word、Excel 和 PowerPoint 文档做成模板。下次填入新内容，就能按原模板的版式生成文档。知识库、模板和生成结果保存在本机 `data/`。

> A local workspace for organizing knowledge, reusing templates, and generating Office documents.

| 你可能关心 | 答案 |
|---|---|
| 要装什么 | Windows 10/11、Python 3.9+ 和 [Office 文档依赖](requirements.txt)；桌面版还需要 Electron 运行时 |
| 数据在哪 | `data/`：模板、知识库、用户档案、产出物；`备份/恢复` 在界面「设置 → 数据」里 |
| 会不会联网 | 只有你配了模型接口才会，且只发给该接口；模板生成、校验、检索全在本机 |
| 能不能商用 | MIT，见 [LICENSE](LICENSE) |

文档：[更新日志](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [安全策略](SECURITY.md)

---

## 快速开始（3 步）

```powershell
# 1. 克隆（或直接下载 ZIP 解压）
git clone https://github.com/tindalosxi/personal-data-workbench.git
cd personal-data-workbench

# 2. 安装依赖并起界面
python -m pip install -r requirements.txt
python agent/server.py
#   浏览器会自动打开 http://127.0.0.1:8765

# 3. 想用桌面窗口
python desktop/package.py
双击 启动桌面版.cmd
```

首次运行会把 `seed/` 里的示例模板与空白档案拷进 `data/`（已有的文件不会被覆盖）。
配模型：右上角齿轮 → 模型 → 填地址和 key → 保存前会自动校验。

## 功能截图

以下截图来自未配置模型的本地模式，使用内置示例资料和虚构的请假信息。

| 模板列表 | 本地知识检索 |
| --- | --- |
| ![查看四种内置模板](docs/screenshots/templates.png) | ![检索示例休假制度](docs/screenshots/knowledge-search.png) |

生成请假条后，可以在历史记录中打开 Word 文档的文字预览。

![请假条文字预览](docs/screenshots/document-preview.png)

---

## 能力边界（先知道做不到什么）

| 文档类型 | 保真度 | 说明 |
|---|---|---|
| 纯文字 + 简单表格（请假条、通知、合同、周报） | 高 | 原位替换，基本零损耗 |
| 带页眉 logo、页脚页码、多级编号 | 中高 | 能保；换 logo 需单独处理 |
| 多栏排版、图文混排、文本框 | 中 | 结构能保，图文位置要人工核 |
| 复杂 Excel（合并单元格、条件格式、冻结窗格） | 中高 | 只填值不重建就能保 |
| Excel 带图表 / 数据透视 | 中低 | 数据能进，图表得模板自带 |
| PPT 套版（标准版式占位符） | 高 | 按 placeholder idx 填；内置 6 页项目汇报模板 |
| 海报式 PPT（自由排版、大图叠字） | 低 | 建议手工，别硬做 |
| 扫描件 / 图片模板 | 低 | 要 OCR，置信度打折，必须标出不确定字段 |
| 图片里读字体/字号/页边距 | 低 | 需要视觉模型；未配置时明说做不到，文字规范（.md/.txt/.docx）才可靠 |
| 带宏 `.docm` / `.xlsm`、有数字签名的文档 | 不支持 | 安全风险 / 一改签名就失效 |

**规矩：做不到就直说"这个建议手工"，不要硬生成一份走样的东西糊弄过去。**

---

## 如果你是 agent，从这开始

1. 读 [BOOTSTRAP.md](BOOTSTRAP.md) —— 交接说明，不读会重复踩坑
2. 读 [data/lessons.md](data/lessons.md) —— 已经踩过的坑
3. 读 [PROJECT.md](PROJECT.md) 第三节（能力边界）和第五节（验收必须脚本化）
4. 跑 `python tests/selftest.py` 确认环境正常

**三条硬规矩**：生成后必跑 verify（退出码 0 才算完成）／原件只读／一格式一模板目录。

---

## 四份核心文件

| 文件 | 作用 | 什么时候看 |
|---|---|---|
| [BOOTSTRAP.md](BOOTSTRAP.md) | 交接说明、启动指令、第一次对话脚本 | 把项目交给 agent 时 |
| [prompts/](prompts/) | 6 条提示词，按需加载 | agent 执行任务时 |
| [PROJECT.md](PROJECT.md) | 章程、能力边界、里程碑、风险 | 决定做什么/不做什么时 |
| [data/templates/_SPEC-TEMPLATE.md](data/templates/_SPEC-TEMPLATE.md) | 模板规格书标准骨架 | 编译新模板时 |

`个人数据中枢-提示词包.md` 是 6 条提示词的人类阅读版，与 `prompts/` 同步，以 `prompts/` 为准。
`docs/` 放的是立项时做的调研（平台拆解、竞品、GitHub skill 扫描），只作背景，不参与运行。

---

## 目录

```
BOOTSTRAP.md          交接说明（给 agent 的入口）
README.md             本文件
PROJECT.md            项目章程
个人数据中枢-提示词包.md   提示词的人类阅读版
docs/                 立项调研（背景资料，不参与运行）

prompts/              给 agent 的提示词，按需加载
  00-主提示词.md        ★ 常驻
  10-模板编译.md
  20-按模板生成.md
  30-知识入库.md
  40-技能路由.md
  50-复盘固化.md
  README.md            加载策略

data/
  profile/
    me.md            我是谁（会进上下文，只放非敏感）
    preferences.md   格式偏好与禁忌
    secrets.md       证件/银行/住址（不进上下文，用到才读）
  knowledge/         知识库：{主题}/source + chunks + digest.md
  templates/         模板库：{模板名}/source + template + spec.md + fields.json + render.py
  outputs/           产出物：{YYYY}/{MM}/
  inbox/             丢文件进来，让我批量入库
  baselines/         结构指纹（verify.py 生成）
  state/             上次各模板填过的字段（预填用）
  index.md           总索引
  lessons.md         踩过的坑

scripts/
  factory.py         统一入口：预填 → 生成 → 校验 → 记账
  verify.py          一致性校验（零依赖）
  ingest.py          知识入库（解析 → 归档 → 摘要 → 切片 → 索引）
  find.py            检索（先索引，再全文）
  compile.py         编译向导：扫描真实文件 → 划槽 → 生成模板目录 + 基线
  template_render.py 通用渲染器（编译出来的模板都复制它当 render.py）
  docbuild.py        规则驱动渲染：spec（字体/字号/行距/目录/页码/图片/表格）→ docx
  spec_parse.py      中文写作规范 → spec（认不出的会列出来）
  make_doc.py        一条命令：规则 → 文档（含真实页码目录）
  backup.py          备份（内容没变会自动跳过）

agent/
  server.py          本地服务（127.0.0.1:8765）
  core.py            对话内核：模型调用 + 工具执行 + 本地规则兜底
  web/               index.html / app.css / app.js（无框架、无构建）

desktop/
  app/main.js        Electron 主进程（起服务、开窗口、退出收尾）
  runtime/           复用 DSH 的 Electron 运行时
  package.py         组装 / 同步

启动桌面版.cmd        双击开桌面窗口（推荐）
启动界面.cmd          双击开浏览器版（备用）
重启界面.cmd          强制关掉旧进程再启动
制作快捷方式.cmd      在桌面和开始菜单创建「文档工厂 Agent」快捷方式
打包便携版.cmd        打包成 dist\doc-factory-agent-portable.zip（含运行时）
scripts\git-init.ps1  一键 git init + 首次提交（提交前自检敏感文件）
scripts\git_init.py   没装 Git 命令行时用纯 Python（dulwich）建仓库并提交

tests/
  cases.md           10 条黄金评测集
  test_format.py     规则生成的 24 项结构断言
  selftest.py        verify.py 的回归
  run_all.py          统一回归入口（依次跑下面三套）
  run_cases.py        评测集里能自动判定的部分（11 项）
  regression.md      最近一次回归报告（脚本生成）
  manual-cases.md    C05 / C09 人工用例 + M3 检索实测记录

skill/
  personal-doc-factory/SKILL.md   可选：把流程装成 DSH 技能的包装稿

backups/             每日快照
```

---

## 环境要求

| 脚本 | 依赖 |
|---|---|
| `scripts/verify.py`、`scripts/backup.py`、`scripts/find.py` | **零依赖**，标准库即可 |
| `scripts/factory.py`、`scripts/ingest.py`、`data/templates/*/render.py`、`tests/*.py` | 需要 `python-docx`、`openpyxl`、`python-pptx` |

DSH 自带运行时（`dependencies/python`）已包含这三个库。
换机器时先确认：`python -c "import docx, openpyxl, pptx; print('ok')"`。

命令里的 `python` 指你环境里那个装了 python-docx 的解释器。DSH 里是：

```powershell
C:\Users\<你>\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
```

---

## 桌面版（推荐）

双击 `启动桌面版.cmd` → 打开一个**独立窗口**：没有地址栏、没有标签页、任务栏有自己的图标，
关掉窗口服务一起停。长得就是 DSH 那种桌面应用。

```
desktop/
  app/main.js        主进程：起 Python 服务 → 开窗口 → 退出一并收掉
  app/icon.png       窗口与任务栏图标
  runtime/           Electron 运行时（复用本机 DSH 自带的，约 300 MB，不必装 Node/npm）
  package.py         组装运行时 / 同步界面代码
```

- 首次组装：`python desktop\package.py`（本机已有 runtime 时会跳过复制）
- 改了 `agent/web/` 里的界面：`python desktop\package.py --sync`
- 生成可分发安装包：`python desktop\package.py --dist`（可选 `--zip`），产物在 `desktop/dist/`：
  - `DocFactoryAgent/`：绿色版，双击里面的 `启动桌面版.cmd` 直接用
  - `安装.cmd`：复制到 `%LOCALAPPDATA%\DocFactoryAgent`，建桌面/开始菜单快捷方式，装完自动启动
  - `卸载.cmd`：删程序目录和快捷方式（不动你的备份 zip）
- **托盘**：关闭窗口默认最小化到托盘（可在 设置 → 通用设置 → 桌面 里关掉）；托盘菜单有「显示窗口 / 关闭到托盘 / 开机自启 / 退出」
- **开机自启**：设置里一键开，走系统登录项，不写注册表自启残留
- **上下文压缩**：对话超过预算后，早期轮次自动压成「前情摘要」（约 1/5 体积），界面历史照旧完整，用量条会显示「已压缩 N 条」
- **模型快切**：点顶栏模型名直接换（拉 `/v1/models` 列表，可搜索）
- 窗口标题栏是**深色一体化**的（`titleBarStyle: hidden` + `titleBarOverlay`），右上角保留系统的最小化/最大化/关闭；顶栏同时是拖拽区
- **窗口按钮是自绘的**：最小化 / 最大化 / 关闭由页面渲染，有悬停高亮（关闭变红）、按下反馈、气泡提示；最大化后图标自动变“还原”
- **偏好持久化**：主题等界面偏好存在 `data/agent/ui-state.json`（不是 localStorage——端口每次不同会让它失效）
- 服务由窗口自己拉起来，端口**自动挑空闲端口**（不占用 8765，避免和残留服务打架）；要固定可设 `DOC_FACTORY_PORT`
- 日志：`data/agent/desktop-main.log`（启动过程）、`desktop-server.log`（Python 服务）
- Python 路径可通过环境变量 `DOC_FACTORY_PYTHON` 指定

## 网页版（备用 / 调试用）

```powershell
python agent\server.py            # 默认 http://127.0.0.1:8765，自动开浏览器
python agent\server.py --port 9000 --no-browser
```

界面能做的事：

| 能力 | 说明 |
|---|---|
| 对话 / 多会话 | 左侧列表，历史存在 `data/agent/sessions/`；支持**搜索标题与正文**、重命名、删除、**置顶、归档（可展开）、导出 Markdown** |
| **流式输出** | 模型边生成边显示；生成中发送键变方块，可随时停止（已生成内容保留）；**忙时按 Enter 自动排队**，当前回答结束后接续发送 |
| **消息操作** | 悬停回答：**重新生成**（回退最后一轮重跑）、**分支**（从这条回答开新会话）、复制；工具卡片显示中文步骤名与耗时 |
| **长会话浏览** | 一次只渲染最近 30 条，顶部「加载更早」按页展开；右下角轮次导航「↑ 3/20 轮 ↓」逐轮跳转；消息多时顶部显示上下文卡片 |
| **可靠性** | 接口 429/5xx/断网自动重试一次并提示；报错翻译成可行动的说明（key 无效 / 限流 / 地址不对 / 服务端故障）；输出到上限会提示「回继续就接着写」 |
| **过程可见** | 每条回答末尾标「已完成，用时 0.9s · 1 次工具调用」；工具步骤可设收起时机（回答结束 / 下次发消息 / 一直展开）；排队中的消息点一下就能改文字 |
| **产出文件卡片** | 生成文档后，回答上方自动列出「已生成 N 个文件」，每行带格式标签、文件名、路径，可**预览**或**在文件夹中显示**（桌面版） |
| **用量统计** | 输入框下方常驻一条：`轮次 · 工具步数 · tok/s`｜`累计 tokens · 缓存命中率`｜`上下文占比`，悬停看明细 |
| **拖拽与链接** | 文件拖到窗口任意位置，整窗出现「松手就能添加」提示；正文里的外链交给系统浏览器打开，不会顶掉当前窗口 |
| **设置** | 模型配置之外还能设：发送键行为（Enter / Ctrl+Enter）、工具步骤展示（简洁 / 标准 / 完整） |
| **技能（skills）** | 在「设置 → 技能」里管理：安装 `.md` 单文件或含 `SKILL.md` 的 `.zip`（也可拖进去），列表里可开关 / 查看 / 删除；启用的技能会写进系统提示词，模型需要细节时调用 `use_skill` 读全文 |
| **数据与备份** | 「设置 → 数据」列出最近的备份（时间、文件名、大小），可一键「立即备份」或选一份恢复；恢复前会自动再备份当前数据，避免误操作丢东西；还能「查看运行日志」 |
| **插件（工具）** | 「设置 → 插件」管理第三方工具：`plugins/<名>/plugin.json` 声明参数、`tool.py` 从 stdin 读 JSON、向 stdout 输出。装在子进程里跑，90 秒超时；启用后模型可直接调用。自带示例 `count_words`（统计字数） |
| **产出物批量** | 产出物面板支持全选 / 多选，一键「打包下载」成 zip 或批量删除 |
| **知识库浏览** | 顶栏「知识库」按主题列出 `data/knowledge` 下的资料（95 个文件 / 6 个主题），支持搜索文件名，点开直接预览 |
| **会话迁移** | 「设置 → 数据」可「导出全部会话」为 zip，换机器后「导入会话包」恢复（撞名自动加 `_imported`） |
| **图片** | 点 📎、直接粘贴截图、或把图片拖进输入框；发送后消息里显示缩略图，点开看大图；配了视觉模型时模型能读到图 |
| **文件附件** | 📎 也能选 `.docx/.xlsx/.pptx/.md/.txt/.csv`（≤20MB，一次 5 个）；选中即上传，缩略/文件标签上带进度，失败点一下重试；配了模型时会把文件正文抽出来一起发给模型 |
| 生成文档 | 说"生成请假条 姓名=王五 …"，或配好模型后自然语言；生成后当场跑 `verify.py` 并把结果贴出来 |
| **编译模板** | 侧栏「编译模板」：选一份真实 docx/xlsx/pptx → 勾选"每次会变"的文字并命名槽位 → 自动生成五件套 + 基线 |
| **按规则生成** | 侧栏「按规则生成」：粘贴/上传写作规范（黑体二号、加粗、行距 28 磅、首行缩进、目录、页码、插图位置…）→ 解析成 spec → 直接出 docx。也支持"识别图片版式"，但需要视觉模型，且结果标注为估算 |
| 知识检索 | "查 年假" → 命中文件 + 片段 + 原文路径 |
| 入库 | "入库" → 处理 `data/inbox/` |
| **产出物预览** | 列表里点「预览」看文字；点「看真实版式」用 LibreOffice 渲染成 PDF 在界面里直接看排版（首次约 5–10 秒，之后走缓存） |
| 模型设置 | 右上角齿轮，填 base_url / 模型名 / API Key（任意 OpenAI 兼容接口），**可点"测试连接"先验证** |
| 主题 / 用量 | 深/浅色切换（记住选择）；顶栏显示本会话累计 token |
| 窄屏 | 顶栏 ☰ 打开侧栏抽屉；表格横向滚动不拆字 |

图片存在 `data/agent/uploads/<会话>/`，单张 ≤12MB、一次最多 8 张。
非视觉模型（如只支持文本的接口）会收到图片路径但读不到内容，界面会明确告诉你"这个模型不接受图片输入"并改走纯文字。

**两种模式**：

- **本地规则模式**（默认，不需要 key）：只认结构化指令（`模板`、`查 X`、`生成请假条 姓名=…`、`入库`、`产出`）。
- **对话模式**（填了 key 之后）：自然语言随便说，模型负责选工具，工具执行结果照实回给你。

key 存在 `data/agent/config.json`，只在本机、只监听 127.0.0.1，不上传；备份包里会自动跳过这个文件。

小技巧：`python tests/mock_model.py` 起一个假模型，用来验证"模型 + 工具"链路而不花 token。

---

## 按规则生成（不用模板）

适合"没有现成文件、只有一份写作规范"的情况：

```powershell
python scripts\make_doc.py --rules docs\写作规范示例.md --out "data\outputs\我的文档.docx"
python scripts\make_doc.py --rules 规范.docx --dry-run     # 只看能认出哪些规则
python scripts\make_doc.py --rules 规范.md --no-page-toc   # 目录改用 Word 域
```

能识别：纸张/方向/页边距、各级标题与正文的字体字号、加粗、下划线、对齐、行距（磅或倍数）、
首行缩进、目录（页码按真实排版算出来，任何阅读器都能直接看到）、页脚页码、插图位置与宽度、
图注、表格、分页。

**三种输出**（同一套规则文件，`--out` 的扩展名决定格式）：

| 输出 | 规则里能写 | 例子 |
|---|---|---|
| `docx` | 字体字号、缩进、目录、页码、插图、表格 | `docs\写作规范示例.md` |
| `xlsx` | 表头加粗/底色/居中、冻结首行、自动筛选、列宽、金额两位小数、日期格式、打印横向 | `docs\写作规范-Excel示例.md` |
| `pptx` | 画幅 16:9/4:3、标题/正文字号、封面、每页要点、页码 | `docs\写作规范-PPT示例.md` |

```powershell
python scripts\make_doc.py --rules docs\写作规范-Excel示例.md --out "data\outputs\费用明细.xlsx"
python scripts\make_doc.py --rules docs\写作规范-PPT示例.md  --out "data\outputs\汇报.pptx"
```

规则文件里 `## 正文内容` 之后按 Markdown 写正文：`#` 标题、`##` 章节、`- ` 列表、`| a | b |` 表格、
`![图注](路径)` 插图、`**加粗**`、`__下划线__`。

界面里：侧栏「按规则生成」→ 粘贴规则或上传 .md/.txt/.docx → 看"识别到 / 没识别"清单 → 生成。
图片版式识别需要视觉模型，没配时会明确提示，不瞎猜。

## 六条命令（够用了）

**1. 看有哪些模板、我的档案填了多少**

```powershell
python scripts/factory.py list
python scripts/factory.py profile
python scripts/factory.py profile-set 姓名=王五 部门=市场部 单位全称=XX公司
```

`profile-set` 直接改 `data/profile/me.md` 的表格；身份证/银行卡/薪资/住址这类会被拒收，
提示你写 `data/profile/secrets.md`（那份不进上下文）。加 `--dry-run` 只看不改。

**2. 只列字段表，不生成**（缺什么一次看全）

```powershell
python scripts/factory.py ask 请假条
```

**3. 生成一份文档**（自动预填 + 自动校验 + 记住这次的值）

```powershell
python scripts/factory.py new 请假条 `
  --set 姓名=王五 --set 部门=市场部 --set 事由=家中有事 `
  --set 开始日期=2027-03-02 --set 结束日期=2027-03-04
```

- 姓名、部门、单位抬头从 `data/profile/me.md` 取，取不到才问
- 上次同模板填过的值自动带出，只改要变的那几项
- 输出落到 `data/outputs/{年}/{月}/`，重名自动加 `_2`
- 生成后立刻跑 `verify.py`，**退出码不是 0 就不算完成**

**4. 改完模板重抽基线**（改了 source/template 才需要）

```powershell
python scripts/factory.py baseline 请假条
```

**5. 知识入库 / 检索**

```powershell
python scripts/ingest.py data/inbox            # 丢进来的文件批量入库
python scripts/ingest.py 某文件.docx --topic 制度
python scripts/find.py 年假                     # 先索引，没命中再下沉全文
python scripts/find.py --list                  # 库里有什么
```

**6. 回归 / 备份**

```powershell
python tests/run_all.py          # 三套回归一次跑完（模板 / 格式 / Office）
python scripts/backup.py         # data/ 打包到 backups/
```

---

## 第一次怎么跑（5 步）

1. 填 `data/profile/me.md`（至少姓名、单位全称、部门）—— 不填就只能每次命令行里指定
2. `python scripts/factory.py list` 看一下现有四个模板
3. `python tests/selftest.py` 确认校验器正常
4. `python scripts/factory.py new 请假条 --set ...` 生成一份，看它自己跑校验
5. `python tests/run_all.py` 跑回归，全绿说明环境没问题

想换成自己的真实格式：把真实文件丢进 `data/inbox/`，按 [prompts/10-模板编译.md](prompts/10-模板编译.md) 编译，
产出 `spec.md + fields.json + render.py + template.*`，再 `python scripts/factory.py baseline <模板名>`。

---

## 验收脚本能查什么

| 类型 | 检查项 |
|---|---|
| Word | 占位符残留、禁用词、字体越界、字号越界、页边距/纸张/方向、表格行列、页眉页脚、段落样式 |
| Excel | 工作表名单、合并单元格、列宽、冻结窗格、公式错误值、占位符残留、禁用词 |
| PPT | 页数、占位符位置漂移、空占位符、示例文字残留 |
| PDF | 不支持直接比对（走 docx/pptx 转 PDF，再比对源文件） |

原理：`snapshot` 从模板原件自动抽结构指纹，`check` 拿生成件去比。**不硬编码任何格式约定**，换模板不用改脚本。

---

## 四条不能破的规矩

1. **原件只读**：`source.*` 永不修改
2. **一格式一模板目录**：出现第二个就合并
3. **模板只收权威原件**：不用 AI 生成件当模板源（会逐代退化）
4. **删除先问**：任何清理动作都要确认

---

## 自测与回归

```powershell
python tests/selftest.py     # 造正/反例，验证 verify.py 能红能绿
python tests/run_cases.py    # 跑评测集自动项，写 tests/regression.md
```

改 `verify.py`、改模板、改主提示词之后都要跑一遍。**分数掉了就回滚。**
