# 缺陷记录

级别：P0 结构/交付不可用，P1 维度失分，P2 可读性/维护性。P0 与 P1 必须清零才可交付。

> 说明（v0.9.1）：表中出现的 `runtime_out/...` 路径均为历史外部运行记录（未随包），不充当包内验收依据；当前验收以包内可复现命令与报告索引为准。

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D1 | P1 | `stroke_widths` 检查失败：actual 含 `0.0`，expected 为 `{1.0,1.5}`；同时符号库把线宽写死为 1.5，样式配置改不动符号描边 | `runtime_out/mock_2fig/diff_report.json` 首次运行 `status=fail`，`unexpected:[0.0]`（两张图各一条） | 探针只在 `stroke != none` 时统计线宽（箭头填充多边形 `stroke-width="0"` 不再计入）；`_symbol_primitives()` 改为接收 `stroke_width` 参数，取 `style.stroke_width_px.node`，去掉硬编码 1.5 | 重跑 `style_check.py`：26/26 pass；`--palette-variant gray` 下同样 pass |
| D2 | P0 | 手填素材计数与实际摆放不一致：`A_PROC` 声明 5 次，图稿实际摆 4 次，若放行会导致"对象数量用对"维度直接判错 | `SpecError: asset 'A_PROC' declares count=5 but the figures place it 4 times`（`mock_4fig` 首次运行退出码 2） | 保留严格校验不放宽，改案例数据为 4；校验逻辑本身不动——它正是为了拦这类错误 | 重跑 `run_case.py`：四维全 pass；该错误已写入 `references/asset-registry.md` 第 2 节作为规范条款 |
| D3 | P0 | 长标签溢出节点框：`min(max(box_w, min_width), slot*0.62)` 会把框缩到比标签所需更窄，真实字体渲染后文字压出边框，而按旧宽度表 `label_fit` 仍判 pass | `runtime_out/mock_long_label/figures/fig_long.png` 首次渲染：`Tumour-infiltrating CD8+ T` 越出右边框；`diff_report.json` 该案例 13 项全 pass，属"检查漏判" | ① 框宽只增不减：`box_w = max(box_w, min(max(box_w,min_width), slot*0.62))`；② 字宽改为真实字体 advance 计算；字体不可读时按 `CHAR_WORST` 逐字符累加，不再乘 1.15（见 D10），`wrap_text()`、`label_fit` 同步使用 | 重跑：文字全部落在框内（PNG 复核）；`label_fit` 仍 pass，最紧节点相对余量 0.236；三案例共 91 项检查全过 |
| D4 | P2 | `baseline_compare.py` 崩溃：`TypeError: unhashable type: 'set'` | 首次运行 traceback（`style_fields["font_family"].append(...)` 行） | 改为 `probe["font_families"] == {expected_font}` 直接比较集合 | 重跑输出 `aggregate` 三项指标正常 |
| D5 | P1 | naive 对照的 `text_accuracy` 对 skill 路径只有 0.8889：换行会插入源码中不存在的空格（`Tumour- infiltrating`、`（流式细胞 术`），被逐字符比对误判为不一致 | `runtime_out/_baseline` 首次 `aggregate.skill.text_accuracy=0.8889` | 指标改为空白不敏感比较（`normalize_label()` 去掉所有空白后比较字符序列），并在 `gain_report.json.simulation_note` 写明原因；正文严格逐字符比对留给 `figure-label-bilingual` 的 `label_check.py` | 重跑：skill 三项均 1.0，naive 0.4944/0.4444/0.8333，差值写进 `gain_report.json`（当时写到包内 `reports/` 子目录；该路径已废弃，v0.9.0 起随包报告在包根 `gain_report.json`，命令见 USAGE.md） |
| D6 | P2 | 稀疏面板视觉过大空白：节点框被固定在 `node_min_width_px`，在宽面板里像邮票 | `runtime_out/mock_2fig/figures/fig_1.png` 第一版 | 框宽按槽位宽 62% 上限增长（只增不减），高度按宽度的 0.34 增长并受可用高约束 | 复核 2 图、4 图、长标签三种版式的 PNG，节点与面板比例正常，检查项不变仍全过 |

## 复测汇总

- `selftest/run_selftest.py`：3 案例 × 3 轮 = 9 次运行，`deterministic: true`，`status: pass`；两个负例按预期抛出 `asset` 与 `duplicate node_id` 错误。
- `style_check.py`：2 图 26 项、4 图 52 项、长标签 13 项，全 pass；`examples/example_series_case.json` 26 项全 pass。
- `baseline_compare.py`：skill 1.0/1.0/1.0，naive 0.8333/0.4944/0.4444。
- `compliance_check.py`：见 `reports/compliance_report.json`，六项全过（文件数、体积、二进制、符号链接、凭证、frontmatter）。
## 第二轮评审后的修复（D7–D13）

