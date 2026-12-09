---
name: source-value-chart
description: >
  Generate and edit scientific data charts from supplied source tables while
  preserving source-cell traceability. Use for chart creation, source-preserving
  chart edits, figure style adaptation, editable SVG export, and chart-label QA.
  Build series- and value-level content maps, run independent source/SVG checks,
  and report only measured evidence. Do not choose statistical methods or infer
  scientific conclusions.
metadata:
  version: "1.2.0"
  author: "hdciabichb"
  repository: "https://github.com/hdciabichb/boer-new"
  competition: "郑州大学第二期 p2 / challenge-1bd90d8a"
  python: ">=3.8, standard library for the bundled checkers"
---

# source-value-chart：科研数据图表生成与编辑

## 1. 适用范围与边界

用于把真实数据表、统计结果或实验记录转换为科研图表，按工单编辑已有图表，并检查数据编码、标注、可编辑性和导出文件。支持柱状图、折线图、散点图、箱线图、热图、饼图及多面板组合；具体图型必须服从案例输入与输出契约。

本 Skill 不负责选择统计检验、重新计算显著性、判断实验设计是否成立，也不把相关性解释成因果关系。P 值、显著性符号、样本量和科学实体名称只能按原始材料或工单记录；材料未提供时标记缺失/不确定，不得补造。

## 2. 强制执行原则

1. 先读取 `/input/case.json`、`task.md`、工单（如 `artifacts/figure-workorder.json`）和全部源材料，再开始绘图。
2. 立即在 `/app/output/result.json` 创建骨架：保留 `case.json` 中 `output_contract` 要求的**全部字段**及原始 `case_id`。不得用本 Skill 的示例字段替换案例契约；不得编造字段值。未知项使用契约允许的空值/状态，并在 `exceptions` 或对应字段说明原因。
3. 先保证每个契约字段都有可解析的占位内容，再逐步补充结果。每次写盘后用 `json.loads` 验证；临时文件写完后原子替换，避免半截 JSON。
4. 模型请求预算按平台限制执行；建议在 48 次请求或 700 秒时停止非必要细调并进入收尾，不得超过平台硬上限。
5. 失败也要交付完整、可解析的 `result.json`。区分材料缺失、无法判断、工具/环境失败和实际校验失败；如实使用 `partial` 或契约允许的失败状态。
6. 所有图上数值必须来自输入数据或工单明确指定的源。不得硬编码示例数值充当正式数据，不得静默删行、改值、填补缺失值或更改单位。
7. 输出资源和运行产物分开：提交包只放 Skill 与必要 UTF-8 文本资源；运行生成的 SVG、PNG、PDF、脚本、JSON 等放 `/app/output`。

## 3. 输入读取与数据确认

### 3.1 读取顺序

- `/input/case.json`：记录 `case_id`、`output_contract` 的全部必需键、输入材料路径和导出约束。
- `task.md` 与 figure workorder：确认是新建还是编辑；图型、面板、系列、分组、坐标轴、单位、标签、颜色、尺寸、格式和目标用途。
- 原始数据文件：记录文件名、工作表/表名（如适用）、行列数、列名、单位、缺失值、数值范围和数据版本。
- 参考图/原论文/生物学来源：只用于工单指定的视觉或生物学参照，不可替代数值源文件。

### 3.2 数据处理规则

- CSV/TSV：保留原始文件；记录分隔符、编码和表头。Excel：优先使用环境中已安装且可用的 `openpyxl`/`pandas`，同时记录工作簿、工作表和单元格地址；若依赖不可用，不得声称已解析。
- 对每个绘图字段建立字段映射：源文件、工作表/表名、列名、单位、行范围 → 图表系列/坐标轴/图元。
- 对每个绘制数值建立单元格映射。推荐结构：
  ```json
  {
    "level": "value",
    "series": "Treatment A",
    "panel": "panel-1",
    "axis": "y",
    "element_id": "bar-treatment-a-r2",
    "value": 15.8,
    "source_cell": {"file": "data.csv", "row": 3, "column": "weight_g"},
    "category": "Day 7",
    "color": "#4C72B0"
  }
  ```
