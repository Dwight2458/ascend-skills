#!/bin/bash
# 验证 kernel 二进制文件已正确安装到 vendors/customize/
# 用法: bash verify_kernel_install.sh <op_name_lower> <soc_path>
# 跳过此步骤，aclnn API 将返回错误码 161001

set -euo pipefail
shopt -s nullglob

if [ "$#" -ne 2 ]; then
    echo "Usage: bash verify_kernel_install.sh <op_name_lower> <soc_path>" >&2
    exit 2
fi

OP_NAME_LOWER=$1
SOC_PATH=$2
if ! [[ "$OP_NAME_LOWER" =~ ^[a-z0-9_]+$ ]]; then
    echo "[ERROR] invalid op_name_lower: $OP_NAME_LOWER" >&2
    exit 2
fi
if ! [[ "$SOC_PATH" =~ ^[a-z0-9_]+$ ]]; then
    echo "[ERROR] invalid soc_path: $SOC_PATH" >&2
    exit 2
fi

resolve_opp_dir() {
    if [ -n "${ASCEND_OPP_DIR:-}" ]; then
        printf '%s\n' "$ASCEND_OPP_DIR"
        return
    fi
    if [ -n "${ASCEND_OPP_PATH:-}" ]; then
        printf '%s\n' "${ASCEND_OPP_PATH%%:*}"
        return
    fi
    if [ -n "${ASCEND_HOME_PATH:-}" ]; then
        printf '%s\n' "$ASCEND_HOME_PATH/opp"
        return
    fi
    printf '%s\n' "/usr/local/Ascend/ascend-toolkit/latest/opp"
}

OPP_DIR=$(resolve_opp_dir)
VENDOR_PKG=customize
KERNEL_DIR=$OPP_DIR/vendors/$VENDOR_PKG/op_impl/ai_core/tbe/kernel/${SOC_PATH}/$OP_NAME_LOWER
CONFIG_DIR=$OPP_DIR/vendors/$VENDOR_PKG/op_impl/ai_core/tbe/kernel/config/${SOC_PATH}
BUILD_KERNEL_DIR=build_out/kernel/${SOC_PATH}/$OP_NAME_LOWER
BUILD_CONFIG=build_out/kernel/config/${SOC_PATH}/binary_info_config.json

echo "Checking kernel binary installation..."
echo "[INFO] OPP dir: $OPP_DIR"
build_objs=("$BUILD_KERNEL_DIR"/*.o)
build_jsons=("$BUILD_KERNEL_DIR"/*.json)

if [ "${#build_objs[@]}" -gt 0 ]; then
    echo "[INFO] Refreshing installed kernel binaries from current build_out..."
    mkdir -p "$KERNEL_DIR"
    cp "${build_objs[@]}" "$KERNEL_DIR/"
    if [ "${#build_jsons[@]}" -gt 0 ]; then
        cp "${build_jsons[@]}" "$KERNEL_DIR/"
    fi
fi

kernel_objs=("$KERNEL_DIR"/*.o)
if [ "${#kernel_objs[@]}" -eq 0 ]; then
    echo "[WARN] Kernel binary NOT found, copying from build_out..."

    if [ "${#build_objs[@]}" -eq 0 ]; then
        echo "[ERROR] Kernel .o not found in installed dir or build_out: $KERNEL_DIR, $BUILD_KERNEL_DIR" >&2
        exit 1
    fi

    mkdir -p "$KERNEL_DIR" "$CONFIG_DIR"
    cp "${build_objs[@]}" "$KERNEL_DIR/"
    if [ "${#build_jsons[@]}" -gt 0 ]; then
        cp "${build_jsons[@]}" "$KERNEL_DIR/"
    fi
fi

if [ -f "$BUILD_CONFIG" ]; then
    echo "[INFO] Refreshing binary_info_config.json from current build_out..."
    mkdir -p "$CONFIG_DIR"
    cp "$BUILD_CONFIG" "$CONFIG_DIR/"
elif [ ! -f "$CONFIG_DIR/binary_info_config.json" ]; then
    echo "[ERROR] binary_info_config.json not found: $CONFIG_DIR/binary_info_config.json or $BUILD_CONFIG" >&2
    exit 1
fi

kernel_objs=("$KERNEL_DIR"/*.o)
if [ "${#kernel_objs[@]}" -eq 0 ]; then
    echo "[ERROR] Kernel binary still missing after copy: $KERNEL_DIR" >&2
    exit 1
fi

if [ "${#build_objs[@]}" -gt 0 ]; then
    for build_obj in "${build_objs[@]}"; do
        obj_name=$(basename "$build_obj")
        if [ ! -f "$KERNEL_DIR/$obj_name" ]; then
            echo "[ERROR] Current build object not installed: $KERNEL_DIR/$obj_name" >&2
            exit 1
        fi
    done
fi

echo "[OK] Kernel binaries: ${#kernel_objs[@]}"
ls -la "$KERNEL_DIR/"
