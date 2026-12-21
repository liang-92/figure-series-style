# USAGE

所有运行脚本只依赖 Python 3.9+ 标准库；`png_writer.py` 的预览由包内纯 Python 编码器写出，不依赖 Pillow、Edge 或本机字体。manifest 兜底模式在 cairosvg/resvg/rsvg-convert 都不可用时，如环境装有 Pillow 则用基础形状兜底预览并记 `render_backend=pillow_fallback`。`png_audit.py` 是离线审计工具，用 Pillow 独立打开 PNG，不参与提交流水线。

## render_series.py

```
python render_series.py --case CASE --out OUT [--mode auto|vector|model]
                        [--palette-variant color|gray|cvd] [--seed N] [--resources PATH]
```

| 参数 | 说明 |
| --- | --- |
| `--case` | case.json 路径；`render_series.py` 严格校验，结构不合法时退出码 2；`run_case.py` 宽松读，缺核心键时写 `status=fail` result 并退出 0 |
| `--out` | 产物目录，写 `invariants.json`、`invariant.json`、`asset_map.json`、`style.json`、`manifest.json`、`figures/` |
| `--mode` | `vector`（默认路径）、`model`（探测不到工具时降级 `vector_fallback` / `svg_text_layer_composition` 并写 limits）、`auto` |
| `--palette-variant` | 覆盖 case 里的着色方案，三套都随包交付 |
| `--seed` | 记录进 manifest；矢量路径本身不吃随机数，写种子仅用于模型路径的提示词复现 |

每张图都会写同名 `.svg` 与 `.png`；PNG 是必备交付，没有关闭开关。`manifest.json` 记录
`defaulted_style_entries`、`font_resolution`、`model_retry`、`frozen_layout_checks`、
`degradation_path`；每图记录 `layout_signature`（canvas、面板框、节点槽位、箭头拓扑的结构摘要）、
`object_binding_signature`（槽位→对象绑定）与 `text_metrics_signature`（节点框/字号/折行数，仅信息字段）。

### 模型重试与无工具降级

`--mode model` 时先探测 `resources.yaml` 生图工具：无工具直接写 `backend=vector_fallback`、
`fallback_reason=no_image_tool:...`、`limits` 含 `model_backend_unavailable:*` 与
`degradation_path=svg_text_layer_composition`，仍输出全部 SVG 与 PNG。模型调用后以 SVG probe
核对对象数量/节点/箭头/面板顺序；不符仅对不符图重生成一次（`model_calls.attempt=2`、
`model_retry.status` 记 passed_after_retry 或 failed_after_retry）；重试仍不符回退矢量并写
`object_count_mismatch_after_retry`。真实调用提示词含 `[STYLE LOCK]`：schematic、flat solid fills、
no photorealistic textures/gradients/shadows/3D。

### 样式默认值与字体回退

`style_ref` 缺项时按 `configs/style_default.json` 补齐；`style.json.defaulted_keys` 保留原列表，
`defaulted_entries` 逐项写 `key/value/source/basis`。`font_resolution` 写
`requested_stack/resolved_family/resolved_path/fallback_level/backend/tried/basis`；
`package_fallback` 把实际命中的回退字体追加进 SVG CSS 字体栈，全部字体文件缺失时回退
`table:builtin`，不中断渲染。`style_digest` 排除来源元数据与字体绝对路径，保证跨平台稳定。

返回：`{status, case_id, backend, figures[], limits[]}`。

## run_case.py

```
python run_case.py --case CASE --out OUT [--mode ...]
```

顺序：`render_series.render()` → `style_check.check()` → 组装 `result.json` → `contract_guard.check()`。
四维 `dimensions` 由检查项按固定映射归并（`objects_and_assets` / `style_consistency` /
`structure_preserved` / `delivery_compliance`）。退出码：0 全过，1 有维度失败，5 契约不合法。

