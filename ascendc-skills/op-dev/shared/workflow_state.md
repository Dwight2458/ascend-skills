# Workflow State

Use this reference in `op-dev` when deciding what context to keep after each phase, or when explaining the generated workspace layout.

## Context 归档规则

每个 Phase 执行完毕后：

1. 子 skill 或本阶段的完整详细输出（错误日志、检查项、API 查询结果）写入文件。
2. 对话上下文只保留 1 行状态摘要 + 产物路径。
3. 下一 Phase 开始前，丢弃上一 Phase 详细内容，只保留摘要。

示例：

```text
Phase 0: ok · platform.md / environment.json (SOC=Ascend910B2, CANN=8.5.0)
Phase 1: ok · design_plan.md + test-cases.md (Vector, UB=96KB, 32 case)
Phase 2: ok · op_host/*.cpp + op_kernel/*.cpp (硬约束 PASS)
Phase 3: ok · Add_AclNNInvocation/ (32 case)
Phase 4: ok · 精度 32/32 PASS, 平均 12.3 us, 修复 0 轮
Phase 5: ok · duration -3.2 us / 2 条优化保留 / 1 条回退
Phase 6: ok · official_baseline_report.md（或 skipped · 官网无对应算子）
Phase 7: ok · user_guide.md
```

## 产物目录结构

```text
$WORKDIR/
├── platform.md                    容器级
├── environment.json               容器级
├── op_add/                        per-op 工作区
│   ├── operator_definition.md
│   ├── design_plan.md
│   ├── test-cases.md
│   ├── Add.json
│   ├── Add/                       msopgen 工程
│   │   ├── op_host/*.cpp
│   │   └── op_kernel/*.cpp
│   ├── Add_AclNNInvocation/       测试工程
│   │   └── output/
│   │       ├── comparison_report.json
│   │       ├── perf_report.json
│   │       └── profiling/final/
│   ├── codegen_review.md
│   ├── test_report.md
│   ├── optimization_report.md     Phase 5 产出
│   ├── development_record.md      开发记录表
│   ├── dev_report.md
│   ├── user_guide.md              Phase 7 最终用户指导手册
│   ├── Add_OfficialBaseline/      Phase 6 官网基线测试工程（仅当官网有对应算子时存在）
│   ├── output/
│   │   ├── official_perf.json             Phase 6 官方基线机器可读结果（仅当官网有对应算子时存在）
│   │   ├── official_baseline_report.md  Phase 6 官方基线报告（仅当官网有对应算子时存在）
│   │   └── profiling_official/          Phase 6 官方算子 msprof 原始数据（仅当官网有对应算子时存在）
│   ├── .phase4_start_time
│   └── .phase5_start_time
└── op_rms_norm/                   其他 op 的独立工作区
```
