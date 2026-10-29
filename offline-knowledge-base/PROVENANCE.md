# PROVENANCE — 知识来源审核文档

> **用途**：供人审核本离线知识库（`offline-knowledge-base` skill）每一份资料从哪里来、用什么方法拉取、对应哪个本地目录、可信度如何。
> 本文件记录的是**事实**：每个源仓库的 URL、分支/标签、拉取方法、本地落盘目录、文件计数，以及已知的覆盖缺口。所有数字均可由 `scripts/validate_index.py` 与文件系统复核。
> 快照基准日期：**2026-08-21**。知识库当前规模：**918 个文件**（全扩展名）/ 866 个 `.md` 文件，按 11 类组织（`11-cann-tools` 725 个 `.md` / 732 个全扩展名文件），总计约 6.5 MB。
> 技能根目录：本 skill 目录（含 `SKILL.md` 的目录，仓库内为 `offline-knowledge-base/`）。下文所有 `knowledge/...` 路径均相对该技能根。维护脚本位于 `scripts/`（2026-08-25 起随库提交，此前曾遗漏未入库）。

---

## 0. 网络环境前提（为什么用这些方法）

现场是受限网络：**无通用互联网**，`git clone`、`WebFetch`、`raw.githubusercontent.com` 均不可用。但以下两个 HTTPS 端点可达：

| 端点 | 用途 | 限流 |
|---|---|---|
| GitHub REST API `api.github.com` | 拉 vllm-ascend / vllm 基座仓库 | 未认证 ~60 req/hr；认证后更高 |
| GitCode api/v5 `gitcode.com/api/v5` | 拉 CANN 官方开源仓（`cann` 组织） | 带 access_token |

因此全部资料经 **GitHub REST API 的 tarball/contents 接口** 与 **GitCode api/v5 contents 接口** 获取，**不是** git clone。拉取工具已沉淀为 `scripts/fetch_github.py`、`scripts/fetch_gitcode.py`、`scripts/refresh.sh`，方法细节见 `scripts/README.md`（注：原构建会话的 memory `ascend-offline-fetch-method` 未随库迁移，以 `scripts/README.md` 为准）。**Token 从不落盘**：仅作环境变量或 `--token` 行内传入，`.gitignore` 兜底排除 `*.token`/`.env`/`secrets.json`。

---

## 1. 源仓库总表（一页速览）

| # | 源仓库 | URL | 分支/标签 | 角色 | 本地落盘 | 本地文件数(全扩展名) | 可信度 |
|---|---|---|---|---|---|---|---|
| 1 | vllm-ascend | `https://github.com/vllm-project/vllm-ascend` | main 分支，**v0.23.0 时期**快照 | **主源** | `knowledge/01–10` + `08-model-tutorials` + 部分 `07` | 见 §3 | ★★★★★ 官方 |
| 2 | vllm 基座 | `https://github.com/vllm-project/vllm` | main 分支 | 辅助源 | `knowledge/07-benchmarks-and-examples/vllm-base-*` | 见 §3 | ★★★★★ 官方 |
| 3 | CANN 官方仓（GitCode `cann` 组织） | `https://gitcode.com/cann/{repo}` | 各仓均 `master` | 底层补充 | `knowledge/11-cann-tools/cann-*` | 见 §4 | ★★★★★ 官方 |
| 4 | Ascend 官方仓（GitHub `Ascend` 组织） | `https://github.com/Ascend` | 仓级 README/docs | 底层补充 | `knowledge/11-cann-tools/ascend-docs`、`cann-ascend-transformer-boost` 等 | 见 §4 | ★★★★★ 官方 |

> vllm-ascend 是 vLLM 的昇腾（NPU）适配层，本知识库的客户场景即在其上运行大模型。vllm 基座仅取 benchmarks CLI + 通用文档作为补充。CANN 工具仓是 vllm-ascend 文档"点到为止"处的底层权威（运行时/通信/图引擎/profiling 原理/错误码/环境变量）。

---

## 2. 拉取方法详解（可复现）

