# 踩坑清单

> PTA 接入过程中遇到的编译/链接/运行期问题清单。
> 路径 A 和 B 共享大部分编译期问题；路径 C 额外有 stream 相关问题（见 stream_sync.md）。

---

## 编译期

| # | 问题 | 路径 | 原因 | 解决方案 |
|---|------|---|------|---------|
| 1 | `_torch.cpp` 不能 `#include` `.asc` | C | `.asc` 含 `__aicore__`/`__gm__` 等 ASC 专有关键字，C++ 编译器不认识 | 用 `extern "C"` 声明 kernel 函数，CMake 编译 `.asc` 为对象文件再链接 |
| 2 | `aclrtGetDeviceInfo` 未声明 | B/C | torch 头文件中的宏干扰 ACL 头文件解析 | `#include "acl/acl.h"` 放在 `#include <torch/extension.h>` **之前** |
| 3 | C++ 中 `is_npu()` 不存在 | B/C | torch C++ API 中 NPU 属于 PrivateUse1 后端 | 使用 `tensor.is_privateuseone()` |
| 4 | Tiling 结构体在 `_torch.cpp` 重复定义 | C | kernel 和 torch_library 是独立编译单元 | 将 Tiling 结构体和常量抽到独立的 `op_kernel/xxx_tiling.h`，`_kernel.asc` 和 `_torch.cpp` 都 `#include`（头文件只含纯 C/C++ 语法，不含 ASC 关键字） |
| 5 | `DO_COMPATIBILITY(aclnnXxx, acl_op::xxx)` 编译失败 | A | op_api 和 acl_op 的函数签名不一致；或 acl_op 实现不存在 | 确保回退调用的参数与 `AclOpsInterface.h` 中声明一致；如没有 acl_op 实现，**删除 DO_COMPATIBILITY 整行** |
| 6 | `EXEC_NPU_CMD` 报 `no matching function for call to ConvertType(at::ScalarType)` | A/B | `EXEC_NPU_CMD` 不直接支持 `at::ScalarType`，需要先转为 `aclDataType` | 用 `npu_preparation::convert_to_acl_data_type(dtype)` 转换后再传入 |
| 7 | `EXEC_NPU_CMD` 报 `no matching function` 当参数含 string | A/B | EXEC_NPU_CMD 不支持 `std::string` / `c10::string_view` | 写一个 enum 映射函数，传 int64_t 进 EXEC_NPU_CMD |
| 8 | `gencode.sh` 找不到 PyTorch 版本目录 | A | gencode.sh 会将 PyTorch 版本号转换为 `v2rN` 格式目录名 | 确认使用的 PyTorch 版本在配套表中受支持；手动创建目录或使用正确的版本号 |
| 9 | `op_plugin_functions.yaml` 格式错误 | A | ATen func 签名格式有严格要求（空格、括号、类型名必须精确匹配） | 直接从 PyTorch 源码 `aten/src/ATen/native/native_functions.yaml` 复制原签名，再改函数名 |

## 链接期

| # | 问题 | 路径 | 原因 | 解决方案 |
|---|------|---|------|---------|
| 10 | 链接报 `undefined symbol: AscendLaunchKernelWithHostArgs` | C | `<<<>>>` 语法展开后依赖运行时支持函数 | 链接 `ascendc_runtime`（路径：`$ASCEND_HOME_PATH/aarch64-linux/lib64/libascendc_runtime.a`） |
| 11 | 链接报 `undefined reference to xxx_custom` | C | `_torch.cpp` 中的 `extern "C"` 声明与 `_kernel.asc` 中的函数签名不匹配 | 检查参数类型和数量一致：`xxx_custom(uint32_t blockDim, void *l2Ctrl, aclrtStream stream, uint8_t* ...)` |
| 12 | `libxxx_ops.so` 加载时报 CXX ABI 错误 | B/C | 编译器版本不一致（GCC ABI） | 确保编译 `.so` 的 C++ 编译器与编译 torch 的编译器兼容；用 `torch.__config__.show()` 查看 torch 编译选项 |
| 13 | `TORCH_LIBRARY_FRAGMENT` 与 `TORCH_LIBRARY` 选错 | B/C | `TORCH_LIBRARY` 要求命名空间在整个进程唯一，`TORCH_LIBRARY_FRAGMENT` 允许多处注册同一命名空间 | 多算子项目用 `_FRAGMENT`；单算子用哪种都行，**优先用 `_FRAGMENT`** |

