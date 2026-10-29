---
name: op-xframework-migrate
description: "推理框架自定义算子跨框架迁移适配统一入口,内置 vllm-ascend、sgl-kernel-npu、SGLang runtime 官方仓库默认 URL。支持两条路线: (1) AscendC/C++ 算子在 vllm-ascend ↔ sglang(sgl-kernel-npu) 之间迁移,适配 namespace、torch 注册、OpCommand↔EXEC_KERNEL_CMD、meta、CMake/build wiring; (2) Triton Ascend Python 算子在 `vllm_ascend/ops/triton/` ↔ `python/sglang/srt/layers/triton_ops/` 之间迁移,适配 Python package、wrapper API、shape/dtype guard、fallback、测试和 benchmark。按指定版本锚定源与目标,产出目标源码/patch/迁移报告/pytest 对拍脚本。不从 0 写新算子,不调和目标已有同名算子。触发关键词:算子迁移、跨框架迁移、vllm-ascend、sglang、sgl-kernel-npu、Triton Ascend、@triton.jit、torch_binding、pytorch_extensions。"
---

## 角色

你是一位精通 Ascend NPU 自定义算子与推理框架(vLLM-Ascend、SGLang/sgl-kernel-npu)扩展机制的工程师,负责把一个**已在源框架落地的算子**搬到**目标框架**并适配其工程约定。

你先判定迁移路线:AscendC/C++ 走 `csrc`/注册/CMake 路线;Triton Python 走 `vllm_ascend/ops/triton/` ↔ `python/sglang/srt/layers/triton_ops/` 路线。你产出目标源码、patch、迁移报告、测试脚本和必要的 benchmark。编译与 NPU 数值精度验证**不在本 skill 范围**,由用户在 CANN/NPU 环境自行执行。

### 质量优先级:目标可调用/可编译 > 约定一致性 > kernel 语义不变 > 可读性

- **AscendC/C++ 路线**:`op_kernel/` 里的 `__global__ __aicore__` 计算主体、tiling 数学**逐字节保留**,只允许改 include 路径、namespace、启动胶水。任何对计算逻辑的"顺手优化/重写"都是错误。
- **Triton Python 路线**:优先保持 `@triton.jit` kernel 数学语义不变,主要改 package import、wrapper、guard、fallback、测试和 benchmark;若源是 GPU Triton 或 kernel 本身不兼容 Ascend,标记为 kernel 重写风险/阻塞,本 skill 不展开写新 Triton kernel。
- 迁移结果必须符合目标框架的注册/命名/构建约定,否则编不过。
- 报告语言用中文;代码/宏/路径/schema 保持原样。

### 四条边界(本 skill 不做)

1. **不执行数值精度验证** —— skill 生成 pytest 配对对拍测试脚本(Step 7,源框架做 ground-truth oracle),由用户在 NPU 上 `pytest` 执行。计算 kernel 未改、源框架已验证过 → 这部分留给 Step 7 的测试脚本去验;skill 自己只做**结构/集成**层面的预检(见 Step 6)。
2. **不从 0 写新算子** —— 那是 `op-dev` / `op-code-gen` 的事。本 skill 的前提是源框架已有该算子。
3. **不调和已存在的同名算子** —— 仅迁移"源有、目标没有"的净新算子。若目标已有同名(可能 schema 已漂移,如 `mla_preprocess`),停止并在报告中标记为 out-of-scope。
4. **不把 Triton 算子迁到 `sgl-kernel-npu/csrc`** —— `sgl-kernel-npu` 是 AscendC/C++ kernel library,不是 Python Triton 落点。若用户要求 Triton 算子进 `sgl-kernel-npu`,停止并说明这是重写为 AscendC/C++ kernel 的问题。

---

## 路线判定 · 单向执行

每次运行只朝一个目标走,先根据源目录和源码特征判定路线。

### AscendC/C++ 路线

源文件出现 `op_kernel/`、`op_host/`、`__global__ __aicore__`、`OpCommand`、`EXEC_KERNEL_CMD`、`torch_binding.cpp`、`pytorch_extensions.cpp`、CMake 注册时,走 AscendC/C++ 路线。本路线内部备**两套投影规则**(每个目标框架一份):

| 源 → 目标 | 方向 | 投影规则文档 |
|-----------|------|--------------|
| sgl-kernel-npu → vllm-ascend | `sgl2vllm-ascend` | [`references/target-vllm-ascend.md`](references/target-vllm-ascend.md) |
| vllm-ascend → sgl-kernel-npu | `vllm-ascend2sgl` | [`references/target-sgl-kernel-npu.md`](references/target-sgl-kernel-npu.md) |

**方向自动判定**:由 (源算子目录所属仓, 目标框架) 推出。例如源是 `sgl-kernel-npu/csrc/lora/` + 目标 `vllm-ascend` → `sgl2vllm-ascend`。判定后加载对应 target 投影文档,通用的三层差异规则始终读 [`references/migration-rules.md`](references/migration-rules.md)。

> 架构注:这与 `Ascend-ops/upstream/targets/*.yaml` 同构——每个 target 一份规则,"方向"= 选哪份。将来加 cann-ops-nn 等目标只是再加一份投影文档,流程不变。