评审指出"跨图一致性只验证了每张图自身合规""素材只验证数量没验证 id"。以下条目按发现顺序记录，全部有可复跑证据。

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D7 | P1 | 跨图一致性形同虚设：`stroke_widths` 只判断每个值落在 `{1.0,1.5}`，图 1 用 1.0、图 2 用 1.5 各自通过，系列并不统一 | 旧 `style_check.py` 输出 `stroke_widths: pass`，`actual` 为逐图集合 | 新增 `lib/series.py`：`node_facts()` 读回每节点 fill/stroke/stroke-width/font-family/font-size/symbols；`cross_figure_checks()` 对在 ≥2 图出现的对象类要求逐字段**完全相等**，产出 `series/shared_objects` 与 `series/object:<id>/<field>` | `runtime_out/a_mock_2fig` 从 26 项变 37 项全 pass；第五轮加 `global/arrowhead_size_set` 后为 38 项；变异测试把二图线宽改 1.6 后 `series/object:data/stroke_width` 报错 |
| D8 | P1 | 素材只校验数量：声明数量等于实摆数量，挡不住把 A 对象的素材摆到 B 的位置 | 旧检查只有 `asset_counts` | `alignment_checks()` 三向对齐 case 节点清单、`asset_map.json` occurrences、SVG 中带 `data-node-id`/`data-object-id`/`data-symbol` 的节点，产出 `ids/node_object_map`、`ids/asset_occurrences`、`ids/symbol_binding`、`ids/no_orphan_nodes` | 交换两节点 `data-object-id`（符号不动）后 `ids/node_object_map` 与 `series/object:cell/symbols` 同时报错，见 `selftest/reports/mutation_report.json` |
| D9 | P1 | 新增/替换单图没有验证"沿用已冻结样式"：原实现每次从 case 重新推导样式，等于没有冻结 | 无 `--frozen` 参数，manifest 无复用字段 | `lib/spec.py` 增 `resolve_style(case, frozen)`、`build_asset_map(..., frozen)`、`write_frozen_snapshot()`、`load_frozen_snapshot()`；偏离冻结值抛 `SpecError`；`render_series.py` 增 `--freeze` / `--frozen`，manifest 写 `style_reused_from_frozen`、`frozen_source`、`frozen_snapshot_sha256` | `series_base_3fig` 冻结后，`series_add_4th` 输出 `reused: True`、三份 frozen 文件 sha256 齐全、51 项检查全过（含 `frozen/style_identity`、`frozen/active_palette`、逐对象 `frozen/object:<id>/*`） |
| D10 | P1 | 字宽安全系数 1.14/1.15 无依据，且平台字体与本机不同 | 旧 `configs/style_default.json` 只有裸数字 | 删除全局系数：字体文件存在时用 FreeType 真实 advance（系数 1.0）；字体不可读时按 `CHAR_WORST` 逐字符累加。`run_font_metrics.py` 增 `min_margin_ratio`，按相对余量选最紧节点 | 双平台实测：Windows max real/table 0.995、Linux 0.990；最紧节点 `42.00px / margin_ratio 0.228`（Win）与 `42.00px / 0.236`（Linux）；`coefficient_used=1.0`、`fallback_per_char_table=true` |
| D11 | P0 | 模型分支"假通过"：原实现先生成模型产物、随后用矢量产物覆盖同路径，门禁读到的永远是矢量图 | 代码走查发现写文件顺序颠倒 | 模型产物写入后不再覆盖，改由 `_model_reports()` 读回模型产物建 manifest，再跑同一套 `style_check`，失败即回落并记 `model_gate` 与 `fallback_reason` | `runtime_out/model_flat`：flat 产物无 `data-*`，19 项失败，`fallback_reason=model_output_failed_checks:19`；`runtime_out/model_echo`：`backend=model`、`producer=["model","model"]` |
| D12 | P2 | 能力探测缺失：没有生图工具时也不写原因，无法区分"没走模型"与"模型失败" | 旧 result 无 `capability` 字段 | 新增 `lib/capabilities.py`，探测三处 `resources.yaml`，返回 available/tool/version/reason/checked_paths；`render_series` 在 `mode=model` 时先探测，不可用写 `vector_fallback` + `fallback_reason=no_image_tool:*` | `runtime_out/model_flat/result.json` 与 `model_echo/result.json` 均含 `capability` 与 `model_calls` |
| D13 | P2 | PNG 预览用自写编码器，无法证明别的工具能打开 | 旧实现只有自写 PNG writer | `png_audit.py` 只做独立解码：Pillow 打开报 size/mode/alpha，手工解析 IHDR，核对 result 双路径与 `png_sha256`；不调用 Edge、不做 IoU | Linux：2/2 pass，`size=[1180,660] mode=RGB alpha=False ink=28417`；无 Edge 依赖 |

| D14 | P0 | 公开清单只有 `input_files[]`、没有 `figures[]` 时，旧 `run_case.py` 直接 `spec_error`，真实案例一个都跑不起来 | 公开 `input_manifest.json` 只列 `series_*.svg` / `style.json` / `assets_map.json`，没有结构化节点 | 增 manifest 兜底：只把 `series_*.svg` 当图（排除素材 SVG），逐图复制并用 cairosvg/resvg 出 PNG；`status_detail` 说明缺结构化 case，`limits` 记 `manifest_input_without_structured_case` 与 `figures_copied_without_style_rewrite`，不冒充样式统一（v0.8.5 起正常 manifest 顶层 `status=ok`，见 D34/D35） | 2 图 + 1 个素材 SVG 的合成清单：输出 2 图、SVG+PNG 各 2、`contract=pass`、`png_audit 2/2 pass` |

### 变异反例汇总（`selftest/run_mutation_tests.py`）

对已渲染 SVG 做四类篡改后重跑 `style_check`，全部被捕获：

- M1 第二图线宽 1.6 → `series/object:data/stroke_width`
- M2 第三图某节点近色填充 `#EAF1F7` → `series/object:cell/fill`
- M3 交换两节点 `data-object-id` → `series/object:cell/symbols` + `ids/node_object_map`
- M4 标签字号 14.4 → `series/object:*/font_size`

调试中修掉两个真实缺陷：复制后的 manifest 里 SVG 是绝对路径，导致检查重读基线（改为复制后重指路径）；swap 变异误把 symbol 元素的空 object-id 写回（加 `is not None` 守卫）。报告：`selftest/reports/mutation_report.json`，`summary.status=pass`。

