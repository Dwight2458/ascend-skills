# 执行时长分析 / Profile Execute Duration

> 来源：vllm-ascend 官方仓库 `docs/source/.../performance_and_debug/profile_execute_duration.*`（该文档仅有 zh_CN 翻译版，本文据 msgid/msgstr 还原中英双版本）。
> 适用场景：**故障诊断 / 性能优化**——当需要定位"每个推理阶段（预处理、模型前向、后处理）各耗时多少"且又不希望引入同步开销时使用。

---

## 背景与动机

在完整的推理过程中，通常需要记录每个阶段（包括前/后处理、模型前向等）的执行时长。
/The execution duration of each stage (including pre/post-processing, model forward, etc.) usually needs to be captured during a complete inference process.

传统方法通常通过调用 `torch.npu.synchronize()` 并获取 CPU 时间戳来实现，这会增加主机/设备同步的性能开销。
/ Typically, this is done by using `torch.npu.synchronize()` and obtaining CPU timestamps, which increases the performance overhead of host/device synchronization.

**为降低性能开销，我们新增了此功能，利用 NPU 事件时间戳机制异步观测设备执行时间。**
/ **To reduce the performance overhead, we add this feature, using the NPU event timestamp mechanism to observe the device execution time asynchronously.**

---

## 使用方法 / Usage

1. 使用环境变量 `VLLM_ASCEND_MODEL_EXECUTE_TIME_OBSERVE` 来启用此功能。
   / Use the environment variable `VLLM_ASCEND_MODEL_EXECUTE_TIME_OBSERVE` to enable this feature.

2. 当需要观测执行时长时，使用非阻塞 API `ProfileExecuteDuration().capture_async` 异步设置观测点。
   / Use the non-blocking API `ProfileExecuteDuration().capture_async` to set observation points asynchronously when you need to observe the execution duration.

3. 在适当时机使用阻塞 API `ProfileExecuteDuration().pop_captured_sync` 获取并打印所有已观测阶段的执行时长。
   / Use the blocking API `ProfileExecuteDuration().pop_captured_sync` at an appropriate time to get and print the execution durations of all observed stages.

**我们已对关键的推理阶段（包括预处理、模型前向传播等）进行了执行时长分析的插桩。请按如下方式执行脚本：**
/ **We have instrumented the key inference stages (including pre-processing, model forward pass, etc.) for execution duration profiling. Execute the script as follows:**

```bash
VLLM_ASCEND_MODEL_EXECUTE_TIME_OBSERVE=1 <your_run_script>
```

---

## 关键点速查

| 名称 | 类型 | 说明 |
|---|---|---|
| `VLLM_ASCEND_MODEL_EXECUTE_TIME_OBSERVE` | 环境变量（总开关） | 置 1 启用执行时长观测；默认关闭 |
| `ProfileExecuteDuration().capture_async` | 非阻塞 API | 在需要观测的阶段异步打点，不影响主机/设备同步性能 |
| `ProfileExecuteDuration().pop_captured_sync` | 阻塞 API | 一次性取出并打印所有已观测阶段的设备执行时长 |

> 优势：用 **NPU 事件时间戳**异步获取设备端耗时，避免每次都调用 `torch.npu.synchronize()` 带来的主机/设备同步开销。适合在排障/调优时评估"模型前向到底花了多少时间"，尤其用于区分"算子时间"与"主机调度/排队时间"。
