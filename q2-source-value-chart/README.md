# source-value-chart：科研数据图表生成与编辑 Skill

作者：hdciabichb ｜ 公开作品：<https://github.com/hdciabichb/boer-new>
赛题：郑州大学第二期 p2 第 02 题「科研数据图表生成与编辑 Skill」（challenge-1bd90d8a）

## 用途

从真实源数据生成科研图表，或按工单编辑已有图表；保留每个图元与源数据字段/单元格之间的映射，输出可编辑 SVG、实际渲染的预览/导出文件，并通过独立脚本核验来源值、SVG ID、图例语义、颜色和坐标轴范围。

本 Skill 不选择统计方法、不计算或推断显著性，也不补造缺失的生物学信息。

## 文件结构

```text
submission/
├── SKILL.md                      # 主入口：触发、流程、规则、异常、自检
├── README.md                     # 本文件：依赖、用法、限制
├── SUBMISSION.md                 # 作品说明（好任务 / 好作品 / 好效果）
├── GITHUB_URL.txt                # 加分项：公开作品地址
├── scripts/
│   ├── validate_chart.py         # 源单元格 ↔ SVG 图元 ↔ 图例/颜色/坐标轴 独立核验
│   ├── render_svg.py             # 多渲染器导出 + PNG/PDF 检查
│   ├── gain_evidence.py          # 可验证映射覆盖率；仅与真实 baseline 配对比较
│   ├── svg_group.py              # 列出/建组/查重复 SVG ID
│   └── font_probe.py             # 按 cmap 检查中文与上下标覆盖，输出 rcParams
├── references/
│   ├── svg-id-recipes.md         # 稳定 ID 与系列分组的实测做法
│   └── style-presets.md          # 期刊风格起点（字号/线宽/配色/留白）
├── examples/
│   └── minimal_case.md           # 最小调用示例（合成数据，非正式案例结果）
└── tests/
    └── test_tools.py             # 工具回归用例
```

所有提交文件均为 UTF-8 文本，无二进制资源、无符号链接。

## 依赖

- Python 3.8+。`validate_chart.py`、`gain_evidence.py`、`svg_group.py` 仅用标准库。
- 绘图：`matplotlib`（首选）。SVG/PNG/PDF 都由它直接导出，字体由它嵌入。
- 可选 SVG 渲染器：`cairosvg`、`resvg-py`、`resvg`、`rsvg-convert`、`inkscape`、ImageMagick、Chromium/Edge 截图。
- 可选 PDF 回退：`svglib` + `reportlab`（仅拉丁字体，含中文的图不要用它出成品）。
- 可选检查增强：`PyMuPDF`（PDF 文本层与墨迹检查）、`fontTools`（字形覆盖）、`Pillow`（非常规 PNG 编码）。
- Excel 源文件解析依赖评测环境中实际可用的 `openpyxl` 或 `pandas`；工具不会假设这些包必然存在。

缺失可选依赖时，脚本报告 `unavailable` / `unverified` / `structural_only`，不会虚报通过。运行前应检查评测环境的 `environment/resources.yaml`。

## 评测环境中的路径

平台安装 Skill 到 `/skills/weekly-skill`。案例输入位于 `/input/case.json`、`task.md` 及其材料目录；工作目录为 `/app/work`；运行产物写入 `/app/output`。提交时确保 `SKILL.md` 位于提交目录根目录。

## 核心工作流

1. 读取实际案例契约、任务、图表工单和源材料；先创建包含全部契约字段及原始 `case_id` 的 `result.json` 骨架。
2. 从真实源文件读取数据，记录字段、单位、行列和版本；为系列和每个绘制值建立双层 `content_map`。
3. `font_probe.py` 确认字体覆盖，再用 `matplotlib` 生成 `chart_source.py` 并直接导出 SVG/PNG/PDF；用 `svg_group.py` 补系列级分组。
4. 根据图型选择图例基准：`series`、`categories` 或 `none`。分组柱状图按系列，饼图按类别。
5. 独立运行 `validate_chart.py`，重新读取可识别源表并检查单元格数值、SVG ID、图例、颜色、坐标轴及抽样覆盖。
6. 运行 `render_svg.py --check` 检查 PNG（尺寸、DPI 元数据、非背景像素）与 PDF（页数、文本层、字体）。
7. 运行 `gain_evidence.py` 记录实际映射覆盖情况。只有同案例、同数据指纹的真实 baseline 才计算增益。
8. 检查 `result.json` 完整性、异常、可复现信息和最终状态。

