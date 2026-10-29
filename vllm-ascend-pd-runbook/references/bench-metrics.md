# 测评口径与流程

目标：让"命中率 / 性能 / 精度"三个数字**口径可复核**——别人拿到你的脚本、参数、
结果文件能算出同一个数。（踩坑细节见 `pitfalls.md` 的 E 节。）

---

## 1. 前缀缓存命中率

### 1.1 公式（唯一口径）

```
hit_rate = Δ(vllm:prefix_cache_hits_total) / Δ(vllm:prefix_cache_queries_total)
```

- 单位是 **token**，不是请求数。
- **⚠️ 但 `hit_rate` 并不"可比"**（2026-09-23 更正；前一版写的是"天然被每条请求的输入长度
  归一化"，**是反的**，并据此误导出一次错误结论）：分母 `queries` 是**提示 token 总数**，
  它取决于 prompt 模板 / shot 数。换个模板分母就变，同一个引擎能差出 30 个百分点。
  实测对照：AISBench 4-shot 模板（≈4692 tok/req）vs 裸 chat 模板（≈3269 tok/req），
  `hit_rate` 64.82% vs 93.03% 看着差异巨大，而 `hits_per_req` 是
  **3041.58 vs 3041.28 —— 几乎完全一样**。
- **跨实验要报的量是 `hits_per_req = Δhits / Δreqs_ok`**（见 §1.8），
  它以共享前缀长度为上界，不受模板长度影响。
- 解析时注意 Counter 名带 `_total` 后缀。
- 推荐正则（兼容带/不带 `_total`、带/不带 label）：
  `^<name>(?:_total)?(?:\{[^}]*\})?\s+([0-9.eE+-]+)\s*$`，同名多序列求和。

### 1.2 PD 场景到底哪三个计数器、各自是什么（最容易读错的一节）

PD 下有 **三个** 前缀缓存计数器，语义完全不同，混用会写出错结论：

| 位置 | 计数器 | 到底是什么 | 会不会骗你 |
| --- | --- | --- | --- |
| **P（producer）** | `vllm:prefix_cache_hits_total` / `queries_total` | 生产者自己的缓存复用。**上游 PR 里 "producer prefix hits" 指的就是它**，pmu/mamba 对齐效应也只看它 | 不会，这是唯一干净的"复用率" |
| **D（consumer）** | `vllm:prefix_cache_hits_total` / `queries_total`（本地） | 消费者复用**自己已经持有的块**。有共享前缀时会命中（实测 3200 前缀下 1920~2048 token/请求） | 不会 |
| **D（consumer）** | `vllm:external_prefix_cache_hits_total` / `queries_total` | **连接器取回的填充率，不是复用率**。恒等式：`ext_queries = 提示总 token − D 本地命中`，`ext_hits ≈ ext_queries`（PD 下每条请求缺的部分都要从 P 取，取成功了就算 hit） | **会**。它天然接近 100%，把它当"复用率"会得出"KV 几乎全被复用"的错误结论 |

恒等式实测（pmu=16、prefix_repetition、warm 轮、32 条请求）：

```
D: local_hits=61440 (=1920×32)   queries=106498
   ext_queries = 106498 − 61440 = 45058   ← 与实测完全相等
   ext_hits    = 45026  → 99.93%          ← 这是"缺的部分取回来了"，不是复用
P: local_hits=97280 (=3040×32)   queries=106466 → 91.37%   ← 真正的复用率
```

> 踩过的坑：早前一版文档写"读 D 的命中率要看 external，看本地会得到 0 的假象"。
> 两处都错：① external 不是复用率；② D 本地**不为 0** —— 它在没有可复用内容
> （无共享前缀）时才为 0，一旦有共享前缀就会命中。
> 另一条恒等式可用于自检：`P 的 queries ≈ D 的 queries`（同一条 prompt 两端各算一次）。
>
> 配套：`vllm:external_prefix_cache_queries_total`。

### 1.3 必须一起报"理论上限"

hybrid Mamba 模型的前缀复用受 **block 边界**约束（mamba state 检查点只能落在块边界），
所以命中率上限由整除关系决定。报命中率时**同时给三个数**，否则读者无法判断好坏：

```
块对齐上限 = floor(prefix_len / block_size) * block_size / (prefix_len + suffix_len)
全前缀上限 = prefix_len / (prefix_len + suffix_len)
实测命中率 = Δhits / Δqueries
```

实测样例：

