#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CANN 设备 ID API 兼容补丁（只改构建副本，不动共享源码树）。

现象：
    error: 'aclrtGetPhyDevIdByUserDevId' was not declared in this scope;
           did you mean 'aclrtGetPhyDevIdByLogicDevId'?

根因（三步，缺一不可）：
  1. vllm-ascend 根 CMakeLists.txt 的 include_directories() 把
     ${TORCH_NPU_PATH}/include 排在 ${ASCEND_HOME_PATH}/include 之前；
  2. csrc/torch_binding.cpp 用带引号的 #include "acl/acl_rt.h"，于是命中
     site-packages/torch_npu/include/acl/acl_rt.h（torch_npu 自带的旧版 ACL 头），
     该头【没有】aclrtGetPhyDevIdByUserDevId；
  3. 而 CMake 的 check_cxx_source_compiles 只用 ${ASCEND_HOME_PATH}/include 探测，
     那里【有】该 API → 探测通过并定义 CANN_DEVICE_ID_MAPPING → 编译阶段才炸。

即"探测通过、编译失败"。处置：改成语义等价的两步转换（两套头文件都提供这两个 API）。

验证：装好后 `torch.ops._C_ascend.get_physical_device_id(0)` 能返回值，才算真修好。

用法: python patch_cann_device_id.py <vllm-ascend 根目录> [更多根目录...]
"""
import os
import sys

OLD = """#ifdef CANN_DEVICE_ID_MAPPING
    int32_t physical_device_id = -1;
    auto ret = aclrtGetPhyDevIdByUserDevId(static_cast<int32_t>(user_device_id), &physical_device_id);
    TORCH_CHECK(ret == ACL_SUCCESS, "aclrtGetPhyDevIdByUserDevId failed for user device ",
                user_device_id, ", error code: ", ret);
    TORCH_CHECK(physical_device_id >= 0, "CANN returned an invalid physical device ID: ", physical_device_id);
    return physical_device_id;
#else
"""

NEW = """#ifdef CANN_DEVICE_ID_MAPPING
    // CANN compatibility: torch_npu ships an older acl/acl_rt.h that lacks
    // aclrtGetPhyDevIdByUserDevId, and that directory precedes
    // ${ASCEND_HOME_PATH}/include in the include search order, so the
    // one-step lookup is not visible here. Use the equivalent two-step
    // conversion, which both header sets provide.
    int32_t logic_device_id = -1;
    int32_t physical_device_id = -1;
    auto ret = aclrtGetLogicDevIdByUserDevId(static_cast<int32_t>(user_device_id), &logic_device_id);
    TORCH_CHECK(ret == ACL_SUCCESS, "aclrtGetLogicDevIdByUserDevId failed for user device ",
                user_device_id, ", error code: ", ret);
    ret = aclrtGetPhyDevIdByLogicDevId(logic_device_id, &physical_device_id);
    TORCH_CHECK(ret == ACL_SUCCESS, "aclrtGetPhyDevIdByLogicDevId failed for logic device ",
                logic_device_id, ", error code: ", ret);
    TORCH_CHECK(physical_device_id >= 0, "CANN returned an invalid physical device ID: ", physical_device_id);
    return physical_device_id;
#else
"""

MARK = "CANN compatibility: torch_npu ships an older acl/acl_rt.h"


def patch(root):
    target = os.path.join(root, "csrc", "torch_binding.cpp")
    if not os.path.isfile(target):
        return f"SKIP  未找到 {target}"
    src = open(target, encoding="utf-8").read()
    if MARK in src:
        return "SKIP  补丁已存在"
    if OLD not in src:
        return "FAIL  未找到预期代码片段（上游可能已改动，请人工核对）"
    open(target, "w", encoding="utf-8").write(src.replace(OLD, NEW, 1))
    return f"OK    {target}"


def main():
    roots = sys.argv[1:] or ["."]
    rc = 0
    for r in roots:
        msg = patch(r)
        print(msg)
        if msg.startswith("FAIL"):
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
