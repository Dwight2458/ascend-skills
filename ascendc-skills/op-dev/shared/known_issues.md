# 已知问题速查

> **定位**：Ascend C 算子**开发中**已知会踩的问题精选（当前聚焦：精度陷阱 / UB & 同步异常 / aclnn 错误码 / 部署相关运行失败）。
>
> **录入门槛**：
> 1. 跨算子通用 + 跨 CANN 版本稳定（CANN 小版本升级后仍适用）
> 2. 至少验证过一次
> 3. **per-op / per-session 的一次性 bug 不录**
>
> **去向分流**（下列内容**不收录**本文件）：
> - 编译期 API 易错点 → `code_patterns.md`
> - 部署 / 环境 / CANN 安装配置 → `op-ascend-env`
> - 精度调试决策树（按症状定位）→ `precision_debug.md`
> - 硬性规则（违反必错）→ `hard-constraints.md`
>
> **拆分阈值**：超过 500 行再考虑按子主题拆分。

---

## 目录

- 精度陷阱
- 精度诊断
- UB 内存与 Buffer 同步
- aclnn API 错误码速查
- P0/P1/P2 已知问题

## 精度陷阱

| 问题 | 错误写法 | 正确写法 | 影响 |
|------|---------|---------|------|
| ReduceSum 元素数 | `ReduceSum(d,s,w, hiddenAligned)` | `ReduceSum(d,s,w, hidden)` | padding 零值污染求和 |
| CopyOut blockLen | `hiddenBytesAligned` | `hidden * dtypeSize` | 覆盖相邻行数据 |
| Norm/归约 golden 精度 | `float(hidden)`, `1.0 / np.sqrt(...)` | `np.float32(hidden)`, `np.float32(1.0) / ...` | Norm/归约类默认对齐 FP32 中间语义，避免 float64 vs float32 差异 |
| 激活函数 golden | NumPy float32 `tanh/exp` 尾部结果直接当数学标准 | `GELU/Sigmoid/Swish/Softplus` 默认用 float64 数学 reference，除非要求复刻框架 fp32 kernel | 近零输出把 `1e-7` 级绝对差放大成 MARE/MERE 失败 |
| GELU-tanh 负尾部 | 直译 `0.5*x*(1+Tanh(z))` | 改写为 `x/(exp(-abs(2z))+1)*exp(min(2z,0))`，并用 `Div` | `Tanh` 负尾部饱和为 -1，输出变 0，严格 MARE 失败 |

---

## 精度诊断

> 速查表已迁移到 [precision_debug.md](precision_debug.md)（症状-决策树-修复方案）。
> 流水线同步缺失 / FP16 精度不足 / Reduce 误差等典型问题已升级为硬约束 #S10 / #S11，调试时**先**对照 `hard-constraints.md`。

---

## UB 内存与 Buffer 同步

| 问题 | 错误做法 | 正确做法 | 错误现象 |
|------|---------|---------|---------|
| UB 预算假设 | 768KB 或 1MB | **192KB（196608 bytes）** | Error 507035 "VEC ub address out of bounds" |
| MTE2 I/O 用 TBuf | `TBuf + pipe_barrier(PIPE_MTE2)` | `TQue<VECIN,1> + EnQue/DeQue` | ReduceSum→NaN（无 MTE2→V 同步） |
| DataCopyPad 参数 | 3 个参数（无 padParams） | 4 个参数（含 `DataCopyPadExtParams`） | "no matching function for call" |
| DataCopyPadExtParams | 大括号初始化 `{true, 0, pad, half(0)}` | 显式成员赋值 | narrowing conversion |

---

## aclnn API 错误码速查

> **排错第一动作**：
> ```cpp
> if (status != ACLNN_SUCCESS) {
>     const char* msg = aclGetRecentErrMsg();   // 拿详细错误字符串
>     printf("code=%d, msg=%s\n", status, msg);
> }
> ```
> 另外实时查 plog：`export ASCEND_SLOG_PRINT_TO_STDOUT=1`
> 或事后查：`$HOME/ascend/log/debug/plog/plog-pid_*.log`

### 基本状态码（161xxx / 361xxx）

