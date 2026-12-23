# SUBMISSION — figure-series-style v0.9.4

版本：v0.9.4。本版在只读 v0.9.3 冻结包上复制修改，保持 50 个文件、无新增文件、无删除文件；旧冻结包只读未改动。

## 本版修复摘要

- `png_audit.py` 以 `--out` 为唯一审计根：相对路径按当前输出目录归一，当前目录内绝对路径直接使用，旧绝对路径只提取 `figures/...` 或 `assets/...` 尾部映射到当前 `--out`，绝不回退读取旧目录；映射后缺失即失败。逐个重算 PNG 的 SHA-256，同时核对 result 的 `png_sha256` 与 manifest 声明的 `png_sha256`，二者冲突也判 fail；审计输出新增 `audited_files` 与 `resolved_paths`，失败项写明 `expected_sha256`、`actual_sha256`、`resolved_path` 与 `result_png_sha256 mismatch` / `manifest_png_sha256 mismatch` 等原因。
- 模型素材与运行时执行字段拆分：通过 `--model-assets` 接收并嵌入素材时写 `backend=model`、`model_assets_embedded=true`、`image_model_executed=false`、`model_tool_invoked=false`、`model_execution_status=not_executed_assets_supplied`、`validation_scope=agent_tool_model_assets`，明确表示“素材经校验并嵌入”而不是运行器实际执行图像工具。仅运行器实际调用运行时图像工具且产出有效结果时才写 `image_model_executed=true`。矢量回退与素材被拒绝（hash 不符、缺失、未知槽位、非法 PNG、结构/样式门禁失败）保持 `backend=vector_fallback`、`fallback_reason`、`image_model_executed=false`、`model_assets_embedded=false`、`model_execution_status=not_executed_vector_fallback`，退出码 0 且 `status=ok`，SVG 无 `<image>` 标签。
- `manifest.json`、`model_calls.json`、`result.json` 同步 `model_assets_embedded`、`model_execution_status`、`model_tool_invoked` 等字段；`SKILL.md`、`README.md`、`USAGE.md`、`LIMITS.md`、`defect_log.md`、`CHANGELOG.md` 同步口径。
- `selftest/run_selftest.py` 扩充 `model_asset_embedding` 探针：验证合成素材嵌入后 `image_model_executed=false` 与 `model_assets_embedded=true`，新增未知槽位与非法 PNG 回退，新增复制输出目录后的干净审计、篡改审计（即使 manifest/result 仍写旧绝对路径也返回 rc=1/fail 且实际审计复制目录内文件）、删除 PNG 失败、改路径审计、相对路径审计与 manifest/result 期望冲突审计；`hidden_risk_probes` 保持 12 项。
- `gain_report.json` 更新为 v0.9.4 绑定：`package_version`、`skill_sha256`、`package_content_sha256` 与 `package_content_manifest`；`baseline_compare.py` 生成，文档相对命令逐字节可复现。

## 自测与对账口径

3 个 mock 案例 × 3 轮 = 9 次运行，另含负例、失败用例、示例套件与 12 项 hidden_risk_probes；`deterministic=true`。完整自测报告写包外，可用 `python selftest/run_selftest.py --report /tmp/series_selftest.json` 重跑。

对账口径：50 文件 / 616,503 字节（以最终冻结包为准；`selftest` 的 reconciliation 会核对文件数与总字节）。

## 关键验收命令

```bash
python selftest/run_selftest.py --report /tmp/series_selftest.json
python selftest/run_mutation_tests.py --report /tmp/series_mutation.json
python selftest/run_font_metrics.py --report /tmp/series_font_metrics.json
python compliance_check.py --package . --report /tmp/series_compliance.json
python png_audit.py --out /tmp/series_out
python baseline_compare.py --case examples/example_series_3fig.json --workdir /tmp/gain_work \
  --frozen /tmp/gain_frozen --report gain_report.json
```

## 版本与冻结

- 当前版本：v0.9.4
- 上一版本：v0.9.3（只读保留）
- 包内 `gain_report.json` 不回写 zip 自身 SHA-256；zip、`gain_report.json` 与 `baseline_compare.py` 的 SHA-256 见交付目录 `SHA256SUMS.txt`。
- 状态字段口径：`image_model_executed=true` 仅用于运行器实际调用运行时图像工具并产出有效结果；`--model-assets` 素材嵌入为 `model_assets_embedded=true`、`image_model_executed=false`、`model_execution_status=not_executed_assets_supplied`、`validation_scope=agent_tool_model_assets`；无图像工具的矢量路径为 `image_model_executed=false`、`model_backend_status=not_available`、`style_validation_status=pass|fail`。
