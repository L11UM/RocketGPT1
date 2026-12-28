"""MiniLM-L6 cross-encoder in plain PyTorch, starting from the Apache-2.0 all-MiniLM-L6-v2 weights."""
import torch, torch.nn as nn, torch.nn.functional as F, onnx, math
from onnx import numpy_helper
H, HEADS, LAYERS, FF = 384, 12, 6, 1536
class Layer(nn.Module):
    def __init__(s, drop):
        super().__init__()
        s.query, s.key, s.value, s.out = (nn.Linear(H, H) for _ in range(4))
        s.up, s.down = nn.Linear(H, FF), nn.Linear(FF, H)
        s.norm1, s.norm2 = nn.LayerNorm(H, eps=1e-12), nn.LayerNorm(H, eps=1e-12)
        s.drop = nn.Dropout(drop)
    def forward(s, x, mask):
        b, n, _ = x.shape
        q, k, v = (f(x).view(b, n, HEADS, H // HEADS).transpose(1, 2) for f in (s.query, s.key, s.value))
        a = torch.matmul(q, k.transpose(-1, -2)) / math.sqrt(H // HEADS) + mask
        a = torch.matmul(torch.softmax(a, -1), v).transpose(1, 2).reshape(b, n, H)
        x = s.norm1(x + s.drop(s.out(a)))
        return s.norm2(x + s.drop(s.down(F.gelu(s.up(x)))))
class Checker(nn.Module):
    """Labels: 0 supports, 1 refutes, 2 neutral."""
    def __init__(s, drop=0.1):
        super().__init__()
        s.words, s.positions, s.types = nn.Embedding(30522, H), nn.Embedding(512, H), nn.Embedding(2, H)
        s.norm, s.drop = nn.LayerNorm(H, eps=1e-12), nn.Dropout(drop)
        s.layers = nn.ModuleList(Layer(drop) for _ in range(LAYERS))
        s.head = nn.Sequential(nn.Linear(H * 2, H), nn.Tanh(), nn.Dropout(drop), nn.Linear(H, 3))
    def forward(s, input_ids, attention_mask, token_type_ids):
        n = input_ids.shape[1]
        x = s.drop(s.norm(s.words(input_ids) + s.positions(torch.arange(n, device=input_ids.device)) + s.types(token_type_ids)))
        mask = (1 - attention_mask[:, None, None, :].to(x.dtype)) * -1e4
        for l in s.layers: x = l(x, mask)
        m = attention_mask[..., None].to(x.dtype)
        return s.head(torch.cat([x[:, 0], (x * m).sum(1) / m.sum(1)], -1))
def load_base(model, path):
    g = onnx.load(path).graph
    w = {i.name: torch.tensor(numpy_helper.to_array(i).copy()) for i in g.initializer}
    with torch.no_grad():
        model.words.weight.copy_(w['embeddings.word_embeddings.weight']); model.positions.weight.copy_(w['embeddings.position_embeddings.weight']); model.types.weight.copy_(w['embeddings.token_type_embeddings.weight'])
        model.norm.weight.copy_(w['embeddings.LayerNorm.weight']); model.norm.bias.copy_(w['embeddings.LayerNorm.bias'])
        kernels = {n.output[0]: w[n.input[1]] for n in g.node if n.op_type == 'MatMul' and n.input[1] in w}
        adds = {}
        for n in g.node:
            if n.op_type == 'Add':
                b = [i for i in n.input if i in w and i.endswith('.bias')]; k = [i for i in n.input if i in kernels]
                if b and k: adds[b[0]] = kernels[k[0]]
        for i, l in enumerate(model.layers):
            p = f'encoder.layer.{i}.'
            for mod, name in ((l.query, 'attention.self.query'), (l.key, 'attention.self.key'), (l.value, 'attention.self.value'), (l.out, 'attention.output.dense'), (l.up, 'intermediate.dense'), (l.down, 'output.dense')):
                mod.bias.copy_(w[p + name + '.bias']); mod.weight.copy_(adds[p + name + '.bias'].T)
            for mod, name in ((l.norm1, 'attention.output.LayerNorm'), (l.norm2, 'output.LayerNorm')):
                mod.weight.copy_(w[p + name + '.weight']); mod.bias.copy_(w[p + name + '.bias'])
    return model
