# 踩坑清单：现象 → 根因 → 处置

全部来自真实任务（A3 + Qwen3.6-35B-A3B + vLLM v0.29.0 + vLLM-Ascend main + PD 分离）。
按"会在哪个阶段绊住你"分组。每条都给出**根因**，因为很多坑换一层皮就会再来一次。

---

## A. 容器与运行环境

### A1. `docker run -it` 起的容器，SSH 一断就退出

**现象**：容器状态 `Exited (0)`，`docker exec` 报 `Container ... is not running`。

**根因**：`-it` 把容器前台进程（bash）绑在当前 TTY 上，SSH 断则进程退出。

**处置**：
- 无人值守时把脚本结尾的 `-it $IMAGE bash` 换成 `-d $IMAGE sleep infinity`。
- 已经被 `-it` 起过又退出的容器，`docker start <name>` 通常能让它复活（配置里保留了
  `Tty=true OpenStdin=true`）。先试 `docker start`，不要直接 `docker rm` 重建。

### A2. `docker exec` 里 CANN 环境没加载 / source 脚本把 shell 打挂

**现象**：容器里 `npu-smi` 可用但 `python -c "import torch_npu"` 找不到库；
或 `source set_env.sh` 时脚本立刻退出，报 `ZSH_VERSION: unbound variable`。

**根因**：镜像的 entrypoint 负责 source CANN 环境，`docker exec` **不经过 entrypoint**；
而 CANN/ATB 的 `set_env.sh` 内部引用了未定义变量，遇到 `set -u` 直接报错退出。

**处置**：

```bash
set +u                                   # 先关 -u
for f in /usr/local/Ascend/ascend-toolkit/set_env.sh \
         /usr/local/Ascend/cann-<ver>/share/info/ascendnpu-ir/bin/set_env.sh; do
  [ -f "$f" ] && source "$f"
done
[ -f /usr/local/Ascend/nnal/atb/set_env.sh ] && \
  source /usr/local/Ascend/nnal/atb/set_env.sh --cxx_abi="${ATB_CXX_ABI:-1}"
set -u                                   # 再打开
```

### A3. 源码在 NFS 上属主不是 root，setuptools_scm 失败

**现象**：`pip install -e .` 报
`fatal: detected dubious ownership in repository at '<path>'`，
随后 `error: metadata-generation-failed`。

**根因**：挂载过来的源码属主是 `nobody`，容器内是 root，git 拒绝读该仓库；
而 vLLM 用 setuptools_scm 从 git 推断版本 → 元数据生成失败。

**处置**：`git config --global --add safe.directory '*'`（容器内执行）。
宿主侧读仓库同理。

### A4. 镜像自带的 vLLM 不是任务要求的版本

**现象**：任务说"容器里的 vllm 已经是需要的版本了"，实际 `pip list` 显示的是更旧的版本，
目标修复根本不在里面。

**根因**：镜像构建时间早于该修复；或镜像里装的是另一个 release。

**处置**：**按代码特征验证，不要看版本号**。判断"是否含某个修复"就 grep 该修复的代码标志：

```bash
grep -c <修复独有的标识符> <site-packages>/vllm/<相关文件>.py
```

本次实例：镜像自带 `vllm 0.28.0+empty`，`arg_utils.py` 里没有
`PREFIX_CACHE_RETENTION_INTERVAL_UNSET`，即不含目标修复 → 必须从源码重装。

### A5. 启动脚本里"变量只赋值没 export" —— 症状会伪装成别的问题

**现象**（同一类 bug，两种完全不同的表象）：

- `VLLM_VERSION` 没导出 → 引擎直接起不来，worker 抛
  `AttributeError: type object 'EagleModelMixin' has no attribute 'AUX_HIDDEN_STATE_KEY'`
  （看起来像"ascend 代码不兼容"，实际是版本门控走错分支）；
- `MR_V2` / `HCCL_*` 没导出 → 服务能起来，但**表现与预期不符**：
  换了 model runner 却看不出区别；网络悄悄用了默认值而不是数据面网卡。
  这类更危险，因为不报错。

**根因**：`VAR=value` 只是 shell 变量，只有 `export`（或 `set -a` 后再 source）
才会进子进程环境。Python/bash 里"运行时要读"的开关都属于这一类。

**处置**：

1. 在环境文件里集中 `export` 所有运行时变量；纯用于拼命令的变量（端口、设备号、TAG）
   才允许不导出。给这类文件加一句注释说明这个约定。
2. **写一个回归检查**，一次性确认运行时变量都就位（比逐个服务验证快得多）：

```bash
for v in VLLM_VERSION VLLM_USE_V2_MODEL_RUNNER VLLM_HOST_IP HCCL_IF_IP \
         HCCL_SOCKET_IFNAME GLOO_SOCKET_IFNAME TP_SOCKET_IFNAME \
         HCCL_INTER_HCCS_DISABLE PYTORCH_NPU_ALLOC_CONF; do
  printf '  %-28s = %s\n' "$v" "${!v:-<未设置>}"
done
```

3. 换 runner / 换网络指向这类对照实验，**先确认开关真的生效**再解读结果：
   `tr '\0' '\n' < /proc/<引擎pid>/environ | grep VLLM_USE_V2_MODEL_RUNNER`。

本次教训：`VLLM_VERSION`/`VLLM_USE_V2_MODEL_RUNNER`/`HCCL_*` 三处漏导出，
是靠**真跑一轮对照实验**才暴露的——纯语法检查与 DRY_RUN 都发现不了
（DRY_RUN 只打印命令，不检查环境）。

### A6. 给进程打归属标记时的两个陷阱（`exec -a` / shebang / 启动方式导致 EngineCore 崩溃）

背景：同机多人共用，服务进程要能看出归谁（做法与验收见 `process-ownership.md`）。这里只记坑。

**坑 1：`exec -a` 对 shebang 脚本无效**

`vllm` 是 console script（首行 `#!/usr/local/.../python`）。`exec -a NAME vllm serve ...`
时内核执行 shebang 脚本会**重写 argv**，`NAME` 丢失：

```
exec -a TITLE_A <shebang 脚本>    → 实际 argv0 = /usr/local/.../python   ✗
exec -a TITLE_B <python> <脚本>   → 实际 argv0 = TITLE_B                ✓
```

**坑 2：上面那个看起来可行的写法（✓）会让 EngineCore 原生崩溃**

把启动命令改成 `exec -a NAME python <vllm 脚本> serve ...` 后：

```
RuntimeError: Engine core initialization failed. Failed core proc(s): {'EngineCore': 255}
corrupted size vs. prev_size        ← glibc 堆损坏（EngineCore 无自身 traceback，原生 abort）
```

连续 3 次复现（含彻底清理资源后的干净环境），改回 `vllm serve ...` 即恢复。
根因未定位，**结论：不要用这种写法**。

**处置**：主进程的标记改用解释器启动时的 `sitecustomize` + `setproctitle`（不改启动方式，已验证可用）；
持有 NPU 显存的 EngineCore / Worker 用官方的 `VLLM_PROCESS_NAME_PREFIX`。
两者结合即可覆盖 `npu-smi` 与 `ps` 两个观察面。

**坑 3：`pkill -f "<工号>"` 会把正在执行的脚本自己杀掉** —— 见 D11（工号藏在 NFS 路径里）。

**可迁移判断**：遇到"子进程原生 abort、无自身 traceback"（如 `EngineCore: 255` + 堆损坏）时，
先把启动命令行**简化回最朴素形式**验证，再逐个加回附加机制（argv0 覆盖、`LD_PRELOAD`、
注入 `sitecustomize` 等）——比直接读 vLLM 代码快得多。

### A7. ★ `$(python -c "import vllm; print(path)")` 会把日志抓进变量 —— 判据静默失效

**现象**：门禁里 `grep -c <修复标识> "$VDIR/engine/arg_utils.py"` 输出**空值**，
于是判成"修复没装上"；细看会有一句
`grep: INFO 09-23 08:10:14 [__init__.py:52] Available plugins ... : File name too long`。

**根因**：vLLM / vllm-ascend 的插件日志走 **stdout**。用 `$(python -c "import vllm; print(vllm.__file__)")`
取路径时，好几行 `INFO ...` 会被一起抓进变量；后面把它当文件名用，
grep 报 `File name too long` 且因为 `2>/dev/null` 而**静默输出空值**。

**后果很贵**：把"命中 4 次"读成"命中 0 次"，据此以为编译错了/补丁没打上，白跑一轮。

**处置**：取路径一律加 `2>/dev/null | tail -1`：

```bash
VDIR=$(python -c "import vllm,os;print(os.path.dirname(vllm.__file__))" 2>/dev/null | tail -1)
```

（判据本身也别只信 `grep -c` 的输出：打印时把计数值显式标注"要求 ≥1"，空值就一眼看得出是异常。）

### A8. ★ 发行名 ≠ 模块名：`md.version("mooncake")` 报"未安装"是假的

**现象**：`importlib.metadata.version("mooncake")` → `PackageNotFoundError`，
据此判"mooncake 未安装"，差点去找 wheel 重装。实际 `import mooncake` 完全正常。

**根因**：它的**发行名**是 `mooncake-transfer-engine-npu`，**模块名**才是 `mooncake`。
（vllm / vllm-ascend 恰好两者同名，容易把这个巧合当通则——门禁 2 的模板正是
`md.version("vllm")` 这种写法。）

**处置**：

- **判"装没装"用 `import`**；metadata 只用来报版本，且要先把实际发行名列出来看一眼：

```python
import importlib.metadata as md
for d in md.distributions():
    n = d.metadata.get("Name") or ""
    if "mooncake" in n.lower():
        print(n, d.version)          # → mooncake-transfer-engine-npu 0.3.11.post1
```

---

## B. 编译

### B1. 残留的 `csrc/build/CMakeCache.txt` 导致构建目录冲突

