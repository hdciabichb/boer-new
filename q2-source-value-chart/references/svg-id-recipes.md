# SVG ID 做法（实测）

`content_map` 要求系列级和数值级 `element_id` 都真实存在于 SVG。`matplotlib` 的默认输出只满足一半：给每个柱/扇区自动 ID（如 `patch_3`），但不建系列分组。下面三种做法按可靠性排序，均已在本机实测。

## 1. 图元级：`set_gid`

`bar`、`line`、`wedge`、`scatter` 返回的艺术家对象都支持 `set_gid`，导出后就是 `<g id="...">`。

```python
bars = ax.bar(x, y, label="Control", color="#4C72B0")
for i, b in enumerate(bars):
    b.set_gid("bar-control-%d" % i)

line, = ax.plot(x, y)
line.set_gid("series-control")          # Line2D 支持，直接得到系列组

pts = ax.scatter(x, y)
pts.set_gid("series-scatter")           # PathCollection 同样支持
```

注意：`ax.legend()` 会额外生成 `legend_1` 组，里面的 `line2d_*` 是图例样本，不要把它们当成数据图元。

## 2. 系列级：`svg_group.py` 建组

柱状图和饼图没有天然的系列容器，用随包工具把同系列图元移进一个 `<g>`，工具会重新解析文件确认写入成功。

```bash
python3 scripts/svg_group.py figure.svg --group series-control --match-prefix bar-control-
python3 scripts/svg_group.py figure.svg --group series-count --ids wedge-0,wedge-1,wedge-2
python3 scripts/svg_group.py figure.svg --list      # 打印全部 id
python3 scripts/svg_group.py figure.svg --check     # 重复 id 检查，有重复则退出码 1
```

等价的手写版本（需要 `ET.register_namespace("", "http://www.w3.org/2000/svg")` 保留命名空间，否则 `xlink:href` 引用会断）：

```python
import xml.etree.ElementTree as ET
NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
tree = ET.parse(svg_path)
root = tree.getroot()
parents = {child: parent for parent in root.iter() for child in parent}
members = [el for el in root.iter() if str(el.attrib.get("id", "")).startswith("bar-control-")]
parent, index = parents[members[0]], list(parents[members[0]]).index(members[0])
group = ET.Element("{%s}g" % NS, {"id": "series-control"})
for el in members:
    parent.remove(el)
    group.append(el)
parent.insert(index, group)
tree.write(svg_path, encoding="utf-8", xml_declaration=True)
```

## 3. 校验

```bash
python3 scripts/validate_chart.py --result result.json --source-root ../input --svg figure.svg
```

`svg_element_validation` 会逐条报告 `series` 与 `value` 两层的 `element_id` 是否存在，并把重复 ID 记为失败。`all_exist=false` 时不要用文字说明代替修复。

## 常见坑

- 同一 ID 出现两次：`matplotlib` 在多面板图里会重复 `patch_1`，手写 ID 时加面板前缀（`p1-bar-a`、`p2-bar-a`）。
- 把图例样本 ID 写进映射：`legend_1` 下的 `line2d_19` 是图例符号，不是数据图元。
- 建组后没重新解析：XML 写坏了仍然“看起来”成功，所以工具写完必读一次。
- 文字转曲：`svg.fonttype` 设成 `path` 后文字不再是 `<text>`，图例标签核对会失败，编辑性也丢失。
