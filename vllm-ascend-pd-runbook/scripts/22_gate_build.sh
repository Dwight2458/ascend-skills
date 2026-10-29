#!/bin/bash
# 门禁 2（容器内）：装完立刻验四件事
#   ① 版本与位置  ② C 扩展可加载  ③ CANN 补丁功能可用  ④ ★ PR#17445 真的装上了
# 「编过了」不等于「功能可用」——③ 就是专门验补丁不只是编过。
# ④ 的关键是查**已安装的包**（site-packages），不是源码树：源码树里有不等于装上了。
set -u
source "$(dirname "$0")/00_env.sh"

echo "=== ① 版本与位置 ==="
python - <<'PY'
import importlib.metadata as md
print("  vllm       :", md.version("vllm"))
import vllm; print("    loc      :", vllm.__file__)
print("  vllm-ascend:", md.version("vllm-ascend"))
import vllm_ascend; print("    loc      :", vllm_ascend.__file__)
from vllm_ascend._build_info import __device_type__
print("  device_type:", __device_type__)
PY

echo
echo "=== ② C 扩展 / 设备 ==="
python - <<'PY'
import vllm_ascend.vllm_ascend_C  # noqa: F401  能 import 就说明扩展可加载
print("  vllm_ascend_C : OK")
import torch, torch_npu
print("  torch/torch_npu:", torch.__version__, "/", torch_npu.__version__)
print("  npu available  :", torch.npu.is_available(), " count:", torch.npu.device_count())
PY

echo
echo "=== ③ CANN 设备 ID 补丁功能可用（不只是编过）==="
python - <<'PY'
# ★ 必须先 import 扩展本体，否则 torch.ops._C_ascend 的算子根本没注册，
#   会得到 AttributeError —— 那是调用方式问题，不是编译问题。
import torch, torch_npu
import vllm_ascend.vllm_ascend_C  # noqa: F401  加载并注册 _C_ascend 算子
try:
    print("  get_physical_device_id(0) =", torch.ops._C_ascend.get_physical_device_id(0))
except Exception as e:
    print("  !! 调用失败:", type(e).__name__, e)
PY

echo
echo "=== ④ ★ PR#17445 真的装上了（本次实验的关键变量）==="
ADIR=$(python -c "import vllm_ascend,os;print(os.path.dirname(vllm_ascend.__file__))" 2>/dev/null | tail -1)
echo "  已安装包目录: $ADIR"
NEW=$(grep -c 'num_computed_prefill_tokens_np < batch_req_state.prefill_len_np' "$ADIR/worker/v2/model_runner.py" 2>/dev/null)
OLD=$(grep -c 'Get prefill tokens if any' "$ADIR/worker/v2/model_runner.py" 2>/dev/null)
printf '  PR#17445 新判据 : %s（要求 ≥1）\n' "$NEW"
printf '  PR#17128 旧判据 : %s（要求 0）\n' "$OLD"
echo "  --- 装上的那一行（就是本次要验的修复）---"
grep -n -B 5 -A 12 'num_computed_prefill_tokens_np < batch_req_state.prefill_len_np' \
  "$ADIR/worker/v2/model_runner.py" | sed 's/^/    /'
echo "  --- PR#17128 的重分类代码仍在（说明我们测的是「17128 在 + 17445 修复」的组合）---"
grep -n 'is_pd_decode_recompute_scheduler_enabled' "$ADIR/worker/v2/model_runner.py" | sed 's/^/    /'
if [ "$NEW" -lt 1 ] || [ "$OLD" -ne 0 ]; then
  echo "!! 门禁不过：修复没装进已安装的包。停在这里，别去起服务。"
  exit 20
fi
echo "  OK：修复在已安装的包里。"

echo
echo "=== ⑤ 运行时环境自检 ==="
printf '  VLLM_VERSION              = %s（必须 0.29.0）\n' "${VLLM_VERSION:-<未设>}"
printf '  VLLM_USE_V2_MODEL_RUNNER  = %s（本次 1=MRv2）\n' "${VLLM_USE_V2_MODEL_RUNNER:-<未设>}"
printf '  VLLM_PROCESS_NAME_PREFIX  = %s\n' "${VLLM_PROCESS_NAME_PREFIX:-<未设>}"
printf '  VLLM_HOST_IP / NIC        = %s / %s\n' "${VLLM_HOST_IP:-<未设>}" "${NIC:-<未设>}"
printf '  mooncake 在 LD_LIBRARY_PATH: %s\n' \
  "$(echo "${LD_LIBRARY_PATH:-}" | tr ':' '\n' | grep -c mooncake)"
printf '  LD_PRELOAD                = %s（应为空）\n' "${LD_PRELOAD:-<未设>}"
# ★ mooncake 的**发行名**是 mooncake-transfer-engine-npu，导入名才是 mooncake。
#   用 importlib.metadata.version("mooncake") 查会 PackageNotFoundError，
#   从而把「已装好」误判成「未安装」—— 判据要用 import。
python - <<'PY'
import importlib.metadata as md
for dist in md.distributions():
    n = dist.metadata.get("Name") or ""
    if "mooncake" in n.lower():
        print(f"  mooncake 发行包            : {n} = {dist.version}")
try:
    import mooncake, os
    d = os.path.dirname(mooncake.__file__)
    print("  mooncake 模块目录          :", d)
    print("  ascend_transport.so 存在   :", os.path.exists(os.path.join(d, "ascend_transport.so")))
    from mooncake.engine import TransferEngine  # noqa: F401
    print("  TransferEngine 可导入      : OK")
except Exception as e:  # noqa: BLE001
    print("  !! mooncake 不可用:", type(e).__name__, e)
PY

echo
echo "=== 门禁 2 结束 ==="
