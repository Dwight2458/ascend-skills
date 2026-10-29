# 接入决策经验

> 跨场景可泛化的判断与决策规则。详细代码模式见 `code_patterns.md`，路径选型见 `path_selection.md`。

## 目录

- 路径选型决策
- 路径 A: op-plugin aclnn
- 路径 B: TORCH_LIBRARY + EXEC_NPU_CMD
- 通用经验

---

## 路径选型决策

### 算子只在自有项目内使用 → 路径 B

路径 A (op-plugin) 一次合入要走官方仓 PR + 等 torch_npu 发版 (节奏被外部锁死)。路径 B 在自有项目内迭代,改完即上线。

### 路径 A 的真正适用场景

- 算子是 PyTorch **标准 op** 的 NPU 实现 (`torch.cumsum / torch.layer_norm / torch.nn.functional.gelu` 等)
- 希望 `torch.xxx(x)` 在 `x.is_npu` 时**自动派发到 NPU 实现**,对调用方透明
- 愿意走 PR + 发版节奏

### 路径 C 是过渡形态

当算子还没编入 aclnn 包 (asc-devkit 未完成 / 还在原型) 时用路径 C 跑通 PyTorch 调用链;aclnn 包到位后切到路径 B。**不要在生产里长期用路径 C** —— 手动 stream 管理是常见 bug 源。

---

## 路径 A: op-plugin aclnn

### DO_COMPATIBILITY 何时省略

`DO_COMPATIBILITY(aclnnXxx, acl_op::xxx(...))` 语义:**当 aclnn API 不可用时回退到 acl_op 实现**。

**判定流程**:

```bash
grep -n "${op_name_snake}\b" op_plugin/AclOpsInterface.h
```

- 有声明 → 保留 (新旧 API 切换不破坏老 PyTorch)
- 无声明 → **删除整行**,否则 `error: no matching function for call to 'acl_op::xxx'`

模板代码常常默认带 DO_COMPATIBILITY 一行,新算子大多没有 acl_op 实现,**第一次编译就崩**是高频踩坑。

### dtype 提升规则 (Reduction 类算子)

Reduction 算子 (sum / mean / cumsum / argmax) 输出 dtype 可能与输入不同,要查 PyTorch 文档对应行为:

- 浮点保持
- 整型常被升精到 int64

```cpp
result = at::isFloatingType(self.scalar_type())
    ? npu_preparation::apply_tensor_without_format(self)
    : npu_preparation::apply_tensor_without_format(
          self.sizes(), self.options().dtype(at::kLong));
```

不处理就会精度对比失败。

### inplace 算子必加 check_memory

```cpp
at::Tensor& add_(at::Tensor& self, const at::Tensor& other, ...) {
    DO_COMPATIBILITY(aclnnInplaceAdd, acl_op::add_(self, other, ...));
    npu_preparation::check_memory({self, other}, {self});   // ★ 防 input/output 重叠
    EXEC_NPU_CMD(aclnnInplaceAdd, self, other, ...);
    return self;
}
```

`check_memory` 防 `self += self` 这种重叠导致结果不可预期。**漏写不会编译报错,运行时偶现脏数据** —— 这种 bug 极难复现。

### Tensor + Scalar 重载的二分派发

`add.Tensor` 和 `add.Scalar` 是两个不同 schema,经常共享一个 C++ 实现:

```cpp
// 区分对端是 Tensor 还是被 wrap 的 Scalar
if (other.dim() == 0 && !torch_npu::utils::is_npu(other)) {
    c10::Scalar others = other.item();
    EXEC_NPU_CMD(aclnnAdds, self, others, alpha, result);   // Scalar 实现
} else {
    EXEC_NPU_CMD(aclnnAdd, self, other, alpha, result);     // Tensor 实现
}
```

注意 `!torch_npu::utils::is_npu(other)`:CPU 上的 0d Tensor 才认为是 Scalar;NPU 上的 0d Tensor 已经在设备上,按 Tensor 处理避免回拷。

### optional Tensor 处理避免拷贝

```cpp
const at::Tensor& weight = c10::value_or_else(weight_opt, [] { return at::Tensor(); });
```

**不要**写 `auto weight = weight_opt.value_or(at::Tensor{})` —— `value_or` 会复制 Tensor。 `value_or_else` 用 lambda 延迟构造,无 Tensor 时不构造。

---

## 路径 B: TORCH_LIBRARY + EXEC_NPU_CMD

### namespace 选择

