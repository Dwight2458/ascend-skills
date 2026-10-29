# 迁移报告 — MIGRATION_REPORT.md

> 由 op-xframework-migrate 生成。**结构/集成层面校验已通过;数值正确性由用户在 NPU 环境跑测试脚本验证。**

## ⚠️ 前置条件 / Prerequisite(F11,若有则用户 `git apply` 之前先做)

> 删除此节如果本次迁移无任何前置条件;否则按需填写并保留在报告顶部。

- [ ] **Submodule 初始化**(若源依赖 submodule):
  ```bash
  TARGET_REPO="<target-repo-dir>"
  SUBMODULE_URL="<submodule-url>"
  SUBMODULE_PATH="<submodule-path>"
  git -C "$TARGET_REPO" submodule add "$SUBMODULE_URL" "$SUBMODULE_PATH"
  git -C "$TARGET_REPO" submodule update --init --recursive "$SUBMODULE_PATH"
  ```
- [ ] **CMake flag 打开**(若算子在 `#ifdef BUILD_<X>_MODULE` 块内):
  ```bash
  # 顶层 CMakeLists.txt 加 target_compile_definitions(host + device 双 set,见 target-vllm-ascend §④)
  # 或 build 时:cmake -DBUILD_<X>_MODULE=ON ...
  ```
- [ ] **外部头依赖准备**(如 catlass 等):列出具体文件 + 来源
- [ ] **特殊 SOC 排除**:本次算子若不支持 ascend950,确认顶层 CMakeLists.txt 的 `VLLM_ASCEND_CUSTOM_OP_EXCLUDE_ASCEND950` 已含本 cpp

> ★ 不做前置 → 用户 `git apply apply.patch` 后 build 会撞 cryptic `*.h not found` 或 `undefined reference`,排查成本高。

## 概要

| 项 | 值 |
|----|----|
| 路线 | AscendC/C++ / Triton Python |
| 方向 | sgl2vllm-ascend / vllm-ascend2sgl / vllm-triton2sglang-runtime / sglang-runtime2vllm-triton |
| 源仓 | `<source_repo_path_or_url>` |
| 源版本 | `<source_ref>` |
| 源 SHA | `<source_sha>` |
| 目标仓 | `<target_repo_path_or_url>` |
| 目标版本 | `<target_ref>` |
| 目标 SHA | `<target_sha>` |
| 迁移算子数 | N(✅ x / ⚠️ y / ❌ z) |
| 生成时间 | YYYY-MM-DD |

## 逐算子

### <op_name> — ✅ / ⚠️ / ❌

- **净新校验**:目标 ref 上未找到该算子 ✅ / 已存在(out-of-scope)❌
- **名字映射**(4 名):目录 `<dir>` / schema `<schema_name>` / impl `<fn_name>` / kernel entries `<entry1>,<entry2>...`
- **应用规则**:
  - namespace:`<from>` → `<to>`
  - include 映射:`<a>` → `<b>`(列全部)
  - kernel 启动:追加/删除 `{op}_impl`(per entry);`OpCommand` ↔ `EXEC_KERNEL_CMD`
  - op_host 形态:拆 / 合
  - schema 可变标注:保留源的语义(`Tensor(a!)` / `Tensor!` / plain)
- **拉入的共享头**:`_shared/...`(去重后);或"目标已具备,无需搬"
- **生成文件**:
  - 源码:`<op>/op_kernel/...`、`<op>/op_host/...`、(→vllm-ascend)`<op>_torch_adpt.h`
  - patch:`patches/<注册文件>.patch`、`patches/<声明头>.patch`、(→vllm-ascend)`patches/torch_binding_meta.cpp.patch`、`patches/CMakeLists.txt.patch`(→vllm-ascend 顶层 / →sgl csrc)
  - schema:`schemas/<op>.txt`
  - **测试脚本:`tests/test_<schema_name>.py`**
- **免 NPU 校验**:
  - 配对样本对拍(若两边都有):计算主体 0 差异 ✅ / N 行差异 ❌
  - 静态自检:namespace 一致 ✅ | schema↔签名一致 ✅ | include 已映射 ✅ | (→vllm-ascend)meta 已写+注册 ✅ | (→sgl)CMake 已登记 ✅
  - `git apply --check --3way apply.patch`(对目标 ref):通过 ✅ / 冲突 ❌
