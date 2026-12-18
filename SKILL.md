---
name: figure-series-style
description: 把一组科研系列示意图冻结成可复用的对象清单、样式配置与结构不变量，再按同一套规则生成新增或替换的图稿，并在生成后逐项比对对象数量、配色、字体、线宽、节点与箭头关系。适用于多图系列统一、单图替换后风格回填、素材复用与交付配置。
---

# figure-series-style

系列一致不是审美判断，是可数比对：对象 id、出现位置、HEX、线宽 px、节点数、箭头起止关系都要写下、可核。

## 适用与不适用

适用：2 张及以上系列图的画法、图标、配色、字体、线宽统一；已有图新增或替换一张，新图沿用已确认素材与样式。

不适用：单张写实插画/封面/海报；改节点数量、箭头关系、面板顺序的结构改稿；位图翻新；只改文字与双语排版（用 figure-label-bilingual）。

## 输入

必需 `/input/case.json` 与 `/input/task.md`；环境信息 `/app/environment/resources.yaml` 可选，只在需要图像模型时读。只有 `input_files[]` 或 `files[]` 没有结构化 `figures[]` 时走 manifest 兜底：解析相对路径及 `inputs/`、`inputs/series/` 嵌套路径，只挑 `series_*.svg`，逐图复制并出 PNG，顶层 `status=ok`（仅 PNG 缺失时 fail；缺图记 `anomalies`），细节写 `status_detail`。

关键字段：`case_id`、`canvas`、`figures[].panels[].nodes[]`（`node_id/object_id/label`）、`figures[].panels[].arrows[]`（`from/to/relation`）、`assets[]`（`asset_id/object_id/symbol/count/role`）、`style_ref`、`output_contract`。可选 `figures[].data_source{schema_id,table,columns,units,sample_size}`，节点可用 `data{column,value,n,unit,channel}` 声明数据到图形通道的映射。

公开 case-0101～0104 全是矢量 SVG，图数为 2/3/2/2；图数会变，禁止写死。新增图必须读冻结的 `style.json` 与 `asset_map.json`，不得重推样式。`figures[]` 的 `svg`/`png` 写相对 `/app/output` 的路径。

## 步骤

1. 读 case 与 task。case 缺失、节点重复、箭头指向不存在节点、资产数量与实际摆放不符，一律 `spec_error`，不猜。
2. 冻结三件套：`python render_series.py --case /input/case.json --out /app/work/frozen --mode vector`，写出 `invariants.json`（面板顺序、节点数、箭头关系、对象计数、画布方向、每图 `layout_signature`）及其同内容别名 `invariant.json`、`asset_map.json`（对象 id、素材 id、科学含义、来源、变体、位置、数量）、`style.json`（HEX、字体族与字号阶梯、线宽、圆角、留白、`defaulted_entries`、`font_resolution`）。
3. 样式缺项按 `configs/style_default.json` 补齐，写 `defaulted_keys` 与 `defaulted_entries`（逐项 `key/value/source/basis`）；`style_params.json` 每行带 `source/defaulted/default_value/basis`；`palette_variant` 取 `color/gray/cvd`。
4. 渲染：`python run_case.py --case /input/case.json --out /app/output`。无可用生图工具时 `backend=vector_fallback`、`style_validation_status=INCONCLUSIVE`；重复运行 SVG 字节相同。
5. 需要新插画时先 `render_series.py ... --mode model`；`lib/capabilities.py` 探测 `resources.yaml`，有工具才走模型且过同一套检查（对象/节点/箭头计数不符先重生成一次，仍不符回退矢量并写 `object_count_mismatch_after_retry`）；无工具写 `backend=vector_fallback`、`fallback_reason` 与 `degradation_path=svg_text_layer_composition`（SVG 文本层合成降级）。模型产物不得再用矢量图覆盖，除非重试/检查失败明确降级并留痕。
6. 生成后 `python style_check.py --case /input/case.json --out /app/output`：单图合规 + `series/*`（同对象类跨图 fill/stroke-width/font-family/font-size 相等）+ `ids/*`（case/asset_map/SVG `data-*` 三向对齐）。`run_case.py` 另写三份报告：`style_params.json`（配色、字号、线宽、图例位置、刻度策略及来源）、`consistency_report.json`（逐图逐项 expected/actual/status/delta，指出偏离最大的图）、`data_mapping.json`（每图列、单位、样本数、样本数来源、节点到通道）。任一硬项失败即失败，不靠肉眼放行；数据契约异常只记 `anomalies` 并降级，不打断正常图。
7. 增量/替换图：先 `--freeze /app/work/frozen`，再对新增或替换图 `--frozen /app/work/frozen`；复用冻结 `style.json` 与 `asset_map.json`，偏离冻结值抛 `SpecError`，新增对象标 `new: true`；`manifest.frozen_layout_checks` 逐图核对布局签名（结构几何）。
8. `run_case.py` 自动写 `result.json`，再用 `python contract_guard.py --case /input/case.json --result /app/output/result.json` 验契约；非零退出先修字段。