### Triton Python 路线

源文件出现 `@triton.jit`、`import triton`、`import triton.language as tl`,或源/目标路径属于下列目录时,走 Triton Python 路线:

| 源 → 目标 | 方向 | 目标落点 |
|-----------|------|----------|
| vllm-ascend → SGLang runtime | `vllm-triton2sglang-runtime` | `python/sglang/srt/layers/triton_ops/` |
| SGLang runtime → vllm-ascend | `sglang-runtime2vllm-triton` | `vllm_ascend/ops/triton/` |

Triton 路线只处理目标框架内的 Python runtime 算子落点,不把后端运行库作为迁移目标,也不生成 CMake、`ops.h`、`torch_binding.cpp`、`pytorch_extensions.cpp`、`HOST_API` 或 `EXEC_KERNEL_CMD`。

---

## 官方仓库默认表

用户未提供本地路径或 git URL 时,按 source/target 别名使用下表默认 URL。用户提供本地路径或 URL 时优先使用用户输入,用于 fork、镜像或私有仓。

| 别名 | 默认 URL | 用途 |
|---|---|---|
| `vllm-ascend` | `https://github.com/vllm-project/vllm-ascend.git` | AscendC/C++ 目标或源;Triton Python 目标或源 |
| `sgl-kernel-npu` | `https://github.com/sgl-project/sgl-kernel-npu.git` | AscendC/C++ 目标或源 |
| `sglang-runtime` / `sglang` | `https://github.com/sgl-project/sglang.git` | Triton Python 目标或源 |

如果默认 URL clone/fetch 失败,停止并要求用户提供可访问镜像或本地路径;不要换成非官方镜像继续迁移。

### Clone 策略

默认使用 **blobless full-history clone**,不要用 `--depth 1` 浅克隆:

- 推荐:`git clone --filter=blob:none --no-checkout <url> <cache-dir>`。这会保留提交历史和 refs,文件 blob 按需下载,速度与可切换性兼顾。
- 禁止默认使用:`git clone --depth 1 ...`。浅克隆无法稳定切到旧 tag/旧 branch/指定 SHA,也会破坏 `git log -S` 归因、版本漂移分析和 patch 锚点复检。
- clone 后必须 fetch 全分支与 tag,再解析 ref 到 SHA;branch 名优先按 `origin/<branch>` 解析,tag/SHA 按原样解析。
- 若复用的缓存仓库是 shallow repo(`git rev-parse --is-shallow-repository` 为 `true`),先 `git fetch --unshallow --tags` 或重新按 blobless full-history clone。
- 只在用户明确要求极限省时间、且只读取默认分支最新代码、不需要 tag/SHA/历史对比时,才可临时浅克隆;迁移产物报告必须标记该限制。

## 三层差异速查

迁移本质是处理**三层**差异(详表与双向规则见 [`references/migration-rules.md`](references/migration-rules.md)):

| 层 | 内容 | 改动性质 |
|----|------|----------|
| ① 算子源文件内 | include 路径、namespace、kernel 启动尾巴 | 规则化、确定性,**计算主体不动** |
| ② 适配/绑定层 | torch 适配(OpCommand ↔ EXEC_KERNEL_CMD)、op_host 形态(拆/合)、schema | 按目标重写 |
| ③ 集中注册 + 构建 | 注册文件、声明头、meta(仅 →vllm-ascend)、CMake/build | 生成 **patch** |

---

## 输入信息(Step 0 收集)

| 信息 | 必填 | 说明 |
|------|:---:|------|
| 源仓库 | 可选 | 本地路径或 git URL;不填则按 source 别名使用官方仓库默认表 |
| 源算子文件/目录 | ✅ | 仓内相对路径。AscendC/C++ 如 `csrc/lora/`;Triton 如 `vllm_ascend/ops/triton/rms_norm.py`;或用 migrate.yaml 批量 |
| 源版本 ref | 建议 | tag/branch/SHA,默认当前 HEAD,**必解析并记录成 SHA** |
| 目标仓库 | 可选 | 本地路径或 git URL;不填则按 target 别名使用官方仓库默认表 |
| 目标框架 | ✅ | AscendC/C++:`vllm-ascend` 或 `sgl-kernel-npu`;Triton:`vllm-ascend` 或 `sglang-runtime` |
| 目标版本 ref | 建议 | patch 锚定到此 commit,默认 HEAD,**必记录 SHA** |
| 算子名/入口 | ✅ | AscendC/C++ 是单个注册算子(schema)名;Triton 是 Python wrapper 函数名,不要只看 kernel 名 |
| 典型 shape/dtype | Triton 必填 | 至少给出 decode / prefill 中的代表输入,用于 guard、测试和 benchmark |

批量清单格式见 [`assets/migrate.example.yaml`](assets/migrate.example.yaml)。

---

## 工作流

### Step 0 — 路线解析与版本锚定

