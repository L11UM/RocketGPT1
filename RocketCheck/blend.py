"""Averages two checkpoints with the same shape: python blend.py old.pt new.pt out.pt [share of the new one, 0.8 by default]"""
import sys
import torch

old, new = torch.load(sys.argv[1]), torch.load(sys.argv[2])
share = float(sys.argv[4]) if len(sys.argv) > 4 else 0.8
torch.save({name: old[name] * (1 - share) + new[name] * share for name in old}, sys.argv[3])
