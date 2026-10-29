# 测试用例矩阵设计

> `op-design` 生成 test-cases.md、`op-test-gen` 生成测试工程时使用。先按公式估算最低用例数，再参考下面对应算子类型的示例。

---

## 目录

- 用例规模公式
- 归一化类示例
- 逐元素类示例
- 归约类示例
- 自定义算子的 case 推导步骤

## 用例规模公式（最低保证 ≥ 30 case）

```
最少 case 数 = SHAPE_BUCKETS × DTYPE_VARIANTS × ATTR_VARIANTS × BOUNDARY_CASES
```

- **SHAPE_BUCKETS ≥ 5**：tiny / small / medium / large / xlarge（对应 UB 占用 < 1KB / < 10KB / < 100KB / 接近 192KB / 触发多 tile）
- **DTYPE_VARIANTS = SUPPORTED_DTYPES 全集**（fp32 / fp16 / bf16 / int 等，按算子 JSON 实际声明）
- **ATTR_VARIANTS ≥ 2**：默认值 + 1 个非默认值（每个属性各算 1 维，乘积可能爆炸时只取关键属性的笛卡尔积）
- **BOUNDARY_CASES ≥ 4**：非对齐 shape / 非 2 的幂 / 单核任务量 < blockDim / 单 tile 处理量 = repeatTime 上限（约束 #8）

**附加覆盖要求**：
- 所有 `tiling_key` 分支必须至少各有 1 个 case
- 涉及 Compare / ArgMax / ArgMin → 至少 1 个 256B 非对齐 case（约束 #9）
- 涉及 FP16 / BF16 → 至少 1 个数值范围接近 dtype 上下界的 case（验证 #11）

---

## 示例 1：归一化类（RMSNorm）— 20 cases

属性维度：`weight=T/F`、`bias=T/F`、`eps=1e-5/1e-6/1e-7`

```
Case  0: rows=1,   hidden=64,   weight=T, bias=T, eps=1e-5  (tiny)
Case  1: rows=4,   hidden=128,  weight=T, bias=T, eps=1e-5  (small baseline)
Case  2: rows=16,  hidden=256,  weight=T, bias=T, eps=1e-5  (medium)
Case  3: rows=32,  hidden=512,  weight=T, bias=F, eps=1e-6  (no bias)
Case  4: rows=64,  hidden=1024, weight=F, bias=F, eps=1e-5  (no weight/bias)
Case  5: rows=8,   hidden=4096, weight=T, bias=T, eps=1e-5  (large hidden)
Case  6: rows=64,  hidden=4096, weight=T, bias=T, eps=1e-5  (stress test)
Case  7: rows=7,   hidden=100,  weight=T, bias=T, eps=1e-5  (non-aligned)
Case  8: rows=1,   hidden=16,   weight=T, bias=T, eps=1e-5  (tiny hidden)
Case  9: rows=13,  hidden=333,  weight=T, bias=T, eps=1e-5  (non-power-of-2)
Case 10: rows=4,   hidden=128,  weight=T, bias=F, eps=1e-5  (weight only, small)
Case 11: rows=16,  hidden=256,  weight=F, bias=T, eps=1e-5  (bias only, medium)
Case 12: rows=32,  hidden=512,  weight=F, bias=F, eps=1e-5  (none, large)
Case 13: rows=8,   hidden=4096, weight=T, bias=F, eps=1e-6  (large, no bias)
Case 14: rows=4,   hidden=128,  weight=F, bias=T, eps=1e-5  (bias only, small)
Case 15: rows=128, hidden=256,  weight=T, bias=T, eps=1e-5  (many rows)
Case 16: rows=3,   hidden=64,   weight=T, bias=T, eps=1e-5  (rows % cores != 0)
Case 17: rows=1,   hidden=8192, weight=T, bias=T, eps=1e-5  (single row, huge)
Case 18: rows=32,  hidden=2048, weight=T, bias=T, eps=1e-7  (small eps)
Case 19: rows=16,  hidden=768,  weight=T, bias=T, eps=1e-5  (non-power-of-2 common)
```

---

## 示例 2：逐元素类（Add / Mul / Sub）— 18 cases

属性维度：dtype（fp16 / fp32 / bf16）、broadcast（无 / 有）、shape 维度（1D / 2D / 4D）

