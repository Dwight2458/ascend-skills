# Stream 同步反模式大全（路径 B/C 必读）

> NPU 的 taskqueue 是设备端任务队列。"清 queue"指等待队列中已有任务完成后再执行当前任务；"入 queue"指将当前任务放入队列中按顺序执行。自定义算子的内核启动方式不当会导致**乱序**或**死锁**。
>
> **本文档主要服务路径 C（kernel_launch）**——路径 C 必须手动管理 stream,8 个方式必读。
>
> **路径 B 用户**只需关注**方式 7（zeros_like 反模式）**——`EXEC_NPU_CMD` 内部已封装了正确的同步策略（等价于方式 3:`stream(false)` + OpCommand lambda 入 queue),用户不需要手写 stream 代码,**但输出 tensor 分配引入 `zeros_like` 会破坏这个封装**,导致乱序。

## 目录

- 架构区分
- 方式 1: 直接传入 NPUStream 对象
- 方式 2: `stream(true)` 清 queue
- 方式 3: `stream(false)` + OpCommand 入 queue
- 方式 4-5: 乱序 / 死锁反模式
- 方式 6-8: 其它正确组合与反模式
- 速查表

---

## 架构区分

| 架构 | Host 文件 | Kernel 调用方式 | 用户视角 |
|------|----------|----------------|---------|
| **路径 B** (EXEC_NPU_CMD) | `_torch_adpt.h` | `EXEC_NPU_CMD(aclnnXxx, ...)` | 不用手写 stream,但避免方式 7 |
| **单文件 .asc** (路径 C 子类) | `.asc` 内含 host 代码 | `<<<>>>` 内核启动符 | 方式 1（传 NPUStream）或方式 3（OpCommand） |
| **多文件 CMake** (路径 C 主流) | `xxx_torch.cpp`（C++ 编译） | 函数调用（无 `<<<>>>`） | **只能用方式 2**（`stream(true)`） |

---

## 方式 1（推荐）：直接传入 NPUStream 对象

**适用**：单文件 `.asc` 架构，使用 `<<<>>>` 启动符。

```cpp
at::Tensor ascendc_add(const at::Tensor &x, const at::Tensor &y) {
    auto npu_stream = c10_npu::getCurrentNPUStream();
    at::Tensor z = at::empty_like(x);
    uint32_t blockDim = 8;
    uint32_t totalLength = x.numel();
    auto xGm = (uint8_t *)(x.mutable_data_ptr());
    auto yGm = (uint8_t *)(y.mutable_data_ptr());
    auto zGm = (uint8_t *)(z.mutable_data_ptr());
    add_custom<<<blockDim, nullptr, npu_stream>>>(xGm, yGm, zGm, totalLength);
    return z;
}
```

**原理**：`<<<>>>` 接收 NPUStream 对象时，内部在内核启动前自动清 queue。

---

## 方式 2（正确）★：`stream(true)` 清 queue

**适用**：单文件 `.asc` 和多文件 CMake 架构。**多文件 CMake 架构（路径 C）的唯一推荐方式**。

```cpp
at::Tensor ascendc_add2(const at::Tensor &x, const at::Tensor &y) {
    auto acl_stream = c10_npu::getCurrentNPUStream().stream(true);
    at::Tensor z = at::empty_like(x);
    uint32_t blockDim = 8;
    uint32_t totalLength = x.numel();
    // 单文件 .asc 写法 (有 <<<>>>)
    add_custom<<<blockDim, nullptr, acl_stream>>>(
        x.mutable_data_ptr(), y.mutable_data_ptr(), z.mutable_data_ptr(), totalLength);
    return z;
}
```

**多文件 CMake 架构等价写法**（`xxx_torch.cpp` 中无法使用 `<<<>>>`）：

```cpp
auto aclStream = c10_npu::getCurrentNPUStream().stream(true);
xxx_kernel(blockNum, nullptr, aclStream,                            // ← 函数调用
    reinterpret_cast<uint8_t*>(x1.mutable_data_ptr()),
    reinterpret_cast<uint8_t*>(x2.mutable_data_ptr()),
    reinterpret_cast<uint8_t*>(y.mutable_data_ptr()),
    reinterpret_cast<uint8_t*>(tilingTensor.mutable_data_ptr()));
```

**原理**：`stream(true)` 在返回 aclrtStream 前会清 queue（等待之前任务完成），与方式 1 等价。

---

## 方式 3（推荐）：`stream(false)` + OpCommand 入 queue

**适用**：单文件 `.asc` 架构，使用 `<<<>>>` 启动符 + OpCommand 管理。

```cpp
#include "torch_npu/csrc/framework/OpCommand.h"

at::Tensor ascendc_add3(const at::Tensor &x, const at::Tensor &y) {
    auto acl_stream = c10_npu::getCurrentNPUStream().stream(false);
    at::Tensor z = at::empty_like(x);
    uint32_t blockDim = 8;
    uint32_t totalLength = x.numel();

    auto acl_call = [=]() -> int {
        add_custom<<<blockDim, nullptr, acl_stream>>>(
            x.mutable_data_ptr(), y.mutable_data_ptr(),
            z.mutable_data_ptr(), totalLength);
        return 0;
    };
    at_npu::native::OpCommand::RunOpApiV2("ascendc_add", acl_call);
    return z;
}
```

**原理**：`stream(false)` 返回 aclrtStream 但不清 queue，由 OpCommand 负责入 queue/出 queue，保证执行顺序。

---

## 方式 4（反模式 ❌）：`stream(false)` 直接启动 — 乱序

