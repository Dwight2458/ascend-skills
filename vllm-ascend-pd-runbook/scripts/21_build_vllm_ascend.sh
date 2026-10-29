#!/bin/bash
# 在容器内编译安装 vLLM-Ascend
#
# 三种典型情形，脚本按顺序自动选择：
#   A) ASCEND_WORKDIR 已是一个同源 git 仓库（镜像自带源码树）→ **就地 checkout 目标 commit**，
#      保留它未跟踪的 csrc/build（算子缓存），ninja 只重编有变化的部分。能省十几分钟。
#   B) ASCEND_WORKDIR 不存在 → 从 SRC_ASCEND 拷贝一份（**必须排除历史 build 目录**）。
#   C) 只做补丁 + 编译（ASCEND_WORKDIR 已就位）。
#
# 必须排除历史 build 的原因：残留的 csrc/build/CMakeCache.txt 记录了上次构建的绝对路径，
# 直接复用会报 "CMakeCache.txt directory ... is different than the directory ... where it was created"。
#
# 离线第三方依赖：CMake 会去 gitcode 拉 makeself / nlohmann json / abseil-cpp / protobuf，
# 还需要 catlass 子模块。把 DEPS_BUNDLE 指向预置好的目录即可自动铺设。
# 确切路径请先用 grep 读 csrc/cmake/third_party/*.cmake 里的 REQ_URL / find_path，
# 不要凭记忆（不同版本文件名与目录名会变）。
set -o pipefail
source "$(dirname "$0")/00_env.sh"

HERE="$(cd "$(dirname "$0")" && pwd)"
: "${ASCEND_BRANCH:=main}"          # 目标分支
MAX_JOBS=${MAX_JOBS:-64}            # 640 核机器上不限制会生成 -j640 把内存打满
CMAKE_BUILD_PARALLEL_LEVEL=${CMAKE_BUILD_PARALLEL_LEVEL:-$MAX_JOBS}

git config --global --add safe.directory '*' 2>/dev/null

echo "=== [1/6] 确认源与目标 commit ==="
SRC_BRANCH=$(git -C "$SRC_ASCEND" branch --show-current 2>/dev/null)
SRC_SHA=$(git -C "$SRC_ASCEND" rev-parse HEAD 2>/dev/null)
echo "  源($SRC_ASCEND): branch=$SRC_BRANCH sha=${SRC_SHA:0:9}"
case "$SRC_BRANCH" in
  "$ASCEND_BRANCH") echo "  ✓ 分支符合要求 ($ASCEND_BRANCH)";;
  *) echo "  ! 注意：源不在 $ASCEND_BRANCH 分支（当前 $SRC_BRANCH）。若任务要求特定分支请先核对。";;
esac

echo "=== [2/6] 准备工作副本 ==="
if git -C "$ASCEND_WORKDIR" rev-parse --git-dir >/dev/null 2>&1; then
  echo "  情形 A：$ASCEND_WORKDIR 已是 git 仓库 → 就地 checkout（保留算子缓存）"
  echo "    当前: $(git -C "$ASCEND_WORKDIR" rev-parse --short HEAD)"
  echo "    csrc/build 算子产物: $(ls "$ASCEND_WORKDIR"/csrc/build/binary/*/bin/ 2>/dev/null | wc -l)"
  git -C "$ASCEND_WORKDIR" remote remove localmain 2>/dev/null
  git -C "$ASCEND_WORKDIR" remote add localmain "$SRC_ASCEND"
  git -C "$ASCEND_WORKDIR" fetch --no-tags localmain "$SRC_BRANCH" 2>&1 | tail -2
  git -C "$ASCEND_WORKDIR" checkout -f "$SRC_SHA" 2>&1 | tail -2
  echo "    现在: $(git -C "$ASCEND_WORKDIR" rev-parse --short HEAD)"
  echo "    缓存仍在: $(ls "$ASCEND_WORKDIR"/csrc/build/binary/*/bin/ 2>/dev/null | wc -l) 个算子产物"
elif [ -d "$ASCEND_WORKDIR/csrc" ]; then
  echo "  情形 C：$ASCEND_WORKDIR 已就位（非 git），直接使用"
else
  echo "  情形 B：从 $SRC_ASCEND 拷贝（排除历史 build 目录）"
  mkdir -p "$ASCEND_WORKDIR"
  tar -C "$SRC_ASCEND" --exclude=./build --exclude=./csrc/build \
      --exclude=./__pycache__ --exclude='*.pyc' -cf - . | tar -C "$ASCEND_WORKDIR" -xf -
