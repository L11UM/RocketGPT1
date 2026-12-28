"""Two expert-labelled medical datasets, so RocketCheck learns that a study which found no effect disputes a claim of one.

Evidence Inference (Lehman et al., MIT) is for training. PubMedQA (Jin et al., MIT) is only ever used to choose settings and to test.
"""
import csv, json, random, re
from collections import Counter, defaultdict

SUPPORTS, REFUTES, NEUTRAL = 0, 1, 2
UP = ['{i} increases {o}', '{i} raises {o}', '{i} leads to higher {o}', '{o} is higher with {i}', '{i} causes an increase in {o}']
DOWN = ['{i} reduces {o}', '{i} lowers {o}', '{i} decreases {o}', '{o} is lower with {i}', '{i} cuts {o}', '{i} prevents {o}']
ANY = ['{i} affects {o}', '{i} changes {o}', '{i} has an effect on {o}', '{i} is linked to {o}', '{i} causes {o}', '{i} improves {o}']
NONE = ['{i} has no effect on {o}', '{i} does not change {o}', 'There is no link between {i} and {o}']
AIM = re.compile(r'\b(aim(ed|s)?|objective|purpose|whether|investigat|evaluat|examin|assess|hypothes|to (compare|determine|test|study))', re.I)
FOUND = re.compile(r'\b(significant|conclu|showed|found|result|higher|lower|increased|decreased|reduced|improved|no difference)', re.I)


def sentences(text):
    return [part.strip() for part in re.split(r'(?<=[.!?])\s+(?=[A-Z(])', re.sub(r'\s+', ' ', text)) if len(part.strip()) > 12]


def trials(folder, split, seed=0):
    """Evidence Inference: (claim, passage, label). Split by article, so no article is in two splits."""
    chance = random.Random(seed)
    names = {'train': 'train', 'dev': 'validation', 'test': 'test'}
    with open(f'{folder}/splits/{names[split]}_article_ids.txt', encoding='utf-8') as lines: articles = {line.strip().replace('PMC', '') for line in lines}
    with open(f'{folder}/prompts_merged.csv', encoding='utf-8') as file: prompts = {r['PromptID']: r for r in csv.DictReader(file) if r['PMCID'].replace('PMC', '') in articles}
    votes, spans = defaultdict(Counter), defaultdict(set)
    with open(f'{folder}/annotations_merged.csv', encoding='utf-8') as file:
        for r in csv.DictReader(file):
            if r['PromptID'] not in prompts or r['Label'] == 'invalid prompt' or r['Valid Label'] != 'True': continue
            votes[r['PromptID']][r['Label']] += 1
            spans[r['PromptID'], r['Label']].add(re.sub(r'\s+', ' ', r['Annotations']).strip())
    rows, texts = [], {}
    for number, count in votes.items():
        if len(count) > 1: continue  # The doctors disagreed.
        label, prompt = next(iter(count)), prompts[number]
        article = prompt['PMCID'].replace('PMC', '')
        words = {k: re.sub(r'\s+', ' ', prompt[name]).strip(' .') for k, name in (('i', 'Intervention'), ('o', 'Outcome'))}
        against = re.sub(r'\s+', ' ', prompt['Comparator']).strip(' .')
        if not all(words.values()) or len(words['i'].split()) > 18 or len(words['o'].split()) > 14: continue
        if article not in texts:
            try:
                with open(f'{folder}/txt_files/PMC{article}.txt', encoding='utf-8') as file: texts[article] = sentences(file.read()[:200000])
            except FileNotFoundError: texts[article] = []
        text = texts[article]
        usable = [s for s in spans[number, label] if 7 <= len(s.split()) <= 90 and '<t' not in s and sum(c.isalpha() for c in s) > 0.55 * len(s)]
        if not usable: continue

        def claim(options):
            made = chance.choice(options).format(**words)
            if against and len(against.split()) <= 8 and chance.random() < 0.35: made += f' compared with {against}'
            return made[0].upper() + made[1:] + '.'

        def passage():
            found = chance.choice(usable)
            if chance.random() < 0.6:  # The site reads two sentences at a time, so add a neighbour.
                at = next((n for n, s in enumerate(text) if found[:60] in s), None)
                if at is not None:
                    return ' '.join(text[at - 1:at + 1] if at and chance.random() < 0.5 else text[at:at + 2])
            return found

        if label == 'no significant difference':
            made = [(claim(chance.choice([UP, DOWN])), passage(), REFUTES), (claim(ANY), passage(), REFUTES)]
            if chance.random() < 0.6: made.append((claim(NONE), passage(), SUPPORTS))
        else:
            same, other = (UP, DOWN) if label == 'significantly increased' else (DOWN, UP)
            made = [(claim(same), passage(), SUPPORTS), (claim(other), passage(), REFUTES)]
            if chance.random() < 0.7: made.append((claim(ANY[:4]), passage(), SUPPORTS))
            if chance.random() < 0.3: made.append((claim(NONE), passage(), REFUTES))
        # What a study set out to do is not a finding.
        aims = [s for s in text[:14] if AIM.search(s) and not FOUND.search(s) and len(s.split()) <= 90]
        if aims: made.append((claim(chance.choice([UP, DOWN, ANY])), chance.choice(aims), NEUTRAL))
        rows += made
    return rows


