# CHANGELOG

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