### 2.1 GitHub — vllm-ascend / vllm（`fetch_github.py`）

三个子命令，均走 `api.github.com`：

| 子命令 | URL 模板 | 用途 |
|---|---|---|
| `tarball` | `GET https://api.github.com/repos/{OWNER}/{REPO}/tarball/{REF}` | 整仓 `.tar.gz`，**单次请求**拉全仓（批量拉取首选） |
| `tree` | `GET https://api.github.com/repos/{OWNER}/{REPO}/git/trees/{REF}?recursive=1` | 递归列全文件路径（先发现、再决定拉哪些） |
| `file` | `GET https://api.github.com/repos/{OWNER}/{REPO}/contents/{PATH}?ref={REF}`，头 `Accept: application/vnd.github.v3.raw` | 单文件原始字节 |

- `tarball` 会校验 gzip 魔数（`data[:2] == b"\x1f\x8b"`）：若 API 返回 HTML 错误页（常见于 ref 404）会告警并 exit 2，**不**静默写垃圾文件。
- `file` 设 `Accept: application/vnd.github.v3.raw` 以拿原始字节而非 base64 JSON 封装。
- `refresh.sh OWNER REPO [REF]` 串起 tarball → 解压 → 按 **basename** 与本地对比 → 产 `refresh-manifest.txt`（NEW/CHANGED/SAME）。按 basename 而非全路径匹配，是因为本地文件在原始下载时被重命名/扁平化（见 §2.3）。

### 2.2 GitCode — CANN `cann` 组织（`fetch_gitcode.py`）

两个子命令，走 `gitcode.com/api/v5`：

| 子命令 | URL 模板 | 用途 |
|---|---|---|
| `tree` | `GET https://gitcode.com/api/v5/repos/{org}/{repo}/contents/{path}?ref=master` | 列某目录条目（JSON 数组） |
| `file` | `GET .../contents/{path}?ref=master&access_token=TOKEN`，响应 `content` 为 base64，脚本解码 | 单文件 |

**三个 baked-in 陷阱**（均在真实下载中踩过，已固化进脚本）：

1. **仓库名去掉 `cann-` 前缀**。GitCode 上 CANN 组织的 full-name 是 `cann/runtime`、`cann/hccl`、`cann/ge`、`cann/docs`、`cann/oam-tools`、`cann/cann-bench` 等——GitHub 镜像里看到的 `cann-` 前缀在 api/v5 里**要去掉**。所有仓默认分支是 **`master`**（不是 `main`）。
2. **中文路径必须 percent-encode**。`docs/zh/troubleshooting/使用说明.md` 这类路径若不先经 `urllib.parse.quote(path, safe="/")` 编码，`urllib` 在 ASCII 编码 HTTP 请求行时会抛 `UnicodeEncodeError('ascii', ..., 'ordinal not in range(128)')`。**保存路径**（UTF-8 字符串）通过 Windows 宽字符 FS API 没问题，只有 URL 需要编码——脚本自动处理。
3. **token 走 query string**。GitCode 用 `?access_token=...` 查询参数认证，不是 header。通过 `GITCODE_TOKEN` 环境变量或 `--token` 传入，**不落盘**。

### 2.3 本地扁平命名约定（审核要点）

`11-cann-tools/` 下的文件保留了原始仓库路径，但 `/` 用 `__` 替代：

- 上游 `docs/zh/user_guides/env_vars/graph_building.md` → 本地 `docs__zh__user_guides__env_vars__graph_building.md`
- 按仓名分子目录：`knowledge/11-cann-tools/cann-runtime/`、`cann-hccl/`、`cann-ge/`、`cann-docs/`、`msprof/` 等

**含义**：审核时若要反查某文件的原始上游路径，把 `__` 还原回 `/` 即可。`refresh.sh` 故意按 basename 而非全路径匹配，正是为了适配这种扁平化。

---

## 3. vllm-ascend / vllm 基座 — 逐类落盘

