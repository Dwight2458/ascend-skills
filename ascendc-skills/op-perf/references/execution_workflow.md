# Perf Execution Workflow

Use this reference in op-perf Steps 1, 3, 5, and 7. It contains operational details for baseline snapshots, batch optimization, bisect rollback, profiling-driven iteration, record updates, and cleanup.

## 目录

- [Baseline Lifecycle](#baseline-lifecycle)
- [Step 3 Batch Apply And Bisect](#step-3-batch-apply-and-bisect)
- [Step 5 Profiling Loop](#step-5-profiling-loop)
- [Step 7 Records And Cleanup](#step-7-records-and-cleanup)

## Baseline Lifecycle

After precheck passes, create or restore the Phase 4 baseline snapshot:

```bash
if [ -d "$OP_DIR/<OpName>/op_host.baseline" ]; then
    rm -rf "$OP_DIR/<OpName>/op_host" "$OP_DIR/<OpName>/op_kernel"
    cp -r "$OP_DIR/<OpName>/op_host.baseline"   "$OP_DIR/<OpName>/op_host"
    cp -r "$OP_DIR/<OpName>/op_kernel.baseline" "$OP_DIR/<OpName>/op_kernel"
else
    cp -r "$OP_DIR/<OpName>/op_host"   "$OP_DIR/<OpName>/op_host.baseline"
    cp -r "$OP_DIR/<OpName>/op_kernel" "$OP_DIR/<OpName>/op_kernel.baseline"
fi
```

Rules:

- The baseline must always correspond to the Phase 4 source that passed precision tests.
- Keep it during Phase 5 for Step 3 bisect rollback.
- Preserve it if Phase 5 is interrupted, failed, or needs resume.
- Delete it only after Step 6 report, Step 7 record update, and final validation are complete.
- `op-compile-debug` also clears stale Phase 5 baselines after a fresh Phase 4 pass.

## Step 3 Batch Apply And Bisect

Step 2 static-review hits are mostly equivalent rewrites, so apply them in one batch and validate once. If precision regresses, bisect the batch to locate culprit optimizations.

### Full vs degraded mode

- Full mode: modify source, then run batch validation.
- Degraded mode (`environment.json.npu.available == false`): do not modify source; write the would-be changes as recommendations in `optimization_report.md`, skip Step 3.3 / 3.4 / Step 4 / Step 5, then go to report and cleanup.

### Annotation format

Every applied optimization must add a stable marker:

```cpp
// [opt-3] TPipe 移到核函数入口
```

Deletion-style changes must leave the marker near the changed context:

```cpp
// [opt-5] 此处移除 GetUserWorkspace 调用（原行: GetUserWorkspace(1, 1, &workspaceSize);）
```

`opt-N` numbers must match `optimization_report.md` entries.

### Batch list

Record applied changes:

| opt-N | 检查项 | 修改位置 |
|------|-------|---------|
| opt-1 | TPipe 移到核函数入口 | op_kernel/Add.cpp:45 |

### Bisect pseudocode

```python
def resolve(applied):
    while rebuild_and_test() != PASS:
        culprit = bisect(applied)
        revert_opt(culprit)
        applied.remove(culprit)
    return applied

def bisect(hits):
    if len(hits) == 1:
        return hits[0]
    mid = len(hits) // 2
    half_a, half_b = hits[:mid], hits[mid:]
    revert_set(half_b)
    passed = rebuild_and_test()
    re_apply(half_b)
    return bisect(half_b) if passed else bisect(half_a)
```

Implementation notes:

- `revert_opt(opt-N)`: `grep -n "\[opt-N\]"` and restore matching context from `*.baseline`.
- `revert_set(S)` / `re_apply(S)`: batch version of `revert_opt`.
- `rebuild_and_test()` must delegate to `op-compile-debug`; do not create a second test path inside op-perf.
- Record every bisect decision in `optimization_report.md`; keep `dev_report.md` to summary only.
- Complexity is about `K * (log2(N) + 1)` builds for K culprits. K=0 needs one build.

## Step 5 Profiling Loop

Run this only in full mode.

### Environment precheck

Before profiling, check for NPU contention:

```bash
npu-smi info proc -i <id> -c <chip>
npu-smi info -t memory -i <id> -c <chip>
```

- Other PID exists: mark profiling environment as noisy in `optimization_report.md`; auto mode can continue.
- More than 2 other PIDs or available memory < 1GB: skip profiling section and mark `profiling-skipped`.

Terminology:

- `degraded-static-only`: decided at Step 1 from `environment.json.npu.available == false`; skips Step 3-5.
- `profiling-skipped`: NPU available but Step 5 profiling is temporarily blocked; Step 2/3 retained changes still go through Step 4 validation.

### Baseline profiling

Use `msprof_guide.md` sections 5.1-5.2. Compare against Phase 4 `perf_report.json`, reading only `task_duration_us`.

Parse current profiling:

```bash
OP_PERF_SKILL_DIR="<op-perf-skill-dir>"
python3 "$OP_PERF_SKILL_DIR/scripts/parse_msprof_csv.py" \
  $OP_DIR/<OpName>_AclNNInvocation/output/profiling/OPPROF_before_<N>/
```

Use `msprof_guide.md` 5.3-5.5 for bottleneck classification. CUR/BUR can be reported only when the current SoC has documented peak FLOPs/bandwidth or a trusted environment baseline; otherwise report raw msprof metrics. Thresholds are optimization hints, not hard gates. If an evidence-backed baseline CUR > 60%, set `optimization_ceiling: near_peak` when no meaningful improvement is expected.

### Apply profiling suggestions

For each profiling-driven optimization:

1. Choose pattern from `optimization_patterns.md`.
2. Create file-level `*.step5_prev` backups for touched files.
3. Apply one optimization only.
4. Run Step 4 validation via `op-compile-debug`.
5. PASS: remove `*.step5_prev`; FAIL: restore backup and mark reverted.

Backup / restore example:

```bash
cp op_kernel/Add.cpp op_kernel/Add.cpp.step5_prev
cp op_host/Add_tiling.cpp op_host/Add_tiling.cpp.step5_prev

for f in *.step5_prev; do mv "$f" "${f%.step5_prev}"; done
```

### After profiling and compare

After an accepted optimization, reprofile and compare:

```bash
OP_PERF_SKILL_DIR="<op-perf-skill-dir>"
python3 "$OP_PERF_SKILL_DIR/scripts/compare_profiling.py" \
  $OP_DIR/<OpName>_AclNNInvocation/output/profiling/OPPROF_before_<N>/ \
  $OP_DIR/<OpName>_AclNNInvocation/output/profiling/OPPROF_after_<N>/
```

- Improvement: keep this round.
- Regression or flat result: revert this round.
- Stop after 3 rounds, no improvement, or all candidates tried.

`compare_profiling.py` 的保留 / 回退主判据是 `Task Duration (us)`。Vector、MTE、L0、Scalar、iCache 等利用率只作为瓶颈解释和下一轮候选方向；不要因为某个利用率升高就单独判定本轮改善。

At the end, call `op-compile-debug` again for final validation. Final delivery keeps only final `perf_report.json`, final `test_report.md` performance section, and `output/profiling/final/`; remove intermediate `OPPROF_before_<N>` / `OPPROF_after_<N>` directories.

## Step 7 Records And Cleanup

### Append `dev_report.md`

Append a concise Phase 5 summary:

```markdown
## Phase 5: 性能优化历史

**模式**: full / degraded-static-only
**静态审查（Step 3）**: 应用 N 条（bisect 回退 M 条）
**Profiling 驱动（Step 5）**: K 轮（保留 L 条 / 回退 R 条）
**指标变化**: Task Duration delta=-X.X us / Vector/MTE/Scalar 原始指标变化；CUR/BUR 仅在有规格证据时记录

> 详细清单、二分回退记录、每轮 profiling 对比见 `$OP_DIR/optimization_report.md`。
```

### Update `development_record.md`

Fill the iterative optimization fields:

| 字段 | 来源 |
|------|------|
| 调优开始 | `$OP_DIR/.phase5_start_time` |
| 调优结束 | `date '+%Y-%m-%d %H:%M:%S'` |
| 调优时间 | 结束时间 - 开始时间 |
| 调优后性能 | latest `perf_report.json` typical-shape `task_duration_us` |
| 功能 | precision PASS -> PASS |
| 精度 | latest `comparison_report.json` MARE/MERE |
| 保留优化数 | count kept items in `optimization_report.md` |
| 回退优化数 | count reverted items in `optimization_report.md` |
| 调优加速比(G/M) | initial generation performance / optimized performance |
| 加速比(M/P) | official performance / optimized performance, only after Phase 6 |

Timing example:

```bash
START=$(cat "$OP_DIR/.phase5_start_time")
END=$(date '+%Y-%m-%d %H:%M:%S')
python3 -c "from datetime import datetime; s=datetime.strptime('$START','%Y-%m-%d %H:%M:%S'); e=datetime.strptime('$END','%Y-%m-%d %H:%M:%S'); print(round((e-s).total_seconds()/60,1))"
```

Speedup example:

```bash
GEN_PERF="<首次生成性能（从development_record.md已有字段读取）>"
OPT_PERF="<调优后性能>"
python3 -c "print(round($GEN_PERF / $OPT_PERF, 2))"
```

Phase 5 only fills iterative optimization fields. Official baseline fields are completed by `../../op-dev/shared/finalization.md` in Phase 6.

### Cleanup

After Step 6 report, dev_report append, and development_record update are complete:

```bash
rm -rf "$OP_DIR/<OpName>/op_host.baseline" \
       "$OP_DIR/<OpName>/op_kernel.baseline"
test ! -d "$OP_DIR/<OpName>/op_host.baseline"
test ! -d "$OP_DIR/<OpName>/op_kernel.baseline"
```

If Phase 5 is interrupted, failed, or still needs bisect resume, do not clean baseline.
