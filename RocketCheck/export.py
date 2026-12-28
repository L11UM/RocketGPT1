"""Turns a trained checkpoint into the small 8-bit file the site downloads: python export.py rocketcheck-1.pt out.onnx"""
import os, sys, tempfile
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from model import Checker


class WithProbabilities(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask, token_type_ids):
        return torch.softmax(self.model(input_ids, attention_mask, token_type_ids), -1)


if __name__ == '__main__':
    checker = Checker(0)
    checker.load_state_dict(torch.load(sys.argv[1]))
    checker.eval()
    names = ['input_ids', 'attention_mask', 'token_type_ids']
    example = tuple(torch.ones(2, 16, dtype=torch.long) for _ in names)
    with tempfile.TemporaryDirectory() as folder:
        full = os.path.join(folder, 'full.onnx')
        torch.onnx.export(WithProbabilities(checker), example, full, input_names=names, output_names=['probabilities'], opset_version=17,
                          dynamic_axes={**{n: {0: 'batch', 1: 'length'} for n in names}, 'probabilities': {0: 'batch'}}, dynamo=False)
        quantize_dynamic(full, sys.argv[2], weight_type=QuantType.QInt8, per_channel=True)
    print(f'{os.path.getsize(sys.argv[2]) / 1e6:.1f} MB')