- `source_cell.row` 使用源文件中的**CSV 记录行号**（包含表头行；CSV/TSV 第一条数据通常为第 2 行）；`column` 优先用原始列名，也可用从 1 开始的列序号。Excel 使用明确的工作表名和单元格地址。
- `element_id` 必须与最终 SVG 中真实存在的 `id` 一致。不能只写 `bar[control]` 这样的说明性字符串而没有可定位的 SVG ID。
- `content_map` 建议分为 `series` 和 `values` 两层：系列层记录 `series`、`element_id`、`data_col`、`rows`、`unit`、`panel`、`axis`；数值层逐条记录每个实际绘制数值、图元 ID、系列、面板、轴和源单元格。
- 如果案例契约允许且数据量适中，可在 `source_table` 中嵌入表头和完整行数据；否则保留原始文件、哈希、路径和单元格定位。不得为了嵌入数据而截断 JSON 或超出输出限制。
- 对缺列、空值、重复标签、单位不明、非数值字段、异常量级和冲突数据，先登记，再按工单决定是否能继续绘图。任何转换（例如单位换算、对数变换）都要记录公式、原值和新值。

## 4. 图表构建与可编辑源文件

### 4.1 首选工作流

优先使用 `matplotlib` 从源数据文件生成绘图脚本 `chart_source.py` 和 SVG；脚本的数据读取区、映射区、样式区和导出区应分开。SVG 中保留文字（例如设置 `matplotlib.rcParams["svg.fonttype"] = "none"`），并为面板、系列组和可独立编辑图元设置稳定、唯一的 ID。

**导出必须由绘图库直接完成，不要让 SVG 二次渲染覆盖成品：**

```python
fig.savefig("figure.svg", format="svg")          # 可编辑矢量源
fig.savefig("figure.png", dpi=300, format="png") # 300 dpi 预览
fig.savefig("figure.pdf", format="pdf")          # 交付 PDF，字体由绘图库嵌入
```

`render_svg.py` 是**独立复核**手段，不是唯一的导出途径。若用它将 SVG 重新渲染成 PNG/PDF，请输出到 `/app/work/render_check/` 之类的临时目录再比对，**不要 `--outdir /app/output`**：二次渲染会覆盖 `matplotlib` 直接导出的成品，而且纯 Python 的 SVG→PDF 路径（svglib/reportlab）只有基础拉丁字体，含中文的图会被替换成方框。已实测：同一张图由 `matplotlib` 直接导出的 PDF 内嵌 `NotoSansSC` 子集、中文正常；由 SVG 二次渲染的 PDF 只剩 Helvetica、中文丢失。

若 Matplotlib 不可用，先检查 `environment/resources.yaml` 与已安装绘图库；无合适库时可用 XML 模板生成分层 SVG，但所有坐标和数值仍须由源数据计算，不能硬编码案例结果。若当前环境无法可靠生成目标图型，交付部分结果并登记异常，不得假称完成。

系列级 ID 与图元级 ID 都要在 SVG 中真实存在。`matplotlib` 默认只给每个柱/扇区一个 ID，没有系列组；用随包工具补一次即可（它会重新解析文件确认写入成功）：

```bash
python3 /skills/weekly-skill/scripts/svg_group.py /app/output/figure.svg \
  --group series-control --match-prefix bar-control-
python3 /skills/weekly-skill/scripts/svg_group.py /app/output/figure.svg --list
python3 /skills/weekly-skill/scripts/svg_group.py /app/output/figure.svg --check   # 重复 ID
```

输出文件按案例契约保存到 `/app/output/`，通常包括：

- `chart_source.py`：从源数据重建图表的可执行源脚本；
- `figure.svg`：保留文字、分组和图元的可编辑矢量源；
- `figure.png`：实际渲染的预览图；
- `figure.pdf`：案例要求时提供的实际 PDF 导出件；
- `result.json`：契约字段、来源映射、校验结果、状态和异常。

只有真实生成且文件可打开的导出件才能标记为成功。渲染器缺失时保留 SVG，PNG/PDF 记为不可用并解释原因；不能用截图占位或虚构文件路径。

### 4.2 图例与分类的正确语义

**禁止将“图例项数 = x 轴分类数”作为所有图型的通用规则。** 必须根据图型和视觉编码确定图例基准：

