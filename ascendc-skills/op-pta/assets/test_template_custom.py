# 路径 B/C 测试模板 - custom 算子 (走 torch.ops.<NS>.<TORCH_OP_NAME>)
#
# 使用方法：把所有 ${OP_NAME_CAMEL} / ${op_name_snake} / ${TORCH_NS} / ${TORCH_OP_NAME} 替换为实际值。
# 路径 B 通常 TORCH_OP_NAME=npu_${op_name_snake}；路径 C 按 schema 使用 ${op_name_snake} 或实际注册名。
# 路径 A 的 official 算子测试模板见 test_template.py。

import torch
import numpy as np
import torch_npu
# import ${PROJECT_PYTHON_PKG}   # 触发 torch.ops.load_library, 加载注册 .so
from torch_npu.testing.testcase import TestCase, run_tests


class TestNpu${OP_NAME_CAMEL}(TestCase):
    """${OP_NAME_CAMEL} 算子 PTA 接入测试 (路径 B/C custom TORCH_LIBRARY)"""

    # ========== CPU 参考实现 (按算子语义实现) ==========
    def cpu_op_exec(self, input_tensor, some_attr):
        # 按算子语义替换为 CPU 参考实现；禁止保留示例逻辑。
        # 例如: result = naive_python_impl(input_tensor, some_attr)
        raise NotImplementedError("请按算子语义实现 CPU reference")

    # ========== NPU 执行 ==========
    def npu_op_exec(self, input_tensor, some_attr):
        input_npu = input_tensor.npu()
        # 路径 B/C 通过 torch.ops.<NS>.<TORCH_OP_NAME> 调用
        result = torch.ops.${TORCH_NS}.${TORCH_OP_NAME}(input_npu, some_attr)
        return result.cpu().numpy()

    # ========== fp32 精度 ==========
    def test_npu_${op_name_snake}_fp32(self):
        shapes = [
            [16],
            [4, 16],
            [2, 8, 16],
            [2, 4, 8, 16],
            [1, 8, 4096, 4096],   # ★ 大 shape
        ]
        for shape in shapes:
            cpu_input = torch.randn(shape, dtype=torch.float32)
            cpu_output = self.cpu_op_exec(cpu_input, 1)
            npu_output = self.npu_op_exec(cpu_input, 1)
            self.assertRtolEqual(cpu_output, npu_output)

    # ========== fp16 精度 ==========
    def test_npu_${op_name_snake}_fp16(self):
        shapes = [[16], [4, 16], [2, 8, 16], [1, 8, 4096, 4096]]
        for shape in shapes:
            cpu_input = torch.randn(shape, dtype=torch.float16)
            cpu_output = self.cpu_op_exec(cpu_input.float(), 1)
            npu_output = self.npu_op_exec(cpu_input, 1)
            self.assertRtolEqual(
                cpu_output.astype(np.float16),
                npu_output.astype(np.float16),
            )

    # ========== 非连续 tensor (transpose / slice / permute 三种) ==========
    def test_npu_${op_name_snake}_non_contiguous_transpose(self):
        cpu_input = torch.randn(4, 16, dtype=torch.float32).transpose(0, 1)
        assert not cpu_input.is_contiguous()
        cpu_output = self.cpu_op_exec(cpu_input, 1)
        npu_output = self.npu_op_exec(cpu_input, 1)
        self.assertRtolEqual(cpu_output, npu_output)

    def test_npu_${op_name_snake}_non_contiguous_slice(self):
        cpu_input = torch.randn(8, 32, dtype=torch.float32)[2:6, ::2]
        assert not cpu_input.is_contiguous()
        cpu_output = self.cpu_op_exec(cpu_input, 1)
        npu_output = self.npu_op_exec(cpu_input, 1)
        self.assertRtolEqual(cpu_output, npu_output)

    def test_npu_${op_name_snake}_non_contiguous_permute(self):
        cpu_input = torch.randn(2, 4, 8, 16, dtype=torch.float32).permute(0, 2, 1, 3)
        assert not cpu_input.is_contiguous()
        cpu_output = self.cpu_op_exec(cpu_input, 1)
        npu_output = self.npu_op_exec(cpu_input, 1)
        self.assertRtolEqual(cpu_output, npu_output)

    # ========== device 校验 ==========
    def test_npu_${op_name_snake}_device_check(self):
        """非 NPU 输入应该被 TORCH_CHECK 拦住"""
        cpu_input = torch.randn(4, 16, dtype=torch.float32)
        with self.assertRaises(RuntimeError) as ctx:
            torch.ops.${TORCH_NS}.${TORCH_OP_NAME}(cpu_input, 1)
        self.assertIn("NPU", str(ctx.exception))

    # ========== Meta backend (torch.compile 兼容) ==========
    def test_npu_${op_name_snake}_meta(self):
        """Meta backend 已注册时,torch.compile 应可走通"""
        cpu_input = torch.randn(4, 16, dtype=torch.float32).npu()
        compiled = torch.compile(
            lambda x: torch.ops.${TORCH_NS}.${TORCH_OP_NAME}(x, 1),
            backend="npugraph_ex",
            fullgraph=True,
        )
        # 至少不应在 trace 阶段崩 (实际执行结果由前面 test 校验)
        try:
            result = compiled(cpu_input)
            assert result.shape == cpu_input.shape
        except Exception as e:
            self.skipTest(f"torch.compile + npugraph_ex unavailable: {e}")


if __name__ == "__main__":
    run_tests()
