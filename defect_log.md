# 缺陷记录

级别：P0 结构/交付不可用，P1 维度失分，P2 可读性/维护性。P0 与 P1 必须清零才可交付。

| ID | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D1 | P1 | `stroke_widths` 检查失败：actual 含 `0.0`，expected 为 `{1.0,1.5}`；同时符号库把线宽写死为 1.5，样式配置改不动符号描边 | `runtime_out/mock_2fig/diff_report.json` 首次运行 `status=fail`，`unexpected:[0.0]`（两张图各一条） | 探针只在 `stroke != none` 时统计线宽（箭头填充多边形 `stroke-width="0"` 不再计入）；`_symbol_primitives()` 改为接收 `stroke_width` 参数，取 `style.stroke_width_px.node`，去掉硬编码 1.5 | 重跑 `style_check.py`：26/26 pass；`--palette-variant gray` 下同样 pass |
| D2 | P0 | 手填素材计数与实际摆放不一致：`A_PROC` 声明 5 次，图稿实际摆 4 次，若放行会导致"对象数量用对"维度直接判错 | `SpecError: asset 'A_PROC' declares count=5 but the figures place it 4 times`（`mock_4fig` 首次运行退出码 2） | 保留严格校验不放宽，改案例数据为 4；校验逻辑本身不动——它正是为了拦这类错误 | 重跑 `run_case.py`：四维全 pass；该错误已写入 `references/asset-registry.md` 第 2 节作为规范条款 |
| D3 | P0 | 长标签溢出节点框：`min(max(box_w, min_width), slot*0.62)` 会把框缩到比标签所需更窄，真实字体渲染后文字压出边框，而按旧宽度表 `label_fit` 仍判 pass | `runtime_out/mock_long_label/figures/fig_long.png` 首次渲染：`Tumour-infiltrating CD8+ T` 越出右边框；`diff_report.json` 该案例 13 项全 pass，属"检查漏判" | ① 框宽只增不减：`box_w = max(box_w, min(max(box_w,min_width), slot*0.62))`；② 字宽改为真实字体 advance 计算；字体不可读时按 `CHAR_WORST` 逐字符累加，不再乘 1.15（见 D10），`wrap_text()`、`label_fit` 同步使用 | 重跑：文字全部落在框内（PNG 复核）；`label_fit` 仍 pass，最紧节点相对余量 0.236；三案例共 91 项检查全过 |
| D4 | P2 | `baseline_compare.py` 崩溃：`TypeError: unhashable type: 'set'` | 首次运行 traceback（`style_fields["font_family"].append(...)` 行） | 改为 `probe["font_families"] == {expected_font}` 直接比较集合 | 重跑输出 `aggregate` 三项指标正常 |
| D5 | P1 | naive 对照的 `text_accuracy` 对 skill 路径只有 0.8889：换行会插入源码中不存在的空格（`Tumour- infiltrating`、`（流式细胞 术`），被逐字符比对误判为不一致 | `runtime_out/_baseline` 首次 `aggregate.skill.text_accuracy=0.8889` | 指标改为空白不敏感比较（`normalize_label()` 去掉所有空白后比较字符序列），并在 `gain_report.json.simulation_note` 写明原因；正文严格逐字符比对留给 `figure-label-bilingual` 的 `label_check.py` | 重跑：skill 三项均 1.0，naive 0.4944/0.4444/0.8333，差值写进 `reports/gain_report.json` |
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

| D14 | P0 | 公开清单只有 `input_files[]`、没有 `figures[]` 时，旧 `run_case.py` 直接 `spec_error`，真实案例一个都跑不起来 | 公开 `input_manifest.json` 只列 `series_*.svg` / `style.json` / `assets_map.json`，没有结构化节点 | 增 manifest 兜底：只把 `series_*.svg` 当图（排除素材 SVG），逐图复制并用 cairosvg/resvg 出 PNG；顶层 `status=partial`、`status_detail` 说明缺结构化 case，`limits` 记 `manifest_input_without_structured_case` 与 `figures_copied_without_style_rewrite`，不冒充样式统一 | 2 图 + 1 个素材 SVG 的合成清单：输出 2 图、SVG+PNG 各 2、`contract=pass`、`png_audit 2/2 pass` |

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
| D19 | P1 | 顶层 `status` 自造 `invalid` / `needs_series_ingest` 等值；平台若用固定枚举会违约，自由文本也会让评审以为没跑完 | 旧 `run_case.py` 各分支 | 顶层只用 `ok`/`partial`/`fail`；四种内部状态拆到 `status_detail` 人话；`g01_manifest_result` 降为补充，首选 `g01_ok4` 四图全过 `status=ok` | `g01_ok4`：`status=ok`、四维 pass、契约 pass；`g01_manifest_result`：`partial`；无效输入：`fail` 且退出 0 |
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
5. 公开清单只给 `input_manifest.json`，未给真实 `series_*.svg`；`run_case.py` 新增 manifest 兜底（复制 SVG、用 cairosvg/resvg 出 PNG、顶层 `status=partial`、`status_detail` 记缺结构化 case），但没有在真实 SVG 上跑过。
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
