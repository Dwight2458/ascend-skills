# 精度调试决策树

> 用途：测试结果错（comparison_report.json 失败）但无编译/运行报错时，按此文件诊断。
> 调用时机：`op-compile-debug` 精度修复循环（Step 5.2 第二步）。
> 编排原则：**先**对照 `hard-constraints.md` #8-#14 做沉默 / 隐性故障扫描（第一步），命中即修复，无命中再走本文件。

---

## 调试前置三步（必做）

1. **固定最小可复现用例**：从 `comparison_report.json` 挑一个 case，记录 `shape + dtype + tiling_key + 输入数值范围`，优先选 32B 对齐 + FP32 的小用例
2. **清理构建缓存**：`rm -rf [OpName]/build_out` 后重新 `bash build.sh`，避免使用旧产物
3. **快速方法 ≤ 7 次**：每轮"对照速查表 + 改一处 + 重测"算一次。**超 7 次立即切换二分调试**（逐段注释代码或用 CopyIn→CopyOut 直通测试缩小范围）

---

## 症状 → 候选根因 → 修复

| 症状 | 候选根因（按概率排序） | 修复 / 诊断动作 |
|---|---|---|
| 输出**全为 0 或随机值** | ① EnQue/DeQue 缺失（约束 #10）<br>② DataCopy 非对齐（约束 #7：用 DataCopyPad）<br>③ GlobalTensor::SetValue（约束 #7）<br>④ 输出用了 VECIN 队列 | ① 在 DataCopy 后补配对；临时诊断：`PipeBarrier<PIPE_ALL>()` 能解决就是同步问题<br>② 改 DataCopyPad<br>③ 改 LocalTensor::SetValue + DataCopyPad 写出<br>④ 改为 VECOUT |
| 输出**等于输入**（未变化） | 计算分支被跳过 / 输出 buffer 写错位置 / repeatTime=0（约束 #8） | grep 计算路径是否被条件跳过；检查所有高阶 API 的 `repeatTime` 是否被截断 |
| `sum=0` 但 `max_err ≈ 输入量级` | 输出未实际写出（EnQue 缺失或队列方向错） | 检查 OUT 队列 EnQue → CopyOut 链是否完整 |
| **大面积超差**（rtol 差 1 个数量级以上） | 公式错 / 常量错 / Tiling 切分错位 / 多核任务划分错 | 单核单 case 跑通后再开多核；和 reference_impl 逐步骤对印 |
| **边界超差**（首/尾 case 失败，中段通过） | 尾块对齐 / Compare 256B 未补齐（约束 #9）/ Tiling 余量未处理 | 检查 Tiling 中 `tail = total - tileNum × tileSize` 分支；Compare 类补 ±inf |
| **FP16 精度差但 FP32 通过** | 中间值未升 FP32（约束 #11） | 归约 / Reciprocal / Rsqrt / Exp 等路径前 Cast 到 FP32，输出前 Cast 回 |
| **Cast 后数据错误** | RoundMode 错（half→float 应 `CAST_NONE`；float→half 应 `CAST_ROUND`） | 修正 Cast 第三参数 RoundMode |
| **特定数值范围失败**（NaN / Inf） | exp 溢出 / 除零 | exp 前先减 max；除法前加 `+ epsilon`（fp16: 1e-3, fp32: 1e-7） |
| MARE/MERE 很大但 `max_abs_err` 很小、`cosine_sim ≈ 1`，失败点 `expected` 接近 0 | golden 接近 0 放大相对误差；activation 尾部饱和舍入差异；数学等价式与 NumPy float32 `tanh/exp` 实现细节不一致 | 打印 top relative error 的 `x/expected/actual/abs_diff/rel_err`；用 float64 数学 reference 离线复核；不要直接放宽阈值，先确认是 reference 细节还是 kernel 数值错误 |
| 核心**挂起 / 超时** | Buffer Alloc/Free 未配对 / EnQue 后缺 DeQue / Queue 深度溢出 | 循环体内逐对配对；查 Queue 深度配置 |
| **接近阈值但偶发失败** | 多核非确定性同步 / Workspace 未清零跨 case 污染 | 测试间清 workspace；用单核复跑确认是否多核同步问题 |
| MIX 单 MatMul epilogue：小 aligned 通过，但 tail / 宽 N / 多 tile 失败 | `GetTensorC` LocalTensor 布局或 `Iterate` 顺序与 CopyOut offset 假设不一致；`SetCType` host/kernel 不一致；GM fallback 缺 MatMul 输出可见性等待 | 先核对 host/kernel C `TPosition`；若当前为 `VECIN + GetTensorC` 且失败集中在 tail/宽 N/多 tile，切到 `SetCType(GM)` + `IterateAll` + `DataCopyPad` epilogue；若已是 GM fallback，补 `WaitIterateAll` 或 MTE3/V 可见性同步 |
| MIX 单 MatMul epilogue：输出接近 `act(A*B)` 或接近 `act(Bias)` | Bias 漏加 / 重复加；MatMul C 未正确读回；bias offset 按全局 N 而不是 core 内 N 处理错误 | 明确 Bias 只在 MatMul 或 Vector epilogue 中处理一次；检查 `EnableBias(false/true)` 与 `SetBias`/Vector `Add` 是否互斥；核对 `offsetBias`、`curNOffset` 与 `nUse` |

---

## 二分调试（超 7 次或速查表无命中时启用）

1. **代码段二分**：把可疑计算段注释掉，用 `CopyIn → CopyOut` 直通跑通基线，再逐段恢复，定位首次破坏精度的段
2. **数值二分**：把输入改成已知中间结果，跳过前段验证后段
3. **Tiling 二分**：把 tileSize 改成 totalSize（单 tile）跑通后再开多 tile
4. **多核二分**：blockDim 强制改 1 跑通后再恢复多核
5. **临时 PipeBarrier**：在可疑同步点插 `PipeBarrier<PIPE_ALL>()`，能修就是同步问题（再改回 EnQue/DeQue）

---

## Printf / DumpTensor 调试

```cpp
// 标量打印（适合循环索引、tiling key）
AscendC::PRINTF("blockIdx=%d, tileIdx=%d, repeat=%d\n", GetBlockIdx(), tileIdx, repeat);

// 张量打印（适合中间结果对印）
AscendC::DumpTensor(tensor, /*desc=*/100, /*size=*/16);
```

**约束**：DumpTensor 性能开销大，仅在调试用例上启用，提交前删除。

---

## 退出条件

- 所有失败 case 的 MERE/MARE 都在 dtype 阈值内（CANN 社区标准：FLOAT32 ≤ 2^-13 / FLOAT16 ≤ 2^-10 / BFLOAT16 ≤ 2^-7 / HiFLOAT32 ≤ 2^-11 / FLOAT8 E4M3 ≤ 2^-3 / INT 精确）→ 退出，记录到 `dev_report.md`
- ≤ 99 轮迭代仍未通过 → 停止，把当前最小复现用例 + 已尝试方案 + 残余偏差写入 `dev_report.md`，提示用户人工介入
