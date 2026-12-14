# 样式规范

## 1. 全部数值化，禁止形容词

`style.json` 只接受可比较的值：颜色写 `#RRGGBB`，字号写 `pt`，线宽与圆角写 `px`，留白写画布短边的比例。
"简洁""学术风""现代化"这类词不得出现在配置里，出现即视为无配置。

## 2. 调色板三套并存

| variant | 用途 | 约束 |
| --- | --- | --- |
| `color` | 默认彩色图 | 主色、辅色、强调色需与 `ink` 有足够对比 |
| `gray` | 黑白印刷 | 只允许亮度区分，禁止靠色相辨认 |
| `cvd` | 红绿色觉障碍 | 采用 Okabe-Ito 系 HEX，不得使用红绿对立配色 |

三套都随包交付，`style.json.palette_variants` 里同时存在；实际使用哪套写 `palette_variant`，
渲染时由 `--palette-variant` 覆盖并如实记录。

## 3. 字号阶梯

- 面板标签：`panel_label`（默认 12 pt）
- 节点标签：`node`（默认 10 pt）
- 注释：`note`（默认 7.5 pt）

当标签放不进节点框时，按 0.95、0.9、0.85、0.8 逐级下调，最小不低于 `note`。
`style_check.py` 的 `font_size_ladder` 检查会验证每个渲染字号都能用
`pt × dpi/72 × 0.95^k` 还原，出现阶梯外字号即失败。

## 4. 线宽

`stroke_width_px` 分 `panel`、`node`、`arrow` 三档。探针只统计 `stroke` 不为 `none` 的元素，
因此箭头填充多边形的 `stroke-width="0"` 不参与比对——这一条是 D1 缺陷的修复结果（见 `defect_log.md`）。

## 5. 留白与对齐

- 画布外边距 = `padding_ratio × min(W,H)`。
- 面板间距 = 外边距 × 0.6，且不小于 12 px。
- 节点框在槽位内居中，宽度上限为槽位宽的 62%，保证箭头有可见的走线空间。
- 节点框宽度只会因标签需要而变宽，不因槽位变窄而缩到标签放不下——D3 缺陷即此条。

## 6. 文字宽度估算

不读字体文件，按字符类别映射宽度系数（CJK 1.0 em，大写 0.66，数字 0.55，小写 0.52，窄字符 0.32），
再乘 `text_width_safety`（默认 1.15）作为真实字体的安全余量。这样同一输入在任何机器上几何一致，
同时真实字体渲染时仍有 14% 余量不会溢出。

# 校验规则

`style_check.py` 读的是**写进磁盘的 SVG**，不是渲染函数的返回值。每条规则都是 expected 与
actual 的等式，`diff_report.json` 里逐条留证。

## 1. 结构类（对应"科学内容完整保留"）

| 检查项 | expected 来源 | actual 来源 |
| --- | --- | --- |
| `orientation` | `invariants.canvas.orientation` | `<svg data-orientation>` |
| `canvas_size` | `invariants.canvas.width_px/height_px` | `<svg width/height>` |
| `panel_order` | `invariants.figures[].panel_order` | `rect.panel[data-order]` 排序后的 `data-panel-id` |
| `node_count_per_panel` | `invariants.panel_node_counts` | 每个 `rect.node` 的 `data-panel-id` 计数 |
| `relations` | `invariants.relation_set` | 每个 `polyline.arrow` 的 `data-from/data-to/data-relation` |
| `node_ids` | `invariants.node_order` | 每个 `rect.node` 的 `data-node-id` |

比对是集合/序列相等，不是子集。少一个节点、多一条箭头、面板顺序被换，都会失败。

## 2. 样式类（对应"画法与配色字体统一"）

