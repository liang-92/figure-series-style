# USAGE

所有运行脚本只依赖 Python 3.9+ 标准库；`png_writer.py` 的纯 Python 预览不依赖 Pillow、浏览器或本机字体。`png_audit.py` 用 Pillow 独立打开 PNG 做离线审计，不参与渲染。

## render_series.py

```bash
python render_series.py --case CASE --out OUT [--mode auto|vector|model]
                        [--palette-variant color|gray|cvd] [--seed N]
                        [--resources PATH] [--generator CMD] [--model-dir DIR]
                        [--model-assets DIR]
```

| 参数 | 说明 |
| --- | --- |
| `--case` | case.json 路径；结构不合法时退出码 2 |
| `--out` | 输出目录，写 `invariants.json`、`invariant.json`、`asset_map.json`、`style.json`、`manifest.json`、`figures/` |
| `--mode` | `vector`（确定性矢量）、`model`（探测/调用图像工具或导入外部图稿，失败回退矢量）、`auto` |
| `--palette-variant` | 覆盖 case 调色板，三套随包交付 |
| `--seed` | 记入 manifest，供提示词复现 |
| `--resources` | 可选的环境能力声明 YAML；解析顶层与嵌套映射，识别 CLI 可执行文件（`mode=cli`）与 Agent 原生工具名/ `{type: tool, name: ...}`（`mode=agent_tool`） |
| `--generator` | 覆盖模型生成命令，用于受控流程或测试 |
| `--model-dir` | 外部模型已生成的 `<figure_id>.svg` 目录；运行器逐图复制、结构/样式校验，合格采用，失败按原规则回退矢量留痕 |
| `--model-assets` | 运行时图像工具生成的素材 PNG 目录（`<figure_id>/<asset_id>.png` 或 manifest）；默认自动发现 `/app/work/model_assets`，校验后登记 `model_calls.json` 并嵌入 SVG |

每张图写同名 `.svg` 与 `.png`。`manifest.json` 记录 `defaulted_style_entries`、`font_resolution`、`model_retry`、`frozen_layout_checks`、`degradation_path`、`external_model_artifact`、`model_assets_embedded`、`model_execution_status`、`model_assets` 与 `model_calls`；每图记录 `layout_signature`、`object_binding_signature` 与 `text_metrics_signature`。运行器同时写 `model_calls.json` 并在 manifest/result 记录其 `model_calls_sha256`。

### 图像工具路径（两条分支）

先执行第 2-3 步完成对象清单与样式冻结；生成后仍核对对象计数、HEX、线宽、字体、ids 与 PNG 配准。不合格按原规则重生成一次，仍不合格回退矢量并在 `fallback_reason`、`limits` 留痕。

#### 分支 A：Agent 原生图像工具

1. 读 `resources.yaml` 探测图像工具名（支持顶层键值、嵌套映射、`{type: tool, name: ...}` 与工具列表），`probe` 返回 `available=true`、`mode=agent_tool`、`tool=<name>`、`source=<path>`；CLI 声明仍返回 `mode=cli`，不被 Agent 工具覆盖。
2. 执行 Agent 直接调用自身图像生成工具，按 `templates/prompt_templates.md` 的素材级提示词为每个新增或需统一的素材生成 PNG（一次生成 + 至多一次修正）；不得让模型重画整张图。将 PNG 存为 `/app/work/model_assets/<figure_id>/<asset_id>.png`，或在 `/app/work/model_assets/manifest.json` 中声明：
   ```json
   {"assets": [{"figure_id": "fig_1", "asset_id": "A_CELL", "png": "fig_1/A_CELL.png",
                "sha256": "<optional>", "tool": "image_generation", "call_index": 1}]}
   ```
   工具名、调用序号、保存路径与 SHA-256 同步登记到 `model_calls.json`（运行器也会按目录/manifest 重新登记并校验）。
3. 执行：

```bash
python run_case.py --case /input/case.json --out /app/output --mode model \
  --resources /app/environment/resources.yaml --model-assets /app/work/model_assets
```

