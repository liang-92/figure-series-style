# SUBMISSION

版本：v0.9.1（第四轮复测最小返修：包根 `gain_report.json` 绑定 `package_version="v0.9.1"`、`skill_sha256`、`package_content_sha256` 与 `package_content_manifest`，文档相对命令逐字节可复现；non-agent 脚本基线、真实 Agent 未验证、`usage_gain=0` 哨兵值；全部 17 个共享案例在干净副本独立复跑并交付逐案结构化证据；不新增文件仍 50 文件；旧 v0.9.0 冻结包只读未改。此前 v0.9.0：在只读 v0.8.9 冻结包上复制升版：包根新增可逐字节复现的 `gain_report.json`（non-agent 脚本基线：`evaluation_mode=non_agent_scripted_baseline`、`agent_arms_executed=false`、`usage_gain_is_agent_gain=false`），替换未引用的静态样例 `selftest/reports/global_style_report.json`，文件数保持 50；`png_audit.py` 支持 `/app/output/...` 路径回退到 `--out`，失败写结构化 `failures`/`errors` 且不抛裸 Traceback；`USAGE`/`README`/`SKILL` 写入外部 `case_id` 标准调用包装，清理包外历史输出路径的当前证据引用；`compliance_check.py` 的 SKILL 上限收紧到 7500 字节。此前 v0.8.9（在只读 v0.8.8 冻结包上复制升版：`layout_signature` 改为从 SVG 探针回读的结构几何（schema 3.0：canvas、panel_boxes、节点槽位、箭头几何），模型路径与矢量路径同一口径并新增 `style_facts`/`asset_alignment`；PNG 预览同画布与内容配准、篡改可拒；模型畸形/超时/缺 PNG 失败用例；长标签换行预算修复；外部 `case_id` 覆盖；`baseline_compare.py` 默认报告移出包；`SKILL.md` ≤7500 字节。此前 v0.8.8：`layout_signature` 拆成结构几何 `layout_signature`、对象绑定 `object_binding` 与只作信息字段的 `text_metrics_signature`；冻结结构检查通过与失败都留 evidence；`result.status` 与 `series_audit.overall_status` 同源。）

## 好任务

这道题的难点不在"画得好看"，而在"统一"这件事没法用形容词验收。题面给的四个维度——对象与素材用对、
画法与配色字体统一、科学内容完整保留、交付与配置合规——每一条都要落到"可数、可比、可复现"的证据上。
本题把难点拆成三个可执行的问题：结构怎么冻结、样式怎么写死、生成结果怎么读回来比对。隐藏案例的
三类风险（图稿数量变化、素材清单变化、参考样式不完整）也都在此列，规则必须按清单循环。

## 好作品

交付一个可复用技能包 `figure-series-style`，由"先冻结、再渲染、后比对"三段构成：

1. **冻结**：`lib/spec.py` 把 case 解析成 `invariants.json`（面板顺序、每面板节点数、箭头
   `from/to/relation` 集合、对象计数、画布方向）、`asset_map.json`（对象 id、科学含义、来源、
   允许变体、出现位置、数量）、`style.json`（HEX 调色板三套、字体族回退链、pt 字号阶梯、
   px 线宽、圆角、留白比例）。素材声明数量与图稿摆放数量不等时直接 `SpecError`。
2. **渲染**：`lib/layout_engine.py` 纯算术布局，输出一份 primitives 列表；`svg_writer.py` 与
   `png_writer.py` 只是它的两个序列化器。同一输入重复运行，SVG 字节相同。
3. **比对**：`lib/svg_probe.py` 从**写出的 SVG 文件**读回结构、颜色、字号、字体、线宽。
   除单图合规外，`lib/series.py` 做两件单图检查做不到的事：同一对象类跨图 fill / stroke-width /
   font-family / font-size **语义相等**（字体族按 CSS 名称大小写/引号不敏感）；case 节点、`asset_map.json`、SVG `data-*` 按 id 三向对齐。
4. **增量**：`--freeze` 写冻结点，`--frozen` 读冻结点；新图必须复用已冻结的 `style.json` 与
   `asset_map.json`，偏离即 `SpecError`，新增对象须标 `new: true`。