## 第五轮修复（D15–D22）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D15 | P1 | ΔE 阈值 10 与实测 30–55 之间空 20，检查没有区分度；且未给阈值依据 | 默认色板最小 30.607，CVD 38.403，阈值 10 永不触发 | 保留 10 作为“明显可辨”下限，补来源 `Brychtova & Coltekin (2015/2016)`；阈值写入 `threshold_source`，不把 10 当质量分 | 边界色板 `#808080/#9C9C9C` 实测 ΔE00=9.616，`palette_delta_e` fail；默认/CVD 仍 pass |
| D16 | P1 | `text_width_safety` 配置仍留 1.15，文档写成“由 1.15 上调为 1.15”，与实际代码（effective 1.0）不一致 | `configs/style_default.json` 与 README | 配置改 1.0，说明“有字体走 FreeType 系数 1.0；无字体逐字符累加，无全局系数”；absolute 42px 同时给 22.8% 相对余量 | `run_font_metrics.py`：max real/table 0.995，最紧 42.00px / 0.228 |
| D17 | P2 | G01 result.json 只记 PNG 尺寸与 sha，没有 alpha 与依据；旧判据是“case/style 未要求透明”，属于推断 | 旧 `figures[]` | 逐图加 `png_mode`、`alpha`、`alpha_basis`、`svg_background`；改由 D20 的 SVG 背景矩形规则机械决定 | `g01_ok4` 四图均 `alpha=false`、`mode=RGB`、`alpha_basis` 指向全画布背景矩形 |
| D18 | P1（文档/复盘） | 第一轮与第三轮报告里“旧版 0/4 捕获”这句话未经复核即发布，且被主控误当作“早期自评虚高”的关键证据；实际归档两个 zip 实跑均 4/4 | `runtime_out/legacy_g01_first/.../mutation_legacy_first_stdout.log`、`runtime_out/legacy_g01/.../mutation_legacy_stdout.log` 均 `mutations:4,status:pass` | 撤回该表述；不把 presence-only 结果当历史；方法学对照改用 `runtime_out/synthetic_baseline_zero_check_mutations.log`，文件名与 JSON 均标 `synthetic_baseline`、`historical:false`；报告正文注明“不是历史版本” | 归档无 0/4；synthetic_baseline 基线 `caught:0`，已标注 synthetic 且 `historical:false`，明确不是历史版本；旧包 4/4 原始 stdout 保留 |
| D19 | P1 | 顶层 `status` 自造 `invalid` / `needs_series_ingest` 等值；平台若用固定枚举会违约，自由文本也会让评审以为没跑完 | 旧 `run_case.py` 各分支 | 顶层只用 `ok`/`partial`/`fail`；四种内部状态拆到 `status_detail` 人话；`g01_manifest_result` 降为补充，首选 `g01_ok4` 四图全过 `status=ok`（v0.8.5 起正常 manifest 也为 `ok`，见 D34/D35） | `g01_ok4`：`status=ok`、四维 pass、契约 pass；`g01_manifest_result`：`ok`；无效输入：`fail` 且退出 0 |
| D20 | P1 | PNG alpha 用“case 未要求透明”推断，不是可机械复核的判据 | 旧 `alpha_basis` | 解析 SVG 根节点：有覆盖全画布且 fill 非 none 的背景 `<rect>` 出 RGB，否则出 RGBA；逐图记 `svg_background` | `g01_ok4` 四图均为全画布背景矩形 → RGB；`g01_alpha_rule_test.log`：有背景 RGB、无背景 RGBA |
| D21 | P1 | `output_contract` 只在 manifest 分支自述形状，结构化 case 不落；真实 case 若是键到路径声明，无法对照；且自述与声明混在同一层 | 旧 `result.json` 无 `output_contract` 或只有自述 | 回显只抄 case 声明键，一个不多；未声明则空对象；自述单独放 `output_contract_self` | `g01_ok4` 为 8 个路径键 + 独立 `output_contract_self`，`required_fields` 不再混入；`g01_contract_echo2` 补最小回显 |
| D22 | P2 | 包内 CHANGELOG 只有 `1.0.0`，没有可提交版本号；“第五轮”跨轮对不上，GitHub tag 无处落 | `CHANGELOG.md` | 改为 `v0.6`，注明旧 `1.0.0` 是内部草稿；GitHub tag 以 v0.6 为准 | 包内 CHANGELOG 首行 `## v0.6` |

## 提交前硬要求修复（D27）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D27 | P0 | 47 文件包缺题面硬要求的 `GITHUB_URL.txt`；challenge-c6011c12 第 82 行要求该文件，第 38 行要求与 `SUBMISSION.md` 同放提交目录根路径。缺它会让“交付与配置合规”直接失分，且此前 v0.6 冻结件因此作废 | 包根目录 47 文件清单无 `GITHUB_URL.txt`；题面两处硬要求 | 在包根新增 `GITHUB_URL.txt`：第一行 `https://github.com/liang-92/figure-series-style`，第二行 `SKILL.md`；版本升 v0.7，v0.6 标注作废 | 根目录 48 文件；`GITHUB_URL.txt` 56 字节、两行、首行 URL、次行 `SKILL.md`；合规扫描通过 |

## 自评重算（第五轮口径）

**内部口径，仅供纵向比较，不是玻尔平台分。** 四维等权、每维 25 分是自造口径；平台没有给这两题
公开维度权重，因此不能拿 87.5 直接对标 85 的提交线。下表另给“对标 85 的缓冲判断”：按最可能被评委
压分的维度打保守值，用作首提风险评估。

| 维度 | 内部档位 | 内部得分 | 对标 85 的缓冲 | 依据 |
| --- | --- | --- | --- | --- |
| 对象与素材用对 | 满 | 25 | 24 | 三向 id 对齐 + 交换对象 id 反例被捕获；真实案例未拿到，留 1 分 |
| 画法与配色字体统一 | 半 | 12.5 | 10 | **固定扣分，不是待确认**：模型路径只有 echo 夹具，真实生图未跑；平台题面明确要求调用生图模型并按实际生成图评测 |
| 科学内容完整保留 | 满 | 25 | 24 | 对象计数、关系三元组、节点 id 全等；相对余量 0.228；真实字体差异留 1 分 |
| 交付与配置合规 | 满 | 25 | 24 | 48 文件 / 310,767 字节；七项合规全过；逐图 SVG+PNG 双路径；真实输入未跑留 1 分 |
| **合计** |  | **87.5** | **82** | 内部 87.5 只用于前后版本自比；对 85 的保守判断是 82，低于提交线 3 分，不能写成“稳过” |