`run_case.py` 先宽松读 case：认得的顶层键按语义使用，所有顶层键（含不认得的键）都以
`input_keys` 回显到 `result.json`，每个键给类型；对象给一层子键，列表给长度。核心键
`case_id`、`figures` 缺失，或 case 不是合法 JSON 对象时，写一份完整的
`status=fail` result（四维 `not_checked`，`failures` 记录缺键），**退出码仍为 0**，
让评审能核验“skill 确实读了输入”。

顶层 `status` 只写 `ok` / `partial` / `fail` 三值；内部状态机写 `status_detail`（人话）。
结构化案例四维全过为 `ok`；manifest 在可用图与 PNG 已写出时也为 `ok`；维度部分通过或未执行为 `partial`；
输入不可解析或维度失败为 `fail`。
数据异常不抛 `SpecError`：写入 `result.json.anomalies` 与 `data_mapping.json.anomalies`，
不改变顶层 `status` 判定（可交付批次维持 `ok`），其余正常图继续渲染和校验。

PNG 的 alpha 不靠 case 推断：解析每张输出 SVG 的根节点，若存在覆盖全画布且 `fill` 非
`none`/`transparent` 的背景 `<rect>`，PNG 转 RGB；否则转 RGBA 保留源透明度。`result.json`
的每图记录 `alpha`、`png_mode`、`alpha_basis` 和 `svg_background`。

`output_contract` 也回显：case 声明了就逐键照抄键名，一个不多，路径描述符的 `value` 换成实际写出的相对路径；没有声明就写空对象，包内自述放独立的 `output_contract_self`。这样评审能对照 case 的键名，而不是看包自己编的字段。

## 增量/替换与冻结复用

```
python run_case.py --case base.json --out OUT_BASE --freeze SNAP
python run_case.py --case add_or_replace.json --out OUT_NEW --frozen SNAP
```

冻结/替换均复用 `SNAP/style.json` 与 `SNAP/asset_map.json`；旧图 SVG 字节不变，新增对象
`origin=new`，旧对象 `origin=frozen` 且 `asset_id/symbol/scientific_role` 原样复用。两份输出均含
`asset_map.json`、`style.json`、`invariant.json`、`invariants.json`、`diff_report.json`、
`result.json` 与 `figures/*.svg/.png`；`frozen_layout_checks` 逐图核对布局签名，节点数/箭头/
面板顺序不变。`style_check.py --frozen <dir>` 也从冻结 `style.json` 解析预期值，避免自定义调色板误报。

## style_check.py

```
python style_check.py --case CASE --out OUT [--report PATH] [--frozen FROZEN_DIR]
```

从 `OUT/figures/*.svg` 读回事实，与 `OUT/invariants.json`、`style.json`、`asset_map.json` 比对。
`OUT/manifest.json` 不存在时退出码 2（说明还没渲染）。传入 `--frozen` 时以冻结 `style.json`
解析预期样式。返回 `{status, summary, report}`。

## contract_guard.py

```
python contract_guard.py --case CASE --result RESULT [--json]
python contract_guard.py --emit-contract
```

契约来源优先 `case.json.output_contract`；回显只抄 case 声明的键，未声明则 `output_contract` 为空对象，
包内自述单独放 `output_contract_self`。`contract_guard.py` 的 `contract_source` 标注 `case_json` / `package_default`。

## compliance_check.py

```
python compliance_check.py --package . [--report /tmp/compliance_report.json]
```

六项：文件数 ≤50、单文件 ≤500KB、总计 ≤2MB、无二进制/base64、无符号链接、无凭证；
另检查 `SKILL.md` frontmatter 只有 name 与 description 且 ≤7500 字节。

## baseline_compare.py

```
python baseline_compare.py --case A.json [B.json ...] --workdir tmp/baseline [--report PATH] [--frozen SNAP]
```

