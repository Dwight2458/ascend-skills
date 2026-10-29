# 前缀缓存对照实验：数据集构造、AISBench 接线、pmu 扫描

适用场景：要回答「前缀缓存/PD 复用到底命中多少、某个参数让它变好还是变差」，
而不是只跑一次吞吐。本文给一套**可复现、可对照**的做法，以及 2026-09-23 在
Qwen3.6-35B-A3B（hybrid Mamba + MTP + PD）上实测校准过的参数与耗时。

---

## 0. 先决定"用什么量、比什么"（否则后面全是白跑）

| 要回答的问题 | 该看的量 | 不该用的量 |
| --- | --- | --- |
| 生产者侧复用率 | **P 的 `vllm:prefix_cache_hits/queries`** | D 的 external（见 §4） |
| 消费者侧复用率 | **D 的 `vllm:prefix_cache_hits/queries`** | D 的 external |
| KV 有没有传过去 | D 的 `external_hits/external_queries`（≈传输成功率） | 拿它当复用率 |
| 端到端有没有变快 | TTFT/TPOT/ITL/E2EL（cold vs warm 两轮） | 单轮数字 |
| 有没有把模型答错 | 同数据集、同参数下的**精度对照**（共享前缀 vs 每请求唯一前缀） | 只看一次精度 |

**必须成对出现**：命中率 + 理论上限 + 负载形状（前缀长度、后缀长度、请求数、并发、输出长度）。
少任何一个，别人无法判断 60% 是"正常"还是"坏了"。

---

## 1. 前缀数据集怎么造（三条硬要求）

### 1.1 前缀必须从 prompt 位置 0 起逐 token 相同

前缀缓存按 hash 链匹配，只有**从头开始**逐 token 相同才可能复用。
做法：把前缀拼在数据集的 `question` 字段最前面（模板头是常量，
`模板头 + 前缀` 构成稳定共享段）。**不要**试图把前缀放到 question 后面。

### 1.2 各 arm 必须"每条请求 token 长度相同、内容分布相同"

否则 TTFT/命中率不可比。做法：所有 arm 从**同一段语料**里切**同样长度 T** 的前缀：

- `shared`：全部请求取 `语料[off:off+T]`（同一段，故可复用）；
- `unique`（低命中对照）：第 i 条取 `语料[随机 off_i : off_i+T]`（内容不同，
  位置 0 就分叉 → 不可能复用，是真正的 floor）。

`unique` 不是"加个序号"：必须换成**另一段真实文本**，否则读者会怀疑你
借了同一条前缀的便宜。

### 1.3 前缀长度必须以 token 计且 decode→encode 恒等

BPE 对极少数边界不是恒等的。切完先 `decode` 再 `encode` 校验 `len == T`，
不满足就换 offset 重切（本 skill 的 `60_make_prefix_dataset.py` 已实现，
最多试 80 个 offset 再报错）。否则会出现"名义 3200、实际 3199"，各 arm 参差。

### 1.4 GPQA 这类 csv 数据集：只能改题干那一列

`GPQADataset.load` 用**行号**决定选项洗牌模式（`shuffle_patterns[cnt % 4]`），
并固定按 `row[7]` 取题干、`row[8..11]` 取选项。所以：整行原样保留，
**只改 `row[7]`**，行数与行序不能动 —— 否则 gold 与选项错位，精度全废。

### 1.5 每条 arm 留一份 meta 自证

落盘 `.meta.json`：每请求前缀的 sha1/offset/token 数、数据行数、
**原始数据集行序指纹**、语料 token 总数。三件自证：
① 各 arm 的行序指纹相同（同顺序）；② `shared` 的不同前缀数 = 1、`unique` = N；
③ 每条前缀 token 数 = T。评审时不用再跑一遍就能核对。

---

## 2. AISBench 接线（用 `--config-dir`，不要写进 site-packages）

AISBench 的配置解析契约（读 `cli/config_manager.py`）：