**现象**：
```
CMake Error: The current CMakeCache.txt directory .../csrc/build/CMakeCache.txt is different
than the directory /old/path/csrc/build where CMakeCache.txt was created.
CMake Error: The source ".../csrc/CMakeLists.txt" does not match the source
"/old/path/csrc/CMakeLists.txt" used to generate cache.
```

**根因**：源码树里带着上一次构建留下的 `csrc/build/`，其 `CMakeCache.txt` 记录了旧的绝对路径。
拷贝源码树时把它一起拷过去了。

**处置**：拷贝时排除 `--exclude=./build --exclude=./csrc/build`。
**例外**：如果你就是想复用算子缓存（见 B2），那就不要拷贝，改为就地 checkout。

### B2. 复用镜像自带的算子缓存（能省十几分钟）—— ★ 先探后用，不是必然有

**先确认它存在**：`ls -d <镜像内源码>/csrc/build && ls csrc/build/binary/*/bin/ | wc -l`。
**本次实测某个镜像里就没有**（`/vllm-workspace/vllm-ascend/csrc/build` 不存在，
`csrc/third_party` 也只有 catlass）→ 那就是**全量编译**（约 12 min / `MAX_JOBS=64`），
就地 checkout 依然正确（省去拷贝源码树），只是不会有加速。
别把"复用缓存"当成必然能省时间的常规操作，否则排期会算错。

**思路**：镜像里通常已有一份为相同 CANN/SOC 编好的 `csrc/build`（几十到几百 MB、
上百个算子产物）。**不要拷贝源码树**——在镜像里的源码目录就地切到目标 commit：

```bash
cd <镜像内源码目录>                       # 例如 /vllm-workspace/vllm-ascend
git remote add localmain <你的源码路径>
git fetch --no-tags localmain main
git checkout -f $(git rev-parse localmain/main)
ls csrc/build/binary/*/bin/ | wc -l       # 确认缓存还在（gitignore 目录会被保留）
```

之后 ninja 只重编有变化的部分。本次实测：94 个算子产物复用，只新增编译了 2 个。

### B3. `ModuleNotFoundError: No module named 'setuptools_rust'`

**根因**：`--no-build-isolation` 时构建依赖必须已在环境里。

**处置**：离线安装 wheel（任务材料里常已预置 `setuptools_rust-*.whl` + `semantic_version-*.whl`）：

```bash
python -m pip install --no-index --no-deps <dir>/semantic_version-*.whl <dir>/setuptools_rust-*.whl
```

### B4. 镜像自带 Rust 工具链 + 无公网 → 构建静默挂死

**现象**：`pip install -e .` 长时间无输出，`ps` 看到
`cargo metadata --manifest-path rust/src/cmd/Cargo.toml` 长跑在 0% CPU。

**根因**：镜像里有 rustup/cargo，setuptools-rust 就会尝试构建 Rust 前端；
`cargo metadata` 需要联网取 index，无公网时**不是快速失败而是长时间阻塞**。
（镜像里没有 Rust 工具链时这一步会被跳过，所以"同一个 vLLM 在另一个镜像里编得很快"。）

**处置**：

```bash
export CARGO_NET_OFFLINE=true          # 优先用 ~/.cargo/registry 里的缓存
export VLLM_REQUIRE_RUST_FRONTEND=0    # 显式允许跳过（该扩展在 setup.py 里是 optional）
```

若缓存不全，cargo 会快速报错，构建继续（Rust 扩展非必需）。
另外注意：`vllm/vllm-rs` 预编译前端目录在 v0.29.0 源码里**不存在**，
所以 `VLLM_USE_PRECOMPILED_RUST=1` 这条捷径不可用。

### B5. CANN 设备 ID API：CMake 探测通过，编译却失败

**现象**：
```
error: 'aclrtGetPhyDevIdByUserDevId' was not declared in this scope;
       did you mean 'aclrtGetPhyDevIdByLogicDevId'?
```

**根因**（三步，缺一不可）：
1. `CMakeLists.txt` 的 `include_directories()` 把 `${TORCH_NPU_PATH}/include` 排在
   `${ASCEND_HOME_PATH}/include` **之前**；
2. `csrc/torch_binding.cpp` 用的是**带引号**的 `#include "acl/acl_rt.h"`，
   于是命中 `site-packages/torch_npu/include/acl/acl_rt.h`（torch_npu 自带的旧版 ACL 头），
   该头**没有** `aclrtGetPhyDevIdByUserDevId`；
3. 而 CMake 的 `check_cxx_source_compiles` 只用 `${ASCEND_HOME_PATH}/include` 探测，
   那里**有**该 API → 探测通过、定义 `CANN_DEVICE_ID_MAPPING` → 编译阶段才炸。

**处置**：用 `scripts/patches/patch_cann_device_id.py`，把一步映射改成语义等价的两步转换
（两套头文件都提供这两个 API）：

```cpp
aclrtGetLogicDevIdByUserDevId(user_dev, &logic_dev);
aclrtGetPhyDevIdByLogicDevId(logic_dev, &phy_dev);
```

**备选修法**：把 `${ASCEND_HOME_PATH}/include` 提到 torch_npu 之前（`BEFORE` 关键字）。
不推荐作为首选——那会整体切换 ACL 头文件来源，影响面比改一个函数大得多。

**验证**：`torch.ops._C_ascend.get_physical_device_id(0)` 能返回，才算真修好。
**★ 但必须先 `import vllm_ascend.vllm_ascend_C`，且与调用写在同一段脚本里**——
`_C_ascend` 的算子是**扩展加载时**才注册的。拆成多个 `python -c`（一个验扩展、一个验算子）
会得到 `AttributeError: '_OpNamespace' object has no attribute 'get_physical_device_id'`，
看起来像"CANN 补丁没生效/编译选项不对"，实际只是调用方式问题。

### B6. 无公网时第三方依赖必须预置

**现象**：CMake 阶段报 `The requested URL returned error: 504` 或
`SSL certificate subject name does not match target hostname`。

**根因**：`csrc/cmake/third_party/*.cmake` 会去 gitcode 拉 makeself / nlohmann json /
abseil-cpp / protobuf；`build_aclnn.sh` 还需要 catlass 子模块。

**处置**：**先读 cmake 文件确认确切路径与文件名**，再按布局预置到 `csrc/third_party/`，
**铺完逐项断言**（`21_build_vllm_ascend.sh` 的 `[3.9/6]` 已内置，缺项直接 `exit 30` 点名）。
不要让 `cp -f ... || true` 把"没铺上"变成安静通过——它会延后成一句很难归因的 CMake 错误：

| 依赖 | 期望位置（以实际 cmake 为准） |
| --- | --- |
| makeself | `<CANN_3RD_LIB_PATH>/makeself/{makeself.sh,makeself-header.sh}` |
| nlohmann json | `<CANN_3RD_LIB_PATH>/json/include/nlohmann/json.hpp` |
| abseil-cpp | `<CANN_3RD_LIB_PATH>/pkg/abseil-cpp-<ver>.tar.gz` |
| protobuf | `<CANN_3RD_LIB_PATH>/pkg/protobuf-<ver>.tar.gz` 或 `<...>/protobuf/protobuf-all-<ver>.tar.gz` |
| catlass | `csrc/third_party/catlass/include`（子模块，按 `.gitmodules` 里的 commit） |

用 `grep -nE 'REQ_URL|find_path|SOURCE_DIR' <cmake 文件>` 核对，不要凭记忆。
makeself 那类带"存在即跳过下载"守卫的依赖，预置后不会再联网。

### B7. `MAX_JOBS` 不设会打满内存

**根因**：ninja/cmake 按 CPU 数自动取并行度，640 核机器上会生成 `-j640`。

**处置**：`MAX_JOBS=64 CMAKE_BUILD_PARALLEL_LEVEL=64`。

### B8. editable 安装的 vLLM 指向源码树——改哪个文件才生效

**现象**：`python -c "import vllm; print(vllm.__file__)"` 打印的是源码树路径，
不是 `site-packages`。

**含义**：此时**改源码树里的 .py 立即生效**（不用重装）；反之
`site-packages` 下的同名文件不被使用。vllm-ascend 若是 wheel 安装，
则改的是 site-packages 或重编 wheel——两者要分清，否则会出现"改了没效果"或"改了不该改的地方"。

---

## C. 版本配对

### C1. `vllm_version_is()` 严格相等，源码构建永远不匹配

**现象**：ascend 代码在 release 版 vLLM 上抛
`AttributeError: type object 'EagleModelMixin' has no attribute 'AUX_HIDDEN_STATE_KEY'`。

**根因**：`vllm_ascend/utils.py` 用 `Version(parsed.public) == Version(target)` 做判断；
源码构建 v0.29.0 得到 `0.29.1.dev0+g<hash>.d<date>.empty`，`public` 是 `0.29.1.dev0`，
**不等于** `0.29.0` → 走进 main 分支的代码。

**处置**：官方留了覆盖入口，**设环境变量即可，不用改源码**：

```bash
export VLLM_VERSION=0.29.0     # 必须设进"服务进程"的环境
```

排查技巧：这类问题报错点在 `patch/worker/*.py`，看起来像"ascend 代码不兼容"，
根因却在版本门控。先 `grep -rn 'vllm_version_is' <ascend 源码>` 看一眼有几个门控点。

### C2. ascend main 依赖只存在于 vLLM main 的模块

**现象**：worker 初始化直接
`ModuleNotFoundError: No module named 'vllm.models.deepseek_v4_1'`，与用哪个模型无关。

**根因**：`vllm_ascend/spec_decode/llm_base_proposer.py` 在 **import 期**无条件导入
DeepSeek-V4.1 的 drafter；该 drafter 依赖 `vllm/models/deepseek_v4_1/`，
而 vLLM 的 release 分支没有这个包（只有 main 有）。被 main 的两个 commit 带进来的。

