# LIMITS

诚实列出本包在当前环境里做不到或没验证的事。能定位到具体检查项的，都在 `result.json.limits` 里以同名字段暴露，不靠"已在 LIMITS 说明"抵扣检查失败。

## 1. 图像模型路径只做了管线验证，没有验证模型质量

`lib/model_adapter.py` 只在运行时 `resources.yaml` 声明了可执行生图工具时才会调用；`lib/capabilities.py` 负责探测 `/app/environment/resources.yaml`、`/input/.../resources.yaml` 与包内 `environment/resources.yaml` 三处。本机没有生图工具，模型分支用 `selftest/fixture_generator.py` 顶替，验证的是四件事：命令是否真的被调用、返回码是否被读、产物是否过同一套检查、门禁失败是否回落且写 `fallback_reason`。

没有验证的是：真实生图模型能否产出满足 `data-*` 结构约定的 SVG/位图。fixture 产出的"平图"被 19 项检查拦下并回落，说明门禁会拒绝不合格产物；这不等于真实模型一定能过。受控 stub 夹具（`selftest` 的 `model_gate_failures.svg_only_model_success`）的 `backend=model` 只证明管线可达，不证明画面质量。

## 2. 矢量路径只产出示意图形

符号库为 24×24 归一化几何（cell / cell_cluster / molecule / tissue / device / data / process），能表达"对象-关系"结构，不表达真实形态学细节。需要写实细胞形态的案例，本包给出结构正确的示意版，并在 `limits` 说明未做写实绘制。

## 3. 字宽用真实字体 advance；无字体时逐字符查表

有字体文件时走 `freetype:<file>` 后端（Pillow `getlength()` 的真实 advance width），
`text_width_safety` 固定为 1.0。只有找不到字体时才退回 `CHAR_WORST` 逐字符累加，不再乘
1.14/1.15 这类全局系数。`selftest/run_font_metrics.py` 的 real/table 比值只作回归检查，
不是安全系数。

已实测 14 组最坏字形（W/M/WWWW/MMMM/AVATAR/中文全角/`10^{6}`/`1×10^{6} 个细胞/mL`/`37 °C`/
`± SD`/`pH 7.4`/`μL·min^{-1}`/全角标点/长英文标签）。没有穷举全部 Unicode 组合，也没有覆盖
用户自装的花体、压缩体；换字体族要重跑 `selftest/run_font_metrics.py`。

## 4. 余量用相对值，不用绝对像素

`label_fit` 与 `font_metrics_report.json` 同时给 `margin_px` 与 `margin_ratio`（余量占节点框宽度的比例）。
报告以 `min_margin_ratio` 找最紧节点，绝对像素只作辅助；同一 42px 在 300px 宽和 1200px 宽画布上
含义不同，不能拿绝对像素跨画布比较。

## 5. PNG 预览的独立性

`png_audit.py` 只用 Pillow 独立解码 PNG（报 size / mode / alpha / IHDR 位深与色彩类型），再核对
SVG 的 `width`/`height`、`result.json` 的 `svg`/`png` 双路径与 `png_sha256`。它不调用 Edge、
不启动浏览器、不依赖本机字体，因此在 Linux 提交容器里可复现。它检查的是预览文件是否真实、尺寸
是否匹配、是否有墨迹，不是 SVG 与 PNG 的逐像素视觉一致性；后者由渲染器本身与 `png_writer` 共用
同一组基元来保证，不在本脚本里重复做 IoU。

## 6. 跨图一致性拆成两层

共享对象层：同一对象类在 ≥2 张图里出现时，fill / stroke-width / font-family / font-size 必须完全相等。
全局样式层：不要求对象重叠，单独校验线宽档位集合、字号阶梯、字体族、色板映射规则、箭头长度与图例块
尺寸在所有图之间一致。两图没有共享对象时，全局层仍会触发；只出现在一张图里的对象不做共享层比较，
但仍受全局层与 `frozen/object:*` 约束。

三向对齐依赖 SVG 里的 `data-node-id` / `data-object-id` / `data-symbol`。若下游工具重写 SVG 时剥掉
`data-*`，对齐会整体失败（`ids/no_orphan_nodes` 报错），不会被当成通过。

## 7. naive 基线的性质

`gain_report.json` 的 naive 臂是受控模拟：同一个渲染器，喂入"整图重画"式的输入（样式按图轮换、箭头退化为顺序链、长标签截断）。它衡量冻结流程相对于无约束流程的差距，不是对某个模型能力的评测。报告里 `simulation_note` 已写明，不得引用为外部模型分数。v0.9.0 起报告顶层固定写 `evaluation_mode="non_agent_scripted_baseline"`、`agent_arms_executed=false`、`usage_gain_is_agent_gain=false` 与 `honesty_note`：未执行真实 Agent 臂，`gain` 是脚本对脚本的基线差值，不得写成真实 Agent 增益。

## 8. 不处理的结构变更

