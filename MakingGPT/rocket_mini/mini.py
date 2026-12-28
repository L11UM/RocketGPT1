"""Rocket Mini: trains a small open model to chat, answer from sources, cite them, and say when they don't have the answer.

Made for a free Google Colab GPU. Run the notebook next to this file, or each step by hand:

    python mini.py data      build the training and test sets from openly licensed, human-written conversations
    python mini.py train     fine-tune with LoRA, within a time limit
    python mini.py compare   score the trained model against the original on questions neither was trained on
    python mini.py export    write one small file that runs in a browser

Every step reads and writes the folder given by --out.
"""
import argparse, hashlib, json, math, os, random, re, subprocess, sys, time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYSTEM = ('You are Rocket Mini, a small AI model from RocketGPT. Be clear, useful and brief. If you are not sure, say so. '
          'When you are given numbered sources, answer only from them and put the source number, like [1], after what it supports. '
          'If the sources do not contain the answer, say that they do not.')
NO_ANSWER = "The sources don't say."
SIZES = {'grounded': 2400, 'unanswerable': 450, 'chat': 2600, 'writing': 700}
TESTS = {'grounded': 120, 'unanswerable': 60, 'chat': 40}


# ---------- Data ----------

def tidy(text):
    return re.sub(r'\[\d+\]', '', re.sub(r'[ \t]+', ' ', text or '')).strip()


def shares_words(a, b):
    words = lambda text: {w[:6] for w in re.findall(r'[a-z0-9]{4,}', text.lower())}
    first = words(a)
    return len(first & words(b)) / max(1, len(first))


def with_sources(question, passages):
    return 'Sources:\n' + '\n\n'.join(f'[{i}] {p}' for i, p in enumerate(passages, 1)) + f'\n\nQuestion: {question}'


def grounded(rows, chance):
    """Dolly questions that came with a passage, mixed with passages about other things."""
    usable = [r for r in rows if r['category'] in ('closed_qa', 'information_extraction', 'summarization')
              and 40 <= len(tidy(r['context']).split()) <= 260 and 3 <= len(r['response'].split()) <= 180
              and shares_words(r['response'], r['context'] + ' ' + r['instruction']) >= 0.6]
    chance.shuffle(usable)
    out = []
    for index, row in enumerate(usable):
        question, right = tidy(row['instruction']), tidy(row['context'])
        others = [tidy(o['context']) for o in chance.sample(usable, 6) if o is not row and shares_words(question, o['context']) < 0.4][:2]
        # About one in six gets no useful passage, so the model learns to say so instead of making something up.
        if index % 6 == 5 and others and row['category'] != 'summarization':
            out.append({'kind': 'unanswerable', 'user': with_sources(question, others), 'reply': NO_ANSWER})
            continue
        passages = others[:chance.choice([0, 1, 1, 2])] + [right]
        chance.shuffle(passages)
        reply = tidy(row['response'])
        end = re.search(r'[.!?]$', reply)
        cite = f' [{passages.index(right) + 1}]'
        out.append({'kind': 'grounded', 'user': with_sources(question, passages), 'right': passages.index(right) + 1,
                    'reply': reply[:-1] + cite + reply[-1] if end else reply + cite})
    return out


def writing(rows, chance):
    usable = [r for r in rows if r['category'] in ('creative_writing', 'brainstorming', 'general_qa') and not tidy(r['context']) and 25 <= len(r['response'].split()) <= 260]
    chance.shuffle(usable)
    return [{'kind': 'writing', 'user': tidy(r['instruction']), 'reply': r['response'].strip()} for r in usable]


def conversations(messages, chance):
    """The replies people ranked best in OpenAssistant, with the conversation that led to them."""
    by_id = {m['message_id']: m for m in messages}
    out = []
    unwanted = re.compile(r'open ?assistant|language model|laion|as an ai|chatgpt|openai', re.I)
    for m in messages:
        if (m['role'] != 'assistant' or m['lang'] != 'en' or m['rank'] != 0 or m['deleted'] or not m['review_result'] or m['synthetic']
                or not 8 <= len(m['text'].split()) <= 320 or unwanted.search(m['text'])):
            continue
        labels = dict(zip(m['labels']['name'], m['labels']['value'])) if m['labels'] else {}
        if labels.get('quality', 0) < 0.6 or max(labels.get(k, 0) for k in ('spam', 'fails_task', 'pii', 'not_appropriate', 'hate_speech', 'sexual_content')) > 0.2:
            continue
        path, at = [], by_id.get(m['parent_id'])
        while at:
            path.append(at)
            at = by_id.get(at['parent_id'])
        path.reverse()
        if not path or path[0]['parent_id'] or any(unwanted.search(p['text']) for p in path) or sum(len(p['text'].split()) for p in path) > 600:
            continue
        out.append({'kind': 'chat', 'tree': m['message_tree_id'], 'reply': m['text'].strip(),
                    'history': [{'role': 'user' if p['role'] == 'prompter' else 'assistant', 'content': p['text'].strip()} for p in path]})
    chance.shuffle(out)
    return out


