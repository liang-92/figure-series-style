---
name: figure-series-style
description: 把科研系列示意图冻结为对象清单、样式配置与结构不变量，按统一规则生成新增或替换图稿，并逐项核对对象数量、配色、字体、线宽、节点与箭头关系；适用于多图系列统一、单图替换风格回填与素材复用。
---

# figure-series-style

系列一致可数：对象 id、位置、HEX、线宽、节点数、箭头关系均落盘可核。

## 适用与不适用

适用：2 张及以上系列统一；新增或替换一张沿用已确认素材与样式。

不适用：单张写实插画/封面/海报；改节点数、箭头关系、面板顺序的结构改稿；位图翻新；只改文字与双语排版（用 figure-label-bilingual）。

## 输入

必需 `/input/case.json` 与 `/input/task.md`；`/app/environment/resources.yaml` 可选，仅在需要图像工具时读。只有 `input_files[]`/`files[]` 而无 `figures[]` 时走 manifest 兜底：解析相对路径与 `inputs/`、`inputs/series/`，只取 `series_*.svg`，逐图复制并出 PNG，见 `USAGE.md`。

关键字段：`case_id`、`canvas`、`figures[].panels[].nodes[]`、`figures[].panels[].arrows[]`、`assets[]`、`style_ref`、`output_contract`；可选 `data_source` 与节点 `data` 映射。

图数从 case 读取，禁止写死。新增图必须读冻结的 `style.json` 与 `asset_map.json`，不得重推样式。`svg`/`png` 写相对 `/app/output` 的路径。

## 步骤