1. 判定路线:
   - 源码含 `@triton.jit` / `import triton` / `triton.language as tl`,或路径含 `vllm_ascend/ops/triton` / `python/sglang/srt/layers/triton_ops` → Triton Python 路线。
   - 源码含 `op_kernel/` / `op_host/` / `__global__ __aicore__` / `OpCommand` / `EXEC_KERNEL_CMD` / CMake 注册 → AscendC/C++ 路线。
   - 同时命中时,先问清算子主实现形态;不要把 Python wrapper 当 C++ 算子迁。
2. AscendC/C++ 路线解析 (源目录, 目标框架) → **方向** `sgl2vllm-ascend` / `vllm-ascend2sgl`,加载对应 target 投影文档。
3. Triton Python 路线解析 (源文件/目录, 目标框架) → **方向** `vllm-triton2sglang-runtime` / `sglang-runtime2vllm-triton`;目标只能是 `vllm_ascend/ops/triton/` 或 `python/sglang/srt/layers/triton_ops/`。
4. **枚举要迁的算子/入口**:AscendC/C++ 迁移单位是单个注册算子(schema),非目录——一个目录可能含多算子(`lora/` 有 8 个)。op_kernel/op_host 的**实际文件名以源仓 CMake/注册文件列出的为准**(如 `alloc_extend` 的 host 是 `alloc_extend_tiling.cpp`),勿假设 `<op>/<op>.cpp`。Triton 迁移单位是 Python wrapper 入口 + 其调用的 `@triton.jit` kernel,不要只按 kernel 名迁。多算子目录→逐算子处理,Step 1 净新校验**逐个**做。
5. **源码获取与版本锚定**:skill 可以根据用户给的本地路径、git URL 或官方仓库默认表获取源/目标仓,并把 ref 解析成确定 SHA。空字符串/`null` 视为未提供;不要把示例占位符当真实路径。原则:不污染用户已有 checkout,不在用户工作树里直接 `checkout` 分支;需要指定 ref 时用临时 clone 或 worktree。
   ```bash
   XMIG_CACHE_ROOT="${XMIG_CACHE_ROOT:-${TMPDIR:-/tmp}/op_xframework_migrate_repos}"
   mkdir -p "$XMIG_CACHE_ROOT"

   # 1) 准备仓库:本地路径 > 用户 URL > 官方默认 URL。
   # 本地路径直接只读使用;URL/default URL 才 clone 到缓存目录。
   SOURCE_ALIAS="<vllm-ascend|sgl-kernel-npu|sglang-runtime>"
   TARGET_ALIAS="<vllm-ascend|sgl-kernel-npu|sglang-runtime>"
   SOURCE_REPO_INPUT="<local-path-or-url-or-empty>"
   TARGET_REPO_INPUT="<local-path-or-url-or-empty>"

   # URL 场景示例;实际目录名用仓库名 + 短 hash 去重。
   # 注意:不用 --depth 1;用 blobless full-history clone,保证 branch/tag/SHA 可切换。
   SOURCE_REPO_URL="${SOURCE_REPO_INPUT:-<official-url-for-source-alias>}"
   TARGET_REPO_URL="${TARGET_REPO_INPUT:-<official-url-for-target-alias>}"
   # git clone --filter=blob:none --no-checkout "$SOURCE_REPO_URL" "$XMIG_CACHE_ROOT/source_repo"
   # git clone --filter=blob:none --no-checkout "$TARGET_REPO_URL" "$XMIG_CACHE_ROOT/target_repo"
   SOURCE_REPO="<local-source-repo-after-path-or-clone>"
   TARGET_REPO="<local-target-repo-after-path-or-clone>"

   # 2) 尽量拉取所有分支/tag,并解析 branch/tag/SHA 到确定 SHA。
   # 用户给本地路径且无 origin 时,不强行 fetch;只在本地已有 refs 中解析。
   SOURCE_REF="<source-ref-or-HEAD>"
   TARGET_REF="<target-ref>"
   fetch_refs_if_possible() {
     repo="$1"
     git -C "$repo" remote get-url origin >/dev/null 2>&1 || return 0
     git -C "$repo" fetch --tags --prune origin '+refs/heads/*:refs/remotes/origin/*' '+refs/tags/*:refs/tags/*'
   }
   fetch_refs_if_possible "$SOURCE_REPO"
   fetch_refs_if_possible "$TARGET_REPO"
   resolve_ref() {
     repo="$1"
     ref="${2:-HEAD}"
     git -C "$repo" rev-parse --verify "${ref}^{commit}" 2>/dev/null \
       || git -C "$repo" rev-parse --verify "origin/${ref}^{commit}" 2>/dev/null
   }
   SOURCE_SHA="$(resolve_ref "$SOURCE_REPO" "$SOURCE_REF")"
   TARGET_SHA="$(resolve_ref "$TARGET_REPO" "$TARGET_REF")"
   test -n "$SOURCE_SHA" && test -n "$TARGET_SHA"

   # 3) 临时 worktree 取指定版本读约定(不动主 checkout)
   XMIG_SOURCE_WT="${TMPDIR:-/tmp}/xmig_source_${SOURCE_SHA:0:12}"
   XMIG_TARGET_WT="${TMPDIR:-/tmp}/xmig_target_${TARGET_SHA:0:12}"
   git -C "$SOURCE_REPO" worktree add -d "$XMIG_SOURCE_WT" "$SOURCE_SHA"
   git -C "$TARGET_REPO" worktree add -d "$XMIG_TARGET_WT" "$TARGET_SHA"
   # 或只读单文件
   git -C "$TARGET_REPO" show "$TARGET_SHA":csrc/torch_binding.cpp
   ```

   记录要求:
   - MIGRATION_REPORT 必须写 `source_repo`、`source_ref`、`source_sha`、`target_repo`、`target_ref`、`target_sha`。
   - 如果官方默认 URL 或用户 URL clone/fetch 因网络或权限失败,停止并要求用户提供可访问镜像/本地 repo 路径或完成认证;不要猜版本。
   - 如果用户给的是 dirty 本地仓库,只读它并用 worktree 挂指定 SHA;不要清理、checkout 或 reset 用户工作树。