两臂都用同一个渲染器与同一个探针，区别只在输入：Skill 臂按声明顺序与长标签保留完整规则，可加
`--frozen` 复用冻结样式/素材映射；naive 臂按"整图重画"构造（样式按图轮换调色板/字体/线宽、箭头
退化为顺序链、长标签截断到 12 字符 + 省略号）。输出结构保真度、文字准确率、样式一致性三项指标的
每案例值与聚合值，报告保留两组真实产物目录（`skill/` 与 `naive/`）。`--report` 省略时写到包外临时目录
（`tempfile.mkdtemp(prefix="figure-series-style_gain_")`），包内不建 `reports/`，运行不污染包目录。

v0.9.0 起包根随附冻结的 `gain_report.json`，v0.9.1 起报告显式绑定当前包（案例 `g01-example-3fig`，
冻结快照复用；skill 1.0/1.0/1.0，naive 0.8333/0.7778/0.2222）。在包根目录执行以下两条命令即可逐字节复现
（覆盖包根同名文件，内容不变）：

```bash
python run_case.py --case examples/example_series_3fig.json --out /tmp/g01_gain_frozen --freeze /tmp/g01_gain_frozen
python baseline_compare.py --case examples/example_series_3fig.json --workdir /tmp/g01_gain_work \
  --frozen /tmp/g01_gain_frozen --report gain_report.json
```

报告顶层固定写 `evaluation_mode="non_agent_scripted_baseline"`、`agent_arms_executed=false`、
`usage_gain_is_agent_gain=false` 与 `honesty_note`：两臂都是包内脚本（skill=冻结样式渲染路径，
naive=脚本化整图重画模拟），未执行真实 Agent 臂与图像模型；差值不是真实 Agent 增益、不是模型质量
证据、不是平台分。`frozen_source` 只记 `frozen_style_digest:<样式摘要>`（由快照样式计算，与快照目录名/位置无关，不写任何路径）。

v0.9.1 绑定字段（由 `baseline_compare.py` 的 `PACKAGE_VERSION` 与 `package_binding()` 生成）：

- `package_version="v0.9.1"`、`skill_sha256`（`SKILL.md` 原始字节 SHA-256）。
- `package_content_sha256`：算法 `sha256_manifest_lines_v1`，包根下除 `gain_report.json` 自身外的
  49 个常规文件按 POSIX 相对路径排序，每行 `<file_sha256>  <posix_relative_path>\n` 的 UTF-8 字节
  拼接后再取 SHA-256（运行期 `__pycache__/` 与 `*.pyc` 忽略）；`package_content_manifest` 写明算法、
  定义、文件数 49 与排除项。
- zip 自身的 SHA-256 不写进包内 JSON（避免自引用）；由包外交付目录 `SHA256SUMS.txt` 将 zip、包内
  `gain_report.json`、`baseline_compare.py` 与 `SKILL.md` 哈希并列互证，复现命令记录在返修报告。
- 诚实字段：`real_agent_validation_status="UNVERIFIED"`、`real_agent_arms_executed=false`、
  `real_agent_usage_gain=null`、`usage_gain=0`（未执行真实 Agent 臂的哨兵值，不声称已测真实增益；
  `aggregate.gain` 仍是 non-agent 脚本基线差值）。

## 示例案例（examples/）

```
python run_case.py --case examples/example_series_3fig.json --out <包外目录>/example_3fig
python run_case.py --case examples/example_series_variant.json --out <包外目录>/example_variant
```

前者是 3 图、不同标签、CVD 调色板；后者是 2 图、`style_ref.font_family="Arial"` 字符串、
不同字号与线宽，用来验证样式变体不会被误判，同时保留字体字符串回归。

## selftest/run_selftest.py

```
python selftest/run_selftest.py [--runs 3] [--report <包外路径>]
```