**处置**：`scripts/patches/patch_optional_dsv41.py`——该符号只用于一个 isinstance 元组，
改成 `try/except` + 过滤 `None` 是安全的。

**不要**试图从 vLLM main 把整个 `deepseek_v4_1` 包拷过来：它还会引用 main 才有的别的内部
API（本次实测卡在 `hc_collapse_triton`），越补越多。要么改导入为可选，要么换 vLLM 版本。

### C3. 仓库里两个配对文件可能互相矛盾

`.github/vllm-main-verified.commit` 与 `.github/vllm-release-tag.commit` 可能指向不同的
vLLM 版本，而**实际只有一个组合能编过并跑起来**。以"跑起来过"为准，
并把这个不一致当作发现记录下来（它本身可能是 bug）。

---

## D. PD 分离与网络

### D1. `TransferEngine initialization failed with ret_value: -1`（无细节）

**现象**：worker 起不来，只报这一句，没有任何底层原因。

**根因**：`mooncake/ascend_transport.so` 是在 `initialize()` 时 **dlopen** 的，
缺 `LD_LIBRARY_PATH` 时它加载失败，底层错误根本没被打印出来。

**处置**：把 mooncake 包目录加进 `LD_LIBRARY_PATH` 后再试，才能看到真错误：

```bash
export LD_LIBRARY_PATH=$(python -c "import mooncake,os;print(os.path.dirname(mooncake.__file__))"):$LD_LIBRARY_PATH
```

### D2. 探针报 `EE1018 No valid context is bound to the current thread` —— 这是探针的错

**根因**：直接 `TransferEngine().initialize(...)` 而没有先绑定 NPU 设备，
ACL context 未建立，属于**探测方式的问题**，不是环境故障。

**处置**：探针里先 `import torch, torch_npu; torch.npu.set_device(0)` 再初始化。

### D3. ★ CANN 版本是 PD 能否跑起来的第一变量

**现象**：加了 `LD_LIBRARY_PATH` 和正确设备绑定后，仍然：

```
Failed to initialize AdxlEngine, status: 503900
  Communication_Error_Initialize_Transport(EI0009): Device 0 transport init error.
  Reason: The network port is down.
  HcommEndpointCreate failed, endpoint=[protocol=roce, addr=IPv4:10.0.241.31, devPhyId=0]
ascend_direct_transport.cpp: Fail to install Ascend transport  → ret=-1
```

**实测对照（同一台机器、同一 mooncake 0.3.11.post1，只换镜像）**：

| 容器镜像 | CANN | 结果 |
| --- | --- | --- |
| `dev-26.2.0.day20260920-...` | **9.2.0** | `ret=-1`，报 `network port is down` |
| `nightly-main-a3` | **9.1.0** | **`ret=0`，成功** |

**处置**：门禁不过时**先换镜像/CANN 版本**。在 CANN 9.2.0 里改以下任何一项都救不回来
（都实测过）：`MOONCAKE_HOST` 换数据面 IP、`HCCL_SOCKET_IFNAME` 指数据面网卡、
`HCCL_INTER_HCCS_DISABLE=false`、`HCCL_INTRA_ROCE_ENABLE=0/1`、
设备名 `""/"0"/"npu:0"`。

### D4. ★ "同机不需要网络"是误解；"RoCE DOWN" 也不等于 PD 不可用

这两件事要同时说清，否则很容易得出错误结论：

1. **A3 节点上有两套独立的 NPU 网络**：
   - **HCCS**（机内互联，经 HCCS Switch）：`npu-smi info -t topo` 显示 16 颗两两 `HCCS_SW`，
     **是通的**。HCCL 集合通信（TP/EP allreduce）走这里，所以单实例推理完全正常。
   - **RoCE/HCCN**（每颗 NPU 自带网口，IP 形如 `10.0.241.x`）：设计目标是**跨机** scale-out。
   本次实测 16/16 `link=DOWN`、`Rx Power ≈ 0.0001 mW`、无 LLDP、NPU ping 自己的网关 100% 丢包。
2. **Mooncake 的 Ascend transport 走 RoCE，不用 HCCS**——`MooncakeConnectorV1` 不经过
   HCCL/HCCS，它在每颗 NPU 自己的网口上建 RoCE endpoint，**即使 P/D 同机、数据只在机内绕一圈**
   也走这个网口。
3. **但 RoCE DOWN ≠ PD 不可用**：CANN 9.1.0 下同一个 transport 能 `ret=0`（绕开了 RoCE 路径），
   并且有同事的 PD 在这批机器上真实跑通过（日志里 `install AscendDirectTransport`，
   无 `network port is down`，有实际吞吐）。

**结论纪律**：物理现象（端口 DOWN）与因果结论（PD 能不能跑）之间**必须留一步对照**。
本次的教训就是跳过这一步，直接报"机器做不了 PD"，而真相是"我选的镜像做不了"。

### D5. 用数据面网卡，不要用管理网

**现象**：P/D 能起来，但行为异常，或 PD 起不来而换镜像后又好了。

**根因**：`HCCL_IF_IP` / `*_SOCKET_IFNAME` 指到了管理网（如 `80.5.9.x` / `enp...`），
而可用配置都指向数据面（如 `172.27.5.x` / `data0.172`）。
另外 `VLLM_HOST_IP` 建议显式设置。

**处置**：见 SKILL.md 阶段 3 的环境变量块。可用配置的注释里就写着
「不要设 `HCCL_INTER_HCCS_DISABLE=true`，否则 HCCL 会放弃超节点 UB 回退到已 DOWN 的 RoCE 口」——
这类注释是现场经验的浓缩，值得先找现有可用脚本再动手。

### D6. `LD_PRELOAD` jemalloc 可能与 mooncake 冲突

**现象**：加载 mooncake 后进程出现 glibc `corrupted size vs. prev_size` 并 core dump。

**处置**：PD 场景**不要** preload jemalloc（文档里的 jemalloc 建议来自单实例场景；
可用的 PD 配置都没设）。

### D7. `/reset_prefix_cache` 返回 404 / 500 是正常的

**根因**：`/reset_prefix_cache` 是示例 proxy 自己实现的端点，vLLM 引擎本身不提供。
proxy 会把它转发给 P/D，拿到 404 后自己回 500。

**处置**：不用管。测量用 cold/warm 两轮即可（第一轮天然是冷的）。

### D8. proxy 是控制面，不代表数据面

proxy 只做 HTTP 路由 + 传递 `kv_transfer_params`（`do_remote_decode` 等握手元数据）。
**KV 数据不经过 proxy**，由 connector 在 P/D 之间直连搬运。
所以"proxy 起来了 / 握手 200"只证明控制面通；数据面要另看 connector 与传输层证据。

### D9. `pkill -f "<pattern>"` 会杀掉自己

**现象**：清理进程的命令没有任何输出，或把自己所在的 shell 一起杀掉。

**根因**：`pkill -f` 匹配整条命令行，而当前 shell 的命令行里就含有那个 pattern。

**处置**：用括号技巧让 pattern 不匹配自身：`pkill -f "[v]llm serve"`。
清理后**必须回读确认**：`ps -eo args | grep "[v]llm serve" | wc -l`。

### D10. 端口冲突（`--net=host` 下是全机共享）

**现象**：`OSError: [Errno 98] Address already in use`。

**根因**：容器用 `--net=host`，宿主机上别的容器/进程占用同名端口（如 8000）。

**处置**：起服务前 `ss -ltn` 检查，选一个未被占用的端口段（本次用 18100/18200/18400）。
**★ 端口检查要在宿主机做**——容器里常常**没有 `ss` / `ip`**（实测 `nightly-main-a3` 就没有），
写在启动脚本里的自检会直接 `ss: command not found`。

### D11. ★ 裸工号 pattern 会杀掉**正在执行的脚本自己**（工号出现在 NFS 路径里）

**现象**：`99_stop_pd.sh` 里的 `pkill -f "$OWNER"` 发出后，脚本在输出两行后**莫名退出**，
后续的重启/等就绪全没跑，而退出码还是 0。

**根因**：脚本路径是 `/mnt/share/b00934843/.../scripts/xxx.sh`，**工号就在路径里**；
`pkill -f` 匹配整条命令行，于是把 `bash /mnt/share/b00934843/.../99_stop_pd.sh`
这个正在执行的进程一并杀掉。（`pitfalls.md` D9 讲的是"pattern 含在自己命令行里"的通用形态，
这条是它最隐蔽的具体形态：**pattern 藏在工作目录路径里**，写的时候完全想不到。）

**处置**：清理用的 pattern 只能取**只有进程标题里才出现**的窄模式，绝不用裸工号：

```bash
pkill -f "${OWNER}:vllm-serve"    # sitecustomize 打的主进程名
pkill -f "${OWNER}::"             # vLLM 打的 EngineCore / Worker 名
pkill -f '[l]oad_balance_proxy_server_example.py'
```

或用 D9 的括号技巧包住首字符：`pkill -f "[b]00934843"`。
清理后**回读确认**时同理——宽 pattern 会把"命令行里含工号路径"的 `docker exec` 包装进程
也数进来，于是永远判"有残留"（对照实验的 `70_sweep_pmu.sh` 因此误判过一整轮）。

### D12. ★ A5 单机异卡 PD：单卡可见导致 ADXL P2P 超时 → 用板内直连 `ASCEND_LOCAL_COMM_RES`

**现象**：A5（Atlas 850）单机 1P1D 中，P 与 D 分别通过 `ASCEND_RT_VISIBLE_DEVICES` 只暴露各自使用的单卡；
Mooncake `TransferEngine` 初始化返回 `0`，但首次 P→D KV 传输阻塞约 30s 后失败：

```
HixlClient Exchange endpoint info failed (timeout: ~33000 ms)
Mooncake transfer failed, ret: -1
```

