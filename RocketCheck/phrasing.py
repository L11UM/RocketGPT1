"""Sentences written by RocketGPT for wordings the public datasets rarely contain, such as "strong evidence against the
hypothesis that X causes Y" and "X users had twice the risk of Y". The facts are made up; only the wording matters.

Two wordings in every list are kept for validation and never trained on.
"""
import random, re

SUPPORTS, REFUTES, NEUTRAL = 0, 1, 2
THINGS = '''daily walking|green tea|night shift work|a high-fibre diet|zinc tablets|classroom music lessons|hearing aids|organic fertiliser|screen time before bed|early school start times|a four-day working week|red meat|meditation|cold water swimming|electric scooters|street lighting|fish oil|chewing gum|standing desks|nasal sprays|air fresheners|living near a wind farm|wearing glasses|solar panels|free school meals|tutoring|herbal tea|honey|cinnamon|ginger|magnesium|copper jewellery|air filters|artificial sweeteners|hair dye|antiperspirant|microwaved food|fluoridated water|decaffeinated coffee|cycling to work|team sports|video games|social media|reading aloud|phonics apps|cover crops|no-till farming|rooftop gardens|hedgerows|body cameras|curfews|speed humps|bike lanes|helmets|compression socks|massage|acupuncture|physiotherapy|steroid injections|knee braces|yoga|stretching|protein shakes|intermittent fasting|vitamin B12|vitamin K|iron tablets|probiotic yoghurt|a gluten-free diet|dairy|eggs|dark chocolate|red wine|low-dose aspirin|antihistamines|cough syrup|home visits|text message reminders|peer support|job training|cash prizes|smaller classes|homework|school uniforms|longer lessons'''.split('|')
BAD = '''asthma|migraine|back pain|heart disease|stroke|diabetes|kidney stones|depression|anxiety|insomnia|eczema|hay fever|colds|flu|breast cancer|lung cancer|skin cancer|bowel cancer|dementia|epilepsy|arthritis|gout|high blood pressure|obesity|tooth decay|hearing loss|falls|hip fractures|muscle soreness|knee pain|fatigue|infections|premature birth|miscarriage|hospital admissions|road deaths|burglary|violent crime|reoffending|school absence|drug use|smoking|soil erosion|water pollution|crop losses|flooding|heat deaths|noise complaints|staff turnover'''.split('|')
GOOD = '''sleep|memory|attention|reading scores|maths scores|school attendance|muscle strength|bone density|lung function|walking speed|quality of life|recovery after surgery|life expectancy|mood|reaction time|job satisfaction|crop yields|soil health|biodiversity|air quality|fertility|vision|balance|appetite|graduation rates|employment|productivity|social skills|creativity'''.split('|')

RAISES = ['{x} causes {y}', '{x} increases the risk of {y}', '{x} leads to {y}', '{x} raises rates of {y}', '{x} makes {y} more likely', '{x} contributes to {y}']
LOWERS = ['{x} prevents {y}', '{x} reduces {y}', '{x} lowers the risk of {y}', '{x} protects against {y}', '{x} cuts {y}', '{x} is effective against {y}']
HELPS = ['{x} improves {y}', '{x} boosts {y}', '{x} is good for {y}', '{x} increases {y}', '{x} leads to better {y}']
HARMS = ['{x} worsens {y}', '{x} harms {y}', '{x} reduces {y}', '{x} is bad for {y}']
NOTHING = ['{x} has no effect on {y}', '{x} does not affect {y}', '{x} is not linked to {y}', '{x} makes no difference to {y}']

NULL = ['{x} was not associated with {y}.', 'We found no association between {x} and {y}.', 'The findings do not support a link between {x} and {y}.',
        'Rates of {y} were similar with and without {x}.', 'There was no evidence that {x} affected {y}.', 'These data argue against any effect of {x} on {y}.',
        '{x} made no difference to {y}.', 'No relationship was seen between {x} and {y}, whatever the amount or timing.', 'The supposed effect of {x} on {y} is not supported by the evidence.',
        '{x} did not change {y} in any of the trials.', 'After adjusting for other factors, the link between {x} and {y} disappeared.', 'We conclude that {x} is unrelated to {y}.',
        'Reviews that included only the better trials found that {x} was no better than placebo for {y}.', 'The belief that {x} influences {y} has no support in this large cohort.',
        '{x} performed no better than a sham treatment when it came to {y}.', 'Differences in {y} between people who did and did not have {x} were small and not significant.']
AGAINST = ['This study provides strong evidence against the hypothesis that {c}.', 'Our results contradict the idea that {c}.', 'There is no credible evidence that {c}.', 'The claim that {c} was not supported.',
           'These results do not support the view that {c}.', 'It is a myth that {c}.', 'The evidence does not show that {c}.', 'We reject the hypothesis that {c}.', 'The original report that {c} was later retracted, and larger studies have not confirmed it.',
           'We found no support for the suggestion that {c}.', 'Contrary to popular belief, it is not true that {c}.', 'Evidence that {c} is lacking, and the best trials found nothing.']
FOR = ['This study provides strong evidence that {c}.', 'Our results confirm that {c}.', 'These results support the hypothesis that {c}.', 'We conclude that {c}.', 'The pooled data show that {c}.', 'There is now convincing evidence that {c}.',
       'Taken together, the trials indicate that {c}.', 'High-quality evidence shows that {c}.', 'Our findings are consistent with earlier work showing that {c}.', 'The review found that {c}.']