| 检查项 | 规则 |
| --- | --- |
| `palette` | 所有 `fill`/`stroke` 的 HEX 必须属于当前 palette 变体 + `none`；越界颜色逐条列出 `off_palette` |
| `stroke_widths` | 非 `none` 描边的宽度集合必须 ⊆ `style.stroke_width_px` |
| `font_family` | 文本的 `font-family` 取值必须与 `style.font_family` 拼出的回退链完全一致（不允许某张图换字体） |
| `font_size_ladder` | 每个字号必须能还原为 `pt × dpi/72 × 0.95^k`，否则列出 `outside_ladder` |
| `label_fit` | 每行标签宽度（含 1.15 安全系数）不得大于节点框宽度 |
| `labels_present` | 每个 `rect.node` 至少有一个 `text.label` |

## 3. 对象类（对应"对象与素材用对"）

| 检查项 | 规则 |
| --- | --- |
| `object_counts` | 单张图稿内每个 `object_id` 的节点数必须等于 `asset_map` 在该图稿的摆放数 |
| `node_ids` | 节点 id 集合与 case 一致，防止模型"补"一个同类对象 |
| `asset_map.count` | 在写盘前由 `build_asset_map()` 校验，声明数与实际摆放数不等即 `SpecError` |

## 4. 交付类（对应"交付与配置合规"）

`run_case.py` 在写完 `result.json` 后立刻用 `contract_guard.py` 校验契约，并检查
`invariants.json`、`asset_map.json`、`style.json`、`manifest.json`、`diff_report.json` 是否齐全、
每张 SVG 是否非空。PNG 缺失记为 `partial` 而不是 `fail`，同时写入 `limits`，不隐瞒。

## 5. 判定口径

- 任一检查 `fail` → 整体 `status=fail`，退出码 1。
- `partial`（如无 PNG）→ 维度记 `partial`，不冒充 `pass`。
- 报告中禁止出现"基本一致""视觉上统一"这类措辞；只写 expected/actual 与判等结果。

# 素材登记规范

## 1. 一条素材记录必须写满六个字段

| 字段 | 含义 | 不允许的写法 |
| --- | --- | --- |
| `asset_id` | 素材在包内的稳定标识 | 与对象名混用、带序号语义如 `cell2` |
| `object_id` | case.json 中节点引用的对象 id | 按显示名称推断 |
| `symbol` | `assets/symbols.json` 中的符号名 | 写"学术风图标"这类形容词 |
| `count` | 全图稿中的出现次数 | 省略、或与实际摆放不一致 |
| `role` | 科学含义，一句话 | 空字符串 |
| `allowed_variants` | 允许的变化维度 | 无限制的 `["any"]` |

## 2. 计数规则

`count` 由 `asset_map.json` 与图稿逐点比对得出，不是手填的上限。校验发生在 `build_asset_map()`
写盘之前：声明 5 次、实际摆 4 次，直接 `SpecError("asset 'A_PROC' declares count=5 but the
figures place it 4 times")`，渲染不启动。这条规则在 `selftest/cases/mock_4fig.json` 的建设过程中
真实拦下过一次手填错误（见 `defect_log.md` D2）。

## 3. 变体边界

- `size`：只允许等比缩放，缩放后最短边不得低于 `node_min_height_px`。
- `rotation`：只允许 0/90/180/270，禁止任意角，禁止镜像。
- 颜色不是变体：同一 `object_id` 在任何图稿里都必须取同一组 HEX。

## 4. 新增素材的流程

1. 在 case.json 的 `assets[]` 里登记六字段。
2. 在 `assets/symbols.json` 里给出 24×24 归一化的 `circle/polygon/rect/line` 组合；
   SVG 与 PNG 两个写出器共用这一份几何，避免矢量与预览不一致。
3. 跑 `render_series.py`，若 `asset_map.json.entries[].count` 与图稿不符会直接报错。
4. 跑 `style_check.py`，确认 `object_counts` 检查项 expected==actual。

## 5. 未使用素材

`asset_map.json.declared_but_unused` 记录声明了但没有任何摆放的素材。该字段非空不算失败，
但必须在报告里说明：要么是案例预留素材，要么是登记遗留，二者都要写明，不得默认忽略。
