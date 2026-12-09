---
name: vllm-ascend-pd-runbook
description: 在 Ascend（A3/A5 等）上端到端拉起 vLLM 推理服务并做测评/问题复现：起容器 → 按指定 commit 源码编译 vLLM 与 vLLM-Ascend → PD 分离（MooncakeConnector）或单实例部署 → 前缀缓存命中率 / TTFT-TPOT-ITL / 精度测评 → 复现或对照某个问题。凡涉及 vllm-ascend、PD 分离、kv-transfer/Mooncake、APC/prefix cache、MTP/EAGLE、Mamba 混合模型、AISBench 前缀数据集、Ascend 源码编译与 CANN 版本选型时都应使用本 skill，即使对方没有明说"按流程来"。
---

# Ascend 上 vLLM 服务端到端拉起、测评与问题复现

主线是六段：**预检 → 起容器 → 编译 → 拉服务 → 测评 → 复现/对照**。
每一段都有一个"门禁"——门禁不过就继续往下做只会浪费时间，因为失败会在更靠后的阶段以更难归因的形式出现。

本 skill 的经验来自一次真实任务：在 A3 上用 vLLM v0.29.0 + vLLM-Ascend main 部署
Qwen3.6-35B-A3B（hybrid Mamba/GDN + MoE），验证"APC + MTP 下前缀缓存命中率是否为 0"。
原始记录见参考文件里的案例。
（2026-09-25 又在 A5 上做了单实例形态的验证任务，补充了 §阶段 0 的门禁 0-A/0-B、
§阶段 3 的三条硬规则、以及 `pitfalls.md` 的 I / J / K 三节。）

## 先路由：本次是 PD 还是单实例

**这两种形态用到的门禁和脚本不一样，先定下来再往下读**，否则会把 PD 专用内容当成必做项：

| 本次形态 | 要做的门禁 | 明确**不**适用 |
| --- | --- | --- |
| PD 分离（`--kv-transfer-config` + Mooncake） | 门禁 1 / 2 / 3（mooncake TE 探针）/ 4 | — |
| **单实例**（只有一个 `vllm serve`） | 门禁 1 / 2 / 4；**加做** `scripts/11_gate_torch_hccl.py`（TP 组内能否通信） | **门禁 3（mooncake TE）不需要**；proxy、`kv_port`、`engine_id`、P/D 端口分离都不用 |

单实例形态下 `00_env.sh` 里的 `P_DEV` / `D_DEV` / `P_PORT` / `D_PORT` / `PROXY_PORT` 只是占位，
真正重要的是 `DEV`（一组卡）、`PORT`、`TP`；也不需要给 `LD_LIBRARY_PATH` 加 mooncake 目录。
单实例自己的两个高频故障（引擎卡在 profile run 起不来、重启太早撞显存回收竞态）见
§阶段 3 的硬规则与 `pitfalls.md` **I 节**。

## 为什么强调"门禁"

这次任务里最贵的三次返工，全部是把"可提前验证的事"放到了后面：

- 没先确认镜像里的 vLLM 版本，编译完才发现镜像自带版本不含目标修复；
- 没先确认 CANN 版本，PD 跑到 KV 传输才失败，误判成"机器网络不可用"；
- 没对齐网络/参数口径，把配置问题当成被测问题。

所以下面每个门禁都尽量做成**一条命令、明确输出**。先跑门禁，再干活。

---

## 阶段 0：预检（只读，不动任何东西）

把不确定信息一次性收齐，后面就能连续作业。至少确认：

| 项 | 怎么拿 |
| --- | --- |
| 主机、SSH、是否 root | `ssh <host> 'hostname; whoami'` |
| NPU 拓扑与空闲卡 | `npu-smi info`、`npu-smi info -t topo`、`npu-smi info -t proc-mem` |
| 镜像/容器 | `docker images \| grep vllm`、`docker ps -a` |
| 端口占用 | `ss -ltn`（注意 `--net=host` 时宿主机端口是全局的） |
| **★ 本次源码目录 / checkout** | **必须向用户确认，不要因为路径名像就假设**。同一工号下常有多个 checkout（如 `code/<repo>` 是**上一次**任务的、`code/main2main/<repo>` 才是本次的），拿错会一路错到编译完才发现不含目标修复。确认后记下 `rev-parse HEAD` 并**当场 grep 目标修复的代码特征** |
| 源码与 commit | `git -C <repo> rev-parse --short HEAD`、`git branch --show-current`、`git status --short` |
| 权重可见 | `ls <weights>`、看 `config.json` 的 `architectures` / `layer_types` |
| **★ 任务书/PR 给的"预期"** | 逐条标注它**在哪个上游分支/commit 上成立**——见下面**门禁 0-B**。预期常来自上游 release 分支，直接当成本环境事实会白查半天 |
| **★ 本机型/本模型的现成可用脚本** | 见下面**门禁 0-A**。**先抄一份正在跑的，再改你要改的那一个变量** |
| **工号（归属标记）** | 你自己的工号。全程要打进进程名、容器名和服务台账——见阶段 3 的"进程归属标记" |
| **NPU 网络** | `hccn_tool -i <i> -link -g` / `-optical -g`（见阶段 3 门禁） |
| 网络可达性 | 无公网是常态：先按"全离线"设计 |

模型结构决定后面所有取舍：`layer_types` 里出现 `linear_attention`（GatedDeltaNet 类）就是
hybrid Mamba 模型，它才有"mamba state 检查点"这套东西；`mtp_num_hidden_layers` 决定能否开 MTP。
先读 `config.json`，别猜。

**别复用上一次任务的具体值**（**源码目录 / checkout**、设备号、端口、镜像 tag、权重路径）。
这些必须来自本次任务。其中**源码目录最容易拿错**——它不像端口那样会立刻报错，
而是编完才发现「编出来的东西不含目标修复」，白费一整轮编译。

**远端动作一律写成脚本文件传过去执行，不要在 `ssh "..."` 里塞内联 python / 复杂 grep**
（引号转义极易在中途折断，而且失败形态是"命令没跑"或"跑错东西"，都很隐蔽）。
需要一条探针就写一个 `NN_probe_xxx.sh`，跑完留在 `scripts/` 里当证据。

### 门禁 0-A：先找一份"正在跑"的脚本（最省时间的一步）

**先抄，再改。** 在这类现场自造参数是纯赌博：模型 / 机型 / 驱动组合下有一堆互相牵制的
隐含取值（`TASK_QUEUE_ENABLE`、`HCCL_BUFFSIZE`、`gpu-memory-utilization`、`max-num-seqs`、
`cudagraph_capture_sizes`、MTP 的 `num_speculative_tokens`…），逐个试错每次要付十几分钟起服务。
同一台机器上通常已经有人在跑同一个模型，**先把它找出来**：

```bash
# 按模型名找现成脚本
grep -rl "<模型名，如 Qwen3.5-27B>" \
    /mnt/share/*/code/*/*.sh /mnt/share/*/*.sh /mnt/share/*/code/*/*/*.sh 2>/dev/null
# 再看它们的 serve 行与 export
for f in <命中的脚本>; do echo "### $f"; grep -E '^export|vllm serve|^\s+--' "$f"; done
```

2026-09-25 实测：同一份源码，自造参数**反复起不来**，照抄现成脚本后**一次起来**。
抄进来之后只改本次真正要变的那个量（例如 `--prefix-cache-retention-interval`），
其余保持与现成脚本一致，并在报告里注明"配置取自 `<脚本路径>`"。

### 门禁 0-B：把任务书给的"预期"逐条标注上游归属

任务书、PR 描述、issue 里的"预期行为"**经常来自上游 release 分支或更早的 commit**。
直接当成"本环境事实"会造成两种浪费：把正常现象当 bug 查半天，或者照着不存在的分支写结论
（2026-09-25 两条预期都属此类，见 `pitfalls.md` K1/K2）。

开工前把每条预期标成三列：**预期 → 在哪个分支/commit 上成立 → 本次基线是否满足**。

```bash
# 判据：ahead_by==0 才表示 HEAD 是 BASE 的祖先（gh compare 的语义很容易读反）
gh api repos/<org>/<repo>/compare/<BASE>...<HEAD> --jq '{status,ahead_by,behind_by}'
```

更要紧的是把两层分开：**"配置取值从哪来"** 与 **"机制上是否可达"**。
上游同一个症状可能在 main 与 release 分支用**不同方式**解决（一边改默认值、一边改机制），
查到 release 分支的解法**不等于** main 缺这个能力。详见 `pitfalls.md` **K 节**。

---

## 阶段 1：起容器