未闭合项（逐条列出，不合并）：

1. 真实生图模型未执行：`backend=model` 只出现在 echo 夹具，flat 夹具被 19 项检查拦下。模型画质、模型对 `data-*` 约定的服从度均未知；G01 的 12.5 已按固定扣分处理。
2. 字体度量覆盖 14 组最坏字形，未穷举全部 Unicode 与用户字体；换字体需重跑 `selftest/run_font_metrics.py`。
3. 跨图一致性已拆两层：共享对象层做逐参数全等；`global/stroke_width_set`、`global/font_family_set`、`global/font_size_set`、`global/node_size_floor`、`global/arrowhead_size_set`、`global/palette_object_map` 不依赖对象重叠。两图无共享对象的基线 38 项全过，第二图 12→12.5pt 漂移被 `global/font_size_set` 抓到。
4. PNG 审计已改为纯 Pillow、无 Edge；它核对文件真实性、尺寸、模式、alpha、双路径与 sha256，不做 SVG/PNG 逐像素 IoU。
5. 公开清单只给 `input_manifest.json`，未给真实 `series_*.svg`；`run_case.py` 新增 manifest 兜底（复制 SVG、用 cairosvg/resvg 出 PNG、`status_detail` 记缺结构化 case；v0.8.5 起正常 manifest 顶层 `status=ok`），但没有在真实 SVG 上跑过。
6. 第 4 图对象 class 名变化的“标 new”测试尚未闭环：现有 `new:true` 机制能登记新对象，但 `object_id` 相同、class 名不同的情形仍按 `object_id` 合并；要么补 class 到身份键，要么在报告中保留为未闭合项，不能写成已覆盖。




## 第六轮修复（D28–D31）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D28 | P1 | 系列一致性只有形容词，没有逐图逐项的表；风格参数来源也说不清 | 旧 `result.json` 无 `style_params` / `consistency_report`；`style_params` 首次把已声明的 palette 记成 `package_default` | 新增 `lib/series_audit.py`；`_table(style, case)` 按 `style_ref.palette` 逐键标来源；输出 20 行参数表、逐图 expected/actual/delta 与最差图 | `mock_2fig`：20 行，palette.primary/secondary/accent 来源为 `style_ref.palette`；`consistency_status=pass` |
| D29 | P1 | 数据到图形的映射不可见；同 schema 下换列、换单位没有硬失败 | 旧报告无 `data_mapping`；构造 `failure-shared` 案例后首次运行 | `lib/spec.py` 加 `data_source`/`data` 合同校验；`series_audit` 输出每图列、单位、样本数、节点到通道；`data_column_mismatch` / `data_unit_mismatch` 进 `failures` | `mock_2fig`：2 图 / 4 绑定节点 / sample_size 30；两条失败实测均 `result.status=fail` |
| D30 | P2 | manifest 声明了 `series_*.svg` 但磁盘缺图时静默跳过，等于把缺图当通过 | 构造 3 图 manifest、只给 2 个 SVG | `run_case.py` manifest 分支先检查声明文件是否存在，缺图写 `missing` 并停止 | `failure_cases.missing_figure`：`manifest declares figure(s) that are missing on disk: series_c.svg` |
| D31 | P2 | 审计表把“声明/默认”混在一起，评审无法判断参数是题面给的还是包默认 | `style_params.json` 首次输出 17 行 `package_default` | 每个参数行加 `source`；palette 按 `style_ref.palette` 逐键判定，字号/线宽按声明键判定 | `mock_2fig`：3 行 palette 来源正确，其余默认行保持 `package_default` |

## 第七轮修复（D32）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D32 | P0 | `selftest/reports/test_report.json` 在提交包内，自测运行会改写它，导致同一 zip 连跑两次的物理总字节与 SHA256 不一致；对账又排除该文件，平台按 zip 实际字节核对会对不上 | v0.8.2 冻结包物理 368,024 字节、对账 351,186 字节；解压后跑自测变为 368,173 字节 | `selftest/run_selftest.py` 的报告默认写到系统临时目录，并拒绝 `--report` 指向包内；自测工作目录也在包外创建并清理；包内删除 `test_report.json`；`reconciliation` 改为按包内全部文件重算，不排除任何文件 | 解压后连跑两次自测，包内文件数、总字节与 SHA256 均与冻结时一致；详见 `SUBMISSION.md` 对账行 |

## 第八轮补强（D33）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D33 | P1 | 无随包示例素材；样式变体只有临时 case，无法证明不同图数、标签、字体族、颜色和字号不会被误判；素材多余/缺失也没有自测探针 | 平台反馈“无随包示例素材、样式冻结窗口窄”；自测此前只有 3 个 mock 正例 | 新增 `examples/example_series_3fig.json` 与 `examples/example_series_variant.json`；`selftest/run_selftest.py` 增加 `asset_variation` 探针，分别验证多余未使用素材保持通过、被绘制但未声明素材明确失败 | 两个示例 `EXIT=0`、`contract=pass`；变体 `font-family="Arial"`、`consistency_report.status=pass`、worst `fig_1` delta 0；`asset_variation.extra_asset.status=ok`、`missing_asset.detail=object 'device' is drawn but not declared in assets` |

## 第九轮补强（D34）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D34 | P1 | 数据契约异常（缺图 `missing`、列不一致 `data_column_mismatch`、单位不同 `data_unit_mismatch`）在 `load_case` / manifest 入口直接抛 `SpecError`，整批写 `status=fail` 且不产出任何图，正常图被连坐；正常 manifest 批次也因缺结构化 case 固定 `status=partial` | v0.8.4 三条探针均 `result_status=fail`、`figure_count=0`；正常 manifest 批次 `status=partial` | `lib/spec.py` 改 `collect_data_anomalies()` 只收集异常不抛错；`run_case.py` 把异常写入 `result.anomalies` 与 `data_mapping.anomalies`；manifest 缺图跳过后继续交付可用图；正常结构化/manifest 批次 `status=ok`；无外部栅格后端时 Pillow 基础形状兜底预览 | 自测 3 案例 × 3 轮 + 3 示例全部 `status=ok`、`anomalies=[]`；三条异常探针 `status=ok`、`exit_code=0`、`figure_count=2`、anomaly code 命中；正常 manifest 2 图 `status=ok`、`anomalies=[]` |