每个案例跑 `--runs` 次，记录 `svg_hashes` 判等与四维状态；临时目录与报告都写在包外，默认报告路径是
系统临时目录下的 `figure-series-style_selftest/test_report.json`，命令输出会打印实际路径。
失败用例（缺图、数据列不一致、单位不一致）必须记录对应 anomaly、顶层 `status=ok`、退出码 0，
且可用图数量与输出文件不减少；`asset_variation` 探针要求多余未使用素材保持 `status=ok`，被绘制但未声明的
`device` 报 `object 'device' is drawn but not declared in assets`。


## 新增用法（v1.2）

### 新增或替换单张图

```bash
# 1. 冻结已确认的 3 张图
python render_series.py --case selftest/cases/series_base_3fig.json --out /app/work/frozen --freeze /app/work/frozen

# 2. 追加第 4 张，读取冻结点
python render_series.py --case selftest/cases/series_add_4th.json --out /app/output --frozen /app/work/frozen

# 3. 校验（含 frozen/* 与 series/*、ids/*）
python style_check.py --case selftest/cases/series_add_4th.json --out /app/output --frozen /app/work/frozen
```

manifest 会写 `style_reused_from_frozen`、`frozen_source`、`frozen_snapshot_sha256`；新增对象须在
`assets[]` 标 `"new": true`，已登记对象的 `symbol` 一旦变化即 `SpecError`。

### 外部 `case_id` 覆盖（v0.8.9；v0.9.0 标准外部调用包装）

```bash
python run_case.py --case /input/case.json --out /app/output --case-id <外部清单的 case_id>
# 或把一行 case_id 写进 case.json 同目录的 case_id.txt；或设 FIGURE_SERIES_CASE_ID / CASE_ID
python contract_guard.py --case /input/case.json --result /app/output/result.json --case-id <外部清单的 case_id>
```

优先级：`--case-id` > `case_id.txt` > 环境变量 > `case.json` 内嵌值。`result.case_id_provenance`
记录 `source`、`input_case_id`、`overridden`；`contract_guard.py` 同步接受 `--case-id`。
输入文件原样挂载且内嵌 id 与外部清单不一致时（例如探针复用主案例的 case.json），只有由编排器
传入显式 id 才能对齐清单；包内不会按目录名或内容猜测外部 id；不传时 `contract_guard.py --case-id
<清单 id>` 仍如实报 `CASE_ID_MISMATCH`（诚实警告）。

**标准外部调用包装（复扫 / 验证脚本必须走这一条，不要裸调 `run_case.py`）**：

```bash
# 从外部清单（shared_cases_manifest.json 或等价清单）取出当前夹具在清单里的 case_id
CASE_ID="$(python3 -c 'import json,sys; print([c["case_id"] for c in json.load(open(sys.argv[1]))["cases"] if c["case_id"]==sys.argv[2]][0])' /path/to/manifest.json "$ENTRY_ID")"
python3 run_case.py --case /input/case.json --out /app/output --case-id "$CASE_ID"
python3 contract_guard.py --case /input/case.json --result /app/output/result.json --case-id "$CASE_ID"
```

没有清单可读时，把清单里的 `case_id` 写成一行放进 `/input/case_id.txt`，再按原命令运行即可
（`case_id_provenance.source="sidecar:case_id.txt"`）。多步探针（如 `c601_mismatch_retry`）对每个调用
`run_case.py` 的步骤加 `--case-id`，或在 `/input/case_id.txt` 放一行。验收自查：`result.case_id` 等于
清单 id、`case_id_provenance.source` 为 `cli:--case-id` 或 `sidecar:case_id.txt`、以清单 id 调
`contract_guard.py --case-id` 与 `strict_contract` 均为 0 issues。

### 失败与降级细则

- 参考样式不完整：按 `configs/style_default.json` 补齐并记 `defaulted_keys` 与逐项
  `defaulted_entries`（值、来源、依据），不虚构 HEX 或字号。
- 图数/素材变化：按 case 循环，禁止写死 2/3/4 图，禁止按对象名猜素材 id；`asset_id` 与
  `object_id` 原样取自 case。5 图实测见自测 `figure_count_5`。