```
Case  0: shape=[64],              dtype=fp32, broadcast=N  (1D tiny)
Case  1: shape=[1024],            dtype=fp32, broadcast=N  (1D small)
Case  2: shape=[8, 1024],         dtype=fp32, broadcast=N  (2D medium)
Case  3: shape=[32, 4096],        dtype=fp32, broadcast=N  (2D large)
Case  4: shape=[2, 4, 16, 1024],  dtype=fp32, broadcast=N  (4D BNSD)
Case  5: shape=[64],              dtype=fp16, broadcast=N  (fp16 tiny)
Case  6: shape=[1024],            dtype=fp16, broadcast=N  (fp16 small)
Case  7: shape=[32, 4096],        dtype=fp16, broadcast=N  (fp16 large, 验 #11)
Case  8: shape=[1024],            dtype=bf16, broadcast=N  (bf16 small)
Case  9: shape=[8, 1024],         dtype=bf16, broadcast=N  (bf16 medium)
Case 10: shape=[7],               dtype=fp32, broadcast=N  (非对齐 1D)
Case 11: shape=[3, 100],          dtype=fp32, broadcast=N  (非对齐 2D)
Case 12: shape=[8, 1024]+[1024],  dtype=fp32, broadcast=Y  (Bcast 1D→2D)
Case 13: shape=[8, 1024]+[8, 1],  dtype=fp32, broadcast=Y  (Bcast 列→2D)
Case 14: shape=[1, 1024],         dtype=fp32, broadcast=N  (单行)
Case 15: shape=[65536],           dtype=fp32, broadcast=N  (超 repeatTime 上限，验 #8)
Case 16: shape=[1024],            dtype=fp16, value~65000 (验 fp16 上界溢出)
Case 17: shape=[1024],            dtype=fp16, value~6e-5  (验 fp16 下界精度)
```

---

## 示例 3：归约类（ReduceSum / ReduceMax / ArgMax）— 16 cases

属性维度：reduce 轴（last / first / all）、keepdim（T / F）、dtype

```
Case  0: shape=[1024],            axis=last,  dtype=fp32, keepdim=F  (tiny baseline)
Case  1: shape=[8, 1024],         axis=last,  dtype=fp32, keepdim=F  (2D last)
Case  2: shape=[8, 1024],         axis=last,  dtype=fp32, keepdim=T  (keepdim)
Case  3: shape=[1024, 8],         axis=first, dtype=fp32, keepdim=F  (2D first)
Case  4: shape=[2, 4, 1024],      axis=last,  dtype=fp32, keepdim=F  (3D)
Case  5: shape=[8, 1024],         axis=all,   dtype=fp32, keepdim=F  (全归约)
Case  6: shape=[8, 1024],         axis=last,  dtype=fp16, keepdim=F  (fp16, 验 #11)
Case  7: shape=[8, 1024],         axis=last,  dtype=bf16, keepdim=F  (bf16, 验 #11)
Case  8: shape=[64, 4096],        axis=last,  dtype=fp32, keepdim=F  (large)
Case  9: shape=[7, 100],          axis=last,  dtype=fp32, keepdim=F  (非对齐)
Case 10: shape=[8, 256],          axis=last,  dtype=fp32, keepdim=F  (256B 边界, 验 #9)
Case 11: shape=[8, 255],          axis=last,  dtype=fp32, keepdim=F  (255B 非对齐, 验 #9)
Case 12: shape=[1, 8192],         axis=last,  dtype=fp32, keepdim=F  (单行大向量)
Case 13: shape=[128, 1],          axis=last,  dtype=fp32, keepdim=F  (单元素 reduce)
Case 14: shape=[8, 1024],         axis=last,  dtype=fp16, value=极大 (Sum 溢出测试)
Case 15: shape=[8, 1024],         axis=last,  dtype=fp16, value~0   (求和接近 0 测试)
```

---

## 自定义算子的 case 推导步骤

1. 读 `[OpName].json` 列出所有 inputs / outputs / attrs
2. 列出 SHAPE_BUCKETS（≥ 5 档，覆盖 UB 占用从 < 1KB 到接近 192KB）
3. 列出 DTYPE_VARIANTS（按 JSON 声明，FP16/BF16 必须含数值边界 case）
4. 列出 ATTR_VARIANTS（属性默认值 + 关键非默认）
5. 列出 BOUNDARY_CASES（非对齐 / 非 2 幂 / 单核任务量 = 1 / repeatTime 边界 / 256B 边界）
6. 对照 `hard-constraints.md` #8 #9 #11，确认每条都有专门覆盖 case
7. 估算总数，若 > 100 个，按"必测 + 抽样"分层（必测：每 tiling_key 1 个 + 每硬约束 1 个 + 每 dtype 1 个）
