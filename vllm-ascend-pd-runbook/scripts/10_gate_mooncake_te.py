#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""门禁探针：Mooncake Ascend 传输引擎能否初始化。

PD 分离的 KV 数据面走 Mooncake TransferEngine 的 `ascend` transport。**起服务之前先跑这个**，
期望看到 `ret=0`；ret=-1 就不要往下走，先按下面的分支排查。

两个必须遵守的写法（否则会得到假故障）：
  1. 先 `torch.npu.set_device(DEV)` 再初始化 TE —— 不绑设备会报
     `EE1018 No valid context is bound to the current thread`，那是探测方式的问题，不是环境故障。
  2. 先 export LD_LIBRARY_PATH=<mooncake 包目录> —— `ascend_transport.so` 在 initialize()
     时才 dlopen，缺路径只会得到一个没有细节的 ret=-1。

排查分支（按顺序，都是实测过的）：
  - ret=-1 且报 `EI0009 ... The network port is down` / `Failed to install Ascend transport`：
    ★ 大概率是 **CANN 版本**问题（实测 CANN 9.2.0 失败、9.1.0 成功，同机同 mooncake 版本）。
    先换镜像/CANN 版本，不要去改网络或启动参数（改那些实测都救不回来）。
  - ret=-1 且报 `EE1018 No valid context`：设备没绑，检查是否真的执行了 set_device。
  - ret=-1 且没有任何底层错误：LD_LIBRARY_PATH 没设，看不到真错误。

用法:
  LD_LIBRARY_PATH=<mooncake dir>:$LD_LIBRARY_PATH \
  MOONCAKE_HOST=<数据面IP> PROBE_NPU_DEV=0 python 10_gate_mooncake_te.py
"""
import os
import sys

HOST = os.environ.get("MOONCAKE_HOST")
if not HOST:
    print("!! 需要设置 MOONCAKE_HOST=<数据面 IP>", file=sys.stderr)
    sys.exit(2)
DEV = os.environ.get("PROBE_NPU_DEV", "0")

print(f"[1/2] 绑定 NPU 设备 {DEV}（ACL context 必须先绑定）...", flush=True)
import torch  # noqa: E402
import torch_npu  # noqa: E402

torch.npu.set_device(int(DEV))
print("      torch ok:", torch.ones(4, device=f"npu:{DEV}").sum().item(), flush=True)

print(f"[2/2] 初始化 TransferEngine (host={HOST}) ...", flush=True)
from mooncake.engine import TransferEngine  # noqa: E402

RETS = []
for transport, dev in (("ascend", ""), ("ascend", str(DEV))):
    te = TransferEngine()
    try:
        ret = te.initialize(HOST, "P2PHANDSHAKE", transport, dev)
    except Exception as e:  # noqa: BLE001
        ret = f"EXC {type(e).__name__}: {e}"
    RETS.append(ret)
    print(f"      proto=P2PHANDSHAKE transport={transport} dev={dev!r} -> ret={ret}", flush=True)

if all(r == 0 for r in RETS):
    print("\n[GATE PASSED] 传输引擎可用，可以继续拉起 PD。")
    sys.exit(0)
print("\n[GATE FAILED] 见上方底层错误；优先怀疑 CANN 版本（换镜像再试）。")
sys.exit(1)