## 单元格映射格式示例

以下为结构示意，不是平台正式案例数据。CSV 记录行号包含首行表头：

```json
{
  "content_map": {
    "series": [
      {
        "series": "weight",
        "element_id": "series-weight",
        "source_file": "data.csv",
        "data_col": "weight_g",
        "rows": "2-4",
        "unit": "g",
        "panel": "panel-1",
        "axis": "y"
      }
    ],
    "values": [
      {
        "series": "weight",
        "panel": "panel-1",
        "axis": "y",
        "element_id": "bar-control",
        "value": 12.3,
        "source_cell": {"file": "data.csv", "row": 2, "column": "weight_g"},
        "category": "control",
        "color": "#4C72B0"
      }
    ]
  }
}
```

SVG 中必须存在对应的 `id="series-weight"` 和 `id="bar-control"`。源文件值、图上数值和 `content_map` 数值必须一致。

## 工具用法

### 1. 独立核验图表映射

```bash
python3 /skills/weekly-skill/scripts/validate_chart.py \
  --result /app/output/result.json \
  --source-root /input \
  --svg /app/output/figure.svg \
  --write
```

当案例的 `compliance_checks` 为对象结构时，脚本可把重新计算的核验报告写入 `result.json` 的 `compliance_checks.validator`。若契约定义为其他类型，去掉 `--write`。遇到无法读取的源格式、缺失 SVG ID、重复 ID 或数值不一致时，不会标记为通过。

### 2. 导出件检查

```bash
python3 /skills/weekly-skill/scripts/render_svg.py /app/output/figure.png --check \
  --min-width 800 --min-height 600 --dpi 300 --json

python3 /skills/weekly-skill/scripts/render_svg.py /app/output/figure.pdf --check \
  --expect-text "Mean weight (g)" --json

python3 /skills/weekly-skill/scripts/render_svg.py /app/output/figure.svg \
  --outdir /app/work/render_check --png --pdf --dpi 300 --json
```

`--dpi` 检查 PNG 的 `pHYs` 元数据；缺少元数据会报告失败，而不是仅凭像素数量推定 DPI。第三行把 SVG 复渲染到临时目录，避免覆盖绘图库直接导出的成品。

### 3. SVG ID 与系列分组

```bash
python3 /skills/weekly-skill/scripts/svg_group.py /app/output/figure.svg --list
python3 /skills/weekly-skill/scripts/svg_group.py /app/output/figure.svg --check
python3 /skills/weekly-skill/scripts/svg_group.py /app/output/figure.svg \
  --group series-control --match-prefix bar-control-
```

### 4. 字体与中文

```bash
python3 /skills/weekly-skill/scripts/font_probe.py --text "酶活性 (μmol·min$^{-1}$)" --json
python3 /skills/weekly-skill/scripts/font_probe.py --list-cjk
```

### 5. 记录增益证据

```bash
python3 /skills/weekly-skill/scripts/gain_evidence.py \
  --result /app/output/result.json --source-root /input --write
```

没有实际 baseline 时报告 `not_run`，不制造效率提升率。若有相同案例、相同源数据指纹和相同预期绘制值数量的 baseline 结果，再加 `--baseline-result`。

## 状态和限制

- `complete` 仅用于契约完整、必需产物真实存在且关键检查通过的案例。
- 缺失原始材料、无法解析的文件格式、渲染失败或映射不完整应记录在 `exceptions`，并按实际情况使用 `partial`。
- 工具检查文件级数据一致性，不判断统计方法是否正确、实验设计是否成立或生物学解释是否合理。
- 含中文的图必须由绘图库直接导出 PDF；纯 Python 的 SVG→PDF 路径会丢 CJK 字形。
- SVG 中转曲的文字、复杂滤镜、外部链接资源或不支持的图像编码可能无法被机械检查；这些情况应保留人工复核记录。
- figure03 如被工单指定，必须使用输入材料中指定的原始生物学来源；不得以相似图或 AI 生成图替代。

## 快速自检

```bash
python3 --version
python3 /skills/weekly-skill/scripts/validate_chart.py --help
python3 /skills/weekly-skill/scripts/render_svg.py --help
python3 /skills/weekly-skill/scripts/gain_evidence.py --help
python3 /skills/weekly-skill/scripts/svg_group.py --help
python3 /skills/weekly-skill/scripts/font_probe.py --help
python3 -m py_compile /skills/weekly-skill/scripts/*.py
python3 -m unittest discover -s /skills/weekly-skill/tests -v
```