**根因**：HIXL 的 `GenerateD2DEdges` 仅对当前进程可见的物理卡（`CollectVisiblePhyIds`）生成板内 D2D 边。
单卡隔离时对端卡不在可见列表内（日志出现 `Skip D2D, peer npu_id=<id> is not visible`、`D2D result: matched=0`），
于是回退到仅剩的 CLOS 平面端点（如 `plane_pg_0` / `superpod_0`）；若该平面未连通，端点交换即超时。

**处置**：给 P 与 D 分别注入只含两卡板内直连端点的 `ASCEND_LOCAL_COMM_RES`，绕开可见卡过滤：

1. **查板内直连端口**：从 `/usr/local/Ascend/driver/topo/950/atlas_850_1.json` 确认 P 卡与 D 卡之间的板内直连端口（支持 `UB_CTP`）。
2. **取两端 EID**：从 `/etc/hccl_rootinfo.json`（或 HIXL `LogEndpointList` 日志）读取 P 卡与 D 卡对应直连端口的 EID（`<P_EID>`、`<D_EID>`）。
3. **分别导出 `ASCEND_LOCAL_COMM_RES`**（`comm_id` 填本端 EID，`dst_eid` 填对端 EID）：

```bash
# Prefill 侧
export ASCEND_LOCAL_COMM_RES='{"version":"1.3","net_instance_id":"superpod_0","endpoint_list":[{"protocol":"ub_ctp","comm_id":"<P_EID>","placement":"device","dst_eid":"<D_EID>","net_instance_id":"superpod_0"}]}'

# Decode 侧（comm_id 与 dst_eid 互换）
export ASCEND_LOCAL_COMM_RES='{"version":"1.3","net_instance_id":"superpod_0","endpoint_list":[{"protocol":"ub_ctp","comm_id":"<D_EID>","placement":"device","dst_eid":"<P_EID>","net_instance_id":"superpod_0"}]}'
```

4. **先跑门禁再起服务**：用双进程最小 `TransferEngine` 探针（两端分别设置对应的 `ASCEND_RT_VISIBLE_DEVICES` 与 `ASCEND_LOCAL_COMM_RES`）
   执行一次 2 MiB `transfer_sync_read`，确认日志打印 `Set LocalCommRes to:...`、返回 `ret=0` 且接收数据逐字节一致后，再拉起 vLLM PD 服务。

---

## E. 测评

### E1. `vllm bench serve --model <服务名>` 在离线环境静默挂死

**根因**：`--model` 用于**加载 tokenizer**，填服务名会去 Hub 解析；无公网时不是报错而是长时间阻塞。

**处置**：`--model <本地权重路径>` + `--served-model-name <服务名>`，并设 `HF_HUB_OFFLINE=1`。

### E2. ★ D（consumer）侧的计数器：`external` 不是"复用率"

**先说结论**（2026-09-23 更正，前一版这条写错了）：

| 位置 | 计数器 | 语义 |
| --- | --- | --- |
| P（producer） | `vllm:prefix_cache_hits/queries_total` | **生产者自己的复用率**，上游 PR 说的 "producer prefix hits"、pmu/mamba 对齐效应都只看它 |
| D（consumer） | 同上（本地） | 消费者复用**自己已持有的块**。**有共享前缀时会命中**（实测 3200 前缀下 D 本地 1920~2048 token/请求），不是恒为 0 |
| D（consumer） | `vllm:external_prefix_cache_hits/queries_total` | **连接器填充率**：`ext_queries = 提示总 token − D 本地命中`，`ext_hits ≈ ext_queries` → 天然≈100%，**与"复用"无关** |

**前一版的错误**：写成"D 的复用记在 external，看本地会得到 0 的假象"，等于把
"缺的部分从 P 取回来"当成了"复用"。按新口径看，那次实测的 external 99.93% 什么
都没证明；真正的复用率是 P 本地 91.37% 与 D 本地 57.69%（同一次 warm 轮）。

**自检恒等式**：`P.queries ≈ D.queries`（同一条 prompt 两端各算一次）。
实测 warm 轮：P 106466 / D 106498 —— 差 32 是两端统计时机差异，量级一致即通过。

### E3. 命中率必须对照"理论上限"

**根因**：hybrid Mamba 的前缀复用受 block 边界约束（mamba state 检查点只能落在块边界），
所以命中率上限由 `prefix_len` 与 `block_size` 的整除关系决定，不是 100%。

**处置**：先算两个参照值再解读：

```
块对齐上限 = floor(prefix_len / block_size) * block_size / (prefix_len + suffix_len)
全前缀上限 = prefix_len / (prefix_len + suffix_len)
```

本次实例：`prefix=1600, block=1024` → 块对齐上限 59.26%，
实测 warm 59.29%（32×1024 精确命中）——**这是正常的上限表现，不是 bug**；
`prefix=3200, block=1024` → 块对齐上限 92.31%，实测 91.37%（差 32 token，
属于"细粒度未完全兑现"，是另一个 PR 的优化目标）。
`scripts/41_show_hit_numbers.py` 会自动把这两个上限打出来。

### E4. ★ AISBench 的 GSM8K 抽取对 Qwen 系思考模型失效

**现象**：精度跑出 1.67%，看起来模型坏了；但人工看预测文本，模型明明答对了。

**根因**：`gsm8k_postprocess` 是

```python
text = text.split('Question:')[0]                    # 截断到第一个 "Question:"
numbers = re.findall(r'-?\d+\.\d+|-?\d+', text)
return numbers[-1] if numbers else 'NULL'            # 取最后一个数字
```

Qwen 系默认先输出一大段思考，思考里会**复述 "Question:"**、也会**出现草稿答案**，
于是截断位置错、取到的数字来自草稿。

**处置**：改成"先切到最后一个 `</think>` 之后，再在最终答案段里取
`The answer is N` / 最后一个数字"。注意 chat template 会把 `<think>` 放进 prompt，
所以补全文本里通常**只有 `</think>`**（用 `<think ...>...</think>` 整体正则会匹配不到）。
对已保存的预测重新打分即可，**不必重新推理**。本次同一批预测：原口径 1.67% → 修正口径 86.67%。

### E5. `aisbench_test.py --test_accuracy` 的数据集不是标准 GSM8K

它会生成"把同一道题重复/截取到 `input_len` 个 token"的长文本（性能测试形态）。
用它算精度不等价于标准评测。要标准口径就用 AISBench 原生
`gsm8k_gen_4_shot_cot_str` + 真实 test 集。

（附带：本机各处的 `aisbench/datasets/gsm8k/test.jsonl` 常常是指向性能数据集的软链，
工具会覆盖它——用前先确认指向。）

### E6. 指标名带 `_total` 后缀

prometheus_client 会给 Counter 自动追加 `_total`，实际暴露的是
`vllm:prefix_cache_queries_total` / `vllm:prefix_cache_hits_total`。
解析时正则 `^{name}(_total)?(\{{...\}})?\s+value$` 兼容两种写法更稳。

### E7. ★ AISBench 默认会多发 1 条预热请求（`--num-warmups`，默认 1）—— 每请求指标不能除以数据集 N

**现象**：用 `hits / N` 算"每请求复用 token"，得到非整数的怪值，甚至推出
"命中超过了块边界"这种反物理的结论。

**根因**：AISBench 的**公共参数** `--num-warmups` 会在正式推理前先发若干条预热请求
（按数据集顺序取数，超过条数时循环）。**它的默认值是 1**，所以不显式传参时计数器上
必然多出 1 条：实测 N=32 时看到 **33** 条（`vllm:request_success_total` 的增量）。
恒等式 `Δrequest_success_total == N + num_warmups` 可直接拿来自检——增量正好是 N
说明这次传了 `--num-warmups 0`，多出几条就是几条预热。

**处置**：每请求指标一律除以**本 pass 实际完成的请求数**（计数器增量），
或直接报原始 `hits/queries` 与 `hit_rate`。

实例（GPQA n32 / pmu=16 / warm）：

```
local_hits = 101376    reqs_ok = 33
101376 / 33 = 3072     ← 正确：正好 3 个 block（1024），与块对齐上限一致
101376 / 32 = 3168     ← 错误：看起来"命中越过了块边界"，其实只是分母少了 1
```

cold 轮要额外小心：预热那条不命中，所以 `hits/reqs_ok` 只是**混合均值**
（实测 65536/33 = 1986 = 32×2048/33），不能当"每请求复用长度"读。
判读 cold 轮请看 `hit_rate` 原始值。

**★ 性能跑必须显式调大它；命中率 cold 轮不能调 —— 两者互斥。**
不预热时首波的图捕获 / JIT / PD 建链会整体落进 TTFT 长尾：实测每轮首批 8 条
承担一次性编译/预热，不含目标修复时首批达 **≈120 s**，直接支配 p99（剔除首波后
p99 与 p90 几乎重合）。但同一个参数在**重复前缀数据集**上会把 cold 轮变成热轮——
预热请求按数据集顺序取数，正好把共享前缀写进缓存。所以分开用：

| 目的 | 传法 | 报告里要写 |
| --- | --- | --- |
| 稳态性能（TTFT/TPOT/吞吐） | `--num-warmups` ≥ 首波并发数（**至少别用默认 1**；无公网镜像里该参数已实测可用） | 预热条数 + 与首波的关系 |
| cold 轮命中率 | `--num-warmups 0`（走 `aisbench_auto_tools_prefix` 时是 `WARMUP=0`，见 `aisbench-pd-benchmark` skill 的 §5b） | "cold 轮，未预热" |

性能不达标时的第一件事是**看预热条数够不够**，而不是先怀疑内核或参数——
高并发下 1 条预热只覆盖了单请求冷启动。

### E8. ★ `GSM8KDataset` 的 loader 契约与 GPQA **不一样**（症状都是"AISBench rc=0 但 0 样本"）