| 码 | 名称 | 触发原因 | 排查方向 |
|----|------|---------|---------|
| 0 | ACLNN_SUCCESS | 成功 | — |
| 161001 | ACLNN_ERR_PARAM_NULLPTR | 参数含非法 nullptr | 检查 `aclnnXxxGetWorkspaceSize` 每个 tensor / attr 指针是否为空（含 optional input 未创建时） |
| 161002 | ACLNN_ERR_PARAM_INVALID | 参数校验错 | ① dtype 组合不支持（如 fp16/fp32 混传）② shape 不在算子 `.json` 声明范围 ③ format 不支持 |
| 361001 | ACLNN_ERR_RUNTIME_ERROR | aclnn 内部调 NPU runtime 异常 | 典型症状：`BinaryGetFunctionByEntry failed, funcEntry=N`（plog 可见）→ TilingKey 与 kernel entry 不匹配，对照**硬约束 #S12** 检查 TPL 3 件套 |

### 内部异常码（561xxx，扩展速查）

| 码 | 名称 | 触发原因 | 排查方向 |
|----|------|---------|---------|
| 561000 | ACLNN_ERR_INNER | 通用内部异常 | 先取 `aclGetRecentErrMsg` + 查 plog，再按子类分流 |
| 561001 | INFERSHAPE_ERROR | 算子 InferShape 实现错 | 检查 `op_host/<op>_infershape.cpp`；注意 InferShape 的 `gert::Shape*` API 与 Tiling 的 `gert::StorageShape*` API **不同**（前者没有 `GetStorageShape()` 方法） |
| 561002 | TILING_ERROR | Tiling 函数内部异常 | ① `SetTilingKey` 所有分支都必须调用；② 除零 / shape 越界；③ 某维度元素个数超 int32 |
| 561003 | FIND_KERNEL_ERROR | 查不到 kernel | ① 算子 `.run` 未安装（`ls $ASCEND_OPP_PATH/vendors/customize/op_impl/...`）② vendor_name 与安装目录不一致 ③ SOC 不匹配（编译 `--soc` vs 运行设备）④ 输入 dtype/shape 不在 OpDef 声明范围 |
| 561101 | CREATE_EXECUTOR | 创建执行器失败 | 检查运行时环境、系统资源状态（内存/句柄） |
| 561102 | NOT_TRANS_EXECUTOR | 执行器生命周期异常 | 检查 executor 生命周期与调用链是否完整 |
| 561103 | NULLPTR | 内部空指针 | 检查 tensor / attr 在调用前是否完整构造并判空 |
| 561104 | WRONG_ATTR_INFO_SIZE | 属性信息数量异常 | 对照 json/OpDef 校验属性个数 |
| 561105 | KEY_CONFLICT | kernel 匹配 key 冲突 | 检查 TilingKey 设计、entry 冲突、分支覆盖 |
| 561106 | INVALID_IMPL_MODE | 实现模式参数非法 | 检查 impl mode 与算子实现模式是否一致 |
| 561107 | OPP_PATH_NOT_FOUND | 环境变量 `ASCEND_OPP_PATH` 未设 | `source /usr/local/Ascend/ascend-toolkit/set_env.sh` 或手动 `export ASCEND_OPP_PATH=...` |
| 561108 | LOAD_JSON_FAILED | 加载算子 json 失败 | 检查 json 文件存在性、权限和安装落地 |
| 561109 | JSON_VALUE_NOT_FOUND | json 字段缺失 | 检查必填字段是否完整 |
| 561110 | JSON_FORMAT_INVALID | json format 非法 | 校验 format 枚举是否合法 |
| 561111 | JSON_DTYPE_INVALID | json dtype 非法 | 校验 dtype 枚举是否合法 |
| 561112 | OPP_KERNEL_PKG_NOT_FOUND | 算子二进制包未加载 | 装当前算子的 `.run`：`cd build_out && bash <op_snake>_opp_*.run`，例如 `bash add_opp_ubuntu_aarch64.run`；装后验证 `verify_kernel_install.sh <op> <soc_path>` |
| 561113 | OP_FILE_INVALID | 算子文件异常 | 检查 json/二进制文件是否损坏或版本不匹配 |
| 561114 | ATTR_NUM_OUT_OF_BOUND | 属性数超界 | 对照配置修正属性数量 |
| 561115 | ATTR_LEN_NOT_ENOUGH | 属性数不足 | 补齐必需属性 |
| 561116 | INPUT_NUM_IN_JSON_TOO_LARGE | 输入个数超过限制 | 调整接口定义或拆分实现 |
| 561117 | INPUT_JSON_IS_NULL | 输入 json 描述缺失 | 补齐输入描述并重新安装 |
| 561118 | STATIC_WORKSPACE_INVALID | 静态 json 中 workspace 异常 | 校验 workspace 字段与实现一致 |
| 561119 | STATIC_BLOCK_DIM_INVALID | 静态 json 中核数信息异常 | 校验 blockDim/核数与平台能力一致 |

