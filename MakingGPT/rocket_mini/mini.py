"""Rocket Mini: trains a small open model to chat, answer from sources, cite them, and say when they don't have the answer.

Made for free Kaggle and Google Colab GPUs. Run the notebook next to this file, or each step by hand:

    python mini.py data      build the training and test sets from openly licensed, human-written examples
    python mini.py practice  let the model try each question several times, and keep the answers that prove right
    python mini.py train     fine-tune with LoRA on those answers and the human ones, within a time limit
    python mini.py compare   score the trained model against the original on questions neither was trained on
    python mini.py export    write one small file that runs in a browser

Every step reads and writes the folder given by --out. With two GPUs, start practice, train and compare with
"torchrun --nproc_per_node=2 mini.py ..." and they share the work.
"""
import argparse, hashlib, json, math, os, random, re, subprocess, sys, time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SYSTEM = ('You are Rocket Mini, a small AI model from RocketGPT. Be clear, useful and brief. If you are not sure, say so. '
          'When you are given numbered sources, answer only from them and put the source number, like [1], after what it supports. '
          'If the sources do not contain the answer, say that they do not.')
NO_ANSWER = "The sources don't say."
SIZES = {'grounded': 3500, 'facts': 6000, 'unanswerable': 2800, 'math': 4000, 'chat': 5000, 'writing': 2500}
TESTS = {'grounded': 120, 'facts': 100, 'unanswerable': 100, 'math': 100, 'chat': 40}
MATH = '\n\nWork it out step by step, then give the final number on the last line.'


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


def wikipedia(rows, chance, count):
    """SQuAD 2.0: questions about a paragraph, a third of them written so the paragraph looks right but has no answer."""
    rows = [r for r in chance.sample(rows, min(len(rows), count * 3)) if 40 <= len(r['context'].split()) <= 240]
    out = []
    for row in rows[:count]:
        question, right = tidy(row['question']), tidy(row['context'])
        others = [tidy(o['context']) for o in chance.sample(rows, 4) if o['title'] != row['title']][:chance.choice([0, 1, 2])]
        passages = others + [right]
        chance.shuffle(passages)
        user, spans = with_sources(question, passages), sorted(set(row['answers']['text']), key=len)
        if not spans: out.append({'kind': 'unanswerable', 'user': user, 'reply': NO_ANSWER}); continue
        place = passages.index(right) + 1
        answer = spans[-1].strip().rstrip('.')
        out.append({'kind': 'facts', 'user': user, 'right': place, 'spans': spans, 'reply': f'{answer[:1].upper()}{answer[1:]} [{place}].'})
    return out


def math_problems(rows, chance):
    """GSM8K: school math word problems."""
    out = []
    for row in rows:
        steps, number = re.sub(r'<<[^>]*>>', '', row['answer']).split('####')
        number = number.strip().replace(',', '')
        out.append({'kind': 'math', 'user': tidy(row['question']) + MATH, 'number': number, 'reply': f'{steps.strip()}\n\n{number}'})
    chance.shuffle(out)
    return out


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


def about_us(folder):
    """What RocketGPT says about itself, in its own words. Each question has several wordings, and one of them is kept for the test."""
    path = Path(folder) / 'about.jsonl'
    rows = read_lines(path) if path.exists() else []
    made = [{'kind': 'about', 'test': r.get('test', False), 'messages': [{'role': 'system', 'content': SYSTEM}] + r['messages']} for r in rows]
    return [r for r in made if not r['test']], [r for r in made if r['test']]


def as_messages(example):
    if 'messages' in example:
        return example['messages']
    history = example.get('history') or [{'role': 'user', 'content': example['user']}]
    return [{'role': 'system', 'content': SYSTEM}, *history, {'role': 'assistant', 'content': example['reply']}]


def in_test(example):
    """Splits by question, not by reply, so a test question never appears in training in any form."""
    key = example.get('tree') or (example['user'].split('\n\nQuestion: ')[-1] if 'user' in example else json.dumps(example['messages']))
    return int(hashlib.sha256(key.strip().lower().encode()).hexdigest(), 16) % 100 < 6


FACTS = ('kind', 'right', 'spans', 'number')


def finished(example):
    return {**{k: example[k] for k in FACTS if k in example}, 'messages': as_messages(example)}


