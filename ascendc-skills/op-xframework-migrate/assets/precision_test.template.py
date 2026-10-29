"""
配对精度对拍测试 — op-xframework-migrate 产出
策略:**源框架做 ground-truth oracle**(NPU 上同时装源 + 迁后目标,同输入对拍)。
源已被源框架自己 CI 验过,所以源就是 truth;不需要自己写 CPU 参考。

用法(在 NPU 环境):
  1) 装好源框架 + 迁后目标框架的 python 包
  2) 填下面 USER FILL 区:方向、框架包名、torch namespace、op 名、输入工厂、dtype/shape 矩阵
  3) pytest <本文件> -v

预期:全绿 = 迁移可交付;有红格 → 看哪个 (dtype, shape) fail,对照 MIGRATION_REPORT 风险点排查
(常见:多核 dtype dispatch 错路 / 启动参数顺序错 / optional 兜底不一致 / in-place 写错位)

★ N5 关键(vllm-ascend 任一侧):**不能**只 `__import__('vllm_ascend')` —— bare import 不会触发
   `torch.ops._C_ascend.<op>` 的 schema 注册(_C_ascend.so 是 lazy load)。模板会显式调
   `from vllm_ascend.utils import enable_custom_op; enable_custom_op()`,才能让 schema
   真正注册到 PyTorch dispatcher。否则 `torch.ops._C_ascend.<op>` 直接 AttributeError。

★ 复合输出模式(in-place + return,见 migration-rules):被测函数同时**写**入参 tensor 和
   **返回**新分配的 tensor —— 对拍时既要 allclose 返回值,又要单独 allclose 写入的 tensor
   (源和目标分别 clone 自己的入参后调用,对比两侧 in-place 写后的状态)。
"""

import importlib

import pytest
import torch
import torch_npu  # noqa: F401  触发 NPU 后端注册


# ==================== USER FILL ====================

# 方向必须与 Step 0 判定一致:
#   sgl2vllm-ascend: source=sgl-kernel-npu, target=vllm-ascend
#   vllm-ascend2sgl: source=vllm-ascend, target=sgl-kernel-npu
DIRECTION = "sgl2vllm-ascend"

# 源框架(oracle)和迁后目标(被测)
SOURCE_FRAMEWORK = "sgl-kernel-npu"
TARGET_FRAMEWORK = "vllm-ascend"
SOURCE_PYTHON_PKG = "sgl_kernel_npu"
TARGET_PYTHON_PKG = "vllm_ascend"

# PyTorch dispatcher namespace + 注册 op 名。反向迁移时把 source/target 对调:
#   sgl-kernel-npu 常见: torch.ops.npu.<op>
#   vllm-ascend 常见:   torch.ops._C_ascend.<op>
SOURCE_TORCH_NS = "npu"
TARGET_TORCH_NS = "_C_ascend"
SOURCE_OP_NAME = "SCHEMA_NAME_HERE"
TARGET_OP_NAME = "SCHEMA_NAME_HERE"


def _validate_direction():
    expected = {
        "sgl2vllm-ascend": ("sgl-kernel-npu", "vllm-ascend"),
        "vllm-ascend2sgl": ("vllm-ascend", "sgl-kernel-npu"),
    }
    if DIRECTION not in expected:
        raise ValueError(f"unknown DIRECTION: {DIRECTION}")
    pair = (SOURCE_FRAMEWORK, TARGET_FRAMEWORK)
    if pair != expected[DIRECTION]:
        raise ValueError(
            f"DIRECTION={DIRECTION} expects source/target={expected[DIRECTION]}, got {pair}"
        )


def _load_framework(framework, package):
    if framework == "vllm-ascend":
        importlib.import_module(package)
        utils = importlib.import_module(f"{package}.utils")
        utils.enable_custom_op()
        return
    if framework == "sgl-kernel-npu":
        importlib.import_module(package)
        return
    raise ValueError(f"unknown framework: {framework}")


def _torch_op(namespace, op_name):
    return getattr(getattr(torch.ops, namespace), op_name)


_validate_direction()

# 真正的算子调用:用户按算子真实签名写
def call_source(*args, **kwargs):
    """源框架调用,当作 ground truth"""
    _load_framework(SOURCE_FRAMEWORK, SOURCE_PYTHON_PKG)
    return _torch_op(SOURCE_TORCH_NS, SOURCE_OP_NAME)(*args, **kwargs)


def call_target(*args, **kwargs):
    """迁后目标调用,被测.
    N5: vllm-ascend 侧用 enable_custom_op() 触发 schema 注册,不要用 bare import。"""
    _load_framework(TARGET_FRAMEWORK, TARGET_PYTHON_PKG)
    return _torch_op(TARGET_TORCH_NS, TARGET_OP_NAME)(*args, **kwargs)


# 输入工厂:返回 (positional_args, kwargs),与 call_xxx 签名对齐
def make_inputs(dtype, shape, non_contig=False):
    x = torch.randn(shape, dtype=dtype).npu()
    if non_contig and x.dim() >= 2:
        x = x.transpose(-1, -2).contiguous().transpose(-1, -2)   # 制造非连续(stride 非默认)
    return (x,), {}