def team_examples(folder):
    """Conversations the RocketGPT team wrote or approved. They count three times, because they define how Rocket sounds."""
    out = []
    for name in ('train.jsonl', 'team.jsonl'):
        path = Path(folder) / name
        if path.exists():
            for line in path.read_text(encoding='utf-8').splitlines():
                messages = json.loads(line)['messages']
                out.append({'kind': 'team', 'messages': messages if messages[0]['role'] == 'system' else [{'role': 'system', 'content': SYSTEM}] + messages})
    return out


def as_messages(example):
    if 'messages' in example:
        return example['messages']
    history = example.get('history') or [{'role': 'user', 'content': example['user']}]
    return [{'role': 'system', 'content': SYSTEM}, *history, {'role': 'assistant', 'content': example['reply']}]


def in_test(example):
    """Splits by question, not by reply, so a test question never appears in training in any form."""
    key = example.get('tree') or (example['user'].split('\n\nQuestion: ')[-1] if 'user' in example else json.dumps(example['messages']))
    return int(hashlib.sha256(key.strip().lower().encode()).hexdigest(), 16) % 100 < 6


def build(dolly, oasst, team, seed=7):
    chance = random.Random(seed)
    found = defaultdict(list)
    for example in grounded(dolly, chance) + writing(dolly, chance) + conversations(oasst, chance):
        found[example['kind']].append(example)
    train, test, trees = [], [], Counter()
    for kind, examples in found.items():
        held = [e for e in examples if in_test(e)]
        test += held[:TESTS.get(kind, 0)]
        kept = []
        for e in examples:
            if in_test(e): continue
            if e.get('tree'):  # No single conversation should dominate.
                if trees[e['tree']] >= 2: continue
                trees[e['tree']] += 1
            kept.append(e)
        train += kept[:SIZES[kind]]
    train += [e for e in team for _ in range(3)]
    chance.shuffle(train)
    return [{'kind': e['kind'], 'messages': as_messages(e)} for e in train], [{**{k: e[k] for k in ('kind', 'right') if k in e}, 'messages': as_messages(e)} for e in test]


def write_lines(path, rows):
    with open(path, 'w', encoding='utf-8') as file:
        for row in rows: file.write(json.dumps(row, ensure_ascii=False) + '\n')


def read_lines(path):
    with open(path, encoding='utf-8') as file: return [json.loads(line) for line in file]


def step_data(o):
    from datasets import load_dataset
    train, test = build(list(load_dataset('databricks/databricks-dolly-15k', split='train')), list(load_dataset('OpenAssistant/oasst2', split='train')), team_examples(HERE.parent / 'data'))
    write_lines(o.out / 'train.jsonl', train)
    write_lines(o.out / 'test.jsonl', test)
    print('Training examples:', dict(Counter(r['kind'] for r in train)))
    print('Test questions, never trained on:', dict(Counter(r['kind'] for r in test)))


# ---------- Model ----------

def load_model(name, dtype):
    from transformers import AutoModelForCausalLM, AutoTokenizer
    import torch
    # Loading straight onto the GPU keeps a free session's small memory from filling up.
    where = {'': 0} if torch.cuda.is_available() else None
    return AutoModelForCausalLM.from_pretrained(name, dtype=dtype, device_map=where), AutoTokenizer.from_pretrained(name)


def prompt_ids(tokenizer, messages):
    text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    return tokenizer(text, add_special_tokens=False)['input_ids']


def encode(tokenizer, messages, limit):
    """Only the final reply is learned. Everything before it is context."""
    prompt = prompt_ids(tokenizer, messages[:-1])
    reply = tokenizer(messages[-1]['content'].strip() + tokenizer.eos_token + '\n', add_special_tokens=False)['input_ids']
    if len(prompt) + len(reply) > limit: return None
    return {'input_ids': prompt + reply, 'labels': [-100] * len(prompt) + reply}


