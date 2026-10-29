# Phase 6/7 交付收束协议

> 适用：`op-dev` 的 Phase 6、Phase 7，以及最终交付文件生成。
>
> 这份文档只管收尾，不重复前置的设计、代码生成或测试细节。

## Phase 6：官网基线判定与可选性能对比

1. **先判定官网对应关系**：根据 `operator_definition.md` / `design_plan.md` 判断自定义算子是否有单一官网高级 API 对应。
2. **无对应就跳过**：若官网无对应算子，`development_record.md` 记为“官网无对应算子”，Phase 6 状态标记为 `SKIPPED`，不创建官方基线工程，不采集 `output/profiling_official/`，直接进入 Phase 7。
3. **模板缺失也跳过**：若官网有对应算子，但 `../assets/official_baseline_templates/<OpName>/` 不存在，状态标记为 `SKIPPED_TEMPLATE_MISSING`，记录原因后直接进入 Phase 7。
4. **有对应且模板存在才对比**：创建 `<OpName>_OfficialBaseline/`，编译、运行、采集 `msprof op`，生成 `output/official_perf.json`、`output/profiling_official/` 和 `output/official_baseline_report.md`，并回填 `development_record.md` 的官方基线对比字段。
5. **只比较一次最终结果**：官方性能与自定义最终性能都只取最终一次通过的结果，不写中间迭代数据。
6. **跳过不阻塞交付**：`SKIPPED` / `SKIPPED_TEMPLATE_MISSING` 是 Phase 6 的合法完成状态；这两种场景不得强制生成官方 baseline 产物，也不得阻塞 Phase 7。

### 常见官网对应表

| 自定义算子 | 官网 API | API 签名要点 |
|---|---|---|
| Add | `aclnnAdd` | `self, other, alpha, out` |
| Mul | `aclnnMul` | `self, other, out` |
| Sub | `aclnnSub` | `self, other, out` |
| Div | `aclnnDiv` | `self, other, out` |
| Softmax | `aclnnSoftmax` | `self, dim, out` |
| Relu | `aclnnRelu` | `self, out` |
| Gelu | `aclnnGelu` | `self, out` |
| ReduceSum | `aclnnReduceSum` | `self, dim, keepdims, out` |
| ReduceMax | `aclnnReduceMax` | `self, dim, keepdims, out` |

表外算子按语义判定。融合算子、自定义组合算子、无单一高级 API 可对应的算子，默认走 `SKIPPED`。

### Phase 6 输出

- 有对应且模板存在：`output/official_perf.json`、`output/official_baseline_report.md`、`output/profiling_official/`、`development_record.md` 官方基线对比段
- 无对应或模板缺失：只更新 `development_record.md` 的 Phase 6 状态与原因，不强制生成官方基线产物
- 所有分支都必须写 1 行 `Phase 6` 状态摘要

## Phase 7：用户指导手册生成

1. 读取 `../assets/user_guide_template.md`，按当前真实路径生成 `$OP_DIR/user_guide.md`。
2. `user_guide.md` 的正文、标题、表格说明必须使用中文；二级及以下章节标题必须带数字序号；命令、路径、API 名、JSON key、dtype、shape、PASS/FAIL 等技术标识保持原样，必要时补中文解释。
3. 必须写清楚：
   - 算子编译方法
   - 算子安装方法
   - 测试脚本位置
   - 如何判断测试正常
   - 如何修改 shape / dtype / case
   - 当前目录下主要文件和目录的分类表
4. 分类表只列最终交付文件和目录，不得列出 Phase 5 临时回退目录 `op_host.baseline` / `op_kernel.baseline`；若这两个目录仍存在，必须先回到 Phase 5 收尾清理。
5. 生成或刷新 `user_guide.md` 前必须在当前 `$OP_DIR` 执行一致性扫描，防止公式、API 路径、性能采集方式、测试 golden 或占位符残留旧描述；命中后人工判定，发现 stale 内容必须先修正：

```bash
rg -n "Tanh shared tmp|tanhTmp|old_api|TODO|NotImplemented|{{" "$OP_DIR"
```

6. 所有命令都要能直接复制执行，路径必须是真实路径，不要保留旧统一包名说明。

## 最终交付

Phase 6 完成后，直接进入 Phase 7 生成 `$OP_DIR/user_guide.md`；不再生成额外收尾文档。

生成 `user_guide.md` 前必须执行最终交付闸：

1. 读取 `$OP_DIR/<OpName>_AclNNInvocation/output/comparison_report.json`
2. 确认 `all_passed=true` 且 `pass_count == total_count`
3. 确认不存在 `status=INCOMPLETE` 或 `status=BLOCKED` 的 `$OP_DIR/.opdev_checkpoint`
4. 确认 `$OP_DIR/optimization_report.md` 存在，证明 Phase 5 已执行完成
5. 确认 `development_record.md` 已记录 Phase 6 状态（`DONE` / `SKIPPED` / `SKIPPED_TEMPLATE_MISSING`）
6. 确认 `$OP_DIR/<OpName>/op_host.baseline` 和 `$OP_DIR/<OpName>/op_kernel.baseline` 不存在；存在则说明 Phase 5 未完成最终清理，必须先执行 Phase 5 Step 7.3
7. 确认 Phase 7 一致性扫描未命中 stale 实现描述、旧 API、旧公式、旧 golden 说明或未替换占位符；命中时必须先修正相关文件再继续
8. 任一不满足时，不得生成或刷新 `user_guide.md`，必须回到对应 Phase（精度回 Phase 4，优化报告缺失或 baseline 未清理回 Phase 5，Phase 6 状态缺失回 Phase 6，stale 文档回对应产物修正）

## 最终交付文件

- `$OP_DIR/user_guide.md`
- `$OP_DIR/development_record.md`
- `$OP_DIR/dev_report.md`
- `$OP_DIR/test_report.md`
- `$OP_DIR/optimization_report.md`
- `$OP_DIR/output/official_perf.json`（仅当官网有对应算子时）
- `$OP_DIR/output/official_baseline_report.md`（仅当官网有对应算子时）
- `$OP_DIR/output/profiling_official/`（仅当官网有对应算子时）

## 收尾约束

- Phase 6 / 7 都是内部交付步骤，不得要求用户手动确认“是否继续”。
- 最终回复必须列出 Phase 0-7 的状态摘要；Phase 6 即使为 `SKIPPED` / `SKIPPED_TEMPLATE_MISSING`，也必须作为“已执行判定”展示，不得从摘要中消失。
- 若本轮产生可泛化知识，优先沉淀到对应 shared 文档或 `op-perf` 私有参考中。
- 一次性、仅本算子适用的问题不要写进 shared/。
