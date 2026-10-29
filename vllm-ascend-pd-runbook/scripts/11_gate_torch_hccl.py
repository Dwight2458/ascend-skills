#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门禁（单实例用）：torch_npu 能否看到卡 + 跨卡 HCCL 是否真的能通信，外加逐卡显存。

为什么不直接用 PD 的门禁：`10_gate_mooncake_te.py` 验的是 KV 传输面（mooncake + NPU RoCE 口），
**单实例根本没有 KV 传输**，跑它只会得到一个与被测目标无关的结论。
单实例真正需要提前确认的是"TP 组内的卡能不能通信"——它失败时的表现（引擎/Worker 起不来、
collective 卡住）会被误当成模型或参数问题。

HCCL 需要**一进程一卡**，所以用 mp.spawn（start method "spawn"，因此必须有 __main__ 守卫：
子进程会重新 import 本文件）。

用法（容器内）：
    python scripts/11_gate_torch_hccl.py                # 用 $DEV 或默认 0,1,2,3
    python scripts/11_gate_torch_hccl.py 4,5,6,7        # 指定本组卡

判据：全部 rank 的 allreduce 结果 == sum(1..N) 才算 PASS。
只看到 "npu available True" 不够——那不代表 HCCL 能在**数据面网卡**上把 collective 跑通。
"""
import os
import sys


def worker(rank: int, world: int, results) -> None:
    import torch
    import torch.distributed as dist
    import torch_npu  # noqa: F401

    try:
        torch.npu.set_device(rank)
        dist.init_process_group(backend="hccl", rank=rank, world_size=world)
        t = torch.full((1024,), float(rank + 1), dtype=torch.float32).npu()
        dist.all_reduce(t, op=dist.ReduceOp.SUM)
        got = float(t[0].item())
        expect = float(sum(range(1, world + 1)))
        results[rank] = (got, expect, abs(got - expect) < 1e-6)
        dist.destroy_process_group()
    except Exception as e:  # noqa: BLE001
        results[rank] = ("EXC", f"{type(e).__name__}: {e}", False)


def main() -> int:
    visible = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DEV", "0,1,2,3")
    os.environ["ASCEND_RT_VISIBLE_DEVICES"] = visible

    import torch
    import torch.multiprocessing as mp
    import torch_npu  # noqa: F401

    print("ASCEND_RT_VISIBLE_DEVICES =", visible)
    print("torch / torch_npu       :", torch.__version__, "/", torch_npu.__version__)
    print("npu available           :", torch.npu.is_available(),
          " count:", torch.npu.device_count())
    # 这三个变量决定 HCCL 走哪张网卡；指向管理网是本 skill 反复强调的误判来源
    print("HCCL_SOCKET_IFNAME      :", os.environ.get("HCCL_SOCKET_IFNAME"))
    print("HCCL_IF_IP              :", os.environ.get("HCCL_IF_IP"))
    print("VLLM_HOST_IP            :", os.environ.get("VLLM_HOST_IP"))

    if not torch.npu.is_available():
        print("FAIL: no NPU visible")
        return 1

    n = torch.npu.device_count()
    print()
    print("--- per-device memory (also tells you whether HBM has been released) ---")
    for d in range(n):
        try:
            free, total = torch.npu.mem_get_info(d)
            print(f"  npu:{d}  free={free / 2**30:.1f} GiB  total={total / 2**30:.1f} GiB")
        except Exception as e:  # noqa: BLE001
            print(f"  npu:{d}  !! {type(e).__name__}: {e}")

    if n < 2:
        print("fewer than 2 devices visible: skipping the HCCL collective test")
        return 0

    os.environ.setdefault("MASTER_ADDR", "127.0.0.1")
    os.environ.setdefault("MASTER_PORT", os.environ.get("HCCL_TEST_PORT", "29577"))

    print()
    print(f"--- HCCL allreduce across {n} devices ---")
    mgr = mp.Manager()
    results = mgr.dict()
    mp.spawn(worker, args=(n, results), nprocs=n, join=True)

    ok = True
    for r in range(n):
        got, expect, good = results.get(r, ("<missing>", "<missing>", False))
        print(f"  rank {r}: got={got} expect={expect} {'OK' if good else 'MISMATCH'}")
        ok &= good
    print("RESULT:", "PASS - HCCL works over the configured NIC" if ok else "FAIL")
    if not ok:
        print("  排查顺序：HCCL_SOCKET_IFNAME / HCCL_IF_IP 是否指向数据面网卡；")
        print("            HCCL_INTER_HCCS_DISABLE 是否被设成 true（会退回已 DOWN 的 RoCE 口）；")
        print("            目标卡是否已被他人进程占住。")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
