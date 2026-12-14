# SUBMISSION

版本：v0.7（包内 `CHANGELOG.md` 同版本）。v0.6 缺题面硬要求的 `GITHUB_URL.txt`，已作废。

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
   font-family / font-size **完全相等**；case 节点、`asset_map.json`、SVG `data-*` 按 id 三向对齐。
4. **增量**：`--freeze` 写冻结点，`--frozen` 读冻结点；新图必须复用已冻结的 `style.json` 与
   `asset_map.json`，偏离即 `SpecError`，新增对象须标 `new: true`。
5. **模型门禁**：`lib/capabilities.py` 探测 `resources.yaml`；无工具写 `fallback_reason`，有工具则
   模型产物必须过同一套检查，失败回落并记 `model_gate`，不再用矢量图覆盖模型产物。

## 好效果

以下数字均为本机实跑，可用包内命令复现：

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 自测 3 案例 × 3 轮 | `python selftest/run_selftest.py` | 9 次运行全过，`deterministic=true`，两个负例按预期报错 |
| 宽松读 + 回显 | `run_case.py --case <unknown-schema>.json` | 不认得的顶层键全部进 `input_keys`；缺 `case_id`/`figures` 时写完整 `status=fail` result，退出码 0 |
| 外部状态 | `run_case.py --case selftest/cases/mock_4fig.json` | `g01_ok4`：`status=ok`、四维 pass、契约 pass、8 个路径描述符逐键回显；`required_fields` 在 `output_contract_self`；manifest 样例 `partial`，无效输入 `fail` |
| 单图 + 跨图 + id 对齐 | `python style_check.py --case ...` | 2 图全过、4 图全过、无共享对象 38/38、长标签 20/20 |
| 变异反例 | `python selftest/run_mutation_tests.py` | 线宽 1.6、近色填充、交换对象 id、字号 14.4 四类全部被捕获 |
| 冻结复用 | `run_case.py --freeze` 后 `--frozen` | `series_add` 通过，`style_reused_from_frozen=true`，三份 frozen 文件 sha256 齐全 |
| 字体度量 | `python selftest/run_font_metrics.py` | 14 组最坏字形 max real/table 0.995（Win）/0.990（Linux）；最紧节点 42.00px = 节点框宽的 22.8%，报告同时给 `min_margin_ratio` |
| PNG 独立打开 | `python png_audit.py --out ...` | 纯 Pillow：`size=[1180,660] mode=RGB alpha=False ink=28415`，2/2 pass，无 Edge |
| Alpha 机械规则 | `runtime_out/g01_alpha_rule_test.log` | 全画布背景 `<rect>` → RGB；无背景 → RGBA；不看 case 文案 |
| 输出契约回显 | `runtime_out/g01_contract_echo2/result.json` | 声明的 `figure`/`preview` 键照抄，`value` 回填实际 `figures/fig_a.svg`、`figures/fig_a.png` |
| 模型分支 | `run_case.py --mode model` | flat 产物被 19 项检查拦下并回落；echo 夹具 `backend=model` |
| 契约校验 | `python contract_guard.py ...` | `pass (case_json)` |
| 包合规 | `python compliance_check.py --package .` | 48 文件 / 310,879 字节，七项全过（最终扫描；无 png/pyc/__pycache__） |
| 提交入口文件 | `Get-Content GITHUB_URL.txt` | 根路径；第一行仓库 URL，第二行 `SKILL.md` |

公开数据集确认 `case-0101`～`case-0104` 四例全部是矢量 SVG：图数分别为 2、3、2、2；
01-03 另给 `assets_map.json` 与三个素材 SVG，01-04 另给 `terms.csv`。本包按图数循环，不写死 2 或 4。
只有 `input_manifest.json`、没有结构化 `figures[]` 时，`run_case.py` 走 manifest 兜底：只挑
`series_*.svg`（不把素材 SVG 当图），逐图复制 SVG 并用 cairosvg/resvg 出同名 PNG；顶层状态写
`partial`，`status_detail` 说明缺结构化 case，不冒充已完成样式统一。

过程中真实修掉 21 条缺陷（`defect_log.md` D1–D21），其中本轮新增 7 条，含两个 P0：模型产物被矢量
覆盖的假通过、素材 id 不对齐；D19–D21 分别收敛外部状态、机械 alpha 判据和输出契约回显。

未覆盖项已在 `LIMITS.md` 写明：模型路径只用夹具验证了管线，没有验证真实模型画质；字体度量覆盖 14 组
最坏字形而非全部 Unicode；跨图检查拆成共享对象层与全局样式层，共享层只对出现 ≥2 次的对象做逐字段
相等；naive 臂是受控模拟。


