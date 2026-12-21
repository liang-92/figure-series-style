# CHANGELOG

## v0.9.1

第四轮复测后最小范围返修（在只读 v0.9.0 冻结包上复制升版；不新增文件，仍 50 文件）：

- P0 绑定：`baseline_compare.py` 增加 `PACKAGE_VERSION = "v0.9.1"` 与 `package_binding()`，包根
  `gain_report.json` 顶层新增 `package_version`、`skill_sha256`、`package_content_sha256` 与
  `package_content_manifest`。内容清单算法 `sha256_manifest_lines_v1`：包根下除 `gain_report.json`
  自身外的 49 个常规文件按 POSIX 相对路径排序，每行 `<file_sha256>  <posix_relative_path>\n` 的
  UTF-8 字节拼接后再取 SHA-256（运行期 `__pycache__/`、`*.pyc` 忽略）。包内不自引用 zip SHA-256；
  zip、包内 `gain_report.json`、`baseline_compare.py` 与 `SKILL.md` 的哈希由包外 `SHA256SUMS.txt` 互证。
  `USAGE.md` 的文档相对命令可在干净副本逐字节复现。
- 诚实口径：`evaluation_mode=non_agent_scripted_baseline`、`agent_arms_executed=false`、
  `usage_gain_is_agent_gain=false` 不变，新增 `real_agent_validation_status="UNVERIFIED"`、
  `real_agent_arms_executed=false`、`real_agent_usage_gain=null`、`usage_gain=0`（未验证哨兵值）；
  `aggregate.gain` 仅是 non-agent 脚本基线差值，不冒充真实 Agent 增益。
- 全量回归：在干净临时副本独立复跑全部 17 个共享案例 × 3 次并输出逐案结构化汇总（`status`、
  `case_id`、`case_id_provenance`、`warnings`、关键结果哈希）；三夹具各 3 次 `CASE_ID_MISMATCH=0`、
  `png_audit.py` 按 `--out` 重定位与结构化失败保持；证据与命令在包外 `fix_report.md`/`evidence/`。
- 真实图像模型仍不可用：主案例保持 `backend=vector_fallback`、`image_model_executed=false`、
  `model_tool_invoked=false`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null`；
  `c601_mismatch_retry` 的受控 stub 不是真实模型。旧 v0.9.0 zip 只读未改动。

## v0.9.0（历史）

第四轮返修（在只读 v0.8.9 冻结包上复制升版，包内文件数保持 50）：

- 包根新增 `gain_report.json`（替换了未在文档引用的静态样例 `selftest/reports/global_style_report.json`）：
  由 `baseline_compare.py` 对 `examples/example_series_3fig.json` + 冻结快照生成，命令见 USAGE，可逐字节
  复现；报告显式写 `evaluation_mode=non_agent_scripted_baseline`、`agent_arms_executed=false`、
  `usage_gain_is_agent_gain=false` 与 `honesty_note`，`frozen_source` 只记快照样式摘要 `frozen_style_digest:<digest>`（与目录位置无关，不含任何路径）。
  `--report` 省略时仍写包外临时目录，包内不建 `reports/`。
- `png_audit.py`：`manifest.json`/`result.json` 里的 `/app/output/...` 绝对路径在本机不存在时自动回退到
  `--out` 下的相对路径（复制输出目录即可直接审计，无需改写 JSON）；PNG 缺失、解码失败、结果哈希不符、
  配准失败统一写入结构化 `failures`/`errors`（含 `figure_id`、`asset`、`resolved_path`、`reason`、
  `failed_checks`），非零退出，不再抛裸 Traceback。
- 标准外部调用包装写入 `USAGE.md`/`README.md`/`SKILL.md`：复扫或评测编排器若给夹具另派清单 `case_id`，
  必须 `--case-id <清单 id>` 或放 `case_id.txt`，`contract_guard.py` 同步传 `--case-id`；不传时仍诚实
  输出 `CASE_ID_MISMATCH`，包内不猜外部 id。
- 文档清理：`SUBMISSION.md` 当前证据不再引用包外历史输出路径（Alpha 机械规则与输出契约回显改为
  包内 `run_case.py` 可复现命令；模型分支改为 `selftest` 受控 stub 结果，历史外部运行明确标注）；
  `LIMITS.md`、`USAGE.md`、`README.md` 同步；`defect_log.md` 表头说明其中的历史外部输出路径均为历史
  运行记录、不充当包内验收依据，D5/D55 的旧报告路径表述已更新。
- `compliance_check.py` 的 SKILL.md 上限从 8 KB 收紧到 7500 字节，与验收口径一致。
- 真实图像模型仍不可用：主案例保持 `backend=vector_fallback`、`image_model_executed=false`、
  `model_tool_invoked=false`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null`。