> 上表用于开发期快速分流，详细语义与边界条件以 CANN 官方文档为准。

---

## [P0] libascend_hal.so 缺失 → kernel 输出全零

**现象**: 构建日志有 `"An OSError occurred: libascend_hal.so: cannot open shared object file"` 和 `"[OpName] do not registe tiling struct!!!"`。构建不报错但 kernel 输出全零。

**根本原因**: `libcust_opmaster_rt2.0.so` 依赖 `libascend_hal.so`（位于 `/usr/local/Ascend/driver/lib64/driver/`），而 `set_env.sh` 不含该路径。加载失败被 `except OSError` 吞掉 → tiling struct 注册失败 → `opParaSize=8` → kernel 收到全零 tiling。

**影响范围**: 仅构建时和 msprof profiling 时需要，测试运行时不需要。

**修复**: 构建命令中添加：
```bash
export LD_LIBRARY_PATH=/usr/local/Ascend/driver/lib64/driver:$LD_LIBRARY_PATH
```

**诊断**: 若怀疑此问题复发，检查 `grep opParaSize ...kernel/${SOC_PATH}/[op_name]/*.json`，值 ≤ 8 即说明注册失败。

---

## [P0] 运行时 aclInit 返回 0x50100001

**现象**: 测试二进制启动后 aclInit() 返回错误码 1343225857 (0x50100001)

**根本原因**: LD_LIBRARY_PATH 缺少 driver 运行时库路径（`/usr/local/Ascend/driver/lib64/common` 和 `/usr/local/Ascend/driver/lib64/driver`）以及自定义 op_api 库路径（`vendors/customize/op_api/lib/`）

**修复**: run.sh 中在 `source setenv.bash` 之后添加 driver 和 op_api 路径（已更新到 run.sh 模板）：
```bash
export LD_LIBRARY_PATH=$ASCEND_HOME_DIR/opp/vendors/customize/op_api/lib/:$LD_LIBRARY_PATH
export LD_LIBRARY_PATH=/usr/local/Ascend/driver/lib64/common:/usr/local/Ascend/driver/lib64/driver:$LD_LIBRARY_PATH
```

---

## [P1] run_tests.py 找不到 numpy

**现象**: `bash <OpName>_AclNNInvocation/run.sh` 在 Python 阶段失败，报 `ModuleNotFoundError: No module named 'numpy'` 或 `ImportError: numpy`。算子工程已编译，但测试输入生成 / golden 计算无法启动。

**根本原因**: 当前 PATH 中的 `python3` 没有 numpy，但机器上可能已有可用 conda/venv 环境。该问题属于测试编排 Python 环境问题，不是算子代码问题。

**优先恢复**: 先按 `python_numpy_discovery.md` 的统一协议找本地已有 Python，确认能 `import numpy`。不要先安装依赖，也不要修改算子代码。

找到后重跑：
```bash
cd "$WORKDIR/op_<op_snake>/<OpName>_AclNNInvocation"
PYTHON="<python-with-numpy>" bash run.sh
```

**模板要求**: `../../op-test-gen/assets/aclnn_test_common/run.sh` 必须保留 `find_python_with_numpy()`，搜索顺序以 `python_numpy_discovery.md` 为准。

---

## [P2] .run 安装器的三个已知缺陷

| 缺陷 | 症状 | 修复 |
|------|------|------|
| 内核目录为空 | 运行时 Error 161001 | `cp build_out/kernel/${SOC_PATH}/[op_name]/*.o,*.json` → `vendors/customize/` kernel 目录 |
| config 目录缺失 | "does not support opType" | `cp build_out/kernel/config/` → `vendors/customize/` config 目录 |
| Host 库未更新 | aclnn 找不到算子 | 手动 `cp libcust_opmaster_rt2.0.so` 到 `vendors/customize/` 路径 |

---

## [P2] 多核 False Sharing

**适用算子**: 纯数据重组/搬运算子（int32/int8 scatter/gather），各核输出区域不缓存行对齐。

**现象**: 多核执行时部分输出被覆盖为 0 或错误值。

**根本原因**: Ascend 910B2 每个 AI Core 有独立 write-back cache，缓存行粒度为 64 bytes。两个核写入同一缓存行的不同元素时，后写回的核覆盖先写回的数据。

**修复**: 对输出区域不保证 64B 对齐的算子，使用 `blockDim=1`（单核执行）。