用户通常给一条现成脚本（如 `start_container_a3.sh`）。它一般用 `-it` 前台运行，
无人值守时要改成 `-d ... sleep infinity`，否则 SSH 一断容器就退。

```bash
# 脚本原型（-it 版）
bash start_container_a3.sh <IMAGE> <NAME>
# 无人值守版：把结尾的 `-it $IMAGE bash` 换成 `-d $IMAGE sleep infinity`
docker run --name $NAME --privileged --security-opt seccomp=unconfined --net=host \
  --shm-size=500g --device /dev/davinci0 ... --device /dev/hisi_hdc \
  -w /workspace -v /home:/home -v /data:/data -v /mnt:/mnt \
  -v /usr/local/dcmi:/usr/local/dcmi \
  -v /usr/local/Ascend/driver/tools/hccn_tool:/usr/local/Ascend/driver/tools/hccn_tool \
  -v /usr/local/bin/npu-smi:/usr/local/bin/npu-smi \
  -v /usr/local/Ascend/driver/lib64/:/usr/local/Ascend/driver/lib64/ \
  -v /etc/hccn.conf:/etc/hccn.conf \
  -v /mnt/sfs_turbo/.cache:/root/.cache \
  -d $IMAGE sleep infinity
```

要点与解释：

- **`docker exec` 不走镜像 entrypoint**，CANN 环境变量不会自动加载，进容器后要手动
  `source /usr/local/Ascend/ascend-toolkit/set_env.sh` 等。这些脚本里常引用未定义变量，
  所以要**先 `set +u` 再 source**，否则报 `ZSH_VERSION: unbound variable` 直接退出。
- 容器被 `-it` 起过又退出后，`docker start <name>` 通常能让它复跑（它有 TTY）。
- `hccn.conf` 必须挂进去，否则后面 `hccn_tool` 与 Mooncake 都拿不到 NPU 网口信息。
- 先记下**容器内 CANN 版本**（`ls -d /usr/local/Ascend/cann-*`）。它是 PD 能否跑起来的第一变量，
  见阶段 3 门禁。

### 门禁 1：镜像自带的 vLLM 是不是你要的版本

镜像里预装的 vLLM 常常不是任务要求的版本。"容器内 vllm 已经是我要的版本了"这种转述
**必须自己验证**，因为判断依据是代码而不是版本号字符串：

```bash
python -c "import vllm; print(vllm.__version__, vllm.__file__)"
# 对"是否含某个修复"这类问题，直接 grep 代码特征，而不是看版本号
grep -c PREFIX_CACHE_RETENTION_INTERVAL_UNSET <site-packages>/vllm/engine/arg_utils.py
```

版本号不可信的场景：源码构建会得到 `0.29.1.dev0+g<hash>.d<date>.empty` 这类字符串，
`suffix` 里的 local 段由构建方式决定（`empty` 来自 `VLLM_TARGET_DEVICE=empty`）。
反过来也成立：**干净 git 树**构建出来可能正好是 `0.29.0+empty`，此时
`Version(vllm.__version__).public == Version("0.29.0")` 天然成立。
所以「源码构建必然不匹配」不准确，**实测一下** `Version(...).public` 再决定要不要设 `VLLM_VERSION`。

两个会让判据失效的细节（都实际踩过）：

- **★ 发行名 ≠ 模块名**：`importlib.metadata.version("mooncake")` 会报
  `PackageNotFoundError`，但 `import mooncake` 完全正常 —— 它的发行名是
  `mooncake-transfer-engine-npu`。**判「装没装」用 `import`，metadata 只用来报版本**。
  （vllm / vllm-ascend 恰好发行名=模块名，别把这个巧合当通则。）
- **★ 取路径必须 `2>/dev/null | tail -1`**：`$(python -c "import vllm; print(vllm.__file__)")`
  会把 vLLM 的插件日志（`INFO 09-23 ... Available plugins ...`）一起抓进变量，
  于是 `grep -c X "$VDIR/engine/arg_utils.py"` 报 `File name too long`、静默输出空值，
  **把「命中 4 次」读成「命中 0 次」**。

---

## 阶段 2：编译指定版本的 vLLM 与 vLLM-Ascend

### 先定版本配对，再动手

两个仓库有各自的"配对声明"，先读它们再决定 checkout 哪个 commit：

```bash
cat <vllm-ascend>/.github/vllm-main-verified.commit   # 与 main 配对的 vLLM commit
cat <vllm-ascend>/.github/vllm-release-tag.commit     # 与 release 配对的 vLLM tag
```

**这两个文件可能互相矛盾，也可能与实际能编过不一致**。真正可信的是：编过一次、跑起来过。
如果目标组合编不过或跑不起来，先把"到底哪个 vLLM 是这个 ascend commit 配的"这件事查清，
不要盲目改代码去迁就。

**★ 2026-09-24 补充：这两个文件还可能"互相自洽、却与实际 main tip 不符"。**
实测：`vllm-main-verified.commit = ced6857af` 与 `vllm-release-tag.commit = v0.30.0`
**是同一个 commit**（tag `v0.30.0` == `ced6857af`，之间 0 个提交），两份声明完全自洽；
但手上的 vLLM `main` tip 已比它多出 459 个提交，把 `vllm/v1/outputs.py` 里的 `RoutedExpertsLists`
删掉了，而 vllm-ascend main 的 `worker/model_runner_v1.py` 仍无条件 import 它 —— 于是
**即使只用 MRv2** 也会炸，因为 `worker.py` 在模块导入期就会拉起 `model_runner_v1`：

```
ImportError: cannot import name 'RoutedExpertsLists' from 'vllm.v1.outputs'
→ RuntimeError: Engine core initialization failed. Failed core proc(s): {}
```

所以"读配对声明"只是第一步。**在花二十几分钟编译之前，先花几秒做一次离线段位门禁**
（用你打算 checkout 的 vLLM，按**服务的导入路径**试一遍）：

```bash
python -c "import vllm_ascend, vllm_ascend.worker.worker, vllm_ascend.worker.model_runner_v1; print('import gate OK')"
```

不过就换成配对声明指的那个 commit（本次 `v0.30.0` / `ced6857af`，两者同一 commit）。
本次靠这一条把"编完二十分钟才发现起不来"提前成 0 成本发现。
（顺带：同一组合还有个**反向**的坑——vllm-ascend main 与 vLLM main tip 的其它 API 也可能对不上，
所以门禁要按"服务会 import 什么"来试，而不是只试 `import vllm_ascend`。）

### 编译 vLLM（Ascend 基座，`VLLM_TARGET_DEVICE=empty`）

```bash
cd <vllm-src>
VLLM_TARGET_DEVICE=empty python -m pip install -v -e . --no-build-isolation --no-deps
```

- `--no-build-isolation --no-deps`：无公网时的标准做法，依赖必须已在镜像里。
- 缺 `setuptools-rust` 就离线装（wheel 可能已随任务材料预置）。
- 源码在 NFS 上、属主不是 root 时，`setuptools_scm` 会因
  `fatal: detected dubious ownership` 导致元数据生成失败 → `git config --global --add safe.directory '*'`。
- **镜像自带 Rust 工具链时会卡死**：`cargo metadata` 在无公网下会静默挂住数分钟。
  处置：`export CARGO_NET_OFFLINE=true`（优先用 `~/.cargo/registry` 缓存），
  或让 cargo 快速失败——Rust 扩展在 setup.py 里是 optional，失败可继续。

### 编译 vLLM-Ascend

一键脚本 `scripts/21_build_vllm_ascend.sh` 已包含下面全部处置。要点：

1. **必须排除历史 `build/` 与 `csrc/build/`**。源码树里残留的 `CMakeCache.txt` 记录了上次构建的
   绝对路径，直接复用会报 `CMakeCache.txt directory ... is different than the directory ... where
   it was created`。除非你**故意就地构建以复用算子缓存**（很有价值，见下）。
2. **复用镜像自带的算子缓存**（★ **先探后用**，不是必然有）：**先 `ls -d <镜像内源码>/csrc/build`
   并数一下 `csrc/build/binary/*/bin/` 的产物**。有才走"就地 checkout 复用"这条路，能省十几分钟；
   **没有就是全量编译**（本次实测某个镜像就没有，约 12 min / `MAX_JOBS=64`），
   此时就地 checkout 依然正确（省去拷贝），只是不会有加速。
   有缓存时的做法是不要拷贝源码树，而是在镜像里的源码目录
   `git remote add local <你的源码>` → `git fetch local <branch>` → `git checkout -f <sha>`，
   这样 `csrc/build` 是未跟踪目录会被保留，ninja 只重编有变化的部分。

   > **★ 2026-09-24 补充**：`<镜像内源码>` 本身可能**不存在**（本次镜像里没有 `/vllm-workspace`，
   > `ls` 直接 `No such file or directory`）——那不是"缓存为空"而是"**没有树可探**"。
   > 这时直接走「拷到容器本地再编」（`cp -a <源码> /workspace/build/<repo>`），
   > 全量编含安装约十几到二十几分钟。**先确认树在不在，再谈缓存**。