## v0.8.9

第三轮返修（在只读 v0.8.8 冻结包上复制升版）：

- 布局签名统一由 SVG 探针回读（schema 3.0）：`layout_signature` 只含与文字无关的结构几何——
  canvas、`panel_boxes`（位置/尺寸/顺序/面板字母）、节点槽位（渲染器写入 `data-cx`/`data-cy`，
  缺省时取框中心）、箭头 from/to/relation/锚点/stroke_width/折点数；矢量路径与模型路径共用同一
  探测函数。节点框尺寸、字号、折行与实际绘制折线只进 `text_metrics_signature`（信息字段）。
- 模型路径（`_model_reports`）现在同样回读并写出 `layout_signature`、`object_binding`、
  `object_binding_signature`、`text_metrics_signature`、`style_facts`（fill/stroke/线宽/字体/
  字号/对象计数/关系集）与 `asset_alignment`；工具只写 SVG 时按同一画布栅格化 PNG 预览
  （`png_source=rendered_from_svg`、`limits` 含 `png_preview_rendered_from_svg:<renderer>`）。
- 新增结果字段 `image_model_executed`、`model_tool_invoked`、`image_model{tool, tool_version,
  model, execution_kind, source, calls[output_sha256]}`；`image_model_executed` 仅在真实托管
  生图工具执行时为 true，受控 stub 生成器与矢量回退均为 false，不冒充模型通过。
- 模型输出畸形（非法 XML）不再抛异常：按不符项重试一次，仍失败写
  `fallback_reason=model_output_malformed:*` 与 `limits` 含 `model_output_malformed` 后回退矢量；
  模型超时（默认 150 s，可用 `FIGURE_MODEL_TIMEOUT_SEC` 覆盖）写
  `fallback_reason=model_call_failed:tool_timeout:*` 与 `limits` 含 `model_call_timeout:*`。
- 交付预览增加 `svg_png_same_canvas`（SVG/PNG/案例画布一致）与 `svg_png_content_registration`
  （PNG 墨迹包围盒对齐 SVG 内容包围盒，容差 max(8px, 1%)），并把归一化后的 `png_sha256` 写回
  `manifest.json`；`png_audit.py` 增加 `png_registration` 检查，像素篡改与尺寸篡改都被拒绝。
- 长标签换行预算改为“槽位 62% − 符号 − 3×padding”（原先漏减符号与内边距，长标签会把节点框撑出
  面板与画布）；单词边界用尽时 `textmetrics.wrap_text_hard` 词内硬断，最小字号 0.8 倍仍在字号
  阶梯内。
- `run_case.py` 增加 `--case-id` / 同目录 `case_id.txt` / `FIGURE_SERIES_CASE_ID|CASE_ID` 覆盖机制，
  `result.case_id_provenance` 记录来源与原 `input_case_id`；`contract_guard.py` 同步接受
  `--case-id`。输入文件原样挂载且内嵌 id 与外部清单不同时，由编排器传入显式 id 即可对齐。
- `baseline_compare.py` 默认报告改为包外临时目录（原默认写包内 `reports/gain_report.json`，而包内
  并无 `reports/` 目录，运行会往包里新增文件）；`--report` 仍可显式指定。
- `SKILL.md` 压到 7495 字节（≤7500），失败与降级细则移到 `USAGE.md`；文件数保持 50。
- 自测探针从 7 项增至 9 项：新增 `model_gate_failures`（畸形/超时/缺 PNG 栅格化/错画布 PNG/
  运行后篡改 PNG）与 `long_label_stability`（96 字符标签换行且结构签名不变）。

## v0.8.8