**现象**：GSM8K 的 dataset 配置写错时，AISBench **不报错**、rc=0、汇总表里全是 `-`，
该 pass 的命中率自然全 0。真实错误被埋在
`<work-dir>/<ts>/logs/infer/<model>/<dataset>.out` 里。

**两条硬约束**（`ais_bench/benchmark/datasets/gsm8k.py`）：

1. `GSM8KDataset.load(path)` —— 签名**只有 `path`**。
   配置里多写一个 `name=...` 会直接
   `TypeError: GSM8KDataset.load() got an unexpected keyword argument 'name'`。
2. 它写死逐个 `open(os.path.join(path, split + '.jsonl'))`（`train` 与 `test` 都要存在，
   `train` 可以是空文件）。所以 **`path` 必须是目录**，不能给文件路径。

**处置**：**每条 arm 一个目录**，里面 `test.jsonl`（真数据）+ 空的 `train.jsonl`；
配置里只写 `path=<该目录>`，**不要写 `name`**。（官方 `gsm8k_gen_4_shot_cot_str.py`
就是不写 `name` 的。）

**对比 GPQA**：`GPQADataset.load(path, name)` 是两个参数，用 `os.path.join(path, name)`，
配置里 `path` 给目录、`name` 给文件名，**必须写 `name`**。

**结论**：AISBench 各数据集的 loader 契约不统一，换数据集时先读它的 `load()` 签名与
`open()` 拼法，**不要照抄上一个数据集的配置**。

### E9. ★ "0 请求"的 pass 会被静默当成成功结果

**现象**：E8 那类问题下 AISBench 依然 rc=0、依然写出 summary（全 `-`）；
如果采集脚本只看 returncode，就会把 0 样本的 pass 落盘成"有效结果"。

**处置**：采集脚本必须自检**两个引擎的计数器增量 > 0**，否则：
① 打印醒目警告；② 结果写到 `<arm>.invalid.json` 而**不写** `<arm>.json`，
这样断点续跑的"已完成"判断会失败、下次自动重试。
（本 skill 的 `62_run_arm.py` 已实现该自检，`exit(2)` 且不落盘正式结果名。）

### E10. 关思考（`enable_thinking=false`）不会让 Qwen 系停止写推导 —— 输出预算要给够

**实测**：给 `chat_template_kwargs={"enable_thinking": false}` 后，模型面对 GPQA
这种难题仍然把完整推导写在**正文**里（`Step 1/2/3...`，实测 2.3k~4.6k 字符
≈600~1200 token）。所以：

- `max_out_len=256`：推导中途截断 → 12 条小样里 5 条抽不到答案、精度 16.67%，**不可用**；
- `max_out_len=1024`：**全量 198 题里 161 条（81%）抽不到显式答案**（截断在公式中间），
  同样**不可用** —— 小样标定会骗你（12 条小样只错 1 条，全量却错 81%）；
- `max_out_len=2048`：仍有 **94/198（47%）没写完**（完成子集 104 条里 94 条正确 = 90.4%）；
- 只有在**写完了答案的那部分**里才有有效精度。结论：**全量 GPQA 精度要给到 4096**。

**处置**：① 精度协议必须显式写明"思考开关 + 输出配额"；
② **判定这轮能不能用，看"抽不到答案的比例"，不要看小样**；
③ 报精度时要**同时报"完成率"与"完成子集精度"** —— 前者反映预算，后者才是模型水平
（实测同一配置：完成率 52.5%、完成子集 90.4%，而"把 NULL 算错"的整体数只有 47.47%）；
④ 需要 CoT 精度时先算成本：开思考 + cap 4096 实测单条 65 s、全量 198 题单轮 **≈3.6 h**。

### E11. ★ 思考模型的答案抽取：主口径只能认"显式答案"，兜底会把噪声变成精度

Qwen 系在 `</think>` 之后的正文开头常先给一段"计划版答案"
（如 `Result: D.` / `Format: Answer: D` / `Ready.`），然后才做正式推导并再次收尾。
于是同一批预测在不同口径下能差出十几个点：

| 口径 | 规则 | 198 题实测 |
| --- | --- | --- |
| 官方 `GPQA_Simple_Eval_postprocess` | 全文**第一个** `ANSWER: X` | 16.67% |
| 主口径（推荐） | 最终答案段里**最后一个**显式答案 | 16.67% |
| 宽松口径 | 显式 → 括号字母 → 孤立字母 | **35.86%（噪声）** |

**为什么宽松口径是噪声**：输出被截断时正文里往往只剩选项枚举（`A) ... B) ...`），
"取最后一个孤立字母"就从选项里挑了一个当答案 —— 它看起来"抽到了"，其实与模型无关。

**处置**：① 主口径**只认显式答案**（`Answer: X` / `answer is X` / `答案:X`），
抽不到就记 NULL 并**把 NULL 比例报出来**；② 兜底口径可以算，但必须单列，
不能混进 `acc`；③ 两个口径之差是"抽取口径差异"，不是模型差异。

### E12. 自己生成 AISBench 配置时：`abbr` 必须是**合法 Python 标识符**

**现象**：

```
AISBenchConfigError: [TMAN-CFG-001] invaild syntax in config content.
Config file .../datasets/GPQA_<tag>.py contain invaild syntax:
cannot assign to expression here. Maybe you meant '==' instead of '='? (<unknown>, line 17)
```

**根因**：生成的配置里 `{abbr}_datasets = [...]` 是一条 Python 赋值语句，而 `abbr` 通常由
**运行标签**拼出来；标签里带 `-`（`g1-unset-mrv1`、`diagI-mns8` 这种几乎必然带）就不再是标识符。
报错行号指向的正是那句赋值。

**处置**：拼 `abbr` 之前把非标识符字符换掉：

```python
import re
abbr = re.sub(r"[^0-9A-Za-z_]", "_", tag)     # GSM8K_g1_unset_mrv1
```

注意 model 的 `abbr` 与 dataset 的 `abbr` **都要**过这一道（两者都会进配置文件的标识符位置）。

### E13. `vllm bench serve` 必须显式给 `--host` / `--port`

**现象**：32 条请求**全部**失败，清一色
`ConnectionRefusedError: [Errno 111] Connect call failed ('127.0.0.1', 8000)`，
而服务其实好好地跑在 18100/18200 上。

**根因**：`vllm bench serve` 默认打 `127.0.0.1:8000`。`--served-model-name` / `--model`
都不会改变这个端点。

**处置**：**每次**调用都带上 `--host 127.0.0.1 --port "$PORT"`。写脚本时把这条当成必备参数，
不要"这次端口正好是 8000 所以没暴露问题"。

---

## F. 归因与对照方法

### F1. 不要仅凭错误码认定硬件/传输库有缺陷

**教训**：本次看到 `EI0009 network port is down` + 光模块 Rx≈0 + link DOWN，
直接推成"机器不能做 PD"，跳过了"换个镜像/CANN 试试"这一步对照。
传输层报错常常是**下游后果**，不是根因。

**做法**：围绕首个传输失败追两侧建链、任务、重试与资源证据；
有区分力的对照优先于继续读代码。

### F2. 崩溃时命中率无从观测，不要脑补

服务返回 HTTP 500 / 引擎死亡时，**不能**推断命中率、延迟或精度。
本次 MRv2 下 P 在第一批前缀复用请求就崩了（32 条里 11 条 500、其余连接被拒），
命中率一个样本都没有——这时唯一正确的表述是"无法测得"。

### F3. 保留现场，先落证据再重启

崩溃的引擎不要急着重启。先把日志、堆栈、关键计数落盘到 `results/<tag>/`，例如：

```bash
{ echo "### 采集: $(date '+%F %T')"; 
  grep -c 'dense checkpointing' <P 日志>
  grep -c 'install AscendDirectTransport' <P 日志>
  grep -c 'network port is down' <P 日志>
  grep -E 'copy_kv_cache_blocks_inplace|AttributeError|\x27tuple\x27 object' <P 日志
} > results/<tag>/evidence.txt
```

### F4. 对照要"有区分力"，不要重复同一组条件

见 SKILL.md 阶段 5 的对照表。一句话原则：**每个对照要说清它改变了哪个条件、
成功/失败分别支持什么结论**。

### F5. 报告口径：把"物理现象"和"因果结论"分开写

例如不要写"因为 NPU 网口 DOWN，所以 PD 不可用"，而要写
"NPU 网口全 DOWN（实测）；（**另作对照**）换 CANN 9.1.0 镜像后 transport `ret=0` 且 PD 跑通"。

### F6. ★ 跨实验对照：口径选错会得出**反向**结论

两条硬口径（详见 `bench-metrics.md` §1.7）：

1. **只比 `hits_per_req`（`Δhits/Δreqs_ok`），不比 `hit_rate`**。
   `hit_rate` 的分母是提示 token 总数，随 prompt 模板变化。实测同一引擎：
   4-shot 模板（4692 tok/req）64.82% vs 裸 chat 模板（3269 tok/req）93.03%，
   而 `hits_per_req` 是 **3041.58 vs 3041.28**——几乎完全一样。
   只看 `hit_rate` 会得出"修复让命中率大涨 28 个百分点"的错误结论。
2. **饱和的口径没有区分力**。基线已贴上限时，它只能证明"功能可用"，不能证明"有无差异"。
   本次实例：GSM8K 公共前缀那组两边都到共享前缀的 95%（饱和），据此写下"目标修复无增益"
   ——**结论是错的**；换成有余量的 `prefix_repetition` 口径（基线 31%~62%），
   增益立刻显出来，且效应量恰好是一个 Mamba 对齐页（1024 token）。

**可迁移做法**：选口径前先估动态范围；**把 `Δhits` 除以「命中者条数」**（cold=N−1、warm=N），
若整除零残差，那个商就是每条请求实际复用的 token 数——两个实验一减就是**确定的效应量**。