3. **离线第三方依赖**：把 `makeself` / `json`(`nlohmann`) / `abseil-cpp` / `protobuf` / `catlass`
   按 CMake 期望的布局预置到 `csrc/third_party/`。用 `grep` 读
   `csrc/cmake/third_party/*.cmake` 里的 `REQ_URL` 与 `find_path` 确认确切路径与文件名，
   不要凭记忆。**★ 铺完必须逐项断言**（`21_build_vllm_ascend.sh` 的 `[3.9/6]` 已内置）——
   铺设用的 `cp -f` / `tar` 都是 `|| true`，缺哪一项会安静通过，最后以一个很难归因的
   CMake `find_path` 错误爆出来。宁可在进建编译前 `exit 30` 点名缺失项。
4. **CANN 设备 ID API 补丁**（`scripts/patches/patch_cann_device_id.py`）：
   `torch_binding.cpp` 用带引号的 `#include "acl/acl_rt.h"`，而 `CMakeLists.txt` 把
   `${TORCH_NPU_PATH}/include` 排在 `${ASCEND_HOME_PATH}/include` 之前，于是命中 torch_npu
   自带的旧头文件（缺 `aclrtGetPhyDevIdByUserDevId`）；但 CMake 的 feature detection 只查
   CANN 头文件、探测通过，于是**探测通过、编译失败**。改成语义等价的
   `aclrtGetLogicDevIdByUserDevId` → `aclrtGetPhyDevIdByLogicDevId` 两步转换。
5. **可选导入补丁**（`scripts/patches/patch_optional_dsv41.py`）：ascend main 的
   `spec_decode/llm_base_proposer.py` 在 import 期无条件导入 DeepSeek-V4.1 的 drafter，
   而它依赖只存在于 vLLM main 的 `vllm.models.deepseek_v4_1`，导致 worker 初始化直接
   `ModuleNotFoundError`。该符号只进一个 isinstance 元组，做 `try/except` + 过滤 `None` 是安全的。
6. `MAX_JOBS=64 CMAKE_BUILD_PARALLEL_LEVEL=64`。640 核机器上不限制会生成 `-j640` 把内存打满。

### 门禁 2：装完立刻验四件事

```bash
python - <<'PY'
import importlib.metadata as md
print(md.version("vllm"), "|", md.version("vllm-ascend"))   # 注意发行名：mooncake 是
                                                            # mooncake-transfer-engine-npu
import vllm, vllm_ascend; print(vllm.__file__); print(vllm_ascend.__file__)
from vllm_ascend._build_info import __device_type__; print("device_type:", __device_type__)
import vllm_ascend.vllm_ascend_C  # 扩展能否加载 ★ 必须在下一行之前，且同一段脚本里
import torch, torch_npu
print("npu:", torch.npu.is_available(), torch.npu.device_count())
print("phys_id(0):", torch.ops._C_ascend.get_physical_device_id(0))   # 验证 CANN 补丁真的可用
PY
```

`get_physical_device_id` 能返回说明阶段 2.4 的补丁不只是"编过了"，而是**功能可用**。

**★ 这四件事必须在同一段脚本 / 同一次解释器会话里做**：
`torch.ops._C_ascend.*` 的算子只有在 `import vllm_ascend.vllm_ascend_C` **之后**才注册。
为了排版把它们拆成几个 `python -c`，会得到
`AttributeError: '_OpNamespace' object has no attribute 'get_physical_device_id'`
—— 那是**调用方式问题**，不是"CANN 补丁没生效"，别据此回滚。

另外把「#16449 这类目标修复」也放进本门禁：**grep 它独有的代码特征符号**
（不是 grep PR 号——squash 合并后 PR 号只在 commit message 里，工作树里没有），
并确认它落在**已安装的包**里（`import vllm_ascend; dirname(vllm_ascend.__file__)`），
而不是只在源码树里：

### 版本门控：`VLLM_VERSION` —— ★ 先查当前 checkout，不要沿用固定值

vLLM-Ascend 用 `vllm_version_is(T)` 做**严格相等**比较（`vllm_ascend/utils.py`）：
它取 `envs_ascend.VLLM_VERSION`，没有就取 `vllm.__version__`，再比 `Version(...).public == Version(T)`。
所以**源码构建可能天然匹配、也可能永远不匹配**，取决于构建出来的 public 段。

**先查，再决定**（不要照抄历史值）：

```bash
# ① 当前 checkout 实际按哪些版本分流？目标值分布一眼可见
grep -rho 'vllm_version_is("[^"]*"' <vllm-ascend>/vllm_ascend --include=*.py   | sort | uniq -c | sort -rn
# ② 构建出来的 public 段是什么？
python -c "import importlib.metadata as m, vllm;   from packaging.version import Version;   print(m.version('vllm'), Version(m.version('vllm')).public)"
```

**2026-09-24 实测修正**：vllm-ascend main 里 `vllm_version_is` **只剩测试文件里的 3 处**
（`1.0.0` ×2、`0.27.1` ×1），业务代码里的 `0.29.0` 门控已被上游按 "v0.30.0 boundary" 删除，
配对目标变成 **v0.30.0**；而源码构建出来正好是 `0.30.0+empty`（public = `0.30.0`），
**不需要任何覆盖**。
——也就是说技能以前那句"必须 `export VLLM_VERSION=0.29.0`"对当前 main 已经失效；
盲目设置 0.29.0 会在真有门控时把代码带进**错误的 release 分支**。
判据永远是"**实测当前 checkout 的目标值 + 实测构建出的 public 段**"，而不是固定的 `0.29.0`。

---

## 阶段 3：拉起服务（本次经验集中在 PD 分离）

### ★ 硬规则：一次只起一个服务；重启前先等显存回收（A5 实测，单实例/PD 都适用）

**这三条是 2026-09-25 在 A5 上踩出来的，代价是几小时。先读它，再动手起服务。**

1. **一次只起一个服务。** 并发起 2–3 个时，总有服务卡死在上游 vLLM 的 `profile_run` 里：
   worker 日志停在 `Initial profiling/warmup run` 之后再无输出，只有 EngineCore 每 60 s 刷
   `No available shared memory broadcast block found`；约 `HCCL_EXEC_TIMEOUT`（默认 1200 s）
   到点后全 rank 一起报 `EZ9999 ... retCode=0x30 [vector core timeout]` + `HCCL watchdog`。
   单独起**也仍有约一半概率**命中这个间歇故障 —— 所以启动失败先按**间歇故障**处理，
   不要立刻怀疑自己的参数。判据签名与已排除变量清单见 `references/pitfalls.md` **I1**。
2. **重启前必须等显存真的释放。** Ascend 驱动异步回收，立刻重启会得到
   `ValueError: Free memory on device (X/Y GiB) ... less than desired GPU memory utilization` ——
   这是**竞态，不是配置错误**。别去调低 `--gpu-memory-utilization` 掩盖它（那会改变被测口径）；
   用 `scripts/free_mem.py` 轮询到目标卡基本空闲再起。见 **I2**。
3. **同一容器内多个服务要给不同的 `HCCL_IF_BASE_PORT`**，否则报
   `EI0020 Failed to enable listening for the NPU network adapter socket`。见 **I3**。

> 另外一条同样隐蔽：**vLLM 是 editable 安装、vllm-ascend 是 wheel 安装时，绝不能在源码树目录里
> 启动服务** —— 当前目录会遮蔽已安装的包，`vllm_ascend.__file__` 指向源码树，门禁就在"错的代码"上
> 通过。启动脚本里先 `cd` 到一个中性目录。见 **J1**。

### 门禁 3：Mooncake Ascend 传输能否初始化（PD 专用，最重要）

PD 分离的 KV 数据面走 Mooncake `TransferEngine` 的 `ascend` transport，它需要
**NPU 自己的 RoCE/HCCN 网口**（不是管理网）。**先探针、再起服务**：

```bash
M=$(python -c "import mooncake,os;print(os.path.dirname(mooncake.__file__))")
LD_LIBRARY_PATH=$M:$LD_LIBRARY_PATH MOONCAKE_HOST=<数据面IP> \
  python scripts/10_gate_mooncake_te.py      # 期望看到 ret=0
```

两个容易误判的点：

- **必须先 `torch.npu.set_device(0)` 再初始化 TE**。不绑设备会得到
  `EE1018 No valid context is bound to the current thread`——那是**探针写法的问题**，不是故障。
