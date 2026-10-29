# Codegen Review

Use this reference only in op-code-gen Step 7.

## 审查方法

切换视角：从"我是作者"切到"我是独立审查员第一次看到这段代码"。

对每一项约束，先假设代码有风险，再去找反驳证据。找不到反驳证据就是 FAIL。这样比从"假设安全"出发更能暴露隐藏风险。

每项要收集的 4 类证据（多多益善，一类都找不到 → FAIL）：

| 证据类型 | 怎么找 |
|---------|-------|
| 规范符合 | 对照 `hard-constraints.md` 或 `code_patterns.md` 对应条款，有没有落实 |
| 作用域内防御 | 该代码的当前函数 / 模块内，有没有显式的守卫（除零 if / 边界 check / nullptr 判断 / EnQue 配对等）|
| 调用链保障 | 调到的其他函数内部有没有已做处理（用 grep 或 LSP 追进去看）|
| 数据流可信 | 入参来源（硬编码 / tiling 预算 / 用户 shape / 外部输入）决定风险面 |

判定规则：
- 至少 2 类证据都表明"已防御" → PASS
- 只找到 1 类 → WEAK PASS（要补证据或加防御）
- 一类都找不到 → FAIL

产出 `$WORKDIR/op_<op_snake>/codegen_review.md`。每项除 PASS / FAIL / WEAK 外，必须附证据（代码行号、grep 结果、被调函数实现片段等）。

## 模板

```markdown
# <OpName> 代码生成自检

## 硬约束 #1 文件命名
- [ ] PASS/FAIL：<证据，如文件清单>

## 硬约束 #3 矩阵乘法
- [ ] PASS/FAIL：若非矩阵算子标 N/A，否则列出 `matmul::Matmul` 实例化位置

## 硬约束 #4 Kernel 标量循环
- [ ] PASS/FAIL：`grep -rn "for.*GetValue\|for.*SetValue" op_kernel/` 结果

## 硬约束 #6 多核并行
- [ ] PASS/FAIL：`SetBlockDim` 参数表达式（必须含 `GetCoreNumAiv/Aic()`）

## 硬约束 #7 API 黑名单
- [ ] PASS/FAIL：`grep -rn "SetValue\|GetValue\|DataCopy(" .` 审查

## 硬约束 #S8 RepeatTime <= 255
- [ ] PASS/FAIL：高阶 API 调用点列表 + 每处 repeat 取值

## 硬约束 #S9 Compare 256B 对齐
- [ ] PASS/FAIL：若用 Compare/ArgMax/ArgMin 列出源地址与长度对齐方式

## 硬约束 #S10 EnQue/DeQue 配对
- [ ] PASS/FAIL：`grep -n "DataCopy\|EnQue\|DeQue"` 配对审查结论

## 硬约束 #S11 FP16/BF16 升 FP32
- [ ] PASS/FAIL：若含低精度归约/倒数/Rsqrt/Exp 列出 Cast 位置

## 硬约束 #S12 入口 / SetTilingKey 一致性
- [ ] PASS/FAIL：标准 TPL 路径 3 件套齐全；或 Cube sample-style raw tiling struct + `REGISTER_TILING_DEFAULT` 路径齐全
- [ ] PASS/FAIL：所有 `SetTilingKey(v)` 与 TPL entry 或 kernel `TILING_KEY_IS(v)` 匹配

## 硬约束 #S13 TBuf / TQue 初始化完整性
- [ ] PASS/FAIL：列出所有 `TBuf.Get<T>()` / `TQue.AllocTensor<T>()` 使用点和对应 `InitBuffer` 位置
- [ ] PASS/FAIL：`InitBuffer` 分配大小覆盖最大访问范围，并计入 UB 预算
- [ ] PASS/FAIL：条件初始化和条件使用一致；若有条件初始化，列出 early return / guard 证据
- [ ] PASS/FAIL：`python3 "$OP_DEV_SKILL_DIR/shared/scripts/check_ascendc_buffer_lifecycle.py" op_kernel` 输出摘要

## 硬约束 #S14 API 临时空间预留
- [ ] PASS/FAIL/N/A：Reduce / Transpose / Gather 等 API 的 tmpBuffer / offset buffer 已按 `api_best_practices.md` 和官方文档预留；若未使用相关 API 标 N/A

## Vector row-batch / side-input resident
- [ ] PASS/FAIL/N/A：若 `rowBatchMerge=yes`，列出 `rowBatchRows`、`rowBatchUbBytes`、CopyIn `DataCopyPad.blockCount`、UB stride、Reduce `count` 和 CopyOut 输出布局的代码证据
- [ ] PASS/FAIL/N/A：若单行搬运 `< minDmaBytes` 但未合并，列出 `rowBatchMerge=no` 的原因和收益权衡
- [ ] PASS/FAIL/N/A：若 `sideInputResident=yes`，列出常驻输入、bytes、生命周期、每 core GM 读取次数和复用位置
- [ ] PASS/FAIL/N/A：若调整 padding/stride 规避 UB bank conflict，列出有效长度与对齐长度仍分离的证据

## API 约束证据表
| API family | 代码命中 | 已检查章节 | 已检查约束 | 代码证据 | 结论 |
|---|---|---|---|---|---|
| TBuf/TQue | - | `api_best_practices.md` §4/§13.3 | InitBuffer / bytes / 条件路径 | - | PASS/FAIL/N/A |
| DataCopyPad/Pipeline | - | `api_best_practices.md` §3/§5/§13.4/§13.5 | 非对齐搬运 / EnQue-DeQue | - | PASS/FAIL/N/A |

## 静态检查表
- [ ] Host 侧全项 PASS（Step 6）
- [ ] Kernel 侧全项 PASS（Step 6，含 TBuf/TQue 初始化与 API 临时空间）
- [ ] 向量切分字段一致性 PASS 或 N/A

## 结论
- 全部 PASS / 最多少量 WEAK PASS 且已补证据 → 进入 op-test-gen
- 任一 FAIL → 修复代码，回到 Step 6-7 重新自检
- WEAK PASS 累计 >= 3 项 → 视为整体证据不足，按 FAIL 处理（写进 dev_report.md）
```