| prefix_len | suffix_len | block_size | 块对齐上限 | 全前缀上限 | 实测 warm | 判定 |
| --- | --- | --- | --- | --- | --- | --- |
| 1600 | 128 | 1024 | **59.26%** | 92.59% | **59.29%** | 达上限（32×1024 精确命中） |
| 3200 | 128 | 1024 | **92.31%** | 96.15% | **91.37%** | 距上限差 32 token |

> `block_size` 不一定等于你设的值——hybrid 模型会被 ascend 的
> `patch_mamba_config.py` 自动抬高以对齐 attention/mamba page size，
> 并在日志里打印 `Setting attention block size to N tokens ...`。
> **以日志里的实际值为准**，不要用默认值算上限。

### 1.4 `--prefix-match-unit` 会显著改变现象，必须写进测试条件

实测（hybrid Mamba + PD 生产者 + MRv1 + MTP1，除该参数外完全相同）：

| prefix_len | `--prefix-match-unit` | P 本地命中率 | 每条命中 token |
| --- | --- | --- | --- |
| 3200 | **16** | **91.37%** | 3040 |
| 3200 | **512** | **61.56%** | 2048（= 2×block_size） |
| 1600 | 16 | 59.29% | 1024（= 1×block_size，已达上限） |
| 1600 | 512 | 59.29% | 1024 |

要点：

- 同一个"命中率"指标，仅因 `prefix_match_unit` 不同就相差 **30 个百分点**（3200 前缀）。
  不写清这个参数，读者无法判断 61% 是"问题没修好"还是"参数没调对"。
- 数值是确定性的（命中 token 数正好是 `32 × 整数`），不是噪声。
- **前缀只有一个完整块时看不出差别**（1600 用例两种取值都是 1024）——所以选前缀长度时
  要留出"多个完整块"，否则测不出粒度差异。
- D 侧 `external` 恒等式不受影响（它只反映"从 P 补回来的比例"），说明 pmu 作用在
  **匹配粒度**上，与 KV 能否传过来无关。
- 一个与上游 PR 自洽的读法：粗粒度下"EAGLE 丢一个已校验 prompt 块 + 调度器回退一整页"
  会实打实少一个块；细粒度（16）能贴着块边界把它补回一部分。
  要坐实需在 `{16,64,256,512,1024}` 上扫一遍。

### 1.5 数据集构造

两种都可，选一种并写清参数：

**(a) vLLM 内置（推荐，零依赖）**

```bash
--dataset-name prefix_repetition \
--prefix-repetition-prefix-len 3200 \
--prefix-repetition-suffix-len 128 \
--prefix-repetition-num-prefixes 1 \
--prefix-repetition-output-len 32 \
--num-prompts 32 --max-concurrency 8
```

语义：`num_prefixes` 个共享前缀，其余 token 每条请求独有。`num_prefixes=1` 就是"全命中同一个前缀"。

**(b) 官方 AISBench 前缀工具**（`aisbench_auto_tools_prefix`）

- README 里给了公式与 `config.py` 各项含义；
- 关键点：**PD 分离时 `POD_INFO` 填 P 节点的 IP:PORT**（命中率在 P 侧统计）；
- 生成逻辑：`完整数据集 = 前缀 + 3 个随机 token(seed 控制) + 后缀`，
  前缀/后缀都从 GSM8K 里取并按 `input_len` 截断或重复；
- `--prefix_test` 才会打印命中率；`--dataset_type prefix_cache` 才启用前缀数据集。

### 1.6 cold / warm 两轮

- **cold**：服务刚起、缓存空。这一轮内部也会产生命中（前面的请求把前缀写进缓存，
  后面的请求命中），所以 cold 的命中率**不是 0 是正常的**。
- **warm**：紧接着再跑同一份数据集（同 `--seed`，vLLM 的 `prefix_repetition` 支持固定 seed）。
  这一轮才是"稳态命中率"。
- 不要依赖 `/reset_prefix_cache`：它只是示例 proxy 的端点，vLLM 引擎返回 404。
- **cold 轮要显式关掉 AISBench 自带的预热**（`--num-warmups 0`；走
  `aisbench_auto_tools_prefix` 时是 `WARMUP=0`）：该参数默认值是 **1**，那 1 条预热
  按数据集顺序取数，在重复前缀数据集上等于**提前把共享前缀写进缓存**，cold 轮会静默
  变热，`hits_per_req` 的口径随之失效。性能轮相反——那里要显式调大预热并写清条数，
  见 `pitfalls.md` **E7**。

### 1.7 ★ 跨实验对照的四条硬口径

做"某修复让前缀复用变好还是变差"这类对照时，下面**四条**缺一条就可能得出反向结论。

#### (a) 只比 `hits_per_req`，不比 `hit_rate`