- **必须把 mooncake 包目录加进 `LD_LIBRARY_PATH`**。`ascend_transport.so` 在
  `initialize()` 时才 dlopen，缺路径时只会得到一个没有细节的 `ret=-1`。

**CANN 版本是这个门禁的第一变量**：实测同一台机器、同一个 mooncake 0.3.11.post1，
CANN 9.1.0 镜像 `ret=0`（能用），CANN 9.2.0 镜像 `ret=-1` 且报
`EI0009 ... network port is down`。所以：

- 门禁不过时，**先换镜像/CANN 版本**，而不是去修网络或改启动参数；
- NPU 网口 `link=DOWN` 这个现象可能同时存在却**不影响** PD——见
  `references/pitfalls.md` 里"两件事都成立，别混淆"一节；
- **A5 单机异卡 PD 若初始化成功但 P2P 传输 30s 超时**（`HixlClient Exchange endpoint info failed`）：
  单卡 `ASCEND_RT_VISIBLE_DEVICES` 隔离会屏蔽对端卡的板内直连发现，按 `references/pitfalls.md` **D12**
  给 P/D 分别配置只含板内直连 `ub_ctp` 端点的 `ASCEND_LOCAL_COMM_RES`，并先用双进程 `transfer_sync_read`
  探针验证通过后再起服务。

### 进程归属标记（硬规则：服务进程必须能看出是谁的）

同一台机器常常多人共用。**协商的前提是能看出占用者**，而同事最常看的是 `npu-smi` 和 `ps`
——这两个地方看的是**进程**，不是容器。所以只把工号写进容器名**不够**，必须标到进程上。

最关键的观察面是 NPU：`npu-smi info` 的 `Process name` 列取自进程的 `comm`，
默认 vLLM 会命名成 `VLLM::EngineCore` / `VLLM::Worker_TP0` —— 归属信息完全丢失。实测对照：

```
| Process id | Process name   | Process memory(MB) |
| 2100856    | b00934843Owne  | 247                |   ← 打了工号，一眼知道是谁
| 1241997    | VLLMWorker_TP  | 45257              |   ← 没打，只知道是个 vLLM
```

三层一起打（细节、排障与验证见 `references/process-ownership.md`）：

```bash
# ① 最关键：EngineCore / Worker_TP*（持有 NPU 显存的进程）→ 决定 npu-smi 显示什么
export VLLM_PROCESS_NAME_PREFIX="$OWNER"      # vLLM 官方开关，默认值 "VLLM"
export VLLM_OWNER="$OWNER"                    # 兜底：辅助进程靠它识别
# ② 主 serve 进程（vLLM 不给自己改名）：靠 PYTHONPATH 上的 sitecustomize 在解释器启动时
#    setproctitle，同时改写 comm 与 cmdline
export PYTHONPATH="$SITE_DIR:${PYTHONPATH:-}"   # SITE_DIR 里放 sitecustomize.py
VLLM_SERVE_ROLE=vllm-serve-p vllm serve ...
# ③ 容器名带工号 + 启动脚本放在 /mnt/share/<工号>/ 下 + 追加一行服务台账
```

三个容易踩的点：

- **`exec -a` 不能用来给 `vllm` 打 argv0**：`vllm` 是 shebang 脚本，内核执行时会重写 argv，
  设的名字会丢。改成 `exec -a NAME python <vllm 脚本> serve ...` 确实能让 argv0 生效，
  但实测在本环境**稳定导致 EngineCore 原生崩溃**（exit 255 + glibc 堆损坏，三次复现），
  所以主进程改用 ② 的 sitecustomize 方案，**别再用 exec -a**。
- `comm` 被内核截断到 15 字符，`npu-smi` 显示时还会去掉 `::`：
  `b00934843::Worker_TP0` → `b00934843Work`。**工号放前缀**所以不受影响；
  工号超过 12 字符建议用短标识。
- 这几层是"看出是谁的"，**不构成锁**。真占用冲突仍需协商。

验收要看**同事实际的观察面**，不是看自己脚本打印了什么：

```bash
npu-smi info | sed -n '/Process name/,$p' | grep "$OWNER"   # ← 这条过了才算数
ps -eo pid,comm,args | grep -E "^$OWNER"                    # 主进程与引擎进程

> **★ 2026-09-24 补充：`npu-smi` 那一列在容器化进程上可能为**空**，这条验收并不总成立。**
> 实测同一时刻：
>
> ```
> | 0  0 | 404597 |                    | 44762 | 30828 |   ← 有 host PID、有容器内 PID，Process name 空
> ```
>
> 而 `ps -eo comm` 里 `b00940016... → b00934843::Worker_TP0` 等 15 个进程都在（对照：非容器进程
> 在 npu-smi 里是有名字的，如 `z00940016Engi`）。所以**不要因为 npu-smi 那列为空就以为没标上**，
> 兜底顺序：`ps -eo comm,args` → 容器名 → 服务台账 → `docker top <容器>`。
> （另：不同 runner 的进程名不同 —— MRv1 是 `Worker`，MRv2 是 `Worker_TP*`。）
```

这条规则同样适用于单实例部署，以及任何"起了长时间占卡进程"的场合。

### 网络环境：用数据面网卡，不要用管理网

这是把"配置问题"误当成"被测问题"的最常见来源：

```bash
export VLLM_HOST_IP=<数据面IP>            # 例 172.27.5.135
export HCCL_IF_IP=$VLLM_HOST_IP
export HCCL_SOCKET_IFNAME=<数据面网卡>     # 例 data0.172
export GLOO_SOCKET_IFNAME=$HCCL_SOCKET_IFNAME
export TP_SOCKET_IFNAME=$HCCL_SOCKET_IFNAME
export HCCL_INTER_HCCS_DISABLE=false      # 设 true 会让 HCCL 放弃超节点 UB，回退到已 DOWN 的 RoCE 口
export HCCL_OP_EXPANSION_MODE=AIV
export PYTORCH_NPU_ALLOC_CONF=expandable_segments:True
```

**不要 `LD_PRELOAD` jemalloc**。文档里有时建议 preload jemalloc，但可用的 PD 配置都没设，
且实测在加载 mooncake 时出现过 glibc `corrupted size vs. prev_size` 堆损坏。

### 启动参数：抄已知可用配置，别自创

完整对照表见 `references/pd-launch-params.md`。最容易漏且直接影响能否复现问题的几项：

```
--enable-prefix-caching --prefix-match-unit 16 --mamba-cache-mode align
--max-num-batched-tokens 8192 --max-model-len 32768
# ↑ 不写 --enforce-eager：默认走 ACLGraph 图模式（见本阶段"图模式与 --enforce-eager 的取舍"）
--speculative-config '{"method":"qwen3_5_mtp","num_speculative_tokens":1,"enforce_eager":true}'
--kv-transfer-config '{"kv_connector":"MooncakeConnectorV1","kv_buffer_device":"npu",
  "kv_role":"kv_producer|kv_consumer","kv_parallel_size":1,"kv_port":"<P 31000 / D 31100>",
  "engine_id":"<0 / 1>","kv_connector_extra_config":{"prefill":{"dp_size":1,"tp_size":4},
  "decode":{"dp_size":1,"tp_size":4}}}'
```

`--prefix-match-unit` 与 `--mamba-cache-mode` 是 hybrid Mamba 场景**对齐现象所必需**的，
不是"可选优化"——不带它们，测出来的粒度和上游 PR 报的现象对不上。

用 `scripts/30_launch_pd.sh`（支持 `MR_V2=0/1`、`ENABLE_MTP=0/1` 切换）拉起 P/D，
`scripts/31_wait_ready_pd.sh` 等就绪、起 proxy、冒烟，并自动打印关键证据计数。

### proxy

官方示例 `examples/disaggregated_prefill_v1/load_balance_proxy_server_example.py` 可用，
但注意两点：

- **proxy 只是控制面**，KV 数据不经过它（P→D 由 connector 直连搬运）。所以"proxy 起来了"
  不等于"KV 能过去"。
- 官方示例在 vLLM 上并不提供 `/reset_prefix_cache`（P/D 会返回 404），proxy 会因此回 500。
  这对测量无影响（第一轮本来就冷），但别把它当成故障。
- 若官方 proxy 行为难以排查，用 `scripts/32_min_pd_proxy.py`（约 100 行，协议透明：
  给 P 带 `do_remote_decode`+`max_tokens=1`，把返回的 `kv_transfer_params` 转交 D）。
  **旁路 proxy 本身就是一条有区分力的对照**。

### 门禁 4：就绪后核验"配置真的生效了"

不要只看 `/health` 返回 200。至少核验：

