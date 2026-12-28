"""Tests RocketCheck at its job on the site: questioning points in an answer against the papers they cite.

python points.py assets/rocketcheck/rocketcheck-1.onnx --base minilm --studies pubmedqa

A study's own first conclusion is a correct point. The same sentence matched with another study's abstract is a wrong citation.
The first half of the studies chose the cutoffs in rocketcheck-core.mjs, and the second half confirms them.
"""
import argparse, json, random, re
from data import Encoder
from evaluate import load
from findings import passages


def question(scores, supports, refutes, lead):
    s, r = scores[:, 0].max(), scores[:, 1].max()
    return 'opposite' if r >= refutes and r - s >= lead else 'missing' if s < supports else ''


if __name__ == '__main__':
    args = argparse.ArgumentParser(); args.add_argument('model'); args.add_argument('--base', required=True); args.add_argument('--studies', required=True)
    o = args.parse_args(); encode, run = Encoder(o.base), load(o.model)
    with open(f'{o.studies}/data/ori_pqal.json', encoding='utf-8') as file: rows = json.load(file)
    pairs = [(re.split(r'(?<=[.!?])\s+(?=[A-Z])', r['LONG_ANSWER'])[0], ' '.join(r['CONTEXTS'])) for _, r in sorted(rows.items())]
    pairs = [(point, text) for point, text in pairs if 8 <= len(point.split()) <= 45]
    random.Random(4).shuffle(pairs); pairs = pairs[:350]
    wrong = [(point, pairs[(at + 7) % len(pairs)][1]) for at, (point, _) in enumerate(pairs)]

    def scores(items):
        out = []
        for point, text in items: out.append(run([(*encode(point, part), 0) for part in passages(point, text)]))
        return out

    right, other = scores(pairs), scores(wrong)
    for name, cutoffs in (('old cutoffs', (0.4, 0.4, 0)), ('cutoffs in use', (0.2, 0.7, 0.5))):
        for half, part in (('chosen on', slice(0, 175)), ('confirmed on', slice(175, 350))):
            a, b = [[question(s, *cutoffs) for s in group[part]] for group in (right, other)]
            print(f'{name}, {half}: {sum(map(bool, a))} correct points questioned ({a.count("opposite")} as the opposite), {sum(map(bool, b))} wrong papers caught, of 175 each')