理由见 §1.1：`hit_rate` 的分母随 prompt 模板变化。**唯一可比的是
`hits_per_req = Δhits / Δreqs_ok`**（分母用本 pass 实际完成请求数，见 §1.8 与
`pitfalls.md` E7）。
它的上界是共享前缀长度，与模板无关。

#### (b) 先看口径的**动态范围**：饱和的口径没有区分力

选对照口径前先估一下"这个口径还能涨多少"。若基线已贴上限/下限，
它只能证明"功能可用"，**不能证明"有无差异"**。

反面教材（本次真实发生）：GSM8K 公共前缀那组，两边都已达到共享前缀的 **95%**（口径饱和），
于是写下"目标修复无增益"——**结论是错的**。换成有余量的 `prefix_repetition` 口径
（基线只到 31%~62%），增益立刻显出来（见 (c)）。

配套纪律：**饱和口径与有余量的口径要搭配使用，并在结论里写明哪个是判据、哪个只是佐证。**

**同一条原则也适用于「精度」口径**（2026-09-24 实测）：当两边精度都已接近上限
（GSM8K 都在 96% 附近），精度差**就是**饱和口径——配对 McNemar `p = 0.23`，什么都证明不了。
同一实验里换成还没饱和的**行为判据**"输出异常含 `<think>` 的比例"（修复前 13/300 = 4.33%、
修复后 0/300），`p = 0.00024`，差异立刻显出来。
**结论：精度接近上限时，去找一个还没饱和的判据，而不是加大样本量硬刚精度。**
#### (c) 把效应量钉死：`Δhits` ÷ **命中者条数**

只报"命中率 +50%"很难判断"修复是否符合预期"。有一个能把效应量变成**确定值**的分解：

```
命中者条数 = N-1   (cold 轮：第 1 条全 miss，其余命中)
           = N     (warm 轮：全部命中)
每条命中者的命中量 = Δhits / 命中者条数
```

若**整除、零残差**，那个商就是每条请求实际复用的 token 数。两个实验一减就是效应量。

本次实例（`prefix_repetition`，32 条，pmu=16，block=1024）：

| 用例 | 不含修复 | 含修复 | 差 |
| --- | --- | --- | --- |
| p3200 cold | 63488 = **31 × 2048**（2 页） | 95232 = **31 × 3072**（3 页） | **+1024 = +1 页** |
| p1600 cold | **0** | 31744 = **31 × 1024**（1 页） | **+1024 = +1 页** |
| p1600 warm | 32768 = **32 × 1024** | 54784 = **32 × 1712**（=107×16） | +688（被 prompt 长度 1727 封顶） |

**效应量恰好是"一个 Mamba 对齐页"**，与上游 PR 描述的机制（"backs off **one whole**
Mamba alignment page"）逐字吻合。这比"+50%"有力得多，也让"修复是否符合预期"有了确定答案。

顺带能看出粒度差异：cold 轮命中都落在 **block_size 的整数倍**（2048/3072/1024），
warm 轮才出现 **prefix_match_unit 的细粒度**（3040/1712）。与"mamba state 只在 chunk 边界
才被物化/哈希"一致，可用来交叉验证自己对机制的理解。

#### (d) 若两边跑的是**同一批题**（精度对照），用配对检验而不是比两个百分比

同一批样本上独立样本的 σ（≈`sqrt(p(1-p)/n)`）**过于保守**：题有难易，两个跑法在难题上
一起错、易题上一起对，方差大部分是共有的。用 McNemar 精确检验只看
"一边对另一边错"的不一致对，灵敏度高得多。

**⚠️ 配对键不是行号**：AISBench 的预测按**完成顺序**写盘，输入顺序会被打乱
（实测第一条记录的 `id` 是 6）。必须用记录里的 `id` 字段配对。
用行号配对会得到"gold 不一致 158/198"这种假象，甚至推出"对照只有 13%"的荒谬准确率。
**做任何配对分析，先自检配对键的有效性（gold 一致率应 ≥99%）再看结论。**
另外**两边要各比各的 gold**——拿一边的 gold 去判另一边的预测，两边又不同步，会全错。

还要**按"是否被 max_tokens 截断"拆开再配对**一次，用来区分"输出预算不足"与"能力退化"：
若未截断子集上两边打平、差异全在截断子集 → 是预算问题，不是退化。
本次实例：整体 −5pp 看着像退化，拆开后未截断的 92 题上是 **89.13% vs 90.22%（McNemar p=1.00）**，
差异 100% 来自被截断的 106 题。

### 1.8 结果落盘格式

