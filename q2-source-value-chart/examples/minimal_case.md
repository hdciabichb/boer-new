# 最小调用示例

> **这是示例，不是平台正式案例的结果。** 数据为合成值，只用来演示调用顺序与产物形态。正式案例必须读取 `/input` 下的真实材料，并按该案例的 `output_contract` 写 `result.json`。

## 1. 输入

`input/data.csv`（3 行数据，第 1 行表头，故首条记录是第 2 行）：

```csv
group,weight_g
control,12.3
treated_a,15.8
treated_b,9.4
```

`task.md` 只有一句：按 `group` 画 `weight_g` 柱状图，导出 SVG/PNG(300 dpi)/PDF，y 轴单位 g。

## 2. 出图脚本

`chart_source.py`：

```python
import csv, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
matplotlib.rcParams.update({"svg.fonttype": "none", "pdf.fonttype": 42,
                            "font.size": 9, "axes.spines.top": False, "axes.spines.right": False})
rows = list(csv.DictReader(open("input/data.csv", encoding="utf-8")))
fig, ax = plt.subplots(figsize=(3.3, 2.6))
bars = ax.bar([r["group"] for r in rows], [float(r["weight_g"]) for r in rows], color="#4C72B0")
for r, b in zip(rows, bars):
    b.set_gid("bar-" + r["group"].replace("_", "-"))
ax.set_ylabel("Weight (g)")
ax.set_ylim(0, 18)
fig.tight_layout()
for ext, kw in (("svg", {}), ("png", {"dpi": 300}), ("pdf", {})):
    fig.savefig("figure." + ext, format=ext, **kw)
```

三条产物都由 `matplotlib` 直接写出，字体随 PDF 嵌入。

## 3. 补系列级分组

`matplotlib` 只给了每个柱子的 ID，没有系列组：

```bash
python3 scripts/svg_group.py figure.svg --group series-weight --match-prefix bar-
# {"status": "ok", "group": "series-weight", "moved": ["bar-control","bar-treated-a","bar-treated-b"], "group_present": true}
```

## 4. `result.json`（节选）

```json
{
  "case_id": "example-minimal",
  "status": "complete",
  "expected_value_count": 3,
  "editable_source": {"svg": "figure.svg", "script": "chart_source.py"},
  "export_artifact": {"png": "figure.png", "pdf": "figure.pdf", "dpi": 300},
  "content_map": {
    "series": [{"series": "weight", "element_id": "series-weight", "source_file": "data.csv",
                "data_col": "weight_g", "rows": "2-4", "unit": "g", "panel": "panel-1", "axis": "y"}],
    "values": [
      {"series": "weight", "panel": "panel-1", "axis": "y", "element_id": "bar-control",
       "value": 12.3, "source_cell": {"file": "data.csv", "row": 2, "column": "weight_g"},
       "category": "control", "color": "#4C72B0"}
    ]
  },
  "compliance_checks": {
    "legend_count": {"basis": "none", "legend_items": []},
    "axis_check": [
      {"panel": "panel-1", "axis": "y", "data_range": [9.4, 15.8], "axis_range": [0, 18],
       "ylabel": "Weight (g)", "unit": "g"},
      {"panel": "panel-1", "axis": "x", "xlabel": "group",
       "categories": ["control", "treated_a", "treated_b"]}
    ],
    "value_sampling": [{"series": "weight", "panel": "panel-1", "position": "first",
                        "element_id": "bar-control",
                        "source_cell": {"file": "data.csv", "row": 2, "column": "weight_g"},
                        "source_value": 12.3, "on_chart_value": 12.3}]
  }
}
```

要点：单系列柱状图没有图例，就写 `basis="none"` 并给空的 `legend_items`；若图里调用了 `ax.legend()`，则要改成 `basis="series"` 且 `legend_items=["weight"]`，否则校验器会报 `legend_count` 失败（它去 SVG 里找不到图例文字）。

## 5. 核验

```bash
python3 scripts/validate_chart.py --result result.json --source-root input --svg figure.svg
# status: pass  failures: []

python3 scripts/render_svg.py figure.pdf --check --expect-text "Weight (g)" --json
# ok: true, pages: 1, text_characters: 74, fonts: ["DejaVuSans", ...]

python3 scripts/render_svg.py figure.png --check --min-width 800 --min-height 600 --dpi 300 --json
# ok: true, width: 990, height: 780, dpi_x: 300.0
```

`validate_chart.py` 退出码 0 表示所有声明的映射都在真实源表和 SVG 里对上了；退出码 1 表示有失败项，`failures` 会指出是哪一类（`source_cell_validation`、`svg_element_validation`、`legend_count`、`color_mapping`、`axis_check`、`value_sampling`、`expected_value_coverage`）。