def pad(tokenizer, rows, device):
    import torch
    longest = max(len(r['input_ids']) for r in rows)
    fill = lambda key, value: torch.tensor([r[key] + [value] * (longest - len(r[key])) for r in rows], device=device)
    mask = torch.tensor([[1] * len(r['input_ids']) + [0] * (longest - len(r['input_ids'])) for r in rows], device=device)
    return {'input_ids': fill('input_ids', tokenizer.pad_token_id), 'attention_mask': mask, 'labels': fill('labels', -100)}


def step_train(o):
    import torch
    from peft import LoraConfig, get_peft_model
    torch.manual_seed(o.seed)
    chance = random.Random(o.seed)
    native = torch.cuda.is_available() and torch.cuda.is_bf16_supported(including_emulation=False)
    choices = [torch.bfloat16] if native else [torch.float16, torch.float32] if torch.cuda.is_available() else [torch.float32]
    for dtype in choices:  # Free T4 GPUs lack bfloat16, and some models overflow in float16, so try it before relying on it.
        model, tokenizer = load_model(o.model, dtype)
        rows = [r for r in (encode(tokenizer, e['messages'], o.max_tokens) for e in read_lines(o.out / 'train.jsonl')) if r]
        with torch.no_grad(): loss = model(**pad(tokenizer, sorted(rows[:40], key=lambda r: -len(r['input_ids']))[:2], model.device)).loss.item()
        if math.isfinite(loss): break
        print(f'{dtype} overflowed on this GPU, trying the next option.')
        del model; torch.cuda.empty_cache()
    else:
        sys.exit('This model gives invalid numbers on this GPU. Try another --model.')
    print(f'{len(rows)} examples fit. Number format: {dtype}. Starting loss: {loss:.3f}')

    model.config.use_cache = False
    getattr(model, 'activation_checkpointing_enable', model.gradient_checkpointing_enable)()
    model.enable_input_require_grads()
    # Only the language layers, and only the common projections, are adjusted.
    wanted = {'q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj', 'out_proj', 'in_proj_qkv', 'in_proj_z'}
    present = sorted({name.split('.')[-1] for name, part in model.named_modules() if isinstance(part, torch.nn.Linear)} & wanted)
    model = get_peft_model(model, LoraConfig(r=o.rank, lora_alpha=o.rank * 2, lora_dropout=0.0, target_modules=present, task_type='CAUSAL_LM'))
    learned = [p for p in model.parameters() if p.requires_grad]
    for p in learned: p.data = p.data.float()
    model.print_trainable_parameters()

    optimizer = torch.optim.AdamW(learned, lr=o.rate, weight_decay=0.01)
    scaler = torch.amp.GradScaler('cuda', enabled=dtype == torch.float16)
    per_step = o.batch * o.gather
    planned = max(1, len(rows) * o.rounds // per_step)
    began, done, losses, at = time.time(), 0, [], 0
    order = list(range(len(rows))); chance.shuffle(order)
    seconds = o.hours * 3600
    adapter = o.out / 'adapter'
    model.train()
    while done < planned:
        # The rate falls to zero by the end of the plan or of the time limit, whichever comes first.
        progress = max(done / planned, (time.time() - began) / seconds)
        if progress >= 1: break
        for group in optimizer.param_groups: group['lr'] = o.rate * min(1, (done + 1) / 20) * 0.5 * (1 + math.cos(math.pi * progress))
        for _ in range(o.gather):
            if at + o.batch > len(order): chance.shuffle(order); at = 0
            batch = pad(tokenizer, [rows[i] for i in order[at:at + o.batch]], model.device); at += o.batch
            with torch.autocast('cuda', dtype=dtype, enabled=dtype != torch.float32): loss = model(**batch).loss / o.gather
            scaler.scale(loss).backward()
            losses.append(loss.item() * o.gather)
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(learned, 1.0)
        scaler.step(optimizer); scaler.update(); optimizer.zero_grad()
        done += 1
        if done % 10 == 0 or done == 1:
            recent = losses[-10 * o.gather:]
            spent = time.time() - began
            print(f'step {done} of about {max(done, min(planned, round(done * seconds / spent)))}  loss {sum(recent) / len(recent):.3f}  {spent / 60:.0f} of up to {o.hours * 60:.0f} min', flush=True)
        if done % 100 == 0: model.save_pretrained(adapter)
    model.save_pretrained(adapter); tokenizer.save_pretrained(adapter)
    (o.out / 'run.json').write_text(json.dumps({'model': o.model, 'steps': done, 'planned': planned, 'examples': len(rows), 'rank': o.rank, 'rate': o.rate,
        'minutes': round((time.time() - began) / 60, 1), 'format': str(dtype)}, indent=2))
    print('Saved the trained adapter.' + ('' if done >= planned else ' The time limit came first, which is fine.'))


# ---------- Comparison ----------

def says_no_answer(text):
    return bool(re.search(r"(sources?|passages?|text|information|context)\b[^.]{0,60}\b(do(es)?n['’]?t|do(es)? not|did not|didn['’]t|no|not|cannot|never)\b|\b(not|no)\b[^.]{0,40}\b(mention|provid|contain|includ|stat|specif|information)", text, re.I))


def overlap(reply, truth):
    words = lambda text: Counter(re.findall(r'[a-z0-9]+', re.sub(r'\[\d+\]', '', text.lower())))
    a, b = words(reply), words(truth)
    same = sum((a & b).values())
    return 2 * same / max(1, sum(a.values()) + sum(b.values()))


def grade(tests, replies):
    pick = lambda kind: [(t, r) for t, r in zip(tests, replies) if t['kind'] == kind]
    share = lambda values: round(100 * sum(values) / max(1, len(values)), 1)
    known, unknown = pick('grounded'), pick('unanswerable')
    return {
        'cites the right source': share([re.findall(r'\[(\d+)\]', r) != [] and set(re.findall(r'\[(\d+)\]', r)) == {str(t['right'])} for t, r in known]),
        'matches the human answer': share([overlap(r, t['messages'][-1]['content']) for t, r in known]),
        'admits when the sources lack the answer': share([says_no_answer(r) for _, r in unknown]),
        'answers when the sources have it': share([not says_no_answer(r) for _, r in known]),
    }


def generate(model, tokenizer, tests, size=8, longest=320):
    import torch
    model.eval()
    prompts = [prompt_ids(tokenizer, t['messages'][:-1]) for t in tests]
    replies = [''] * len(tests)
    order = sorted(range(len(tests)), key=lambda i: len(prompts[i]))
    stop = [i for i in {tokenizer.eos_token_id, tokenizer.convert_tokens_to_ids('<|endoftext|>')} if i is not None]
    for start in range(0, len(order), size):
        group = order[start:start + size]
        width = max(len(prompts[i]) for i in group)
        ids = torch.tensor([[tokenizer.pad_token_id] * (width - len(prompts[i])) + prompts[i] for i in group], device=model.device)
        mask = torch.tensor([[0] * (width - len(prompts[i])) + [1] * len(prompts[i]) for i in group], device=model.device)
        with torch.no_grad(): out = model.generate(input_ids=ids, attention_mask=mask, max_new_tokens=longest, do_sample=False, use_cache=True, eos_token_id=stop, pad_token_id=tokenizer.pad_token_id)
        for i, row in zip(group, out): replies[i] = tokenizer.decode(row[width:], skip_special_tokens=True).strip()
        print(f'{min(start + size, len(order))}/{len(order)}', end=' ', flush=True)
    print()
    return replies


def verdict(before, after):
    better = sum(after[k] - before[k] for k in before) / len(before)
    worse = [k for k in before if after[k] < before[k] - 5]
    if better >= 3 and not worse: return True, f'Better: up {better:.1f} points on average, and nothing dropped by more than 5.'
    if worse: return False, f'Not ready: it got worse at "{worse[0]}".'
    return False, f'No clear gain ({better:+.1f} points on average). Add more team examples, or train longer.'


def step_compare(o):
    import torch
    from peft import PeftModel
    info = json.loads((o.out / 'run.json').read_text())
    dtype = getattr(torch, info['format'].split('.')[-1])
    model, tokenizer = load_model(info['model'], dtype)
    model = PeftModel.from_pretrained(model, o.out / 'adapter')
    tests = read_lines(o.out / 'test.jsonl')
    if o.limit: tests = random.Random(1).sample(tests, min(o.limit, len(tests)))
    print('Rocket Mini:'); mine = generate(model, tokenizer, tests)
    print('Original model:')
    with model.disable_adapter(): original = generate(model, tokenizer, tests)
    before, after = grade(tests, original), grade(tests, mine)
    good, words = verdict(before, after)
    width = max(map(len, before))
    print(f'\n{"":{width}}  original  Rocket Mini')
    for key in before: print(f'{key:{width}}  {before[key]:7.1f}%  {after[key]:10.1f}%')
    print('\n' + words)
    (o.out / 'scores.json').write_text(json.dumps({'original': before, 'rocket_mini': after, 'ship': good, 'summary': words, 'questions': len(tests), **info}, indent=2))
    # A blind reading test: numbers can't tell which chat reply a person would prefer.
    chance, sheet, key = random.Random(3), ['# Which reply is better, A or B?\n\nMark your picks before opening blind_key.json.\n'], {}
    chats = [i for i, t in enumerate(tests) if t['kind'] == 'chat'][:30]
    for number, i in enumerate(chats, 1):
        pair = [('original', original[i]), ('rocket_mini', mine[i])]; chance.shuffle(pair)
        key[number] = {'A': pair[0][0], 'B': pair[1][0]}
        sheet.append(f'## {number}\n\n**Asked:** {tests[i]["messages"][-2]["content"]}\n\n**A:** {pair[0][1]}\n\n**B:** {pair[1][1]}\n')
    (o.out / 'blind_test.md').write_text('\n'.join(sheet), encoding='utf-8')
    (o.out / 'blind_key.json').write_text(json.dumps(key, indent=2))


# ---------- Export ----------

def run(*command, **more):
    print('$', ' '.join(map(str, command)), flush=True)
    subprocess.run([str(c) for c in command], check=True, **more)


def step_export(o):
    import torch
    from peft import PeftModel
    info = json.loads((o.out / 'run.json').read_text())
    model, tokenizer = load_model(info['model'], torch.float16)
    merged = o.out / 'merged'
    PeftModel.from_pretrained(model, o.out / 'adapter').merge_and_unload().save_pretrained(merged)
    # Trained to answer directly, so apps should not switch on a hidden "thinking" step by default.
    if 'set enable_thinking' not in tokenizer.chat_template:
        tokenizer.chat_template = '{%- if enable_thinking is not defined %}{%- set enable_thinking = false %}{%- endif %}\n' + tokenizer.chat_template
    tokenizer.save_pretrained(merged)
    tools = o.tools or o.out / 'llama.cpp'
    if not Path(tools).exists():
        run('git', 'init', '-q', tools)
        run('git', '-C', tools, 'fetch', '-q', '--depth', '1', 'https://github.com/ggml-org/llama.cpp', o.tools_commit)
        run('git', '-C', tools, 'checkout', '-q', 'FETCH_HEAD')
    full, small = o.out / 'rocket-mini-f16.gguf', o.out / 'rocket-mini-q4_k_m.gguf'
    run(sys.executable, Path(tools) / 'convert_hf_to_gguf.py', merged, '--outfile', full, '--outtype', 'f16')
    build = Path(tools) / 'build'
    if not (build / 'bin' / 'llama-quantize').exists():
        run('cmake', '-S', tools, '-B', build, '-DCMAKE_BUILD_TYPE=Release', '-DLLAMA_CURL=OFF', '-DLLAMA_BUILD_TESTS=OFF', '-DLLAMA_BUILD_SERVER=OFF')
        run('cmake', '--build', build, '--target', 'llama-quantize', '-j', os.cpu_count())
    run(build / 'bin' / 'llama-quantize', full, small, 'Q4_K_M')
    full.unlink()
    # Ollama reads the chat format from the model file. This adds Rocket Mini's instructions and steadier settings.
    (o.out / 'Modelfile').write_text(f'FROM ./{small.name}\nSYSTEM """{SYSTEM}"""\nPARAMETER temperature 0.4\nPARAMETER num_ctx 8192\n', encoding='utf-8')
    print(f'{small.name}: {small.stat().st_size / 1e6:.0f} MB')


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument('step', choices=['data', 'train', 'compare', 'export'])
    args.add_argument('--out', type=Path, default=Path('rocket-mini'))
    args.add_argument('--model', default='Qwen/Qwen3.5-2B')
    args.add_argument('--hours', type=float, default=1.5, help='training stops here, so a free session does not run out')
    args.add_argument('--rounds', type=int, default=2)
    args.add_argument('--rate', type=float, default=1e-4)
    args.add_argument('--rank', type=int, default=16)
    args.add_argument('--batch', type=int, default=2)
    args.add_argument('--gather', type=int, default=8)
    args.add_argument('--max-tokens', type=int, default=1280)
    args.add_argument('--limit', type=int, default=0, help='compare on only this many questions')
    args.add_argument('--seed', type=int, default=7)
    args.add_argument('--tools', type=Path, help='an existing llama.cpp folder')
    args.add_argument('--tools-commit', default='7635c1fd4ea1183536bbefe7bf1f2d5aafafdad9')
    options = args.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    {'data': step_data, 'train': step_train, 'compare': step_compare, 'export': step_export}[options.step](options)