VERBS = 'reduce improve increase affect influence predict prevent cause lead change alter enhance decrease help contribute correlate play impair worsen raise lower protect make promote facilitate delay modify impact induce provide require differ matter'.split()
STATES = r'(?:not )?(?:associated|related|linked|effective|useful|necessary|beneficial|safe|superior|a |an |the |more|less|better|worse|sufficient|reliable|important|influenced|affected|predictive|increased|decreased|reduced|feasible|justified|needed|different|independent|safer|valid|accurate|helpful|harmful|possible|equivalent|as )'


def to_claim(question):
    question = re.sub(r'\s+', ' ', question).strip()
    question = question.split(': ')[-1] if ': ' in question else question
    plain = question.rstrip('? ')
    if '?' in plain or re.search(r'\bor\b', plain): return None
    asks = re.match(r'(does|do|did)\s+(.+)$', plain, re.I)
    if asks:
        found = re.search(r'\s(' + '|'.join(VERBS) + r'|have)\s', f' {asks[2]} ')
        if not found: return None
        verb = found[1]
        if asks[1].lower() == 'does': verb = 'has' if verb == 'have' else verb + 's' if not verb.endswith(('s', 'ch')) else verb + 'es'
        made = f' {asks[2]} '[:found.start()] + f' {verb} ' + f' {asks[2]} '[found.end():]
    else:
        asks = re.match(r'(is|are|can|could|should|may)\s+(.+)$', plain, re.I)
        if not asks: return None
        found = re.search(r'\s(?=' + (STATES if asks[1].lower() in ('is', 'are') else r'(?:be|' + '|'.join(VERBS) + r')\b') + ')', asks[2])
        if not found or not found.start(): return None
        made = f'{asks[2][:found.start()]} {asks[1].lower()} {asks[2][found.end():]}'
    made = re.sub(r'\s+', ' ', made).strip()
    return made[0].upper() + made[1:] + '.'


def abstracts(folder):
    """PubMedQA: (claim, whole abstract, label), as two halves: one for choosing settings, one for the final test."""
    with open(f'{folder}/data/ori_pqal.json', encoding='utf-8') as file: rows = json.load(file)
    made = []
    for key, r in sorted(rows.items()):
        claim = to_claim(r['QUESTION'])
        if claim and not re.match(r'(It|These|This|They|Further|There)\b', claim) and r['final_decision'] in ('yes', 'no'):
            made.append((claim, ' '.join([*r['CONTEXTS'], r['LONG_ANSWER']]), SUPPORTS if r['final_decision'] == 'yes' else REFUTES))
    random.Random(0).shuffle(made)
    return made[:len(made) // 2], made[len(made) // 2:]


SPLIT = re.compile(r'[^.!?]+(?:[.!?](?=\d)[^.!?]*)*(?:[.!?]+|$)')
CONCLUSION = re.compile(r'\b(conclu|found|result|suggest|show|significant|associated|improv|reduc|increas|decreas|no (?:difference|effect|evidence))', re.I)


def passages(claim, abstract, limit=5):
    """The same choice of sentences as passages() in rocketcheck-core.mjs."""
    parts = [p.strip() for p in SPLIT.findall(re.sub(r'\s+', ' ', abstract))]
    parts = [p for p in parts if len(p) > 12]
    if len(parts) <= 2: return [' '.join(parts)] if parts else []
    roots = lambda text: {word[:6] for word in re.findall(r'[^\W_]{4,}', text.lower())}
    wanted, scored = roots(claim), []
    for index in range(len(parts) - 1):
        text = f'{parts[index]} {parts[index + 1]}'
        scored.append((len(wanted & roots(text)) + (0.5 if CONCLUSION.search(text) else 0), index, text))
    return [text for *_, text in sorted(scored, key=lambda row: (-row[0], -row[1]))[:limit]]