| 写法 | 适用 |
|---|---|
| `TORCH_LIBRARY_FRAGMENT(npu, m)` | 与 torch_npu 内建算子风格一致 |
| `TORCH_LIBRARY_FRAGMENT(<your_project>, m)` | 自有项目专属命名空间,避免与未来 torch_npu 内建算子冲突 |
| `TORCH_LIBRARY_EXPAND(CONCAT(_C, _<project>), ops)` | 带 `_C` 前缀强调"内部 C 扩展",需配套自定义宏(见 `csrc/utils.h`) |

### EXEC_NPU_CMD 类型自动转换边界

宏处理大部分类型,但有边界:

| C++ 类型 | aclnn 类型 | 是否自动 |
|---|---|---|
| `at::Tensor` / `at::Scalar` / `at::IntArrayRef` | 对应 acl 类型 | ✅ |
| `c10::optional<at::Tensor>` | `aclTensor*` 或 nullptr | ✅ |
| `int64_t` / `float` / `bool` | 同名 | ✅ |
| `at::ScalarType` | `aclDataType` | ❌ **手动转**:`npu_preparation::convert_to_acl_data_type(dtype)` |
| `std::string` / `c10::string_view` | — | ❌ **手动转 int** (写 enum 映射函数) |

不在表里的类型 → 编译报 `no matching function for call to 'ConvertType(...)'` (KB-PTA-001)。

### 输出 tensor 分配

| 场景 | 写法 |
|---|---|
| 输出和输入完全一样 | `at::empty_like(self)` |
| 输出 shape 同输入但 dtype 不同 | `at::empty(self.sizes(), self.options().dtype(at::kFloat))` |
| 输出 shape 不同 | `at::empty(output_size, self.options())` |
| 路径 A 需要保留 NPU format | `npu_preparation::apply_tensor_without_format(...)` |

**禁用 `at::zeros_like`**:会触发 NPU 初始化操作入 queue,与 EXEC_NPU_CMD 调度的 kernel **可能乱序**,输出脏数据 (见 stream_sync.md 方式 7)。需要清零用 `at::empty_like(self).zero_()` 或在 kernel 内做。

### DataCopyPad + 多核 vector kernel 的越界写出

部分 vector kernel 在 GM 写出时,burst 长度可能小于 NPU 32 字节 MTE 对齐,导致**越界写到 tensor 末尾之后**,多核场景下偶现 MTE OOB 错误。

**通用修复模式**:输出 tensor 多分配几个 element 的"越界余量",然后 `narrow` 回原 shape:

```cpp
constexpr int64_t OVER_WRITE_MARGIN = 32;
at::Tensor result = at::empty({size + OVER_WRITE_MARGIN}, options)
                        .narrow(0, 0, size);
```

判定:kernel 用 `DataCopyPad` 且 burst 长度不能整除 32 字节 → 加 margin。

---

## 通用经验

### YAML / schema 签名匹配是高频踩坑

无论路径 A 的 yaml `func:` 还是路径 B 的 `ops.def("...")`,签名必须**逐字符**与 PyTorch `aten/src/ATen/native/native_functions.yaml` 一致。常见错:

| 错 | 对 | 原因 |
|---|---|---|
| `int? dim=None` | `int dim` | 类型不对 |
| `cumsum_(...) -> Tensor` | `cumsum_(...) -> Tensor(a!)` | inplace 函数返回值少了 `(a!)` |
| `Scalar alpha=1.0` | `Scalar alpha=1` | PyTorch 写整数字面量 |

**修复方法**:直接从 PyTorch 源码复制原签名,再改函数名和 dtype 默认值。

### 测试覆盖盲区 (PTA 接入层独有的 bug)

PTA 接入层最容易在以下场景出 bug:

1. **大 shape** (`[1, 8, 4096, 4096]`) — stream 同步、OOM、tile 边界
2. **non-contiguous tensor** (`x.transpose(0, 1)`、slice 后) — stride 处理
3. **0d Tensor** (标量包装为 tensor) — is_npu 判定
4. **空 tensor** (`x.numel() == 0`) — shape check 漏写崩在 kernel
5. **多 device 切换** (`x.npu(0)` 后 `y.npu(1)`) — device assert 漏写
6. **混合 dtype** (fp16 输入 fp32 输出) — EXEC_NPU_CMD dtype 推导

**单算子测试至少覆盖前 3 个**,是 PTA review checklist 最低门槛。

### 接入完成判定

最低标准:

- [ ] YAML / TORCH_LIBRARY 注册 codegen 成功
- [ ] 接入代码编译通过
- [ ] 至少 1 个 fp32 用例 NPU 与 CPU 结果一致 (`assertRtolEqual` 通过)
- [ ] 大 shape 用例不崩溃
- [ ] Meta backend 已注册 (`torch.compile(model, backend="npugraph_ex")` 不报 Meta backend not registered)

任何一项 ❌ → 接入未完成,标 blocker。
