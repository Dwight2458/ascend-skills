#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐卡打印 HBM 空闲/总量 —— 用来判断"显存是否已经回收、现在能不能重启服务"。

为什么需要它：Ascend 驱动**异步**回收已退出进程的显存。杀完进程立刻重启，
新进程会看到不够多的空闲显存并直接失败：

    ValueError: Free memory on device (26.55/123.25 GiB) on startup is less than
    desired GPU memory utilization (0.9, 110.93 GiB)

**这是竞态，不是配置错误。** 正确处置是等回收完再起，而不是调低
`--gpu-memory-utilization`（那会把环境竞态变成被测口径变化，后面所有性能数字都不再可比）。
详见 references/pitfalls.md I2。

用法（容器内）：
    python scripts/12_free_mem.py                 # 所有可见卡
    python scripts/12_free_mem.py --need 0.92     # 目标卡 free >= 92% total 时返回 0

退出码：0 = 指定条件满足（可以起服务）；1 = 还不满足（继续等）。
配合 shell 轮询：

    until python scripts/12_free_mem.py --dev 4,5 --need 0.95; do sleep 15; done
"""
import argparse
import os
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default=os.environ.get("DEV", ""),
                    help="逗号分隔的逻辑设备号；空=全部可见卡")
    ap.add_argument("--need", type=float, default=0.0,
                    help="要求的 free/total 下限；0 表示只打印不判定")
    args = ap.parse_args()

    import torch
    import torch_npu  # noqa: F401

    # ★ 在设置 ASCEND_RT_VISIBLE_DEVICES **之后**，设备号会被重新编号为 0..n-1，
    #   所以 --dev 里的物理号只能用来打标签，不能再拿它当逻辑下标用。
    phys = [x.strip() for x in args.dev.split(",") if x.strip() != ""] if args.dev else []
    if args.dev:
        os.environ["ASCEND_RT_VISIBLE_DEVICES"] = args.dev

    n = torch.npu.device_count()
    if n == 0:
        print("no NPU visible")
        return 1
    if phys and len(phys) != n:
        print(f"warning: --dev has {len(phys)} entries but {n} devices are visible")

    ok = True
    parts = []
    for d in range(n):
        label = f"dev{phys[d]}(logical {d})" if d < len(phys) else f"dev{d}"
        try:
            free, total = torch.npu.mem_get_info(d)
        except Exception as e:  # noqa: BLE001
            print(f"{label}  !! {type(e).__name__}: {e}")
            ok = False
            continue
        ratio = free / total if total else 0.0
        parts.append(f"{label}:{free / 2**30:.0f}/{total / 2**30:.0f}({ratio * 100:.0f}%)")
        if args.need > 0 and ratio < args.need:
            ok = False

    print(" ".join(parts))
    if args.need > 0:
        print(f"RESULT: {'OK to (re)start' if ok else 'NOT ready - wait for HBM release'}"
              f"  (need free/total >= {args.need:.0%} on every listed device)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