按第二轮本地严格复测（103 共享案例 × 3 次）残余两例返修：`c6011-p4-frozen-add`（主案例）与
`c601_h2_add_6f3a`（边界）。两者在 v0.8.7 均 3/3 次报 `failures=["frozen:<fig>/layout_signature"]`，
而节点数、标签、箭头、素材计数与 `series_audit.consistency_status` 全部通过。

- `render_series.py:_layout_signature()` 拆分。结构摘要只保留与文字无关的几何：canvas、
  `panel_boxes`、节点 id→`panel_id`/`lane`/槽位中心、箭头 from/to/relation 与 stroke_width
  （锚点为槽位中心）。节点框、解析字号、折行数与实际绘制折线改由新增
  `_text_metrics_signature()` 记录，只写 `invariants.json`/`manifest.json`/`result.json` 供阅读，
  不参与失败判定。
- 新增 `object_binding` / `object_binding_signature`：节点槽位→`object_id` 单独摘要，并在
  `frozen_layout_checks.<fig>.object_binding.changes` 中逐节点列出冻结值与当前值。新增图复用同一
  `figure_id` 但把槽位绑定到别的对象时（`c601_h2_add_6f3a` 的 n3/n4），不再被误判为结构变更；
  对象一致性仍由每次运行的 `ids/node_object_map`、`object_counts` 与 `asset_map` 硬校验。
- 冻结结构检查通过时也写一条 `frozen:<fig>/layout_signature` pass 记录，进入
  `diff_report.json` 与 `structure_preserved.evidence`：没失败必须等于“已检查且相等”，而不是“跳过”。
- 新增 `run_case.py:_apply_single_source_status()`：`result.status`、`series_audit.overall_status`
  与四维聚合同源；`series_audit.structure_status` 直接取 `structure_preserved`；另写
  `status_consistency` 与 `status_scope`，已声明的 fail 不会被后续聚合升级为 ok。
- 负向 fixture（包外）：在真实冻结快照上增加一个节点、以及把一条箭头端点移动 +37.5 px，各 3 次
  均报 `frozen:fig_1/layout_signature`，同批 fig_2 仍为 match=true，证明检测强度未用“永远 pass”换。

## v0.8.7

重做冻结补记：从只读 v0.8.6 冻结包重新复制工作目录复现；补记 `series_audit` 两个子报告（consistency/data_mapping）任一 fail 均并入顶层状态、缺素材结构化失败与全部共享边界 `contract_guard.py` 实跑验收；新 zip 以本次冻结字节为准。

- 返修最终复核 P1（系列审计与状态聚合）：`lib/series_audit.py` 将 `node_min_size_px` 改为
  `actual >= floor` 的下限语义（输出 `shortfall_px` / `overshoot_px` / `semantics=floor_inequality_not_equality`）；
  单图没有跨图 global 检查时标 `not_applicable`，不误伤单图案例；`lib/series.py` 与 `style_check.py`
  传递显式 `node_floor`。`run_case.py` 把 `series_audit` 的 fail 合并进 `style_consistency`、
  `checks_failed`、`failures` 与 `status_detail`，并将 `node_min_size_px` 映射为
  `global/node_size_floor`；冻结布局签名变化追加 `frozen:<fig>/layout_signature` 失败项，保证
  顶层非 `ok` 且不出现 status/failures 矛盾。
- 返修最终复核 P1（缺素材结构化失败）：`run_case.py` 捕获输入/SpecError（含 MISSING_ASSET）并写
  `status=failed` 的结构化 `result.json`，含 `case_id`、`figures=[]`、四维合法字段、`failure_code`、
  `missing_object_id`、`declared_object_ids` 与缺失/未声明标记；stderr 无 traceback，退出码非 0。
- 证据口径：无真实图像模型/resources 时 `run_case.py` 写 `backend=vector_fallback`、
  `style_validation_status=INCONCLUSIVE`、`style_validation_reason`、`local_strict_score=null` 与
  `degradation_path=svg_text_layer_composition`；受控 stub 也写 `model_execution_kind=controlled_stub_generator`
  且样式验证保持 `INCONCLUSIVE`，不写成 style pass。
- 字体回退链补充 Linux 候选路径（DejaVu Sans / Noto CJK），缺失字体仍按 requested →
  package_fallback → table_builtin 顺序留痕并写入 SVG 字体栈；自测 `hidden_risk_probes` 7/7 通过。

## v0.8.6

