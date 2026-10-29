# PD 启动参数逐项对照

来源：一次真实 PD 任务里，我的初始配置 vs 两份"已知可用"配置。
**左侧那一列是踩过的错**，右边是可用值。逐项对齐是复现/对照问题前的必要动作——
参数不对齐时，测出来的现象和上游 PR 报的现象对不上，结论就没法比。

## 0. 已知可用的两份参照

| 参照 | 场景 | 位置（本机历史资料） |
| --- | --- | --- |
| `glm5-pd/`（A3，跨机 PD，GLM-5.2 W4A8C8 + MTP） | P 在 a3-2、D 在 a3-3，TP8×2 + DP2 | `env.sh` / `p-serve.sh` / `d-serve.sh` / `proxy.sh` |
| `qwen36-apc-pd-on-a5/`（A5，同机 PD，Qwen3.6-35B-A3B + MTP1） | 950DT 0-3 P / 4-7 D，TP4×2 | `start.sh` / `probe.py` |

**动手前先找现成的可用脚本**，尤其看注释——现场经验常写在注释里
（例如「不要设 `HCCL_INTER_HCCS_DISABLE=true`，否则 HCCL 会放弃超节点 UB 回退到已 DOWN 的 RoCE 口」）。

## 1. 环境变量

| 变量 | ❌ 我最初 | ✅ 可用配置 | 说明 |
| --- | --- | --- | --- |
| `VLLM_HOST_IP` | 未设 | 数据面 IP | 建议显式设置 |
| `HCCL_IF_IP` | 管理网 IP（`80.5.9.x`） | `$VLLM_HOST_IP`（`172.27.5.x`） | **用数据面** |
| `HCCL_SOCKET_IFNAME` | 管理网卡（`enp194s0f0`） | `data0.172` | **用数据面** |
| `GLOO_SOCKET_IFNAME` | 同上 | `data0.172` | 同上 |
| `TP_SOCKET_IFNAME` | 同上 | `data0.172` | 同上 |
| `HCCL_INTER_HCCS_DISABLE` | 未设 | **`false`** | 设 `true` 会回退到已 DOWN 的 RoCE 口 |
| `HCCL_OP_EXPANSION_MODE` | `AIV` | `AIV` | — |
| `HCCL_BUFFSIZE` | `1024` | `400`（GLM）/ `1024`（Qwen3.6） | 模型相关 |
| `HCCL_CONNECT_TIMEOUT` / `HCCL_EXEC_TIMEOUT` | 未设 | `1200` / `1200` | 大模型加载慢，设上更稳 |
| `PYTORCH_NPU_ALLOC_CONF` | `expandable_segments:True` | 同 | 减少碎片 |
| `OMP_PROC_BIND` / `OMP_NUM_THREADS` | `false` / `10` | 同 | — |
| **`LD_PRELOAD`** | **jemalloc** | **不设** | PD 场景不要 preload（与 mooncake 可能冲突） |
| `LD_LIBRARY_PATH` | 加 mooncake 目录 | 同（或 `/usr/local/lib`） | **必须**，否则 TE dlopen 失败 |
| `VLLM_USE_V2_MODEL_RUNNER` | `1` | 视目标而定（`0`/`1` 都可跑，行为不同） | 见 §4 |
| `VLLM_VERSION` | 未设 | `0.29.0` | 源码构建时**必须**覆盖版本门控 |
| `VLLM_ENGINE_READY_TIMEOUT_S` | 未设 | `3600` | 大模型/慢盘建议设 |
| `VLLM_EXECUTE_MODEL_TIMEOUT_SECONDS` | 未设 | `30000` | 同上 |

## 2. 并行与设备

| 项 | ❌ 我最初 | ✅ 可用配置 | 说明 |
| --- | --- | --- | --- |
| TP | 2 | **4** | Qwen3.6-35B-A3B 在 A3/A5 上的可用值 |
| P 设备 | `0,1` | `0,1,2,3` | 见下 |
| D 设备 | `2,3` | `4,5,6,7` | 与 P 分开 |
| `--enable-expert-parallel` | 开 | A5 的 Qwen3.6 未开；GLM-5 开了 | 与模型/拓扑相关，先跟最贴近的参照 |

> 设备号是**本次任务的值**，不要照抄。A3 是 16 个 die（0-15），A5 形态不同。
> 起服务前用 `npu-smi info -t proc-mem` 确认目标卡空闲；
> 若被别人的容器占用，不要杀别人的进程，换卡。

## 3. `vllm serve` 参数