4. 运行器校验每个素材：文件存在、PNG 头合法、声明的 SHA-256 匹配、`figure_id/asset_id/object_id` 在冻结 `asset_map.json` 中有槽位；通过后复制到 `OUT/figures/assets/model/<figure_id>/`，在 SVG 中以单个 `<image class="symbol model-asset" href="assets/model/...">` 替换该素材槽位，同时保留节点框、箭头路径、文本层为独立可编辑矢量元素。冻结 `style.json`、`asset_map.json`、`invariants.json` 的结构字段不被改写。合格结果写 `backend=model`、`model_execution_kind=agent_tool_asset_embedding`、`degradation_path=agent_tool_model_asset_svg`、`model_assets_embedded=true`、`image_model_executed=false`、`model_tool_invoked=false`、`model_execution_status=not_executed_assets_supplied`、`validation_scope=agent_tool_model_assets`、`validation_backend=svg_vector`、`model_backend_status=agent_tool_assets_accepted`，并经过 `style_check.py` 与 `png_audit.py` 同一套门禁。该字段组合明确表示素材由运行时工具提供、经运行器校验并嵌入，而不是运行器实际执行了图像工具；仅运行器实际调用运行时图像工具且结果有效时才置 `image_model_executed=true` 并记录工具名、调用记录与素材哈希。
5. 素材缺失、PNG 非法、hash 不符、槽位未知或结构/样式门禁失败：`backend=vector_fallback`，`fallback_reason` 以 `model_asset_invalid` / `model_asset_structure_mismatch` 等信息开头，`limits` 记对应错误，SVG 回退为纯矢量；`model_calls.json` 保留拒绝记录与状态，不把失败素材记为已采用。

#### 分支 B：无工具或生成不合格

无图像工具时直接走确定性矢量：

```bash
python run_case.py --case /input/case.json --out /app/output
```

写 `backend=vector_fallback`、`fallback_reason=no_image_tool:...`、`limits=["model_backend_unavailable:..."]`、`degradation_path=svg_text_layer_composition`。`style_validation_status` 按实际 SVG 检查结果写 `pass` 或 `fail`，并记录：

| 字段 | 值 |
| --- | --- |
| `validation_scope` | `vector_fallback` |
| `validation_backend` | `svg_vector` |
| `image_model_executed` | `false` |
| `model_tool_invoked` | `false` |
| `model_assets_embedded` | `false` |
| `model_execution_status` | `not_executed_vector_fallback` |
| `model_backend_status` | `not_available`（素材被拒绝回退时为 `model_asset_rejected`） |
| `style_validation_reason` | `style_consistency_checks_passed:vector_fallback` 或 `...failed...` |

`consistency_report.json.style_validation` 与 `diff_report.json.style_validation` 保存逐项 `name/status/expected/actual`、分类汇总与每图 `layout_signature` 的 expected/actual/consistency 证据。

### 受控整图图稿入口

`--model-dir` 接收每张图 `<figure_id>.svg` 的外部整图图稿：运行器复制到 `OUT/figures/` 后用冻结 `style.json`、`asset_map.json`、`invariants.json` 与 `style_check.py` 校验，合格写 `validation_scope=external_model_artifact`、`model_backend_status=external_artifact_accepted`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_artifact_imported`；缺失/结构不符/样式失败回退矢量并记 `external_model_output_rejected`。该入口不伪记为脚本执行模型。

### 模型重试与降级

`--mode model` 调用图像工具后，以 SVG 探针核对对象数量、节点、箭头与面板顺序；不符仅对不符图重生成一次（`model_calls.attempt=2`，`model_retry.status` 记 `passed_after_retry` 或 `failed_after_retry`）；重试仍不符回退矢量并写 `object_count_mismatch_after_retry`。提示词含 `[STYLE LOCK]`：schematic、flat solid fills、no photorealistic textures/gradients/shadows/3D。模型路径同样经过 `style_check.py`，检查失败回退矢量并写 `model_output_failed_checks:<n>`。

### 样式默认值与字体回退

`style_ref` 缺项时按 `configs/style_default.json` 补齐；`style.json.defaulted_keys` 保留原列表，`defaulted_entries` 逐项写 `key/value/source/basis`。`font_resolution` 写 `requested_stack/resolved_family/resolved_path/fallback_level/backend/tried/basis`；`package_fallback` 把实际命中的回退字体追加进 SVG 字体栈，全部字体文件缺失时回退 `table:builtin`。

## run_case.py

```bash
python run_case.py --case CASE --out OUT [--mode auto|vector|model] [--frozen DIR]
                   [--freeze DIR] [--generator CMD] [--resources PATH]
                   [--model-dir DIR] [--model-assets DIR] [--case-id ID]