```bash
grep -c 'dense checkpointing'          <P 日志>   # 上游修复是否走到
grep -c 'install AscendDirectTransport' <P 日志>  # 传输是否装上
grep -c 'network port is down'         <P 日志>   # 应为 0
grep -c 'Application startup complete' <P 日志>
```

**★ 这四条里有两类判据，只有一类是稳的**：

| 类型 | 例子 | 会不会随版本失效 |
| --- | --- | --- |
| **行为判据**（报错/事件的有无） | `network port is down` = 0、`install AscendDirectTransport` ≥ 1、`Application startup complete` ≥ 1、**`not enough values to unpack` = 0、`Failed to transfer KV cache` = 0** | 稳。这些是"出没出事"，改的是措辞也不影响"出事了"这件事 |
| **内容判据**（返回体对不对） | ★ **冒烟必须断言内容**：`"The capital of France is"` 的返回必须含 `Paris` | 稳。这是唯一能抓住"传输静默失败但 HTTP 200"的一类 |
| **文案判据**（某句 INFO 的措辞） | `dense checkpointing`、`Mamba cache mode is set to 'align'` | **会**。日志措辞随版本改 |

文案判据打出 0 时，**先确认措辞是不是改了，再判断是不是真没生效**。兜底做法是给每条文案判据
配一个**字符串无关**的读法——启动日志的 `non-default args: {...}` 行会把**解析后的生效值**
整份打出来，它不依赖措辞：

```bash
grep -o "mamba_cache_mode[^,]*"            <P 日志> | head -1   # 兜底：读生效值
grep -o "prefix_match_unit[^,]*"           <P 日志> | head -1
grep -o "'enable_prefix_caching': [A-Za-z]*" <P 日志> | head -1
```

本次实例：`Mamba cache mode is set to 'align'` 计数为 0（看起来像没生效），
但 `non-default args` 里明确有 `mamba_cache_mode: 'align'` —— 只是措辞改了。

### ★ 门禁 4 必须补一条**内容判据**：只断言"有返回"会漏掉真 bug

2026-09-24 实测反例：MRv2 + PD + hybrid Mamba 的 KV 传输坏了，但那一套
**HTTP 200、返回体结构正常、`Application startup complete` ≥1、
`install AscendDirectTransport` ≥1、`network port is down` = 0** —— 上面**所有**判据都过。
真实信号只有两条：D 日志的传输错误计数，和"返回的内容是乱码"
（`The capital of France is` → `a comprehensive guide to the history of the United States...`；
正常应为 `Paris, a city renowned for...`）。

```bash
# 冒烟：断言内容，而不是"有没有返回"
curl -s -m 300 "http://127.0.0.1:${PROXY_PORT}/v1/completions" -H "Content-Type: application/json"   -d '{"model":"qwen3.6","prompt":"The capital of France is","max_tokens":16,"temperature":0}'   | grep -q Paris || { echo "!! 冒烟内容不对（期望含 Paris），先别往下测"; exit 1; }
# 并断言传输错误为 0
[ "$(grep -c 'not enough values to unpack' "$D_LOG")" = 0 ] || echo "!! KV 传输解包失败"
[ "$(grep -c 'Failed to transfer KV cache' "$D_LOG")" = 0 ] || echo "!! KV 传输失败"
```

理由：`proxy` 是控制面（下面那条已经说了），**"有 200 的返回"同样不代表"KV 过去了"**。
内容断言是唯一廉价的端到端证据。

### 图模式（ACLGraph）与 `--enforce-eager` 的取舍 ★ 别默认用 eager

**默认走图模式。** Ascend 上 decode 单步的计算量很小，`--enforce-eager` 会把每步的
算子下发/同步开销全暴露出来，吞吐掉得很快——"调测期先用 eager 求稳"是个很贵的习惯。

```bash
# 图模式（推荐）：不写 --enforce-eager，显式给 cudagraph_mode
--compilation-config '{"cudagraph_mode":"FULL_DECODE_ONLY"}'
# 退化成 eager（只在确认图本身有问题时临时用）
--enforce-eager
```

**比"慢"更要紧的一点：有时图模式不是你为了快才开的，而是被测条件本身。**
例：`PR#17128` 的目的就是"让被重分类的 decode 批次命中 `FULL_DECODE_ONLY` 图"；
你要是加 `--enforce-eager`，就把这条路径整个抽掉了，测出来的"没问题"没有意义。
**开工前问一句：我要验的代码分支，在 eager 下还会执行吗？**

**实测（本次，图模式，GPQA Diamond 198 题、每题最多 4096 token、batch 8、两套 PD 同时在跑）**：
峰值生成吞吐 **563 / 679 tokens/s**（两套各自），墙钟 **954s / 799s**。
（同一技能上一个任务用 `--enforce-eager` 跑同样 198 题、`max_tokens=2048` 花了 2844s ——
runner / vLLM 版本 / 输出预算 / 机器负载都不同，**不可直接比**，此处只作量级参考。）

**图模式的两个代价与坑**：

- **起服务更慢**：torch.compile + 图捕获让 ready 时间变成**几分钟**
  （本次 launch → ready ≤ 5 分钟；两套并行也是这个量级）。所以
  `VLLM_ENGINE_READY_TIMEOUT_S` 要给够（3600），别把"还在编图"当成卡死。
- **会拖慢图捕获的告警**（不报错但吃掉收益）：
  `NPU Triton causal_conv1d_update is unavailable ... falling back to the PyTorch implementation,
  which syncs per request and therefore **stalls ACL graph capture at decode-FULL**` ——
  说明某 Triton 算子缺失、回退到逐请求同步的实现，**图捕获被拖住**；看到就值得查算子包。
- `Skipping npugraph_ex cache for graph containing Triton kernels` 之类提示属于编译缓存策略，
  不是故障。

### 同机并行跑两套 PD（墙钟只多付一次"起服务"）

要做"A/B 两组配置"（如 MTP 开 / 关）时，**并行跑两套 PD 比串行省很多**：起服务的等待和
长跑测评的等待都重叠了。本次实测：两套 PD 从 launch 到 ready **≤ 5 分钟**（不是 2×5），
GPQA 198 题两套**同时**跑完，各自墙钟 954s / 799s。

**划分原则：设备、端口、engine_id 三者都不相交。**

| 部署 | 设备（P / D） | P / D / proxy 端口 | kv 端口 | engine_id | TAG |
| --- | --- | --- | --- | --- | --- |
| 甲 | `0,1,2,3` / `4,5,6,7` | 18600 / 18700 / 18800 | 31400 / 31500 | 0 / 1 | `gpqa-mtp0` |
| 乙 | `8,9,10,11` / `12,13,14,15` | 18610 / 18710 / 18810 | 31410 / 31510 | 0 / 1 | `gpqa-mtp1` |

（`engine_id` 每套内部仍是 P=0 / D=1；两套之间靠端口区分 —— 同机 `--net=host`，端口全局唯一。
**PD 成对部署时实测不需要额外设 HCCL 基端口**，HCCL 自己会分配。）

> **★ 2026-09-25 修正：这句话只对"成对的 P/D"成立。** 同一容器里跑**多个互相独立的
> `vllm serve`**（例如两套单实例、或单实例 + 诊断臂）时，它们共用同一个 `HCCL_IF_IP`，会抢同一个
> NPU 网口 socket，报 `EI0020 Failed to enable listening for the NPU network adapter socket`。
> 处置：给每个服务一个不同的 `HCCL_IF_BASE_PORT`（如 60000 / 61000 / 62000）。
> 详见 `references/pitfalls.md` **I3**。

三个要点：

1. **`gpu_memory_utilization` 要按"同机他人进程的占用"留余量**。本次逻辑设备 1 上有同事
   `z00940016` 的进程占 **12.7GB**，于是两套都从 0.72 降到 **0.55**
   （0.55×64GB ≈ 36GB，合计约 49GB，留 ~15GB 余量）。精度测评对 KV 容量不敏感，
   降这点不影响结论；但**为了自己跑测试去挤占别人的显存是不可接受的**
   —— 收工时确认对方占用原样未动（12702MB 未变）。
2. **等就绪 / 起 proxy 要并发做**，否则串行等两轮就把并行省下的时间还回去了
   （本次用 `scripts/33_wait_ready_parallel.sh`：两个 `wait_one` 各起后台进程再 `wait`）。
3. **注意 `${VAR:-默认}` 的顺序**（见 `pitfalls.md` H5）：本次第一版把
   `export GPU_MEM_UTIL=0.55` 写在 `source 00_env.sh` **之后**，被 `:-` 吃掉，
   实际按 0.72 起了一轮；靠启动脚本打印的**生效值**才发现。

