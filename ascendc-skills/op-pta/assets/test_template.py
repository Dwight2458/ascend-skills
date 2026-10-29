# 路径 A 测试模板 - official 算子 (走 torch.xxx)
#
# 使用方法：把所有 ${OP_NAME_CAMEL} / ${op_name_snake} 替换为实际值。
# 路径 B/C 的 custom 算子测试模板见 test_template_custom.py。

import torch
import numpy as np
import torch_npu
from torch_npu.testing.testcase import TestCase, run_tests


class Test${OP_NAME_CAMEL}(TestCase):
    """${OP_NAME_CAMEL} 算子 PTA 接入测试 (路径 A: official)"""

    # ========== CPU 参考实现 ==========
    def cpu_op_exec(self, input_tensor, *args):
        result = torch.${op_name_snake}(input_tensor, *args)
        return result.numpy()

    # ========== NPU 执行 ==========
    def npu_op_exec(self, input_tensor, *args):
        input_npu = input_tensor.npu()
        result = torch.${op_name_snake}(input_npu, *args)
        return result.cpu().numpy()

    # ========== fp32 精度 ==========
    def test_${op_name_snake}_fp32(self):
        # 覆盖多个维度,但不要全是小 shape
        shapes = [
            [16],
            [4, 16],
            [2, 8, 16],
            [2, 4, 8, 16],
            [1, 8, 4096, 4096],   # ★ 大 shape (PTA 层独有 bug 源)
        ]
        for shape in shapes:
            cpu_input = torch.randn(shape, dtype=torch.float32)
            cpu_output = self.cpu_op_exec(cpu_input)
            npu_output = self.npu_op_exec(cpu_input)
            self.assertRtolEqual(cpu_output, npu_output)

    # ========== fp16 精度 ==========
    def test_${op_name_snake}_fp16(self):
        shapes = [[16], [4, 16], [2, 8, 16], [1, 8, 4096, 4096]]
        for shape in shapes:
            cpu_input = torch.randn(shape, dtype=torch.float16)
            cpu_output = self.cpu_op_exec(cpu_input.float())
            npu_output = self.npu_op_exec(cpu_input)
            self.assertRtolEqual(
                cpu_output.astype(np.float16),
                npu_output.astype(np.float16),
            )

    # ========== 非连续 tensor (PTA 接入层的常见盲区) ==========
    # 三种典型的 non-contiguous: transpose / slice / permute
    def test_${op_name_snake}_non_contiguous_transpose(self):
        cpu_input = torch.randn(4, 16, dtype=torch.float32).transpose(0, 1)
        assert not cpu_input.is_contiguous(), "transpose 后应不连续"
        cpu_output = self.cpu_op_exec(cpu_input)
        npu_output = self.npu_op_exec(cpu_input)
        self.assertRtolEqual(cpu_output, npu_output)

    def test_${op_name_snake}_non_contiguous_slice(self):
        # slice 后是 view, stride 不变但 storage_offset 变化
        cpu_input = torch.randn(8, 32, dtype=torch.float32)[2:6, ::2]
        assert not cpu_input.is_contiguous(), "stride slice 后应不连续"
        cpu_output = self.cpu_op_exec(cpu_input)
        npu_output = self.npu_op_exec(cpu_input)
        self.assertRtolEqual(cpu_output, npu_output)

    def test_${op_name_snake}_non_contiguous_permute(self):
        # 3D+ permute 触发更复杂的 stride 排列
        cpu_input = torch.randn(2, 4, 8, 16, dtype=torch.float32).permute(0, 2, 1, 3)
        assert not cpu_input.is_contiguous(), "permute 后应不连续"
        cpu_output = self.cpu_op_exec(cpu_input)
        npu_output = self.npu_op_exec(cpu_input)
        self.assertRtolEqual(cpu_output, npu_output)

    # ========== 空 tensor ==========
    def test_${op_name_snake}_empty(self):
        cpu_input = torch.empty(0, dtype=torch.float32)
        try:
            cpu_output = self.cpu_op_exec(cpu_input)
            npu_output = self.npu_op_exec(cpu_input)
            self.assertRtolEqual(cpu_output, npu_output)
        except (RuntimeError, NotImplementedError) as e:
            # 若算子不支持空 tensor,至少要可控失败 (不能崩进 kernel)
            self.skipTest(f"empty tensor unsupported: {e}")

    # ========== inplace (如适用) ==========
    def test_${op_name_snake}_inplace(self):
        cpu_input = torch.randn(4, 16, dtype=torch.float32)
        npu_input = cpu_input.clone().npu()
        cpu_input.${op_name_snake}_()
        npu_input.${op_name_snake}_()
        self.assertRtolEqual(cpu_input.numpy(), npu_input.cpu().numpy())

    # ========== out 变体 (如适用) ==========
    def test_${op_name_snake}_out(self):
        cpu_input = torch.randn(4, 16, dtype=torch.float32)
        npu_input = cpu_input.npu()
        cpu_out = torch.empty_like(cpu_input)
        npu_out = torch.empty_like(npu_input)
        torch.${op_name_snake}(cpu_input, out=cpu_out)
        torch.${op_name_snake}(npu_input, out=npu_out)
        self.assertRtolEqual(cpu_out.numpy(), npu_out.cpu().numpy())


if __name__ == "__main__":
    run_tests()