案例若要求增删节点、改箭头语义、改面板顺序，本包不会自行修改结构，而是按 case.json 原样渲染。强行让渲染器"适配"新结构会导致 invariants 与图稿不一致，属于本包明确拒绝的行为。增量替换单图走 `--freeze` / `--frozen`：新图必须复用冻结的 `style.json` 与 `asset_map.json`，偏离即 `SpecError`。

## 9. 成绩口径

包内所有数字来自本机实跑（3 案例 × 3 轮 selftest、2/3/4 图与无共享对象案例、4 类变异反例、
冻结点复用、字体度量 14 组）。不含也未声称玻尔平台的评分结果。公开清单显示 G01 四例全部是矢量 SVG，
但模型路径仍未在真实案例上执行。

## 10. 数据异常是审计记录，不是硬门禁

缺图、列不一致、单位不同等数据契约异常只写入 `anomalies`（`result.json` 与 `data_mapping.json`），
不中断渲染，也不直接改变顶层 `status`：四维全过且契约通过的正常交付仍为 `ok`；但 `series_audit` 的 `consistency_report`/`data_mapping` 任一子审计为 `fail` 时必合并入 `style_consistency=fail`，顶层不得为 `ok`；`data_mapping.status`
在存在异常时标 `partial` 供审计。manifest 在无外部栅格后端时用 Pillow 基础形状兜底预览，该预览只
保证尺寸与可打开，只影响 PNG 预览，不改输入 SVG 拷贝与主路径结构化渲染。

## 11. 模型重试只纠正数量/结构不符

模型产物回读后若对象数量、节点、箭头或面板结构不符，只对不符图重生成一次，并在
`manifest.model_retry` 记录 `status`、`retry_for`、`first_mismatch`、`model_calls.attempt=2`；
重试仍不符回退矢量并写 `object_count_mismatch_after_retry` / `limits`。一次重试不等于真实模型
稳定收敛；真实环境无工具时直接走 `svg_text_layer_composition`，该降级只改变生图路径，不删除
SVG/PNG 主产物与四维检查。

## 12. 字体回退与默认值来源

`font_resolution` 记录实际解析字体路径与 `fallback_level`（requested / package_fallback /
table_builtin）；`package_fallback` 会把包内可用回退字体追加进 SVG CSS 字体栈，因此不同操作系统
命中的回退字体可能不同，但 `style_digest` 已排除字体绝对路径与来源元数据。`defaulted_entries`
只记录采用 `configs/style_default.json` 的缺项，不臆造 case 未声明值；冻结案例的默认值继承自冻结
`style.json`，不重新补齐。

## 13. 新增/替换布局签名比较的边界

v0.8.8 起 `layout_signature` 只摘要与文字无关的结构几何：canvas、`panel_boxes`、节点
id→`panel_id`/`lane`/槽位中心、箭头 from/to/relation 与 stroke_width（锚点取槽位中心）。标签文本、
节点框尺寸、解析字号、折行数与实际绘制折线写入 `text_metrics_signature`，只作信息字段，不参与
失败判定。因此“只换标签、折行变化”保持结构签名不变；面板顺序、节点归属面板、槽位位置、箭头几何、
画布变化仍报 `frozen:<fig>/layout_signature`。

节点槽位→`object_id` 的绑定单独记入 `object_binding`，在 `frozen_layout_checks.<fig>.object_binding`
中列出逐节点变化但不判 fail：新增图可能复用同一 `figure_id` 并重绑对象（`c601_h2_add_6f3a`）。
对象是否用对由每次运行的 `ids/node_object_map`、`object_counts`、`asset_map` 硬校验，不依赖冻结摘要。
5 图实测只证明循环逻辑与渲染能力，不构成对任意图数或任意科学语义的保证。

## 14. v0.8.7 外部验收边界

- 真实图像模型路径仍未执行：无 `resources.yaml` 或工具不可用时只写 `backend=vector_fallback`、
  `style_validation_status=INCONCLUSIVE` 与 `local_strict_score=null`；受控 stub 仅验证控制流，
  不等于真实模型通过样式验证。
- 包内 `selftest` 仅作自测，不替代外部评分器；平台四维若给出扣分日志，以外部日志为准。
- 缺素材/非法箭头等输入失败返回结构化 JSON（`status=failed`/`fail` + `failure_code`），不生成图；
  正常批次与仅记录数据契约 anomaly 的批次仍保持四维与契约决定的 `status=ok`；`series_audit` 任一子审计 `fail` 强制顶层非 `ok`。

## 15. v0.8.8 外部验收边界

- 真实图像模型、真实双 Agent 臂、Agent 视觉读图生成 `labels_plan`、位图上标精确 OCR 仍未执行；
  `style_validation_status` 保持 `INCONCLUSIVE`，`local_strict_score` 保持 `null`。
- 模型路径（`backend=model`）的 `_model_reports()` 依旧不计算 `layout_signature`，冻结检查对该路径为
  `not_available`；本次只在矢量路径验证结构签名拆分，模型路径属未验证项。
