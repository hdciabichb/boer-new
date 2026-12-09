# Evidence — local acceptance run (案例 A)

这不是官方测评结果。这是本仓库 Skill 在本机跑一次完整流程后留下的产物，用来证明"模板真的被套用、导出件与页数一致、逐页可核对"。

## 这一册是什么

| 项 | 值 |
|---|---|
| 案例 | 从零套版：真实 16:9 学术模板（12 个版式 / 58 个占位符 / Calibri 主题）+ 论文原文改编 |
| 论文 | Tumeh et al., *Nature* 2014, doi:10.1038/nature13954（PD-1 阻断与 adaptive immune resistance） |
| 页数 / 时长 | 10 页 / 600 秒 |
| 源材料 | `paper.pdf`（16 页）、从论文第 7、8 页导出的 Figure 1 / Figure 2 |
| 产物 | `presentation.pdf` 10 页；`previews/slide-001.png … slide-010.png` |

## 怎么复跑

仓库根目录即技能根目录：

```bash
python scripts/audit_deck.py init-result --case /input/case.json --output /app/output/result.json
python scripts/audit_deck.py inspect-pptx --pptx /input/template.pptx --report /app/work/template_inspection.json
python scripts/apply_template.py --plan /app/output/deck_plan.json --template /input/template.pptx \
  --output-dir /app/output --min-font-pt 12
python scripts/render_deck.py --pptx /app/output/presentation.pptx --output-dir /app/output \
  --expected-slides 10 --exporter auto --review /app/work/page_review.json --require-reviewed
python scripts/audit_deck.py audit --case /input/case.json --output /app/output \
  --template /input/template.pptx --expected-slides 10 --expected-seconds 600 --min-font-pt 12 \
  --report /app/output/audit_report.json
```

## 需要说明的三点

1. **导出环境**：本次本机没有 LibreOffice / PowerPoint，`--exporter auto` 走了受限渲染器（python-pptx 解析 + PyMuPDF 直绘），中文字形取自系统 Microsoft YaHei。行宽与 Office 自动换行仍有差异，正式复核应在有 Office 的环境再看一遍最密的两页（第 3、7 页）。
2. **PDF 体积**：上传的 PDF 做过一次字体子集化压缩（10 页、页面与文字未变），原始导出为 17 MB。
3. **第 4 页构图**：竖版 Figure 1 在 6.0×3.38 in 的图片占位符里按高适配（约 2.66×3.38 in），左侧留白是图幅与版式容器的取舍，不是拉伸或裁切事故。