fi
# 保险：把 .sh 的行尾规范化为 LF（CRLF 会导致 build_aclnn.sh 报 $'\r': command not found）
find "$ASCEND_WORKDIR" -type f -name '*.sh' -exec sed -i 's/\r$//' {} + 2>/dev/null
file "$ASCEND_WORKDIR/csrc/build_aclnn.sh" | sed 's/^/    /'

echo "=== [3/6] 铺设离线第三方依赖 ==="
TD="$ASCEND_WORKDIR/csrc/third_party"
if [ -n "${DEPS_BUNDLE:-}" ] && [ -d "$DEPS_BUNDLE" ]; then
  mkdir -p "$TD/pkg" "$TD/protobuf" "$TD/json/include" "$TD/makeself"
  shopt -s nullglob
  for f in "$DEPS_BUNDLE"/*; do
    b=$(basename "$f")
    case "$b" in
      abseil-cpp-*.tar.gz|protobuf-*.tar.gz|include.zip|makeself-*.tar.gz) cp -f "$f" "$TD/pkg/";;
    esac
  done
  # protobuf 的两个候选位置都放一份（cmake 里两个路径优先级不同）
  cp -f "$DEPS_BUNDLE"/protobuf-*.tar.gz "$TD/protobuf/protobuf-all-25.1.tar.gz" 2>/dev/null || true
  # nlohmann json：cmake 期望 ${CANN_3RD_LIB_PATH}/json/include/nlohmann/json.hpp
  if [ -f "$TD/pkg/include.zip" ]; then
    python - "$TD/pkg/include.zip" "$TD/json/include" <<'PY'
import sys, zipfile, pathlib, shutil
z, dst = sys.argv[1], pathlib.Path(sys.argv[2])
dst.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(z) as zf:
    names = zf.namelist()
    root = next((n[:n.index("nlohmann/json.hpp")] for n in names
                 if n.endswith("nlohmann/json.hpp")), "")
    for n in names:
        rel = n[len(root):] if root and n.startswith(root) else n
        if not rel or n.endswith("/"):
            continue
        t = dst / rel; t.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(n) as s, open(t, "wb") as d:
            shutil.copyfileobj(s, d)
print("    json.hpp ready:", (dst / "nlohmann/json.hpp").exists())
PY
  fi
  # makeself：cmake 有"文件存在则跳过下载"的守卫
  if ls "$TD/pkg"/makeself-*.tar.gz >/dev/null 2>&1; then
    tar -xzf "$TD/pkg"/makeself-*.tar.gz -C "$TD/makeself" --strip-components=1 2>/dev/null || true
  fi
  shopt -u nullglob
  echo "  DEPS_BUNDLE 已铺设；third_party 现状："
  find "$TD" -maxdepth 2 \( -name '*.tar.gz' -o -name 'json.hpp' -o -name 'makeself*.sh' \) | head -10 | sed 's/^/    /'
else
  echo "  ! 未设置 DEPS_BUNDLE。若容器无公网，CMake 会在拉第三方依赖时报 504/证书错误。"
  echo "    把 makeself/json/abseil-cpp/protobuf（以及 catlass 子模块）预置到一个目录后重跑。"
fi
# catlass 子模块
if [ ! -d "$TD/catlass/include" ]; then
  echo "  ! catlass 缺失：按 .gitmodules 里的 commit 准备并解到 $TD/catlass，或先 git submodule update --init --recursive"
fi

echo "=== [3.9/6] ★ 断言第三方依赖真的就位（fail fast）==="
# 为什么要有这一步：上面的 cp / tar 都是 `|| true`（因为有的已存在、有的可选），
# 于是"某个依赖没铺上"会安静通过，直到 CMake 用一句很难归因的
# `find_path: ... not found` / `504` / 证书错误才爆出来。
# 这里在**进建编译之前**逐项确认，缺哪项就点名哪项。
# （具体路径/文件名以 csrc/cmake/third_party/*.cmake 的 REQ_URL / find_path 为准，
#   换 commit 后若报缺，先 grep 那几个 cmake 再改本表。）
MISSING=0
chk() {  # $1=描述  $2=glob
  if compgen -G "$2" > /dev/null 2>&1; then
    printf '    OK   %-22s %s\n' "$1" "$(compgen -G "$2" | head -1)"
  else
    printf '    缺失 %-22s 期望匹配 %s\n' "$1" "$2"
    MISSING=$((MISSING + 1))
  fi
}
chk "makeself"  "$TD/makeself/makeself.sh"
chk "nlohmann"  "$TD/json/include/nlohmann/json.hpp"
chk "abseil"    "$TD/pkg"/abseil-cpp-*.tar.gz
chk "protobuf"  "$TD/pkg"/protobuf-*.tar.gz
chk "catlass"   "$TD/catlass/include"
if [ "$MISSING" -gt 0 ]; then
  echo "  !! $MISSING 项第三方依赖未就位。**不要继续编译**——它只会以一个难归因的 CMake 错误爆出来。"
  echo "     处置：先 grep csrc/cmake/third_party/*.cmake 的 REQ_URL / find_path 确认期望布局，"
  echo "     再把对应包预置到 DEPS_BUNDLE 后重跑本脚本。"
  exit 30
fi
echo "  全部就位。"

echo "=== [4/6] 打补丁 ==="
python "$HERE/patches/patch_cann_device_id.py" "$ASCEND_WORKDIR"
P1=$?

# ★ DSV41 补丁要**先看上游形态再决定打不打**：这个 bug 的形态随上游改过两次 ——
#     形态 A（较早 main）: if not vllm_version_is("0.29.0"):  from ... import ...
#     形态 B（较新 main）: if HAS_TRITON:                      from ... import ...
#   import 只要落在某个 if 里就不会在 import 期无条件炸，补丁即无必要。
#   硬打会得到 FAIL（上游片段已变）—— 那时必须让**人**决定，而不是静默继续编译。
DSV=$ASCEND_WORKDIR/vllm_ascend/spec_decode/llm_base_proposer.py
if grep -q 'if not vllm_version_is("0.29.0"):' "$DSV" 2>/dev/null; then
  echo "  [DSV41] 上游已按 vllm_version_is(\"0.29.0\") 门控该导入（形态 A）→ 跳过补丁"; P2=0
elif grep -qE '^if HAS_TRITON:' "$DSV" 2>/dev/null; then
  echo "  [DSV41] 上游已按 if HAS_TRITON: 门控该导入（形态 B）→ 跳过补丁"; P2=0
else
  python "$HERE/patches/patch_optional_dsv41.py" "$ASCEND_WORKDIR"; P2=$?
fi

if [ "$P1" != "0" ] || [ "$P2" != "0" ]; then
  echo "  !! 补丁未应用（rc=$P1/$P2）。上游代码可能已改，**必须人工确认后再编**，"
  echo "     否则会把『补丁没打上』误判成『问题没修好』。当前相关片段："
  grep -n -A6 'CANN_DEVICE_ID_MAPPING' "$ASCEND_WORKDIR/csrc/torch_binding.cpp" 2>/dev/null | head -20
  grep -n 'deepseek_v41\|DSparkDeepseekV41' "$DSV" 2>/dev/null | head -10
  exit 41
fi


echo "=== [5/6] 编译 wheel（MAX_JOBS=$MAX_JOBS）==="
cd "$ASCEND_WORKDIR" || exit 1
MAX_JOBS=$MAX_JOBS CMAKE_BUILD_PARALLEL_LEVEL=$CMAKE_BUILD_PARALLEL_LEVEL \
  python -m pip wheel . --no-build-isolation --no-deps -w "$WORK_ROOT/wheels" \
  2>&1 | tee "$LOGDIR/build-vllm-ascend.log" | tail -8
RC=${PIPESTATUS[0]}
echo "  exit=$RC"
ls -lh "$WORK_ROOT/wheels"/vllm_ascend-*.whl 2>/dev/null | tail -2
[ "$RC" -eq 0 ] || { echo "!! 编译失败，见 $LOGDIR/build-vllm-ascend.log"; exit "$RC"; }

echo "=== [6/6] 安装并校验 ==="
python -m pip install --no-deps --force-reinstall "$WORK_ROOT/wheels"/vllm_ascend-*.whl 2>&1 | tail -3
python - <<'PY'
import importlib.metadata as md
import vllm, vllm_ascend
print("vllm       :", md.version("vllm"), "|", vllm.__file__)
print("vllm-ascend:", md.version("vllm-ascend"), "|", vllm_ascend.__file__)
from vllm_ascend._build_info import __device_type__
print("device_type:", __device_type__)
import vllm_ascend.vllm_ascend_C  # noqa: F401  扩展能否加载
import torch, torch_npu
print("npu:", torch.npu.is_available(), torch.npu.device_count())
print("phys_id(0):", torch.ops._C_ascend.get_physical_device_id(0))  # 验证 CANN 补丁功能可用
PY
