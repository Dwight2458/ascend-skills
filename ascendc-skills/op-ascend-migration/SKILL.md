---
name: op-ascend-migration
description: AscendC 算子代际迁移技能。用于迁移或审查 AscendC/CANN 自定义算子的硬件代际支持，尤其是为已有 Ascend910B/A2/arch22/arch35 算子新增 Ascend310P 或 A5/Ascend950 支持，检查 Host AddConfig 与 opFile 路由、dtype 支持、构建 SoC 清单、DataCopyPad 兼容、A5 SIMD Reg/SIMT、Cube C310 通路、CV 流水、低比特和性能验证。
---

# AscendC 算子代际迁移

## 概览

使用本技能在不破坏源代际路径的前提下，把 AscendC 算子迁移到目标硬件代际。保持主上下文轻量：先扫描算子，选择代际路线，只加载对应 reference，再修改、验证并报告证据。

## 第一步

在算子仓库根目录运行静态扫描器：

```bash
OP_ASCEND_MIGRATION_SKILL_DIR="<op-ascend-migration-skill-dir>"
python3 "$OP_ASCEND_MIGRATION_SKILL_DIR/scripts/scan_ascendc_migration.py" --target .
```

`OP_ASCEND_MIGRATION_SKILL_DIR` 必须按本 skill 的实际安装位置解析（即包含本 `SKILL.md` 的目录），不能依赖 shell 当前目录。需要给其他脚本或报告消费时使用 `--json`。

然后只阅读扫描器标出的相关文件，不要一次性加载整个仓库。没有扫描器时优先使用这些搜索：

```bash
rg -n 'AddConfig|OpAICoreConfig|ExtendCfgInfo|opFile.value|SUPPORT_COMPUTE_UNIT|ASCEND_SOC_UNITS|ascend310p|ascend950|Ascend950|ascend910b|ascend910_95|DT_BF16|DT_FLOAT16|DT_FLOAT|binary_mode_flag' .
find . -path '*/op_host/config/ascend310p/*' -type f
rg -n 'DataCopyPad|DataCopyExtParams|DataCopyPadExtParams|DataCopy\(|GetValue|SetValue|HardEvent|PipeBarrier' op_kernel
rg -n '__CCE_AICORE__|__NPU_ARCH__|arch22|arch35|dav-3510|ascend910b|ascend910_93|ascend910_95|ascend310p|ascend950|Ascend950|simplified_key|runtime_kb|tilingKey|tiling_key' op_kernel op_host CMakeLists.txt build.sh tests cmake
rg -n '__simd_vf__|__simt_vf__|asc_vf_call|AscendC::Reg::|FixpipeParamsC310|LoadData2DParamsV2|dualDstCtl|Dn2NzParams|LoadDataWithSparse|MmadWithSparse|int4b_t|fp4|fp8|mx_fp|hifloat8' op_kernel op_host
```

## 路线选择

每次任务只选择一条路线：

- **910B/A2 到 310P**：读取 `references/910b-to-310p.md`。只有在非对齐或 padding 语义确实需要时，才把 `assets/ascend310p_datacopy_compat.h.tpl` 作为起点，并按算子输出布局改写尾块逻辑。
- **910B/A2 到 A5/Ascend950**：读取 `references/910b-to-950.md`。聚焦 `ascend950` Host/构建路由、`arch35`/`__NPU_ARCH__ == 3510` kernel、Vector 的 SIMD Reg/SIMT 改造、Cube C310 新通路、CV 流水、低比特和性能验证。不要套用 310P 的 DataCopyPad 兼容规则。
- **其他代际组合**：先做聚焦审查。确认源 SoC、目标 SoC、Host 配置差异、kernel 编译宏、搬运 API 差异、dtype 差异和可参考 PR，再开始修改。

## 工作流

1. 建立基线：当前支持的 SoC、kernel 文件、dtype 矩阵、可选输入、tiling key、构建脚本和测试。
2. 加载所选路线的 reference，并把修改限制在该迁移范围内。除非用户明确要求删除，否则保留源代际路径。
3. 先改 Host 注册，再查构建和测试 SoC 路由，再改 kernel 代际分支，最后处理测试和报告。构建侧重点看 `SUPPORT_COMPUTE_UNIT`、`ASCEND_SOC_UNITS`、`test_soc_config.yaml`、`get_soc_version.py`、目标 SoC 的 `op_host/config/*` 和按 SoC/arch 分目录的源文件路由。A5/950 重点查 `ascend950`、`Ascend950`、`arch35`、`dav-3510`、`__NPU_ARCH__ == 3510`。
4. 把每个搬运兼容改动都当成契约审查：源 stride、目标 stride、32B 对齐、padding 是否被读取、UB 到 GM 尾块是否安全，都要有理由。
5. 按用户允许的范围验证：静态扫描、可用时编译、可用时跑单测或 AclNN 精度测试，正确性通过后才做设备 profiling。若用户限定“只修改不编译”，只做静态检查并明确说明跳过编译/运行验证。
6. 报告改了什么、支持什么、哪些能力故意不支持、哪些仍需目标设备验证。

## 不变量

- 不要为了让目标代际编译通过而删除或削弱源代际路径。
- 不要从源代际盲目复制 dtype、format、tiling key 或 `opFile.value`；只有目标 kernel 已实现并能验证时才声明。
- 不要凭空生成 binary 配置、`simplified_key` 或 `runtime_kb` 调优数据；没有同算子同 SoC 先例或调优证据时只能标记为缺口。
- 没有目标代际编译和精度证据时，不要声称迁移完成。硬件不可用时只能说完成静态迁移或静态审查。
- 不要把 32B 对齐当成可以扩大逻辑输出写回范围。UB 到 GM 写回不能覆盖相邻逻辑输出。
- 报告必须基于证据：命令、改动文件、替换点数量、不支持能力和残余风险。

## 资源

- `scripts/scan_ascendc_migration.py`：扫描 Host、构建和 kernel 中与代际迁移相关的模式。
- `references/910b-to-310p.md`：已按 PR87 和 `ops-transformer` 实仓样例校验的 910B/A2/arch22/arch35 到 Ascend310P 迁移路线。
- `references/910b-to-950.md`：910B/A2 到 A5/Ascend950 迁移路线，覆盖 Vector SIMD Reg/SIMT、Cube C310 通路、低比特、CV 流水和性能验证。
- `assets/ascend310p_datacopy_compat.h.tpl`：310P DataCopy 兼容骨架，只在非对齐或 padding 语义需要时复制到算子公共 kernel 头文件。

## 完成标准

实现类任务结束时输出简短迁移报告。包含改动文件、目标 SoC 注册、支持 dtype、构建/测试命令与结果。310P 路线报告 `DataCopyPad` 替换状态、尾块对齐风险；A5/950 路线报告 Vector SIMD Reg/SIMT 选择、Cube 通路变化、CV 同步/流水、低比特能力和目标设备验证缺口。