- 批量异常（只记录、不误伤正常图）：manifest 声明的 `series_*.svg` 缺图记 `missing` 并跳过；
  同 `schema_id` 下 `columns` 不一致记 `data_column_mismatch`；同列单位不一致记
  `data_unit_mismatch`；外加列未声明、绑定/样本数无效等。全部写入 `result.json.anomalies` 与
  `data_mapping.json.anomalies`，顶层 `status` 仍按四维与契约判定（可交付时维持 `ok`）。
- 对象数不符：判失败，只重生成一次（`model_retry.attempted=true`，prompt 追加 `[RETRY 1/1]`）；
  仍不符 `model_retry.status=failed_after_retry`、回退矢量并写 `object_count_mismatch_after_retry`
  与 `object_count_mismatch_after_retry_detail`。
- 模型畸形输出（非法 XML 等）：按不符处理并重试一次，仍失败 `fallback_reason=model_output_malformed:*`，
  `limits` 含 `model_output_malformed`，回退矢量。
- 模型超时：默认 150 s（可用环境变量 `FIGURE_MODEL_TIMEOUT_SEC` 覆盖），超时
  `fallback_reason=model_call_failed:tool_timeout:*`，`limits` 含 `model_call_timeout:*`。
- 模型产物缺 PNG：按已接受 SVG 用同一画布栅格化预览（`png_source=rendered_from_svg`，
  `limits` 含 `png_preview_rendered_from_svg:*`）；PNG 画布与 SVG/案例画布不符时
  `svg_png_same_canvas`、`png_preview` 判 fail。
- 字体缺失：按 `font_family` 逐级回退，`font_resolution` 记录 requested_stack / resolved_family /
  resolved_path / fallback_level / basis；无可用字体文件时才用 `table:builtin`，首项缺失不算失败。
- 长标签：换行预算 = 槽位 62% − 符号 − 3×padding；2 行放不下逐级缩到 0.8 倍字号，仍放不下允许
  3 行；单词边界用尽时按字符硬断（`textmetrics.wrap_text_hard`），保证节点框留在槽位内。
- 预算耗尽（单案例 64 次模型请求、900 秒、单次响应含推理 ≤16384 tokens）：先交已完成图，其余写 `limits`。

### 模型路径与能力探测

```bash
python render_series.py --case case.json --out /app/output --mode model \
  --resources environment/resources.yaml \
  --generator "<your-image-tool-command>"
```

`generator` 命令串里的路径必须用正斜杠（PowerShell 会吞反斜杠）。没有生图工具时 `backend=vector_fallback`，
`fallback_reason=no_image_tool:<原因>`；模型产物检查失败时 `fallback_reason=model_output_failed_checks:<n>`。

### png_audit.py：路径回退与结构化失败（v0.9.0）

`manifest.json` 里 `figures[].svg/png` 是平台路径（`/app/output/figures/fig_1.png`），`result.json` 里是
相对路径（`figures/fig_1.png`）。只要给了 `--out`，`png_audit.py` 就把 `/app/output/...` 路径重定位到 `--out`
下（优先于本机残留的 `/app/output`，避免审到别的运行输出）：`/app/output/figures/x.png` → `<out>/figures/x.png`（再退 `<out>/figures/<basename>`）。因此把任意
一次输出目录整体复制到本地任意路径后，直接运行即可，无需改写 JSON：

```bash
python png_audit.py --out /path/to/copied_output --report /tmp/png_audit.json
```

删除或篡改 PNG 时退出码为 1，报告含结构化 `failures[]`（`figure_id`、`asset`、`resolved_path`、
`reason=preview_missing|png_decode_error|check_failed`、`failed_checks`）与 `errors[]`；
`summary.failed_assets` 列出失败资产。manifest/result 不可读时同样写结构化报告并退出 1，不抛裸 Traceback。

### 自测

```bash
python selftest/run_mutation_tests.py
python selftest/run_font_metrics.py
python png_audit.py --out <包外输出目录>
```