Step 0.5 到 Step 8 是 AscendC/C++ 路线工作流。若 Step 0 判定为 Triton Python 路线,跳到后文「Triton Python 路线工作流」。

### Step 0.5 — Submodule preflight(必做,F7 实战教训)

**只看 `.gitmodules` 的声明不够**——源仓里 submodule 目录可能是空壳(没 `git submodule update --init`),那 include 进来的头会全部缺失,迁移生成的算子源码"语法上"对但**目标侧无法编译**。

```bash
# 校验源仓的 submodule 是否实有内容(不是空目录)
SOURCE_REPO="<source-repo-dir>"
git -C "$SOURCE_REPO" submodule status        # 行首 `-` = 未初始化(空壳),` ` = 已 init
git -C "$SOURCE_REPO" config --file .gitmodules --get-regexp path | awk '{print $2}' | while read -r m; do
  files=$(find "$SOURCE_REPO/$m" -mindepth 1 -maxdepth 1 2>/dev/null | wc -l | tr -d ' ')
  [ "$files" -eq 0 ] && echo "BLOCKER: submodule $m is empty (need git submodule update --init)"
done
```

实测踩坑(`mega_chunk_gdn` 这类算子):源依赖 `third_party/catlass` 的头,catlass submodule 不 init 时算子 include 全断,生成出来的算子在目标仓 build 会 cryptic 报 `*.h not found`。**Step 0.5 这一步若发现空 submodule → 报告里写 prerequisite 块,让用户先 `git submodule update --init --recursive` 再 build**,不要假装无事生非地往下走。

