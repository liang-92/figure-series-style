# figure-series-style v0.9.4

把一组科研系列示意图冻结为可复用的结构不变量、对象素材映射与样式配置，并按同一套规则生成新增或替换图稿。所有一致性结论都来自写出的 SVG/PNG 文件与逐项 expected/actual 检查，而不是主观描述。

## 适用场景

- 2 张及以上系列图需要统一配色、字体、线宽、对象画法与布局。
- 已有系列图新增一张或替换其中一张，新图必须沿用已确认的样式与素材。
- 输入是结构化 `figures[]` 案例，或只带 `input_files[]`/`files[]` 的清单式案例。

不适用：单张写实插画、海报、照片翻新；需要改变节点数量、箭头关系或面板顺序的结构改稿；纯位图文字与双语排版任务。

## 快速开始

```bash
# 1. 冻结样式/素材/结构不变量（可选，用于后续增量复用）
python render_series.py --case examples/example_series_3fig.json --out /tmp/series_frozen --freeze /tmp/series_frozen --mode vector

# 2. 无图像工具时：确定性矢量路径
python run_case.py --case examples/example_series_3fig.json --out /tmp/series_out

# 3. Agent 原生图像工具：调用工具生成素材 PNG 后交给运行器嵌入与校验
python run_case.py --case examples/example_series_3fig.json --out /tmp/series_asset_out \
  --mode model --model-assets /app/work/model_assets

# 4. 受控外部图稿：导入整图 SVG 并校验
python run_case.py --case examples/example_series_3fig.json --out /tmp/series_model_out \
  --mode model --model-dir /path/to/model_svg_directory

# 5. 独立复核样式与 PNG
python style_check.py --case examples/example_series_3fig.json --out /tmp/series_out
python png_audit.py --out /tmp/series_out
python contract_guard.py --case examples/example_series_3fig.json --result /tmp/series_out/result.json
```

## 工具优先与矢量回退

- 图像能力探测支持两类后端：`resources.yaml` 声明的 CLI 可执行文件（`mode=cli`）与 Agent 原生工具名或嵌套映射 `{type: tool, name: ...}`（`mode=agent_tool`）；探测只报告声明，不伪造调用。
- 有 Agent 原生图像工具时，执行 Agent 调用工具按素材级提示词生成 PNG，保存到 `/app/work/model_assets/<figure_id>/<asset_id>.png` 或 manifest 指定位置，再通过 `--model-assets` 交给 `run_case.py`：运行器校验并封存 PNG、登记 `model_calls.json` 与输出 manifest，把素材作为单个 `<image href="assets/model/...">` 槽位嵌入 SVG，同时保留节点框、箭头路径与文本层为独立可编辑矢量元素；缺失、PNG 非法或 hash 不符记 `limits` 后回退确定性矢量。该入口只验证并嵌入交付的素材，不声称运行器执行了图像工具。
- 也支持通过 `--model-dir` 导入外部生成的整图 SVG；校验通过才采用，失败或缺失回退矢量并记录 `fallback_reason` 与 `limits`。
- 无图像工具时直接使用确定性矢量渲染，并对实际产出运行同一套样式一致性检查。
- `result.json` 与 `consistency_report.json` 明确区分验证范围：
  - `validation_scope=vector_fallback`、`validation_backend=svg_vector`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_vector_fallback`、`model_backend_status=not_available`
  - `validation_scope=agent_tool_model_assets`、`validation_backend=svg_vector`、`model_assets_embedded=true`、`image_model_executed=false`、`model_tool_invoked=false`、`model_execution_status=not_executed_assets_supplied`、`model_backend_status=agent_tool_assets_accepted`（素材校验与结构/样式门禁通过时；仅运行器实际调用运行时图像工具并产出有效结果才写 `image_model_executed=true`）
  - 模型素材或图稿被拒绝并回退时为 `validation_scope=vector_fallback`、`model_assets_embedded=false`、`model_execution_status=not_executed_vector_fallback`、`model_backend_status=model_asset_rejected`
  - `validation_scope=external_model_artifact`、`validation_backend=svg_vector`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_artifact_imported`、`model_backend_status=external_artifact_accepted`
  - CLI 调用路径为 `validation_scope=image_model`、`validation_backend=image_model_svg`、`model_backend_status=executed`；受控 `--generator` 为 `controlled_generator`、`model_execution_status=not_executed_controlled_generator`
- `style_validation_status` 始终由实际检查结果写 `pass` 或 `fail`，并附逐项 `expected/actual/status` 证据（见 `consistency_report.json.style_validation` 与 `diff_report.json`）。
- `png_audit.py --out` 以当前输出目录为唯一审计根，复制目录中的篡改、缺失、旧绝对路径与期望值冲突都会被检出，并输出 `audited_files` 与 `resolved_paths`。

## 包内主要文件

| 文件 | 作用 |
| --- | --- |
| `SKILL.md` | 技能入口与最短操作流程 |
| `USAGE.md` | 全部脚本、参数、输出字段与复现命令 |
| `LIMITS.md` | 适用边界与已知限制 |
| `SUBMISSION.md` | 版本、自测与对账口径 |
| `CHANGELOG.md` | 版本变更记录 |
| `defect_log.md` | 缺陷与修复记录 |
| `gain_report.json` | 脚本基线比较报告（显式绑定当前包版本与文件清单哈希） |
| `baseline_compare.py` | 生成 `gain_report.json` 的脚本 |

运行只依赖 Python 3.9+ 标准库；PNG 预览由包内纯 Python 编码器写出，不依赖 Pillow、浏览器或系统字体。