- **⚠️ 待 NPU 复核风险点**(测试脚本应覆盖):
  - [ ] `{op}_impl` 裸指针顺序 ↔ `EXEC_KERNEL_CMD` Tensor 顺序是否一致
  - [ ] workspace / tiling 指针是否齐全
  - [ ] schema 入参/输出 arity 与适配函数签名是否对齐
  - [ ] optional 入参兜底(→vllm-ascend 的 `at::empty({1})`)；测试脚本已递归 clone kwargs，源调用不会污染 target 输入
  - [ ] **多 dtype dispatch**:每个 dtype 都路由到正确 kernel entry
  - [ ] in-place 语义(若 schema 含 `Tensor!`):输出 tensor 真被原地写
  - [ ] (→vllm-ascend)meta 输出 shape 推导是否正确
- **blocker**(如有):如某框架基础设施头在目标侧无等价物。

## 用户后续步骤(NPU 环境, AscendC/C++ 路线)

```bash
# 1) 在独立 worktree 应用到目标 SHA,不要污染用户已有 checkout
TARGET_REPO="<target-repo-dir>"
TARGET_SHA="<target-sha>"
XMIG_OUT="<xmig-output-dir>"
XMIG_APPLY_WT="${TMPDIR:-/tmp}/xmig_apply_${TARGET_SHA:0:12}"
git -C "$TARGET_REPO" worktree add -d "$XMIG_APPLY_WT" "$TARGET_SHA"
git -C "$XMIG_APPLY_WT" apply --3way "$XMIG_OUT/apply.patch"   # apply.patch 已包含新算子源码 + 共享文件 patch
cd "$XMIG_APPLY_WT"
cp "$XMIG_OUT/tests/test_<schema_name>.py" tests/ut/ops/   # vllm-ascend
#  或 cp "$XMIG_OUT/tests/test_<schema_name>.py" tests/    # sgl-kernel-npu

# 2) 编译
# vllm-ascend(kernel-direct 算子):不要走 aclnn .run 安装脚本
cmake --build build/temp.<platform>/ --target vllm_ascend_C -j 16
cmake --build build/temp.<platform>/ --target vllm_ascend_kernels -j 16
# sgl-kernel-npu:
# bash build.sh -a kernels

# 3) 跑测试脚本(NPU 上同时装好源框架以做 oracle)
pytest tests/ut/ops/test_<schema_name>.py -v

# 4) 全绿 → 通过后开 PR;在 Ascend-ops/upstream/pr_tracker.yaml 登记
```

**期望结果**:`pytest` 全绿 = 迁移可交付。任何 ❌ → 回看上面风险点对照排查,或在 MIGRATION_REPORT 附录贴失败的 (dtype, shape) + max_abs_diff,便于后续修复。

## Triton Python 路线补充(仅 Triton Python 迁移时保留)

- **源路径**:`<source_path>`
- **目标路径**:`<target_path>`
- **wrapper 入口**:`<entry>`
- **kernel entries**:`<@triton.jit functions>`
- **NPU Triton 兼容检查**:
  - [ ] 无 CUDA-only 依赖(`torch.cuda` / `cupy` / CUDA extension / libdevice)
  - [ ] dtype、atomic、mask、grid/core、`triton.Config` 已审查
  - [ ] `tl.dot`/Cube core 约束已审查(若使用)
- **wrapper 适配**:
  - [ ] package import 已改
  - [ ] wrapper 签名/返回值/in-place 语义已对齐
  - [ ] shape/dtype guard 已补
  - [ ] fallback 已补
- **生成文件**:
  - patch:`target_patch.diff`
  - 测试:`tests/test_<op>.py`
  - benchmark:`benchmarks/bench_<op>.py`

### 用户后续步骤(NPU 环境, Triton Python 路线)

```bash
TARGET_REPO="<target-repo-dir>"
TARGET_SHA="<target-sha>"
XMIG_OUT="<xmig-output-dir>"
XMIG_APPLY_WT="${TMPDIR:-/tmp}/xmig_apply_${TARGET_SHA:0:12}"
git -C "$TARGET_REPO" worktree add -d "$XMIG_APPLY_WT" "$TARGET_SHA"
git -C "$XMIG_APPLY_WT" apply --3way "$XMIG_OUT/target_patch.diff"
cd "$XMIG_APPLY_WT"
pytest "$XMIG_OUT/tests/test_<op>.py" -v
python "$XMIG_OUT/benchmarks/bench_<op>.py"
```
