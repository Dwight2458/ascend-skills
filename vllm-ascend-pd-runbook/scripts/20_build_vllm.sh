#!/bin/bash
# 在容器内从源码安装 vLLM（Ascend 基座，VLLM_TARGET_DEVICE=empty）
#
# 设计前提：无公网。所以 --no-build-isolation --no-deps，且预处理下面三个已知卡点：
#   1. NFS 上的源码属主不是 root → git "dubious ownership" → setuptools_scm 元数据生成失败
#   2. 缺 setuptools-rust（可用任务材料里预置的 wheel 离线装）
#   3. ★ 镜像自带 Rust 工具链时会静默挂死：cargo metadata 需要联网取 index，
#      无公网下不是快速失败而是长时间阻塞（另一个没有 Rust 的镜像则会直接跳过这一步，
#      所以会出现"同一份 vLLM 在别的镜像里编得很快"的假象）
set -o pipefail
source "$(dirname "$0")/00_env.sh"

echo "=== [1/4] git 安全目录（NFS 属主非 root 时必需）==="
git config --global --add safe.directory '*' 2>/dev/null
echo "  HEAD: $(git -C "$SRC_VLLM" rev-parse --short HEAD 2>/dev/null) $(git -C "$SRC_VLLM" branch --show-current 2>/dev/null)"

echo "=== [2/4] 构建依赖检查 ==="
python - <<'PY'
import importlib
missing = []
for m in ("setuptools_rust", "setuptools_scm"):
    try:
        importlib.import_module(m)
    except ImportError:
        missing.append(m)
print("  缺失:", missing or "无")
if missing:
    raise SystemExit("请先离线安装构建依赖（如任务材料预置的 setuptools_rust-*.whl）")
PY

echo "=== [3/4] 规避 Rust 前端联网挂死 ==="
if command -v cargo >/dev/null 2>&1; then
  export CARGO_NET_OFFLINE=true          # 优先用 ~/.cargo/registry 缓存
  export VLLM_REQUIRE_RUST_FRONTEND=0    # 该扩展在 setup.py 里是 optional，允许跳过
  echo "  检测到 cargo：CARGO_NET_OFFLINE=true, VLLM_REQUIRE_RUST_FRONTEND=0"
  echo "  （缓存不全时 cargo 会快速报错，构建继续；Rust 前端非必需）"
else
  echo "  未检测到 cargo：Rust 步骤会被自动跳过"
fi

echo "=== [4/4] 编译安装（VLLM_TARGET_DEVICE=empty）==="
cd "$SRC_VLLM" || exit 1
VLLM_TARGET_DEVICE=empty python -m pip install -v -e . --no-build-isolation --no-deps \
  2>&1 | tee "$LOGDIR/build-vllm.log" | tail -8
RC=${PIPESTATUS[0]}
echo "  exit=$RC"

echo "=== 校验 ==="
python - <<'PY'
import importlib.metadata as md
import vllm
print("vllm       :", md.version("vllm"))
print("  loc      :", vllm.__file__)   # editable 安装会指向源码树：改 .py 立即生效
PY
[ "$RC" -eq 0 ] || exit "$RC"