| 参数 | ❌ 我最初 | ✅ 可用配置 | 为什么重要 |
| --- | --- | --- | --- |
| `--enable-prefix-caching` | 有 | 有 | 被测特性本体 |
| `--prefix-match-unit` | **缺** | **16** | 细粒度命中；不带它测出的粒度与上游 PR 对不上 |
| `--mamba-cache-mode` | **缺** | **align** | hybrid Mamba 的 state 检查点模式 |
| `--enforce-eager` | **默认加**（"先求稳"） | **不加**；改用 `--compilation-config '{"cudagraph_mode":"FULL_DECODE_ONLY"}'` | ★ 2026-09-24 修正：eager 明显更慢，而且若被测问题本身关于**图分发**（如 PR#17128），加它会把被测路径整个抽掉 → 测出来的"没问题"无意义。详见 SKILL.md 阶段 3"图模式与 `--enforce-eager` 的取舍" |
| `--max-model-len` | 32768 | 32768 | — |
| `--max-num-batched-tokens` | 8192 | 8192（P）/ 128（GLM D） | 大模型 prefill 吃激活内存 |
| `--max-num-seqs` | 64 | **8** | 配合并发上限；压测并发不要超过它 |
| `--gpu-memory-utilization` | 0.85 | **0.72** | P/D 各占一半卡，留足余量 |
| `--speculative-config` | `{"method":"qwen3_5_mtp","num_speculative_tokens":1}` | 同上 **+ `"enforce_eager":true`** | MTP 开；`enforce_eager` 更稳 |
| `--trust-remote-code` / `--seed` | 有 | 有 | — |

## 4. `--kv-transfer-config`

```jsonc
{
  "kv_connector": "MooncakeConnectorV1",
  "kv_buffer_device": "npu",
  "kv_role": "kv_producer",          // P；D 用 kv_consumer
  "kv_parallel_size": 1,
  "kv_port": "31000",                // D 用 31100；同机部署 P/D 必须不同端口
  "engine_id": "0",                  // D 用 1；缺省会生成 UUID
  "kv_connector_extra_config": {
    "prefill": {"dp_size": 1, "tp_size": 4},
    "decode":  {"dp_size": 1, "tp_size": 4}
  }
}
```

| 项 | ❌ 我最初 | 说明 |
| --- | --- | --- |
| `kv_buffer_device` / `kv_parallel_size` | 未写 | 会取默认值，但显式写更清楚 |
| `engine_id` | 未写 | 显式给 0/1，便于日志对齐 |
| `kv_port` | P 30000 / D 30100 | 同机部署必须不同；跨机可以相同（GLM 参照两边都是 30000） |
| `kv_ip` | 未写（默认 `127.0.0.1`） | 可用配置也未写，保持默认即可 |
| `use_ascend_direct` | 写了 `true` | **该键在 vllm-ascend 的 Python 代码里根本没被使用**（grep 无命中），写了也没用 |

## 5. 换 model runner 是一把有效的对照开关

```bash
MR_V2=1   # ModelRunner V2：走 vllm_ascend/worker/v2/model_runner.py
MR_V2=0   # ModelRunner V1：走 vllm_ascend/worker/model_runner_v1.py
```

`vllm_ascend/worker/worker.py` 里是 `if self.use_v2_model_runner:` 才 import v2 的 runner，
所以这个开关很干净。**验证切换是否真的生效**：

```bash
# 1) 进程内环境
for p in $(pgrep -f "[v]llm serve" | head -1); do tr '\0' '\n' < /proc/$p/environ | grep VLLM_USE_V2_MODEL_RUNNER; done
# 2) 日志里的路径证据：v2 专属的栈帧/函数不应出现
grep -c 'copy_kv_cache_blocks_inplace' <P 日志>     # MRv1 下应为 0
```

两条 runner 路径的**行为差异**是真实存在的（本次实测：MRv2 在 partial prefix hit 时崩溃，
MRv1 正常且命中率达块对齐上限），所以换 runner 既是"能不能跑"的开关，
也是定位"问题是否某条 runner 专属"的对照。

## 6. 端口与 proxy

| 项 | 本次取值 | 说明 |
| --- | --- | --- |
| P 端口 | 18100 | |
| D 端口 | 18200 | |
| proxy 端口 | 18400 | |
| P kv_port / D kv_port | 31000 / 31100 | 同机必须不同 |

起之前 `ss -ltn` 查占用（`--net=host` 下全机共享）。
官方 proxy 可用；若行为难排查，用 `scripts/32_min_pd_proxy.py` 做旁路对照。