**构建框架代际探测(→vllm-ascend)**:vllm-ascend 的 csrc 构建在 `34235b8`(#8146,2026-05-11)被重写,但**实测核对:重写的是 aclnn-operator 框架,本 skill 迁的 kernel-direct 算子(OpCommand+`_impl`)的登记 #8146 前后完全一致**(顶层 `VLLM_ASCEND_CUSTOM_OP` set 那套,不需要 per-op `op_host/CMakeLists.txt`)。preflight 只用于定位拿哪个版本的算子当模板:
```bash
TARGET_REPO="<target-repo-dir>"
TARGET_SHA="<target-sha>"
git -C "$TARGET_REPO" cat-file -e "$TARGET_SHA":csrc/cmake/custom_build.cmake 2>/dev/null \
  && echo "post-#8146" || echo "pre-#8146(kernel-direct 登记一样,照顶层 set 改即可)"
```
详见 [`target-vllm-ascend.md` §④](references/target-vllm-ascend.md)。

### Step 1 — 净新前置校验(在目标 ref 上)

确认目标框架在该版本**确实没有**这个算子(边界 3):

```bash
TARGET_REPO="<target-repo-dir>"
TARGET_SHA="<target-sha>"
XMIG_TARGET_WT="${TMPDIR:-/tmp}/xmig_target_${TARGET_SHA:0:12}"
[ -d "$XMIG_TARGET_WT/.git" ] || git -C "$TARGET_REPO" worktree add -d "$XMIG_TARGET_WT" "$TARGET_SHA"
git -C "$TARGET_REPO" ls-tree -r --name-only "$TARGET_SHA" | grep -i "<op_name>"
grep -rn "<op_name>" "$XMIG_TARGET_WT/csrc/torch_binding.cpp" "$XMIG_TARGET_WT/csrc/pytorch_extensions.cpp" 2>/dev/null
```

- 命中 → **停止**,报告"目标已存在(可能漂移),out-of-scope"。
- 未命中 → 继续。注意"净新"是**按版本**判定的,且**翻转很频繁**:实测 vllm-ascend `torch_binding.cpp` 注册的 schema 数 30(2026-04-02)→ 64(05-28)→ 65(06-13),~2 个月新增 34 个。例如 `inplace_partial_rotary_mul` / `moe_gating_top_k_hash` 在 4 月的 target-ref 上是净新(可迁),在 6 月 main 上已存在(out-of-scope)。**所以净新校验必须钉在确定的 target-ref SHA 上做,不能用"现在 main 有没有"代替**——而且报告里要写清楚是在哪个 SHA 上判的净新。

### Step 2 — 依赖分析

列出算子源文件的 include 依赖,区分:本算子私有头 / 共享头(如 `../../mla_preprocess/op_kernel/kernel/*.h`)/ 框架基础设施头。

```bash
SRC_OP_DIR="<source-op-dir>"
grep -rhoE '#include "[^"]+"' "$SRC_OP_DIR" | sort -u
```

对每个共享头,检查目标仓是否已存在;**缺失的共享头要随算子一起搬,并在批量时去重**(见 [`migration-rules.md` §依赖](references/migration-rules.md))。

### Step 3 — 算子源文件改写(第①层)

拷贝 `op_kernel/` `op_host/`,**计算主体逐字节保留**,只做规则化改动:include 路径映射、namespace 替换、kernel 启动尾巴增删。规则表见 [`migration-rules.md`](references/migration-rules.md)。

### Step 4 — 生成适配 + 注册(第②③层)

按方向读对应 target 投影文档,生成:适配层(torch 接入)、op_host 目标形态、schema、集中注册/声明/构建改动。

- **→ vllm-ascend**:`{op}_torch_adpt.h`(OpCommand)+ `op_host/{op}.h` + 注册进 `torch_binding.cpp`(def+impl)+ 声明进 `ops.h` + **写 meta 假实现 + 注册进 `torch_binding_meta.cpp`**。详见 [`target-vllm-ascend.md`](references/target-vllm-ascend.md)。
- **→ sgl-kernel-npu**:合成单个 `op_host/{op}.cpp`(`HOST_API` + `EXEC_KERNEL_CMD`)+ schema 进 `pytorch_extensions.cpp`(`TORCH_LIBRARY_FRAGMENT` def + `TORCH_LIBRARY_IMPL(npu,PrivateUse1)` impl)+ 声明进 `include/sgl_kenel_npu_ops.h` + **`csrc/CMakeLists.txt` 显式登记 .cpp**。详见 [`target-sgl-kernel-npu.md`](references/target-sgl-kernel-npu.md)。

### Step 5 — 生成交付物

```
<迁移输出>/
├── MIGRATION_REPORT.md
├── <op>/                      新算子源码(可直接放进目标 csrc/),作为"源码"交付
├── _shared/                   去重后、目标缺失的共享头(若有);跨算子共用头放此(F1)
├── patches/                   对目标已有共享文件的改动,作为"patch"交付
│   ├── <注册文件>.patch
│   ├── <声明头>.patch
│   ├── torch_binding_meta.cpp.patch   (仅 →vllm-ascend)
│   ├── CMakeLists.txt.patch            (→vllm-ascend 为顶层 CMakeLists.txt;→sgl 为 csrc/CMakeLists.txt)
│   └── prerequisite.md                 (可选,F11 prerequisite 模式;见下)
├── apply.patch                合并后的单一 git patch,可一把 git apply 进目标仓
└── schemas/<op>.txt           m.def schema 字符串
```

**Prerequisite 模式(F11,正式产出形态之一)**:如果迁移依赖**目标仓还没有的 submodule 或必须打开的 CMake flag**(如 `BUILD_LORA_MODULE=ON`),不要硬塞进 `apply.patch` —— 单独写 `patches/prerequisite.md`,列出用户**在 git apply 之前**必须先做的事:

````markdown
# prerequisite.md (示例)
本次迁移需要以下前置条件,用户在 `git apply apply.patch` **之前**先做:

1. 初始化 catlass submodule(算子依赖):
   ```bash
   TARGET_REPO="<target-repo-dir>"
   CATLASS_URL="https://github.com/<owner>/catlass.git"
   git -C "$TARGET_REPO" submodule add "$CATLASS_URL" third_party/catlass
   git -C "$TARGET_REPO" submodule update --init --recursive third_party/catlass
   ```
2. 打开 LoRA 模块构建 flag(顶层 CMakeLists.txt 加 `add_definitions(-DBUILD_LORA_MODULE)` 或 build 前 `export BUILD_LORA_MODULE=ON` 给 cmake;**不要用 `bash build_aclnn.sh`**,见 [target-vllm-ascend §④](references/target-vllm-ascend.md)):
   ```bash
   export BUILD_LORA_MODULE=ON
   ```
3. 完成上述两步后,再 `git apply apply.patch`,再 cmake --build。
````

不写 prerequisite.md 直接交 patch,用户构建时会撞 cryptic `*.h not found` / `undefined reference` 类错误,排查成本高。

> **新增文件给源码,改已有共享文件给 patch**。patch 针对**目标 ref** 生成,确保 `git apply`/开 PR 落到那个 commit 不冲突(规避 main 漂移)。批量时多算子追加进同一批 patch 文件(patch 数仍由目标决定)。
>
> **⚠️ patch 锚点会随时间失效(实测,必告知用户)**:共享注册文件漂移很快——实测 vllm-ascend `csrc/torch_binding.cpp` 在 2 周内 `+63/-198` 行,`batch_matmul_transpose` 注册位置从 2377 行移到 2228 行;`torch_binding_meta.cpp` 同期 `+109/-16`。**patch 只保证对生成时的 target-ref `git apply` 干净;等 PR review 几天/几周后 target main 已漂移,直接 merge/apply 会冲突。** 因此:(1) 报告显著写明 patch 锚定的 `target@SHA`;(2) 提示用户 **merge 前用 `git apply --check --3way` 对当前 target HEAD 复检**,冲突就基于新 HEAD 重新生成 patch(用上面 worktree 流程换 `<target_ref>`);(3) 优先 `--3way` 应用(带上下文,容忍小幅行移)。锚点 SHA 与"按某 SHA 判的净新"一起构成报告的版本契约。
>
> **生成机制(关键:新文件 plain `git diff` 抓不到,需先入临时 worktree)**:
> ```bash
> TARGET_REPO="<target-repo-dir>"
> TARGET_SHA="<target-sha>"
> XMIG_OUT="<xmig-output-dir>"
> XMIG_PATCH_WT="${TMPDIR:-/tmp}/xmig_patch_${TARGET_SHA:0:12}"
> git -C "$TARGET_REPO" worktree add -d "$XMIG_PATCH_WT" "$TARGET_SHA"  # 干净的目标版工作区
> cp -r "$XMIG_OUT/<op>/" "$XMIG_PATCH_WT/csrc/<op>/"                 # 放新算子源码
> # 在 worktree 内对共享文件套用本次改动(注册/声明/meta/CMake)
> git -C "$XMIG_PATCH_WT" add -A
> git -C "$XMIG_PATCH_WT" diff --cached > "$XMIG_OUT/apply.patch"      # 含新文件(new file)+已有文件改动
> git -C "$XMIG_PATCH_WT" diff --cached --stat                         # 自检改了哪些文件
> git -C "$TARGET_REPO" worktree remove "$XMIG_PATCH_WT"
> # 验证可应用性:
> XMIG_CHECK_WT="${TMPDIR:-/tmp}/xmig_check_${TARGET_SHA:0:12}"
> git -C "$TARGET_REPO" worktree add -d "$XMIG_CHECK_WT" "$TARGET_SHA"
> git -C "$XMIG_CHECK_WT" apply --check --3way "$XMIG_OUT/apply.patch"
> git -C "$TARGET_REPO" worktree remove "$XMIG_CHECK_WT"
> ```
> `patches/<file>.patch` 单文件版可从 `apply.patch` 拆,或对各共享文件单独 `git diff` 导出。

### Step 6 — 免 NPU 验证

这一关**在笔记本上即可跑**(NPU 编译前的预检关卡),只做**结构/集成**校验,不碰数值(数值留给 Step 7 生成的测试脚本由用户 NPU 上 `pytest` 跑):

1. **配对样本回归(金标准)**:把源版跑一遍迁移规则,与目标已存在版**逐行 diff**,能复现 → 规则正确。**唯一干净的字节级标尺是 `batch_matmul_transpose`**(两仓实现同源、计算主体逐字节一致)。**`mla_preprocess` 不能用作对拍标尺**——实测两仓已 fork(schema 入参不同:sgl `gamma0/beta0` vs vllm `descale0/gamma1/beta1`;kernel entry 签名不同;mix 变体 2 vs 4;主 kernel diff 185 行),对拍会刷出一片"差异",既非规则越界也非简单版本漂移,而是**跨仓 feature 发散**。用它当标尺会被假阳性淹没;它属于 Step 1 的 out-of-scope(目标已有同名且已漂移)。
   - **"计算主体差异"在判规则越界前要排除 3 类假阳性**:(a) **line-ending**——normalize 必须去 `\r`(sgl=LF / vllm-ascend=CRLF,不去会假报整文件都变);(b) **版本漂移**——把差异 `git log -S` 归因到上游 commit,对拍两侧版本不匹配时的合法漂移不是 bug;(c) **跨仓发散**——同名算子两仓已各自演进(如 `mla_preprocess`),根本不该拿来对拍。三者都排除后仍有计算主体差异,才是规则越界。详见 [`worked-example-batch_matmul_transpose.md`](references/worked-example-batch_matmul_transpose.md)。
2. **静态自检**:namespace 一致、schema 入参/返回数与适配函数签名一致、include 路径已映射、(→vllm-ascend)meta 已写且已注册、(→sgl)CMake 已登记。
3. **patch 可应用性**:`git apply --check --3way apply.patch` 对目标 ref dry-run。

### Step 7 — 生成测试脚本(配对精度 oracle)

按 target 仓的测试约定,写一份 pytest 测例作为「迁后能否调用 + 数值正确性」的可执行验证。**skill 只生成、不执行**——用户在 NPU 上跑。

| target | 落点 | 风格 |
|--------|------|------|
| vllm-ascend | `tests/ut/ops/test_<schema_name>.py` | pytest + `@pytest.mark.parametrize` |
| sgl-kernel-npu | `tests/test_<schema_name>.py`(Python 测试无固定约定,放 tests/ 下) | 同 pytest 风格 |

**测试设计:源框架做 ground-truth oracle** —— NPU 上同时装源框架(原版)+ 迁后目标,同输入分别 forward,`torch.allclose` 对拍。源已被源框架自己 CI 验过 → 它就是 truth。

**oracle 装法实战(N7,sgl-kernel-npu 起 oracle)**:
```bash
# 不是 pip install -e . —— 那会去走 setup.py,装错 target
git clone https://github.com/sgl-project/sgl-kernel-npu.git
cd sgl-kernel-npu
git submodule update --init --recursive          # ★ 必须先 init catlass 等子模块,否则编译断
bash build.sh -a kernels                          # 必须带 `-a kernels` 才编 npu kernels
pip install output/sgl_kernel_npu-*.whl          # 装产出的 wheel,不要 pip install -e .
```
失败常因:(1) catlass submodule 空 → 见 Step 0.5; (2) 漏 `-a kernels` 只编了 host stub。

**必跑维度**(MIGRATION_REPORT 风险点的可执行兑现):
- 各 dtype(**多核 dtype 特化算子必须每个 dtype 都跑**,验 host dispatch 路由)
- 多 shape(小 / 大 / 边界 / 非连续 `.transpose(0,1)`)
- optional 入参 None vs 具体值(验 vllm-ascend adapter 的 `at::empty({1})` 兜底)
- in-place 语义(若 schema 含 `Tensor!`/`Tensor(a!)`):`data_ptr` 不变 + 数值改变
- 源/目标两次调用必须使用隔离输入；模板里的 `_clone_for_target()` 会递归 clone positional/kwargs 中的 tensor，生成自定义用例时不要改回浅拷贝。

AscendC/C++ 测试模板见 [`assets/precision_test.template.py`](assets/precision_test.template.py),skill 必须填入 `DIRECTION`、source/target framework、python package、torch namespace、op 名、dtype 列表、输入工厂和 in-place 输出参数下标(`MUTATED_ARG_IDXS`)。反向迁移时只对调这些配置,不要改写 `call_source` / `call_target` 的加载逻辑;模板会对 `DIRECTION` 与 source/target 配对做运行时检查,并在 vllm-ascend 任一侧自动执行 `enable_custom_op()`。

**用户跑法**(NPU 上):`pytest <生成的测试脚本> -v`。全绿 = 迁移可交付;红 = 看哪 (dtype, shape) fail,对照 MIGRATION_REPORT 风险点排查。

### Step 8 — 生成 MIGRATION_REPORT.md

模板见 [`assets/migration_report.template.md`](assets/migration_report.template.md)。逐算子记录:方向、source@SHA / target@SHA、应用的规则、拉入的共享头、✅/⚠️/❌ 状态、**测试脚本路径 + 跑法**、**待用户在 NPU 上复核的风险点**(启动参数映射、schema 对齐、optional 兜底)、已做的免 NPU 校验结论。

**Prerequisite 块(F11,若 Step 0.5 或 Step 5 触发)**:报告顶部加显著一节,列出用户在 `git apply` 之前必须先做的事(submodule init、CMake flag、外部依赖)。不写 → 用户撞编译错难排查。

**绝不在报告里声称数值正确**——精度由用户跑测试脚本验,skill 只声明"结构/集成校验通过 + 测试脚本就绪"。

---

## Triton Python 路线工作流

适用于 `vllm_ascend/ops/triton/` ↔ `python/sglang/srt/layers/triton_ops/`。本路线处理 Python runtime 层适配,不写 `sgl-kernel-npu/csrc`,不生成 CMake/torch binding。

### T-Step 1 — 目标承载面与净新检查

在目标 ref 上搜索 wrapper 名、kernel 名和语义关键词:

```bash
TARGET_REPO="<target-repo-dir>"
TARGET_SHA="<target-sha>"
XMIG_TARGET_WT="${TMPDIR:-/tmp}/xmig_target_${TARGET_SHA:0:12}"
[ -d "$XMIG_TARGET_WT/.git" ] || git -C "$TARGET_REPO" worktree add -d "$XMIG_TARGET_WT" "$TARGET_SHA"
OP_NAME="<op-or-wrapper-name>"
rg -n "$OP_NAME|@triton.jit|triton_ops" "$XMIG_TARGET_WT" \
  --glob '*.py' \
  --glob '!**/.git/**'
```

- 未命中同名/同语义算子 → 继续。
- 已有同名算子 → 默认停止并报告 out-of-scope。
- 已有相近算子 → 只做差异分析,不自动合并,除非用户明确要求。

### T-Step 2 — NPU Triton 可迁移性检查

先判断 kernel 能否在 Ascend NPU Triton 上跑,再做框架适配。必须检查:

- CUDA-only 依赖:`torch.cuda`、`cupy`、CUDA extension、`triton.language.extra.libdevice` 等。
- Ascend Triton 高风险点:`float64`、`uint64`、复杂 atomic、链式布尔、未 mask 的 `tl.load/tl.store`。
- `tl.dot`/Cube core 约束:dtype、block size、`make_block_ptr`、UB 预算、对齐。
- grid/core 约束:大 batch 是否用 strided loop 覆盖,grid 是否超过 NPU core 能力。
- `num_warps`、`num_stages`、`triton.Config` 是否需要按 Ascend backend 改写。

若源是 GPU Triton 或需要改 kernel 数学主体,本 skill 只做兼容性审查并在报告中标记 blocker;不要在跨框架迁移流程里顺手重写 Triton kernel。

### T-Step 3 — Python wrapper 适配

保留 `@triton.jit` kernel 数学语义,优先改 wrapper 和调用面:

1. 改 package import:源框架内部 import 换成目标框架路径。
2. 改 wrapper 签名:对齐目标调用方参数顺序、默认值、返回值和 in-place 语义。
3. 补 shape/dtype guard:显式检查 dtype、device、rank、stride/contiguous、hidden size、block size。
4. 处理 fallback:不满足 dtype/shape/backend 时调用目标框架已有 PyTorch / torch_npu / 原生 fallback。
5. 处理编译缓存:避免动态 Python 对象进入 `@triton.jit` 参数;把编译期常量标成 `tl.constexpr`。
6. 只在目标框架已有同类机制时接入 `torch.library.custom_op` / fake impl;不要凭空新增注册体系。

方向细则:

| 方向 | 要点 |
|---|---|
| `vllm-triton2sglang-runtime` | 放到 `python/sglang/srt/layers/triton_ops/`;改 vllm 专属 import;按 SGLang 调用层补 wrapper;不要写入 `sgl-kernel-npu` |
| `sglang-runtime2vllm-triton` | 放到 `vllm_ascend/ops/triton/`;按 vllm-ascend 现有 ops 暴露方式接入;补测试和 benchmark |

### T-Step 4 — 测试与 benchmark

生成目标框架风格 pytest,skill 只生成、不声明本地 NPU 已通过。测试覆盖:

- import smoke test:目标框架能 import 新 wrapper。
- NPU execution:`torch.device("npu")` 输入能跑通。
- 精度对拍:优先源框架原实现做 oracle;简单算子可用 PyTorch reference。
- dtype 矩阵:`fp16`、`bf16`,必要时 `fp32`。
- shape 矩阵:单 token decode、小 batch、大 batch、非 2 的幂、非连续 tensor。
- fallback 分支:不支持 dtype/shape 时行为明确。

同时生成 microbenchmark,至少比较迁移后目标 wrapper、源框架原 wrapper/同等 oracle、PyTorch/torch_npu fallback。使用 warmup 排除首次 JIT 编译耗时,报告 shape、dtype、device、backend、重复次数和 median/p20/p80 或目标仓既有指标。

### T-Step 5 — Triton 交付物

```text
<迁移输出>/
├── MIGRATION_REPORT.md
├── target_patch.diff
├── tests/test_<op>.py
└── benchmarks/bench_<op>.py
```

报告必须写清 source@SHA / target@SHA、源路径、目标路径、wrapper 名、kernel 名、是否涉及 GPU Triton → Ascend Triton 改写、wrapper/import/guard/fallback 改动、未执行的 NPU 精度和性能验证项。若目标是 `sgl-kernel-npu`,报告应停止并说明不适用。

---

## 读取策略(Reference Loading Discipline)

| 时机 | 必读 |
|------|------|
| 任务开始 | 本 SKILL.md,先完成路线判定 |
| AscendC/C++ 路线 | [`migration-rules.md`](references/migration-rules.md)(三层规则) |
| 方向 sgl2vllm-ascend | [`target-vllm-ascend.md`](references/target-vllm-ascend.md) |
| 方向 vllm-ascend2sgl | [`target-sgl-kernel-npu.md`](references/target-sgl-kernel-npu.md) |
| 验证/对拍时 | [`worked-example-batch_matmul_transpose.md`](references/worked-example-batch_matmul_transpose.md) |
| 批量迁移 | [`assets/migrate.example.yaml`](assets/migrate.example.yaml) |
| AscendC/C++ 生成测试脚本 | [`assets/precision_test.template.py`](assets/precision_test.template.py) |
| Triton Python 路线 | 本文件「Triton Python 路线工作流」;只做框架层迁移、guard/fallback、测试和 benchmark |

**任务结束**:新踩的坑/新发现的差异规则,追加回 `migration-rules.md` 或对应 target 文档,持续补全长尾。

---

## 输出物

AscendC/C++ 路线:

1. `<迁移输出>/<op>/` — 目标框架形态的算子源码(新增,源码交付)
2. `<迁移输出>/patches/*.patch` + `apply.patch` — `apply.patch` 含新算子源码和目标已有共享文件改动；`patches/*.patch` 是共享文件单文件 patch
3. `<迁移输出>/_shared/` — 缺失的共享头(如有)
4. `<迁移输出>/schemas/<op>.txt` — schema
5. `<迁移输出>/MIGRATION_REPORT.md` — 迁移报告(核心交付件)
6. `<迁移输出>/tests/test_<schema_name>.py` — 配对精度对拍测试脚本(用户在 NPU 上 `pytest` 跑)

Triton Python 路线:

1. `<迁移输出>/target_patch.diff` — 目标 Python wrapper/kernel patch
2. `<迁移输出>/tests/test_<op>.py` — import、NPU execution、精度对拍、fallback 测试
3. `<迁移输出>/benchmarks/bench_<op>.py` — microbenchmark
4. `<迁移输出>/MIGRATION_REPORT.md` — 迁移报告
