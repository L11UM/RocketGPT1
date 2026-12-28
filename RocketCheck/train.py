"""Trains RocketCheck. See README.md for where the files come from.

RocketCheck 1:    python train.py --base minilm --health healthver/data --general vitaminc --out rocketcheck-1.pt
RocketCheck 1.1:  python train.py --base minilm --health healthver/data --general vitaminc --trials evidence-inference/annotations \\
                  --start rocketcheck-1.pt --rounds 2 --rate 4e-5 --general-examples 30000 --out trials.pt
                  python train.py --base minilm --health healthver/data --general vitaminc --trials evidence-inference/annotations \\
                  --written 16000 --start blended.pt --rounds 1 --rate 3e-5 --seed 2 --general-examples 24000 --out rocketcheck-1.1.pt
"""
import argparse, math, random, time
import numpy as np, torch, torch.nn.functional as F
from sklearn.metrics import f1_score
from data import Encoder, general, health
from findings import trials
from phrasing import written
from model import Checker, load_base


def batches(data, size, shuffle=False):
    order = list(range(len(data)))
    if shuffle:  # Similar lengths go together, in random order, so little time is spent on padding.
        random.shuffle(order)
        order = [i for s in range(0, len(order), size * 40) for i in sorted(order[s:s + size * 40], key=lambda i: len(data[i][0]))]
    else:
        order.sort(key=lambda i: len(data[i][0]))
    groups = [order[i:i + size] for i in range(0, len(order), size)]
    if shuffle:
        random.shuffle(groups)
    for group in groups:
        longest = max(len(data[i][0]) for i in group)
        ids = torch.zeros(len(group), longest, dtype=torch.long)
        mask, types = ids.clone(), ids.clone()
        for row, i in enumerate(group):
            n = len(data[i][0])
            ids[row, :n], types[row, :n], mask[row, :n] = torch.tensor(data[i][0]), torch.tensor(data[i][1]), 1
        yield group, ids, mask, types, torch.tensor([data[i][2] for i in group])


def predict(model, data):
    model.eval()
    out = torch.zeros(len(data), 3)
    with torch.no_grad():
        for group, ids, mask, types, _ in batches(data, 64):
            out[group] = torch.softmax(model(ids, mask, types), -1)
    return out.numpy()


def macro_f1(model, data):
    return f1_score([row[2] for row in data], predict(model, data).argmax(1), average='macro')


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('--base', required=True); args.add_argument('--health', required=True); args.add_argument('--general', required=True)
    args.add_argument('--out', default='rocketcheck-1.pt'); args.add_argument('--general-examples', type=int, default=90000)
    args.add_argument('--rounds', type=int, default=4); args.add_argument('--rate', type=float, default=7e-5); args.add_argument('--seed', type=int, default=1)
    args.add_argument('--trials', help='Evidence Inference annotations folder'); args.add_argument('--written', type=int, default=0, help='how many of our own example sentences to add'); args.add_argument('--start', help='a RocketCheck checkpoint to carry on from')
    o = args.parse_args()
    random.seed(o.seed); np.random.seed(o.seed); torch.manual_seed(o.seed)
    encode = Encoder(o.base)

    facts = general(o.general, 'train'); random.shuffle(facts)
    # The same number of each label, so the model does not lean toward "supports".
    pools = [[(*encode(c, e), y) for c, e, y in [f for f in facts if f[2] == label][:o.general_examples // 3]] for label in range(3)]
    studies = health(o.health, 'train'); study_rows = [(*encode(c, e), y) for c, e, y, _ in studies]
    check_health = [(*encode(c, e), y) for c, e, y, _ in health(o.health, 'dev')]
    held = general(o.general, 'dev'); random.Random(0).shuffle(held)
    check_general = [(*encode(c, e), y) for c, e, y in held[:2500]]

    tests = {'health': check_health, 'general': check_general}
    trial_rows = []
    if o.trials:
        trial_rows = [(*encode(c, e), y) for c, e, y in trials(o.trials, 'train', o.seed)]; random.shuffle(trial_rows)
        held = trials(o.trials, 'dev'); random.Random(0).shuffle(held)
        tests['trials'] = [(*encode(c, e), y) for c, e, y in held[:2500]]

    if o.written:
        trial_rows += [(*encode(c, e), y) for c, e, y in written('train', o.written, o.seed)]; random.shuffle(trial_rows)
        tests['written'] = [(*encode(c, e), y) for c, e, y in written('dev', 1500)]

    model = Checker()
    if o.start: model.load_state_dict(torch.load(o.start))
    else: load_base(model, f'{o.base}/model.onnx')
    is_head = lambda name: name.startswith('head')
    optimizer = torch.optim.AdamW([
        {'params': [p for n, p in model.named_parameters() if is_head(n)], 'lr': o.rate * 5},
        {'params': [p for n, p in model.named_parameters() if not is_head(n)], 'lr': o.rate}], weight_decay=0.01)
    rates = [group['lr'] for group in optimizer.param_groups]
    unrelated = len(study_rows) // 8
    total = o.rounds * math.ceil(((o.general_examples + len(trial_rows)) // o.rounds + len(study_rows) + unrelated * 2) / 32)
    step = best = 0; began = time.time()
    for turn in range(o.rounds):
        rows = study_rows + [r for pool in pools for r in pool[turn * len(pool) // o.rounds:(turn + 1) * len(pool) // o.rounds]]
        rows += trial_rows[turn * len(trial_rows) // o.rounds:(turn + 1) * len(trial_rows) // o.rounds]
        # Evidence about something else: the model must learn to call it neutral.
        added = 0
        while added < unrelated:
            a, b = random.choice(studies), random.choice(studies)
            if a[3] != b[3]: rows.append((*encode(a[0], b[1]), 2)); added += 1
        for _ in range(unrelated): rows.append((*encode(random.choice(facts)[0], random.choice(facts)[1]), 2))
        model.train()
        for _, ids, mask, types, labels in batches(rows, 32, True):
            scale = min(step / (total * 0.05), 1) * max(0, (total - step) / total)
            for group, rate in zip(optimizer.param_groups, rates): group['lr'] = rate * scale
            loss = F.cross_entropy(model(ids, mask, types), labels, label_smoothing=0.05)
            optimizer.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0); optimizer.step(); step += 1
            if step % 200 == 0: print(f'{step}/{total} loss {loss.item():.3f} {time.time() - began:.0f}s', flush=True)
        scores = {name: macro_f1(model, rows) for name, rows in tests.items()}
        print(f'round {turn + 1}: validation macro F1', {name: round(float(score), 3) for name, score in scores.items()}, flush=True)
        if np.mean(list(scores.values())) > best:
            best = np.mean(list(scores.values())); torch.save(model.state_dict(), o.out)