## 第十轮补强（D35）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D35 | P1 | v0.8.5 初版把异常场景顶层 `status` 从 `ok` 降为 `partial`，属于实际状态行为变化，仅告警就降级可能误伤正常交付；Pillow 兜底预览缺少无外部栅格后端的专项实测 | 主控复评指出需确认题面是否接受 `partial` 并补兜底实测；v0.8.5 初版三条异常探针 `result_status=partial` | `run_case.py` 去掉异常触发 `status=partial` 的分支：顶层 `status` 仍由四维与契约决定，`anomalies` 原样保留（`data_mapping.status` 标 `partial` 供审计）；manifest 缺图但可用图与 PNG 写出时也维持 `ok`；`selftest/run_selftest.py` 断言异常探针 `status=ok` 并记录输出文件清单 | 三条异常探针均 `status=ok`、`exit_code=0`、`figure_count=2`、输出文件集合与正常基线一致（2 SVG+2 PNG+全部审计 JSON）；屏蔽 cairosvg/resvg/rsvg-convert 的专项实测 `rc=0`、`render_backend=pillow_fallback`、PNG 可打开且两次一致、自测 `RC=0`、结构化主路径 SVG/PNG 哈希不变 |

## 第十一轮补强（D36–D42，v0.8.6）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D36 | P1 | v0.8.5 样式缺项只记顶层 `defaulted_keys`，嵌套字号/线宽/调色板缺项没有逐项默认值与依据；`style_params.json` 把声明字号/线宽误标为 `package_default` | 旧报告无 `basis`；自定义 `font_scale_pt.node`/`stroke_width_px.node` 时审计来源判定与 `style_ref` 不一致 | `lib/spec.py` 增 `defaulted_entries`（key/value/source/basis）与 `requested_font_family`；`lib/series_audit.py` 用嵌套声明键判定来源并逐行补 `defaulted/default_value/basis` | `style_default_provenance` 探针 pass：`typography.node` 来源 `style_ref`，`typography.title`/`legend.position`/`palette.primary` 带 `default_value`/`basis`，20 行表保持 |
| D37 | P1 | 字体缺失只返回空族名或静默回退，没有可核验回退链；回退字体未写入 SVG 字体栈；字体绝对路径混入 `style_digest` 会造成跨平台漂移 | 旧 `textmetrics.configure()` 无 `fallback_level/resolved_path/basis` | `lib/textmetrics.py` 返回完整 `font_resolution` 并区分 requested/package_fallback/table_builtin；`lib/spec.py:font_stack()` 追加回退字体；`lib/svg_writer.py:style_digest()` 排除来源元数据与字体绝对路径 | `font_fallback_chain` 探针 pass：缺失字体名走 `package_fallback`、回退字体进 SVG `<style>`、`metrics_backend=freetype:*`；清空字体表仍 `table_builtin` 且渲染通过 |
| D38 | P1 | 模型产物对象数不符时只有通用 style_check 回落，缺少先重生成一次的纠正机会；无生图工具降级没有统一 `degradation_path` | 旧 manifest 无 `model_retry` 与逐图重试记录 | `render_series.py` 增 `_model_mismatches()` 与 `_layout_signature()`；不符图仅重生成一次（`model_calls.attempt=2`），仍不符回退矢量并写 `object_count_mismatch_after_retry` 与 `limits`；manifest/result 写 `degradation_path` | 模型重试探针 pass：`retry_good` 二次恢复 `backend=model`、`model_calls.attempts=[1,1,2]`、`model_retry.status=passed_after_retry`；`always_bad` 二次仍坏回退 `backend=vector_fallback`、`degradation_path=svg_text_layer_composition`、2 图齐全、status=ok |
| D39 | P1 | 模型提示词未明确锁定示意风格，存在增写实纹理/渐变/阴影的风险 | 旧提示词无 style lock 段落 | `lib/model_adapter.py:build_prompt()` 增 `[STYLE LOCK]`：schematic scientific illustration、flat solid color fills、no photorealistic textures/gradients/shadows/3D | 模型探针检查 `.prompt.txt` 含 `schematic` 与 `no photorealistic textures` pass |
| D40 | P1 | 无生图工具时未统一记录降级路径与 limits；manifest 真实公开案例的 `files` 键与 `inputs/series/*.svg` 嵌套路径未识别 | 旧 `run_case.py` 只认 `input_files` 与顶层文件名，公开 manifest `files` 分支会漏识别；旧 limits 只写 `no_image_tool` | `run_case.py` manifest 兼容 `files` 与嵌套路径并写 `degradation_path=svg_text_layer_composition`；`render_series.py` 无工具写 `model_backend_unavailable:*` limits | `no_image_tool_fallback` 探针 pass：`fallback_reason=no_image_tool:*`、limits 命中、`degradation_path=svg_text_layer_composition`、2 SVG+2 PNG、status=ok/契约 pass |
| D41 | P1 | 新增/替换图没有逐图 `invariant.json` 与布局签名，无法证明复用冻结样式/素材同时节点数、箭头、面板顺序、布局不变；冻结模式审计与 `style_check.py` 仍按 case 重推样式，自定义调色板会被误报 | 旧输出只有 `invariants.json`，无 `frozen_layout_checks`；自定义 palette 冻结增量案例首次 `style_check` 误报 palette 偏离 | `render_series.py` 写 `invariant.json`、逐图 `layout_signature` 与 `frozen_layout_checks`；`run_case.py` 冻结审计与 `style_check.py --frozen` 从冻结 `style.json` 解析；`baseline_compare.py` 支持 `--frozen` | `series_reuse` 探针 pass：新增 4 图/替换 3 图均 status=ok、契约 pass、旧图 SVG 哈希不变、`style_reused_from_frozen=true`、新旧对象 origin 正确、替换图 `layout_signature` 与基线一致、五件 JSON 齐全 |
| D42 | P2 | 图稿数量与动态 id 缺少显式隐藏风险实测；`series_add_4th.json` 新素材未带 `asset_id` | 旧自测只覆盖 2/3/4 图固定样例，无 5 图、动态 `asset_id/object_id/node_id` 探针 | `selftest/run_selftest.py` 增 7 项 `hidden_risk_probes`；`selftest/cases/series_add_4th.json` 素材补 `A_REAGENT`；断言 5 图、动态 id、默认值、字体回退、模型重试/无工具降级 | 开发版自测 `hidden_risk_probes.summary={probes:7,passed:7,status:pass}`；5 图输出 5 SVG+5 PNG、动态 id 全量按 case 读取并进入 asset_map 与 SVG `data-*`。旧 v0.8.5 冻结件与 G04 v1.1.4 未改动 |