- 样式来源可追溯：`lib/spec.py:resolve_style()` 增 `requested_font_family` 与逐项
  `defaulted_entries`（key/value/source/basis），覆盖顶层样式、`font_scale_pt.<role>`、
  `stroke_width_px.<role>`、`palette` 与 `palette.<token>`；`style_params.json` 20 行每行带
  `source/defaulted/default_value/basis`，顶层 summary 同步 `defaulted_style_keys`、
  `defaulted_entries`、`font_resolution`。
- 字体回退链：`lib/textmetrics.py:configure()` 返回完整 `font_resolution`
  （requested_stack/resolved_family/resolved_path/fallback_level/backend/tried/basis），
  `package_fallback` 把实际回退字体追加进 SVG CSS 字体栈，全部字体缺失时走 `table:builtin`；
  `style_digest` 排除来源元数据与字体绝对路径，避免跨平台漂移。
- 结构门禁与降级：`render_series.py` 用 SVG probe 核对对象数量/节点/箭头/面板顺序；不符图仅重生成
  一次（`model_calls.attempt=2`、`model_retry`），仍不符回退矢量并写
  `object_count_mismatch_after_retry` 与 `limits`；模型提示词增 `[STYLE LOCK]` 禁止写实纹理/渐变/
  阴影/3D；无生图工具时 `degradation_path=svg_text_layer_composition`，产物齐全且状态不变。
- 布局签名与别名：新增 `invariant.json`（与 `invariants.json` 同源），每图写 `layout_signature`
  并在 `manifest.frozen_layout_checks` 对比冻结基线；`result.json` 增
  `degradation_path/defaulted_style_entries/font_resolution/frozen_layout_checks/model_retry/model_gate`
  与逐图 `layout_signature`，`artefacts_written` 纳入 `invariant.json`。
- 冻结/新增/替换：`run_case.py` 冻结模式审计样式改为从冻结 `style.json` 解析，`style_check.py`
  同样支持 `--frozen` 解析预期样式；`baseline_compare.py` 可加 `--frozen`，naive 臂轮换
  调色板/字体/线宽、截断标签、顺序链箭头，保留两组真实产物。
- manifest 兜底兼容真实 `files` 键与 `inputs/series/*.svg` 嵌套路径，识别键加入 `files`，写
  `degradation_path=svg_text_layer_composition`。
- `selftest/run_selftest.py` 新增 7 个 `hidden_risk_probes`（新增图/替换图复用、5 图、动态 id、
  样式默认来源、字体回退链、模型对象数重试与回退、无生图工具降级）全部通过；`series_add_4th.json`
  素材补 `asset_id=A_REAGENT`。不改变 `collect_data_anomalies()` 的 anomaly/status=ok 语义，
  不新增强制降级门禁。包内文件数维持 50。

## v0.8.5

- 数据契约异常改为只记录不阻断：`lib/spec.py` 的 `collect_data_anomalies()` 收集同 schema 列不一致
  `data_column_mismatch`、同列单位不一致 `data_unit_mismatch`、列未声明/绑定或样本数无效等异常，
  不再在 `load_case` 抛 `SpecError`；`result.json` 与 `data_mapping.json` 写入 `anomalies`，
  顶层 `status` 仍由四维与契约决定（可正常交付的批次维持 `status=ok`），`data_mapping.status`
  在存在异常时标 `partial`；异常批次的全部可用图仍照常渲染与校验。
- manifest 缺图不再整批中止：缺的声明图记 `missing` anomaly 并跳过，其余可用图照常写出，
  顶层 `status` 维持 `ok`（仅 PNG 缺失才 fail）；声明图齐全的正常 manifest 批次同样 `status=ok`。
  无 cairosvg/resvg/rsvg-convert 时新增 Pillow 基础形状兜底预览（`render_backend=pillow_fallback`），
  兜底只影响 PNG 预览生成，不改输入 SVG 拷贝与主路径状态。
- 三份审计报告补强：`style_params.json` 增 `figures`、`parameter_count`、`source_counts`；
  `consistency_report.json` 的 summary 增 `figures_checked`、`parameters_checked`；
  `data_mapping.json` 增顶层 `anomalies` 与 summary 的 `sample_size_by_figure`、`channels`、`anomalies`。