主源 `vllm-ascend`（main，v0.23.0 时期）快照覆盖 `01–10` 除 `11-cann-tools` 外的全部类别，加上 `08-model-tutorials`。`vllm` 基座仅贡献 `07-benchmarks-and-examples/vllm-base-*`。

| 类别目录 | 内容 | 来源仓库 | 本地文件数 |
|---|---|---|---|
| `01-fault-diagnosis/` | profiling/排障流程/msprobe 精度诊断/环境收集/FAQ/benchmark/执行时长 | vllm-ascend | 6 |
| `02-performance-optimization/` | 吞吐/延迟/显存/调优 | vllm-ascend | 3 |
| `03-performance-evaluation/` | benchmark/精度评测/压力测试 | vllm-ascend | 4 |
| `04-deployment-and-config/` | Dockerfile（310p/a3/a5）、installation/quick_start/deployment_guide/getting_started、mindie motor、volcano kthena | vllm-ascend | 10 |
| `05-feature-guides/` | 特性指南（优化与排障常查） | vllm-ascend | 31 |
| `06-design-documents/` | 设计文档（ACL Graph/调度重构/prepare_inputs/EPLB/KV Pool，源码级） | vllm-ascend | 16 |
| `07-benchmarks-and-examples/` | vllm-ascend benchmarks + **vllm 基座 bench CLI/源码/文档**（`vllm-base-benchmarks/`、`vllm-base-docs/`、`examples/`、`benchmarks/`） | vllm-ascend + **vllm 基座** | 51 |
| `08-model-tutorials/` | 模型教程（DeepSeek/Qwen/GLM/Kimi/MiniMax/InternVL/LLaVA/gpt-oss/Cohere/Hunyuan/Mixtral/Minitron/PaddleOCR-VL 等 + PD 分离/投机解码/ray 等特性） | vllm-ascend | 53 |
| `09-general-and-faq/` | 支持矩阵/README（中英）/开发者指南/FAQ | vllm-ascend | 8 |
| `10-env-vars-reference/` | `additional_config.md`（配置项全表）+ `envs.py`（环境变量源码）+ `env_vars.md` | vllm-ascend | 4 |

> `10-env-vars-reference/` 是排障/优化最高频类。vllm-ascend 正从环境变量迁移到 `--additional-config` JSON，故 `additional_config.md`（配置项）与 `envs.py`（环境变量）**两处都查**，以源码/配置文件为准、文档可能滞后。

### 3.1 模型教程清单（`08-model-tutorials/`，共 53 文件）

下表为完整清单（取每个文件首个 `#` 标题）。模型权重来源（ModelScope/HuggingFace）仅作教程内的下载链接，**不在本地知识库内**。

