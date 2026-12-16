# CHANGELOG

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