### F7. ★ 测量被故障阻断时，换口径而不是绕开它

**现象**：要测的那一轮（如 warm）一跑引擎就死，于是目标数字根本测不出来。

**处置**（完整版见 SKILL.md 阶段 5"测量本身被故障阻断时怎么办"）：
① **不许改引擎参数去掩盖**（调大批量/降并发/加重试都是偷偷改变故障条件）；
② 驱动层隔离：每个 arm 独占全新 P/D，顺带让每组都有真正的 cold 轮；
③ 换仍然能回答原问题的口径（cold 轮的 `hits_per_req` 已接近稳态，可用作主结果）；
④ 把故障本身写成结论 + "按区分力排序的下一步"；
⑤ 判别实验尽量在**同一次服务生命周期**里 A/B，把会崩的那组**放最后**，
   只改一个变量；⑥ 给出**反证**。

---

## G. 运行期崩溃（现场已定位的一例）

### G1. ★ 整条 prompt 全命中前缀缓存 → 上游 `assert num_new_tokens > 0` 打死引擎

**现象**：cold 轮（服务刚重启的第一遍）100/100 成功；**warm 轮**（同一批请求的第二遍）
第 1 条成功、其余全 500，P 引擎死亡（`Connection refused`）。5 个 workload 里 4 个复现，
**包括命中为 0 的"无前缀"组**（它的 warm 轮整条 prompt 被缓存 → 全命中）。

**首错**（栈经 `vllm_ascend/patch/platform/patch_balance_schedule.py:166`，
但那一行是 `return super().schedule(...)`——DP=1 时纯透传，**断言在上游 vLLM**）：

```
File ".../vllm/v1/core/sched/scheduler.py", line 999, in schedule
    assert num_new_tokens > 0
AssertionError  →  EngineDeadError  →  APIServer 退出（D 不受影响）
```

**机制**（判别实验已定，`--tail-tokens N` 做同会话 A/B）：

```
num_new_tokens = request.num_tokens - num_computed_tokens
```

整条 prompt 都被命中时 `num_computed_tokens == num_tokens` → `num_new_tokens = 0`
→ `min(0, request_token_budget) = 0` → 断言必然触发。上游 scheduler **没有
"整条 prompt 全命中"这个分支**。

判别实验结果（只改"留下多少个新 token"一个变量）：

| 组 | new/req | 结果 |
| --- | --- | --- |
| 加**逐条唯一**尾巴 | 47.5 | ✅ 100/100 |
| 整条全命中（对照） | **0** | ❌ 崩 |

**新 token 更多的那组反而活** → 排除"预算穿透"（`input_budget − draft_slots ≤ 0`）这类
与工作量相关的假设。**注意尾巴必须逐条唯一**：尾巴相同的话第 1 条会把它缓存住，
后面又变成全命中，实验就白做了。

**与 #16449 同源**（这条最值得记住）：
#16449 在**纯生产者**上取消了 EAGLE 尾块丢弃——那**既是**"每条多保留一个 Mamba 对齐页"
（可观测收益）的来源，**也正是**"至少有一个块要重算、`num_new_tokens > 0`"的隐含保证。
去掉它就让"全命中"成为可能 → 撞断言。
**反证吻合**：不含 #16449 的对照在同样 warm 轮里每条仍剩 287~704 个新 token，**永不为 0**，
因此永不触发（它确实没有这个现象）。

**修复方向**：给上游 `scheduler.py` 的 `num_new_tokens == 0` 补分支（全命中请求按 1 个 token
的占位调度），或在 vllm-ascend 侧于纯生产者全命中时保留 1 个 token 的重算。
**不建议回退 #16449** —— 收益与崩溃是同一枚硬币的两面，回退会把收益一起丢掉。

**可迁移判断**：命中率类测评里如果"warm 轮必崩、cold 轮必活"，先查
`request.num_tokens - num_computed_tokens` 是否被压到 0，而不是去查内存/并发/预算。

---

## H. 2026-09-24 追加：MRv2 + PD + 混合 Mamba，以及若干"口径"修正

来源：一次 `PR#17445`（修 `PR#17128` 的 MRv2 精度问题）的验证任务，A3 单机 PD，
模型 `Qwen3.6-35B-A3B`（hybrid Mamba + MTP，40 层，`mtp_num_hidden_layers=1`）。
下面每条都带现场证据，可直接照查。

### H1. ★ MRv2 + PD + 混合 Mamba：连接器拿不到 conv/ssm（每层只有 1 个地址）

**现象**：MRv2（`VLLM_USE_V2_MODEL_RUNNER=1`）下 D 节点每个 TP rank 都报

```
ERROR mooncake_connector.py:741] Failed to transfer KV cache for request cmpl-...
ValueError: not enough values to unpack (expected 2, got 1)
  File mooncake_connector.py:1215, in _append_mamba_transfer_meta
    remote_conv_addr, remote_ssm_addr = dst_layer_base_addr[:2]
```

Mamba state 传不过去 → D 节点缺 state 解码 → **输出乱码**。同一 prompt 经 proxy：

| 组 | 输出 | `not enough values` |
| --- | --- | --- |
| MRv2（坏） | `a comprehensive guide to the history of the United States...` | 8（4 rank × 2） |
| MRv2（打下面 workaround 后） | `Paris, a city renowned for...` | 0 |
| MRv1（参考，同参数） | `Paris, a city renowned for...` | 0 |

**根因**：vllm-ascend 的 `patch/worker/patch_v2/patch_attn_utils.py` 里有个包装器，
把每层缓存元组**压成第一个元素**：

```python
def _ascend_init_kv_cache(*args, **kwargs):
    d = _orig_init_kv_cache(*args, **kwargs)
    return {name: (v[0] if isinstance(v, (tuple, list)) and v else v) for name, v in d.items()}
```

而 vLLM 的 `GPUModelRunner.initialize_kv_cache` 里**同一个 dict 既用于 `self.kv_caches`，
也直接交给 `get_kv_connector(..., kv_caches_dict)`**；连接器的 mamba 分支要 conv/ssm 两个地址。
逐层实测（DEBUG 日志解析 `Mooncake register kv caches metadata` 的 `kv_caches_base_addr` 长度）：

- **MRv1：40 层每层 2 个**（走 `worker/model_runner_v1.py` 自己的缓存初始化，不经过那层包装）→ 正常
- **MRv2：40 层每层 1 个** → 连接器解包失败

**为什么只有 MRv2 中招**：纯 attention 模型在 MRv2 下每层也是 1 个地址，但连接器的 attention 分支
本就按 1 个地址处理；**只有 hybrid Mamba 模型才会踩到**，所以不容易被更早发现。

**workaround（两处，都不碰被测文件）**：
① 包装器改成默认原样返回（保住元组），留一个环境变量恢复旧行为以便 A/B；
② vLLM 侧把 `self.kv_caches = [cache for ... if cache.device == self.device]`
   里的 `.device` 判断改成**元组安全**取首元素（只做 ① 会撞
   `AttributeError: 'tuple' object has no attribute 'device'`）。
**护栏**：绝不碰被测文件；补丁必须可逆（env 门控）；效果要用"逐层地址数探针 + 冒烟内容断言"自证。

**与既有案例的关系（别当成两个问题）**：`case-mamba-apc-mtp-pd.md` 里那例 MRv2 崩溃
（`copy_kv_cache_blocks_inplace` → `'tuple' object has no attribute 'device'`）与本条**同源** ——
都是"MRv2 的 Ascend 混合缓存保留了 tuple/list 结构，而上游某处假设单 tensor"。
以后遇到 MRv2 + hybrid 模型的 `.device` / 解包类报错，先往这个方向查，不要在模型实现里找原因。
### H2. ★ 门禁 4 只断言"有返回"会漏掉真 bug —— 必须断言**输出内容**

上例里，坏的那一套 **HTTP 200、有正常返回体、`Application startup complete` ≥1、
`install AscendDirectTransport` ≥1、`network port is down` = 0** —— 门禁 4 现有判据**全部通过**，
但输出是乱码。真实信号只有两条：D 日志的传输错误计数，和"内容不对"。

**结论**：门禁 4 的判据要补第三类——**内容判据**：

```bash
# 冒烟必须断言内容，而不是"有没有返回"
curl -s .../v1/completions -d '{"prompt":"The capital of France is","max_tokens":16,"temperature":0}'   | grep -q Paris || echo "!! 冒烟内容不对，别往下测"
# 并且把传输错误计数断言为 0
grep -c 'not enough values to unpack' <D 日志>     # 必须 0
grep -c 'Failed to transfer KV cache' <D 日志>     # 必须 0
```

### H3. `npu-smi` 的 Process name 列在容器化进程上可能**为空** → 归属验收要兜底

技能要求"`npu-smi info | grep $OWNER` 这条过了才算数"。本次实测**返回 0 行**，
而同一时刻 `ps -eo comm` 里 `b00934843::Worker_TP0` 等 15 个进程都在：

```
| 0  0 | 404597 |                    | 44762 | 30828 |   ← 有 host PID、有容器内 PID，Process name 是空的
```

（对照：非容器进程在 npu-smi 里是有名字的，如 `z00940016Engi`。）
所以这一列**不是**可靠的验收面。兜底顺序：`ps -eo comm,args` → 容器名 → 服务台账 → `docker top <容器>`。

### H4. ★ 精度打分器必须统一，且**千分位逗号必须归一化**（同名结论差 1.67pp）

同一份 GSM8K 预测，两个打分器给出：

| 运行 | 不归一化逗号 | 归一化逗号 | 差 | 含逗号答案 |
| --- | --- | --- | --- | --- |
| MRv2 关 MTP | 96.00% | **97.67%** | +1.67 | 4/300 |
| MRv2 开 MTP | 95.67% | **97.33%** | +1.66 | 5/300 |
| 修复前对照 | 95.00% | **96.00%** | +1.00 | 2/300 |

