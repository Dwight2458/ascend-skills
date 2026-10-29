# 案例：hybrid Mamba 模型在 APC+MTP 下"前缀命中率为 0"是否已修复

**可作为同类任务的模板**：目标问题 → 分层拆解 → 六个阶段 → 三次返工与更正 → 分层结论。
读它的价值不在结论（结论只对该版本组合成立），而在**流程形状**与**返工点**。

---

## 1. 任务与目标问题

- 机器：A3（16 die，每 die 64GB HBM），有别人的容器占 1 张卡
- 模型：Qwen3.6-35B-A3B（bf16，40 层 = 30 层 `linear_attention` + 10 层 `full_attention`，
  256 experts，A3B）→ 属 hybrid Mamba/GDN 模型
- 目标组合：vLLM v0.29.0 + vLLM-Ascend main
- 要拉开的关键特性：**Model Runner V2、PD 分离、前缀缓存（APC）、MTP**
- 待验证的问题：上游 vLLM v0.29.0 是否已修复"Mamba 类模型 APC+MTP 命中率为 0"
  （现象描述为"命中 Mamba state 少一页"）

**关键前提（后来被证明很重要）**：该问题主要在 **PD 分离的生产者（P）侧**触发，
单实例/colocated 不走那段角色相关逻辑。

---

## 2. 三次返工（最有价值的部分）

### 返工 1：把"单实例"当成了验证场景

- 先做了单实例（TP4，APC+MTP，MRv2）测出命中率 47.06%（MTP 关 94.12%），
  一度以为"修复生效、但 MTP 让命中率减半"。
- 对照代码后发现：处理角色差异的补丁
  （`patch_mamba_block_aligned_split.py`）第一句就是
  `if kv_transfer_config is not None and kv_transfer_config.is_kv_consumer:` ——
  **单实例时 `kv_transfer_config is None`，整段逻辑被跳过**。
- 结论：这份数据**不能**用来判定该问题是否修复，只能作为"部署可用 + 基线"参考。
- **教训**：先确认问题发生在哪条代码路径上，再决定用什么部署形态去验。

### 返工 2：把"CANN 9.2.0 镜像跑不起 PD"误判成"机器不能做 PD"

- 现象：Mooncake `TransferEngine init = -1`；同时测到 16/16 NPU RoCE 口 `link=DOWN`、
  光模块收光 ≈ 0、无 LLDP、NPU ping 自己的网关 100% 丢包。
- 于是（错误地）得出结论"本机做不了 PD，是硬件/网络阻塞"。
- 真正的对照：**同一台机器、同一个 mooncake 版本**，换 CANN 9.1.0 镜像 →
  `ret=0`，PD 完整跑通（冒烟 200、传输装上、D external 命中 99.9%）。
- **教训**：物理现象（端口 DOWN）与因果结论（PD 能不能跑）之间必须留一步对照。
  这也正是 `vllm-ascend-debug` 里"不要仅凭错误码认定网卡/传输库有缺陷"的意思。

### 返工 3：参数不对齐 + 指标口径错

- 参数：初始 PD 配置用了**管理网网卡**、缺 `--prefix-match-unit 16` /
  `--mamba-cache-mode align` / `--enforce-eager` / `engine_id`、还 preload 了 jemalloc。
  虽然这些不是 PD 起不来的根因（已用对照排除），但**不带前两个就测不出上游 PR 报的那类现象**。
- 口径：读 D 侧命中率时看错计数器（应看 `external`），把 D 的复用记成 0。
- **教训**：参数逐项对齐已知可用配置；命中率必须写清"哪个角色看哪个计数器 + 理论上限"。

---

## 3. 分层结论（最终形态）

把问题拆成不重叠的层，每层给证据：

