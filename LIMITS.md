# LIMITS

诚实列出本包在当前环境里做不到或没验证的事。能定位到具体检查项的，都在 `result.json.limits` 里以同名字段暴露，不靠"已在 LIMITS 说明"抵扣检查失败。

## 1. 图像模型路径只做了管线验证，没有验证模型质量

`lib/model_adapter.py` 只在运行时 `resources.yaml` 声明了可执行生图工具时才会调用；`lib/capabilities.py` 负责探测 `/app/environment/resources.yaml`、`/input/.../resources.yaml` 与包内 `environment/resources.yaml` 三处。本机没有生图工具，模型分支用 `selftest/fixture_generator.py` 顶替，验证的是四件事：命令是否真的被调用、返回码是否被读、产物是否过同一套检查、门禁失败是否回落且写 `fallback_reason`。

没有验证的是：真实生图模型能否产出满足 `data-*` 结构约定的 SVG/位图。fixture 产出的"平图"被 19 项检查拦下并回落，说明门禁会拒绝不合格产物；这不等于真实模型一定能过。`runtime_out/model_echo` 的 `backend=model` 只证明管线可达，不证明画面质量。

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

`gain_report.json` 的 naive 臂是受控模拟：同一个渲染器，喂入"整图重画"式的输入（样式按图轮换、箭头退化为顺序链、长标签截断）。它衡量冻结流程相对于无约束流程的差距，不是对某个模型能力的评测。报告里 `simulation_note` 已写明，不得引用为外部模型分数。

## 8. 不处理的结构变更

案例若要求增删节点、改箭头语义、改面板顺序，本包不会自行修改结构，而是按 case.json 原样渲染。强行让渲染器"适配"新结构会导致 invariants 与图稿不一致，属于本包明确拒绝的行为。增量替换单图走 `--freeze` / `--frozen`：新图必须复用冻结的 `style.json` 与 `asset_map.json`，偏离即 `SpecError`。

## 9. 成绩口径

包内所有数字来自本机实跑（3 案例 × 3 轮 selftest、2/3/4 图与无共享对象案例、4 类变异反例、
冻结点复用、字体度量 14 组）。不含也未声称玻尔平台的评分结果。公开清单显示 G01 四例全部是矢量 SVG，
但模型路径仍未在真实案例上执行，自评 87.5、保守 83，详见 `defect_log.md`。