5. **模型门禁**：`lib/capabilities.py` 探测 `resources.yaml`；无工具写 `fallback_reason`，有工具则
   模型产物必须过同一套检查，失败回落并记 `model_gate`，不再用矢量图覆盖模型产物。
6. **系列审计**：`lib/series_audit.py` 从写出的 SVG 生成 `style_params.json`（20 行参数及来源，
   附 `parameter_count`、`source_counts`、适用图列表）、`consistency_report.json`（逐图逐项
   expected/actual/status/delta，指出偏离图，summary 给 figures_checked / parameters_checked /
   worst_figure / worst_max_delta）、`data_mapping.json`（每图列、单位、样本数、样本数来源、
   节点到视觉通道，summary 给 sample_size_by_figure / channels / anomalies）。数据契约异常在
   `lib/spec.py:collect_data_anomalies()` 收集：同 `schema_id` 下列集合或同列单位不一致分别记
   `data_column_mismatch` / `data_unit_mismatch`；manifest 缺图记 `missing`。异常不抛错、不中断
   渲染，只写入 `anomalies` 并令 `data_mapping.status=partial`；`series_audit` 任一子审计为 `fail` 时则先合并入 `style_consistency=fail`，再由四维统一推导顶层 `status`（不得为 `ok`）。正常批次与仅含数据契约 anomaly 的可交付批次仍为 `status=ok`。
7. **示例与变体**：`examples/example_series_3fig.json` 是 3 图不同标签、CVD 调色板示例；
   `examples/example_series_variant.json` 是 2 图、字符串字体栈 `font_family="Arial"`、不同字号与
   线宽的示例。两者都不含二进制，解压后可分别用 `run_case.py` 复跑。
8. **示例回归**：`selftest/run_selftest.py` 的 `example_suite` 把 2 图、3 图、样式变体三组示例
   完整跑一遍，并要求三组 `result.status=ok`；`run_global_style_tests.py` 把 `Arial` 改成 `arial`
   必须仍通过，不同 family alias 仍必须失败。
9. **v0.8.6 隐藏风险补强**：`style.json.defaulted_entries` 逐项记录缺项默认值/来源/依据；
   `font_resolution` 记录完整回退链并把实际回退字体追加进 SVG CSS 字体栈；模型产物按 SVG probe
   核对对象计数/节点/箭头/面板顺序，不符仅重生成一次，仍不符回退矢量并写
   `object_count_mismatch_after_retry` 与 `limits`；`[STYLE LOCK]` 写死示意风格；
   `degradation_path=svg_text_layer_composition` 记录无生图工具时的降级；新增/替换图输出
   `invariant.json`、`layout_signature` 与 `frozen_layout_checks`；`hidden_risk_probes` 7 项实测全过。
   新增/替换系列实测由包内隐藏探针与共享用例回归复现（`selftest/run_selftest.py` 的 `hidden_risk_probes`），不写预计分数。

## RUBRIC 覆盖矩阵（五维逐行）

平台给的是四维；第五行“科学/数据完整”是本包新增的可核验项，不新增评分维度，只把数据来源和
样本数从“看不见”变成报告里的字段。

| RUBRIC 维度 | 本包判断 | 可核验证据 | 边界 |
| --- | --- | --- | --- |
| 对象与素材 | 契约级达成 | `asset_map.json`、`invariants.json`、节点/素材/SVG 三向 id 对齐 | 只覆盖 case 声明的素材，不猜未声明的科学对象 |
| 风格一致 | 契约级达成 | `style_params.json` 20 行；`consistency_report.json` 逐图逐项 expected/actual/delta | 图例/坐标轴图层缺失时写 `not_applicable`，不冒充通过 |
| 结构保留 | 契约级达成 | 面板顺序、节点数、箭头集合、画布方向；SVG 回读 | 只证明结构与样式，不证明科学结论正确 |
| 科学/数据完整 | 部分达成 | `data_mapping.json` 每图列、单位、样本数、样本数来源、节点到通道；`data_column_mismatch` / `data_unit_mismatch` / `missing` 只记 anomaly，不阻断渲染、不降低顶层 `status`，正常图继续交付 | 平台 case 未声明 `data_source` 时只能写 `not_declared`，不凭空补样本数 |
| 交付合规 | 完全达成 | `contract_guard.py` pass；`compliance_check.py` 八项检查；根路径 `GITHUB_URL.txt` | 只对包内文件和当前 case 契约负责 |

