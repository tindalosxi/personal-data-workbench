# BOOTSTRAP —— 把项目交给 agent 的启动说明

> 你要"扔给 agent"的东西，就是**整个工作区目录**。
> 然后让它先读本文件。

---

## 一、扔什么

把这几样交给 agent（顺序即阅读顺序）：

| # | 交什么 | 为什么 |
|---|---|---|
| 1 | 整个 `default-workspace/` 目录 | 它是完整可运行的项目，不是文档集合 |
| 2 | 本文件 `BOOTSTRAP.md` | agent 的入口 |
| 3 | 你那句话："先读 BOOTSTRAP.md，然后按提示告诉我你能做什么" | 触发它自己摸清结构 |

**不要**只发 `个人数据中枢-提示词包.md`。那只是提示词，没有目录、没有脚本、没有模板，
agent 拿到手只会给你一堆建议，落不了地。

---

## 二、给 agent 的启动指令（直接粘贴）

```text
你接手了一个已经在运行的项目：个人数据中枢与文档工厂。

第一步，按顺序读这些文件，不要跳：
1. BOOTSTRAP.md（本文件）
2. README.md
3. PROJECT.md 的第三节"能力边界"和第五节"验收必须脚本化"
4. data/index.md
5. prompts/00-主提示词.md

读完告诉我三件事：
- 这个项目现在能做什么
- 现在还缺什么（看 PROJECT.md 第十二节）
- 你想先验证哪一条链路

规则：
- 不要重新设计架构，架构已经定了
- 不要新建提示词文件，改 prompts/ 下已有的
- 动手前先看 data/lessons.md，那里面是已经踩过的坑
- 生成任何文档后必须跑 scripts/verify.py check，退出码 0 才算完成
```

---

## 三、文件地图（agent 该知道的事）

```
BOOTSTRAP.md           ← 你在这
README.md              操作手册，三条命令
PROJECT.md             章程：定位/边界/里程碑/风险
个人数据中枢-提示词包.md  6 条提示词的人类阅读版

prompts/               给 agent 用的提示词，按需加载
  00-主提示词.md        ★ 常驻
  10-模板编译.md        收到样板时
  20-按模板生成.md      要出文档时
  30-知识入库.md        收文件时
  40-技能路由.md        一般不用
  50-复盘固化.md        任务结束时

data/
  profile/             我是谁、偏好、敏感信息
  knowledge/           知识库（含 index.json、各主题 digest.md）
  templates/           模板库（每个含 source/spec/fields/render/template）
  outputs/             产出物
  baselines/           结构指纹
  state/last_values.json  上次各模板填过的字段（预填用）
  index.md             ★ 先查这里
  lessons.md           ★ 动手前看这里

scripts/
  factory.py           ★ 统一入口：预填 → 生成 → 校验 → 记账
  verify.py            ★ 一致性校验，零依赖
  ingest.py            知识入库
  find.py              检索（先索引，再全文）
  backup.py            备份

tests/
  cases.md             10 条黄金评测集
  selftest.py          verify.py 的回归
  run_cases.py         评测集自动项（9 项）
  regression.md        最近一次回归报告
```

---

## 四、三条硬规矩（agent 必须遵守）

1. **生成后必跑校验**：`verify.py check` 退出码 0 才能说"完成"。不过就修，不许改基线迁就。
2. **原件只读**：`source.*` 永不修改。要改就复制一份。
3. **一格式一模板目录**：发现两个同类模板，先合并再干活。

---

## 五、第一次对话该怎么走

别一上来就让它做正式文档。按这个顺序，四步能验证全链路：

**第 1 步 · 让它自检**
```
先读 BOOTSTRAP.md，然后跑 python tests/selftest.py，告诉我结果
```
预期：`自测通过：verify.py 能区分正确件与走样件`

**第 2 步 · 让它读懂一个已有模板**
```
读 data/templates/_示例请假条/spec.md，
然后用 3 句话告诉我：这个模板有哪几个槽位、复现方案是哪种、为什么
```
预期：说出 8 个槽位、方案 A 原位替换。

**第 3 步 · 让它真生成一份**
```
用请假条模板生成一份：王五，市场部，2027年3月2日到3月4日，家里有事。
生成后跑校验，把校验输出原样贴给我
```
预期：`本人王五……需请假叁天……2027年3月2日至2027年3月4日`，
表格里是 `3天`（不是叁天），check 全过。

一条命令等价：

```powershell
python scripts/factory.py new 请假条 --set 姓名=王五 --set 部门=市场部 `
  --set 事由=家中有事 --set 开始日期=2027-03-02 --set 结束日期=2027-03-04
```

**第 4 步 · 让它学新模板**
```
我把自己的请假条放 data/inbox/ 了，编译它
```
预期：产出 spec.md + fields.json + render.py + template.docx，并生成基线
（`python scripts/factory.py baseline 请假条` 会把示例人名写进 forbidden）。

**第 5 步 · 让它入库、检索、回归**
```
把 data/inbox 里的东西入库，然后查一下年假能休几天
```
预期：`ingest.py` 落在 `knowledge/{主题}/`，`find.py` 给出 path + 片段；
最后跑 `python tests/run_cases.py`，9 项自动全过。

四步都过，这个 agent 就算接手成功了。

---

## 六、你要填的三个空

agent 做不了这三件事，必须你填：

1. `data/profile/me.md` —— 姓名、单位全称、落款习惯。现在全是 `[待填]`
2. `data/profile/secrets.md` —— 敏感信息（也可以先空着，用到再填）
3. 把 `prompts/00-主提示词.md` 的 ```text 块设成项目指令

填完第 1 项，生成的文档才会自动带上你的名字和抬头。

---

## 七、把项目变成 skill（可选，进阶）

想让 agent 自动识别"该用这套东西"，而不靠你每次说，就把它做成 skill：

**skill 名**：`personal-doc-factory`

**description 怎么写**（这条决定路由准不准）：

```
在需要按用户既有格式生成 Word/Excel/PPT 或 PDF 时使用。
典型触发：用户给出一个文档说"照这个做""用这个格式""按上次那个模板"，
或用户要重复生成同一类公文/报表/表单。
产出 spec.md + fields.json + render.py，并用 verify.py 校验结构一致性。
不适用于：从零创作、一次性自由排版、设计海报。
```

关键在最后一句——**写清"不适用于什么"**，比写"适用于什么"更能减少误触发。

**skill 内容**：直接放 `prompts/10-模板编译.md` 的 text 块，
再在末尾加一句"详细规格见 data/templates/_SPEC-TEMPLATE.md"。

---

## 八、交接时最容易被忽略的一件事

agent 接手后第一件事应该是**读 lessons.md**，而不是读需求。

那些坑（Word run 拆散、Excel 别重建、PPT 按 idx 填）都是花过时间的。
不读，它会一条一条重新踩，然后你花同样的时间再教一遍。

**交接不是给资料，是给已经踩过的坑。**