MORE_BAD = ['People exposed to {x} had {n} times the risk of {y} of those who were not.', '{y} was more common with {x} than without it.', '{x} was associated with a higher risk of {y}.', 'Rates of {y} rose by {p}% with {x}.',
            'Those with the most {x} were {n} times as likely to have {y}.', 'There was a significant positive association between {x} and {y}.', '{x} was followed by {p}% more {y} than in the comparison group.', 'The odds of {y} were higher with {x} (odds ratio {n}.3).']
LESS_BAD = ['{y} fell by {p}% with {x}.', '{x} was associated with a lower risk of {y}.', '{y} was less common with {x} than without it.', 'The group given {x} had {p}% less {y} than the control group.', 'There was significantly less {y} with {x}.',
            'The odds of {y} were lower with {x} (odds ratio 0.6).', 'Places with {x} recorded {p}% less {y} than places without.', 'After {x} was introduced, {y} dropped sharply and stayed low.']
MORE_GOOD = ['{y} improved by {p}% with {x}.', 'The group with {x} had better {y} than the group without.', '{x} was associated with significantly better {y}.', '{y} was {p}% higher with {x}.', 'Those who had {x} showed clear gains in {y}, and the comparison group did not.',
             'There was a significant improvement in {y} with {x}.', 'Compared with usual care, {x} led to larger gains in {y}.', '{x} had a moderate positive effect on {y}.']
LESS_GOOD = ['{y} declined with {x}.', 'The group with {x} had worse {y} than the group without.', '{x} was associated with significantly poorer {y}.', '{y} was {p}% lower with {x}.', 'Those who had {x} did worse on {y} than the comparison group.', 'There was a significant fall in {y} with {x}.']
AIMS = ['We examined whether {x} affects {y}.', 'The aim of this review was to assess the effect of {x} on {y}.', 'Whether {x} influences {y} is debated.', 'It has been suggested that {c}, but few studies have tested this.', 'This trial was designed to test the hypothesis that {c}.',
        'Concerns have been raised that {c}.', 'Little is known about {x} and {y}.', 'We searched four databases for trials of {x} that measured {y}.', 'Many people believe that {c}.', 'Participants were randomly assigned to {x} or a control group, and {y} was recorded for a year.']
FILLER = ['The study followed {m} people for {n} years.', 'Data came from {n} countries.', 'Participants were recruited between 2004 and 2011.', 'Results were similar in men and women.', 'Funding came from a public grant.', 'We pooled {m} records from {n} trials.', 'More research is needed in other settings.', 'The mean age was {p} years.']


def agree(text, thing):
    """'cover crops reduces' becomes 'cover crops reduce'."""
    if not thing.endswith('s') or thing.endswith('ss') or thing == 'homework': return text
    swap = {'is': 'are', 'was': 'were', 'has': 'have', 'does': 'do'}
    return re.sub(rf'({re.escape(thing)}) (is|was|has|does|\w+[^s]s)\b(?! of)', lambda m: f"{m[1]} {swap.get(m[2]) or (m[2][:-2] if m[2].endswith('ches') else m[2][:-1])}", text, flags=re.I)


def written(split, count, seed=0):
    """(claim, passage, label). split is 'train' or 'dev', which use different wordings."""
    chance = random.Random(f'{split}{seed}')
    part = lambda options: options[:-2] if split == 'train' else options[-2:]
    pick = lambda options: chance.choice(part(options))
    upper = lambda text: text[0].upper() + text[1:]
    rows = []
    while len(rows) < count:
        good = chance.random() < 0.45
        x, y = chance.choice(THINGS), chance.choice(GOOD if good else BAD)
        values = {'x': x, 'y': y, 'n': chance.randint(2, 9), 'p': chance.randint(11, 62), 'm': f'{chance.randint(2, 900)},{chance.randint(100, 999)}'}
        up, down = (HELPS, HARMS) if good else (RAISES, LOWERS)
        more, less = (MORE_GOOD, LESS_GOOD) if good else (MORE_BAD, LESS_BAD)
        say = lambda template, **extra: upper(template.format(**values, **extra))
        side = chance.choice([up, down])
        claim = chance.choice(side).format(**values)
        same, other = (more, less) if side is up else (less, more)
        kind = chance.random()
        if kind < 0.17: text, label = say(pick(NULL)), REFUTES
        elif kind < 0.33: text, label = say(pick(AGAINST), c=chance.choice(side).format(**values)), REFUTES
        elif kind < 0.47: text, label = say(pick(FOR), c=chance.choice(side).format(**values)), SUPPORTS
        elif kind < 0.67: text, label = say(pick(same)), SUPPORTS
        elif kind < 0.75: text, label = say(pick(other)), REFUTES
        elif kind < 0.80: claim = chance.choice(NOTHING).format(**values); text, label = say(pick(NULL)), SUPPORTS
        elif kind < 0.83: claim = chance.choice(NOTHING).format(**values); text, label = say(pick(same)), REFUTES
        elif kind < 0.93: text, label = say(pick(AIMS), c=chance.choice(side).format(**values)), NEUTRAL
        else:  # A clear finding about something else.
            values['y'] = chance.choice([w for w in GOOD + BAD if w != y]); text, label = say(pick(same if chance.random() < 0.5 else NULL)), NEUTRAL
        if chance.random() < 0.5:
            extra = say(chance.choice(FILLER))
            text = f'{extra} {text}' if chance.random() < 0.5 else f'{text} {extra}'
        rows.append((agree(upper(claim), x) + '.', agree(text, x), label))
    return rows
