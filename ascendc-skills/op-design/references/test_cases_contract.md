# Test Cases Contract

Use this reference in op-design Step 5 when generating `$OP_DIR/test-cases.md`.

## Required Markdown Shape

```markdown
# <OpName> 算子测试策略

## SUPPORTED_DTYPES
- <dtype1>, <dtype2>, ...

## TEST_SHAPES（常规）
- Tiny:   [16]
- Small:  [1024]
- Medium: [32, 1024]
- Large:  [128, 256, 512]
- XLarge: [1, 8192, 4096]

## GENERAL_SHAPES（泛化能力）
- 非 2 的幂: [17], [1023]
- 非对齐:   [1, 31], [1, 63]
- 广播:     ...（按算子定义）

## BOUNDARY_VALUES（数值边界）
- 最大值 / 最小值 / 零值 / NaN / Inf（按算子语义筛选）

## TILING_KEY 分支覆盖
- Key=0: <场景描述>
- Key=1: <场景描述>

## VECTOR_TILING_BRANCH_COVERAGE（Vector 算子必填）
- tiling_family: <elewise|broadcast|reduction|conversion|not_applicable>
- tiling_pattern: <具体分支>
- 逐元素: 对齐 / 非对齐 / 尾块 / 数据类型计算路径覆盖情况
- 广播: OneDim / 多维广播 / 非尾轴 stride=0 / 非对齐尾块覆盖情况
- 归约: AR / ARA / FullLoad / Split / 全轴归约 / WithIndex 覆盖情况
- 数据重排: C<=16 / N 尾块 / repeats 接近 255 覆盖情况
- 不适用分支: <N/A 原因>

## 算子标杆（参考实现）
- CPU golden: `<torch.xxx(x, y)>` 或手写参考
- 精度阈值（CANN 社区标准，MERE/MARE <= threshold）：
  - FLOAT32: 2^-13 ≈ 1.22e-4
  - FLOAT16: 2^-10 ≈ 9.77e-4
  - BFLOAT16: 2^-7 ≈ 7.81e-3
  - HiFLOAT32: 2^-11 ≈ 4.88e-4
  - FLOAT8 E4M3: 2^-3 ≈ 0.125
  - INT 类: 精确匹配

## 用例规模
- 精度测试用例数：>= 30（由 op-test-gen 展开）
- 性能代表 case：>= 5（供 Phase 4 `msprof op` 采集）

## PERFORMANCE_CASES（性能代表用例，Phase 4 msprof 必填）
- 至少 5 个性能代表 case，必须覆盖：tiny/small、medium、large、xlarge_or_largest、non_aligned_or_tail
- 必须覆盖每条数据类型计算路径（如 float32 直接计算、float16/bfloat16 FP32 中间计算）
- 每个条目写明：case id 或 shape/dtype、shape_class、选择原因
- 本段由 op-test-gen 在 Phase 3 读取并映射到 `test_config.json.performance_cases`
```

## Coverage Rules

Derive the test matrix from `../../op-dev/shared/test_matrix_example.md` and the operator's dtype/shape/formula.

Required coverage:

- 5+ shape classes: Tiny -> XLarge, non-aligned, non-power-of-two
- every TilingKey branch has at least 1 case
- Vector operators cover family branch requirements from `../../op-dev/shared/tiling_family_patterns.md`
- every supported dtype is included
- FP16/BF16 include numerical boundary values for hard constraint #S11
- repeatTime boundary near 255 for hard constraint #S8
- Compare / ArgMax / ArgMin includes 256B non-aligned cases for hard constraint #S9
- `PERFORMANCE_CASES` includes >= 5 cases, `shape_class`, and reason, so op-test-gen can generate `test_config.json.performance_cases`