- `basis="series"`：图例解释数据系列，例如分组柱状图通常按处理组/系列列图例；图例数应与系列数相符。
- `basis="categories"`：图例解释分类颜色，例如饼图扇区或按类别着色的散点图；图例数应与实际编码类别数相符。
- `basis="none"`：工单不要求图例且图形不依赖图例解释时，明确记录无图例，不得为凑数强行添加。

在 `compliance_checks.legend_count` 中记录 `basis`、实际 `legend_items`、期望项目和核验结论。系列、分类和图例的对应关系应能从源数据及图面文字/图元中核对。多面板图使用 `panels` 数组逐面板记录。示意结构如下（不是正式案例结果）：

```json
{
  "legend_count": {
    "panels": [
      {"panel": "panel-1", "basis": "series", "legend_items": ["Control", "Treatment"]},
      {"panel": "panel-2", "basis": "categories", "legend_items": ["A", "B", "C"]}
    ]
  },
  "color_mapping": [
    {"panel": "panel-1", "basis": "series", "series": "Control", "element_id": "series-control", "color": "#4C72B0", "legend": "Control"}
  ],
  "axis_check": [
    {"panel": "panel-1", "axis": "y", "data_range": [9.4, 15.8], "axis_range": [0, 18], "ylabel": "Weight (g)", "unit": "g"}
  ]
}
```

### 4.3 颜色、坐标轴、误差线与标注

- 颜色映射按实际视觉编码维度（系列或分类）逐项登记，记录标签、颜色、目标 SVG `element_id`，并核对 SVG 的 `fill`/`stroke` 或其子图元样式。不要要求所有数据系列都必须有颜色图例。
- 每个面板分别核对所需的 x/y 轴；双轴图的 `y1`、`y2` 分别核对。对数值轴记录实际源数据范围、声明数据范围、显示轴范围、轴标签和单位；类别轴核对类别标签及顺序。显示范围必须覆盖实际绘制值；如工单要求截断轴，必须明确标注并说明。
- 类别轴在 `axis_check` 中用 `categories` 列出标签顺序，校验器按映射中 `category` 的出现顺序比对；数值轴仍用 `data_range`/`axis_range`。两种写法不要混用：

  ```json
  {"panel": "panel-1", "axis": "x", "xlabel": "Day", "categories": ["7", "14", "21"]}
  ```

  类别轴缺 `categories` 时校验器不会默认通过，而是给出 `categorical_axis_requires_categories_list`，请补全后再交付。
- 误差线必须映射到真实误差列或工单指定的统计结果，记录误差类型（SD、SEM、CI 或其他）、上下限/计算来源及图元 ID。不得把 SD、SEM 和 CI 混称。
- 显著性符号、括号、P 值、样本量 `n` 必须逐项关联原始来源或工单。若源材料没有提供，不得自行推断或计算后冒充原始值。
- 坐标轴标签应保留变量名和单位；量级变换、归一化、百分比换算或 log 轴需明确标识。
- 多面板图为每个面板分配唯一 `panel`，记录面板标题、系列、轴、图例和导出布局；不得用一个面板的通过结果代表整张图。

### 4.4 编辑工单（source-preserving edit）

只修改工单明确要求的内容。工单未涉及的数据、系列、面板、科学标签和来源映射保持不变。`edit` 记录至少包含目标对象、参数、旧值、新值、修改原因和是否影响数据编码。修改后重新运行全部相关校验。

### 4.5 figure03 原始生物学来源特别要求

如果案例/工单指向 `figure03`，必须使用输入材料中指定的**原始生物学来源**。记录来源文件、论文/图号/面板（如提供）、原始资产路径、裁切/缩放/标注等变换及其原因。不得用 AI 生成图、网络搜索到的相似图或自行绘制的替代物冒充原始来源。若指定来源缺失或无法辨认，保留缺失状态并写入 `exceptions`，不要自行替换。

### 4.6 字体、中文与上下标

中文标签乱码（tofu 方框）和上下标缺字是两个高频失败，且 `matplotlib` 只给警告、不会中断出图。做法是先探测再出图：

```bash
python3 /skills/weekly-skill/scripts/font_probe.py --text "酶活性 (μmol·min$^{-1}$) 时间 (h)" --json
python3 /skills/weekly-skill/scripts/font_probe.py --list-cjk
```