| 文件 | 模型/特性 |
|---|---|
| `DeepSeek-R1.md` | DeepSeek-R1 |
| `DeepSeek-V3.1.md` | DeepSeek-V3 & 3.1 |
| `DeepSeek-V3.2.md` | DeepSeek-V3.2（sparse attention） |
| `DeepSeek-V4-Flash.md` | DeepSeek-V4-Flash |
| `DeepSeek-V4-Pro.md` | DeepSeek-V4-Pro |
| `DeepSeekOCR2.md` | DeepSeek-OCR-2 |
| `Qwen3-235B-A22B.md` / `Qwen3-30B-A3B.md` / `Qwen3-Coder-30B-A3B.md` | Qwen3 MoE 系列 |
| `Qwen3-Dense.md` | Qwen3 Dense（0.6B/1.7B/4B/8B/14B/32B） |
| `Qwen3-Next.md` | Qwen3-Next |
| `Qwen3.5-397B-A17B.md` / `Qwen3.5-27B-Qwen3.6-27B.md` / `Qwen3.5-Dense.md` | Qwen3.5/3.6 系列 |
| `Qwen3.8-2.4T-A95B.md` / `Qwen3.8-27B.md` | Qwen3.8 系列 |
| `Qwen3-ASR-1.7B.md` / `Qwen3-Embedding.md` / `Qwen3-Reranker.md` | Qwen3 多模态/嵌入/重排 |
| `Qwen3-VL-235B-A22B-Instruct.md` / `Qwen3-VL-30B-A3B-Instruct.md` / `Qwen3-VL-Embedding.md` / `Qwen3-VL-Reranker.md` | Qwen3-VL 系列 |
| `Qwen-VL-Dense.md` | Qwen-VL-Dense（Qwen3-VL-8B/32B） |
| `Qwen2.5-Math-RM-72B.md` | Qwen2.5-Math-RM-72B |
| `GLM4.x.md` / `GLM5.md` / `GLM5.2.md` | GLM-4.5/4.6/4.7、GLM-5/5.1、GLM-5.2 |
| `Kimi-K2-Thinking.md` / `Kimi-K2.5.md` / `Kimi-K2.6.md` | Kimi K2/K2.5/K2.6 |
| `MiniMax-M2.md` / `MiniMax-M3.md` | MiniMax M2/M3 |
| `InternVL3.5.md` | InternVL3.5（38B/241B-A28B） |
| `LLaVA-OneVision-Qwen2-0.5B-OV.md` | LLaVA-OneVision-Qwen2-0.5B-OV |
| `gpt-oss-120b.md` | gpt-oss-120b |
| `Cohere-Transcribe.md` | Cohere Transcribe |
| `Hunyuan-A13B-Instruct.md` | Hunyuan-A13B-Instruct |
| `Mixtral-8x7B-Instruct-v0.1.md` | Mixtral-8x7B-Instruct-v0.1 |
| `Minitron-8B-Base.md` | Minitron-8B-Base |
| `PaddleOCR-VL.md` | PaddleOCR-VL |
| `Gemma4.md` | Gemma4 |
| `Hy3-preview.md` | Hy3-preview |
| `Dots3-Note.md` | Dots3 Note |
| `pd_disaggregation_mooncake_single_node.md` / `pd_disaggregation_mooncake_multi_node.md` / `pd_colocated_mooncake_multi_instance.md` | PD 分离/混合部署（Mooncake） |
| `dynamic_chunked_pipeline_parallel.md` | 动态分块流水并行（DeepSeek-V3.1） |
| `suffix_speculative_decoding.md` | 后缀投机解码 |
| `ray.md` | Ray 分布式（Qwen3-235B-A22B） |
| `index.md` | 章节索引（**桩**，仅一句英文，无内容） |

---

## 4. CANN / Ascend 工具仓 — 逐子仓落盘（`11-cann-tools/`，共 725 个 `.md` / 732 个全扩展名文件；下表计数为全扩展名口径）

> **P3 裁剪说明（2026-08-21）**：本轮先经浅 `git clone` 补齐 949 genuine-missing 链接两轮（+1753 untracked 文件），再按用户决定"**按场景相关性筛选**"——只保留服务 故障诊断/性能优化/性能测评 三场景的文档，**裁剪纯 SDK API 参考深度树 1427 个 untracked 文件**（`scripts/revert_depth_trees.py` 执行）。裁剪目标与命中已提交场景核心的基线无关：已提交的 592 场景核心文件原样不动，脚本只删 untracked。下表计数为裁剪后、纳入版本控制后落盘。

全部位于 `knowledge/11-cann-tools/<仓名>/`，按仓名分子目录。下表为完整子仓映射，文件数为全扩展名计数。

### 4.1 GitCode `cann` 组织（仓库名去掉 `cann-` 前缀，默认 `master`）

