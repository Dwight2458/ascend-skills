#!/bin/bash
# run.sh — AclNNInvocation 一键测试
# run_tests.py 根据 test_config.json 的 aclnn_prefix 调用对应测试可执行文件

set -euo pipefail

export ASCEND_SLOG_PRINT_TO_STDOUT=0
export ASCEND_GLOBAL_LOG_LEVEL=0

CURRENT_DIR=$(
    cd "$(dirname "${BASH_SOURCE:-$0}")"
    pwd
)
cd "$CURRENT_DIR"

# 查找带 numpy 的 Python。测试脚本依赖 numpy；缺包时优先复用本地 conda/现有环境。
# 若存在 conda 环境 ascend-mind，优先直接使用其 bin/python；不依赖交互式 conda activate。
find_python_with_numpy() {
    if [ -n "${PYTHON:-}" ] && "$PYTHON" -c "import numpy" >/dev/null 2>&1; then
        printf '%s\n' "$PYTHON"
        return 0
    fi

    local candidates=()
    if [ -n "${CONDA_PREFIX:-}" ] && [ -x "$CONDA_PREFIX/bin/python" ]; then
        candidates+=("$CONDA_PREFIX/bin/python")
    fi
    if [ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ]; then
        candidates+=("$VIRTUAL_ENV/bin/python")
    fi
    if command -v conda >/dev/null 2>&1; then
        local ascend_mind_env=""
        ascend_mind_env="$(conda env list 2>/dev/null | awk 'NF && $1 == "ascend-mind" {print $NF; exit}')"
        if [ -n "$ascend_mind_env" ] && [ -x "$ascend_mind_env/bin/python" ]; then
            candidates+=("$ascend_mind_env/bin/python")
        fi
        while IFS= read -r env_path; do
            [ -n "$ascend_mind_env" ] && [ "$env_path" = "$ascend_mind_env" ] && continue
            [ -x "$env_path/bin/python" ] && candidates+=("$env_path/bin/python")
        done < <(conda env list 2>/dev/null | awk 'NF && $1 !~ /^#/ {print $NF}')
    fi
    if [ -n "${HOME:-}" ]; then
        for py in "$HOME/miniconda3/envs/ascend-mind/bin/python" "$HOME/anaconda3/envs/ascend-mind/bin/python" "$HOME/mambaforge/envs/ascend-mind/bin/python" "$HOME/miniforge3/envs/ascend-mind/bin/python"; do
            [ -x "$py" ] && candidates+=("$py")
        done
        for py in "$HOME/miniconda3/bin/python" "$HOME/anaconda3/bin/python" "$HOME/mambaforge/bin/python" "$HOME/miniforge3/bin/python"; do
            [ -x "$py" ] && candidates+=("$py")
        done
        for root in "$HOME/miniconda3/envs" "$HOME/anaconda3/envs" "$HOME/mambaforge/envs" "$HOME/miniforge3/envs"; do
            [ -d "$root" ] || continue
            while IFS= read -r py; do
                candidates+=("$py")
            done < <(find "$root" -mindepth 3 -maxdepth 3 \( -type f -o -type l \) -path '*/bin/python' 2>/dev/null | sort)
        done
    fi
    for py in "/opt/conda/envs/ascend-mind/bin/python" "/opt/conda/bin/python"; do
        [ -x "$py" ] && candidates+=("$py")
    done
    for root in "/opt/conda/envs"; do
        [ -d "$root" ] || continue
        while IFS= read -r py; do
            candidates+=("$py")
        done < <(find "$root" -mindepth 3 -maxdepth 3 \( -type f -o -type l \) -path '*/bin/python' 2>/dev/null | sort)
    done
    if command -v python3 >/dev/null 2>&1; then
        candidates+=("$(command -v python3)")
    fi
    if command -v python >/dev/null 2>&1; then
        candidates+=("$(command -v python)")
    fi

    local seen=""
    local py
    for py in "${candidates[@]}"; do
        [ -x "$py" ] || continue
        case ":$seen:" in
            *":$py:"*) continue ;;
        esac
        seen="$seen:$py"
        if "$py" -c "import numpy" >/dev/null 2>&1; then
            printf '%s\n' "$py"
            return 0
        fi
    done
    return 1
}