工具按字体文件的实际 `cmap` 检查覆盖情况（需 `fontTools`，缺失时报 `unverified` 而不是假定通过），返回可直接使用的 rcParams：

- `status="covered"`：单一字体覆盖全部字符，`font.sans-serif` 用它加 `DejaVu Sans` 兜底；
- `status="covered_by_font_fallback_chain"`：没有单一字体覆盖全部字符，链式回退**依赖渲染器支持跨字体回退**，`matplotlib` 并非所有后端都支持。此时优先换单一字体，或把指数写成 mathtext；
- `status="missing"`：列出 `still_missing` 字符，安装字体或把这些字符写进 `exceptions`，不得声称标签已正确渲染。

实测（Windows 字体环境）：`Noto Sans SC`、`Microsoft YaHei` 缺 `U+207B`（上标减号），`SimHei` 缺 `¹`/`⁻`，`DejaVu Sans` 无中文。把单位里的指数写成 mathtext 最稳：`"μmol·min$^{-1}$"` 由数学字体排上下标，不依赖 CJK 字体是否含该码位。

配套设置：`axes.unicode_minus=False`（负号用 ASCII 连字符）、`pdf.fonttype=42`（TrueType 子集嵌入，避免 Type3 不可编辑）、`svg.fonttype="none"`（文字保留为 `<text>` 可编辑）。

PDF 是否真的带上标签，要读文本层而不是只看文件存在：

```bash
python3 /skills/weekly-skill/scripts/render_svg.py /app/output/figure.pdf --check \
  --expect-text "酶活性" --expect-text "WT" --json
```

`--check` 在 PDF 上返回页数、页面尺寸、文本字符数、墨迹比例和字体列表；`--expect-text` 未命中即视为导出件不合格。PyMuPDF 不可用时报告 `structural_only`，此时不得声称已核对内容。


## 5. 独立机械验证

不要只由 Agent 在 JSON 中自行填写 `match=true`。完成图稿后，运行随 Skill 提供的独立校验脚本：

```bash
python3 /skills/weekly-skill/scripts/validate_chart.py \
  --result /app/output/result.json \
  --source-root /input \
  --svg /app/output/figure.svg \
  --write
```

校验器会重新读取可识别的 CSV/TSV/TXT 源表，并验证：

1. 每个 `content_map.values` 项的 `source_cell` 是否存在、数值是否与源文件单元格一致；
2. 系列/数值映射的 `element_id` 是否真实存在于 SVG（重复 ID 也算失败）；
3. 图例按 `series`、`categories` 或 `none` 语义核对，不把系列数与分类数混为一谈；
4. 颜色映射的目标 ID、SVG 颜色和图例标签是否一致；
5. 数值轴声明范围是否与映射值一致、显示范围是否覆盖数据范围；类别轴按 `categories` 顺序核对；
6. 首/中/尾（数据不足时按 only 或 first/last）抽样是否覆盖每个系列/面板，并与全量映射一致；
7. 单位在轴标签中按整词匹配（`g` 不会误命中 `Growth`）。

校验器只支持其明确声明的格式和字段；Excel、复杂 SVG 样式或缺少 ID 等无法独立验证的项目必须标记为 `not_verified`/异常，不能伪装成通过。`--write` 仅适用于案例中的 `compliance_checks` 为对象结构的情况；若契约定义为其他类型，去掉 `--write`，保留脚本报告并按原契约字段放置，不得覆盖原字段。它不判断统计方法是否正确，也不代替人工检查科学含义与图面可读性。

### 5.1 抽样记录

在 `compliance_checks.value_sampling` 中按系列和面板记录：

- 1 个数值：`position="only"`；
- 2 个数值：`position="first"` 和 `"last"`；
- 3 个及以上：`first`、`middle`、`last`。

每条记录包含 `series`、`panel`、`position`、`source_cell`、`source_value`、`on_chart_value` 和 `element_id`。校验器会同时核对源单元格、图上数值和图元 ID。抽样是全量映射上的复核，不替代 `content_map.values` 的逐值来源记录。

### 5.2 导出件检查（PNG / PDF）

先检查 `matplotlib` 直接导出的成品，再把 SVG 重新渲染到临时目录做交叉验证：