## 第十二轮最终复核返修（D43–D46，v0.8.7）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D43 | P1 | `c6011-p4-frozen-add` 的 `global/node_size_floor` 按精确相等比较，长标签导致较大节点被误报 max_delta=23.5；`series_audit.consistency_status=fail` 但顶层仍 `status=ok` | 最终复核报告 G01 节与缺陷并集；旧 p4 `result.status=ok`、`failures=["global/node_size_floor"]` | `lib/series_audit.py` 改为 floor 下限语义并记录 shortfall/overshoot；单图标 not_applicable；`run_case.py` 将审计 fail 合入 `style_consistency`/`failures`/`status_detail`，未知检查兜底映射；`node_min_size_px` 显示为 `global/node_size_floor`；冻结布局签名变化追加显式失败项 | p4 重跑 `status=fail`、`consistency_status=pass`、`status_matches_audit` pass；单图动态 id 探针 pass；合成审计 fail 探针顶层非 ok 且 `series_consistency:global/node_size_floor` 入 failures |
| D44 | P1 | `c6011-b1-missing-asset` 缺素材抛 SpecError，rc=1、stderr traceback、无 result.json | 旧 B 复核运行目录只有 stdout/stderr、无 output/result.json | `run_case.py` 捕获 SpecError/ValueError/KeyError/OSError 写结构化结果：`status=failed`、`figures=[]`、四维 not_checked、`failures=[{code:MISSING_ASSET,...}]`、`failure_code` 与契约回显 | b1 3 次重跑 rc=1、stderr 空、result.json 存在、strict contract pass、`boundary_missing_asset_explicit` pass |
| D45 | P1 | 无真实图像模型时把矢量结果写成 style pass，证据口径不清；受控 stub 也易被误读为真实模型 | 旧 p1 `backend=vector`、无 `style_validation_status/local_strict_score` | `run_case.py` 输出 `backend=vector_fallback`、`fallback_reason`、`degradation_path=svg_text_layer_composition`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null`；stub 标 `model_execution_kind=controlled_stub_generator`；`render_series.py` 记录降级后端 | 官方主案例及 no_tool 探针 3 次复跑均 `style_validation_status=INCONCLUSIVE`、`local_strict_score=null`；retry 探针只证明控制流 |
| D46 | P2 | 无字体环境 Linux 上回退链只找 Windows 路径，落 table_builtin；单图审计在修复 D43 时可能把无 global 检查误判 fail | 本机 selftest 首次 `font_fallback_chain` 与 `dynamic_ids` fail | `lib/textmetrics.py` 增加 Linux DejaVu/Noto 回退候选（仅未知字体族走 package_fallback，已知族在本机缺文件时保留原字体栈名并用 table 度量）；`lib/series_audit.py` 对单图无 global 检查写 `not_applicable`；补充外部复跑日志与严格契约校验 | selftest hidden_risk_probes 7/7 pass；单图/5 图/新增替换探针全 pass |

## 第十三轮第二轮严格复测返修（D47–D49，v0.8.8）

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D47 | P1 | `c6011-p4-frozen-add` 与 `c601_h2_add_6f3a` 在 v0.8.7 各 3/3 次 `status=fail`、`failures=["frozen:fig_1/layout_signature"]`、`structure_preserved=fail`，但节点/标签/箭头/素材计数与 `series_audit.consistency_status=pass` 全部通过 | 输入包 `current_result.json`：`frozen_layout_checks.fig_1.match=false`，`expected` 与 `actual` 仅因标签折行不同；`_layout_signature()` docstring 声称排除标签文本，实际哈希了 `box`/`font_size_px`/`line_count` | `render_series.py:_layout_signature()` 只哈希 canvas、`panel_boxes`、节点 panel/lane/槽位中心与箭头拓扑；新增 `_text_metrics_signature()` 记录 box/字号/折行/折线，仅信息字段 | p4/h2 各连续 3 次 `status=ok`、`failures=[]`、`structure_preserved=pass`、`style_reused_from_frozen=true`；`text_metrics.match=false` 如实记录折行变化 |
| D48 | P1 | `series_audit.consistency_status` 与 `result.status` 由两处分别计算，出现“审计 pass、结构 fail”时无法从单一字段追溯判定来源 | v0.8.7 `result.status` 由 `_external_status(dimensions)` 得出，`series_audit` 只写 consistency/data_mapping 两个子状态 | `run_case.py:_apply_single_source_status()`：`result.status`、`series_audit.overall_status` 同取四维聚合；新增 `structure_status`、`status_basis`、`status_scope`、`status_consistency`；已声明 fail 不被升级 | 17 例 3 次回归中 `status_consistency.match=true` 全通过；负向 fixture `overall_status=fail` 与 `result.status=fail` 一致 |
| D49 | P1 | 结构摘要与对象绑定耦合：`c601_h2_add_6f3a` 复用 `figure_id=fig_1` 但把 n3/n4 绑定改为 process/tissue，被当成结构变更；同时冻结检查只在失败时留痕，通过时无证据，无法排除“跳过检查” | h2 `object_binding` 对比：n3 data→process、n4 process→tissue，其余 panel/lane/中心/箭头一致；v0.8.7 `diff_report.json` 无 pass 侧 `frozen:*` 记录 | 新增 `object_binding`/`object_binding_signature` 并在 `frozen_layout_checks.<fig>.object_binding.changes` 逐节点列出；冻结检查通过也写 `frozen:<fig>/layout_signature` pass 记录；新增包外正/负向 fixture（加节点、箭头端点 +37.5 px） | h2 `status=ok` 且 `object_binding.changes` 留证；负向 fixture 两种变异各 3 次均 `failures=["frozen:fig_1/layout_signature"]`，同批 fig_2 `match=true` |

## 第十四轮第三轮返修（D50–D56，v0.8.9）

| 编号 | 级别 | 现象 | 根因 | 修复 | 验证 |
| --- | --- | --- | --- | --- | --- |
| D50 | P1 | 模型路径的 `result.figures[*].layout_signature` 为 `null`，模型产物没有结构签名可比对 | v0.8.8 的 `_model_reports()` 只回读计数，未生成几何摘要 | `render_series.py` 新增 `_structure_geometry_from_probe()` / `_layout_signature_from_probe()`，模型与矢量共用 `svg_probe`；节点槽位由 `data-cx`/`data-cy` 给出 | `selftest` `model_gate_failures.svg_only_model_success`：模型路径 `layout_signature` 与同几何矢量输出完全相等（2/2 图） |
| D51 | P1 | 模型返回畸形 XML 时 `ET.parse` 抛异常，进程崩溃；模型调用超时未捕获 | `_model_mismatches()` 直接 `svg_probe.probe()`；`model_adapter.generate()` 未捕获 `TimeoutExpired` | 畸形记为 `malformed_svg:*` 不符项并走一次重试，仍失败 `fallback_reason=model_output_malformed:*`、`limits` 含 `model_output_malformed`；超时转 `ModelUnavailable("tool_timeout")` 并写 `model_call_timeout` | `selftest` `model_gate_failures.malformed`（4 次调用：1,1,2,2）与 `.timeout`（1 s 超时）均 `status=ok` 回退矢量 |
| D52 | P1 | 模型只写 SVG 时没有 PNG 预览，交付必 fail；PNG 被改写/改尺寸只靠 IHDR 尺寸检查 | `_model_reports()` 无 PNG 时仅记 limit；`build_dimensions` 只看尺寸与可读 | 缺 PNG 时用 `png_writer.rasterize_svg()` 按同一画布栅格化并记 `png_source=rendered_from_svg`；新增 `svg_png_same_canvas` 与 `svg_png_content_registration`；`png_audit.py` 增加 `png_registration` 与 sha 比对 | 自测 `svg_only_model_success` 通过 `png_audit`；`wrong_png_canvas` 在 `png_preview`/`svg_png_same_canvas` 判 fail；`png_tamper_rejected` 中 `result_png_sha256` 与 `png_registration` 同时 False |
| D53 | P1 | 96 字符长标签被排成单行，节点框宽 660 px 超出画布（x=-104.97），而 `label_fit` 仍 pass | `max_text_w` 第二个候选 `(avail_w/per_lane)*0.62` 漏减符号与 3×padding；`wrap_text` 2/3 行都放不下时 `or [text]` 退回单行 | `layout_engine.py` 预算改为 `slot_budget - symbol_size - 3*pad`；`_wrap_label` 在 0.8 倍字号仍放不下时使用新增的 `textmetrics.wrap_text_hard()`（词内硬断，字号取阶梯内 0.8） | 自测 `long_label_stability`：`status=ok`、`label_fit` pass、`layout_signature` 与基线相等、`text_metrics_signature` 变化、节点框留在槽位内（148.77 px < 槽位 244 px） |
| D54 | P1 | 评测扫描 `validation_all.json` 对 3 个探针夹具报 `CASE_ID_MISMATCH` 契约警告 | A_probe 的 `case.json` 是主案例逐字节拷贝（内嵌 id 为 `c6011-p1-twofig`），p4 的 `case.json` 内嵌 `c6011-p4-frozen` 而清单 id 为 `c6011-p4-frozen-add`；包无法从 `/input` 知道外部 id | `run_case.py` 增加 `--case-id`、同目录 `case_id.txt`、`FIGURE_SERIES_CASE_ID`/`CASE_ID` 覆盖并写 `case_id_provenance`；`contract_guard.py` 同步接受 `--case-id`；USAGE 说明限制 | 以 `--case-id <清单 id>` 复跑 3 个夹具：`strict_contract_v2` 0 issues；不传时 `result.case_id` 仍照抄输入，警告仍在（已在报告列为外部事项） |
| D55 | P2 | `baseline_compare.py` 默认把 `gain_report.json` 写到包内并不存在的 `reports/` 子目录，运行即污染包（文件数 50→51） | 默认路径写死在包内子目录 | 默认改到 `tempfile.mkdtemp(prefix="figure-series-style_gain_")`；v0.9.0 起包根随附冻结 `gain_report.json`（由 `--report gain_report.json` 显式重生成，不再使用 `reports/` 子目录）；USAGE/CHANGELOG 同步；`compliance_check.py --report` 示例改为 `/tmp/...` | 不传 `--report` 实跑：报告路径在 `/tmp/figure-series-style_gain_*`，包内文件数不变；包根 `gain_report.json` 重生成逐字节一致 |
| D56 | P2 | `SKILL.md` 8182 字节超过 7500 字节上限 | 失败与降级细则全部堆在 SKILL | 细则迁到 `USAGE.md`「失败与降级细则」，SKILL 保留要点并引用；文件数保持 50 | `wc -c SKILL.md` = 7495；`compliance_check.py` frontmatter 合法 |

## 第十五轮第四轮返修（D57–D62，v0.9.0）

| 编号 | 级别 | 现象 | 根因 | 修复 | 验证 |
| --- | --- | --- | --- | --- | --- |
| D57 | P1 | 包根 50 文件中没有 `gain_report.json`，baseline 证据只在包外；文档却称报告在包内可复现 | v0.8.9 为防污染把默认报告改到包外后，没有在包内保留冻结报告 | 包根新增 `gain_report.json`（由 `baseline_compare.py` 对 `examples/example_series_3fig.json` + 冻结快照生成），替换未被引用的静态样例 `selftest/reports/global_style_report.json` 保持 50 文件；报告新增 `evaluation_mode=non_agent_scripted_baseline`、`agent_arms_executed=false`、`usage_gain_is_agent_gain=false`、`honesty_note`，`frozen_source` 只记快照目录名 | 包根目录按 USAGE 两条命令重生成：与随包文件 SHA256 一致；默认不传 `--report` 仍写包外临时目录；文件数 50 |
| D58 | P1 | 共享验证调用未传 `--case-id`，3 个夹具 × 3 次仍有 9 条 `CASE_ID_MISMATCH` 契约警告 | 上一版只有参数，没有把“必须由外部传入”的调用包装写成标准流程 | `USAGE.md` 新增「标准外部调用包装」小节（清单取 id → `--case-id` + `contract_guard.py --case-id`；无清单时 `case_id.txt`），`README.md` 快速开始与 `SKILL.md` 步骤 8 同步；不传时警告保留 | `c601_no_tool`/`c6011-p4-frozen-add` 用 `--case-id`、`c601_mismatch_retry` 用 `case_id.txt`，各 3 次：`result.case_id`=清单 id、`case_id_provenance.source`=`cli:--case-id`/`sidecar:case_id.txt`、`strict_contract` 0 issues、`CASE_ID_MISMATCH` 0 |
| D59 | P1 | 把输出目录复制到本地后直接跑 `png_audit.py` 报 `preview missing`（manifest 里是 `/app/output/...` 绝对路径）；PNG 解码失败或篡改时抛裸 Traceback，无结构化失败字段 | `audit()` 直接用 `Path(entry["png"]).exists()`；`ihdr`/`Image.open` 未捕获异常 | 新增 `_resolve_asset()`：路径不存在时把 `/app/output/...` 回退到 `--out/...`；逐图捕获异常写 `failures[]`/`errors[]`（`figure_id`、`asset`、`resolved_path`、`reason`、`failed_checks`）并返回 1；manifest/result 不可读也给结构化报告 | 复制盲测输出到 `/tmp` 不改 JSON：`status=pass`、`figures=2`；删 PNG → rc=1 `preview_missing`；破坏字节流 → rc=1 `png_decode_error`；换成另一张图的 PNG → rc=1 `check_failed`（`result_png_sha256`） |
| D60 | P2 | `SUBMISSION.md`、`LIMITS.md`、`USAGE.md`、`README.md` 把包外 `runtime_out/...` 当作当前证据 | 多轮迭代遗留历史外部路径 | SUBMISSION 的 Alpha 规则与输出契约回显改为包内 `run_case.py` 可复现命令；模型分支改为 `selftest` 受控 stub 并标注历史外部运行不充当验收依据；LIMITS 同步；defect_log 表头声明 `runtime_out/...` 均为历史记录；USAGE 示例改 `<包外输出目录>` | `grep -n runtime_out` 在 SUBMISSION.md/LIMITS.md/USAGE.md/README.md/SKILL.md 为 0 命中；defect_log 命中行均在“历史外部运行记录”声明下 |
| D61 | P2 | `defect_log.md` D5/D55 仍写旧的 `reports/gain_report.json` 路径 | 历史条目未随版本更新 | D5/D55 改述为当时路径并注明已废弃；包根 `gain_report.json` 为当前路径 | `grep -n "reports/gain_report" defect_log.md` 仅余“当时”历史说明行 |
| D62 | P2 | `compliance_check.py` 的 SKILL 上限为 8 KB，与验收口径 7500 字节不一致 | 常量沿用平台旧上限 | `MAX_SKILL_BYTES = 7500`，docstring/USAGE 同步 | `compliance_check.py` 八项 pass；`SKILL.md` 7495 字节 |

## 第十六轮第四轮复测返修（D63–D64，v0.9.1）

| 编号 | 级别 | 现象 | 根因 | 修复 | 验证 |
| --- | --- | --- | --- | --- | --- |
| D63 | P0 | 包根 `gain_report.json` 合法可复现，但未绑定当前版本、SKILL 与包内容清单哈希；zip 哈希也不能自引用 | v0.9.0 报告只写 non-agent 口径与指标，无包身份字段 | `baseline_compare.py` 增 `PACKAGE_VERSION="v0.9.1"` 与 `package_binding()`，报告顶层写 `package_version`/`skill_sha256`/`package_content_sha256`/`package_content_manifest`（49 文件排序清单算法）；包外 `SHA256SUMS.txt` 互证 zip/报告/脚本/SKILL | 干净副本按 USAGE.md 两条命令逐字节复现；`sha256sum` 与包外记录一致；`compliance_check.py` 50 文件八项 pass |
| D64 | P1 | 17 个共享案例本轮未独立全量复跑；文档仍以旧版本号作为当前包定义 | 上一轮只跑了三夹具专项与旧报告引用 | 在干净临时副本独立复跑 17 案例 × 3 次，生成逐案结构化汇总（status/case_id/provenance/warnings/关键结果哈希）；当前版本引用统一 v0.9.1，历史条目加历史标注 | 17/17 案例通过预期断言（含 3 边界失败按预期 fail），三夹具 9 次 `CASE_ID_MISMATCH=0`，`png_audit` 重定位通过、篡改结构化失败；真实模型不可用保持 INCONCLUSIVE |
