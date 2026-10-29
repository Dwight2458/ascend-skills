# Phase 4 Performance Collection

Use this reference only in op-compile-debug Step 3.5 after precision tests pass and before generating `test_report.md`.

## 采集目标

`op-test-gen` 生成的测试工程只保证产出 `comparison_report.json` 和可执行测试入口；性能数据由 `op-compile-debug` 负责采集。精度测试通过后，必须用 `msprof op` 对代表性 case 采集性能，并生成 `<OpName>_AclNNInvocation/output/perf_report.json`。

本 Step 生成的 `perf_report.json` 是 Phase 5 `op-perf` 的性能基线输入，不是性能优化完成证明。`op-compile-debug` 完成后必须由上层 `op-dev` 继续进入 `op-perf`。

## 采集要求

- 性能指标只允许来自 `msprof op` 的 `OpBasicInfo.csv` 中 `Task Duration(us)`，不得使用 host 侧计时。
- 必须读取 `scripts/test_config.json.performance_cases` 作为采集清单；代表 case 数必须不少于 `min(5, cases 总数)`。总 case 少于 5 时必须覆盖全部 case；总 case 大于等于 5 时少于 5 个代表 case 需先回到 `op-test-gen` 补齐，不得自行降级成只跑 1 个 case。
- 每个 `performance_cases` 条目必须对应 `cases` 中真实存在的 case id；不存在则视为测试工程生成错误。
- `cases[].id` 转成字符串后必须唯一，`performance_cases[].case_id` 不得重复；重复会导致 msprof 汇总口径不可信，必须回到 `op-test-gen` 修配置。
- 性能采集必须至少覆盖 5 个代表 case，除非总 case 少于 5。覆盖类别必须包括：`tiny/small`、`medium`、`large`、`xlarge_or_largest`、`non_aligned_or_tail`；同时覆盖主要数据类型计算路径。
- `shape_class` 必须能归一到上述 5 类之一；`tiny/small` 可写 `tiny/small|tiny|small`，`xlarge_or_largest` 可写 `xlarge|xl|largest|max|maximum`，`non_aligned_or_tail` 可写 `non_aligned|nonaligned|unaligned|tail`。
- 如果某个类别或 dtype 对当前算子不适用，必须在 `perf_report.json.summary.not_applicable` 和 `test_report.md` 性能段写明中文原因。
- 对每个代表 case 单独创建 profiling 子目录：`<OpName>_AclNNInvocation/output/profiling/final/case_<id>/`，最终保留所有代表 case 的 msprof 原始数据。
- 若 `msprof op` 不可用、`OpBasicInfo.csv` 缺失、或无法提取 `Task Duration(us)`，按 Step 5.3 运行失败处理。
- `--launch-count/--warm-up` 必须匹配测试入口真实行为：若 AclNNInvocation 可执行文件每个进程只 launch 1 次 kernel（通用模板默认如此），使用 `--launch-count=1 --warm-up=0 --kill=on`；只有测试入口自身会循环 launch 多次 kernel 时，才使用 `--launch-count=100 --warm-up=5`。

详细 `msprof op` 参数、CSV 位置和解析口径见 `../../op-perf/references/msprof_guide.md`。

## 执行框架

```bash
OP_DIR="$WORKDIR/op_<op_snake>"
PYTHON="$(cat "$OP_DIR/.python_numpy.path")"

cd "$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation"
rm -rf output/profiling
mkdir -p output/profiling/final

# 代表性 case 参数从 scripts/test_config.json.performance_cases 读取。
# 对每个代表 case 先用 run_tests.py 生成输入文件并打印与精度测试一致的 C++ 命令。
APP_CMD="$("$PYTHON" scripts/run_tests.py \
  --prepare-case <id> \
  --print-command \
  --executable "./output/<test_executable>" \
  --output-dir "./output")"

# 默认 AclNNInvocation 单进程单 kernel launch:
msprof op --application="$APP_CMD" \
          --output="./output/profiling/final/case_<id>" \
          --aic-metrics=BasicInfo \
          --launch-count=1 --warm-up=0 --kill=on

# 仅当 <test_executable> 内部循环 launch 多次 kernel 时:
msprof op --application="$APP_CMD" \
          --output="./output/profiling/final/case_<id>" \
          --aic-metrics=BasicInfo \
          --launch-count=100 --warm-up=5

# 从 output/profiling/final/case_<id>/**/OpBasicInfo.csv 提取 Task Duration(us) / Block Dim / Op Type，
# 写入 output/perf_report.json。优先使用本 skill 的确定性汇总脚本：
OP_COMPILE_DEBUG_SKILL_DIR="<op-compile-debug-skill-dir>"
"$PYTHON" "$OP_COMPILE_DEBUG_SKILL_DIR/scripts/build_perf_report.py" \
  --test-config scripts/test_config.json \
  --profiling-root output/profiling/final \
  --output output/perf_report.json
```

## `perf_report.json` 最小结构

```json
{
  "source": "msprof op",
  "metric": "Task Duration(us)",
  "cases": [
    {
      "case_id": 0,
      "label": "large_fp16_aligned",
      "shape": [1024, 1024],
      "dtype": "float16",
      "shape_class": "large",
      "reason": "大 shape 对齐场景，验证主路径吞吐",
      "task_duration_us": 12.3,
      "block_dim": 20,
      "op_type": "aiv",
      "profiling_dir": "output/profiling/final/case_0"
    }
  ],
  "summary": {
    "case_count": 5,
    "selected_case_ids": [0, 1, 2, 3, 4],
    "coverage": {
      "shape_class": ["tiny/small", "medium", "large", "xlarge_or_largest", "non_aligned_or_tail"],
      "dtype_compute_path": ["float32", "float16_fp32_mid", "bfloat16_fp32_mid"]
    },
    "not_applicable": [],
    "avg_task_duration_us": 12.3,
    "min_task_duration_us": 12.3,
    "max_task_duration_us": 12.3
  },
  "profiling_dir": "output/profiling/final"
}
```

Only keep the final profiling directory:

```text
$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation/output/profiling/final/
```

## 失败出口

若 `perf_report.json` 缺失、代表 case 数不足、覆盖类别不足且无 N/A 原因，或任一 case 缺少 `task_duration_us`，本轮不得生成带性能数据的测试报告，立即进入 Step 5.3 运行失败修复循环。

若 `"$PYTHON" scripts/run_tests.py --prepare-case <id> --print-command ...` 返回非 0，说明 `test_config.json`、输入文件生成或 case CLI 构造有错，必须回到 `op-test-gen` 修测试工程；不得手写一套替代 CLI 绕过。