- `--config-dir <dir>` 会**优先**搜索 `<dir>/datasets` 与 `<dir>/models`；
- 数据集配置文件里必须有**名字以 `_datasets` 结尾**的变量（list[dict]）；
- `--config-dir` 之外还能给 `--datasets <绝对路径.py>`（`match_cfg_file` 对
  "本身就是已存在文件"的 pattern 直接返回该文件）。

于是本次的做法是：**配置与数据集全放自己的共享目录**，通过 `--config-dir` 注入。
好处：不动容器 site-packages，**不会像老办法那样把同事的软链覆盖掉**
（`ais_bench/datasets/gsm8k/test.jsonl` 常被各家工具互相覆盖）。

### 2.1 ★ 各数据集的 loader 契约不统一（这是最容易静默失败的地方）

| 数据集 | loader 签名 | `path` 语义 | `name` |
| --- | --- | --- | --- |
| GPQA | `load(path, name)` | 目录 | **必填**，`os.path.join(path, name)` |
| GSM8K | `load(path)` | **目录**，写死读 `<path>/train.jsonl` 与 `<path>/test.jsonl`（两个都要存在，train 可为空文件） | **不能传**，传了 `TypeError: got an unexpected keyword argument 'name'` |

**两种错法的症状一模一样**：AISBench **rc=0**、汇总表指标全是 `-`、
该 pass 的命中率自然全 0。真实异常埋在
`<work-dir>/<ts>/logs/infer/<model>/<dataset>.out`。

推论：① 采集脚本必须做"**观察到的请求数 > 0**"自检（否则 0 样本的 pass
会被当成有效结果落盘）；② 换数据集先读它的 `load()` 与 `open()` 拼法，
不要照抄上一个数据集的配置。

### 2.2 模型配置：按"生成预算"分几套，而不是一套参数跑到底

同一套模型配置跨所有 pmu 复用；差异只在**输出预算与思考开关**：

| abbr | 思考 | max_out_len | 用途 |
| --- | --- | --- | --- |
| `vllm-acc-think` | 开 | 4096 | 正式 CoT 精度（很贵，见 §3.3） |
| `vllm-acc-nothink` | 关 | 256 | pmu 扫描（命中量化与输出长度无关，省时） |
| `vllm-acc-not1024` | 关 | 1024 | 精度对照（关思考也要给够推导预算） |
| `vllm-acc-gsm8k` | 开 | 1024 | 与历史 GSM8K 基线对齐 |

共同点：`temperature=0`、`ignore_eos=False`（**开了会强制跑满 max_out_len，精度就废了**）、
`request_rate=0`、`batch_size` = 服务的 `--max-num-seqs`（客户端并发不要超过服务上限，
否则只是客户端排队，白等）。

---

## 3. 每轮耗时标定（先标定再决定跑多少题）

实测（A3-3，TP4 + TP4，MRv1 + MTP1 + `--enforce-eager`，PD + proxy，
`batch_size=8`，单条 prompt ≈3.4k token）：

| 负载 | 单条耗时 | 198 题单轮 |
| --- | --- | --- |
| GPQA Diamond，关思考，cap 256 | **7.4 s** | ~25 min |
| GPQA Diamond，关思考，cap 1024 | **21 s** | **~70 min** |
| GPQA Diamond，开思考，cap 4096 | **65 s** | **~3.6 h** |
| GSM8K 4-shot CoT，开思考，cap 1024 | **~1.7 s** | 300 题 ~8.5 min |

**结论**：
- **扫描轮用小集（N=16~32）+ 低输出配额**：命中量化是"每条请求一个定值"，
  与 N 无关，N 只影响统计与耗时。用全量 198 跑 5 个 pmu 是浪费 5 小时。
- **正式精度必须用全量**，所以要单独安排一轮；开思考的成本要先算清楚再动手。
- 单条耗时差异主要来自**输出长度**（关思考并不会让 Qwen 系停止写推导，
  见 pitfalls E10），不是 prompt 长度。

---

## 4. 命中率采集与判读（PD 场景）

三个计数器（详见 `bench-metrics.md` §1.2）：
P 本地 = 生产者复用；D 本地 = 消费者复用自己持有的块；
D external = `提示总 token − D 本地命中`，即**连接器填充率**，天然≈100%。