- `selftest/run_selftest.py`：正例与示例要求 `result.status=ok`；三条异常探针改为断言
  `anomalies` 命中、顶层 `status=ok`、退出码 0、可用图数量不减少、结构化案例契约 pass，
  并记录每个异常场景的输出文件清单。
- 不新增强制降级门禁；缺图/列不一致/单位不同只记录 anomaly，不降低顶层状态、不误伤正常图。

## v0.8.4

- 补两组可运行示例：`examples/example_series_3fig.json`（3 图、不同标签、CVD 调色板）与
  `examples/example_series_variant.json`（2 图、字符串字体 `Arial`、不同字号/线宽）。两者均无二进制，
  解压后可直接用 `run_case.py` 复跑。
- 自测新增 `asset_variation` 探针：多余但未使用的素材必须保持 `status=ok` / contract pass；
  被绘制但未声明的 `device` 必须报 `object 'device' is drawn but not declared in assets`。
- 字体字符串回归保持：`style_ref.font_family="Arial"` 输出 `font-family="Arial"`，
  `style_params.parameters.font_family=["Arial"]`，不允许 `list("Arial")` 的逐字符序列。
- 字体族比较改为 CSS 语义键：大小写与引号差异不误判（`Arial` = `arial`），不同 family
  （如 `Microsoft YaHei UI`）仍失败；`selftest/run_global_style_tests.py` 增加大小写正例并保留 alias 反例。
- `selftest/run_selftest.py` 新增 `example_suite`：2 图、3 图、样式变体三组示例完整渲染并校验。
- 自测仍为 3 案例 × 3 轮，报告仍在包外；对账口径仍为包内全部文件，本版实测 50 文件。

## v0.8.3

- 自测报告移出提交包：`selftest/run_selftest.py` 默认写到系统临时目录下的
  `figure-series-style_selftest/test_report.json`，并拒绝把 `--report` 指向包内；自测工作目录也在包外创建并清理。
- 包内删除会自我改写的 `selftest/reports/test_report.json`；对账改为按包内实际全部文件重算，
  不再排除任何包内文件。
- `run_font_metrics.py`、`run_global_style_tests.py`、`run_mutation_tests.py` 的默认报告路径同步移到包外，
  避免运行自测类脚本时改写提交包。
- 解压后连跑两次自测，包内文件数与总字节不变；zip 字节与 SHA256 在冻结前唯一确定。

## v0.8.2

- 修复 `lib/spec.py` 将 `style_ref.font_family` 字符串用 `list()` 拆成字符的缺陷：新增
  `normalize_font_family()`，单字体保持原样，多字体先按逗号 split 再 strip；拒绝字符拆分列表。
- `lib/series_audit.py` 的 `style_params.json` 写出前再次规范化字体栈；`style_check.py` 增加
  `font_family_integrity`，`run_case.py` 扫描全部输出 JSON/SVG 的字体字段。
- 字体校验失败时 `style_consistency` 置 fail，`result.json` 的 `contract.status` 置 fail，
  CLI `contract` 不再报 pass。
- 自测仍为 3 案例 × 3 轮；用 `font_family="Arial"` 与 `"Arial, Helvetica"` 临时案例实测通过，
  反例 `A, r, i, a, l` 实测 `contract=fail`。

## v0.8.1

- 对账口径改为“包内全部文件减去 `selftest/reports/test_report.json` 自身”；`measured.files` 仍统计
  全包文件数，`measured.bytes` 不再把正在写入的测试报告算进去，同一目录连跑两次字节稳定。
  该口径已在 v0.8.3 废止：测试报告移出包，改为按包内全部文件重算。
- `match` 改为全部 `checks` 的合取；`runs/cases/deterministic/files/bytes` 任一项 false，
  `match=false` 且自测退出码非 0。

## v0.8.0

- 新增 `lib/series_audit.py`：从已写出的 SVG 与 `diff_report.json` 生成 `style_params.json`、
  `consistency_report.json`、`data_mapping.json`。
- `style_params.json` 固化配色、字号（pt/px）、线宽、图例位置、坐标轴刻度策略、箭头与节点下限，
  每项带来源。
- `consistency_report.json` 逐图逐项给 expected/actual/status/delta，输出每图失败参数、最大偏离，
  并指出偏离最大的图；图例/坐标轴未出现时记 `not_applicable`，不冒充通过。