**验收（两套都要各自过）**：冒烟输出必须**内容正确**（门禁 4 的内容判据），
且 `not enough values to unpack` / `Failed to transfer KV cache` 均为 0。

---

## 阶段 4：测评

### 前缀缓存命中率的正确口径（最容易读错的地方）

```
hit_rate = Δvllm:prefix_cache_hits_total / Δvllm:prefix_cache_queries_total
```

六条必须记住的（1~4 是**单次测量**的口径，5~6 是**跨实验对照**的口径）：

1. **PD 下三个计数器语义完全不同**（2026-09-23 更正过一版错的写法）：
   - **P 本地** = 生产者复用率 ← 上游 PR 说的 "producer prefix hits" 就是它；
   - **D 本地** = 消费者复用自己已持有的块，**有共享前缀时会命中**（不是恒为 0）；
   - **D `external_prefix_cache_hits_total`** = `提示总 token − D 本地命中` 的**填充率**
     （PD 下天然≈100%），**它是传输成功率，不是复用率**。
   详见 `references/bench-metrics.md` §1.2。
2. **参考上限要先算出来**。hybrid Mamba 的前缀复用受 block 边界约束（mamba state 检查点
   只能落在块边界），所以"命中率应该多少"取决于 `prefix_len` 与 `block_size` 的整除关系。
   `scripts/41_show_hit_numbers.py` 会把块对齐上限和全前缀上限一起打出来对照。
   实测：`prefix=1600` warm 命中 59.29% 恰好等于块对齐上限 59.26%（32×1024），
   这不是"坏了"，而是这条约束的正常表现。
3. **每请求指标要除以"本 pass 实际完成的请求数"，不是数据集 N** ——
   AISBench 会额外发 1 条连通性预热请求（N=32 时计数器上看到 33）。
   踩过：除以 N 把 GPQA 的 3072 算成 3168，进而写出"命中越过了块边界"的反物理结论。
4. 指标名带 `_total` 后缀（prometheus Counter 自动追加），解析时别漏。
5. **★ 跨实验只能比「命中 token/请求」（`Δhits / Δreqs_ok`），不能比 `hit_rate`**。
   `hit_rate` 的分母是**提示 token 总数**，而提示长度取决于模板/shot 数——
   换个 prompt 模板分母就变，同一个引擎能差出 30 个百分点。
   实测：AISBench 4-shot 模板（≈4692 tok/req）vs 裸 chat 模板（≈3269 tok/req），
   `hit_rate` 64.82% vs 93.03% 看着差异巨大，而 `hits_per_req` 是
   **3041.58 vs 3041.28 —— 几乎完全一样**。
   `hits_per_req` 以共享前缀长度为上界，不受模板长度影响，才是可比的量。
   （`bench-metrics.md` 里那句「命中率天然被每条请求的输入长度归一化」是**反的**，
   它会被输入长度影响，见该文件 §1.8。）
6. **★ 饱和的口径没有区分力**。选对照口径前先看**动态范围**：若基线已贴上限/下限，
   这个口径只能证明"功能可用"，不能证明"有无差异"。
   本次实例：GSM8K 公共前缀那组两边都已到共享前缀的 95%（口径饱和），
   据此写下"目标修复无增益"——**结论是错的**；换成有余量的 `prefix_repetition` 口径
   （基线只到 31%~62%），增益立刻显出来。
   另外一个小技巧能把"效应量"钉死：**把 `Δhits` 除以「命中者条数」**
   （cold 轮 = N−1，warm 轮 = N），若整除、零残差，那个商就是**每条命中者的实际命中量**，
   两个实验一减就得到效应量。本次由此得出"效应量恰好是**一个 Mamba 对齐页**（1024 token）"，
   比报"+50%" 有力得多。

   **这条原则同样适用于「精度」口径**：当两边精度都已接近上限（如 GSM8K 都在 96% 附近），
   精度差就是一个**饱和口径**——本次配对 McNemar `p = 0.23`，什么都证明不了。
   真正有区分力的是换一个有动态范围的**行为判据**：同一实验里"输出异常含 `<think>` 的比例"
   在修复前是 13/300 = 4.33%、修复后 0/300，`p = 0.00024`。
   **精度接近上限时，去找一个还没饱和的判据，而不是加大样本量硬刚精度。**

数据集：vLLM 自带 `--dataset-name prefix_repetition --prefix-repetition-prefix-len N
--prefix-repetition-suffix-len M --prefix-repetition-num-prefixes K` 就够用；
需要按官方 AISBench 工具口径时用 `aisbench_auto_tools_prefix`（README 里有公式与
`POD_INFO` 的 PD 填法：**填 P 节点的 IP:PORT**）。

**要回答"某参数让前缀复用变好还是变差"时**，不能只跑一次吞吐，要按对照实验做：
共享前缀 arm + 每请求唯一前缀（低命中对照）arm + 同顺序/同长度/同到达率，
并按 `--prefix-match-unit` 之类参数**每轮重启引擎**扫一遍。完整做法（数据集构造、
AISBench 接线契约、耗时标定、编排与断点续跑）见
**`references/prefix-dataset-and-sweep.md`**，脚本 `60_make_prefix_dataset.py` …
`72_collect.py`。

### AISBench 性能跑的预热：显式给 `--num-warmups`（默认只有 1 条）

`--num-warmups` 是 AISBench 的**公共参数**（精度/性能模式都生效），**默认 1**、`0` 表示不预热；
预热请求按数据集顺序取数，超过数据集条数时循环。四条一起记：

- **性能测评显式传它**，条数 ≥ 首波并发数。默认那 1 条只覆盖单请求冷启动；并发 > 1 时首波
  仍要付图捕获/JIT/PD 建链（实测首批 8 条 ≈120 s 直接支配 p99，剔除后 p99 与 p90 几乎重合）。
- **命中率 cold 轮不能传大**：同一个参数会把共享前缀提前写进缓存，cold 轮静默变热。
  cold 轮用 `--num-warmups 0`；口径细节见 `pitfalls.md` **E7** 与 `bench-metrics.md` §1.6。
- 走 `aisbench_auto_tools_prefix` 时这个参数**传不进去**（wrapper 的 perf 命令里硬编码
  `--num-warmups 0`），只能用 `WARMUP` / `WARMUP_DATA_NUM` 加独立预热轮 —— 见
  `aisbench-pd-benchmark` skill 的 §5b。
- 自检恒等式：`Δvllm:request_success_total == N + num_warmups`（N=32、默认预热时看到 33）。

### `vllm bench serve` 在离线环境的两个卡点

- `--model` 必须是**本地权重路径**（用于加载 tokenizer），`--served-model-name` 才是发给
  服务端的模型名。把服务名填进 `--model` 会去解析 Hub → 无公网时**静默卡住几十分钟**。
- 设 `HF_HUB_OFFLINE=1`。

### 精度测评的两个抽取陷阱

**陷阱一：思考段的草稿答案（老坑）**

AISBench 的 `gsm8k_postprocess` 是 `text.split('Question:')[0]` 后取最后一个数字。
Qwen 系模型默认先输出一大段思考，思考里会**复述 "Question:"**、也会**出现草稿答案**，
于是抽取全错——实测 0-shot 只有 1.67%，看起来像模型坏了，其实模型答对了。
正确做法：**先切到最后一个 `</think>` 之后**，再在最终答案段里取 "The answer is N" / 最后一个数字。
同一批预测重新打分即得 86.67%（`scripts/` 里可参考该思路；重算不必重新推理）。

**★ 陷阱二：千分位逗号（2026-09-24 实测，容易被忽略）**

模型会写 `The answer is 70,000`，而抽取用的 `ANSWER_RE`/`NUM_RE` 若不先 `replace(",", "")`，
就会抽成 `70`（或 `000`）→ **判错**。同一份预测换归一化逗号的打分器，精度系统性上移：

| 运行 | 不归一化 | 归一化 | 含逗号答案条数 |
| --- | --- | --- | --- |
| MRv2 关 MTP | 96.00% | **97.67%** | 4/300 |
| MRv2 开 MTP | 95.67% | **97.33%** | 5/300 |
| 修复前对照 | 95.00% | **96.00%** | 2/300 |

**纪律（三条一起做）**：
① 全流程**只用一个 canonical scorer**，并且让别的脚本 `import` 复用它（各写一份必然漂移）；
② `gold` 与 `prediction` 都做逗号归一化；
③ 报告里标明用的是哪个口径——AISBench 官方口径可以并列，但**不要把两个口径混着比较**。
（`28_paired_gsm8k.py` / `54_canonical_gsm8k.py` 是本次的实现，前者被后者 import。）

