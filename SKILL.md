---
name: figure-series-style
description: 把一组科研系列示意图冻结成可复用的对象清单、样式配置与结构不变量，再按同一套规则生成新增或替换的图稿，并在生成后逐项比对对象数量、配色、字体、线宽、节点与箭头关系。适用于多图系列统一、单图替换后风格回填、素材复用与交付配置。
---

# figure-series-style

系列图的风格一致性不是审美判断，是可数的比对：同一系列里每个对象的 id、每次出现的位置、每种颜色的 HEX、每条线的 px、每个节点的数量和每条箭头的起止关系都必须写下、可核。本技能把"看起来一致"换成"逐项相等"。

## 适用与不适用

适用：2 张及以上系列图的画法、图标、配色、字体、线宽统一；已有图新增或替换一张，新图沿用已确认素材与样式。

不适用：单张写实插画/封面/海报；改节点数量、箭头关系、面板顺序的结构改稿；位图翻新；只改文字与双语排版（用 figure-label-bilingual）。

## 输入

必需：`/input/case.json`（图稿清单、素材清单、参考样式、output_contract）与 `/input/task.md`。环境信息见 `/app/environment/resources.yaml`（可选，只在需要图像模型时读）。

如果平台只给 `input_files[]` 清单而没有结构化 `figures[]`，不要伪造对象 id：`run_case.py` 会走
manifest 兜底，只把 `series_*.svg` 当图，逐图复制 SVG 并出 PNG，顶层状态写 `partial`，细节写 `status_detail`。

case.json 关键字段：

- `case_id`、`canvas{width_px,height_px,orientation}`
- `figures[].panels[].nodes[]`：`node_id`、`object_id`、`label`
- `figures[].panels[].arrows[]`：`from`、`to`、`relation`
- `assets[]`：`asset_id`、`object_id`、`symbol`、`count`、`role`
- `style_ref`：`palette`、`palette_variant`、`font_family`、`font_scale_pt`、`stroke_width_px`、`corner_radius_px`、`padding_ratio`
- `output_contract`：键；自述放 `output_contract_self`

## 平台真实案例形态（公开清单）

公开数据集里的 `case-0101`～`case-0104` 输入清单显示，四例全部是矢量 SVG，不含位图：

- 01-01：`series_a.svg`、`series_b.svg`、`style.json`（2 图）；
- 01-02：`series_a.svg`、`series_b.svg`、`series_c.svg`、`style.json`（3 图）；
- 01-03：2 张系列 SVG、`style.json`、`assets_map.json` 加 `sample_tube.svg`、`incubator.svg`、`plate_reader.svg`；
- 01-04：2 张系列 SVG、`style.json`、`terms.csv`。

案例图数会变，禁止写死 2 图或 4 图；新增图必须读已冻结的 `style.json` 与 `asset_map.json`，
不得重新推导样式。`figures[]` 的 `svg`/`png` 一律写相对 `/app/output` 的路径，例如
`figures/fig_1.svg`，不写宿主机绝对路径。

## 步骤

1. 读 `/input/case.json` 与 `/input/task.md`。case 缺失、节点重复、箭头指向不存在的节点、资产数量与实际摆放不符，一律停止并报 `spec_error`，不要猜。
2. 冻结三件套（生成任何像素之前）：`python render_series.py --case /input/case.json --out /app/work/frozen --mode vector`。它先写 `invariants.json`（面板顺序、每面板节点数、箭头关系、对象计数、画布方向）、`asset_map.json`（对象 id、科学含义、素材来源、允许变体、出现位置、数量）、`style.json`（HEX 调色板、字体族与字号阶梯、线宽、圆角、留白比例）。
3. 样式缺项按包内 `configs/style_default.json` 补齐，并把补齐的键写进 `style.json.defaulted_keys`，报告里注明"采用默认"。着色方案按 `palette_variant` 取 `color` / `gray` / `cvd`，色觉障碍备选始终随包交付。
4. 渲染图稿：`python run_case.py --case /input/case.json --out /app/output`。默认矢量合成（`backend=vector`），同一输入重复运行产生字节相同的 SVG。
5. 需要新插画素材时，先跑 `render_series.py ... --mode model`：`lib/capabilities.py` 探测 `/app/environment/resources.yaml`（另查 `/input/...`、包内 `environment/`），有生图工具才走模型路径，产物必须过同一套检查；没有则 `backend=vector_fallback` 并写 `fallback_reason=no_image_tool:<原因>`。模型产物写完后不得再用矢量图覆盖。
6. 生成后逐项校验：`python style_check.py --case /input/case.json --out /app/output`。除单图合规外，必须通过 `series/*`（同一对象类跨图 fill/stroke-width/font-family/font-size 完全相等）与 `ids/*`（case 节点、asset_map、SVG `data-*` 三向对齐）。任一失败即按失败分支处理，不靠肉眼放行。
7. 新增或替换单图：先 `--freeze /app/work/frozen` 冻结已有图，再对增量图 `--frozen /app/work/frozen`，新图读取冻结的 `style.json` 与 `asset_map.json`；偏离冻结值抛 `SpecError`，新增对象须标 `new: true`。
8. 写 `result.json`（`run_case.py` 自动写）并用 `python contract_guard.py --case /input/case.json --result /app/output/result.json` 验证契约，非零退出则先修字段再谈画质。

