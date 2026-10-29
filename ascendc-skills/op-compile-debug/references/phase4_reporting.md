# Phase 4 Reporting

Use this reference only in op-compile-debug Step 6.

## 生成 dev_report.md

贯穿全程追加。Phase 4 结束前补全：

- 设计决策摘要（从 design_plan.md 引用）
- 代码生成静态检查 / 沉默故障扫描 / reviewer 自检结果（从 codegen_review.md 引用）
- 构建测试结果（从 test_report.md 引用）
- 修复历史（Step 5 的逐轮记录）
- Phase 4 状态（通过 / 失败 + 原因；失败不得作为最终交付）

推荐固定记录模板（每轮 1 条）：

```text
轮次: N
错误码: 161001/361001/561xxx/NA
现象: （例如 hang / 输出全零 / BinaryGetFunctionByEntry failed）
改动点: 文件:行 + 变更摘要（只写本轮唯一改动）
结果: 通过/未通过 + 关键指标（是否仍复现）
下一步: 下一轮单变量假设
```

## 生成 development_record.md（首次生成部分）

读 `../../op-dev/shared/development_record_template.md`，填充首次生成部分字段：

| 字段 | 来源 |
|------|------|
| 典型shape | 从 `test-cases.md` TEST_SHAPES 取第一个 Large/XLarge shape |
| 修复轮次 | 从 `dev_report.md` 统计修复记录条数 |
| 是否成功 | DoD 全过 → PASS，否则 FAIL |
| 开始时间 | 读 `$OP_DIR/.phase4_start_time`（Step 1 记录） |
| 结束时间 | `date '+%Y-%m-%d %H:%M:%S'` |
| 生成时间 | 结束时间 - 开始时间（分钟，保留1位小数） |
| 生成性能 | 从 `perf_report.json` 取典型shape case 的 `task_duration_us` |
| 功能 | DoD 编译产物落地 → PASS |
| 精度 | 从 `comparison_report.json` 取 MARE/MERE vs 阈值判定 |
| 官网对应 | 按 `../../op-dev/shared/finalization.md` 的常见官网对应表预判；最终状态由 Phase 6 写入 |

判断官网对应方法：

```bash
OP_NAME="<算子名>"

# 只做首次生成记录的预判；是否能跑官方基线、模板是否存在、是否 SKIPPED
# 统一由 op-dev/shared/finalization.md 的 Phase 6 最终判定。
case "$OP_NAME" in
    "Add"|"Mul"|"Sub"|"Div"|"Softmax"|"Relu"|"Gelu"|"ReduceSum"|"ReduceMax")
        echo "有"
        ;;
    "RmsNorm"|"LayerNormWithAdd"|"CustomSoftmax"*)
        echo "无"
        ;;
    *)
        echo "待确认"
        ;;
esac
```

写入规则：
- "有" → 填充官网对应字段为"有"，待 Phase 6 判定模板是否存在并填充官网性能
- "无" → 填充官网对应字段为"无"，官网基线测试记录部分填"无对应"
- "待确认" → 填充官网对应字段为"待确认"，Phase 6 再按设计文档 / 算子语义最终判定

记录修复轮次方法：

```bash
grep -c "^轮次:" "$OP_DIR/dev_report.md" || echo 0
```

计算生成时间方法：

```bash
START=$(cat "$OP_DIR/.phase4_start_time")
END=$(date '+%Y-%m-%d %H:%M:%S')
python3 -c "from datetime import datetime; s=datetime.strptime('$START','%Y-%m-%d %H:%M:%S'); e=datetime.strptime('$END','%Y-%m-%d %H:%M:%S'); print(round((e-s).total_seconds()/60,1))"
```

写入 `$OP_DIR/development_record.md`，首次生成部分填充完毕，迭代调优部分保留占位符待 Phase 5 填充。