顺带一提，`aisbench_test.py --test_accuracy` 生成的是"把同一道题重复/截取到 input_len 个 token"
的长文本数据集（性能测试形态），用它算精度不等价于标准 GSM8K。

## 阶段 5：复现 / 对照问题

### 先分清"被测问题"和"环境问题"

把问题拆成互不重叠的层，逐层给出证据，再谈结论：

```
调度器/配置层（上游修复是否走到） → 传输层（connector 是否装上） →
worker 执行层（本地 runner 路径） → 细粒度行为（命中粒度/上限）
```

本次的实例：上游 dense-checkpointing 修复**已生效**、传输层**正常**、
但 **MRv2 的 CoW 块拷贝路径**在 partial prefix hit 时直接崩溃（`copy_kv_cache_blocks_inplace`
→ `'tuple' object has no attribute 'device'`），所以命中率无从观测。
换 MRv1 后崩溃消失、命中率达块对齐上限。**只报"命中率不是 0"会掩盖真正的问题**。

### 对照要有区分力

按"最能区分假设"来选，而不是重复同一组条件：

| 对照 | 改变的条件 | 能支持/排除什么 |
| --- | --- | --- |
| 换镜像/CANN 版本 | 运行栈 | 排除"机器/网络不可用"这类误判 |
| 换 model runner（MRv1 / MRv2） | 执行路径 | 定位问题是否某条 runner 专属 |
| 换前缀长度（如 1600 / 3200） | 命中粒度 | 区分"命中为 0"与"命中被块边界截断" |
| 旁路 proxy、直发 P/D | 控制面 | 区分 proxy 问题与引擎问题 |
| MTP 开 / 关 | 投机解码 | 区分 MTP 引入 vs 既有 |

### 归因纪律

`vllm-ascend-debug` 里有一条值得反复提醒：**不要仅凭某错误码认定网卡/传输库本身有缺陷**。
传输层报错可能是下游后果。本次的教训是"NPU 网口 link=DOWN"这个物理事实确实存在，
但它**不构成** PD 不可用的证据——换个 CANN 版本就好了。物理现象与因果结论之间要留一步对照。

另一条纪律：**保留现场**。崩溃的引擎不要急着重启，先把日志/栈/计数落盘到
`results/` 下的证据文件，再决定下一步。

### ★ 测量本身被故障阻断时怎么办

阶段 5 上面那套是围绕"**复现一个已知问题**"写的。但还有一种更常见也更难办的情形：
**要测的东西本身被一个新问题阻断了** —— 比如 warm 轮一跑 P 引擎就死，
于是"warm 的命中率/性能"根本测不出来。这时的正确做法：

1. **不许改引擎参数去掩盖**。不要为了拿到数字去调大 `--max-num-batched-tokens`、
   降并发、加超时重试——那是**偷偷改变故障条件**，数字会变得好看但不再回答原问题。
   （对应 `vllm-ascend-debug` 的"不要用新加的同步、重算或重试偷偷改变原故障条件"。）
2. **但可以在驱动层做隔离**：让每个 arm 独占一份全新 P/D（重启 + 等就绪）。
   这既避开"上一个 arm 把引擎打死导致下一个测不了"，又顺带让每组都拿到**真正的 cold 轮**。
3. **交付仍然成立，换口径**：cold 轮的第一遍里，第 2..N 条请求已经在复用第 1 条建立的公共前缀，
   所以 `hits_per_req` 已接近稳态——**cold 轮的命中量就是可用的主结果**。
   别因为"拿不到 warm"就把整轮数据丢掉。
4. **把故障本身写成结论**，并给出"按区分力排序的下一步"清单，每条写清
   **它改变了哪个条件、成功/失败分别支持什么**。判别实验优先于读代码。
5. **判别实验要能在同一次服务生命周期里 A/B**（避免重启带来的额外变量），
   并且**把会崩的那一组放最后**，否则它会污染后面的结果。
   只改**一个**变量。本次实例：给 prompt 加一条"逐条唯一"的尾巴（唯一性是关键——
   尾巴相同的话第 1 条会把它缓存住，后面又变成全命中），
   于是每条留下 N 个新 token；与"整条全命中、0 个新 token"的对照组在**同一会话**里比较。
   结果"新 token 更多的那组反而活" → 一举排除"预算穿透"这类与工作量相关的假设。
6. **结论要给出反证**。比如怀疑是某 PR 引入的，就指出"不含该 PR 的对照组在同样条件下
   每条仍剩 287~704 个新 token、永不为 0 → 永不触发"，这比只说自己这边的现象有力得多。

> 一句话原则：**故障挡住了哪一项，就换一个仍然能回答原问题的口径，
> 并把"被挡住的那一项 + 为什么"写进结论**，而不是绕开它。

**★ 2026-09-24 补充第 4 种处置：本地最小 workaround（有护栏时可用）**

上面 1~6 条是"换口径/隔离/写成结论"。还有一种更直接的情形：**挡住测量的是一个与被测目标
无关的缺陷**（本次是"MRv2 + PD + 混合 Mamba 的 KV 元组被压平"，而任务要验的是另一个 PR 的修复）。
这时可以做**最小、可逆、可自证**的本地绕行，但**必须同时满足四条护栏**：

1. **绝不碰被测文件**（本次只改 `patch/.../patch_attn_utils.py` 与 vLLM 的缓存过滤，不动
   `worker/v2/model_runner.py`），并在报告里点名"哪些改动不是被测对象"；
2. **可逆 + 可 A/B**：补丁用环境变量门控（如 `VLLM_ASCEND_FLATTEN_KV_CACHES=0/1`），
   随时能切回原行为做对照；
3. **自证**：用探针（逐层地址数）+ **内容断言**（冒烟输出必须正确）证明绕行真的生效，
   而不是"服务起来了就算"；
4. **写清代价**：绕行只是让测量能进行，**不等于**修好了那个缺陷——缺陷本身要单独作为结论报出去。

反例警示：如果绕行改变了被测代码路径、或让故障条件变化（降并发、加超时、关掉图），
那就落回第 1 条禁止的"偷偷改变故障条件"。

**★ 2026-09-25 补充：观测与对照都可以"从外部挂钩"，不必改被测文件。**
上面第 1 条护栏（绝不碰被测文件）落实起来有个现成手段：**`sitecustomize.py` + `PYTHONPATH`**。
本 skill 已经用它给进程改名（阶段 3"进程归属标记"），同一个挂载点还能做两件更值钱的事：

```python
# $WORK_ROOT/probe/sitecustomize.py —— 由 site 在解释器启动时自动 import
# 环境变量门控，不设就完全无副作用
_orig = Cls.__init__
def patched(self, *a, **k):
    _orig(self, *a, **k)
    print(f"[PROBE] pid={os.getpid()} value={self.<字段>!r}", flush=True)   # ① 只读观测
    if os.environ.get("FORCE_X") == "1":
        self.<字段> = None                                                 # ② 可逆对照
Cls.__init__ = patched
```

- ① **只读观测**：把"服务实际解析到的值"打出来（2026-09-25 用它证明 coordinator 拿到的
  retention 就是配置里的值），比从配置反推可信。
- ② **可逆对照**：env 门控地把某个字段强制成"修复前/上游某个分支"的值，**不改仓库里任何文件**
  就能造出对照臂（本次用它复现"修复前 ascend 恒为 `None`"的行为）。
- 因为它挂在**解释器启动**这一层，EngineCore / Worker 子进程同样生效——而那正是持有 NPU 显存、
  真正执行被测代码的进程。
- 注意：挂死发生在该 hook 之前时，日志里会**一条 PROBE 都没有** —— 这本身是有效证据
  （说明代码根本没走到被测路径），别把"没打印"当成 hook 失效。

---

## 脚本清单（`scripts/`）

| 脚本 | 用途 |
| --- | --- |
| `00_env.sh` | 统一参数（主机/容器/设备/端口/路径），其余脚本 source 它 |
| `10_gate_mooncake_te.py` | **门禁**：Mooncake Ascend transport 探针，期望 `ret=0`（**PD 专用**） |
| `11_gate_torch_hccl.py` | **门禁（单实例用）**：`torch_npu` 能否看到卡 + 跨卡 HCCL allreduce（`mp.spawn`，一进程一卡）+ 逐卡显存。替代 PD 的 mooncake 门禁 |
| `12_free_mem.py` | 逐卡打印 `free/total GiB`（`torch_npu.mem_get_info`）。**判断"显存是否已回收、现在能不能重启服务"**——见阶段 3 硬规则 2 |
| `20_build_vllm.sh` | 编译安装 vLLM（`VLLM_TARGET_DEVICE=empty`，离线安全） |
| `21_build_vllm_ascend.sh` | 编译 vLLM-Ascend（含离线依赖、算子缓存复用、两个补丁） |
| `patches/patch_cann_device_id.py` | CANN 设备 ID API 兼容补丁 |
| `patches/patch_optional_dsv41.py` | DeepSeek-V4.1 可选导入补丁 |

