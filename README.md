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
├── baseline_compare.py           # naive 对照，出 gain_report.json（包根随附冻结版）
├── lib/                          # textmetrics / spec / layout_engine / svg_writer / png_writer
│                                  # svg_probe / model_adapter
├── assets/symbols.json           # 24×24 归一化符号库（矢量与预览共用）
├── configs/style_default.json    # 数值化样式默认值（含 gray / cvd 备选调色板）
├── templates/prompt_templates.md # 素材级提示词模板 + result.json 形状
├── references/                   # 素材登记、样式规范、校验规则
├── examples/                     # 示例案例
├── selftest/                     # 正例、负例、变异、字体度量与 reports/
```


## 第十二轮复测返修（v0.9.1）

- 包根 `gain_report.json` 显式绑定当前版本：`package_version="v0.9.1"`、`skill_sha256`、
  `package_content_sha256`（49 个非报告文件的排序 SHA-256 清单再取 SHA-256）与
  `package_content_manifest`（算法 `sha256_manifest_lines_v1`）；不写 zip 自引用，外部 `SHA256SUMS.txt`
  把 zip、报告、生成脚本与 SKILL 哈希互证。文档相对命令逐字节复现。
- 诚实口径：`real_agent_validation_status="UNVERIFIED"`、`real_agent_arms_executed=false`、
  `real_agent_usage_gain=null`、`usage_gain=0`（未执行真实 Agent 臂的哨兵值）；`aggregate.gain`
  仍是 non-agent 脚本基线差值；真实图像模型不可用，保持 `vector_fallback` / `INCONCLUSIVE`。
- 全部 17 个共享案例在干净临时副本独立复跑并输出逐案结构化汇总；三夹具、`png_audit` 重定位与
  包外历史路径清理等既有验收不回退；文件数保持 50。

## 第十一轮新增（v0.9.0，历史）

- 包根随附 `gain_report.json`（`baseline_compare.py` 输出，可逐字节重生成，命令见 `USAGE.md`）；
  报告明确是 **non-agent 脚本基线**：`evaluation_mode=non_agent_scripted_baseline`、
  `agent_arms_executed=false`、`usage_gain_is_agent_gain=false`，不冒充真实 Agent 增益或模型评测。
  包内文件数保持 50（移除未被引用的静态样例 `selftest/reports/global_style_report.json`）。
- `png_audit.py` 支持把 `/app/output/...` 绝对路径回退到 `--out` 相对路径：把 `output/` 复制到任意
  目录直接 `python png_audit.py --out <副本>` 即可；删除或篡改 PNG 时返回非零，并在 `failures`/`errors`
  写出失败资产（`figure_id`、`asset`、`resolved_path`、`reason`、`failed_checks`），不抛裸 Traceback。
- 外部 `case_id` 标准调用包装写入 `USAGE.md`「外部 `case_id` 覆盖」与 `SKILL.md` 步骤 8：外部清单 id
  与夹具内嵌 id 不同时必须 `--case-id`/`case_id.txt` 传入；未传时 `contract_guard.py --case-id`
  如实报 `CASE_ID_MISMATCH`。
- 文档不再把包外历史输出路径当作当前证据；`defect_log.md` 中此类路径统一标注为历史外部运行。
- `compliance_check.py` 的 SKILL.md 字节上限改为 7500。

## 第十轮新增（v0.8.6）

- 图稿数量与动态 id：不写死 2/3/4 图，实测 5 图正常批次；`asset_id`、`object_id`、`node_id`、
  `asset_id` 全量从 `case.json` 读取并写入 `asset_map.json` 与 SVG `data-*`。
- 样式缺项可追溯：`style.json.defaulted_entries` 逐项记录缺项 key、采用值、来源
  `configs/style_default.json` 与中文依据；`style_params.json` 20 行逐行带
  `source/defaulted/default_value/basis`。字体缺失走回退链，`font_resolution` 记录
  requested_stack / resolved_family / resolved_path / fallback_level / basis，并把实际回退字体
  追加进 SVG `font-family` 栈；无任何字体文件时落到 `table:builtin` 并记录依据。
- 结构门禁与降级留痕：模型产物按 SVG probe 核对 panel_order / node_count / arrow_count /
  panel_node_counts / relation_set / object_counts；对象数量不符仅对不符图重生成一次，仍不符回退
  矢量并写 `object_count_mismatch_after_retry` 与 `model_retry`；无生图工具时
  `degradation_path=svg_text_layer_composition` 走 SVG 文本层合成降级，产物与主路径状态不变。
- 提示词锁风格：`lib/model_adapter.py` 的 `[STYLE LOCK]` 明确 schematic scientific illustration、
  flat solid color fills，禁止写实纹理、渐变、阴影与 3D 渲染。
- 新增/替换系列可复核：输出 `invariant.json`（与 `invariants.json` 同源别名）、逐图
  `layout_signature` 与 `manifest.frozen_layout_checks`；冻结复用、新增图、替换图、5 图、动态 id、
  样式默认、字体回退、模型重试/无工具降级 7 项隐藏风险探针全部实跑通过。
- manifest 兜底兼容公开案例真实 `files` 键与 `inputs/series/*.svg` 嵌套路径；冻结模式
  `style_check.py` 也改为从冻结 `style.json` 解析预期样式，避免自定义调色板被误报。
- 旧版冻结件、平台提交与 GitHub 均未动；不写预计分数。

## 第九轮新增（v0.8.5）

- 数据契约异常只记录 anomaly、不阻断：缺图 `missing`、列不一致 `data_column_mismatch`、单位不同
  `data_unit_mismatch` 不再抛 `SpecError` 打断整批；写入 `result.json` / `data_mapping.json` 的
  `anomalies` 与 `data_mapping.status=partial`；`series_audit` 任一子审计为 `fail` 时先合并入 `style_consistency=fail`，顶层 `status` 不得为 `ok`。仅数据契约 anomaly 不降级，可用图照常
  渲染并全部通过检查。
- 顶层状态：结构化案例四维全过为 `ok`；manifest 声明图齐全或部分缺图但可用图与 PNG 已写出均为 `ok`
  （缺结构化 case 与缺图事实在 `limits`、`status_detail`、`anomalies` 说明）。无外部栅格后端时用
  Pillow 基础形状兜底预览，只影响 PNG 预览，不影响 SVG 拷贝与主路径状态。
- 审计报告补强：`style_params.json` 增 `parameter_count` / `source_counts` / `figures`；
  `consistency_report.json` 增 `figures_checked` / `parameters_checked`；`data_mapping.json` 增
  `anomalies`、`sample_size_by_figure`、`channels` 汇总。
- 不新增强制降级门禁；`v0.8.4` 的字体修复、示例与素材探针保持不变。

## 第八轮新增（v0.8.4）

- 补两组可运行示例：`examples/example_series_3fig.json`（3 图、不同标签、CVD 调色板）与
  `examples/example_series_variant.json`（2 图、字符串字体 `Arial`、不同字号/线宽）。
- `selftest/run_selftest.py` 新增 `asset_variation` 探针：多余未使用素材保持通过；被绘制但未声明的
  `device` 必须报 `object 'device' is drawn but not declared in assets`，避免 invariants 误报。
- 新增 `example_suite`：2 图、3 图、样式变体三组示例都走完整渲染与校验，防止示例只是摆着。
- 字体族按 CSS 语义比较：大小写、引号差异不误判（`Arial` = `arial`），但不同 family alias
  （如 `Microsoft YaHei UI`）仍判失败；字符串字体回归保持不变，示例输出 `font-family="Arial"`，
  `style_params` 不出现逐字符列表。
- `selftest/run_global_style_tests.py` 增加正例：把示例 SVG 的 `Arial` 全改成 `arial`，检查必须
  `pass`；原来的 `font_family_alias` 反例仍必须 `fail`。

## 第七轮新增（v0.8.3）

- 自测报告移到包外，默认写入系统临时目录下的 `figure-series-style_selftest/test_report.json`；
  自测工作目录也在包外创建并清理，运行 `selftest/run_selftest.py` 不再改写提交包。
- 对账改为按包内实际全部文件重算，不排除任何包内文件；包内不再包含会自我改写的测试报告。
- 字体修复与 G04 位图路径保持不变；本版只改包装、自测路径和相关文档。

## 第六轮新增（v0.8.2）

- 系列一致性从形容词变成表：`style_params.json` 固定配色、字号、线宽、图例位置、刻度策略；
  `consistency_report.json` 对同批每张图逐项给 expected/actual/delta，指出哪张偏离、偏多少。
- 每图数据映射：`data_mapping.json` 记录 `data_source`、各节点绑定的列、单位、样本数与视觉通道；
  未声明时明确写 `not_declared`，不凭空补样本数。
- 失败处理：缺图、数据列不一致、单位不同三条均为真实子进程实测，写入 `failure_cases`。
- 图例/坐标轴图层在当前渲染器中通常不存在，报告写 `not_applicable`，不冒充通过。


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
要求四类全部被检查捕获。报告默认写到包外的 `figure-series-style_selftest/` 目录，命令输出会打印实际路径。

## 快速开始

```
python run_case.py --case /input/case.json --out /app/output
python style_check.py --case /input/case.json --out /app/output
python contract_guard.py --case /input/case.json --result /app/output/result.json
```

外部编排器若给夹具另派了清单 `case_id`（与 `case.json` 内嵌 id 不同），必须按 `USAGE.md`
「外部 `case_id` 覆盖」的标准调用包装传 `--case-id <清单 id>`（或放 `case_id.txt`），并给
`contract_guard.py` 传同一个 `--case-id`；不传时契约会如实报 `CASE_ID_MISMATCH`。

## 已验证的事实（可复现）

- 3 个 mock 案例各跑 3 次，`deterministic: true`，9 次运行全部通过，报告在包外临时目录。
- `examples/` 两组示例均实测 `EXIT=0`、`contract=pass`：3 图示例四维全 pass；2 图变体示例
  `font-family="Arial"`、`consistency_report.status=pass`、worst `fig_1` delta 0。
- 系列审计：`style_params.json` 20 行参数 + 来源统计、`consistency_report.json` 对 example/mock
  均为 pass 并给 `figures_checked`/`parameters_checked`、`data_mapping.json` 对 `mock_2fig` 为
  2 图 / 4 个绑定节点 / `sample_size=30` / `sample_size_by_figure`。
- 异常交付实测：缺图 `missing`、列不一致 `data_column_mismatch`、单位不一致 `data_unit_mismatch`
  三条只记 anomaly、顶层 `status=ok`、退出码 0，可用图仍全部写出、证据文件不减少且契约 pass。
- 正常批次实测：3 个 mock 各 3 轮、3 组示例、正常 manifest 批次全部 `status=ok`、`anomalies=[]`。
- 检查项数：2 图 26 项、4 图 52 项、长标签 13 项，全 pass。
- naive 对照：结构保真度 1.0 vs 0.8333、文字准确率 1.0 vs 0.4944、样式一致性 1.0 vs 0.4444。
- 包合规：文件数、单文件体积、总体积、二进制、符号链接、凭证、frontmatter 七项全过（`compliance_check.py` 报告列八项检查）。
- `png_audit.py`：把任意输出目录复制到本地后不改写 JSON 直接 `--out <副本>` 为 `pass`（manifest 的 `/app/output/...` 自动回退到 `--out`）；删除 PNG → 非零退出且 `failures[].reason=preview_missing`；破坏字节流 → `png_decode_error`；换图/改像素 → `check_failed` 且 `failed_checks` 列出失败项。
- 包根 `gain_report.json`：non-agent 脚本基线（skill 1.0/1.0/1.0 vs naive 0.8333/0.7778/0.2222），由 `baseline_compare.py` 复现，重生成逐字节一致。

## 不做什么

不重画科学结构、不做位图修复、不做纯改字（改用 `figure-label-bilingual`）。详见 `LIMITS.md`。

## v0.8.7 返修复核

按最终复核报告修复 G01 三类问题：系列审计 `node_size_floor` 改为下限语义并合并审计 fail 到顶层状态；
缺素材输出结构化 `status=failed`/`MISSING_ASSET` 而非 traceback；无真实模型时显式
`backend=vector_fallback`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null`。
正常主路径、五件套输出与异常记录语义保持不变。

## v0.8.8 布局签名拆分

第二轮本地严格复测残余的 `c6011-p4-frozen-add` 与 `c601_h2_add_6f3a` 都败在同一个摘要上：
`_layout_signature()` 把节点框、字号与折行数也哈希进去，换标签就换签名。v0.8.8 把摘要拆成三份：

- `layout_signature`：canvas、面板框、节点槽位（panel/lane/中心）、箭头拓扑与线宽，结构性、与文字无关；
- `object_binding`：槽位→`object_id` 绑定，单列成 `changes` 供阅读，不参与 fail 判定；
- `text_metrics_signature`：节点框、字号、折行数、实际折线，只作信息字段。

`result.status` 与 `series_audit.overall_status` 由同一个四维聚合函数产出，`structure_status` 直取
`structure_preserved`；冻结检查通过时也会在 `evidence` 里留下一条 pass 记录。

## v0.8.9 第三轮返修

- 结构签名改为从 SVG 探针回读（schema 3.0），矢量与模型路径同一口径；模型路径不再返回
  `layout_signature: null`，并附带 `style_facts` 与 `asset_alignment`。
- 模型失败模式补齐：畸形 XML、超时、缺 PNG（栅格化补齐）、错画布 PNG、运行后像素篡改。
- 预览一致性：`svg_png_same_canvas` + `svg_png_content_registration` + `png_audit` 配准与 sha 校验。
- 长标签按槽位预算换行/缩字号/词内硬断，不再把节点框撑出面板；`SKILL.md` 压到 ≤7500 字节。
- 外部 `case_id` 覆盖（`--case-id` / `case_id.txt` / 环境变量）与 `case_id_provenance`。
- `baseline_compare.py` 默认报告移出包目录。