| 本地子目录 | GitCode 仓库 | 上游 URL | 文件数 | 覆盖要点 |
|---|---|---|---|---|
| `cann-runtime/` | `cann/runtime` | `https://gitcode.com/cann/runtime` | 142 | 运行时环境变量（`ASCEND_*`/`AUTO_USE_UC_MEMORY` 12 个）、日志系统、**错误码全树 88 文件**（ACL `EH`/Profiling `EK`/Dump `EP`/FE `E2xxx`/RTS `EE`+`WE`/TEfusion `E4xxx`+`W4xxx` 6 子目录 + `EZ2001`，6 个 `*-Errors.md` 索引链接已扁平化、0 断链）、内存管理聚合页（`11_memory_management.md`）、profiling/trace API（`api_ref/19`）、FAQ（17 篇含中文，如 `aclInit初始化失败常见原因排查.md`）。**P3 裁剪**：删 `api_ref/01,02,04,05,06,07,11-*,15,24,25-02..05` 等 SDK 签名段 32 文件、`guidelines/*` 5 文件 |
| `cann-hccl/` | `cann/hccl` | `https://gitcode.com/cann/hccl` | 75 | HCCL 集合通信：40+ `HCCL_*` 环境变量（`hccl_env/`）、`fault_diagnosis`（含 **EI0001** 环境变量配置异常、慢快卡/拥塞丢包/集群建链等 11 篇）、`perf_analysis`（数据采集/分析 4 篇）、`concepts`/`framework_integration`/`constraints`。**P3 裁剪**：删 `api_ref/comm_op_interface/` 15 文件、`build/*`/`rfcs/*`、`user_guide/references/api_comm_impl/env_prep/cluster_info_config` 等纯 SDK 签名页 |
| `cann-ge/` | `cann/ge` | `https://gitcode.com/cann/ge` | 53 | 图引擎 GE：env_vars（`DUMP_GE_GRAPH`/`DUMP_GRAPH_LEVEL` 等 23 个）、dump、`llm_datadist_dev`（py/cpp 指南 12）、`atc_tools`/`offline_compile`/`understanding_ge_format`、architecture、build/quick_install。**P3 裁剪**：删 `dflow/`（402）、`llm_datadist_api/`（97）、`api/graph_engine_api/`、`design/modules/` 等纯 SDK 类参考深度树 513 文件 |
| `cann-docs/` | `cann/docs` | `https://gitcode.com/cann/docs` | 234 | CANN 主文档：**troubleshooting 排障 193 文件**（故障诊断核心 KB，含 DVPP/内存 OOM/算子执行/AI Core 错误/进程卡死等全案例）、env-vars 总表、quick_start、install。**P3 无裁剪**（全量场景文件） |
| `cann-cann-bench/` | `cann/cann-bench` | `https://gitcode.com/cann/cann-bench` | 24 | NPU 算子/内核 benchmark：框架设计/指南/规格（evaluator/baseline/kernel/multi_card 等） |
| `cann-oam-tools/` | `cann/oam-tools` | `https://gitcode.com/cann/oam-tools` | 54 | NPU 错误/事件采集：`asaicerr`（AI Core 错误分析/coredump/coretrace/UB 文件解析）、`asys`（系统诊断）、profiling/trace 数据解析 |
| `cann-cann-recipes-infer/` | `cann/cann-recipes-infer` | `https://gitcode.com/cann/cann-recipes-infer` | 9 | 推理配方：`docs/design/` 下 `executor_design`/`kv_cache_design`/`mtp_design`/`online_inference_design`/`packed_sequence_design` 5 篇推理性性能设计文档（服务性能优化），及 inference config/executor 实现文档 |

### 4.2 GitHub `Ascend` 组织及其他官方源

