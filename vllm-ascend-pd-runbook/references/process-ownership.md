# 进程归属标记：让同事一眼看出"这台机器上的服务是谁的"

同机多人是常态。协商用卡的前提是**能看出占用者**——光把工号写进容器名不够，
因为同事最常看的是 `npu-smi` 和 `ps`，而这两个地方看的是**进程**，不是容器。

## 1. 为什么容器名不够（实测对照）

同一台机器、同一时刻：

```
$ npu-smi info            # Process name 列取自进程的 comm
| NPU  Chip | Process id | Process name   | Process memory(MB) |
| 0    0    | 2100856    | b00934843Owne  | 247                |   ← 打了工号：一眼知道是谁
| 0    0    | 1241997    | VLLMWorker_TP  | 45257              |   ← 没打：只知道是个 vLLM，不知是谁
```

默认 vLLM 把进程命名为 `VLLM::EngineCore` / `VLLM::Worker_TP0`，**归属信息完全丢失**。

## 2. 两层进程标记（互补，都要做）

| 层 | 覆盖的进程 | 机制 | 同事怎么看到 |
| --- | --- | --- | --- |
| **① 最重要** | EngineCore、Worker_TP*（**持有 NPU 显存的进程**） | `VLLM_PROCESS_NAME_PREFIX=<工号>` | `npu-smi info` 的 `Process name` 列 |
| ② | 主 `vllm serve` 进程（API Server） | `sitecustomize.py` + `setproctitle`（见 §4） | `ps -eo args` / `ps -eo comm` |
| ③ 辅助 | 容器、启动脚本、服务台账 | 容器名带工号；脚本放 `/mnt/share/<工号>/`；追加台账行 | `docker ps`、`ls /mnt/share/`、`cat running-services.txt` |

### 2.1 层 ①：`VLLM_PROCESS_NAME_PREFIX`（官方开关）

`vllm/utils/system_utils.py`：

```python
def set_process_title(
    name: str,
    suffix: str = "",
    prefix: str = envs.VLLM_PROCESS_NAME_PREFIX,   # ← 环境变量可配，默认 "VLLM"
) -> None:
    ...
    setproctitle.setproctitle(f"{prefix}::{name}")
```

`vllm/v1/executor/multiproc_executor.py` 用它给 `EngineCore` / `Worker` 命名，
所以这两个进程的**进程名**会带上你设的前缀。它们正是 `npu-smi` 里显示显存占用的行。

```bash
export VLLM_PROCESS_NAME_PREFIX="$OWNER"     # 例如 b00934843
```

实测效果：

```
npu-smi info:
| 0  0 | 4171970 | b00934843Work | 44508 |
| 1  0 | 4171984 | b00934843Work | 44508 |
ps -eo comm:
b00934843::Engi   b00934843::Work
```

前置条件：能 `import setproctitle`（vllm-ascend 镜像自带；缺了该函数直接 return，
进程名不变——这是"没生效"的常见原因）。

### 2.2 层 ②：主 serve 进程

主进程（API Server）**不**调用 `set_process_title`，所以要自己打。做法是让解释器启动时
执行一段 `sitecustomize`（`PYTHONPATH` 里放一个目录即可，无需改 vLLM 源码）：

```python
# <目录>/sitecustomize.py
import os
_owner = os.environ.get("VLLM_OWNER")
_role = os.environ.get("VLLM_SERVE_ROLE")
if _owner and _role:
    try:
        import setproctitle
        setproctitle.setproctitle(f"{_owner}:{_role}")
    except Exception:
        pass
```

```bash
export PYTHONPATH="$SITE_DIR:${PYTHONPATH:-}"
VLLM_SERVE_ROLE=vllm-serve-p vllm serve ...
```

它同时改写 `comm` 与 `cmdline`，所以 `ps -eo comm` 和 `ps -eo args` 都能看到：

```
86156 b00934843:vllm-   b00934843:vllm-serve-p     ← 主进程
```
（子进程随后会被 vLLM 的 set_process_title 覆盖成 `b00934843::Worker_TP0`，正是我们想要的）

## 3. ★ 两个踩过的坑（都别再用）

### 3.1 `exec -a` 无法穿透 shebang 脚本

`vllm` 是 console script（首行 `#!/usr/local/.../python`）。`exec -a NAME vllm serve ...` 时
**内核执行 shebang 脚本会重写 argv**，`NAME` 被丢掉：

```
A) exec -a TITLE_A <shebang 脚本>        → 实际 argv0 = /usr/local/.../python   ✗
B) exec -a TITLE_B <python> <脚本>       → 实际 argv0 = TITLE_B                ✓
```

（B 是可行的替代写法，但见下一条。）