## 输出

- `/app/output/invariants.json`、`asset_map.json`、`style.json`：冻结结构、素材映射、样式配置。
- `/app/output/figures/<figure_id>.svg`：可编辑矢量图稿；同名 `.png` 为必备预览，`result.json` 逐图同时列 `svg` 与 `png` 两条路径。预览缺失、不是合法 PNG、或尺寸与 case 画布不一致，`delivery_compliance` 直接 fail。
- `/app/output/diff_report.json`：逐项比对结果，`status` 为 `pass`/`fail`，含 expected/actual。
- `/app/output/result.json`：`case_id`、`figures`、四维 `dimensions`、`limits`、`failures`、`backend`、`style_digest`。

## 失败与降级

- 参考样式不完整：按默认值补齐并记 `defaulted_keys`，报告中写明依据，不得虚构 HEX 或字号。
- 图稿数量与素材清单变化：一切按 `case.json` 循环，禁止写死 3 张或 4 张、禁止按对象名猜素材 id。
- 对象数量不符（生成结果比 invariants 多或少）：判失败，重生成一次；仍不符则回退矢量合成，并在 `limits` 写 `object_count_mismatch_after_retry`。
- 图像模型把示意图改写成写实图：提示词里写死"保持示意风格、线稿或色块表达、不增加写实纹理"；仍跑偏则弃用该图，改走矢量。
- 字体缺失：按 `style.json.font_family` 逐级回退，`font_family` 首项缺失不算失败，但必须在 `result.json` 里报告实际使用的字体族。
- 生图工具缺失或超时：降级矢量合成，`backend=vector_fallback`，写明原因；不得伪造生成图。
- 预算耗尽（单案例 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens）：先交已完成的图，其余写进 `limits`。

## 自查方法

1. `python selftest/run_selftest.py`：3 个 mock 案例各跑 3 次，出 `selftest/reports/test_report.json`，必须 `deterministic=true`、`status=pass`，且两个负例按预期报错。
2. `python baseline_compare.py --case ...`：naive 对照，结构保真度、文字准确率、样式一致性三项都要有差值，出 `reports/gain_report.json`。
3. `python compliance_check.py --package .`：文件数、单文件体积、总体积、二进制、符号链接、凭证、frontmatter 六项必须全过。
4. 反例必须能失败：`python selftest/run_mutation_tests.py` 对已渲染图做线宽 1.6、近色填充、交换对象 id、字号 14.4 四类篡改，`summary.status` 必须为 `pass`（即全部被捕获）。
5. 字宽：`python selftest/run_font_metrics.py` 输出最坏字形的实测/查表比与相对余量；`python png_audit.py --out <dir>` 用 Pillow 独立打开每张 PNG，核对尺寸、模式、alpha 与 SVG 覆盖框，不依赖 Edge。
6. 冻结点复用：`selftest/cases/series_base_3fig.json` 冻结后跑 `series_add_4th.json`，manifest 的 `style_reused_from_frozen` 必须为 true 且 `frozen_snapshot_sha256` 齐全。
7. 不得用“看起来一致”作为通过理由；LIMITS 的限制不免除检查失败。