```bash
# 1) 检查交付的 PNG：结构、尺寸、非背景像素、pHYs 里的 DPI
python3 /skills/weekly-skill/scripts/render_svg.py \
  /app/output/figure.png --check --min-width 800 --min-height 600 --dpi 300 --json

# 2) 检查交付的 PDF：页数、尺寸、文本字符数、墨迹比例、字体，以及关键文字是否真的在文本层
python3 /skills/weekly-skill/scripts/render_svg.py \
  /app/output/figure.pdf --check --expect-text "Mean weight (g)" --json

# 3) 独立复渲染：输出到 work 目录，避免覆盖交付件
python3 /skills/weekly-skill/scripts/render_svg.py \
  /app/output/figure.svg --outdir /app/work/render_check --png --pdf --dpi 300 --json
```

最小宽高应按案例实际画布要求调整。DPI 检查依赖 PNG 的 `pHYs` 物理分辨率元数据；元数据缺失时校验失败/未验证，不能仅凭像素尺寸声称达到 300 dpi。

渲染器按 `cairosvg → resvg-py → resvg → rsvg-convert → inkscape → imagemagick → 浏览器截图` 的顺序尝试；PDF 另有 `svglib+reportlab` 纯 Python 回退。缺 `libcairo` 时 `cairosvg` 会失败但不会中断链路。浏览器截图只提供 PNG，不会伪称 PDF 导出。含中文的图**不要**用 SVG→PDF 的纯 Python 路径替代绘图库导出，字形会丢。渲染或校验失败时保留可编辑 SVG，并在 `exceptions` 中记录工具、错误和已尝试的回退方式。

## 6. 结果、可复现性与状态

- `result.json` 必须保留 `output_contract` 的全部必需字段和原始 `case_id`。不要假定所有案例的契约结构相同，也不要用示例中的字段名替换实际契约。
- 在契约允许的字段中记录 `editable_source`（脚本、SVG、重跑命令）、`export_artifact`（真实路径、尺寸、DPI/色彩元数据及校验状态）、`content_map`、`compliance_checks`、`exceptions` 和 `edit`。
- `reproducibility` 记录源文件路径/工作表、SHA-256、行列数、字段映射、脚本与依赖版本、导出参数、字体、人工修改记录和重跑命令。哈希必须从实际文件计算。
- 若契约允许且表格规模适中，可添加 `source_table`；不得因为示例包含该字段就假定它是每个案例的强制契约字段。
- `status="complete"` 仅在所有必需产物真实存在、契约字段完整且关键校验通过时使用；否则按实际情况使用 `partial` 或契约允许的状态。无法验证不等于通过。

## 7. 使用增益证据

运行：

```bash
python3 /skills/weekly-skill/scripts/gain_evidence.py \
  --result /app/output/result.json \
  --source-root /input --write
```

该脚本统计实际可验证的源单元格映射、SVG ID 覆盖和校验失败项。源数据指纹从 `reproducibility` 中按 `data_fingerprint`、`source_fingerprint`、`sha256`、`source_sha256` 依次读取（大小写与 `sha256:` 前缀会归一），因此按第 6 节把 SHA-256 写进 `reproducibility.sha256` 即可参与配对比较。**没有真实基础 Agent 对照结果时，不计算或宣称效率提升率、人工核查削减率。** 如确有同输入基础 Agent 结果，再运行：

```bash
python3 /skills/weekly-skill/scripts/gain_evidence.py \
  --result /app/output/result.json \
  --baseline-result /app/work/baseline/result.json \
  --source-root /input --write
```

只有两次运行的 `case_id`、源数据指纹 `source_fingerprint` 和 `expected_value_count` 完全一致时，才报告可比的人工复核条目差异。若案例契约不允许记录预期绘制值数量，比较状态保持不可测。耗时差异仅在两次运行都记录了实际 `elapsed_seconds` 时报告。脚本不通过词频、正则猜测或模拟基线来制造收益。`--write` 会向 `result.json` 追加 `gain_evidence` 扩展字段；只有案例契约/评测器允许扩展字段时才使用该选项，否则不加 `--write`，将报告写入契约允许的证据字段。

## 8. 异常处理