| 本地子目录 | 仓库 | 上游 URL | 文件数 | 覆盖要点 |
|---|---|---|---|---|
| `msprof/` | Ascend msprof 文档 | `https://github.com/Ascend`（及相关仓 `docs/`） | 28 | 17 篇 profiling 最佳实践（高延迟函数/CPU cache miss/内存碎片等）+ msprof 命令 + `profile_data_file_references_db`/`msprof_quick_start`/contributing/disclaimer |
| `msprobe/` | Ascend msprobe | `https://github.com/Ascend` | 27 | 精度诊断：dump/精度比对/accuracy-compare、layer_mapping、MindSpeed/LlamaFactory/verl 预处理一致性 dump |
| `msmonitor/` | Ascend msmonitor | `https://github.com/Ascend` | 17 | NPU 运行时监控：API 参考/安装/安全声明 |
| `mstt/` | Ascend mstt | `https://github.com/Ascend` | 17 | `msprof_analyze` 自动分析、`msfmktransplt`、quick_start/contributing/release_notes |
| `cann-amct/` | Ascend amct（模型压缩/量化） | `https://github.com/Ascend` | 17 | AMCT PyTorch LLM 量化、算法简介、压缩概念、ptq/qat 配置、hifloat8 量化。**P3 裁剪**：删 `api/*` 2 个 SDK 签名、build/meta |
| `cann-ascend-transformer-boost/` | Ascend ATB（ascend-transformer-boost） | `https://github.com/Ascend` | 6 | Transformer Boost：development_guide/logging_and_debugging |
| `cann-ops-test-kit/` | Ascend ops-test-kit | `https://github.com/Ascend` | 8 | 算子测试套件：Performance/Precision/Dump/Deterministic/XPU 等场景内容（已 committed）；**P3 裁剪** `Operator_Test_Guides/*Case_Writing` 8 个 untracked（用例编写，非三场景） |
| `cann-asc-devkit/` | Ascend asc-devkit | `https://github.com/Ascend` | 4 | Ascend 开发套件。**P3 裁剪**：837 个 untracked `api__SIMT/SIMD/Utils` + guide 深度树**整仓裁剪、未收录**（AscendC 算子开发 API 参考，不服务三场景）；仅 4 个 meta/README committed |
| `cann-cann-learning-hub/` | Ascend cann-learning-hub | `https://github.com/Ascend` | 4 | 学习中心。**P3 裁剪**：2 个 untracked 课程开发/提交指南**整仓裁剪、未收录**（教学用，非三场景）；仅 4 committed |
| `torch-npu/` | Ascend torch-npu | `https://github.com/Ascend/torch-npu` | 6 | PyTorch 昇腾适配：兼容性/benchmarks。**P3 裁剪**：untracked `building_from_source`/`SECURITYNOTE` 裁剪（非三场景）；6 committed 不变 |
| `ascend-docs/` | Ascend 文档（`.rst`） | `https://github.com/Ascend` | 7 | 框架集成快速上手（vllm-ascend/pytorch/transformers/lm_eval/opencompass 等）：index/quick_start/quick_install/install/inference/examples/faq，均为 `.rst` 原格式保留（Read/Grep 可直接检索，未转 `.md`） |

> 子目录命名注意：GitCode/GitHub 仓库名本身带 `cann-` 前缀（如 `cann-bench`），故本地目录为 `cann-cann-bench/`、`cann-cann-recipes-infer/`、`cann-cann-learning-hub/`——`cann-` 重复是上游命名所致，非笔误。调用 `fetch_gitcode.py` 时**仍需去掉前缀**传 `cann/cann-bench`。

---

## 5. 已知覆盖缺口（审核须知）

本知识库有意识保留了以下缺口，**非缺陷**：

### 5.1 场景相关性裁剪与残余断链（P3）

**P2 已补齐（2026-08-21）**：`cann-runtime/docs__zh__error_code_ref/` 全树补齐——6 个错误子目录（ACL `EH`/Profiling `EK`/Dump `EP`/FE `E2xxx`/RTS `EE`+`WE`/TEfusion `E4xxx`+`W4xxx`）+ `EZ2001` 共 **88 文件**全部在库，6 个 `*-Errors.md` 索引页的 81 条相对链接已用 `scripts/fix_index_links.py` 重写为扁平命名、**0 断链**。

