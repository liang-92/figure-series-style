---
name: figure-series-style
description: 把一组科研系列示意图冻结成可复用的对象清单、样式配置与结构不变量，按同一套规则生成新增或替换图稿，并逐项比对对象数量、配色、字体、线宽、节点与箭头关系。适用于多图系列统一、单图替换后风格回填、素材复用。
---

# figure-series-style

系列一致不是审美判断，是可数比对：对象 id、出现位置、HEX、线宽 px、节点数、箭头起止关系都要写下、可核。

## 适用与不适用

适用：2 张及以上系列图的画法、图标、配色、字体、线宽统一；已有图新增或替换一张，新图沿用已确认素材与样式。

不适用：单张写实插画/封面/海报；改节点数量、箭头关系、面板顺序的结构改稿；位图翻新；只改文字与双语排版（用 figure-label-bilingual）。

## 输入

必需 `/input/case.json` 与 `/input/task.md`；`/app/environment/resources.yaml` 可选，仅在需要图像模型时读。只有 `input_files[]`/`files[]` 而没有结构化 `figures[]` 时走 manifest 兜底：解析相对路径与 `inputs/`、`inputs/series/`，只取 `series_*.svg`，逐图复制并出 PNG，细节见 `USAGE.md`。

关键字段：`case_id`、`canvas`、`figures[].panels[].nodes[]`（`node_id/object_id/label`）、`figures[].panels[].arrows[]`（`from/to/relation`）、`assets[]`（`asset_id/object_id/symbol/count/role`）、`style_ref`、`output_contract`。可选 `figures[].data_source{schema_id,table,columns,units,sample_size}`，节点可用 `data{column,value,n,unit,channel}` 声明数据到图形通道的映射。

公开 case-0101～0104 全是矢量 SVG，图数为 2/3/2/2；图数会变，禁止写死。新增图必须读冻结的 `style.json` 与 `asset_map.json`，不得重推样式。`figures[]` 的 `svg`/`png` 写相对 `/app/output` 的路径。

## 步骤

1. 读 case 与 task。case 缺失、节点重复、箭头指向不存在节点、资产数量与实际摆放不符，一律 `spec_error`，不猜。
2. 冻结三件套：`python render_series.py --case /input/case.json --out /app/work/frozen --mode vector`，写出 `invariants.json`（面板顺序、节点数、箭头关系、对象计数、画布方向、每图 `layout_signature`）及其同内容别名 `invariant.json`、`asset_map.json`（对象 id、素材 id、科学含义、来源、变体、位置、数量）、`style.json`（HEX、字体族与字号阶梯、线宽、圆角、留白、`defaulted_entries`、`font_resolution`）。
3. 样式缺项按 `configs/style_default.json` 补齐，写 `defaulted_keys` 与 `defaulted_entries`（逐项 `key/value/source/basis`）；`style_params.json` 每行带 `source/defaulted/default_value/basis`；`palette_variant` 取 `color/gray/cvd`。
4. 渲染：`python run_case.py --case /input/case.json --out /app/output`。无可用生图工具时 `backend=vector_fallback`、`style_validation_status=INCONCLUSIVE`；重复运行 SVG 字节相同。
5. 需要新插画时先 `render_series.py ... --mode model`；`lib/capabilities.py` 探测 `resources.yaml`，有工具才走模型并过同一套检查（对象/节点/箭头计数不符只重生成一次，仍不符回退矢量并写 `object_count_mismatch_after_retry`）；无工具写 `backend=vector_fallback`、`fallback_reason` 与 `degradation_path=svg_text_layer_composition`。模型产物不得再用矢量图覆盖，除非明确降级并留痕；模型 SVG 同样产出 `layout_signature`（同探针读取），无 PNG 时按同一画布栅格化预览。
6. 生成后 `python style_check.py --case /input/case.json --out /app/output`：单图合规 + `series/*`（同对象类跨图 fill/stroke-width/font-family/font-size 相等）+ `ids/*`（case/asset_map/SVG `data-*` 三向对齐）。`run_case.py` 另写 `style_params.json`（样式值与来源）、`consistency_report.json`（逐图逐项 expected/actual/status/delta）、`data_mapping.json`（列、单位、样本数、节点到通道）。任一硬项失败即失败；数据契约异常只记 `anomalies` 并降级。
7. 增量/替换图：先 `--freeze /app/work/frozen`，再对新增或替换图 `--frozen /app/work/frozen`；复用冻结 `style.json` 与 `asset_map.json`，偏离冻结值抛 `SpecError`，新增对象标 `new: true`；`manifest.frozen_layout_checks` 逐图核对布局签名（结构几何）。
8. `run_case.py` 自动写 `result.json`，再用 `python contract_guard.py --case /input/case.json --result /app/output/result.json` 验契约；非零退出先修字段。外部编排器若给同一份 case 文件另派 `case_id`（如探针复用主案例输入），用 `--case-id <id>`、同目录 `case_id.txt` 或 `FIGURE_SERIES_CASE_ID` 传入，`case_id_provenance` 记录来源与原始 `input_case_id`；外部清单须按 `USAGE.md` 包装传 `--case-id`/`case_id.txt`，否则契约报 `CASE_ID_MISMATCH`。

