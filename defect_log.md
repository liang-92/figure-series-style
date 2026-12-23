# 缺陷与修复记录

级别：P0 结构/交付不可用，P1 检查或维度缺口，P2 可读性/维护性。当前版本：v0.9.4。

| 编号 | 级别 | 缺陷现象 | 修复与验证 |
| --- | --- | --- | --- |
| D01 | P1 | 线宽检查把箭头填充多边形的 `stroke-width=0` 计入统计 | 探针只统计非 `none` 描边元素；`figure:<id>/stroke_widths` 与 `global/stroke_width_set` 通过 |
| D02 | P1 | 跨图检查停留在逐图合规，未证明同对象样式完全相等 | 新增 `series/object:<id>/{fill,stroke,stroke_width,font_family,font_size,symbols}`；四类反例可被捕获 |
| D03 | P1 | 节点框随槽位缩窄导致长标签溢出 | 宽度只按标签需要扩展；`label_fit` 与长标签探针通过 |
| D04 | P1 | 素材只比数量，未防止对象与素材错配 | `ids/{node_object_map,asset_occurrences,symbol_binding,no_orphan_nodes}` 三方对账；交换 id 的反例失败 |
| D05 | P1 | `layout_signature` 混合了结构几何与文字度量 | 拆分为结构几何签名、`object_binding` 与仅信息性的 `text_metrics_signature`；冻结回填与替换用例通过 |
| D06 | P1 | `result.status` 与 series audit 汇总可能不一致 | 单一聚合器 `_external_status(dimensions)` 同时写 `result.status` 与 `series_audit.overall_status` |
| D07 | P1 | PNG 预览与 SVG 画布/内容可能不一致 | 新增 `png_preview`、`svg_png_same_canvas`、`svg_png_content_registration`；`png_audit.py` 可拒绝篡改 PNG |
| D08 | P1 | 模型畸形/超时/缺预览未覆盖降级 | 增加受控失败用例；回退矢量并记录 `fallback_reason`、`limits`、`model_retry` |
| D09 | P1 | 外部 `case_id` 覆盖后契约可能不一致 | 支持 `--case-id`、`case_id.txt`、`FIGURE_SERIES_CASE_ID`，`case_id_provenance` 留痕 |
| D10 | P1 | `png_audit.py` 按绝对输出路径读取时无法重定位 | 以 `--out` 为根解析相对路径，失败写结构化 `failures`/`errors`（v0.9.4 进一步收紧，不读取目录外旧绝对路径） |
| D11 | P1 | `gain_report.json` 缺少当前包版本与内容哈希绑定 | 新增 `package_version`、`skill_sha256`、`package_content_sha256`、`package_content_manifest`；复现命令可字节复现 |
| D12 | P1 | 文档含无关元叙述与旧版本引用 | 全包文档改为中性产品说明；版本引用统一到当前版本；旧冻结包只读保留 |
| D13 | P0 | 矢量回退时 `style_validation_status` 固定写 `INCONCLUSIVE`，未对实际 SVG 执行完整核对 | 对实际输出运行同一套检查，按结果写 `pass`/`fail`；输出 `validation_scope=vector_fallback`、`validation_backend=svg_vector`、`image_model_executed=false`、`model_backend_status=not_available` 与逐项 expected/actual/status 证据 |
| D14 | P1 | 模型输出缺少清晰的接收外部图稿入口 | 新增 `--model-dir`；按冻结三件套与 `style_check` 校验，合格采用，缺失/失败回退矢量并写 `external_model_output_rejected` |
| D15 | P2 | 受控生成命令与外部图稿的 `model_execution_kind` 语义混淆 | 区分 `external_model_artifact`、`generator_override`、`managed_image_tool`；`image_model_executed` 仅在运行器实际执行图像工具调用且结果有效时为 true，素材嵌入另记 `model_assets_embedded` 与 `model_execution_status` |
| D16 | P1 | 能力探测只支持 `resources.yaml` 顶层 `key:value` 且要求 `shutil.which`，Agent 原生工具名/嵌套映射被判不可用 | `lib/capabilities.py` 解析顶层与嵌套映射、内联 `{type: tool, name: ...}` 与工具列表，CLI 可执行优先于 Agent 工具，返回 `mode=cli|agent_tool`、`tool`、`source`；缺失资源仍返回 `no_resources_yaml` |
| D17 | P1 | 无图像工具时无法接收运行时图像工具生成的素材并嵌入可编辑 SVG | 新增 `--model-assets` 与 `/app/work/model_assets` 自动发现；校验并封存 `<figure_id>/<asset_id>.png`/manifest，以单个 `<image href="assets/model/...">` 替换素材槽位，保留节点框/箭头/文本矢量层；登记 `model_calls.json` 与 manifest；缺失、PNG 非法、hash 不符或门禁失败回退矢量并留痕；新探针 `agent_tool_capability` 与 `model_asset_embedding` 覆盖 |
| D18 | P1 | 复制输出目录后 `png_audit.py` 仍按 manifest/result 旧绝对路径读取，篡改 PNG 漏检 | 以 `--out` 为唯一审计根，旧绝对路径只提取 `figures/...` 或 `assets/...` 尾部重映射到当前 `--out`；缺失即失败；逐个重算 SHA-256 并校验 result 与 manifest 期望及冲突；输出 `audited_files`、`resolved_paths`、expected/actual/resolved_path；自测覆盖复制目录干净、篡改、缺失、改路径、相对路径与期望冲突 |
| D19 | P1 | 素材嵌入路径把“接收既有素材”记成 `image_model_executed=true`，语义易误读为运行器实际执行图像工具 | 拆分字段：素材被接收并嵌入写 `model_assets_embedded=true`、`image_model_executed=false`、`model_tool_invoked=false`、`model_execution_status=not_executed_assets_supplied`；仅实际调用运行时图像工具且产出有效结果才置 `image_model_executed=true`；矢量回退与四类素材拒绝均保持 `backend=vector_fallback`、`image_model_executed=false`、`model_assets_embedded=false` |

验证入口：`selftest/run_selftest.py`、`selftest/run_mutation_tests.py`、`selftest/run_font_metrics.py`、`compliance_check.py`、`png_audit.py --out <dir>`。当前 3 个正例 × 3 轮、负例、失败用例、示例套件与 12 项 hidden_risk_probes 均通过。