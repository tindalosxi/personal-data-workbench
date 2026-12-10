---
name: personal-doc-factory
description: 需要在用户既有格式上生成 Word/Excel/PPT 时使用：用户给一份文档说"照这个做""用这个格式""按上次那个模板"，或要重复生成同一类公文/报表/表单。产出 spec.md + fields.json + render.py，并用 verify.py 校验结构一致性。不适用于：从零创作、一次性自由排版、设计海报。
---

# 个人数据中枢 · 文档工厂（可选装 skill）

> 这是一份**装到 DSH 技能库**的包装稿，不是项目本体。
> 项目本体在 `<项目根目录>\`，日常直接 `python scripts/factory.py` 就行。
> 只有当你想让 agent 自己认出"该走这套流程"时，才需要装这个 skill。

## 装法

把本文件所在目录整个复制到技能库，例如：

```powershell
Copy-Item -Recurse "<项目根目录>\skill\personal-doc-factory" `
  "$env:USERPROFILE\.agents\skills\personal-doc-factory"
```

## 项目根目录

```
<项目根目录>
```

所有命令都在这个目录下执行。换机器时改这里的路径即可。

## 一、接活前先判断（30 秒）

1. 用户是"要一份新文档"还是"照一份现有格式再来一份"？
   - 后者 → 先查 `data/templates/`，命中就直接生成，**不许凭记忆重排**。
   - 前者 → 若只是改错别字/改一句话，不要走模板流程。
2. 信息够不够？查顺序：`data/profile/me.md` → `data/state/last_values.json` → 用户这次给的。
3. 还缺什么？用 `python scripts/factory.py ask <模板>` 生成字段表，一次问完。

## 二、生成（一条命令）

```powershell
python scripts/factory.py new <模板> --set 键=值 … [--out 路径]
```

- 缺必填字段 → 退出码 3，打印字段表，**不要猜值**
- 生成成功 → 自动跑 `verify.py`，退出码 0 才算完成
- 命名与目录由模板的 `default_out()` 决定，重名自动加 `_2`

## 三、生成后必须做的事

1. 退出码 0 才能说"完成"。不是 0 就按 FAIL 修，**不许改基线迁就生成件**。
2. 交付时说明：用了哪个模板、填了哪些字段、哪些用了默认值/自动计算。
3. 有新教训 → 追加到 `data/lessons.md`（带日期和触发场景，写可执行规则）。
4. 登记产出到 `data/index.md` 的"产出物"表。

## 四、要学新模板时

按 `prompts/10-模板编译.md` 走，产出五件套（source / spec / fields / render / template），
然后 `python scripts/factory.py baseline <模板>` 生成结构指纹，再把示例人名写进 forbidden。

模板源只能来自：官方模板 / 历史真实文件 / 自己排好的样板。
**不要拿 AI 生成的文档当模板**——每传一代就走样一点。

## 五、边界（直说做不到）

| 情况 | 处理 |
|---|---|
| 扫描件 / 手机拍照模板 | 说明只能估格式、置信度低，列出不确定项请用户确认 |
| 带宏 `.docm` / `.xlsm`、有数字签名 | 不支持，建议另存为普通格式 |
| 海报式 PPT、自由排版 | 建议手工，别硬做 |
| 知识库里查不到 | 明说"库里没有"，不要用常识冒充用户数据 |

## 六、别做的事

- 不主动美化、不主动加封面、不主动改措辞
- 不重建工作簿/文档（会丢合并单元格、样式、冻结窗格）
- 不覆盖已有产出物
- 不在上下文里塞原文（用 `scripts/find.py` 取片段 + 路径）
- 不把 `data/profile/secrets.md` 的内容写进搜索词或日志
