# 图表样式预设（起点，不是期刊官方规范）

这些数值是科研图常见的稳妥区间，用来快速得到"不刺眼、能排版"的默认样式。**目标期刊若有 Author Guidelines，以其为准**；本文件不声称与任何期刊的官方模板逐项一致。

## 1. 单栏 / 双栏画布

| 用途 | 宽度 | 高度 | 备注 |
| --- | --- | --- | --- |
| 单栏 | 3.3 in (84 mm) | 2.5–3.0 in | 字号 7–8 pt |
| 1.5 栏 | 4.7 in (120 mm) | 3.2–3.8 in | 字号 8–9 pt |
| 双栏 | 6.9 in (175 mm) | 4.0–5.0 in | 字号 9–10 pt |
| 多面板 | 7.0–7.2 in | 5.0–6.5 in | 面板间距 > 轴标签宽度 |

导出：PNG 300 dpi（位图预览/投稿系统），PDF 矢量（排版），SVG 保留文字（后续编辑）。

## 2. 字号与线宽

```python
matplotlib.rcParams.update({
    "font.size": 9,
    "axes.titlesize": 10,
    "axes.labelsize": 9,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 8,
    "axes.linewidth": 0.8,
    "lines.linewidth": 1.2,
    "lines.markersize": 4,
    "xtick.major.width": 0.8,
    "ytick.major.width": 0.8,
    "xtick.major.size": 3,
    "ytick.major.size": 3,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
})
```

误差线：`elinewidth=0.9`、`capsize=3–4`、`capthick=0.8`。

## 3. 配色

定性色（≤6 类，色盲友好，取自 Okabe–Ito 与 Tableau 常见取值）：

| 用途 | 十六进制 |
| --- | --- |
| 蓝 | `#4C72B0` |
| 橙 | `#DD8452` |
| 绿 | `#55A868` |
| 红 | `#C44E52` |
| 紫 | `#8172B3` |
| 灰（对照/背景） | `#8C8C8C` |

- 连续量用 `viridis` / `cividis`，不用 `jet`；发散量用 `RdBu_r` 或 `coolwarm`，并让 0 居中。
- 灰度打印可辨：同时改变明度或加纹理/标记形状，不只靠色相区分。
- 图中颜色必须与 `compliance_checks.color_mapping` 里登记的值一致（校验器按 `fill`/`stroke` 逐项比对）。

## 4. 常见图型的默认选择

| 图型 | 图例基准 | 轴检查 |
| --- | --- | --- |
| 分组柱状图 | `series`（处理组） | y 数值轴 + x 类别轴 `categories` |
| 折线图（多系列） | `series` | y 数值轴；x 若为时间/浓度则数值轴 |
| 散点（按类别着色） | `categories` | 两个数值轴 |
| 饼图 / 环形图 | `categories` | 无坐标轴 |
| 箱线图 | `series` 或 `none`（单组时） | y 数值轴 |
| 热图 | 色标即图例，`basis="none"` 或按行/列分组 | 两轴类别 `categories` |

## 5. 排版细节

- 轴标签写"变量 + 单位"：`Mean weight (g)`、`酶活性 (μmol·min$^{-1}$)`；单位用 mathtext 写指数，避免字体缺码位。
- 显著性符号、P 值、`n` 只能来自原始材料或工单；没有就留空并登记 `exceptions`。
- 面板编号用 `a`/`b`/`c`，左上角，字号与正文一致。
- 图例不压数据：优先放面板外侧或留白区，不用半透明遮挡。
- 导出前检查：`bbox_inches="tight"` 之后画布尺寸是否仍符合栏宽要求。
