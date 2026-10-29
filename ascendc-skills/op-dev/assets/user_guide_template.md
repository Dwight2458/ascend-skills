# {{OpName}} 算子用户指导手册

本文档面向算子使用者，生成位置固定为 `$OP_DIR/user_guide.md`。生成时必须把占位符替换为当前算子的真实路径、真实包名、真实测试工程和真实报告路径。

## 生成要求

- 仅当 `comparison_report.json` 满足 `all_passed=true` 且 `pass_count == total_count`，并且不存在 `status=INCOMPLETE` 或 `status=BLOCKED` 的 `.opdev_checkpoint` 时，才允许生成本文档。
- 正文、章节标题、说明文字、表格说明必须使用中文；二级及以下章节标题必须带数字序号（如 `## 1. 算子编译方法`、`### 1.1 环境准备`）；命令、路径、API 名、JSON key、dtype、shape、PASS/FAIL 等技术标识保持原样，必要时补中文解释。
- 必须使用当前算子的实际名称：`{{OpName}}` / `{{op_snake}}`。
- 必须使用当前算子的实际工作目录：`{{OP_DIR}}`。
- 必须使用当前实际 run 包路径；通过 `find "$OP_DIR/{{OpName}}/build_out" -maxdepth 1 -type f -name "{{op_snake}}_opp_*.run"` 获取。
- 不要写旧统一包名相关检查或说明。
- 命令必须可直接复制执行。
- 文件分类表必须基于当前 `$OP_DIR` 下实际存在的文件和目录，不要列不存在的产物。

## 必须包含的章节

### 1. 算子编译方法

内容必须包含：

- 进入算子工程目录：`cd {{OP_DIR}}/{{OpName}}`
- 加载 CANN 环境：优先使用 `$WORKDIR/ascend_set_env.path` 中记录的 `set_env.sh` 路径。
- 编译命令：`bash build.sh`
- 编译成功判断：实际 run 包存在，例如 `ls -l {{RUN_PACKAGE}}`。

### 2. 算子安装方法

内容必须包含：

- 进入算子工程目录。
- 加载 CANN 环境。
- 安装命令：`bash {{RUN_PACKAGE_RELATIVE_TO_OP_PROJECT}}`，或使用绝对路径。
- 安装成功判断：日志末尾出现 `SUCCESS`。
- 安装产物验证：检查自定义 `op_api/include/aclnn_*.h`、`op_api/lib/libcust_opapi.so`、`op_impl/ai_core/tbe/kernel/<soc_path>/<op_snake>/*`。
- 运行时 `LD_LIBRARY_PATH` 设置方法。

### 3. 测试脚本、正常判断、测试参数修改

内容必须包含：

- 测试工程目录：`{{OP_DIR}}/{{OpName}}_AclNNInvocation`
- 一键测试脚本：`{{OP_DIR}}/{{OpName}}_AclNNInvocation/run.sh`
- 测试配置文件：`{{OP_DIR}}/{{OpName}}_AclNNInvocation/scripts/test_config.json`
- 测试编排脚本：`{{OP_DIR}}/{{OpName}}_AclNNInvocation/scripts/run_tests.py`
- 执行测试命令：`cd {{OP_DIR}}/{{OpName}}_AclNNInvocation && bash run.sh`
- 正常判断：
  - 终端出现 `INFO: ALL TESTS PASSED!`
  - `output/comparison_report.json` 存在
  - `comparison_report.json` 中 `all_passed=true` 且 `pass_count == total_count`
- 如何修改测试参数：
  - 修改 `scripts/test_config.json` 的 `cases`
  - 说明 `id`、`shape`、`dtype`、`label`
  - 说明支持 dtype 来自当前 `test_config.json`
  - 说明修改后重新执行 `bash run.sh`
- 如需改变输入分布或 golden，说明修改 `scripts/run_tests.py` 的 `make_input()` / `reference_impl()`。

### 4. 当前文件夹分类说明表

用 Markdown 表格列出当前 `$OP_DIR` 下的主要文件和目录，至少包含：

| 路径 | 分类 | 说明 |
|------|------|------|
| `{{OpName}}/` | 算子工程 | msopgen/AscendC 算子源码工程 |
| `{{OpName}}/op_host/` | Host 侧代码 | tiling、shape/dtype 推导、算子注册 |
| `{{OpName}}/op_kernel/` | Kernel 侧代码 | AscendC device 侧计算实现 |
| `{{OpName}}/build_out/` | 编译产物 | run 包、op_api、kernel 二进制等 |
| `{{OpName}}_AclNNInvocation/` | 测试工程 | AclNN 调用与精度测试工程 |
| `{{OpName}}_AclNNInvocation/scripts/test_config.json` | 测试参数 | case、shape、dtype 配置 |
| `{{OpName}}_AclNNInvocation/output/comparison_report.json` | 精度报告 | 所有 case 精度结果 |
| `{{OpName}}_AclNNInvocation/output/perf_report.json` | 性能报告 | msprof op Task Duration 汇总 |

若某个文件不存在，不要列入表格；若存在额外最终交付物，如 `optimization_report.md`、`official_baseline_report.md`，也应加入表格。