- `object_binding` 跨冻结快照只记录变化、不判 fail；该取舍由 `c601_h2_add_6f3a` 触发（同一
  `figure_id` 的 n3/n4 由 data/process 改为 process/tissue），报告逐节点留证。
- 负向 fixture 为包外工具，结果不计入平台分数；包内 `selftest` 同样不作为外部验收依据。

## 16. v0.8.9 外部验收边界

- 本环境没有真实图像模型或托管生图工具，也没有 `resources.yaml`；`--mode model` 只能靠受控
  stub 生成器验证流程与门禁。真实模型的画质、几何还原度与提示词遵循度仍未验证；
  `image_model_executed` 在 stub 与矢量路径上均为 `false`。无真实模型时保持
  `style_validation_status=INCONCLUSIVE`，不得把 stub 输出写成模型质量已通过。
- 模型路径的 `layout_signature` 由生成 SVG 的 `data-*`/几何回读而来；真实模型若做不到等价的
  面板/槽位/箭头几何，冻结比对会判 fail（这是预期语义，未在真实模型上实测）。
- `case_id` 对齐依赖编排器显式传入（`--case-id`、`case_id.txt` 或环境变量）。输入目录只有
  `/input/case.json` 且其内嵌 id 与外部清单不同（如探针逐字节复用主案例输入）时，包内无法
  推断外部 id，不会按目录名或内容猜测。
- `wrap_text_hard` 依赖 `textmetrics` 的表内字宽（见 §11）；真实字体比表宽时的裕量由
  `text_width_safety` 与 `label_fit` 检查兜底。
- 预览配准容差为 max(8 px, 画布短边 1%)，只证明 PNG 与 SVG 同一画布且墨迹范围一致，不证明
  逐像素一致；真实模型自带的 PNG 预览若与 SVG 几何差异过大，会在 `svg_png_content_registration`
  判 fail。
## 17. v0.9.0（历史）外部验收边界

- 包根 `gain_report.json` 是随包冻结报告，口径为 non-agent 脚本基线（skill 臂=冻结样式渲染脚本，
  naive 臂=脚本化整图重画模拟）；没有真实 Agent 臂，不声称真实 Agent 增益，也不含平台分。
- `SUBMISSION.md`、`USAGE.md`、`README.md`、`LIMITS.md` 的当前证据不再引用包外历史输出路径；
  `defect_log.md` 是历史记录，其中出现的包外输出路径均为历史外部运行、未随包、不充当包内验收依据。
- 外部 `case_id` 仍只能由编排器传入（`--case-id` / `case_id.txt` / 环境变量）；不传时
  `contract_guard.py --case-id <清单 id>` 会如实报 `CASE_ID_MISMATCH`，包内不猜外部 id。
  `c601_no_tool`、`c601_mismatch_retry`、`c6011-p4-frozen-add` 三个夹具的 0 issue 结果依赖外部传参。
- `png_audit.py` 的路径回退只识别 `/app/output/...` 形式的平台路径与相对路径；其它绝对路径若本机
  不存在则报 `preview_missing`。它仍不做 OCR 或逐像素视觉比对。
- 真实图像模型/托管生图工具仍不可用：`image_model_executed=false`、`model_tool_invoked=false`、
  `backend=vector_fallback`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null`；
  受控 stub 结果（`model_gate_failures`）只验证控制流与门禁，不冒充模型质量通过。

## 18. v0.9.1 外部验收边界

- 包根 `gain_report.json` 顶层绑定 `package_version="v0.9.1"`、`skill_sha256`、
  `package_content_sha256` 与 `package_content_manifest`；内容清单哈希覆盖除 `gain_report.json` 自身外的
  49 个包内常规文件（按相对路径排序的 SHA-256 清单再取 SHA-256）。包内不能自引用 zip SHA-256，
  zip/报告/生成脚本/SKILL 哈希由包外 `SHA256SUMS.txt` 互证。
- 真实 Agent 臂仍未执行：`real_agent_validation_status="UNVERIFIED"`、`real_agent_arms_executed=false`、
  `real_agent_usage_gain=null`、`usage_gain=0`（未验证哨兵值）；`aggregate.gain` 是 non-agent 脚本基线
  差值，不是真实 Agent 增益或模型质量证明。
- 真实图像模型仍不可用：主案例保持 `vector_fallback`、`image_model_executed=false`、
  `model_tool_invoked=false`、`style_validation_status=INCONCLUSIVE`、`local_strict_score=null`；
  `c601_mismatch_retry` 的 `model_tool_invoked=true` 只来自受控 stub，`image_model_executed=false`，
  不是真实模型执行。
- 全部 17 个共享案例的逐案结构化复跑汇总、三夹具 `CASE_ID_MISMATCH=0` 与 `png_audit.py` 重定位/
  结构化失败证据保存在包外返修证据目录；包内不新增文件（仍 50 文件）。
