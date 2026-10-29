#!/bin/bash
# 阶段 2a-修正（容器外即可跑，但这里在容器内跑）：把 vLLM 换成 vllm-ascend 声明的配对版本
#
# 为什么必须换（证据见 evidence/03_vllm_main_incompatible.txt）：
#   当前 code/fix-PR#17128/vllm 在 main tip e6dc16cebd，其 vllm/v1/outputs.py 里
#   **已删除** RoutedExpertsLists（被 0b7f11a1ee 用 block-keyed 存储替换），
#   而 vllm-ascend main 的 worker/model_runner_v1.py:96 仍然无条件 import 它 →
#   即使我们把 VLLM_USE_V2_MODEL_RUNNER=1（只用 MRv2），worker.py 也会在模块导入期
#   拉起 model_runner_v1 → ImportError → EngineCore 起不来：
#     ImportError: cannot import name 'RoutedExpertsLists' from 'vllm.v1.outputs'
#
# 换到哪：.github/vllm-main-verified.commit = ced6857afa0ea7b2e3f0846a62e1394e90f15607
#   并且 .github/vllm-release-tag.commit = v0.30.0，实测**两者是同一个 commit**
#   （tag v0.30.0 == ced6857af，之间 0 个提交），所以本次不存在「两个声明互相矛盾」。
#   PR#17445 自己也写着它是在 vLLM main ced6857 上验证的。
#
# 怎么换：用 git worktree 另开一份，**不动**用户原有的 main checkout
#   （用户说「vllm 是最新 main 不用动」；worktree 让原目录留在 main 上，可随时对照）。
set -euo pipefail
source "$(dirname "$0")/00_env.sh"

VLL_MAIN=$SRC_VLLM                      # 原 checkout（保持 main 不动）
WT=${VLL_WORKTREE:-$WORK_ROOT/vllm-v0.30.0}
PAIR=ced6857afa0ea7b2e3f0846a62e1394e90f15607

echo "=== [1/5] 先自证：main tip 确实与 vllm-ascend main 不兼容 ==="
cd "$VLL_MAIN"
printf '  原 checkout HEAD : %s\n' "$(git rev-parse --short HEAD)"
printf '  RoutedExpertsLists 在 main tip 上命中次数 : %s（0 = 已删除，即不兼容）\n' \
  "$(grep -rc "RoutedExpertsLists" vllm/v1/outputs.py 2>/dev/null || echo 0)"
printf '  在配对 commit 上命中次数                   : %s（>0 = 兼容）\n' \
  "$(git show "$PAIR":vllm/v1/outputs.py 2>/dev/null | grep -c RoutedExpertsLists)"

echo
echo "=== [2/5] 建 worktree（不动 main checkout）==="
if [ -d "$WT" ]; then
  echo "  worktree 已存在: $WT"
else
  git fetch --tags origin 2>&1 | tail -2 || true
  git worktree add --detach "$WT" "$PAIR" 2>&1 | tail -3
fi
echo "  worktree HEAD : $(git -C "$WT" rev-parse HEAD)"
echo "  原 checkout   : $(git -C "$VLL_MAIN" rev-parse --short HEAD)  branch=$(git -C "$VLL_MAIN" branch --show-current)"
printf '  worktree 里 RoutedExpertsLists : %s\n' \
  "$(grep -c RoutedExpertsLists "$WT/vllm/v1/outputs.py")"

echo
echo "=== [3/5] 安装 vLLM（editable, VLLM_TARGET_DEVICE=empty）==="
git config --global --add safe.directory '*' 2>/dev/null || true
cd "$WT"
VLLM_TARGET_DEVICE=empty python -m pip install -v -e . --no-build-isolation --no-deps \
  2>&1 | tee "$LOGDIR/build-vllm-v0300.log" | tail -8
RC=${PIPESTATUS[0]}
echo "  pip install exit=$RC"
[ "$RC" -eq 0 ] || { echo "!! 失败，见 $LOGDIR/build-vllm-v0300.log"; exit "$RC"; }

echo
echo "=== [4/5] 校验装上的 vLLM ==="
python - <<PY
import importlib.metadata as md, vllm
print("  version :", md.version("vllm"))
print("  location:", vllm.__file__)
from vllm.v1.outputs import RoutedExpertsLists, RoutedExpertsTensors
print("  RoutedExpertsLists / RoutedExpertsTensors : 可导入 OK")
PY

echo
echo "=== [5/5] 校验 vllm-ascend 的 MRv1 runner 现在能导入了（这就是本次的卡点）==="
python - <<'PY'
import vllm_ascend.worker.model_runner_v1 as m
print("  vllm_ascend.worker.model_runner_v1 导入 OK ->", m.__file__)
import vllm_ascend.worker.worker as w
print("  vllm_ascend.worker.worker 导入 OK ->", w.__file__)
PY
echo "=== vLLM 配对版本安装完成 ==="