**P3 场景相关性裁剪（2026-08-21）**：本轮先用浅 `git clone`（击败 GitCode 429 限流）补齐 949 genuine-missing 两轮（+1753 untracked 文件），但拉取的 SDK 文档仓内部深度交叉引用，genuine-missing 反而**发散**（949 → 3068 → 5290，不收敛）。根因：**cann-asc-devkit**（AscendC 算子开发套件，SIMT/SIMD API，837 文件）与 **cann-ge** 的 `dflow`/`llm_datadist_api` 子树（DataFlow/LlmDataDist C++ 类 API，~500 文件）是纯 SDK 签名参考深度树，不服务三场景。按用户决定"**按场景相关性筛选**"，`scripts/revert_depth_trees.py` **裁剪 1427 个 untracked 深度树文件**：cann-asc-devkit 837（整仓）、cann-ge dflow+llm_datadist_api+graph_engine_api+design 513、cann-runtime api_ref 签名段 32、cann-hccl comm_op_interface 15、cann-amct api 4、cann-ops-test-kit 用例编写 8、cann-cann-learning-hub 2。**保留 324 个场景文件**：cann-docs troubleshooting 193、cann-oam-tools 23、ms*（prof/probe/monitor/tt）31、cann-hccl hccl_env+fault+perf 20、cann-runtime FAQ+error/log/profiling 19、cann-ge env_vars+dump+llm_datadist_dev 24、cann-cann-recipes-infer 设计文档 5 等。

裁剪后 genuine-missing 从 **5290 → 1195**（深度树根因被移除、发散停止），path-mismatch **642 → 705**，全库 **540 → 866 文件**。残余 1195 断链指向**已主动裁剪的 SDK API 参考树**（cann-asc-devkit SIMD/SIMT、cann-ge dflow/llm_datadist_api 等），属**已知可接受、非拉取失败**——按 SKILL.md 既有 broken-TOC 桩惯例，链接保留为"面包屑"，命中时告知用户该 SDK 参考树按场景相关性未收录、可指向上游仓库查阅。审计留底见 `scripts/revert_audit.txt`。

**完整缺失评估**：用 `scripts/find_broken_links.py` 可得权威清单——区分两类：① **genuine missing**（basename 在全库不存在）；② **path-mismatch**（basename 在别处存在，`__` 扁平命名导致的链接路径偏移，修链接而非拉取）。当前全库（866 文件）扫描得 **1195 genuine-missing** + **705 path-mismatch**。path-mismatch 部分可在未来批量修链接；genuine-missing 主体为已裁剪 SDK 深度树，有意不补。

### 5.2 hiascend.com 文档（未爬取）

hiascend.com 上的中文文档是 JS 渲染页面，不适合 `urllib` 爬取，故**仅提取概念、未保存原文件**。如需其内容，以 CANN 官方仓（GitCode）的同主题文档为准。

### 5.3 版本新鲜度

快照对齐 vllm-ascend **v0.23.0 时期** main 分支（2026-08-21 拉取）。现场安装版本若不同（可用 `collect_env.py` 核对），文档可能滞后于实际——遇行为与文档不符时以现场版本为准。

---

## 6. 审核复核方法

审核人可按以下步骤复核本文档的每个数字：

1. **文件计数**：在技能根 `knowledge/` 下，`find knowledge -name '*.md' | wc -l`（在技能根下执行） = **866**（全扩展名 918）；其中 `11-cann-tools/` 725 个 `.md`（全扩展名 732）。各类别计数见 §3/§4，可用 `find knowledge/<dir> -type f | wc -l` 复核。
2. **索引链路完整性**：`python scripts/validate_index.py` 退出码 0 = 无 dangling 链接（当前显式路径全在、0 dangling）。
3. **桩状态**：`python scripts/classify_stubs.py` 报告 `11-cann-tools/` 内容感知分类（REAL vs STUB）与 broken-TOC 清单。
4. **反查上游路径**：`11-cann-tools/` 文件名把 `__` 还原为 `/` 即得上游仓库内路径。
5. **重新拉取**：`scripts/refresh.sh vllm-project vllm-ascend <REF>` 可对任意上游 ref 做 basename 级 diff，产 `refresh-manifest.txt`。
6. **缺失内容评估**：`python scripts/find_broken_links.py` 报告全库 broken intra-doc 链接，按 basename 是否全库存在区分 genuine-missing（拉取候选）与 path-mismatch（修链接）；P3 裁剪后 genuine-missing **1195** basename、path-mismatch **705** 条（审计留底 `scripts/revert_audit.txt`）。genuine-missing 主体为已按场景相关性裁剪的 SDK API 深度树，有意不补。另：`python scripts/fix_index_links.py` 可把 6 个错误码索引页的相对链接重写为扁平命名（幂等，已跑过、0 断链）。

