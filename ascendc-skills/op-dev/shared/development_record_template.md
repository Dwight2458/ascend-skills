# <OpName> 算子开发记录表

> 本表格记录算子从首次生成到迭代调优的全过程。若官网有对应API，则记录性能基线对比。

## 基本信息

| 字段 | 值 |
|------|-----|
| 算子名称 | {{OpName}} |
| 算子类型 | {{op_type}} (Vector/Cube/MIX) |
| 目标芯片 | {{target_soc_shorts}} |
| 开发环境 | {{soc_version}}, CANN {{cann_version}} |
| 开发日期 | {{dev_date}} |
| 官网对应 | {{has_official_op}} (有/无) |

---

## 首次生成

| 字段 | 值 | 说明 |
|------|-----|------|
| 典型shape | {{typical_shape}} | 性能测试代表shape |
| 修复轮次 | {{fix_rounds}} | 编译+运行+精度修复总轮次 |
| 是否成功 | {{is_success}} | PASS/FAIL |
| 开始时间 | {{start_time}} | Phase 0 开始 |
| 结束时间 | {{end_time}} | Phase 4 结束 |
| 生成时间 | {{gen_duration}} | 结束时间 - 开始时间 (分钟) |
| 生成性能 | {{gen_perf}} | Task Duration (us) |
| 功能 | {{gen_func}} | PASS/FAIL |
| 精度 | {{gen_precision}} | MARE/MERE vs 阈值 |

---

## 迭代调优

| 字段 | 值 | 说明 |
|------|-----|------|
| 调优开始 | {{perf_start_time}} | Phase 5 开始 |
| 调优结束 | {{perf_end_time}} | Phase 5 结束 |
| 调优时间 | {{perf_duration}} | 结束时间 - 开始时间 (分钟) |
| 调优后性能 | {{perf_after_perf}} | 优化后 Task Duration (us) |
| 功能 | {{perf_func}} | PASS/FAIL |
| 精度 | {{perf_precision}} | MARE/MERE vs 阈值 |
| 保留优化数 | {{kept_opt_count}} | 最终保留的优化条数 |
| 回退优化数 | {{reverted_opt_count}} | 因精度退化回退的条数 |

---

## 加速比对比

{{#if has_official_op}}
| 指标 | 官网高级API | 首次生成 | 调优后 | 调优加速比(G/M) | 加速比(M/P) |
|------|------------|---------|-------|----------------|-------------|
| Task Duration (us) | {{official_perf}} | {{gen_perf}} | {{perf_after_perf}} | {{accel_g_m}} | {{accel_m_p}} |

> **计算公式**：
> - 调优加速比(G/M) = 首次生成性能 / 调优后性能
> - 加速比(M/P) = 官网性能 / 调优后性能（>1表示超越官网）
{{else}}
> **无官网基线对比**：该算子无对应的官网单一API，无法进行基线对比。
>
> 常见无官网对应的情况：
> - 融合算子（如RmsNorm = LayerNorm + Mul，无单一API）
> - 自定义算子（如CustomSoftmaxWithMask）
> - 新增算子（官网尚未支持的算子类型）

| 指标 | 首次生成 | 调优后 | 调优加速比(G/M) |
|------|---------|-------|----------------|
| Task Duration (us) | {{gen_perf}} | {{perf_after_perf}} | {{accel_g_m}} |
{{endif}}

---

## 官网基线测试记录

{{#if has_official_op}}
| 字段 | 值 |
|------|-----|
| 官网算子名称 | {{official_op_name}} |
| 官网Op Name | {{official_op_kernel_name}} |
| 测试shape | {{official_test_shape}} |
| 测试dtype | {{official_test_dtype}} |
| 测试时间 | {{official_test_time}} |
| 官网Task Duration (us) | {{official_perf}} |
| 官网Block Dim | {{official_block_dim}} |
| 自定义Task Duration (us) | {{custom_perf}} |
| 自定义Block Dim | {{custom_block_dim}} |
| 加速比(M/P) | {{accel_ratio}} |
| Block Dim一致性 | {{block_dim_match}} (一致/不一致) |
| 测试方法 | aclnn原生API + msprof op |
| Profiling数据 | `{{official_profiling_dir}}` |

{{#if official_is_high_performance}}
> **官网使用高性能模板**：Op Name包含 `_high_performance_*` 后缀，表示官网使用预优化的高性能模板，tiling和内存访问模式更优。
{{endif}}

{{#if not block_dim_match}}
> **核心数不一致警告**：官网Block Dim ({{official_block_dim}}) ≠ 自定义Block Dim ({{custom_block_dim}})，加速比仅供参考。
{{endif}}
{{else}}
| 字段 | 值 |
|------|-----|
| 官网算子名称 | 无对应 |
| Phase 6状态 | SKIPPED |
| 测试shape | N/A |
| 测试时间 | N/A |
| Task Duration (us) | N/A |
| Block Dim | N/A |
| 备注 | 该算子为融合算子/自定义算子，无官网单一API对应 |
{{endif}}

---

## 修复历史摘要

| 轮次 | 阶段 | 错误类型 | 根因 | 修复措施 |
|------|------|---------|------|---------|
{{fix_history_rows}}

---

## 优化历史摘要

| opt-N | 检查项 | 结果 | 指标变化 |
|-------|-------|------|---------|
{{opt_history_rows}}

---

## 备注

{{remarks}}
