# 官网高级API算子基线测试模板

> 本文件记录官网算子的性能基线，用于与自定义算子对比计算加速比。

## 基本信息

| 字段 | 值 |
|------|-----|
| 官网算子名称 | {{official_op_name}} |
| API 类型 | high-level / low-level |
| 来源 | CANN内置 / AscendC官方样例 |
| 测试日期 | {{test_date}} |
| 测试环境 | {{soc_version}}, CANN {{cann_version}} |

---

## 测试配置

| 字段 | 值 |
|------|-----|
| 测试shape | {{test_shape}} |
| 数据类型 | {{dtype}} |
| 测试次数 | {{test_iterations}} |
| 测试方法 | {{test_method}} |

---

## 性能结果

| 指标 | 值 | 说明 |
|------|-----|------|
| Task Duration (us) | {{task_duration}} | msprof op采集的纯算子耗时 |
| Block Dim | {{block_dim}} | 使用的核数 |
| Op Kernel Name | {{official_op_kernel_name}} | profiling 中记录的内核名 |

---

## 与自定义算子对比

| 算子 | Task Duration (us) | 加速比 |
|------|-------------------|--------|
| 官网{{official_op_name}} | {{task_duration}} | - |
| 自定义{{custom_op_name}} | {{custom_perf}} | {{accel_ratio}} |

> 加速比 = 官网性能 / 自定义性能（>1表示自定义算子更快）

---

## 测试方法说明

### 方法1：aclnn API测试（推荐）

1. 找到官网算子的aclnn调用方式（查阅CANN文档）
2. 创建测试工程调用官网算子
3. 使用msprof op采集性能

```bash
msprof op --application="./aclnn_official_test <args>" \
          --output="./output/profiling_official" \
          --aic-metrics=BasicInfo \
          --launch-count=1 --warm-up=0 --kill=on
```

### 方法2：torch_npu测试

1. 使用torch_npu调用官网算子
2. 使用torch_npu.profiler采集性能

```python
import torch_npu
with torch_npu.profiler.profile() as prof:
    result = torch_npu.xxx(input)
# 从prof提取算子耗时
```

---

## 备注

{{remarks}}

机器可读结果写入 `output/official_perf.json`，至少包含 `official_op_name`、`official_op_kernel_name`、`source=msprof op`、`metric=Task Duration(us)`、`task_duration_us`、`block_dim`、`test_shape`、`test_dtype`、`profiling_dir` 和 `op_basic_info_csv`。
