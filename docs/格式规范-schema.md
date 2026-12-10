# 格式规范 JSON（spec）说明

`scripts/docbuild.py` 按这个结构渲染 docx；`scripts/spec_parse.py` 负责把中文规范转成它。
命令：`python scripts/make_doc.py --json spec.json --out a.docx`

## 顶层

| 字段 | 说明 |
|---|---|
| `page` | 纸张、方向、页边距（cm） |
| `styles` | `title` / `h1` / `h2` / `h3` / `body` / `caption` 各自的字体、字号、加粗、下划线、对齐、行距、缩进 |
| `toc` | `{enabled, title, levels}`；生成 Word 目录域（打开后按 F9 更新页码） |
| `footer` | `{page_number: true, align: "center"｜"right"}` |
| `header` | `{text: "..."}` |
| `blocks` | 正文块数组，见下 |

## 样式（styles.xxx）

| 键 | 取值 | 说明 |
|---|---|---|
| `font` | 宋体 / 黑体 / 仿宋_GB2312 / 楷体_GB2312 / 微软雅黑 / 方正小标宋简体 | 中文字体（写入 eastAsia） |
| `size` | 数字（pt）或 初号…小五 | 字号 |
| `bold` / `italic` / `underline` | true / false | 字形 |
| `align` | left / center / right / justify | 对齐 |
| `line_spacing` | 28（固定值磅）/ 1.5（倍数） | 行距 |
| `first_line_indent_chars` | 2 | 首行缩进字符数 |
| `space_before` / `space_after` | 磅 | 段前段后 |

## 正文块（blocks[]）

```json
{"type": "title", "text": "文档标题"}
{"type": "heading", "level": 1, "text": "一、背景"}
{"type": "paragraph", "runs": [{"text": "普通"}, {"text": "加粗", "bold": true}, {"text": "下划线", "underline": true}]}
{"type": "list", "ordered": true, "items": ["第一项", "**加粗**项"]}
{"type": "table", "header": ["列1", "列2"], "rows": [["a", "b"]]}
{"type": "image", "path": "docs/示例插图.png", "width_cm": 12, "caption": "图1 示意"}
{"type": "pagebreak"}
{"type": "toc"}
```

## 规则文件写法（spec_parse 能认的）

```
纸张：A4，纵向
页边距：上 3.7 厘米，下 3.5 厘米，左 2.8 厘米，右 2.6 厘米
标题：黑体二号，加粗，居中
一级标题：黑体三号，加粗
正文：仿宋_GB2312 三号，行距 28 磅，首行缩进 2 字符，两端对齐
需要生成目录，3 级目录
页脚居中显示页码
在"某段文字"之后插入图片 docs/x.png，宽 12 厘米，图注 图1 xx

## 正文内容
# 标题
## 一、章节
正文，支持 **加粗** 与 __下划线__
- 列表项
| 表头 | 表头 |
| --- | --- |
| 值 | 值 |
![图注](docs/x.png)
```

解析结果会附 `report.matched / report.unknown`：认出的逐条列出，认不出的也列出，不假装全懂。

## 图片提取版式（需要视觉模型）

`POST /api/format/from_image` → 未配置视觉模型时返回 `need_vision: true` 与说明；
配置后由模型看图输出同结构 JSON，并附 `warning`：字体/字号/页边距是**估算**，生成前需核对。
扫描件、手机拍照的规范文档置信度更低，按项目规则必须让用户确认。


## Excel（xlsx）

`json
{
  "format": "xlsx",
  "xlsx": {
    "sheet": "费用明细",
    "title": {"text": "12 月费用", "size": 16},
    "header": {"bold": true, "fill": "E8EEF7", "align": "center"},
    "freeze": "A2",
    "autofilter": true,
    "widths": {"A": 14, "B": 22},
    "number_formats": {"金额": "#,##0.00", "日期": "yyyy-mm-dd"},
    "align": {"金额": "right"},
    "page": {"orientation": "landscape"}
  },
  "blocks": [{"type": "table", "header": ["日期"], "rows": [["2026-12-01"]]}]
}
`

## PPT（pptx）

`json
{
  "format": "pptx",
  "pptx": {
    "size": "16:9", "title_size": 32, "body_size": 20, "page_number": true,
    "slides": [
      {"type": "cover", "title": "汇报标题", "subtitle": "2026-12"},
      {"type": "bullets", "title": "一、背景", "items": ["要点 1", "要点 2"]},
      {"type": "image", "title": "图示", "path": "docs/示例插图.png", "caption": "图1"}
    ]
  }
}
`

规则文件里对应写法：输出格式：Excel（xlsx） / 输出格式：PPT（pptx），
表格数据放 ## 表格数据 下的 Markdown 表格；PPT 放 ## 幻灯片 下，# 封面：标题|副标题 生成封面，
## 页标题 + - 要点 生成内容页。