原因：模型写 `The answer is 70,000`，而抽取用的 `NUM_RE`/`ANSWER_RE` 不归一化逗号 → 抽成 `70` → 判错。
**这正是技能 E4/E11 说的"换打分器把结论换掉"**，但技能自带的 `31_rescore_gsm8k.py` 就有这个缺陷。

处置：① 全流程只用**一个** canonical scorer，并且它的实现要被别的脚本 `import` 复用（避免各写一份）；
② `gold` 与 `prediction` 都要 `replace(",", "")`；③ 报告里写清用的是哪个口径，
AISBench 官方口径可以并列但不要当主结论。

> 注意：这类"逗号/单位/格式"问题只在**模型会输出长数字**时暴露。GPQA 是字母选项，天然没有这个问题
> —— 所以"换数据集"不等于"换了打分器"，别用 GPQA 的好结果反推 GSM8K 的口径没问题。

### H5. `00_env.sh` 的 `${VAR:-默认}` 是**结构性陷阱**

技能要求所有脚本用环境变量参数化，而 `00_env.sh` 里全是 `${VAR:-默认}`。于是：

- 在 `source 00_env.sh` **之后**写 `export GPU_MEM_UTIL=0.55` **不生效**（`:-` 只在未设时取默认值）。
  本次并行起两套 PD 时就这么踩了：第一次实际用了 0.72，靠启动脚本打印的**生效值**才发现并重启修正。
- 在**兄弟脚本**里定义的开关（如只在 `30_launch_pd.sh` 里有默认值的 `ENFORCE_EAGER`），
  被 `50_run_accuracy.sh` 引用时 `set -u` 会直接报 `unbound variable`。

规则：① 新开关**必须加进 `00_env.sh`**；② 覆盖**必须在 source 之前**；
③ 每个阶段脚本都打印一次**生效值**（本次就是靠这个发现 0.72 的）。

### H6. 同一棵源码树**二次**增量编会踩陈旧目标文件

第一次全量编译成功，改一个 Python 文件后重编 wheel 却失败在
`vllm_ascend_kernels_preprocess` 步骤：

```
ld.lld: error: .../bgmv_expand.cpp.o: unknown file type
subprocess.CalledProcessError: Command '['cmake','--build','.','-j=64','--target=vllm_ascend_C']'
  returned non-zero exit status 2
```

技能只警告过"复用别的路径留下的 `CMakeCache.txt`"，没覆盖"同一棵树再来一次"。
处置（按代价排序）：① **纯 Python 改动不必重编** —— 直接改已安装包，与重编等价（C++ 产物未变），
但要在报告里写明；② 想重编就先清 `build/temp.*` / 那个 external project 目录。

### H7. 探针的**导入顺序**会造出假故障

直接 `import vllm_ascend.worker.model_runner_v1` 得到
`ImportError: cannot import name 'DeviceOperator' from partially initialized module ... (most likely due to a circular import)`，
看着像代码坏了；**按服务的导入路径**（先 `import vllm_ascend` 触发平台注册）再导 worker 则完全正常。
规则：探针的导入顺序要与服务一致，否则会把"我探针写错了"记成"代码坏了"。

**★ 2026-09-25 补充：探针里的 import 路径会随版本漂移。** 本次探针两次挂在同一个地方：

```
ImportError: cannot import name 'FlexibleArgumentParser' from 'vllm.utils'
```

- `FlexibleArgumentParser` 在 v0.30.0 位于 `vllm.utils.argparse_utils`（`vllm.utils` 只做转发/重导出，
  且会随版本变），而 `EngineArgs.add_cli_args(parser)` 的形参标注引用的是它。
- 同理，`KVCacheConfig` / `FullAttentionSpec` / `MambaSpec` 等类型在 **`vllm.v1.kv_cache_interface`**
  （**不是** `vllm.v1.core.kv_cache_interface` —— 后者在本次基线里不存在）。

**处置**：探针里对这些位置做**多路径 try/import**，并且**先读服务/测试文件里怎么导的**
（`tests/ut/...` 的 import 段是权威样例，它必须能跑）；不要凭记忆写 import。
一条经验：探针报 `cannot import name` 时，**先 grep 目标 tree 里该符号的真实位置**，再改探针，
不要急着怀疑被测代码。

### H8. 宿主机 / 容器同名路径混淆 + 内联 ssh 脚本的**静默空输出**（两条老坑的实例账）

- 在宿主机上 `ls`/`sed` 容器的 `/usr/local/python3.11.10/.../site-packages/...`，得到
  `No such file or directory` —— 一度差点得出"安装的包不见了"的错误结论。
  **看到 No such file 或空输出时，先怀疑自己漏了 `docker exec`。**
- 本次至少 5 次把 python/grep 内联进 `ssh "..."`，失败形态**全是静默空输出**：
  `grep -c` 因转义引号返回空（把"命中 N 次"读成 0）；`awk '{print $2}'` 取列取空导致误读 NPU 占用；
  `docker exec bash -c "...(含括号)..."` 直接语法错。
  技能说"远端动作一律写成脚本文件传过去执行"是对的，**照着做**。

### H9. ★ `--enforce-eager` 既慢、又可能把被测条件抽掉（图模式口径）

**代价**：Ascend decode 单步计算量小，eager 下每步的算子下发/同步开销占比很高，吞吐明显下降。
**更严重的是**：若被测问题本身就是关于**图分发**的（如同批次的 `PR#17128`——让被重分类的
decode 批次命中 `FULL_DECODE_ONLY` 图），加 `--enforce-eager` 会把那条路径整个跳过，
测出来的"没问题"没有意义。

**判据（开工前问一句）**：**我要验的代码分支，在 eager 下还会执行吗？** 不会 → 必须开图模式。

**处置**：不写 `--enforce-eager`，显式给
`--compilation-config '{"cudagraph_mode":"FULL_DECODE_ONLY"}'`；只有确认图本身有问题时才临时退回。

**图模式的两个代价 / 坑**：
- 起服务更慢（torch.compile + 图捕获 → ready 要几分钟）；`VLLM_ENGINE_READY_TIMEOUT_S` 给够（3600），
  别把"还在编图"当卡死。
- 日志出现 `NPU Triton causal_conv1d_update is unavailable ... falling back to the PyTorch
  implementation, which syncs per request and therefore stalls ACL graph capture at decode-FULL`
  时，说明算子缺失导致回退、**图捕获被拖住**：它不报错（服务照起），但会吃掉大部分图模式收益。
- `Skipping npugraph_ex cache for graph containing Triton kernels` 属于编译缓存策略，不是故障。

**实测量级（图模式；GPQA 198 题 @ max 4096、batch 8、两套 PD 并行）**：峰值生成吞吐
**563 / 679 tokens/s**、墙钟 **954s / 799s**。对照：同一技能上个任务 `--enforce-eager`
跑同样 198 题 @ max 2048 花了 2844s —— runner / 版本 / 预算都不同，**不可直接比**，仅作量级参考。

---

## I. 2026-09-25 追加：启动与重启（A5 单实例现场）

这一节来自一次**单实例**（无 `--kv-transfer-config`）验证任务。三条规则在 PD 形态下同样适用，
其中 I1 是本次最贵的一个坑。

### I1. ★ 引擎卡在 `profile_run` 起来不来 —— 间歇性，约 18 分钟后 `vector core timeout`

**现象（判据签名，按出现顺序）**：

1. worker 日志停在 `INFO ... [monitor.py:81] Initial profiling/warmup run took ...` 之后**再无输出**；
2. 只有 `EngineCore` 每 60 s 刷一条
   `No available shared memory broadcast block found in 60 seconds. This typically happens when
   some processes are hanging or doing some time-consuming work`；
3. **约 18 分钟**后（≈`HCCL_EXEC_TIMEOUT` 默认 1200 s）全 rank 同时报：

   ```
   EZ9999 ... there is an aivec error exception ... errorStr: timeout or trap error. subErrType: 0x4
   An error occurred in the kernel task, retCode=0x30, [vector core timeout]
   rtStreamSynchronize execution failed, reason=vector core timeout
   [Rank N] HCCL watchdog thread terminated with exception
   RuntimeError: ACL stream synchronize failed, error code:507034
   ```

   栈落在 `gpu_model_runner.py::profile_run → _dummy_sampler_run → hidden_states[logit_indices]`。

**关键认识**：**"约 18 分钟"这个量级是 `HCCL_EXEC_TIMEOUT` 到点的形状，不是硬件故障。**
把 `--max-num-batched-tokens` 从 8192 降到 4096 **不改变**失败时间 → 说明不是"算得慢"，是**卡住**。

**已排除的变量（不要再二分这些）**：

| 变量 | 试过 | 结论 |
| --- | --- | --- |
| MTP 开关 | 开 / 关 | 无关 |
| `--limit-mm-per-prompt {"image":0,"video":0}` | 开 / 关 | 无关 |
| `--max-num-batched-tokens` | 8192 / 4096 | 无关（失败仍在 ~18 min） |
| TP | 4 / 2 | 无关 |
| `TASK_QUEUE_ENABLE=1` | 设 / 不设 | 无关 |
| `gpu-memory-utilization` / `max-num-seqs` / 显式 `cudagraph_capture_sizes` | 各种组合 | 无关 |
| retention 生效值 | `0` / 强制 `None` | 无关（挂死发生在该字段被读取之前） |
| 设备组 | `0-3` / `2,3` / `4,5` / `6,7` | 无关 |
| 同机**其他租户**的作业 | 在 / 不在 | 无关（对方退出后仍失败） |

**相关但非充分**：**同时启动 2–3 个服务时必挂**；单独起一个**也仍有约一半概率**挂。
→ **处置：串行起服务（一次一个），并把"启动失败"先当间歇故障处理，不要立刻改参数。**