| 层 | 结论 | 证据 |
| --- | --- | --- |
| 镜像自带 vLLM | ❌ 不含目标修复 | `0.28.0+empty`，`arg_utils.py` 里没有 `PREFIX_CACHE_RETENTION_INTERVAL_UNSET` |
| vLLM 版本分布 | 目标修复**只在 release 分支**，main 没有 | `git log --all --grep` 命中 `#55760/#55861/#55863` 仅在 `releases/v0.29.0` |
| 修复是否走到（配置层） | ✅ 生效 | `is_hybrid=True`、`method` 归一化为 `mtp`、`use_eagle()=True` → `prefix_cache_retention_interval=None`；日志 `defaulting ... to dense checkpointing` |
| 传输层（PD 数据面） | ✅ 正常（CANN 9.1.0 镜像） | `install AscendDirectTransport`、`network port is down` = 0、冒烟 200、D external 命中 99.9% |
| worker 执行层（**MRv2**） | ❌ **崩** | `copy_kv_cache_blocks_inplace` → `'tuple' object has no attribute 'device'`，P 引擎死亡，命中率无从观测 |
| worker 执行层（**MRv1** 对照） | ✅ 正常 | 32/32 成功、`tuple` 错误 0、P 命中率 warm 达块对齐上限（1600→59.29%、3200→91.37%） |
| 细粒度匹配 | ⚠️ 未完全兑现 | 3200 命中 3040 token（16 对齐）而非块对齐的 3072 |

**一句话结论**："命中率为 0"在 v0.29.0 + MRv1 下不复现（且达块对齐上限）；
在 **MRv2** 下问题更严重——不是命中率为 0，而是 **partial prefix hit 直接把 P 打崩**
（对应未合入的 vllm-ascend PR，MRv2 专属：Attention KV 是 tuple、Mamba state 是 list，
而 vLLM 的 CoW helper 期望扁平张量集合）。细粒度收益仍需另一个未合入 PR。

---

## 4. 阶段动作清单（可当 checklist 复用）

**阶段 0 预检**：SSH/主机 → `npu-smi info` / `-t topo` / `-t proc-mem`（找空闲卡）→
docker images/ps → `ss -ltn` → 源码 commit 与分支 → 权重与 `config.json`
（读 `architectures` / `layer_types` / `mtp_num_hidden_layers`）→ `hccn_tool` 链路状态。

**阶段 1 起容器**：用现成脚本；无人值守改 `-d sleep infinity`；
记录**容器内 CANN 版本**；确认 vLLM/Ascend 预装版本是否为目标版本（看代码特征）。

**阶段 2 编译**：
读 `.github/*commit` 定配对 → 编 vLLM（`VLLM_TARGET_DEVICE=empty`，注意 cargo 离线）→
编 ascend（排除历史 build、或就地 checkout 复用算子缓存、预置离线依赖、
打 CANN 设备 ID 补丁、打可选导入补丁）→ 装完验三件事（版本/扩展/`get_physical_device_id`）。

**阶段 3 起服务**：
**先跑 Mooncake TE 门禁（期望 `ret=0`）** → 设数据面网络环境 → 用已知可用参数起 P/D →
起 proxy → 等就绪 + 冒烟 → **核验关键证据计数**（dense checkpointing /
AscendDirectTransport / network port is down / startup complete）。

**阶段 4 测评**：构造前缀数据集 → cold/warm 两轮 → 命中率（P 本地 / D external +
块对齐上限）→ 性能（warm 轮、写清条件与样本量）→ 精度（注意抽取口径与截断）。

**阶段 5 复现/对照**：按"有区分力"选对照（换镜像、换 runner、换前缀长度、旁路 proxy、
MTP 开关）→ 保留现场证据 → 分层给结论 → 明确区分"物理现象"与"因果结论"。

---

## 5. 证据留档建议

```
results/
├── pd-mr2/            # 崩溃现场：日志 + 栈 + 请求 200/500 计数
├── pd-mr1/            # 对照：summary.json（含 external 计数器）+ 原始 result json
├── mr1-p1600/         # 另一前缀长度，用于对齐上游 PR 的现象
├── accuracy/          # 原始 summary + 重打分结果
└── env/               # 镜像/CANN/mooncake 版本对照探针输出
```