**严重程度**：高。**结果随机错误，难以复现和定位。**

```cpp
// ❌ stream(false) 直接启动，不清 queue 也不入 queue
auto acl_stream = c10_npu::getCurrentNPUStream().stream(false);
add_custom<<<blockDim, nullptr, acl_stream>>>(...);
```

**问题**：`stream(false)` 不清 queue，kernel 启动后可能**先于之前提交的 NPU 操作执行**。例如在 `x *= 2` 之后调用自定义算子，`add_custom` 可能先于乘法执行。

**修复**：改用 `stream(true)` 或配合 OpCommand。

---

## 方式 5（反模式 ❌）：NPUStream + OpCommand — 死锁

**严重程度**：高。**程序挂死，必须重启。**

```cpp
// ❌ lambda 内传入 NPUStream 对象 + OpCommand = 死锁
auto npu_stream = c10_npu::getCurrentNPUStream();   // NPUStream 对象（非 aclrtStream）
auto acl_call = [=]() -> int {
    // lambda 内 <<<>>> 传入 npu_stream，内部会清 queue
    // 但 lambda 本身在 queue 中等待执行 → 循环等待 → 死锁
    add_custom<<<blockDim, nullptr, npu_stream>>>(...);
    return 0;
};
at_npu::native::OpCommand::RunOpApiV2("ascendc_add", acl_call);
```

**死锁流程**：
1. `OpCommand::RunOpApiV2` 将 lambda **入 queue**
2. lambda 执行时，`<<<..., npu_stream>>>` 要求**先清 queue**
3. 但 queue 中有 OpCommand 放入的任务（包括 lambda 自己），等待清 queue 才能完成
4. 循环等待 → 死锁

**修复**：lambda 内改用 `aclrtStream`（通过 `stream(true)` 或 `stream(false)` 获取），不要传 NPUStream 对象。

---

## 方式 6（正确）：`stream(true)` + OpCommand 入 queue

```cpp
auto acl_stream = c10_npu::getCurrentNPUStream().stream(true);   // 先清 queue
auto acl_call = [=]() -> int {
    add_custom<<<blockDim, nullptr, acl_stream>>>(...);
    return 0;
};
at_npu::native::OpCommand::RunOpApiV2("ascendc_add", acl_call);
```

**原理**：`stream(true)` 先清 queue 确保之前的任务完成；lambda 内用 `aclrtStream`（非 NPUStream 对象），不会触发二次清 queue。

---

## 方式 7（反模式 ❌）：`stream(true)` + `zeros_like` — 乱序

**严重程度**：中。**适用于所有路径，包括路径 B**。

```cpp
auto acl_stream = c10_npu::getCurrentNPUStream().stream(true);
at::Tensor z = at::zeros_like(x);                          // ❌ zeros_like 入 queue
add_custom<<<blockDim, nullptr, acl_stream>>>(..., z);      // ❌ kernel 不入 queue
```

**问题**：`stream(true)` 清 queue 后，`zeros_like` 是一个 NPU 操作会**入 queue**，但 `add_custom` **不通过 OpCommand 入 queue**。两者可能乱序：`add_custom` 在 `zeros_like` 完成前就开始执行，覆盖未初始化的数据。

**路径 B 同样有这个问题**：

```cpp
// ❌ 路径 B 中的反模式
at::Tensor result = at::zeros_like(self);   // ❌ 入 queue
EXEC_NPU_CMD(aclnnXxx, self, result);       // EXEC_NPU_CMD 内部走自己的调度
```

**修复**：使用 `at::empty_like` 代替 `at::zeros_like`（empty_like 不触发 NPU 操作）。如果确实需要清零，用 `at::empty_like(self).zero_()` 显式调用或在 kernel 内做。

---

## 方式 8（正确）：`stream()` 无参数

```cpp
auto acl_stream = c10_npu::getCurrentNPUStream().stream();   // 无参数，等价 stream(true)
add_custom<<<blockDim, nullptr, acl_stream>>>(...);
```

`stream()` 无参数时等价 `stream(true)`。

---

## 速查表

| # | 方式 | 适用架构 | 判定 | 关键代码 |
|---|------|---------|------|---------|
| 1 | 传 NPUStream 对象 | 单文件 .asc | **推荐** | `npu_stream = getCurrentNPUStream()` → `<<<..., npu_stream>>>` |
| 2 | `stream(true)` 清 queue | 单文件 .asc / 多文件 CMake | **★ 路径 C 唯一推荐** | `stream(true)` → `<<<..., acl_stream>>>` 或函数调用 |
| 3 | `stream(false)` + OpCommand | 单文件 .asc | **推荐** | `stream(false)` → lambda + `OpCommand::RunOpApiV2` |
| 4 | `stream(false)` 直接启动 | — | ❌ **反模式** | 乱序风险 |
| 5 | NPUStream + OpCommand | — | ❌ **反模式** | 死锁 |
| 6 | `stream(true)` + OpCommand | 单文件 .asc | **正确** | 先清 queue 再入 queue |
| 7 | `stream(true)` + `zeros_like` | **路径 B/C 均有此坑** | ❌ **反模式** | 乱序（用 `empty_like`） |
| 8 | `stream()` 无参数 | 两种均可 | **正确** | 等价方式 2 |

**路径 B (EXEC_NPU_CMD)**：方式 7 是唯一需要关注的反模式。**禁用 `at::zeros_like`，用 `at::empty_like`**。

**路径 C (kernel_launch) 多文件 CMake 架构**：**只能用方式 2**，即 `stream(true)` + 函数调用。其他方式都不适用或是反模式。
