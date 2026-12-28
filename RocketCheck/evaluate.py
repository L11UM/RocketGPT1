"""Scores RocketCheck, either the checkpoint (.pt) or the 8-bit file the site uses (.onnx).

python evaluate.py assets/rocketcheck/rocketcheck-1.1.onnx --base minilm --health healthver/data --general vitaminc [--studies pubmedqa] [--wice wice] [--test]

The two thresholds are chosen on validation data only. --test then scores the held-out data with them.
"""
import argparse, json, random, re
import numpy as np
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score
from data import Encoder, general, health, health_abstracts
from findings import abstracts, passages

LEAD = 0.2  # How far "disputes" must be ahead of "supports". RocketCheck 1 used 0.


def load(path):
    if path.endswith('.pt'):
        import torch
        from model import Checker
        from train import predict
        model = Checker(0); model.load_state_dict(torch.load(path))
        return lambda rows: predict(model, rows)
    import onnxruntime
    session = onnxruntime.InferenceSession(path)
    def run(rows):  # One at a time, exactly as the site does it.
        out = []
        for ids, types, _ in rows:
            ids = np.array([ids], dtype=np.int64)
            out.append(session.run(None, {'input_ids': ids, 'attention_mask': np.ones_like(ids), 'token_type_ids': np.array([types], dtype=np.int64)})[0][0])
        return np.array(out)
    return run


def decide(scores, supports, refutes, lead=LEAD):
    s, r = scores[:, 0].max(), scores[:, 1].max()
    return 0 if s >= supports and s >= r else 1 if r >= refutes and r - s >= lead else 2


def report(truth, guess):
    truth, guess = np.array(truth), np.array(guess)
    right = lambda label: float(((guess == label) & (truth == label)).sum())
    percent = lambda value: round(100 * float(value), 1)
    return {'n': len(truth), 'accuracy': percent(accuracy_score(truth, guess)), 'macro_f1': percent(f1_score(truth, guess, average='macro')),
            'supported_or_not': percent(balanced_accuracy_score(truth == 0, guess == 0)),
            'right_when_it_says_supports': percent(right(0) / max(1, (guess == 0).sum())), 'right_when_it_says_refutes': percent(right(1) / max(1, (guess == 1).sum())),
            'finds_supports': percent(right(0) / max(1, (truth == 0).sum())), 'finds_refutes': percent(right(1) / max(1, (truth == 1).sum())),
            'table': confusion_matrix(truth, guess, labels=[0, 1, 2]).tolist()}


if __name__ == '__main__':
    args = argparse.ArgumentParser(); args.add_argument('model')
    args.add_argument('--base', required=True); args.add_argument('--health', required=True); args.add_argument('--general', required=True)
    args.add_argument('--wice'); args.add_argument('--studies', help='PubMedQA folder'); args.add_argument('--test', action='store_true')
    o = args.parse_args(); encode, run = Encoder(o.base), load(o.model)

    def grouped(groups):
        scores = run([(*encode(claim, passage), 0) for claim, passages, _ in groups for passage in passages])
        at, out = 0, []
        for _, passages, _ in groups:
            out.append(scores[at:at + len(passages)]); at += len(passages)
        return out

    def facts(split, count):
        rows = general(o.general, split); random.Random(0).shuffle(rows)
        return [(claim, [evidence], label) for claim, evidence, label in rows[:count]]

    validation = [health_abstracts(o.health, 'dev'), facts('dev', 400)]
    scored = [(grouped(groups), [label for *_, label in groups]) for groups in validation]
    quality = lambda s, r: np.mean([f1_score(truth, [decide(p, s, r) for p in scores], average='macro') for scores, truth in scored])
    options = [(quality(s / 100, r / 100), s / 100, r / 100) for s in range(40, 95, 5) for r in range(40, 95, 5)]
    _, supports, refutes = max(options)
    print('thresholds', supports, refutes)
    judge = lambda groups: report([label for *_, label in groups], [decide(p, supports, refutes) for p in grouped(groups)])
    for name, groups in zip(('health papers', 'general facts'), validation): print('validation,', name, judge(groups))
    if o.test:
        print('TEST, health passages', judge([(c, [e], y) for c, e, y, _ in health(o.health, 'test')]))
        print('TEST, health papers', judge(health_abstracts(o.health, 'test')))
        print('TEST, general facts', judge(facts('test', 3000)))
    if o.studies:
        for name, rows in zip(('validation, whole abstracts', 'TEST, whole abstracts (PubMedQA)'), abstracts(o.studies)):
            if o.test or name.startswith('validation'):
                print(name, judge([(claim, passages(claim, text), label) for claim, text, label in rows if passages(claim, text)]))
    if o.test and o.wice:
        with open(f'{o.wice}/code_and_resources/entailment_inputs/oracle_chunks/subclaim/test.jsonl', encoding='utf-8') as lines: rows = [json.loads(line) for line in lines]
        random.Random(0).shuffle(rows)
        def windows(evidence):
            parts = [re.sub(r'\s+', ' ', part) for part in evidence if len(part) > 12]
            return [' '.join(parts[i:i + 2]) for i in range(max(1, len(parts) - 1))][:40]
        groups = [(row['claim'], windows(row['evidence']), 0 if row['label'] == 'supported' else 2) for row in rows[:400]]
        guess = [decide(p, supports, refutes) == 0 for p in grouped(groups)]
        print('TEST, unseen kind of data (WiCE), supported or not', round(100 * balanced_accuracy_score([y == 0 for *_, y in groups], guess), 1))