## 运行期

| # | 问题 | 路径 | 原因 | 解决方案 |
|---|------|---|------|---------|
| 14 | 运行时结果随机错误或乱序 | C | `stream(false)` 不清 queue，kernel 在之前任务完成前就开始执行 | 改用 `stream(true)` 清 queue，或使用 OpCommand 入 queue。详见 [stream_sync.md](stream_sync.md) |
| 15 | OpCommand + NPUStream 导致死锁 | C | lambda 内传入 NPUStream 对象，`<<<>>>` 展开后等待 queue 清空，但 OpCommand 已将 lambda 入 queue | lambda 内改用 `aclrtStream`，不要传 NPUStream 对象 |
| 16 | `zeros_like` 创建输出后 kernel 乱序 | **B/C** | `zeros_like` 入 queue 但 kernel 不入 queue，两者可能乱序 | 使用 `at::empty_like` 代替 `at::zeros_like` |
| 17 | 多核 vector kernel `DataCopyPad` 偶现 MTE OOB | B | 输出 tensor 末尾被越界写入（MTE3 burst 长度不能整除 32B 时） | 输出 tensor 加 `OVER_WRITE_MARGIN` 余量然后 `narrow` 回原 shape（见 code_patterns.md 模式 9 "进阶"） |
| 18 | Python 中 `y.is_npu()` 报错 | — | Python 中 `is_npu` 是 property 不是方法 | 用 `y.is_npu`（不带括号） |
| 19 | `torch.ops.load_library` 报 `cannot open shared object file` | B/C | `.so` 路径计算错误 | 检查 Python 包结构中的相对路径，确保 `__init__.py` 能找到 `.so` |
| 20 | `torch.ops.<ns>.xxx` 不存在 / `has no attribute` | B/C | `lib*.so` 未加载，或 namespace 不一致 | 确保 `import` 触发 `.so` 加载；确保 `TORCH_LIBRARY_FRAGMENT(<ns>, m)` 中的 `<ns>` 与 `torch.ops.<ns>.xxx()` 对应 |
| 21 | 运行时报 `PrivateUse1 backend not available` | B/C | torch_npu 未正确初始化 | 在调用算子前先 `import torch_npu`，确保 NPU 后端已注册 |
| 22 | `torch.compile` 报 `Meta backend not registered` | B/C | 缺少 Meta backend 注册 | C++：`TORCH_LIBRARY_IMPL(<ns>, Meta, m) { m.impl("xxx", &xxx_meta); }`；Python (路径 A)：在 `_meta_registrations.py` 加 `@impl` 装饰器 |
| 23 | 自定义反向传播未被调用 | A | `derivatives.yaml` 中 backward 函数名拼错，或目标函数未实现 | 检查 `derivatives.yaml` 里 `self: cumsum_backward(...)` 引用的函数在 op-plugin 或 PyTorch 中已实现 |

---

## 诊断流程速查

### 编译失败先看
```bash
# 1. 头文件顺序
head -20 your_file.cpp | grep -E '#include'
# acl/acl.h 必须在 torch/extension.h 之前

# 2. DO_COMPATIBILITY 的回退是否存在
grep "${op_name}" $OP_PLUGIN_DIR/op_plugin/AclOpsInterface.h

# 3. YAML 签名格式
grep -A 1 "${op_name}\b" $OP_PLUGIN_DIR/op_plugin/config/op_plugin_functions.yaml
```

### 链接失败先看
```bash
# 1. 链接库
ldd build/libxxx_ops.so | grep -E 'ascend|torch'

# 2. 是否漏链 ascendc_runtime
grep "ascendc_runtime" CMakeLists.txt
```

### 运行时崩溃先看
```bash
# 1. NPU 是否可见
npu-smi info

# 2. log 看 stream 同步
export ASCEND_GLOBAL_LOG_LEVEL=1
python3 your_test.py 2>&1 | grep -E 'stream|sync|fixp'
```