## 输出

- `invariants.json`、`invariant.json`、`asset_map.json`、`style.json`：冻结结构（含布局签名）、素材映射与样式依据。
- `figures/<figure_id>.svg` + 同名 `.png`：PNG 是必备预览；`png_preview`、`svg_png_same_canvas`（SVG/PNG/案例画布一致）、`svg_png_content_registration`（PNG 墨迹包围盒对齐 SVG 内容包围盒）任一不符即 `delivery_compliance` fail；`png_audit.py --out` 复核 sha256 与配准，篡改 PNG 被拒绝。
- `diff_report.json`：逐项 expected/actual。
- `style_params.json`、`consistency_report.json`、`data_mapping.json`：均带 `schema_version` 与 UTC 时间；`consistency_report` 逐图含 `layout_signature`。
- `result.json`：`case_id`（+`case_id_provenance`）、`figures`（含 `layout_signature`、`style_facts`、`asset_alignment`、`png_sha256`）、四维 `dimensions`、`limits`、`failures`、`backend`、`image_model_executed`、`image_model`、`degradation_path`、`font_resolution`、`model_retry`。

## 失败与降级

细则见 `USAGE.md`「失败与降级细则」。要点：样式缺项按默认补齐留痕；图数/素材按 case 读取，禁止写死；批量异常只记 `anomalies`；对象数不符重生成一次后回退矢量写 `object_count_mismatch_after_retry`；模型畸形/超时/无工具回退矢量并写 `fallback_reason`、`limits`（`model_output_malformed`、`model_call_timeout`）；字体缺失逐级回退，无字体文件才用 `table:builtin`；长标签按槽位换行，不得挤出面板或画布。

## 自查

1. `python selftest/run_selftest.py`：3 个 mock 各 3 轮，`deterministic=true`、`status=pass`，负例按预期报错，数据异常只记 anomaly 且 `status=ok`、可用图不减；`hidden_risk_probes` 9 项全过（新增/替换图、5 图、动态 id、默认值、字体回退、模型重试/降级、畸形/超时/缺 PNG/错画布/篡改、长标签）。
2. `python baseline_compare.py --case ...`（`--frozen` 可选）：naive整图重画（non-agent 脚本基线，非真实Agent增益）；包根 `gain_report.json` (v0.9.1)绑定见 `USAGE.md`；`--report` 省略写包外。
3. `python compliance_check.py --package .`：文件数、单文件体积、总体积、二进制、符号链接、凭证、frontmatter 八项全过。
4. `selftest/run_mutation_tests.py` 四类篡改全被捕获；`run_font_metrics.py` 与 `png_audit.py --out <dir>` 核对字宽与 PNG 可独立打开。
5. 不得用“看起来一致”作为通过理由；`LIMITS.md` 不免除检查失败。