### 3.2 用（B）的写法会让 EngineCore 原生崩溃

把启动命令写成 `exec -a NAME python <vllm 脚本> serve ...` 后，
**EngineCore 稳定启动失败**：

```
RuntimeError: Engine core initialization failed. Failed core proc(s): {'EngineCore': 255}
corrupted size vs. prev_size        ← glibc 堆损坏
```

EngineCore 没有自己的 traceback（原生 abort），连续 3 次复现（含清理资源后的干净环境），
退回 shebang 形式即恢复正常。原因未定位到根因，**结论是不要用这种写法**——
层 ② 的需求已经被 §2.2 的 sitecustomize 方案满足，且不改变启动方式。

排障建议：遇到 `EngineCore: 255` + `corrupted size vs. prev_size` 时，
先把启动命令行简化回 `vllm serve ...` 验证是不是调用形式引起的。

## 4. 怎么验证（别只看启动脚本打印了什么）

```bash
# 层①（NPU 侧，最终验收标准）
npu-smi info | sed -n '/Process name/,$p' | grep "$OWNER"
# ★ 2026-09-24 实测补充：这一列在**容器化进程上可能为空**（有 host PID、有容器内 PID，
#   Process name 却是空的）。此时**不是"没标上"** —— 用下面层② + 容器名 + 服务台账兜底，
#   不要因为这条 grep 返回 0 行就判定归属标记失效。
# 层②（进程侧）
ps -eo pid,comm,args | grep -E "^${OWNER}"
ps -eo comm | grep -E "^${OWNER}" | sort -u

# 环境变量是否真的进了引擎进程（不是只在自己 shell 里）
for p in $(pgrep -f '[v]llm serve'); do
  tr '\0' '\n' < /proc/$p/environ | grep -E 'VLLM_PROCESS_NAME_PREFIX|VLLM_OWNER'
done
```

**第 1 条才是同事实际会看到的画面**，应作为验收标准（`31_wait_ready_pd.sh` 已内置这三项）。

## 5. 服务台账（约定，不是锁）

启动脚本往 `<共享目录>/running-services.txt` 追加一行：

```
2026-09-23 01:42:28  owner=b00934843  tag=pmu512  P(dev=0,1,2,3,port=18100)  D(dev=4,5,6,7,port=18200)  model=/mnt/weight/Qwen3.6-35B-A3B  proxy=18400  log_dir=...
```

同事一条 `cat` 就知道当前谁在跑什么、占了哪些卡与端口。
**先查看（npu-smi / 台账）再协商**，不要直接 kill 别人的进程。

## 6. 已知限制

- `comm` 被内核限制为 **15 字符**，`npu-smi` 显示时还会去掉 `::`：
  `VLLM::Worker_TP0` → `VLLMWorker_TP`；`b00934843::EngineCore` → `b00934843Owne`。
  **工号放前缀**所以不受截断影响。
- 工号很长（>12 字符）时建议用短标识，保证角色信息也能露出。
- 未被 setproctitle 改名成功的辅助进程（如 `multiprocessing.resource_tracker`）
  的 `comm` 仍是 `python`，靠 `VLLM_OWNER` 环境变量识别。
- **★ 打了标就看不到原命令行**（2026-09-23 实测发现）：层 ② 用的是
  `setproctitle.setproctitle(...)`，它会把 argv 所在内存整体改写，于是
  `/proc/<pid>/cmdline` 里**只剩标记名，后面的参数全被 NUL 覆盖**：

  ```
  $ cat /proc/86156/cmdline | tr '\0' '\n'
  b00934843:vllm-serve-p
  (以下全为空行 —— 原 argv 已被抹掉)
  ```

  后果：`ps -eo args` 里看不到 `--prefix-match-unit` 之类的启动参数，
  `grep "prefix-match-unit" /proc/*/cmdline` 查不到任何东西
  （本次就因此一度以为服务参数无从核对）。
  **处置**：① 运行参数以**启动日志**为准（`30_launch_pd.sh` 会在启动时把
  关键参数打印一遍）；② 每次启动写一份 `<tag>.env` / manifest 到共享目录，
  参数与 tag 一一对应；③ 需要现场核对就走这两条 —— 实测**主进程与 vLLM 自己
  spawn 的子进程（EngineCore/Worker）的 cmdline 同样只剩标题**
  （例：`VLLM::EngineCore` 的 `/proc/<pid>/cmdline` 只有这 16 个字节），
  所以 `/proc/*/cmdline` 这条路对所有带标记的进程都不通。
  这是"可被同事识别"换来的代价，属于有意取舍，但必须知道。
- 本规则只解决"**看出是谁的**"，**不构成互斥/锁**。真要独占资源仍需同事间协商。