| `22_gate_build.sh` | 装完验四件事（版本 / C 扩展 / CANN 补丁**功能可用** / **目标修复是否落在已安装包**），并核对运行时环境 |
| `24_fix_vllm_pairing.sh` | 配对声明与手上 vLLM 不符时的处置：按声明版本开 **worktree** 装配对版本（不动原 checkout），并自证不兼容点 |
| `30_launch_pd.sh` | 拉起 PD 的 P/D（`MR_V2` / `ENABLE_MTP` 可切） |
| `31_wait_ready_pd.sh` | 等就绪 → 起 proxy → 冒烟 → 打印关键证据计数 |
| `32_min_pd_proxy.py` | 最小 PD proxy（备用/旁路对照用） |

| `33_launch_pd_parallel.sh` | **同机并行起两套 PD**（设备 / 端口 / engine_id 三者不相交；按他人进程显存留余量） |
| `34_wait_ready_parallel.sh` | 并行版门禁 4：两套**并发**等就绪 → 各起 proxy → 双冒烟**内容断言** → 传输错误自检 |
| `35_parse_kvcache_meta.py` | **判别**：解析 DEBUG 日志的 `Mooncake register kv caches metadata`，**逐层数 KV 地址数**（定位"MRv2 每层只有 1 个地址"那类问题） |
| `40_prefix_bench.py` | 前缀命中率 + TTFT/TPOT/ITL（cold/warm 两轮） |
| `41_show_hit_numbers.py` | 打印命中率原始分子分母 + 块对齐上限，含 external 计数器 |
| `42_probe_num_new_tokens.py` | **判别**：warm 轮崩溃是否由「整条 prompt 全命中、`num_new_tokens=0`」触发（同会话 A/B，只改一个变量） |

| `44_run_gsm8k_accuracy.sh` | AISBench GSM8K 精度（官方 4-shot CoT 模板；跑完自动用单一口径重算） |
| `45_make_aisbench_cfg.py` | 生成 GSM8K 的 AISBench dataset/model 配置（把本次 proxy 端口注入进去） |
| `46_pair_score_gsm8k.py` | GSM8K **配对**对照（McNemar + `<think>` 异常率）；★ **同时是打分实现，被 `47` import 复用** |
| `47_canonical_gsm8k.py` | **单一口径打分**：gold 与 pred 都归一化千分位逗号；不重写实现，直接复用 `46` 的函数（防口径漂移） |
| `48_toggle_fix.py` | 把「目标修复」那一行在**修复前 / 修复后**之间切换（做前后对照，可逆、可自证） |
| `49_collect_timing.sh` | 采集图模式 / 耗时 / 吞吐证据（峰值吞吐、launch→ready、`cudagraph_mode` 生效值、图相关告警） |
| `50_probe_mamba_state.py` | 用引擎自身代码路径量 hybrid 模型的 mamba state 尺寸 |
| `60_make_prefix_dataset.py` | 造"共享前缀 / 每请求唯一前缀 / 无前缀"三套对照数据集（含 meta 自证） |
| `61_make_aisbench_cfgs.py` | 生成 AISBench 的 dataset/model 配置（放自己目录，用 `--config-dir` 注入） |
| `62_run_arm.py` | 跑一个 arm：计数器快照取差 + 计时 + 打分 + 落盘（0 请求会判 invalid） |
| `63_score_gpqa.py` / `64_hitmetrics.py` | GPQA thinking 感知重打分 / 命中率采集公共函数 |
| `65_paired_compare.py` | GPQA **配对**对照（McNemar 精确检验 + 按"是否截断"拆分）。★ 配对键用记录里的 `id`，**不是行号**；内置 gold 一致率自检 |
| `66_score_gpqa_full.py` | GPQA **三口径**打分（显式 / 含兜底 / 官方）——换打分器就把结论换掉是最常见的自欺 |

| `67_make_gpqa_cfg.py` | 生成 GPQA Diamond 的 AISBench 配置（官方 0-shot CoT 模板；输出预算默认 4096 —— 预算太小整体精度就变成"截断率"） |
| `68_run_gpqa.sh` | 跑 AISBench GPQA Diamond（含截断统计 + thinking 感知重算） |
| `69_run_gpqa_parallel.sh` | 两套 PD **并行**跑 GPQA 并汇总（配套 `33`/`34`） |
| `70_sweep_pmu.sh` | 参数扫描编排：每轮重启引擎（真 cold）+ 断点续跑 + 只杀自己 |
| `71_run_arms.sh` / `72_collect.py` | 单轮 arm 序列 / 结果汇总成表 |

| `73_paired_gpqa.py` | GPQA **配对**对照 + **截断判别**：用 tokenizer 数每条预测的 token，把"答错"与"没写完"分开（整体精度会被截断率稀释） |

所有脚本用环境变量参数化，**不要**把上次任务的设备号/端口/镜像 tag 硬编码进去。

三条执行约定：

- **脚本在容器内执行**。`00_env.sh` 会 source CANN 的 `set_env.sh` 并定位 mooncake 包目录，
  在宿主机上跑没有意义。宿主机只负责 `docker exec` / `docker cp`。
  （★ 但端口占用要在**宿主机**看 `ss -ltn`——容器里常常**没有 `ss`/`ip`**，
  启动脚本里那句自检会 `command not found`。）
- **行尾必须是 LF**。这些脚本常经由 Windows 编辑/传输，一旦变成 CRLF，Linux 上会报
  `$'\r': command not found`（vLLM-Ascend 自己的 `csrc/build_aclnn.sh` 踩过同一个坑）。
  传输后习惯性检查：`grep -lU $'\r' <文件>` 或用 Python 数 `b"\r\n"` 的出现次数
  （注意 Git Bash 的 `grep -P` 不可靠，别用它下结论）。
- **★ 运行中的脚本不要就地覆盖**。bash 是**增量读取**脚本文件的，跑一半时用 scp 覆盖它，
  后半段会读到半新半旧的内容，报出与改动毫无关系的语法错误
  （实测：`line 69: syntax error near unexpected token ')'`，而那一行根本没动）。
  要改就换文件名，或等本轮跑完。改完先 `bash -n <脚本>` / `python -m py_compile <脚本>` 再跑。

## 参考文件（按需读）

**不要预读全部。** 按"当前最不确定的那一点"选读，拿到足够依据就回主线（别因为文件叫 PD 就把生命周期和案例全读一遍）。

| 当前不确定的是… | 读 |
| --- | --- |
| 现象 → 根因 → 处置的完整清单（A 容器 / B 编译 / C 版本配对 / D PD 网络 / E 测评 / F 归因 / G 运行期崩溃 / H 口径修正 / **I 启动与重启** / **J 我在跑哪份代码** / **K 上游归属**） | `references/pitfalls.md` |
| **引擎起不来、卡在 profile run，约 18 分钟后 `vector core timeout`** | `pitfalls.md` **I1**（含判据签名与已排除变量清单） |
| **重启报 `Free memory on device ... less than desired GPU memory utilization`** | `pitfalls.md` **I2** |
| **同容器多服务报 `EI0020 ... NPU network adapter socket`** | `pitfalls.md` **I3** |
| **`vllm_ascend.__file__` 指到了源码树 / 装完版本元数据不确定** | `pitfalls.md` **J1 / J2** |
| **A5（ascend950）编译时第三方依赖到底要不要铺** | `pitfalls.md` **B6** + **J3** |
| **任务书 / 上游文档说的行为在本环境对不上** | `pitfalls.md` **K1 / K2**，并回阶段 0 的**门禁 0-B** |
| 工号怎么打到进程上、怎么验收 | `references/process-ownership.md` |
| PD 启动参数逐项对照（错配 vs 可用）；"先找一份现成脚本" | `references/pd-launch-params.md` |
| 测评口径（**跨实验怎么比**、效应量怎么钉死、精度配对检验） | `references/bench-metrics.md` §1.7 |
| **AISBench 性能跑要不要预热、`--num-warmups` 怎么传、会不会毁掉 cold 轮** | `pitfalls.md` **E7** + `bench-metrics.md` §1.6 |
| 前缀缓存对照实验（数据集构造 / AISBench 接线 / pmu 扫描） | `references/prefix-dataset-and-sweep.md` |
| 完整案例时间线（可作模板；**§6 是后续验证结论**） | `references/case-mamba-apc-mtp-pd.md` |