**怎么证明它与你改的代码无关**（这一步经常被跳过，但能立刻排除"是我的锅"）：
挂死发生在被测代码路径**之前**。用 §阶段 5"外部挂钩"那个 `sitecustomize` 探针打一行日志即可
—— 本次挂死的多次日志里 `PROBE` 出现 **0 次**，说明 coordinator 根本没被构造到。

**候选代码点（未定界，仅供下一步）**：`_dummy_sampler_run` 里
`logit_indices = np.cumsum(num_scheduled_tokens) - 1` 的上界是 `max_num_tokens - 1`，
而上游 `profile_run` 传进来的 `last_hidden_states` 行数由
`self._dummy_run(self.max_num_tokens, is_profile=True)` 决定；有 MTP / 多模态时两者是否恒等值得实测
（在 `_dummy_sampler_run` 前后打印两个 shape 即可，成本一次启动）。

**按区分力排序的下一步**：

1. 换一个**非源码构建**的同版本镜像复跑同一命令 → 区分"本次构建引入"还是"版本组合本身"；
2. 关掉 `--mamba-cache-mode align` / `--prefix-match-unit 16`（让 profile run 走默认 mamba 路径）
   → 区分是否 hybrid Mamba 的 profile 路径特有；
3. `py-spy dump` 抓挂死时的 Python 栈 → 区分"循环等待"与"单算子长跑"。

### I2. 重启报 `Free memory on device (X/Y GiB) ... less than desired GPU memory utilization`

**现象**：`ValueError: Free memory on device (26.55/123.25 GiB) on startup is less than desired
GPU memory utilization (0.9, 110.93 GiB)`。

**根因**：**Ascend 驱动异步回收**已退出进程的显存。杀完进程立刻重启，旧占用还在，
新进程看到的空闲显存不足。**这不是配置错误**，也不是"别人占了卡"。

**处置**：重启前轮询到目标卡基本空闲再起：

```bash
python scripts/12_free_mem.py     # 逐卡 free/total GiB（torch_npu.mem_get_info）
# 判据：目标卡 free 接近 total（本次等 free >= 0.92*total）
```

**反例警示**：**不要**为了让它起来而调低 `--gpu-memory-utilization` —— 那是把"环境竞态"
改成了"被测口径变化"，之后所有性能数字都不再可比。

### I3. 同容器多服务：`EI0020 Failed to enable listening for the NPU network adapter socket`

**现象**（在 `EngineCore` 日志里，全 rank 一起失败）：

```
Communication_Error_Bind_IP_Port(EI0020): Failed to enable listening for the NPU network adapter socket.
RuntimeError: Engine core initialization failed. Failed core proc(s): {}
```

**根因**：同一容器里跑**多个互相独立的 `vllm serve`** 时，它们共用同一个 `HCCL_IF_IP`，
都要在 NPU 网口上开监听 socket，端口撞车。
（**注意**这与"PD 成对部署实测不需要额外设 HCCL 基端口"不矛盾 —— 那句话的前提是
一套 P/D 内部的两个人；**多个独立服务**是另一个场景。）

**处置**：给每个服务一个不同的 `HCCL_IF_BASE_PORT`：

```bash
HCCL_IF_BASE_PORT=60000  vllm serve ... --port 18100
HCCL_IF_BASE_PORT=61000  vllm serve ... --port 18200
```

**与 I1 连起来看**：同容器并发起服务会同时踩 I1（挂死）和 I3（socket 冲突），
所以"**一次只起一个**"既是 I1 的处置，也顺手避开 I3。

---

## J. 2026-09-25 追加："我到底在跑哪份代码"

### J1. ★ 从源码树目录启动服务 → 已安装的 wheel 包被遮蔽

**现象**：`vllm` 是 **editable**（指向源码树）、`vllm-ascend` 是 **wheel**（装在 site-packages）时，
在 `/workspace/build/vllm-ascend` 里执行 `vllm serve` 或 `python -c "import vllm_ascend"`，
`vllm_ascend.__file__` 指向**源码树**而不是 site-packages。门禁于是在"错的代码"上通过
（源码树里有目标修复 ≠ 装上的包里有）。

**根因**：Python 把**当前工作目录 / 脚本目录**排在最前，与是否 editable 无关。

**处置**：启动脚本与门禁脚本在 import 之前先 `cd` 到一个**中性目录**：

```bash
cd "$WORK_ROOT" || exit 1        # ★ 必须在 import / vllm serve 之前
vllm serve ...
```

**验收（门禁 2 里加一行）**：

```bash
python -c "import vllm, vllm_ascend; print(vllm.__file__); print(vllm_ascend.__file__)"
# 期望：vllm -> 源码树（editable）；vllm_ascend -> site-packages
```

**与 B8 的关系**：B8 讲"改哪个文件才生效"，本条讲"**你此刻 import 到的是哪一个**"——
两个问题互为前提，一起看。

### J2. 装完之后新旧 `dist-info` 并存 → 版本元数据不确定

**现象**：`pip install --force-reinstall <wheel>` 打印
`Can't uninstall 'vllm_ascend'. No files were found to uninstall.`，但不报错、继续装了。
之后 `importlib.metadata.version("vllm-ascend")` 的结果**不确定**（取决于遍历顺序），
因为 site-packages 里同时存在：

```
vllm_ascend-<旧版本>.dist-info/   ← 镜像自带，RECORD 不完整所以卸不掉
vllm_ascend-<新版本>.dist-info/   ← 本次构建
```

**根因**：镜像里旧包的 `RECORD` 不完整，pip 只能覆盖文件、留下元数据。

**处置**：确认后**手工删掉旧 dist-info**，并把它做成门禁的一条：

```bash
ls -d $SP/vllm_ascend-*.dist-info          # 期望：只有一个
python -c "import importlib.metadata as m; print(m.version('vllm-ascend'))"
```

**为什么值钱**：这是"编了 N 分钟、装上去、行为还是旧的"的经典成因之一，
与 J1 是同一类症状的不同来源。

### J3. A5 / ascend950：`skip vllm_ascend_kernels` **不代表**跳过 ops 构建

**现象**：构建日志先打印 `A5 hardware detected: disabling MLAPO operators` /
`Hardware ascend950 detected: skip vllm_ascend_kernels compile`（来自根 `CMakeLists.txt`，
那是 **pybind11 扩展**那个 target），很容易据此以为"A5 不需要 ops 包、也就不需要第三方依赖"。
**但随后 `csrc/build_aclnn.sh` 仍会跑 `build.sh --pkg --ops=... --soc=ascend950`**，
编译 20+ 个自定义算子，于是**照样需要 B6 的全部第三方依赖**。

**失败形态很慢、容易误判成挂死**：依赖没铺时，`git submodule` / `FetchContent` 会去 gitcode 连，
**静默等 ~135 s × 2 次**，然后才报：

```
[build_aclnn] fetch failed
Error running build_aclnn.sh: Command '[...]' returned non-zero exit status 1
```

**处置**：

- 按 B6 预置第三方依赖，**在进编译前逐项断言**（`21_build_vllm_ascend.sh` 的 `[3.9/6]`）。
- catlass 有个省事的点：`setup_catlass_dependency` **只在
  `csrc/third_party/catlass/include` 不存在时**才去 `git submodule update`。
  所以**把 `include/` 铺上就能让 fetch 整段被跳过**（仓库里那个空目录是正常的，
  不是"缓存被误删"）。catlass commit 要与 `.gitmodules` 里钉的一致。

---

## K. 2026-09-25 追加：上游归属 —— 别把 release 分支的行为当成本环境事实

这一节的教训来自"代码改对了、但把上游讲错了"：**同一盲点连踩两次**。

### K1. ★ 上游同一个问题可能在 main 与 release 分支用**不同方式**解决

本次实例（`prefix_cache_retention_interval`）：

- main 线把配置提升为真字段、并删除了同名环境变量（vllm #52216、#55353）；
- **症状**（`0` 的 Mamba 检查点落不到 EAGLE 的 resume 位置 → sparse retention 永不复用）
  在 **main 上由机制侧修复**：vllm #54713（retain both replay boundaries）、
  vllm #53945（新增 opt-in 开关，默认关）；
- 同一症状在 **`releases/v0.29.0` 上改用另一条路**：把未显式传参的默认值改成 dense
  （vllm #55760、#55861）。

**两条后果**：

1. 读到 release 分支的解法，**不等于** main 缺这个能力 —— 不要写成"main 没有 X"；
2. 更不要拿 release 分支的行为去推**日志文案**或**取值**（本次"应该出现 dense 日志"的预期
   就是这么来的；实际不出现，而且**不出现才是正确**的）。

### K2. 判据：先问"它在哪个分支"，再分清"取值来源"与"机制"

```bash
# ahead_by==0 才表示 HEAD 是 BASE 的祖先 —— gh compare 的语义很容易读反，别凭印象
gh api repos/<org>/<repo>/compare/<BASE>...<HEAD> --jq '{status,ahead_by,behind_by}'
# 更省事：直接看 PR 的 base 分支
gh api repos/<org>/<repo>/pulls/<N> --jq '{number,title,base:.base.ref,merged_at}'
```

描述上游行为时**分两层写**，混在一起就会推出错结论：

| 层 | 问法 | 本次答案 |
| --- | --- | --- |
| **取值来源** | 这个值从哪儿解析出来？默认多少？ | main：`CacheConfig` 默认 `0`，不按模型 / EAGLE 调整 |
| **机制可达** | 拿到这个值之后，机制上能不能命中？ | main：能（#54713 / #53945），实测 sparse 也命中 |

### K3. 把 K1 / K2 做成开工前的一次性动作

回 §阶段 0 的**门禁 0-B**：把任务书里每条"预期"标成
**预期 → 在哪个分支 / commit 上成立 → 本次基线是否满足**。不满足的先记为待验证假设，
不要当成事实去设计实验。