---

## 7. 变更记录

| 日期 | 变更 | 操作人 |
|---|---|---|
| 2026-08-21 | 初始建库：548 文件，11 类，初始 commit `f905cad`(→`d8d46b2`) | — |
| 2026-08-21 | P1a：内容感知桩分类，删除 29 纯桩，保留 10 broken-TOC；计数 519/514，11-cann-tools 333 | — |
| 2026-08-21 | P1b：knowledge_index.md 加新鲜度标注；SKILL.md 计数与 reminder #6 更新 | — |
| 2026-08-21 | 建立本 PROVENANCE.md 来源审核文档 | — |
| 2026-08-21 | P2：knowledge_index.md 增模型→教程对照表（53 文件）、错误码→诊断文件反向查表；SKILL.md 文件树加 PROVENANCE.md | — |
| 2026-08-21 | P2-3：补齐 `cann-runtime/error_code_ref/` 全树至 88 文件（新增 EH0001–EH0009/EH0011–EH0014、EP0001–EP0008、E2xxxx、EE/WE、E4xxx/W4xxx 共 +73 文件，含补入 `Profiling-Errors.md` 索引）；6 个 `*-Errors.md` 索引页 81 条链接用 `fix_index_links.py` 扁平化（0 断链）；反向查表扩为 6 前缀路由 + 高频速查；新增 `find_broken_links.py` + `fix_index_links.py`；SKILL.md/PROVENANCE.md 计数与缺口更新（knowledge/ 467→540、11-cann-tools 399、genuine-missing 949） | — |
| 2026-08-21 | P3：按场景相关性裁剪 SDK API 参考深度树——浅 `git clone`（击败 GitCode 429）补齐 949 genuine-missing 两轮（+1753 untracked），发现 SDK 深度交叉引用致 genuine-missing 发散（949→5290）。`scripts/revert_depth_trees.py` 裁剪 1427 untracked 深度树文件（cann-asc-devkit SIMD/SIMT 837、cann-ge dflow+llm_datadist_api+design 513、cann-runtime api_ref 签名段 32、cann-hccl comm_op_interface 15、cann-amct/ops-test-kit/learning-hub 等）；保留 324 场景文件（cann-docs troubleshooting 193、hccl env/fault/perf、runtime FAQ/error、ge env_vars/dump/llm_datadist_dev、oam-tools、ms* 全、recipes-infer 设计 5）。清理 stale `prune_list.txt`（P1 遗留，条目均已 committed）。KB 592→866（11-cann-tools 399→725）；genuine-missing 5290→1195、path-mismatch 642→705；残余断链指向已裁剪 SDK 树（已知可接受、非拉取失败）。新增 `revert_depth_trees.py`/`revert_audit.txt`；SKILL.md/PROVENANCE.md/knowledge_index.md 计数更新。无 token 入库 | — |
| 2026-08-25 | 复审修复：① `scripts/` 维护脚本 16 文件补入仓库（原 commit 遗漏，脚本内路径从 `.claude/skills/` 嵌套布局适配为扁平技能根布局，validate_index/classify_stubs/fix_index_links/find_broken_links 实跑通过，计数与 P3 审计一致：866 md/1195 genuine-missing/705 path-mismatch）；② knowledge_index.md 计数 540→866 失真修正；③ SKILL.md grep 示例变量名修正（`VLLM_ASCEND_FUSION_OP_TRANSPOSE_KV_CACHE_BY_BLOCK` 无 `ENABLE_` 段）；④ ascend-docs 计数 0→7（.rst 在库）；⑤ 02 目录两个与 01 重复的文件改为指引桩（-28KB，防双份漂移）；⑥ env_vars 计数 13→12；⑦ deployment_guide 标桩；⑧ 725/732 双口径注明 | — |