每个目录里放一个 `evidence.txt`：采集时间 + 关键计数 + 根因栈。
崩溃的引擎**不要急着重启**，先把现场落落盘。

---

## 6. 后续（2026-09-23）：#16449 验证结果 —— 效应量「一个 Mamba 对齐页」

§3 留的 A/B 做完了（a3-2 `80.5.9.133`、容器 `dev-b00934843-vllm`、CANN 9.1.0、
vLLM `98dff2a81d` + vLLM-Ascend `4cc4e0ef7`（含 #16449）、MRv1 + APC + MTP1、
`--prefix-match-unit 16 --mamba-cache-mode align`）。

### 6.1 命中率：效应量精确等于 1024 token

用**同工具同参数**的 `prefix_repetition` 对照（`queries` 逐字相同：p3200 都是 106466、
p1600 都是 55264），把 `Δhits` 除以**命中者条数**（cold=31、warm=32），
**全部整除、零残差**：

| 用例 | 不含 #16449（即 §3 的构建） | 含 #16449 | 差 |
| --- | --- | --- | --- |
| p3200 cold | 31 × **2048**（2 页） | 31 × **3072**（3 页） | **+1024 = +1 页** |
| p1600 cold | **0** | 31 × **1024**（1 页） | **+1024 = +1 页** |
| p1600 warm | 32 × **1024** | 32 × **1712**（=107×16） | +688（被 prompt 长 1727 封顶） |

`p1600 cold` 的 **0 → 1024** 就是 §3 里那句「producer prefix hits are pinned to 0」的症状
被修好；效应量与 PR 原文「backs off **one whole** Mamba alignment page」逐字吻合。
TTFT 随之改善（p1600 warm mean 1250→961 ms、p99 1493→1083 ms），TPOT/ITL 不变。

> ⚠️ **方法学教训**：同一轮里换用 GSM8K 公共前缀那组做对照，会得到「两边都是 3041 tok/req、
> 无增益」的**错误**结论 —— 那个口径已饱和（两边都到共享前缀的 95%），没有动态范围。
> 换成有余量的 `prefix_repetition`（基线 31%~62%）才看得出差异。见 `bench-metrics.md` §1.7。

### 6.2 但它同时引入了一个崩溃（收益与代价同源）

warm 轮（第二遍同请求）把 P 引擎打死在**上游** `vllm/v1/core/sched/scheduler.py:999
assert num_new_tokens > 0`。判别实验（同会话 A/B，只改「留下多少个新 token」）定死机制：
**整条 prompt 全命中 → `num_new_tokens = 0` → 断言**；「预算穿透」类假设被排除
（每条留 47.5 个新 token 的那组反而活 100/100）。

**与 #16449 同源**：取消 EAGLE 尾块丢弃**既是**那「+1 页」的来源，
**也正是**「至少一个块要重算、`num_new_tokens > 0`」的隐含保证。
反证吻合 —— 不含 #16449 的构建在同样 warm 轮里每条仍剩 287~704 个新 token，永不为 0，
所以（**与 §3 的 MRv2 崩溃是两个不同的问题**）旧构建上根本没有这个现象。
完整现象/判别/反证见 `pitfalls.md` G1。

**修复方向：不建议回退 #16449** —— 收益与崩溃是同一枚硬币的两面。
应在上游给 `num_new_tokens == 0` 补分支（全命中请求按 1 个 token 占位调度），
或在 ascend 侧于纯生产者全命中时保留 1 个 token 的重算。

### 6.3 精度：无退化

GPQA Diamond 198 题、关思考 + `max_tokens=2048` + `temperature=0`（与对照逐字同口径）：
61.11% vs 63.64%，**配对 McNemar p = 0.54**。按「是否被 `max_tokens` 截断」拆开后，
**未截断的 92 题上完全打平（89.13% vs 90.22%，p=1.00）**，整体 −5pp 100% 来自被截断的 106 题。
（配对用 AISBench 记录里的 `id` 字段 —— 按行号配对会因「预测按完成顺序写盘」而全错。）
