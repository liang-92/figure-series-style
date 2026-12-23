# CHANGELOG

## v0.9.4
- `png_audit.py` 以 `--out` 为唯一审计根：相对路径按当前目录归一，目录内绝对路径直接使用，旧绝对路径只提取 `figures/...`/`assets/...` 尾部重映射到当前 `--out`，绝不读取目录外旧路径；缺失即失败；逐个重算 SHA-256 并比对 result 与 manifest 期望及二者冲突；新增 `audited_files`、`resolved_paths` 与失败项 `expected_sha256`/`actual_sha256`/`resolved_path`。
- 素材嵌入字段语义修正：运行器接收 `--model-assets` 并校验嵌入时写 `model_assets_embedded=true`、`image_model_executed=false`、`model_tool_invoked=false`、`model_execution_status=not_executed_assets_supplied`；仅运行器实际调用运行时图像工具且结果有效才置 `image_model_executed=true`。矢量回退与素材拒绝回退保持 `backend=vector_fallback`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_vector_fallback`。
- `selftest/run_selftest.py` 扩充 `model_asset_embedding` 探针：覆盖素材嵌入字段诚实性、未知槽位与非法 PNG 回退、复制目录干净/篡改/缺失/改路径/相对路径/期望冲突的 PNG 审计，以及 `audited_files`/`resolved_paths` 均位于复制目录内。
- 文档、`result.json`、manifest 与 `model_calls.json` 同步新字段；`baseline_compare.py` 与 `gain_report.json` 绑定 v0.9.4。

## v0.9.3

- `lib/capabilities.py` 与 `lib/model_adapter.py` 探测支持两类图像后端：CLI 可执行文件（`mode=cli`，保留 `shutil.which` 路径）与 `resources.yaml` 声明的 Agent 原生工具名（`mode=agent_tool`）；解析顶层与嵌套映射、内联 `{type: tool, name: ...}` 与工具列表，结果写 `available/mode/tool/source/key/declared`，`resources.yaml` 缺失仍返回 `no_resources_yaml`，不伪造调用。
- `SKILL.md` 步骤 4 改写为两条分支：分支 A（Agent 原生图像工具）直接调用自身工具按素材级提示词生成 PNG、记录 `model_calls.json` 并通过 `--model-assets` 交给运行器嵌入可编辑 SVG；分支 B（无工具或生成不合格）确定性矢量回退并记 `validation_scope=vector_fallback`。
- `run_case.py` / `render_series.py` 新增 `--model-assets <dir>` 并自动发现 `/app/work/model_assets`：支持 `<figure_id>/<asset_id>.png` 与 manifest；校验 PNG 头、声明 SHA-256、对象槽位后复制到 `figures/assets/model/`，在 `layout_engine.py` 以单个 `<image class="symbol model-asset">` 替换该素材槽位，保留节点框、箭头与文本；同时写 `model_calls.json` 并在 manifest/result 登记 `model_calls_sha256`、`model_assets`。缺失/非法/hash 不符/结构或样式门禁失败回退矢量并写 `limits`，不崩溃。
- `lib/svg_writer.py`、`lib/png_writer.py`、`png_audit.py`、`run_case.py` 支持 `<image>` 写出、SVG 栅格化贴图与 bbox 配准；模型素材路径仍经过 `style_check.py` 与 `png_audit.py`；该版把素材嵌入记为模型执行，v0.9.4 已将嵌入标记与运行器实际执行字段拆分。
- 新增 hidden_risk_probes：`agent_tool_capability`、`model_asset_embedding`（含 manifest 单素材部分嵌入、hash 不符与缺失回退、冻结复用、PNG 审计与确定性），`hidden_risk_probes` 共 12 项；文件数仍为 50，`SKILL.md` 上限随包调整为 8000 字节。
- `baseline_compare.py` 与 `gain_report.json` 升版绑定 v0.9.3。

## v0.9.2

- 清理全包无关元叙述，统一为中性产品文档与字段说明。
- 矢量回退路径改为对实际 SVG 输出执行完整样式一致性核对，`style_validation_status` 只写 `pass`/`fail`；新增 `validation_scope`、`validation_backend`、`model_backend_status` 与逐项 `style_validation` 证据。
- `style_check.py` 新增 `figure:<id>/layout_signature` 检查与 `summarize_style_validation()`；`run_case.py` 将证据写入 `result.json`、`diff_report.json` 与 `consistency_report.json`。
- 新增 `--model-dir` 外部模型图稿入口：校验合格采用，缺失/结构或样式失败回退矢量并记录 `fallback_reason`/`limits`；`model_execution_kind` 使用 `external_model_artifact` / `generator_override` / `managed_image_tool`。
- `baseline_compare.py` 与 `gain_report.json` 升版绑定 v0.9.2：`package_version`、`skill_sha256`、`package_content_sha256`、`package_content_manifest`。
- 新增 hidden_risk_probes：`style_validation_and_external_model`，覆盖矢量逐步证据、外部图稿接收、错误图稿回退、篡改输出判 fail；文件数仍为 50。

## v0.9.1

- `gain_report.json` 显式绑定包版本、`SKILL.md` 哈希与包内容清单哈希；补充逐字节复现命令。
- 强化 `png_audit.py` 的 `--out` 重定位与结构化失败输出；清理当前证据中的包外历史路径。
- `SKILL.md` 压缩并保持在 7500 字节上限内；保持文件数 50。

## v0.9.0

- 包根加入可复现的脚本基线报告 `gain_report.json` 与 `baseline_compare.py` 默认包外输出。
- `layout_signature` 拆分为结构几何签名、对象绑定签名与仅作信息字段的文字度量签名。
- PNG 预览同画布与内容配准校验、篡改拒绝；模型畸形/超时/缺预览的降级路径补齐。
- 长标签换行预算修复；外部 `case_id` 覆盖与 `case_id_provenance` 记录。

## v0.8.8

- 冻结结构检查区分通过/失败并留 evidence；`result.status` 与 `series_audit.overall_status` 同源。
- 跨图对象样式、素材 ids 三向对齐与全局样式检查完整落盘。

## v0.8.0

- 建立 `style.json`、`asset_map.json`、`invariants.json` 三件套，支持系列冻结、增量图与替换图。
- 实现确定性 SVG/PNG 双写出、CIEDE2000 调色板检查与全套 selftest。