# 测试矩阵 ——— 按算子能力裁剪
DTYPES     = [torch.float16, torch.float32]            # 算子支持的全部 dtype
SHAPES     = [(16, 16), (1024, 1024), (8192, 8192)]    # 小 / 大 / 边界
NON_CONTIG = [False, True]                              # 连续 + 非连续各一份
MUTATED_ARG_IDXS = []                                   # in-place 输出参数下标,如 [2];无则留空

# 容差(可按算子调整;源/目标用同 kernel → 通常容差应非常紧)
ATOL = {torch.float16: 1e-3, torch.bfloat16: 1e-2, torch.float32: 1e-5}
RTOL = {torch.float16: 1e-3, torch.bfloat16: 1e-2, torch.float32: 1e-5}

# ==================== END USER FILL ====================


def _clone_for_target(value):
    """递归 clone 给 target 的输入,避免 source 调用副作用污染对拍。"""
    if isinstance(value, torch.Tensor):
        return value.clone()
    if isinstance(value, tuple):
        return tuple(_clone_for_target(v) for v in value)
    if isinstance(value, list):
        return [_clone_for_target(v) for v in value]
    if isinstance(value, dict):
        return {k: _clone_for_target(v) for k, v in value.items()}
    return value


def _allclose(y_src, y_dst, dtype):
    if y_src is None and y_dst is None:
        return
    assert y_src is not None and y_dst is not None, \
        f"one side returned None: src={y_src is None}, dst={y_dst is None}"
    atol, rtol = ATOL[dtype], RTOL[dtype]
    if isinstance(y_src, (tuple, list)):
        assert len(y_src) == len(y_dst), \
            f"output arity mismatch: src={len(y_src)} dst={len(y_dst)}"
        for i, (s, d) in enumerate(zip(y_src, y_dst)):
            assert torch.allclose(s, d, atol=atol, rtol=rtol), \
                f"output[{i}] mismatch, max_abs_diff={(s-d).abs().max().item():.4g}"
    else:
        assert torch.allclose(y_src, y_dst, atol=atol, rtol=rtol), \
            f"output mismatch, max_abs_diff={(y_src-y_dst).abs().max().item():.4g}"


@pytest.mark.parametrize("dtype", DTYPES)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("non_contig", NON_CONTIG)
def test_precision_pairing(dtype, shape, non_contig):
    """主用例:dtype × shape × 连续性 三维参数化对拍"""
    args, kwargs = make_inputs(dtype, shape, non_contig)
    # clone 一份给 target,防止源调用副作用污染目标的输入/optional tensor
    args_t = _clone_for_target(args)
    kwargs_t = _clone_for_target(kwargs)

    y_src = call_source(*args, **kwargs)
    y_dst = call_target(*args_t, **kwargs_t)
    _allclose(y_src, y_dst, dtype)
    for idx in MUTATED_ARG_IDXS:
        _allclose(args[idx], args_t[idx], dtype)


# ===== 可选用例:按算子是否含 optional / in-place 解开 =====

# 若 schema 含 optional 入参,改下面 OPT_KWARGS,取消注释:
# OPT_KWARGS = [
#     ("none",     {}),                                 # 不传 → 走兜底
#     ("explicit", {"some_opt": torch.randn(16).npu()}),  # 显式传
# ]
# @pytest.mark.parametrize("dtype", DTYPES)
# @pytest.mark.parametrize("name,kw", OPT_KWARGS)
# def test_optional(dtype, name, kw):
#     args, kwargs = make_inputs(dtype, (1024, 1024))
#     kwargs.update(kw)
#     args_t = _clone_for_target(args)
#     kwargs_t = _clone_for_target(kwargs)
#     y_src = call_source(*args, **kwargs)
#     y_dst = call_target(*args_t, **kwargs_t)
#     _allclose(y_src, y_dst, dtype)


# 若 schema 含 Tensor!/Tensor(a!)(in-place 写)→ 先把 MUTATED_ARG_IDXS 填上,再改 OUTPUT_ARG_IDX,取消注释:
# OUTPUT_ARG_IDX = 2   # ← schema 里第几个参数是 Tensor! / Tensor(a!)
# @pytest.mark.parametrize("dtype", DTYPES)
# def test_inplace_semantics(dtype):
#     """验证可变 tensor 真被原地写(data_ptr 不变 + 值变化)"""
#     args, kwargs = make_inputs(dtype, (1024, 1024))
#     out_tensor = args[OUTPUT_ARG_IDX]
#     ptr_before = out_tensor.data_ptr()
#     val_before = out_tensor.clone()
#     call_target(*args, **kwargs)
#     assert out_tensor.data_ptr() == ptr_before, "in-place: data_ptr 变了说明没原地写"
#     assert not torch.equal(out_tensor, val_before), "in-place: 值没变,kernel 可能没真写"