- `data_mapping.json` 支持 `figures[].data_source` 与节点 `data:{column,value,n,unit,channel}`，
  逐图记录列、单位、样本数和数据到图形通道的映射；未声明时明确写 `not_declared`。
- `lib/spec.py` 增加数据契约：同 `schema_id` 下各图列集合必须一致，同列单位必须一致；违者分别报
  `data_column_mismatch` / `data_unit_mismatch`。
- manifest 模式增加缺图检测：声明的 `series_*.svg` 不在磁盘即报 `missing`，不再静默跳过。
- 自测新增三条实际失败记录（缺图、数据列不一致、单位不同），写入 `selftest/reports/test_report.json`
  的 `failure_cases`。

## v0.7

补题面硬要求 `GITHUB_URL.txt`：第一行仓库 URL，第二行 `SKILL.md`，与 `SUBMISSION.md` 同放提交目录根路径。v0.6 缺此文件，作废，不作为提交件。

## v0.6

提交候选版本。此前内部草稿曾标 `1.0.0`，不作为提交版本号；GitHub 镜像 tag 以本行为准。

首个可交付版本。

新增：

- `lib/spec.py`：case 校验 + `invariants.json` / `asset_map.json` / `style.json` 冻结，素材计数与图稿摆放强校验。
- `lib/layout_engine.py`：纯算术确定性布局，面板网格按面板数自适应（1/2/3/4/5-6 图规则），
  标签换行与 0.95 步长降字号，箭头按边界点与折线走线。
- `lib/svg_writer.py` / `lib/png_writer.py`：同一 primitives 列表的两种序列化。
- `lib/svg_probe.py`：从写出的 SVG 读回结构、颜色、字号、字体、线宽。
- `style_check.py`：13 项/图稿的等式比对，出 `diff_report.json`。
- `run_case.py`：端到端编排，四维 `dimensions` 与 `result.json` 契约自检。
- `contract_guard.py`、`compliance_check.py`、`baseline_compare.py`、`selftest/run_selftest.py`。
- 文档包：README / USAGE / LIMITS / SUBMISSION / innovation / defect_log、references 三篇、examples 两组。

修复（详细证据见 `defect_log.md`）：

- D1 箭头填充多边形 `stroke-width=0` 被误计入线宽集合；符号描边硬编码 1.5。
- D2 素材计数手填 5 次、实际摆放 4 次，被 `build_asset_map()` 拦下。
- D3 长标签溢出节点框：框宽会被槽位上限压到小于标签所需宽度。
- D4 `baseline_compare.py` 集合比较触发 `TypeError`。
- D5 naive 对照的文字准确率因换行插空格被误判。
- D6 稀疏面板节点框过小，视觉空白失衡。

复测（全部本机实跑）：

- selftest 3 案例 × 3 轮 = 9 次，`deterministic=true`，`status=pass`；负例 2/2 按预期报错。
- `style_check`：26 / 52 / 13 项全过；示例案例 26 项全过。
- `baseline_compare`：skill 1.0/1.0/1.0；naive 0.8333/0.4944/0.4444。
- `compliance_check`：六项全过。


## v1.2（第二轮评审修复）

- 新增 `lib/series.py`：跨图逐字段相等 + 三向 id 对齐 + 冻结点参考检查。
- 新增 `lib/capabilities.py`：`resources.yaml` 能力探测，模型路径门禁与 `fallback_reason`。
- 新增 `png_audit.py`：Pillow 独立打开 PNG（size/mode/alpha/IHDR）+ Edge 渲染 IoU 比对。
- 新增 `selftest/run_mutation_tests.py`（4 类变异）、`selftest/run_font_metrics.py`（14 组最坏字形）、
  `selftest/fixture_generator.py` 与 `selftest/fixtures/resources.yaml`。
- 新增案例 `selftest/cases/series_base_3fig.json`、`series_add_4th.json`（冻结 + 增量替换第 4 图）。
- `lib/textmetrics.py` 改双后端（FreeType 真实 advance / 字符表兜底）；`text_width_safety` 曾由 1.14 调到 1.15；第五轮已删除全局系数，见 D10/D16。
- 修复模型分支"先写模型再被矢量覆盖"的假通过问题（D11）。