每次跑写一个 `summary.json`（含 `config` + 每轮 `hit`/`perf`），并保留 vllm 自己的
`--save-result` 原始 JSON。`scripts/40_prefix_bench.py` 就是这个结构，
`scripts/41_show_hit_numbers.py` 负责把原始分子分母和上限一起打印出来。

---

## 2. 性能指标（TTFT / TPOT / ITL / E2EL / 吞吐）

直接用 `vllm bench serve` 的百分位输出，**必须写清测试条件**，否则数字没有意义：

| 必须写 | 本次取值 |
| --- | --- |
| 输入/输出长度 | `prefix 3200 + suffix 128` → 输入 3328 token；输出 32 |
| 并发 | `--max-concurrency 8`（且不超过 `--max-num-seqs`） |
| 请求数 | `--num-prompts 32` |
| 请求速率 | `--request-rate inf`（满载）或具体值 |
| 是否流式 | 流式才有真实 ITL |
| Graph 模式 | 本次 `--enforce-eager`（PD 调测期） |
| runner | MRv1 / MRv2 |
| MTP | 开/关 + `num_speculative_tokens` |
| 样本量 | **小样本（32 条）的均值不能当稳态吞吐**，要报就同时报样本量 |

读数的坑：

- **cold 轮的 TTFT 不可用**：包含首轮编译/图捕获开销（实测 cold TTFT mean 5867ms、p99 23s，
  而 warm 是 566ms/p99 961ms）。要报 TTFT 就报 warm。
- **报 TTFT 前先确认预热覆盖了首波**：AISBench 默认只预热 **1** 条（`--num-warmups`
  默认值），并发 > 1 时首波仍要付一次性编译/建链开销（实测首批 8 条 ≈120 s，
  剔除它们后 p99 与 p90 几乎重合）。稳态数字要么显式给
  `--num-warmups`（≥ 首波并发数）并写进报告，要么只报 warm 轮；
  用 `Δrequest_success_total == N + num_warmups` 核对预热确实生效。
- ITL 的 mean 会被长尾拉高（实测 mean 70ms 而 median 29ms），**mean/median/p99 一起报**。
- MTP 不是一定更快：实测同一负载下开启 MTP 反而使 TPOT 从 19.5ms 劣化到 43.7ms
  （并发 16 的小样本场景）。所以"开了 MTP"要实测其对错，别当成默认收益。

---

## 3. 精度

### 3.1 数据集来源

- AISBench 原生 `gsm8k_gen_4_shot_cot_str` + 真实 test 集；或
- `aisbench_auto_tools_prefix` 自带的 `GSM8K.jsonl`（1319 条 question/answer，`#### <num>` 格式）。

⚠️ 本机各处的 `aisbench/datasets/gsm8k/test.jsonl` **常常是软链**，指向
"把题目重复到 input_len" 的性能数据集。用前先 `ls -l` 确认指向，不要拿它算精度。

### 3.2 抽取口径（决定成败）

标准口径：**先切到最后一个 `</think>` 之后，再取最终答案段里的
`The answer is N` / 最后一个数字**；参考金标用 `#### <num>`。

实测同一批预测：

| 口径 | 精度 |
| --- | --- |
| AISBench 内置 `gsm8k_postprocess`（`split('Question:')[0]` + 最后一个数字） | **1.67%** ← 抽取失效 |
| 修正口径 | **86.67%** |

所以**精度异常低时先怀疑抽取，不要先怀疑模型**。

### 3.3 报告要点

- 写清样本数（本次 300）、shot 数、temperature（精度用 0）；
- 写清 `max_out_len` 与**截断比例**（本次 1024，少量样本思考占满预算被截断，
  是残余错误的一部分来源）；
- 精度是"模型输出正确"的旁证：若 MTP/APC 破坏了输出，精度不可能到 86%。

---

## 4. 一次测评的最小输出清单

做完一轮，至少能提供这些才算"可复核"：

1. 版本与镜像：vLLM / vLLM-Ascend 版本与 commit、`__device_type__`、CANN 版本、镜像 tag；
2. 启动参数：完整 `vllm serve` 命令行 + 关键环境变量（脱敏后）；
3. 就绪证据：`Application startup complete`、传输安装成功计数、`network port is down` 计数；
4. 命中率：**分子/分母 + 公式 + 块对齐上限**，P 本地与 D external 分开；
5. 性能：上述条件的 TTFT/TPOT/ITL/E2EL + 吞吐，标明样本量与 warm 轮；
6. 精度：数据集、样本数、抽取口径、截断比例；
7. 结果文件路径（`summary.json` + vllm 原始 result json）。
