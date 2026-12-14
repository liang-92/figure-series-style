# figure-series-style

科研系列示意图的"素材复用 + 风格统一"技能包。核心主张：把"看起来一致"换成逐项相等的检查记录。

## 它做什么

给定一个案例（图稿清单、素材清单、参考样式），先生成三份冻结文件，再由确定性矢量渲染器出图，
最后从写出的 SVG 里读回结构、配色、字体、线宽、对象数量做等式比对，产出可审计的 `diff_report.json`
与 `result.json`。新增或替换图稿时，沿用同一套 `style.json` 与 `asset_map.json`，风格不会漂移。

## 目录

```
figure-series-style/
├── SKILL.md                      # 平台入口（frontmatter 仅 name + description）
├── README.md  USAGE.md  LIMITS.md  CHANGELOG.md  SUBMISSION.md
├── innovation.md  defect_log.md
├── render_series.py              # 冻结三件套 + 渲染
├── run_case.py                   # 端到端：渲染 → 校验 → result.json → 契约
├── style_check.py                # 结构 + 样式逐项比对
├── contract_guard.py             # result.json 契约校验
├── compliance_check.py           # 六项包合规扫描
├── baseline_compare.py           # naive 对照，出 gain_report.json
├── lib/                          # textmetrics / spec / layout_engine / svg_writer / png_writer
│                                  # svg_probe / model_adapter
├── assets/symbols.json           # 24×24 归一化符号库（矢量与预览共用）
├── configs/style_default.json    # 数值化样式默认值（含 gray / cvd 备选调色板）
├── templates/prompt_templates.md # 素材级提示词模板 + result.json 形状
├── references/                   # 素材登记、样式规范、校验规则
├── examples/                     # 示例案例
├── selftest/                     # 正例、负例、变异、字体度量与 reports/
```


## 第二轮评审后新增的能力（v1.2）

- 跨图逐字段相等：`lib/series.py` 不再只判断"每个值落在允许集合"，而是要求同一对象类在多张图里的
  fill / stroke-width / font-family / font-size 完全相等，逐项输出 `series/object:<id>/<field>`。
- 素材三向对齐：case 节点清单、`asset_map.json` occurrences、SVG 里的 `data-*` 节点按 id 逐一比对，
  输出 `ids/node_object_map`、`ids/asset_occurrences`、`ids/symbol_binding`、`ids/no_orphan_nodes`。
- 冻结复用：`--freeze` 写冻结点，`--frozen` 读冻结点；新图偏离已确认样式或素材映射直接抛 `SpecError`。
- 模型能力探测：`lib/capabilities.py` 读 `resources.yaml`，无生图工具写 `fallback_reason`，有则产物必须过同一套检查。
- 字宽真实度量：有字体文件时走 FreeType advance width，系数 1.0；字体不可读时按 `CHAR_WORST`
  逐字符累加，不再乘 1.15 这类全局常数。`font_metrics_report.json` 的 real/table 只作回归检查。

## 反例自测

`selftest/run_mutation_tests.py` 会篡改已渲染的 SVG（线宽 1.6、近色填充、交换对象 id、字号 14.4），
要求四类全部被检查捕获。报告在 `selftest/reports/mutation_report.json`。

## 快速开始

```
python run_case.py --case /input/case.json --out /app/output
python style_check.py --case /input/case.json --out /app/output
python contract_guard.py --case /input/case.json --result /app/output/result.json
```

## 已验证的事实（可复现）

- 3 个 mock 案例各跑 3 次，`deterministic: true`，9 次运行全部通过，`selftest/reports/test_report.json`。
- 检查项数：2 图 26 项、4 图 52 项、长标签 13 项，全 pass。
- naive 对照：结构保真度 1.0 vs 0.8333、文字准确率 1.0 vs 0.4944、样式一致性 1.0 vs 0.4444。
- 包合规：文件数、单文件体积、总体积、二进制、符号链接、凭证、frontmatter 六项全过。

## 不做什么

不重画科学结构、不做位图修复、不做纯改字（改用 `figure-label-bilingual`）。详见 `LIMITS.md`。
