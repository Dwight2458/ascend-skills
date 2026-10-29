# 问题记录

> 运行中遇到的具体问题和修复方案，定期清理或升级。
> 新条目由 op-pta skill 在执行过程中自动追加。

---

## 格式规范

每条记录包含：
```markdown
### [编号] 问题标题
- **场景**: 在什么情况下遇到
- **现象**: 错误信息或异常表现
- **原因**: 根因分析
- **修复**: 解决方案
- **参考**: 相关文件或链接
```

---

## 已知问题

### [KB-PTA-001] EXEC_NPU_CMD 参数类型不匹配

- **场景**: aclnn API 期望 `aclDataType` 参数，但传入了 `at::ScalarType`
- **现象**: 编译错误 — `no matching function for call to 'ConvertType(at::ScalarType)'`
- **原因**: `ConvertType()` 不直接支持 `at::ScalarType`，需要先转为 `aclDataType`
- **修复**: 使用 `npu_preparation::convert_to_acl_data_type(dtype)` 转换后再传入
- **参考**: `op_plugin/ops/opapi/CumsumKernelNpuOpApi.cpp`

### [KB-PTA-002] DO_COMPATIBILITY 回退函数签名不匹配

- **场景**: `DO_COMPATIBILITY(aclnnXxx, acl_op::xxx(...))` 编译失败
- **现象**: `error: no matching function for call to 'acl_op::xxx'`
- **原因**: op_api 和 acl_op 的函数签名不完全一致（如 optional 参数处理方式不同）
- **修复**: 确保回退调用的参数与 `AclOpsInterface.h` 中声明的签名一致；如没有 acl_op 实现，移除 DO_COMPATIBILITY 行
- **参考**: `op_plugin/AclOpsInterface.h`（codegen 生成）

### [KB-PTA-003] gencode.sh 找不到 PyTorch 版本目录

- **场景**: 运行 `bash gencode.sh 2.7.1 python3` 报错
- **现象**: `FileNotFoundError: op_plugin/config/v2r7/` 不存在
- **原因**: gencode.sh 会将 PyTorch 版本号转换为 `v2rN` 格式目录名
- **修复**: 确认使用的 PyTorch 版本在配套表中受支持；手动创建目录或使用正确的版本号
- **参考**: `gencode.sh` 中的版本映射逻辑

### [KB-PTA-004] op_plugin_functions.yaml 格式错误

- **场景**: 添加新算子条目后 gencode 失败
- **现象**: YAML 解析错误
- **原因**: ATen func 签名格式有严格要求（空格、括号、类型名必须精确匹配）；或重复写了顶层 `official:` / `custom:` / `acl_op:`，前面的条目被 YAML 解析覆盖
- **修复**: 参考 PyTorch 源码 `aten/src/ATen/native/native_functions.yaml` 中的原始签名，确保完全一致；也可用 `OP_PTA_SKILL_DIR="<op-pta-skill-dir>"; python3 "$OP_PTA_SKILL_DIR/scripts/validate_yaml_entry.py" <yaml> <op_name>` 做静态检查
- **参考**: https://github.com/pytorch/pytorch/blob/main/aten/src/ATen/native/native_functions.yaml

### [KB-PTA-005] 路径 B/C: `aclrtGetDeviceInfo` 未声明 / ACL 头文件解析错误

- **场景**: 路径 B 或 C 的 `_torch_adpt.h` / `_torch.cpp` 编译
- **现象**: `aclrtGetDeviceInfo` / `aclrtMalloc` 等 ACL 函数报"未声明"，或 acl 类型未定义
- **原因**: torch 头文件中的宏（如 `TORCH_CHECK` 内部展开）干扰 ACL 头文件解析
- **修复**: `#include "acl/acl.h"` 必须放在 `#include <torch/extension.h>` 之前
- **参考**: `memory.md` 头文件引用顺序

### [KB-PTA-006] 路径 B/C: `at::zeros_like` 引发输出乱序

- **场景**: 路径 B 的 `_torch_adpt.h` 中用 `at::zeros_like` 分配输出
- **现象**: 输出 tensor 偶现脏数据，特别是与之前操作连续调用时
- **原因**: `zeros_like` 触发 NPU 初始化操作入 taskqueue，但 `EXEC_NPU_CMD` 的 kernel 走自己的调度；二者可能乱序
- **修复**: 改用 `at::empty_like` / `at::empty`；确实需要清零的话用 `.zero_()` 显式调用
- **参考**: `stream_sync.md` 方式 7

### [KB-PTA-007] 路径 B: 多核 vector kernel `DataCopyPad` 越界

- **场景**: 路径 B 的算子 kernel 使用 `DataCopyPad`,且元素总数 × dtype 字节数不能整除 32 字节 (NPU MTE 对齐粒度)
- **现象**: 多核场景偶现 MTE OOB 错误,CI 可能抓到 `fixp_error0 = 0x30...` 形式的硬件异常
- **原因**: MTE3 burst 写出长度小于 32B 对齐时,可能越过 tensor 末尾几字节
- **修复**: 输出 tensor 分配时加 `OVER_WRITE_MARGIN`,然后 `narrow` 回原 shape
- **参考**: `code_patterns.md` 模式 9 "进阶: DataCopyPad 越界余量"

### [KB-PTA-008] 路径 B: Meta backend 注册位置错误

- **场景**: 路径 B 算子 `torch.compile(fn, backend="npugraph_ex")` 报 `Meta backend not registered`
- **现象**: 编译报错 `RuntimeError: Could not run 'npu::npu_xxx' with arguments from the 'Meta' backend`
- **原因**: 在路径 A 习惯的 Python `_meta_registrations.py` 注册了 Meta；但路径 B 不走 op-plugin，Python 注册不会被加载
- **修复**: 路径 B 的 Meta backend 必须在 C++ 中用 `TORCH_LIBRARY_IMPL(<NS>, Meta, m) { m.impl("npu_xxx", ...); }` 注册;推荐放在独立文件 `torch_binding_meta.cpp` 集中管理 (与 PrivateUse1 注册的 `torch_binding.cpp` 分离),便于维护
- **参考**: `code_patterns.md` 模式 9
