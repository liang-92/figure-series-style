# 三条创新点

## 1. 结构冻结先于绘制：invariants.json 是唯一结构真源

**基础做法**：把 case 交给生图模型，提示词里写"保持原有结构"，生成后靠人眼比对。

**我们的做法**：渲染开始前先把结构写成 `invariants.json`——面板顺序、每面板节点数、箭头
`from/to/relation` 三元组集合、对象计数、画布方向与尺寸——落盘。渲染器只允许消费这份文件，
`style_check.py` 再从**写出的 SVG** 里读回同样的量做等式比对（`panel_order`、`node_count_per_panel`、
`relations`、`node_ids`、`canvas_size`），任何一项不等即 `fail`。模型没有机会"顺手优化"结构，
因为它不参与结构生成；即便引用模型生成素材，也只是生成单个符号，不生成整幅面板。

**证据位置**：`lib/spec.py:build_invariants()`、`reference/invariant-check.md` 第 1 节、
`selftest/cases/mock_4fig.json` 的 4 图稿 × 13 项 = 52 项检查全过（`selftest/reports/test_report.json`）。

## 2. 单几何双写出器：矢量与预览不可能分叉

**基础做法**：SVG 用一套代码画，PNG 用另一套（或另一次模型生成），两者靠人眼保证一致。

**我们的做法**：`layout_engine.py` 输出扁平的 primitives 列表（rect/circle/polygon/line/polyline/text），
`svg_writer.py` 与 `png_writer.py` 各自只是这份列表的序列化器。因此预览不会偏离矢量文件，
而 `style_check.py` 的探针读的是 SVG 文件本身——检查对象与交付对象是同一个文件，
不存在"检查通过但交付品不同"的缝隙。

**证据位置**：`lib/layout_engine.py:build_figure()` 返回 `{primitives, metrics}`；
`lib/svg_writer.py:render_svg()` 与 `lib/png_writer.py:write_png()` 均只依赖该列表；
`lib/svg_probe.py` 逐元素读回 `fill/stroke/stroke-width/font-family/font-size/data-*`。

## 3. 确定性度量：同一输入两次运行产出字节相同的图，样式值可反算

**基础做法**：用真实字体测宽度、按字典遍历顺序写属性、把时间戳写进产物，于是同一输入两次
运行的结构指标不一致，"可重复"只能是口号。

**我们的做法**：三处去掉不确定性——(a) 文本宽度优先用 FreeType 读真实 advance width，安全系数为 1.0；只有字体文件不可读时才退回逐字符最坏宽度表；(b) 属性按固定顺序输出、数值统一
`num()` 格式化，产物不含时间戳；(c) 字号走 `pt × dpi/72 × 0.95^k` 的阶梯，`font_size_ladder`
检查能反算每个渲染字号是否来自配置，而不是来自渲染器的临时决定。

**证据位置**：`lib/textmetrics.py`、`lib/svg_writer.py:num()`、`style_check.py:_allowed_font_sizes()`；
`selftest/reports/test_report.json` 中 3 案例 × 3 次运行的 `svg_hashes` 完全一致（`deterministic: true`）。


## 第四点：色板差异用 CIEDE2000 计算，不写没有公式的 ΔE

色板不是“看起来有区别”就算通过。`style_check.py:delta_e_2000()` 按 Sharma、Wu 与 Dalal（2005）
的 CIEDE2000 公式（eq. 1–22）计算，参考实现是 `colour-science/colour` 的 `delta_E_CIE2000`；
D65 白点、sRGB 分段线性化、a′ 的 G 修正、色相角与 RT 项都按原文实现。检查对象是
primary/secondary/accent 三对分类色，阈值取 ΔE00 ≥ 10：这是把两类颜色视为“可区分”的保守下限，
低于 10 时即使色相不同，在缩略图和小图例块上也不可靠。

当前 color 色板的最小值是 secondary–primary 的 **30.607**（另两对为 51.118、43.976），
不是早前报告里没有公式出处的 16.477。这个数字由 `diff_report.json` 的
`palette_delta_e` 检查输出，算法与阈值都落在代码里，随色板变化自动重算。

## 第五点：把“一致”变成可证的相等关系

跨图一致性最容易写成"每张图都合规"——这是逐图检查，不是系列检查。本包的做法是把同一对象类在
所有出现位置上的样式字段读回来，要求**完全相等**，并给出四个必须失败的反例（线宽 1.6、近色填充、
交换对象 id、字号 14.4）。反例跑不过就说明检查没做，这一点写进了自测而不是文档承诺。

## 第六点：素材对齐按 id 三方对账

数量相等挡不住"把 A 的素材摆到 B 的位置"。本包把 case 节点清单、`asset_map.json`、SVG 的 `data-*`
三方按 id 对齐，交换两个对象的 `data-object-id` 会同时触发 `ids/node_object_map` 与
`series/object:<id>/symbols` 报错。素材正确性因此从"数个数"变成"对号入座"。