def build(dolly, oasst, team, squad=(), squad_test=(), math_rows=(), math_test=(), about=((), ()), seed=7):
    chance = random.Random(seed)
    found = defaultdict(list)
    for example in grounded(dolly, chance) + writing(dolly, chance) + conversations(oasst, chance):
        found[example['kind']].append(example)
    train, test, trees = [], [], Counter()
    # SQuAD and GSM8K come with test sets of their own.
    extra, extra_test = defaultdict(list), defaultdict(list)
    for example in wikipedia(list(squad), chance, 14000) + math_problems(math_rows, chance): extra[example['kind']].append(example)
    for example in wikipedia(list(squad_test), chance, 900) + math_problems(math_test, chance): extra_test[example['kind']].append(example)
    for kind in sorted({*found, *extra}):
        held = [e for e in found[kind] if in_test(e)]
        room = TESTS.get(kind, 0)
        ours = held[:room // 2 if extra_test[kind] else room]
        test += ours + extra_test[kind][:room - len(ours)]
        kept = []
        for e in found[kind]:
            if in_test(e): continue
            if e.get('tree'):  # No single conversation should dominate.
                if trees[e['tree']] >= 2: continue
                trees[e['tree']] += 1
            kept.append(e)
        train += (kept + extra[kind])[:SIZES[kind]]
    train += [e for e in team for _ in range(3)] + [e for e in about[0] for _ in range(6)]
    test += about[1]
    chance.shuffle(train)
    return [finished(e) for e in train], [finished(e) for e in test]


def write_lines(path, rows):
    with open(path, 'w', encoding='utf-8') as file:
        for row in rows: file.write(json.dumps(row, ensure_ascii=False) + '\n')


def read_lines(path):
    with open(path, encoding='utf-8') as file: return [json.loads(line) for line in file]


def step_data(o):
    from datasets import load_dataset
    load = lambda name, split, *config: list(load_dataset(name, *config, split=split))
    train, test = build(load('databricks/databricks-dolly-15k', 'train'), load('OpenAssistant/oasst2', 'train'), team_examples(HERE.parent / 'data'),
                        load('rajpurkar/squad_v2', 'train'), load('rajpurkar/squad_v2', 'validation'), load('openai/gsm8k', 'train', 'main'), load('openai/gsm8k', 'test', 'main'),
                        about_us(HERE.parent / 'data'))
    write_lines(o.out / 'train.jsonl', train)
    write_lines(o.out / 'test.jsonl', test)
    print('Training examples:', dict(Counter(r['kind'] for r in train)))
    print('Test questions, never trained on:', dict(Counter(r['kind'] for r in test)))


# ---------- Model ----------

RANK, WORLD, LOCAL = (int(os.environ.get(k, d)) for k, d in (('RANK', 0), ('WORLD_SIZE', 1), ('LOCAL_RANK', 0)))


def say(*words, **more):
    if RANK == 0: print(*words, **{'flush': True, **more})


def join_up():
    """Lets several GPUs work as one. Does nothing when there is only one."""
    if WORLD == 1: return
    import datetime, torch, torch.distributed as dist
    if torch.cuda.is_available(): torch.cuda.set_device(LOCAL)
    dist.init_process_group('nccl' if torch.cuda.is_available() else 'gloo', timeout=datetime.timedelta(hours=2))


def everyone(items):
    """Every GPU's part of a list, put together."""
    if WORLD == 1: return items
    import torch.distributed as dist
    parts = [None] * WORLD
    dist.all_gather_object(parts, items)
    return [item for part in parts for item in part]


def usable_formats():
    import torch
    if not torch.cuda.is_available(): return [torch.float32]
    # Free T4 GPUs have no fast bfloat16, and some models overflow in float16, so each is tried in turn.
    return [torch.bfloat16] if torch.cuda.is_bf16_supported(including_emulation=False) else [torch.float16, torch.bfloat16, torch.float32]


def load_model(name, dtype):
    from transformers import AutoModelForCausalLM, AutoTokenizer
    import torch
    # Loading straight onto the GPU keeps a free session's small memory from filling up.
    where = {'': LOCAL} if torch.cuda.is_available() else None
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


def load_checked(name, sample):
    """Loads the model in the first number format that gives valid results on this GPU."""
    import torch
    for dtype in usable_formats():
        model, tokenizer = load_model(name, dtype)
        rows = [r for r in (encode(tokenizer, m, 1024) for m in sample) if r][:2]
        with torch.no_grad(): loss = model(**pad(tokenizer, rows, model.device)).loss.item()
        if math.isfinite(loss):
            say(f'Number format: {dtype}. Starting loss: {loss:.3f}')
            return model, tokenizer, dtype
        say(f'{dtype} overflowed on this GPU, trying the next option.')
        del model; torch.cuda.empty_cache()
    sys.exit('This model gives invalid numbers on this GPU. Try another --model.')


def lessons(out):
    """What to train on: the model's own proven answers where it has them, and people's answers everywhere else."""
    human = read_lines(out / 'train.jsonl')
    tried = {}
    for path in sorted(out.glob('practice-*.jsonl')):
        for row in read_lines(path): tried[row['at']] = row['reply']
    chosen, own = [], 0
    for at, row in enumerate(human):
        reply = tried.get(at)
        if reply:
            row = {**row, 'messages': row['messages'][:-1] + [{'role': 'assistant', 'content': reply}]}; own += 1
        elif row['kind'] == 'math': continue  # The terse human solutions teach a small model to skip steps.
        chosen.append(row)
    return chosen, own


def step_train(o):
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    join_up()
    torch.manual_seed(o.seed)
    chance = random.Random(o.seed)
    examples, own = lessons(o.out)
    model, tokenizer, dtype = load_checked(o.model, [e['messages'] for e in examples[:20]])
    limit, batch_size, gather = o.max_tokens, o.batch, o.gather

    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
    model.enable_input_require_grads()
    # Only the language layers, and only the common projections, are adjusted.
    wanted = {'q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj', 'out_proj', 'in_proj_qkv', 'in_proj_z'}
    present = sorted({name.split('.')[-1] for name, part in model.named_modules() if isinstance(part, torch.nn.Linear)} & wanted)
    if o.start: model = PeftModel.from_pretrained(model, o.start, is_trainable=True); say('Continuing from the last run.')
    else: model = get_peft_model(model, LoraConfig(r=o.rank, lora_alpha=o.rank * 2, lora_dropout=0.0, target_modules=present, task_type='CAUSAL_LM'))
    learned = [p for p in model.parameters() if p.requires_grad]
    for p in learned: p.data = p.data.float()
    if RANK == 0: model.print_trainable_parameters()
    amp = lambda: torch.autocast('cuda', dtype=dtype, enabled=model.device.type == 'cuda' and dtype != torch.float32)

    everything = [r for r in (encode(tokenizer, e['messages'], limit) for e in examples) if r]
    model.train()
    while True:  # Try the longest examples first, so a memory problem shows up now and not hours in.
        rows = [r for r in everything if len(r['input_ids']) <= limit]
        longest = sorted(rows, key=lambda r: -len(r['input_ids']))[:batch_size]
        try:
            with amp(): loss = model(**pad(tokenizer, longest, model.device)).loss
            loss.backward()
            for p in learned: p.grad = None
            break
        except torch.cuda.OutOfMemoryError:
            loss = None; torch.cuda.empty_cache()
            for p in learned: p.grad = None
            if batch_size > 1: batch_size //= 2; gather *= 2
            elif limit > 512: limit -= 256
            else: raise
            say(f'Not enough memory. Trying {batch_size} at a time, up to {limit} tokens.')
    say(f'{len(rows)} examples, {own} of them the model\'s own proven answers.')

    rate = o.rate / 2 if o.start else o.rate
    optimizer = torch.optim.AdamW(learned, lr=rate, weight_decay=0.01)
    scaler = torch.amp.GradScaler('cuda', enabled=dtype == torch.float16)
    gather = max(1, gather // WORLD)
    planned = max(1, len(rows) * o.rounds // (batch_size * gather * WORLD))
    began, done, losses, at = time.time(), 0, [], 0
    order = list(range(len(rows))); chance.shuffle(order)
    seconds = o.hours * 3600
    adapter = o.out / 'adapter'
    while done < planned:
        # The rate falls to zero by the end of the plan or of the time limit, whichever comes first.
        progress = torch.tensor([max(done / planned, (time.time() - began) / seconds)], device=model.device)
        if WORLD > 1: torch.distributed.broadcast(progress, 0)  # Every GPU must stop at the same step.
        progress = progress.item()
        if progress >= 1: break
        for group in optimizer.param_groups: group['lr'] = rate * min(1, (done + 1) / 20) * 0.5 * (1 + math.cos(math.pi * progress))
        for _ in range(gather):
            if at + batch_size * WORLD > len(order): chance.shuffle(order); at = 0
            mine = [rows[order[(at + RANK * batch_size + i) % len(order)]] for i in range(batch_size)]; at += batch_size * WORLD
            with amp(): loss = model(**pad(tokenizer, mine, model.device)).loss / gather
            scaler.scale(loss).backward()
            losses.append(loss.item() * gather)
        if WORLD > 1:
            for p in learned:
                if p.grad is None: p.grad = torch.zeros_like(p)
                torch.distributed.all_reduce(p.grad); p.grad /= WORLD
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(learned, 1.0)
        scaler.step(optimizer); scaler.update(); optimizer.zero_grad()
        done += 1
        if done % 10 == 0 or done == 1:
            recent = losses[-10 * gather:]
            spent = time.time() - began
            say(f'step {done} of about {max(done, min(planned, round(done * seconds / spent)))}  loss {sum(recent) / len(recent):.3f}  {spent / 60:.0f} of up to {o.hours * 60:.0f} min')
        if done % 100 == 0 and RANK == 0: model.save_pretrained(adapter)
    if RANK == 0:
        model.save_pretrained(adapter); tokenizer.save_pretrained(adapter)
        (o.out / 'run.json').write_text(json.dumps({'model': o.model, 'steps': done, 'planned': planned, 'examples': len(rows), 'own_answers': own, 'rank': o.rank, 'rate': rate,
            'gpus': WORLD, 'continued': bool(o.start), 'minutes': round((time.time() - began) / 60, 1), 'format': str(dtype)}, indent=2))
    say('Saved the trained adapter.' + ('' if done >= planned else ' The time limit came first, which is fine.'))


# ---------- Comparison ----------

def says_no_answer(text):
    return bool(re.search(r"(sources?|passages?|text|information|context)\b[^.]{0,60}\b(do(es)?n['’]?t|do(es)? not|did not|didn['’]t|no|not|cannot|never)\b|\b(not|no)\b[^.]{0,40}\b(mention|provid|contain|includ|stat|specif|information)", text, re.I))


def overlap(reply, truth):
    words = lambda text: Counter(re.findall(r'[a-z0-9]+', re.sub(r'\[\d+\]', '', text.lower())))
    a, b = words(reply), words(truth)
    same = sum((a & b).values())
    return 2 * same / max(1, sum(a.values()) + sum(b.values()))


cited = lambda reply: set(re.findall(r'\[(\d+)\]', reply))
plain = lambda text: re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()


def last_number(reply):
    numbers = re.findall(r'-?\d[\d,]*(?:\.\d+)?', re.sub(r'\[\d+\]', '', reply))
    return float(numbers[-1].replace(',', '')) if numbers else None


def holds_fact(row, reply):
    return any(plain(span) and f' {plain(span)} ' in f' {plain(reply)} ' for span in row['spans'])


def proven(row, reply):
    """How good an answer is, or None if it can't be shown to be right."""
    words = len(reply.split())
    near = lambda target: 1 / (1 + abs(words - target))  # Among right answers, prefer a clear sentence over a bare word or a lecture.
    if row['kind'] == 'math': return near(60) if last_number(reply) == float(row['number']) else None
    if row['kind'] == 'unanswerable': return near(12) if says_no_answer(reply) and not cited(reply) and words <= 45 else None
    if cited(reply) != {str(row['right'])} or says_no_answer(reply): return None
    if row['kind'] == 'facts': return near(15) if holds_fact(row, reply) and words <= 60 else None
    match = overlap(reply, row['messages'][-1]['content'])
    return match if match >= 0.45 else None


ABOUT = 'knows RocketGPT'


def grade(tests, replies):
    pick = lambda *kinds: [(t, r) for t, r in zip(tests, replies) if t['kind'] in kinds]
    share = lambda values: round(100 * sum(values) / max(1, len(values)), 1)
    known, facts, unknown, sums, about = pick('grounded'), pick('facts'), pick('unanswerable'), pick('math'), pick('about')
    scores = {
        'cites the right source': [cited(r) == {str(t['right'])} for t, r in known + facts],
        'matches the human answer': [overlap(r, t['messages'][-1]['content']) for t, r in known],
        'finds the exact fact': [holds_fact(t, r) for t, r in facts],
        'admits when the sources lack the answer': [says_no_answer(r) for _, r in unknown],
        'answers when the sources have it': [not says_no_answer(r) for _, r in known + facts],
        'solves math problems': [last_number(r) == float(t['number']) for t, r in sums],
        ABOUT: [overlap(r, t['messages'][-1]['content']) >= 0.5 for t, r in about],
    }
    return {name: share(values) for name, values in scores.items() if values}


def generate(model, tokenizer, conversations, size=16, longest=320, tries=1, until=None):
    """Replies for each conversation: the most likely one, or several varied ones when tries is more than 1."""
    import torch
    model.eval()
    prompts = [prompt_ids(tokenizer, c) for c in conversations]
    replies = [None] * len(prompts)
    waiting = sorted(range(len(prompts)), key=lambda i: len(prompts[i]))
    stop = [i for i in {tokenizer.eos_token_id, tokenizer.convert_tokens_to_ids('<|endoftext|>')} if i is not None]
    how = {'do_sample': True, 'temperature': 0.8, 'top_p': 0.95, 'num_return_sequences': tries} if tries > 1 else {'do_sample': False}
    while waiting and (until is None or time.time() < until):
        group = waiting[:size]
        width = max(len(prompts[i]) for i in group)
        ids = torch.tensor([[tokenizer.pad_token_id] * (width - len(prompts[i])) + prompts[i] for i in group], device=model.device)
        mask = torch.tensor([[0] * (width - len(prompts[i])) + [1] * len(prompts[i]) for i in group], device=model.device)
        try:
            with torch.no_grad(): out = model.generate(input_ids=ids, attention_mask=mask, max_new_tokens=longest, use_cache=True, eos_token_id=stop, pad_token_id=tokenizer.pad_token_id, **how)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if size == 1: raise
            size //= 2; continue
        texts = [tokenizer.decode(row[width:], skip_special_tokens=True).strip() for row in out]
        for place, i in enumerate(group): replies[i] = texts[place * tries:(place + 1) * tries]
        waiting = waiting[size:]
    return replies


# ---------- Practice ----------

def step_practice(o):
    """The model tries every question several times. Answers that prove right become its lessons, in its own words."""
    from peft import PeftModel
    join_up()
    import torch
    torch.manual_seed(o.seed + RANK)
    rows = read_lines(o.out / 'train.jsonl')
    model, tokenizer, _ = load_checked(o.model, [r['messages'] for r in rows[:20]])
    if o.start: model = PeftModel.from_pretrained(model, o.start)
    began, until = time.time(), time.time() + o.hours * 3600
    # Half of the chats keep the person's reply. The other half keep the model's own, so it does not forget how to chat.
    turn = [at for at, r in enumerate(rows) if r['kind'] in ('grounded', 'facts', 'unanswerable', 'math') or (r['kind'] in ('chat', 'writing') and at % 2)][RANK::WORLD]
    path, tried, kept = o.out / f'practice-{RANK}.jsonl', Counter(), Counter()
    with open(path, 'w', encoding='utf-8') as file:
        for start in range(0, len(turn), 48):
            if time.time() >= until: break
            part = turn[start:start + 48]
            for easy in (True, False):
                group = [at for at in part if (rows[at]['kind'] in ('chat', 'writing')) == easy]
                if not group: continue
                answers = generate(model, tokenizer, [rows[at]['messages'][:-1] for at in group], size=16 if easy else 8, longest=400 if easy else 300, tries=1 if easy else 4, until=until)
                for at, options in zip(group, answers):
                    if not options: continue
                    row = rows[at]; tried[row['kind']] += 1
                    scored = [(1.0 if easy and 5 <= len(a.split()) <= 280 else None if easy else proven(row, a), a) for a in options]
                    scored = [pair for pair in scored if pair[0] is not None]
                    if scored:
                        kept[row['kind']] += 1
                        file.write(json.dumps({'at': at, 'reply': max(scored)[1]}, ensure_ascii=False) + '\n')
            file.flush()
            if start // 48 % 5 == 0: say(f'practiced {sum(tried.values()) * WORLD} questions, kept {sum(kept.values()) * WORLD}, {(time.time() - began) / 60:.0f} of up to {o.hours * 60:.0f} min')
    totals = everyone([(dict(tried), dict(kept))])
    tried, kept = sum((Counter(t) for t, _ in totals), Counter()), sum((Counter(k) for _, k in totals), Counter())
    for kind in tried: say(f'{kind}: right at least once on {kept[kind]} of {tried[kind]}' if kind not in ('chat', 'writing') else f'{kind}: kept {kept[kind]} of {tried[kind]}')


# ---------- Verdict ----------

def verdict(before, after):
    # The original never heard of RocketGPT, so that line is shown but does not count toward being better.
    before = {k: v for k, v in before.items() if k != ABOUT}
    better = sum(after[k] - before[k] for k in before) / len(before)
    worse = [k for k in before if after[k] < before[k] - 5]
    if better >= 3 and not worse: return True, f'Better: up {better:.1f} points on average, and nothing dropped by more than 5.'
    if worse: return False, f'Not ready: it got worse at "{worse[0]}".'
    return False, f'No clear gain ({better:+.1f} points on average). Add more team examples, or train longer.'


def step_compare(o):
    import torch
    from peft import PeftModel
    join_up()
    info = json.loads((o.out / 'run.json').read_text())
    model, tokenizer = load_model(info['model'], getattr(torch, info['format'].split('.')[-1]))
    model = PeftModel.from_pretrained(model, o.out / 'adapter')
    tests = read_lines(o.out / 'test.jsonl')
    if o.limit: tests = random.Random(1).sample(tests, min(o.limit, len(tests)))
    share = list(range(len(tests)))[RANK::WORLD]
    def answers():
        got = everyone([(i, r[0]) for i, r in zip(share, generate(model, tokenizer, [tests[i]['messages'][:-1] for i in share], longest=400))])
        return [reply for _, reply in sorted(got)]
    say('Asking Rocket Mini...'); mine = answers()
    say('Asking the original model...')
    with model.disable_adapter(): original = answers()
    if RANK: return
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
    scratch = o.scratch or o.out
    scratch.mkdir(parents=True, exist_ok=True)
    merged = scratch / 'merged'
    PeftModel.from_pretrained(model, o.out / 'adapter').merge_and_unload().save_pretrained(merged)
    # Trained to answer directly, so apps should not switch on a hidden "thinking" step by default.
    if 'set enable_thinking' not in tokenizer.chat_template:
        tokenizer.chat_template = '{%- if enable_thinking is not defined %}{%- set enable_thinking = false %}{%- endif %}\n' + tokenizer.chat_template
    tokenizer.save_pretrained(merged)
    tools = o.tools or scratch / 'llama.cpp'
    if not Path(tools).exists():
        run('git', 'init', '-q', tools)
        run('git', '-C', tools, 'fetch', '-q', '--depth', '1', 'https://github.com/ggml-org/llama.cpp', o.tools_commit)
        run('git', '-C', tools, 'checkout', '-q', 'FETCH_HEAD')
    full, small = scratch / 'rocket-mini-f16.gguf', o.out / 'rocket-mini-q4_k_m.gguf'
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
    args.add_argument('step', choices=['data', 'practice', 'train', 'compare', 'export'])
    args.add_argument('--out', type=Path, default=Path('rocket-mini'))
    args.add_argument('--model', default='Qwen/Qwen3.5-2B')
    args.add_argument('--hours', type=float, default=1.5, help='practice or training stops here, so a free session does not run out')
    args.add_argument('--rounds', type=int, default=2)
    args.add_argument('--rate', type=float, default=1e-4)
    args.add_argument('--rank', type=int, default=16)
    args.add_argument('--batch', type=int, default=2)
    args.add_argument('--gather', type=int, default=8)
    args.add_argument('--max-tokens', type=int, default=1280)
    args.add_argument('--limit', type=int, default=0, help='compare on only this many questions')
    args.add_argument('--seed', type=int, default=7)
    args.add_argument('--start', type=Path, help='an adapter folder from an earlier run, to carry on from')
    args.add_argument('--scratch', type=Path, help='where to put large temporary files')
    args.add_argument('--tools', type=Path, help='an existing llama.cpp folder')
    args.add_argument('--tools-commit', default='7635c1fd4ea1183536bbefe7bf1f2d5aafafdad9')
    options = args.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    {'data': step_data, 'practice': step_practice, 'train': step_train, 'compare': step_compare, 'export': step_export}[options.step](options)