1. 读 case 与 task。case 缺失、节点重复、箭头指向不存在节点、资产数或摆放不符，一律 `spec_error`，不猜。
2. 冻结三件套：`python render_series.py --case /input/case.json --out /app/work/frozen --mode vector`，写出 `invariants.json`（面板顺序、节点数、箭头关系、对象计数、画布方向、每图 `layout_signature`）及别名 `invariant.json`、`asset_map.json`、`style.json`（HEX、字体族与字号阶梯、线宽、圆角、留白、`defaulted_entries`、`font_resolution`）。
3. 样式缺项按 `configs/style_default.json` 补齐并写 `defaulted_keys`、`defaulted_entries`（逐项 `key/value/source/basis`）；`style_params.json` 每行带来源依据；`palette_variant` 取 `color/gray/cvd`。
4. 图像工具分支（先完成第 2-3 步冻结；生成后核对对象计数、HEX、线宽、字体、ids、PNG 配准；不合格重生成一次，否则回退矢量留痕）：
   - 分支 A（Agent 原生图像工具）：读 `resources.yaml` 取工具名并调用自身图像工具，按 `templates/prompt_templates.md` 提示词生成每个新增/统一素材 PNG（至多两次），记录工具名、调用序号、路径、SHA256 到 `model_calls.json`，PNG 放 `/app/work/model_assets/<figure_id>/<asset_id>.png`（或 manifest 指定）。模型图仅嵌入单个素材槽位，不得整图重画；SVG 用 `<image href="assets/model/xxx.png">` 引用，保留节点框、箭头、文本为独立可编辑矢量；冻结 SVG 有同名符号时替换该槽位并复跑 `style_check`。运行 `python run_case.py --case /input/case.json --out /app/output --mode model --model-assets /app/work/model_assets`：运行器校验封存 PNG、登记 `model_calls.json` 与 manifest、嵌入 SVG；缺失或 hash 不符记 `limits` 回退矢量。合格写 `backend=model`、`model_assets_embedded=true`、`image_model_executed=false`、`model_execution_status=not_executed_assets_supplied`、`model_backend_status=agent_tool_assets_accepted`、`validation_scope=agent_tool_model_assets`；仅运行器实际调用图像工具且结果有效才写 `image_model_executed=true`。
   - 分支 B（无工具或生成不合格）：走矢量回退，写 `fallback_reason`、`limits`、`validation_scope=vector_fallback`、`validation_backend=svg_vector`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_vector_fallback`、`model_backend_status=not_available`；直接 `python run_case.py --case /input/case.json --out /app/output`。同一套样式核对实际 SVG（跨图 fill/stroke-width/font-family/font-size、ids 三向对齐、`layout_signature`、结构计数、全局样式），`style_validation_status` 写实际 `pass`/`fail`；重复运行 SVG 字节一致。
6. 模型调用：`render_series.py ... --mode model`（`--generator` 可选）。计数不符重生成一次，否则回退矢量并写 `object_count_mismatch_after_retry`；SVG 产出 `layout_signature`，缺 PNG 按同画布栅格化。
7. 生成后 `python style_check.py --case /input/case.json --out /app/output`：单图合规 + `series/*`（同对象类跨图 fill/stroke-width/font-family/font-size 相等）+ `ids/*`（case/asset_map/SVG `data-*` 三向对齐）。`run_case.py` 另写 `style_params.json`、`consistency_report.json`（逐项 expected/actual/status/delta 与 `style_validation`）、`data_mapping.json`。硬项失败即 fail；数据异常记 `anomalies` 并降级。
8. 增量/替换图：先 `--freeze /app/work/frozen`，再对新增或替换图 `--frozen /app/work/frozen`；复用冻结 `style.json` 与 `asset_map.json`，偏离冻结值抛 `SpecError`，新增对象标 `new: true`；`manifest.frozen_layout_checks` 逐图核对布局签名。
9. `run_case.py` 写 `result.json`，再用 `python contract_guard.py --case /input/case.json --result /app/output/result.json` 验契约；非零退出先修字段。同一 case 另派 `case_id` 时用 `--case-id`、`case_id.txt` 或 `FIGURE_SERIES_CASE_ID`，`case_id_provenance` 记来源；清单输入按 `USAGE.md` 传 `--case-id`/`case_id.txt`，否则契约报 `CASE_ID_MISMATCH`。

## 输出

- `invariants.json`、`invariant.json`、`asset_map.json`、`style.json`：冻结结构、素材映射与样式依据。
- `figures/<figure_id>.svg` + 同名 `.png`：PNG 是必备预览；`png_preview`、`svg_png_same_canvas`、`svg_png_content_registration` 任一不符即 fail；`png_audit.py --out` 以当前目录为根复核 sha256 与配准。
- `diff_report.json`：逐项 expected/actual，含 `style_validation` 逐项证据。
- `style_params.json`、`consistency_report.json`、`data_mapping.json`：带 `schema_version` 与 UTC 时间；`consistency_report` 逐图含 `layout_signature` 与 `style_validation`。
- `result.json`：`case_id`（+`case_id_provenance`）、`figures`（含 `layout_signature`、`style_facts`、`asset_alignment`、`png_sha256`）、四维 `dimensions`、`limits`、`failures`、`backend`、`validation_scope`、`validation_backend`、`image_model_executed`、`model_tool_invoked`、`model_assets_embedded`、`model_execution_status`、`model_backend_status`、`style_validation_status`、`style_validation`、`image_model`、`degradation_path`、`font_resolution`、`model_retry`。`local_strict_score` 固定为 `null`。

## 失败与降级

样式缺项按默认补齐留痕；对象数不符重生成一次后回退矢量写 `object_count_mismatch_after_retry`；模型畸形/超时/无工具/外部图稿不合格均回退矢量并写 `fallback_reason`、`limits`；字体缺失逐级回退，无字体文件才用 `table:builtin`；长标签按槽位换行，不得挤出面板或画布。`style_validation_status` 由实际检查决定；素材嵌入不等于运行器执行图像工具，`png_audit.py --out` 始终以当前输出目录为审计根。

## 自查

1. `python selftest/run_selftest.py`：3 个 mock 案例各 3 轮，`deterministic=true`、`status=pass`；`hidden_risk_probes` 12 项全过（含样式、外部图稿、长标签、重试、Agent 工具、素材嵌入、复制目录审计与回退）。
2. `python baseline_compare.py --case ...`（`--frozen` 可选）：脚本基线比较；`gain_report.json` 随 v0.9.4 绑定版本、`SKILL.md` 与包内容清单哈希，字段与复现命令见 `USAGE.md`。
3. `python compliance_check.py --package .`、`selftest/run_mutation_tests.py`、`selftest/run_font_metrics.py`、`png_audit.py --out <dir>` 均须通过。