```

流程：`render_series.render()` → `style_check.check()` → 四维归并 → `series_audit` → `style_validation` 证据 → `result.json` → `contract_guard.check()`。退出码：0 全过，1 有维度失败，5 契约不合法。

`run_case.py` 宽松读 case：所有顶层键以 `input_keys` 回显，核心键缺失或输入非法时写完整 `status=fail` result（退出码 0）。顶层 `status` 只取 `ok` / `partial` / `fail`；数据异常写 `anomalies`，不改变可交付批次的 `status`。

`result.json` 关键字段：`case_id`、`case_id_provenance`、`backend`、`validation_scope`、`validation_backend`、`image_model_executed`、`model_tool_invoked`、`model_assets_embedded`、`model_execution_status`、`model_backend_status`、`style_validation_status`、`style_validation`、`style_validation_evidence`、`local_strict_score=null`、`dimensions`、`limits`、`failures`、`figures`、`capability`、`model_calls`、`model_calls_file`、`model_calls_sha256`、`model_assets`、`model_retry`、`model_gate`、`external_model_artifacts`、`series_audit`。

## 增量/替换与冻结复用

```bash
python run_case.py --case base.json --out OUT_BASE --freeze SNAP
python run_case.py --case add_or_replace.json --out OUT_NEW --frozen SNAP
```

冻结/替换复用 `SNAP/style.json` 与 `SNAP/asset_map.json`；新增对象 `origin=new`，旧对象 `origin=frozen`，原样复用 `asset_id/symbol/scientific_role`；`frozen_layout_checks` 逐图核对布局签名，`style_check.py --frozen` 用冻结样式解析预期值。

## style_check.py

```bash
python style_check.py --case CASE --out OUT [--report PATH] [--frozen FROZEN_DIR]
```

从 `OUT/figures/*.svg` 读回事实并与 `invariants.json`、`style.json`、`asset_map.json` 比对；另检查每图 `layout_signature` 与 `series/*`、`ids/*`、`global/*`。输出 `diff_report.json`，并写入 `style_validation` 逐项 expected/actual/status。

## png_audit.py

```bash
python png_audit.py --out OUT [--report PATH]
```

离线用 Pillow 打开每张 PNG，核对 `png_sha256`、`png_bytes`、`png_canvas`、`png_registration` 与 `svg_png_same_canvas`。`--out` 是唯一审计根：相对路径按当前 `--out` 归一，当前目录内绝对路径直接使用，旧绝对路径只提取 `figures/...` 或 `assets/...` 尾部映射到当前 `--out`，绝不回退读取旧目录；映射后缺失即失败。审计逐个重算 SHA-256，与 manifest/result 声明比对并检查二者冲突；输出 `audited_files`、`resolved_paths`，失败项含 `expected_sha256`、`actual_sha256`、`resolved_path` 与 `result_png_sha256 mismatch` / `manifest_png_sha256 mismatch` 等原因。

## contract_guard.py / compliance_check.py

```bash
python contract_guard.py --case CASE --result RESULT [--json]
python compliance_check.py --package . [--report /tmp/compliance_report.json]
```

`contract_guard.py` 优先使用 `case.json.output_contract`，未声明时回退包内默认并记录 `contract_source`。`compliance_check.py` 检查文件数 ≤50、单文件 ≤500KB、总计 ≤2MB、无二进制/base64、无符号链接、无凭证，并检查 `SKILL.md` frontmatter 与 8000 字节上限。

## baseline_compare.py 与 gain_report.json

```bash
python baseline_compare.py --case A.json [B.json ...] --workdir tmp/baseline [--report PATH] [--frozen SNAP]
```

两臂均为包内确定性脚本：skill 臂为冻结样式渲染路径，naive 臂为脚本化整图重画模拟；报告度量的是脚本基线的产物差异。

包根 `gain_report.json` 随 v0.9.4 显式绑定当前包，字段由 `baseline_compare.py` 的 `package_binding()` 生成：

| 字段 | 含义 |
| --- | --- |
| `package_version` | `v0.9.4` |
| `skill_sha256` | 当前 `SKILL.md` 字节 SHA-256 |
| `package_content_sha256` | 算法 `sha256_manifest_lines_v1`：包根下除 `gain_report.json` 自身外的所有常规文件按相对路径排序，对 `sha256  relative_path\n` UTF-8 行取 SHA-256 |
| `package_content_manifest` | `algorithm`、`definition`、`file_count`、`excluded=["gain_report.json"]` |
| `evaluation_mode` | `non_agent_scripted_baseline` |
| `usage_gain` | `0`（脚本基线哨兵；`aggregate.gain` 是脚本两臂差值） |

zip 自身 SHA-256 不能写进包内（避免自引用）；交付目录的 `SHA256SUMS.txt` 把 zip SHA-256、包内 `gain_report.json` SHA-256 与 `baseline_compare.py` SHA-256 并列互证。

### 字节复现命令

在包根目录执行：

```bash
python -B render_series.py --case examples/example_series_3fig.json --out /tmp/gain_frozen --freeze /tmp/gain_frozen --mode vector
python -B baseline_compare.py --case examples/example_series_3fig.json --workdir /tmp/gain_work --frozen /tmp/gain_frozen --report gain_report.json
```

第二条命令写出的 `gain_report.json` 与包内随附文件逐字节一致（不含任何时间戳、绝对路径或机器相关信息；`frozen_source` 只记录由冻结样式计算的 `frozen_style_digest:<digest>`）。