**数字对账**：自测报告写到包外（默认系统临时目录下的
`figure-series-style_selftest/test_report.json`，命令输出会打印实际路径），包内文件在运行时不被改写。
`reconciliation` 段每次按包内实际全部文件重算文件数与字节数，不排除任何包内文件。包根 `gain_report.json` 是冻结报告：只有显式 `--report gain_report.json` 才重写它（确定性、逐字节一致），默认仍写包外临时目录。

对账口径（包内全部文件）：50 文件 / 605738 字节。

运行数、案例数、确定性、文件数、字节任一项不一致，`match=false` 且自测退出码非 0；不再区分
`package_match` 与 `match`。


## 好效果

以下数字均为本机实跑，可用包内命令复现：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 自测 3 案例 × 3 轮 | `python selftest/run_selftest.py` | 9 次运行全过，`deterministic=true`，两个负例按预期报错 |
| 系列一致性 | 包外自测报告（命令输出中的 `report` 路径）的 `series_audit` | `style_params` 20 行 + `parameter_count`/`source_counts`；`consistency_report` 对 example/mock pass 且给 `figures_checked`/`parameters_checked`；`data_mapping` 对 `mock_2fig` 2 图 / 4 节点 / `sample_size=30` / `sample_size_by_figure` |
| 异常交付实测 | `failure_cases`（真实子进程） | 缺图 `missing`、列不一致 `data_column_mismatch`、单位不一致 `data_unit_mismatch` 三条均写入 `anomalies`、顶层 `status=ok`、退出码 0，可用图仍全部写出（2/2、契约 pass）且输出证据文件不减少 |
| 宽松读 + 回显 | `run_case.py --case <unknown-schema>.json` | 不认得的顶层键全部进 `input_keys`；缺 `case_id`/`figures` 时写完整 `status=fail` result，退出码 0 |
| 外部状态 | `run_case.py --case selftest/cases/mock_4fig.json` | `g01_ok4`：`status=ok`、四维 pass、契约 pass、`anomalies=[]`、8 个路径描述符逐键回显；`required_fields` 在 `output_contract_self`；正常 manifest 批次 `status=ok`；无效输入 `fail` |
| 单图 + 跨图 + id 对齐 | `python style_check.py --case ...` | 2 图全过、4 图全过、无共享对象 38/38、长标签 20/20 |
| 变异反例 | `python selftest/run_mutation_tests.py` | 线宽 1.6、近色填充、交换对象 id、字号 14.4 四类全部被捕获 |
| 冻结复用 | `run_case.py --freeze` 后 `--frozen` | `series_add` 通过，`style_reused_from_frozen=true`，三份 frozen 文件 sha256 齐全 |
| 字体度量 | `python selftest/run_font_metrics.py` | 14 组最坏字形 max real/table 0.995（Win）/0.990（Linux）；最紧节点 42.00px = 节点框宽的 22.8%，报告同时给 `min_margin_ratio` |
| 字体栈字符串 | `run_case.py --case <font_string>.json`（`style_ref.font_family="Arial"`） | SVG `font-family="Arial"`；`style_params.parameters.font_family=["Arial"]`；`output/font_family_integrity=pass`；反例 `A, r, i, a, l` 时 `result.contract.status=fail` |
| 3 图示例 | `python run_case.py --case examples/example_series_3fig.json --out <outside>/example_3fig` | `EXIT=0`；`contract=pass`；四维全 pass；`style_params` 与 `consistency_report` 均 pass |
| 样式变体示例 | `python run_case.py --case examples/example_series_variant.json --out <outside>/example_variant` | `EXIT=0`；`contract=pass`；字符串字体 `font-family="Arial"`；`consistency_report.status=pass`，worst `fig_1`，delta 0 |
| 素材变化探针 | `python selftest/run_selftest.py` 的 `asset_variation` | 多余未使用素材 `status=ok` / contract pass；被绘制但未声明 `device` 报 `object 'device' is drawn but not declared in assets`，探针 pass |
| PNG 独立打开 | `python png_audit.py --out ...` | 纯 Pillow：`size=[1180,660] mode=RGB alpha=False ink=28415`，2/2 pass，无 Edge |
| Alpha 机械规则 | `python run_case.py --case selftest/cases/mock_2fig.json --out <包外目录>` 的 `result.figures[*].alpha_basis` | `svg root full-canvas background rect ...; RGB preview`、`alpha=false`、`png_mode=RGB`；无背景 → RGBA；只看 SVG 根 `rect`，不看 case 文案 |
| 输出契约回显 | `python run_case.py --case selftest/cases/mock_4fig.json --out <包外目录>` 的 `result.output_contract` | 只回显 case 声明的 `figure_a..d_{svg,png}` 8 个键，`value` 回填实际写出的 `figures/fig_a.svg` 等；包自述在 `output_contract_self`，不混入回显对象 |
| 模型分支 | `python selftest/run_selftest.py` 的 `model_gate_failures`（受控 stub 生成器，非真实模型） | 畸形/超时回退矢量并写 `limits`；仅 SVG 输出自动栅格化预览且 `backend=model`、`image_model_executed=false`；扁平产物被门禁拦下属历史外部运行记录（未随包），不充当包内验收依据 |
| 契约校验 | `python contract_guard.py ...` | `pass (case_json)` |
| 包合规 | `python compliance_check.py --package .` | 50 文件 / 605738 字节，八项全过（最终扫描；无 png/pyc/__pycache__） |
| v0.8.8 布局签名拆分回归 | 17 共享案例 × 3 次（包外 `regression_evidence_v0.8.8/g01`；含 strict、contract_guard、契约自检） | p4 与 h2 各 3/3：`status=ok`、`failures=[]`、`style_reused_from_frozen=true`、`structure_preserved=pass`，且 `frozen:<fig>/layout_signature` 以通过项在列；其余主案例 8/8、探针 5/5 全过；b1/b2/h1 按预期 `status=failed`，strict 与 guard 均过；负向 fixture（add_node、arrow_shift）各 3/3 报 `frozen:fig_1/layout_signature`、`status=fail` |
| v0.8.9 第三轮返修自测 | `python selftest/run_selftest.py --runs 3 --report <包外>` | 全部用例 pass；隐藏风险探针 9/9（新增 `model_gate_failures`、`long_label_stability`）；确定性 true；对账 50 文件匹配 |
| v0.8.9 模型门禁失败用例 | 同上 `model_gate_failures` | 畸形 XML：`status=ok`、`backend=vector_fallback`、`limits` 含 `model_output_malformed`、`model_retry` attempts 1,1,2,2；超时 1 s：`backend=vector_fallback`、`limits` 含 `model_call_timeout`；仅 SVG：`png_source=rendered_from_svg`、`layout_signature` 与同几何矢量相等、`png_audit` rc=0、`preview_binding` 全 match；错画布 PNG：fail 于 `png_preview`+`svg_png_same_canvas`；运行后改像素：`png_audit` rc=1 失败项 `result_png_sha256`+`png_registration` |
| v0.8.9 长标签稳定性 | 同上 `long_label_stability` | 96 字符标签：`status=ok`、`label_fit` pass、`layout_signature` 与基线相等、`text_metrics_signature` 变化、长标签节点框不越槽位 |
| v0.8.9 外部 case_id 覆盖 | `run_case.py --case-id <id>`；`validation_all.json` 复核 | `result.case_id` 取覆盖值、`case_id_provenance.source=cli`；3 个夹具在显式 `--case-id` 下 `strict_contract_v2` 0 issues；不传时警告仍在（外部清单与夹具内嵌 id 不一致） |
| v0.8.9 baseline 默认路径 | `python baseline_compare.py --case ... --frozen ...`（不传 `--report`） | 报告写到 `/tmp/figure-series-style_gain_*/gain_report.json`，包内文件数不变 |
| v0.9.0 包根 gain_report （历史） | `python run_case.py ... --freeze /tmp/g01_gain_frozen` 后 `python baseline_compare.py --case examples/example_series_3fig.json --workdir /tmp/g01_gain_work --frozen /tmp/g01_gain_frozen --report gain_report.json` | 包根 `gain_report.json` 合法且重生成逐字节一致；`evaluation_mode=non_agent_scripted_baseline`、`agent_arms_executed=false`、`usage_gain_is_agent_gain=false`；skill 1.0/1.0/1.0 vs naive 0.8333/0.7778/0.2222；无绝对路径 |
| v0.9.1 包根 gain_report 绑定 | 同上两条 USAGE.md 命令（cwd=包根，`--report gain_report.json`） | 50 文件逐字节复现；`package_version=v0.9.1`、`skill_sha256`、`package_content_sha256`（49 文件排序清单 SHA-256）、`package_content_manifest`（`sha256_manifest_lines_v1`）；`real_agent_validation_status=UNVERIFIED`、`real_agent_usage_gain=null`、`usage_gain=0` 哨兵；`aggregate.gain` 仅脚本基线差值；无 zip 自引用 |
| v0.9.0 png_audit 路径回退与结构化失败 （历史） | `python png_audit.py --out <复制出的输出目录> --report /tmp/png_audit.json`（不改写 JSON） | 正常输出 `status=pass`、`figures=2`、2/2 pass；删除 PNG → rc=1、`failures[].reason=preview_missing`、`asset` 为该 PNG；破坏字节流 → rc=1、`reason=png_decode_error`；换图/改像素 → rc=1、`reason=check_failed` 并列出 `failed_checks` |
| v0.9.0 外部 case_id 标准包装 （历史） | USAGE 包装命令（`--case-id` / `case_id.txt` + `contract_guard.py --case-id`） | `c601_no_tool`、`c6011-p4-frozen-add` 用 cli、`c601_mismatch_retry` 用 sidecar，各 3 次：`result.case_id` 等于清单 id、`case_id_provenance.source` 为 `cli:--case-id`/`sidecar:case_id.txt`、`strict_contract` 0 issues、`CASE_ID_MISMATCH` 为 0；不传时仍诚实报 warning |
| v0.8.9 包合规 | `python compliance_check.py --package .` | 50 文件 / `562636` 字节，八项全过；`SKILL.md` 7495 字节 |
| v0.9.0 包合规（历史） | `python compliance_check.py --package . --report /tmp/compliance.json` | 50 文件 / 593667 字节，八项全过；`SKILL.md` 7495 字节 |
| v0.9.1 包合规 | `python compliance_check.py --package . --report /tmp/compliance.json` | 50 文件 / 605738 字节，八项全过；`SKILL.md` 7495 字节 |
| v0.8.7 复核返修回归（历史） | 最终复核 c6011-p4-frozen-add / c6011-b1-missing-asset / 官方主案例 3 次 | 该轮 p4 为 `status=fail`，已由 v0.8.8 消除；b1：`result.json` 存在、`status=failed`、`MISSING_ASSET`、strict contract pass；主案例：`status=ok`、四维 pass、`backend=vector_fallback`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null` |
| v0.8.6 隐藏风险探针 | `python selftest/run_selftest.py --runs 3 --report <包外>` | `hidden_risk_probes` 7/7 pass：新增 4 图与替换 3 图复用、5 图、动态 id、样式默认来源、字体回退链、模型对象数重试/回退、无生图工具降级 |
| v0.8.6 新增/替换持久化 | `run_case.py --freeze` / `--frozen`（包外 evidence 目录） | 两组输出均含逐图 `asset_map.json`/`style.json`/`invariant.json`/`invariants.json`/`diff_report.json`/`result.json` 与 SVG/PNG；旧图 SVG 哈希不变，`frozen_layout_checks` 匹配 |
| v0.8.6 naive 对照 | `python baseline_compare.py --case ... --frozen ...` | skill 与 naive 两组真实 SVG 保留，结构保真度/文字准确率/样式一致性三项差异写入 `gain_report.json` |
| 正常 manifest 批次 | `run_case.py --case <manifest>.json --out <outside>/out` | 2 图全在：`status=ok`、`anomalies=[]`、契约 pass、退出码 0；无外部栅格后端时用 Pillow 预览兜底并记 `render_backend=pillow_fallback` |
| 无栅格后端兜底专项 | 屏蔽 `cairosvg`/`resvg`/`rsvg-convert` 后跑 manifest 与 `selftest/run_selftest.py` | 两次 manifest `rc=0`、`status=ok`、`render_backend=pillow_fallback`、PNG 可打开且两次 SHA 一致、输出 SVG 与输入逐字节一致；同环境自测 `RC=0`、`reconciliation.match=true`；结构化主路径 SVG/PNG 哈希与正常环境一致 |
| 提交入口文件 | `Get-Content GITHUB_URL.txt` | 根路径；第一行仓库 URL，第二行 `SKILL.md` |

公开数据集确认 `case-0101`～`case-0104` 四例全部是矢量 SVG：图数分别为 2、3、2、2；
01-03 另给 `assets_map.json` 与三个素材 SVG，01-04 另给 `terms.csv`。本包按图数循环，不写死 2 或 4。
只有 `input_manifest.json`、没有结构化 `figures[]` 时，`run_case.py` 走 manifest 兜底：只挑
`series_*.svg`（不把素材 SVG 当图），逐图复制 SVG 并用 cairosvg/resvg 出同名 PNG（都不可用时用
Pillow 基础形状兜底预览）；声明图全部在磁盘上时顶层写 `status=ok`。manifest 声明了但磁盘缺图时，
缺的图只记 `anomalies` 的 `missing` 并跳过，其余可用图照常写出，顶层维持 `status=ok`。

过程中真实修掉 35 条缺陷（`defect_log.md` D1–D35，其中 D22–D27 为提交前修复，D28–D31 为系列审计与失败处理，D32 为自测报告移出包与全包对账，D33 为示例与素材变化探针，D34 为数据异常记录与正常批次 status=ok，D35 为异常场景顶层 status 不降级与 Pillow 兜底实测），含两个 P0：模型产物被矢量覆盖的假通过、素材 id 不对齐；D19–D21 分别收敛
外部状态、机械 alpha 判据和输出契约回显，D28–D31 收敛系列一致性、数据映射与缺图失败。

未覆盖项已在 `LIMITS.md` 写明：模型路径只用夹具验证了管线，没有验证真实模型画质；字体度量覆盖 14 组
最坏字形而非全部 Unicode；跨图检查拆成共享对象层与全局样式层，共享层只对出现 ≥2 次的对象做逐字段
相等；naive 臂是受控模拟。


## v0.9.1 第四轮复测最小返修：gain_report 绑定与全量复跑

- 修改文件（不新增/不删除，仍 50 文件）：`baseline_compare.py`（`PACKAGE_VERSION="v0.9.1"`、
  `package_binding()`、诚实字段）、`gain_report.json`（重新生成并带绑定）、
  `CHANGELOG.md`/`README.md`/`USAGE.md`/`LIMITS.md`/`SUBMISSION.md`/`SKILL.md`/`defect_log.md`（版本与证据口径）。
- 绑定字段：`package_version`、`skill_sha256`、`package_content_sha256`、`package_content_manifest`
  （49 个非报告文件，按 POSIX 相对路径排序的 `<sha256>  <path>\n` 清单整体 SHA-256；排除
  `gain_report.json`，忽略运行期 `__pycache__/`/`*.pyc`）。复现命令见 `USAGE.md`「baseline_compare.py」；
  包外 `SHA256SUMS.txt` 并列记录 zip、包内 `gain_report.json`、`baseline_compare.py`、`SKILL.md` 的
  SHA-256，互证而不把 zip 哈希写进包内。
- 诚实口径：non-agent 脚本基线不变；`real_agent_validation_status="UNVERIFIED"`、
  `real_agent_arms_executed=false`、`real_agent_usage_gain=null`、`usage_gain=0`（未验证哨兵）；
  真实图像模型仍不可用，保持 `vector_fallback`、`image_model_executed=false`、`model_tool_invoked=false`、
  `style_validation_status=INCONCLUSIVE`、`local_strict_score=null`；`mismatch_retry` 的受控 stub 不是真实模型。
- 回归：在干净临时副本独立复跑全部 17 个共享案例 × 3 次，逐案汇总（`status`、`case_id`、
  `case_id_provenance`、`warnings`、关键结果哈希）与命令保存在包外返修证据目录；三夹具各 3 次
  `CASE_ID_MISMATCH=0`，`png_audit.py` 按 `--out` 重定位、缺/坏/篡改 PNG 返回非零并写结构化失败。