| 情况 | 处理方式 |
|---|---|
| 缺少源数据/工单/原始 figure03 来源 | 不补造；保留可完成部分，登记缺失文件与影响，状态降级 |
| 缺列、空值、重复标签或非数值 | 原样记录；按工单决定是否排除/转换，记录每项变更 |
| 单元格值与图上值不一致 | 停止交付为 complete；定位源行列、修正绘图脚本并重跑 |
| SVG ID 不存在或映射不完整 | 修复 SVG 分组/ID 或标记不可验证；不得只靠文字说明通过 |
| 图例语义不清 | 依据图型明确 series/categories/none；无法判断时登记异常 |
| 颜色、轴范围、误差线、显著性或 n 值来源不明 | 不推断；标记未验证并说明缺失证据 |
| 渲染器不可用 | 保留 SVG；PNG/PDF 标记 unavailable，记录尝试过的工具；优先改用绘图库直接导出 |
| 中文显示为方框 | 用 `font_probe.py` 查覆盖；换单一字体或把指数写成 mathtext，并把缺失码位写进 `exceptions` |
| PDF 里中文丢失/字体被替换 | 由绘图库直接导出 PDF（`pdf.fonttype=42`），不要用 SVG→PDF 纯 Python 路径；用 `--check --expect-text` 复核文本层 |
| 系列级 `element_id` 不存在 | 用 `svg_group.py --group series-xxx --match-prefix bar-xxx-` 建组并重新解析确认 |
| PNG DPI 元数据缺失 | 不声称达到目标 DPI；尝试可保留分辨率元数据的渲染器或如实降级 |
| 脚本/依赖缺失 | 检查 `/skills/weekly-skill/scripts/` 和 `environment/resources.yaml`；不得假设本机依赖在评测容器存在 |
| JSON 写入失败/被截断 | 使用临时文件原子写入，重新 `json.loads`；必要时移除非契约要求的大型附加数据，不得删必需字段 |
| 预算接近上限 | 停止非必要美化，优先补齐契约、真实产物、校验结果和异常记录 |

## 9. 最小调用示例

完整可运行示例见 `examples/minimal_case.md`（合成数据，仅演示调用方式，不是平台正式案例结果）。最短路径：

```bash
python3 scripts/font_probe.py --text "Weight (g)" --json      # 1. 字体
python3 chart_source.py                                        # 2. 出图（SVG/PNG/PDF）
python3 scripts/svg_group.py figure.svg --group series-w --match-prefix bar-   # 3. 系列组
python3 scripts/validate_chart.py --result result.json --source-root ../input --svg figure.svg   # 4. 核验
python3 scripts/render_svg.py figure.pdf --check --expect-text "Weight (g)" --json               # 5. 导出件
```

## 10. 最终自检

- [ ] 已读取 `case.json`、`task.md`、工单及原始数据/图像来源。
- [ ] `result.json` 可解析，保留原始 `case_id` 和全部 `output_contract` 字段。
- [ ] 每个绘制数值均有 `source_cell`，且值与真实源单元格一致；未验证项如实标记。
- [ ] 系列层与数值层映射齐全，所有关键 SVG `element_id` 真实存在。
- [ ] 图例按 series/categories/none 的正确语义核对；没有套用“图例数等于分类数”的通用错误规则。
- [ ] 颜色、每面板每坐标轴、双轴范围、单位、误差线、显著性和样本量均按输入证据核对。
- [ ] 每个系列/面板有合规的结构性抽样记录；全量映射仍逐值保留。
- [ ] SVG 可编辑；PNG/PDF 均为实际渲染文件，尺寸和 DPI 只报告已验证的结果。
- [ ] 中文与上下标已用 `font_probe.py` 核对覆盖，PDF 用 `--expect-text` 确认文字真的在文本层。
- [ ] 交付的 PNG/PDF 由绘图库直接导出；SVG 复渲染只写临时目录，没有覆盖成品。
- [ ] figure03（如适用）使用并记录输入指定的原始生物学来源。
- [ ] `reproducibility` 中的哈希、依赖、导出参数和重跑命令来自真实运行。
- [ ] 没有真实 baseline 时不声称使用增益；真实对照必须同案例、同源数据版本。
- [ ] `exceptions` 记录所有缺失、失败和无法验证事项；最终状态与证据一致。
