# LIMITS

## 任务边界

- 仅处理结构化系列示意图（矢量 SVG/PNG 预览）；不处理写实插画、照片翻新、海报或没有 `figures[]` 的复杂结构改稿。
- 只改文字与双语排版的位图任务请使用 `figure-label-bilingual`。
- 结构（节点数量、箭头关系、面板顺序、画布方向/尺寸）是硬不变量，不会被样式步骤改写。

## 运行时能力

- 图像工具能力由 `resources.yaml` 与 `lib/capabilities.py` 探测，支持 CLI 可执行文件（`mode=cli`）与 Agent 原生工具名（`mode=agent_tool`，含嵌套映射与 `{type: tool, name: ...}`）；未声明或不可用时，运行器使用确定性矢量渲染，不伪造工具调用记录。
- Agent 原生工具的后端由执行 Agent 在运行时调用；运行器不直接调用该工具，只接收 `--model-assets` 或 `/app/work/model_assets` 下的素材 PNG 并校验。该路径的 `model_assets_embedded=true`、`model_execution_status=not_executed_assets_supplied`、`image_model_executed=false` 明确表示“素材被接收并嵌入”而非运行器实际执行图像工具；仅运行器实际调用运行时图像工具并产出有效结果时才置 `image_model_executed=true`。模型素材只能占用单个素材槽位（`<image>`），节点框、箭头与文本保持独立可编辑矢量元素，不得用整图替换整幅面板。
- 模型素材缺失、PNG 非法、hash 不符、槽位未知或样式门禁失败时记 `limits` 并回退确定性矢量；`model_calls.json` 保留尝试记录与状态，不把被拒绝素材记为已采用。
- 通过 `--model-dir` 导入外部整图 SVG 时，运行器只执行复制、结构/样式校验和封存；`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_artifact_imported`，`validation_scope=external_model_artifact`。
- 外部图稿必须提供每张图的 `<figure_id>.svg`；缺失、结构不符或样式检查失败都会回退矢量并写入 `fallback_reason` 与 `limits`。
- 运行器不安装、不联网下载字体或图像工具；字体缺失时按声明字体栈逐级回退，全部缺失时使用 `table:builtin` 宽度表。

## 校验语义

- `style_validation_status` 由实际写出的 SVG 检查结果决定，取值范围只有 `pass` / `fail`。无图像工具时 `validation_scope=vector_fallback`、`validation_backend=svg_vector`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_vector_fallback`、`model_backend_status=not_available`；素材被拒绝回退时同样为 `vector_fallback` 且 `image_model_executed=false`。
- `png_audit.py --out` 始终以当前 `--out` 为审计根，不读取记录中指向目录外的旧绝对路径；复制目录后篡改、删除、改路径或 manifest/result 期望冲突均按实际文件判定，审计输出 `audited_files` 与 `resolved_paths`。
- `consistency_report.json` 与 `diff_report.json` 保存逐项 `expected/actual/status`；`style_check.py` 对单图合规、跨图对象样式、ids 三向对齐与 `layout_signature` 做等式检查。
- `palette_delta_e` 使用 CIEDE2000 计算三对分类色最小色差，阈值 10。
- `local_strict_score` 固定为 `null`；不输出打分或排名。

## 输入形状限制

- 结构化案例必须包含 `case_id` 与 `figures[]`；缺核心键时写 `status=fail` 结果并保留错误说明。
- manifest 兜底模式只读取 `series_*.svg` 并复制输出，不做结构化样式重建；四维中未执行的维度记 `not_checked`。
- 数据映射（`data_source`、节点 `data`）出现缺失列、单位或样本量异常时只记 `anomalies` 与 `data_mapping.json`，不阻断正常图交付。
- PNG 预览由实际写出的 SVG 栅格化（或 Pillow 基础回退）生成并做画布与内容配准审计；复杂滤镜、渐变不会被渲染，模型素材仅以单个 `<image>` 槽位参与预览。

## 基线与报告边界

- `gain_report.json` 是两个脚本臂（冻结样式路径 vs 脚本化重画）的产物差异，不是图像模型效果测量。
- `gain_report.json` 不能包含 zip 自身 SHA-256（自引用）；zip、包内 `gain_report.json` 与 `baseline_compare.py` 的 SHA-256 在交付目录 `SHA256SUMS.txt` 中并列记录。
- 复现 `gain_report.json` 时需使用相同的包内文件内容（除 `gain_report.json` 自身）与相同 Python 标准库环境；`package_content_manifest` 排除了临时 `__pycache__/` 与 `*.pyc`。