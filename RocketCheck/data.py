"""Loads the two public datasets RocketCheck learns from, and builds its token pairs."""
import json, random
import pandas as pd
from tokenizers import Tokenizer

MAX_TOKENS = 224
HEALTH_LABELS = {'Supports': 0, 'Refutes': 1, 'Neutral': 2}
GENERAL_LABELS = {'SUPPORTS': 0, 'REFUTES': 1, 'NOT ENOUGH INFO': 2}


class Encoder:
    def __init__(self, base):
        self.tokenizer = Tokenizer.from_file(f'{base}/tokenizer.json')
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()

    def __call__(self, claim, evidence):
        pair = self.tokenizer.encode(claim.strip(), evidence.strip())
        return pair.ids[:MAX_TOKENS], pair.type_ids[:MAX_TOKENS]


def health(folder, split):
    """HealthVer: (claim, evidence, label, topic)."""
    table = pd.read_csv(f'{folder}/healthver_{split}.csv')
    return [(c, e, HEALTH_LABELS[l], t) for c, e, l, t in zip(table.claim, table.evidence, table.label, table.topic_ip)]


def general(folder, split):
    """VitaminC: (claim, evidence, label)."""
    tidy = lambda text: text.replace('-LRB-', '(').replace('-RRB-', ')')
    with open(f'{folder}/{split}.jsonl', encoding='utf-8') as lines:
        rows = map(json.loads, lines)
        return [(tidy(r['claim']), tidy(r['evidence']), GENERAL_LABELS[r['label']]) for r in rows if 5 <= len(r['evidence'].split()) <= 110]


def health_abstracts(folder, split, seed=0):
    """Closer to real use: the deciding passage is hidden among neutral passages found for the same claim."""
    chance, groups = random.Random(seed), []
    for claim, group in pd.read_csv(f'{folder}/healthver_{split}.csv').groupby('claim'):
        neutral = list(group[group.label == 'Neutral'].evidence)
        for _, row in group[group.label != 'Neutral'].iterrows():
            if len(neutral) >= 2:
                passages = chance.sample(neutral, min(3, len(neutral))) + [row.evidence]
                chance.shuffle(passages)
                groups.append((claim, passages, HEALTH_LABELS[row.label]))
        if len(neutral) >= 4:
            groups.append((claim, chance.sample(neutral, 4), 2))
    return groups