采集方式：**每个 pass 前后各打一次快照取差**（不要读累计值），
并且**每请求指标要除以本 pass 实际完成的请求数**（计数器增量），
**不要除以数据集 N** —— AISBench 会额外发 1 条连通性预热请求
（实测 N=32 时计数器上看到 33）。

### 4.1 hybrid Mamba + MTP 下"可复用长度"的判读（本模型实测）

必须同时成立的几条（代码级，`vllm/v1/core/kv_cache_utils.py` 与
`vllm/v1/core/sched/scheduler.py`）：

1. **匹配粒度 = `--prefix-match-unit`**（= `hash_block_size`）。
   不设则取各 cache group block size 的 GCD；且它必须能整除**每个**
   prefix-cacheable group 的 block size，否则启动直接报错。
2. **Mamba group 必须是 `--mamba-cache-mode align`**，否则
   `resolve_kv_cache_block_sizes()` 直接退回"不做细粒度哈希"。
3. **细粒度 partial hash hit 的前提是 `pmu < block_size`**
   （scheduler: `mamba_partial_cache_hit = ... and hash_block_size < block_size`）。
   本次 block_size 被自动抬到 1024，所以 pmu=16/64/256 都在这个区间，
   pmu=1024 就不在了。
4. **开了 MTP/EAGLE 会砍掉最后一个整块**：
   ```python
   last_cache_position = request.num_tokens - request.num_tokens % block_size
   if self.use_eagle:
       last_cache_position = max(last_cache_position - block_size, 0)
   # 注释原文：With Eagle, FullAttn prunes the last matching block,
   #          so back off one block to avoid a Mamba cache miss.
   ```
   即"带上限 3 块"的负载在 MTP 下最多复用 2 块（这正是 pmu=512 时
   prefix=3200 只命中 2048 的直接解释）。
5. **MTP 下 `mamba_has_prefill_checkpoint_blocks` 恒为 False**
   （源码注释 `# TODO: support spec decoding`）→ 走"块边界 + 强制早停
   （prompt 尾部 hash 边界 / 共享前缀 junction）"这条物化路径。

### 4.2 实测：pmu 只决定"粒度"，能不能兑现要看负载形状

`prefix_repetition`（prefix 3200 / suffix 128 / 32 请求 / 输出 32 / 并发 8，
`block_size=1024`，块对齐上限 3072/3327 = 92.31%）：

| pmu | warm 轮 P 本地 | 每请求命中 | 相对块对齐上限 |
| --- | --- | --- | --- |
| 16 | 91.37% | 3040 | 差 32 token（**细粒度收益兑现**） |
| 64 | 91.37% | 3040 | 同上 |
| 256 | 62.52% | 2080 | 掉约 1 块 |
| 512 | 61.56% | 2048 | **正好 2 块**（= 3072 − 1024，EAGLE 砍一块） |

GPQA 形状（前缀 3200 + 模板头 ≈ 260 + 题目/选项，`block_size=1024`）：

| pmu | warm 轮 P 本地 | 每请求命中 |
| --- | --- | --- |
| 16 | 88.86% | **3072（正好 3 块）** |
| 64 | 88.86% | 3072 |

**怎么读**：

- 粗粒度（≥256）会把可复用长度**整块地**削掉，细粒度（16/64）能贴着块边界
  把收益补回来 —— 这就是 `--prefix-match-unit` 值得调的原因，也是
  PR #16528 想优化的点（它是"提升"，不是"从 0 到有"）。
- 当**负载本身的可复用长度已经是整块倍数**时（GPQA 形状 = 3072），
  16 与 64 得到同一结果 —— 说明**pmu 只决定粒度、不决定上限**。
  所以"扫 pmu"时**必须选一个可复用长度不在块边界上的负载**，
  否则扫出来的是一条平线，会得出"这个参数没用"的错误结论。
- 每请求命中是**聚合值**（`hits / 完成请求数`）。当各请求命中的块数不一致时
  它只是均值；要精确到"每条请求落点"需要另开日志（本文未做），
  所以结论只写到"整块级"。

