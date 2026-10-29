# Vector Host Kernel Template

这份模板基于样例：

- `samples/operator/ascendc/0_introduction/1_add_frameworklaunch/CustomOp`

目标不是原样复制 `AddCustom`，而是把它整理为 `op-code-gen` 可重复消费的 `op_host` / `op_kernel` 代码模板。

当前版本的默认落点是：

- 二元逐元素 Vector 算子模板
- 固定 I/O 名称：`x`、`y`、`z`
- 固定 host 推导：`z.shape = x.shape`，`z.dtype = x.dtype`
- 固定 kernel 主骨架：`Init / Process / CopyIn / Compute / CopyOut`

但它的定位不是“只允许二元逐元素”。更准确地说：

- 这是一套来自 `CustomOp` 的 vector 基线模板
- 二元逐元素只是默认实例，便于直接落 `Add` / `Sub` / `Mul`
- 其它 vector 算子也可以在这套骨架上按需求改造，而不是重新起一套完全不同的 host/kernel 模板

## 目录

- 放置位置
- 保留 / 删除规则
- 参数化范围
- 默认适用范围
- 生成约束
- 与现有 `op-code-gen` 的关系

## 1. 放置位置

模板资产放在：

- `../assets/vector_frameworklaunch_template/`

只保留两类目录：

- `op_host/`
- `op_kernel/`

原因：

- `msopgen` 已经负责生成工程骨架和编译框架
- 当前只需要固定 `CustomOp` 的 host/kernel 代码风格
- 这样不会让 skill 和 `msopgen` 的职责重叠

## 2. 保留 / 删除规则

从样例中保留：

- `op_host/add_custom.cpp`
- `op_host/add_custom_tiling.h`
- `op_kernel/add_custom.cpp`

从样例中删除：

- 顶层构建文件：`CMakeLists.txt`、`CMakePresets.json`、`build.sh`
- `cmake/`
- `framework/`
- `scripts/`
- `build_out/`
- 任意 `autogen/`
- 任意构建产物：`*.so`、`*.run`、`CMakeCache.txt`、`CMakeFiles/`、`__pycache__/`

保留/删除的核心原则：

- 只保留“可复用的 host/kernel 代码结构”
- 删除“带具体算子语义或构建副产物”的文件

## 3. 参数化范围

最小必要公共变量：

- `__OP_NAME_CAMEL__`：如 `AddCustom`
- `__OP_NAME_SNAKE__`：如 `add_custom`
- `__DTYPE_LIST__`：host 侧允许的 dtype 集合
- `__FORMAT_LIST__`：与 dtype 数量对齐的 format 集合
- `__AICORE_CONFIGS__`：按目标 SoC 列表展开的完整 `this->AICore().AddConfig(...);` 语句块
- `__VECTOR_OP_API__`：普通 dtype 路径使用的 AscendC API，如 `Add` / `Mul` / `Sub`
- `__INT8_COMPUTE_BODY__`：仅 int8 分支的 body

与上一版相比，已固定的部分：

- host 输入输出注册块
- infer shape / infer dtype
- kernel 参数列表
- GM 绑定
- queue / tmp buffer / global tensor 声明
- CopyIn / CopyOut 逻辑
- 正常 dtype 路径的 API 调用框架

## 4. 默认适用范围

这套模板优先服务于：

- 由 `msopgen` 先生成空工程后的 Vector 算子代码填充
- 二元逐元素算子，如 `Add` / `Sub` / `Mul` / `Max` 一类
- 以及其它可以复用 `CustomOp` 主干结构的 vector 算子
- 以 `Init / Process / CopyIn / Compute / CopyOut` 为主结构的 Vector kernel
- 使用大小核切分 + 双缓冲的场景

这套模板当前不直接承诺覆盖：

- 多输出、复杂 workspace、跨 AIC/AIV 的 MIX 算子
- 与设计阶段强绑定的具体 tiling 字段生成规则

第 4 点单独讨论前，当前模板只解决“host/kernel 代码怎么组织、哪些文件能复用、哪些字段要参数化”。默认骨架是二元逐元素，但不把其它 vector 算子排除在外。

## 5. 生成约束

渲染时遵守：

- 基于 `msopgen` 已生成好的 `<OpName>/op_host`、`<OpName>/op_kernel` 落文件
- 再根据 `template_manifest.json` 渲染参数化文件
- `template_manifest.json` 的 `output` 路径变量只允许 `${op_name_snake}`；文件内容占位符继续使用 `__XXX__`，不要混用路径变量
- 所有 `__XXX__` 占位符必须在输出前消除
- 若算子不是默认的二元逐元素形态，可以在本模板上重写 host I/O 注册、Infer 逻辑和 kernel `Compute` 段；不需要因此放弃整套模板
- host tiling 模板已经补了 `inputNum == 0`、`tileBlockNum == 0`、`uint64` 中间计算和 `uint32` 溢出检查，生成时不要删掉这些保护

可以把这套模板理解成两层：

- 第一层是默认基线：`CustomOp` 风格、大小核切分、双缓冲、`Init / Process / CopyIn / Compute / CopyOut`
- 第二层是按算子需求魔改：I/O 数量、Infer 规则、`Compute` 逻辑、dtype 集合、是否保留默认 `x/y -> z` 接口

执行建议：

- 能在默认基线上改出来的 vector 算子，就继续沿用这套模板
- 只有当 host/kernel 主结构本身已经不再适配时，才考虑切回别的生成路径

## 6. 与现有 `op-code-gen` 的关系

默认 Vector 生成仍可走原先 7 文件路径；只有在用户明确要求：

- 按 `CustomOp` 样例实现
- 按 `CustomOp` 的 host/kernel 风格实现

才切到这套模板；工程骨架仍由 `msopgen` 提供。切入后，是否保持默认二元逐元素形态，还是在其上继续魔改，由具体 vector 算子需求决定。