## 输出

- `invariants.json`、`invariant.json`、`asset_map.json`、`style.json`：冻结结构（含布局签名）、素材映射、样式与默认值依据。
- `figures/<figure_id>.svg` + 同名 `.png`：同名 PNG 是必备预览；缺失、非法 PNG、尺寸不符，`delivery_compliance` 直接 fail。
- `diff_report.json`：逐项 expected/actual。
- `style_params.json`、`consistency_report.json`、`data_mapping.json`：均带 `schema_version` 与 UTC 时间；`consistency_report` 逐图含 `layout_signature`。
- `result.json`：`case_id`、`figures`、四维 `dimensions`、`limits`、`failures`、`backend`、`degradation_path`、`style_digest`、`defaulted_style_entries`、`font_resolution`、`model_retry`。

## 失败与降级

- 参考样式不完整：按默认补齐并记 `defaulted_keys` 与逐项 `defaulted_entries`（值、来源、依据），不虚构 HEX 或字号。
- 图数/素材变化：按 case 循环，禁止写死 2/3/4 图，禁止按对象名猜素材 id；`asset_id` 与 `object_id` 原样取自 case。5 图实测见自测 `figure_count_5`。
- 批量异常（只记录、不误伤正常图）：manifest 声明的 `series_*.svg` 缺图记 `missing` 并跳过；同 `schema_id` 下 `columns` 不一致记 `data_column_mismatch`；同列单位不一致记 `data_unit_mismatch`；外加列未声明、绑定/样本数无效等。全部写入 `result.json.anomalies` 与 `data_mapping.json.anomalies`，顶层 `status` 仍按四维与契约判定（可交付时维持 `ok`），其余图照常交付并保持各自检查通过。正常批次 `status=ok`。
- 对象数不符：判失败，重生成一次；仍不符回退矢量并写 `object_count_mismatch_after_retry`。
- 模型跑偏：提示词写死“保持示意风格、线稿或色块、不增写实纹理”；仍偏则弃用该图。
- 字体缺失：按 `font_family` 逐级回退，`font_resolution` 记录 requested_stack / resolved_family / resolved_path / fallback_level / basis；无可用字体文件时才用 `table:builtin`，首项缺失不算失败。
- 生图工具缺失/超时：降级矢量文本层并写 `fallback_reason` 与 `degradation_path=svg_text_layer_composition`，不伪造生成图。
- 预算耗尽（单案例 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens）：先交已完成图，其余写 `limits`。

## 自查

1. `python selftest/run_selftest.py`：3 个 mock 各 3 轮，`deterministic=true`、`status=pass`，负例按预期报错，缺图/列/单位异常记 anomaly 且顶层 `status=ok`、可用图不减；`hidden_risk_probes` 7 项全过（新增图、替换图、5 图、动态 id、默认值依据、字体回退、模型重试/无工具降级）。
2. `python baseline_compare.py --case ...`（可加 `--frozen <dir>`）：naive 整图重画对照，结构、文字、样式三项都要有差值，报告写指定 `--report` 路径。
3. `python compliance_check.py --package .`：文件数、单文件体积、总体积、二进制、符号链接、凭证、frontmatter 八项全过。
4. `python selftest/run_mutation_tests.py` 四类篡改必须全被捕获；`python selftest/run_font_metrics.py` 与 `python png_audit.py --out <dir>` 核对字宽与 PNG 独立可开。
5. 不得用“看起来一致”作为通过理由；`LIMITS.md` 的限制不免除检查失败。