if ! PYTHON_BIN="$(find_python_with_numpy)"; then
    echo "ERROR: no usable Python with numpy found."
    echo "Searched active PYTHON, current conda/venv, conda env ascend-mind, local conda envs, and python3/python."
    echo "Set PYTHON=\"<python-with-numpy>\" and rerun bash run.sh."
    exit 1
fi
echo "INFO: using Python: $PYTHON_BIN"

# 设置 Ascend 环境
if [ -z "${ASCEND_HOME_DIR:-}" ]; then
    if [ -n "${HOME:-}" ] && [ -d "$HOME/Ascend/ascend-toolkit/latest" ]; then
        export ASCEND_HOME_DIR="$HOME/Ascend/ascend-toolkit/latest"
    else
        export ASCEND_HOME_DIR=/usr/local/Ascend/ascend-toolkit/latest
    fi
fi

source_ascend_env() {
    local env_file="$1"
    set +u
    source "$env_file"
    set -u
}

ASCEND_SET_ENV_PATH="$CURRENT_DIR/../../ascend_set_env.path"
if [ -f "$ASCEND_SET_ENV_PATH" ]; then
    ASCEND_SET_ENV=""
    read -r ASCEND_SET_ENV < "$ASCEND_SET_ENV_PATH" || true
    [ -n "$ASCEND_SET_ENV" ] && [ -f "$ASCEND_SET_ENV" ] && source_ascend_env "$ASCEND_SET_ENV"
elif [ -f /usr/local/Ascend/ascend-toolkit/set_env.sh ]; then
    source_ascend_env /usr/local/Ascend/ascend-toolkit/set_env.sh
elif [ -n "${HOME:-}" ] && [ -f "$HOME/Ascend/ascend-toolkit/set_env.sh" ]; then
    source_ascend_env "$HOME/Ascend/ascend-toolkit/set_env.sh"
elif [ -f "$ASCEND_HOME_DIR/bin/setenv.bash" ]; then
    source_ascend_env "$ASCEND_HOME_DIR/bin/setenv.bash"
fi

# 运行时库路径
for vendor_dir in "$ASCEND_HOME_DIR/opp/vendors/customize/op_api/lib"; do
    if [ -d "$vendor_dir" ]; then
        export LD_LIBRARY_PATH="$vendor_dir:${LD_LIBRARY_PATH:-}"
    fi
done
export LD_LIBRARY_PATH="/usr/local/Ascend/driver/lib64/common:/usr/local/Ascend/driver/lib64/driver:${LD_LIBRARY_PATH:-}"

export DDK_PATH="$ASCEND_HOME_DIR"
arch=$(uname -m)
export NPU_HOST_LIB="$ASCEND_HOME_DIR/${arch}-linux/lib64"

build_jobs() {
    if command -v nproc >/dev/null 2>&1; then
        nproc
        return 0
    fi
    if command -v sysctl >/dev/null 2>&1; then
        sysctl -n hw.ncpu 2>/dev/null && return 0
    fi
    printf '4\n'
}

function main {
    # Phase 1: 清理
    echo "========== Phase 1: Clean =========="
    if [ -n "${HOME:-}" ] && [ -d "$HOME/ascend/log" ]; then
        rm -rf "$HOME/ascend/log/"*
    fi
    rm -f ./input/*.bin
    rm -f ./output/*.bin
    rm -f ./output/*.json

    # Phase 2: 编译
    echo "========== Phase 2: Build =========="
    if ! command -v cmake >/dev/null 2>&1; then
        echo "ERROR: cmake not found!"
        return 1
    fi
    if ! command -v make >/dev/null 2>&1; then
        echo "ERROR: make not found!"
        return 1
    fi
    cd "$CURRENT_DIR"
    rm -rf build
    mkdir -p build
    cd build
    if ! cmake ../src; then
        echo "ERROR: cmake failed!"
        return 1
    fi
    if ! make -j"$(build_jobs)"; then
        echo "ERROR: make failed!"
        return 1
    fi
    echo "INFO: build success!"

    # Phase 3: Python 编排测试（数据生成 + 执行 + 精度验证）
    echo "========== Phase 3: Run Tests =========="
    cd "$CURRENT_DIR"
    if ! "$PYTHON_BIN" scripts/run_tests.py; then
        echo "ERROR: tests failed!"
        return 1
    fi
    echo ""
    echo "#####################################"
    echo "INFO: ALL TESTS PASSED!"
    echo "#####################################"
    echo ""
}

main