### 4.3 低命中对照组（`unique` 前缀）给出的是 floor

- GPQA 每请求唯一前缀（pmu=16）：P 本地 **1.79%**，每请求 ~62 token。
  这 62 token 就是**常量模板头**（共享的 `align_prompt` 前 ~64 token）——
  它不是 0，而是"只有固定模板部分能复用"。
- 对照组的意义：证明"命中率不是靠模板头混出来的"，并给出该负载的 floor。
  报命中率时应一并给 floor，读者才知道 88.86% 里有多少是真前缀贡献。

---

## 5. pmu 扫描的编排（可断点续跑）

`70_sweep_pmu.sh` 的骨架，要点逐条都是踩出来的：

1. **每个 pmu 重启一次引擎**：`--prefix-match-unit` 是**启动参数**；
   重启顺带给出"缓存为空"的真 cold 口径（`/reset_prefix_cache` 在引擎上是 404）。
2. **arm 之间不重启**：`pass1=cold`、`pass2=warm`，同 arm 内对照。
3. **停引擎只杀自己的**（按工号标记），并**等残留进程清零**再启动，
   否则两个引擎抢同一批卡。`pkill -f` 的 pattern 首字符要用 `[x]` 包住，
   否则 pattern 会命中"正在执行 pkill 的那个 shell"。
   ★ 注意 pattern 要写成 `[${OWNER:0:1}]${OWNER:1}`：直接写 `"[b]$OWNER"` 会展开成
   `[b]b00934843`（多一个 b）→ 一个进程都杀不掉，还会**误判成"已无残留"**。
4. **断点续跑**：每个 arm 一个结果文件，已存在且非空即跳过；整轮都齐则跳过该轮。
   长跑必须能扛住单点失败（某轮失败记录后继续下一个 pmu）。
5. **arm 顺序**：先跑与历史表同口径的 `prefix_repetition`（可直接对齐基线），
   再跑真实数据集（GPQA/GSM8K）的 shared，再跑 unique 对照。
6. **失败要落盘**：`<arm>.invalid.json`（保留证据但不计为完成）。

---

## 6. 精度协议怎么写进报告

必须写清四件事，否则数字不可比：

1. **数据集与样本数**（GPQA Diamond 全量 198 / GSM8K 300 条）；
2. **思考开关与输出配额**（`enable_thinking` + `max_out_len`）—— 实测这两项
   能从根上改变结果（cap 256 时 5/12 抽不到答案、精度 16.67%；cap 1024 时
   只剩 1/12 抽不到、精度 41.67%）；
3. **抽取口径**，并把"官方口径"与"稳健口径"两个数都报（见 pitfalls E11：
   思考模型的 `</think>` 后正文常先出现"计划版答案"，两个口径会差出好几个点）；
4. **对照分组**（无前缀 / 共享前缀 / 每请求唯一前缀），以及"同顺序、同前缀、
   同到达率、同生成参数"是如何保证的（数据集文件 + meta 指纹 + 同一套模型配置）。

### 6.1 一个跑通的样例（GPQA Diamond 198，关思考 + cap 2048，单臂 ~49 min）

| arm | P 本地命中 | 每请求复用 | 有显式答案 | 完成子集精度 |
| --- | --- | --- | --- | --- |
| `shared`（共享前缀） | 58.68% | 2038 | 104/198 | **90.4%** |
| `unique`（每请求唯一前缀） | 0.30% | 10.3 | 100/198 | **90.0%** |

**怎么读这组数**：把复用从 10 token/请求拉到 2038 token/请求，完成子集精度只动 0.4 个点
（远小于抽样误差）→ **KV 是复用来的还是现算的，对答案正确性没有可观测影响**。
这就是"高命中 + 低命中对照"要回答的问题；只报一个高命中的精度数是回答不了的。

同时注意：**别把"整体精度"当模型精度报**——该配置下 ~50% 样本没写完，
整体数（把 NULL 算错）只有 47.47%，而完成子集是 90.4%。两个数必须一起给。
