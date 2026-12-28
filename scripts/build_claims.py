"""Builds the pages in claims/ from scripts/claims.txt: python scripts/build_claims.py [--cards]

Each block in claims.txt is a real Rocket 2.0 answer, word for word, with a checksum made on the page that gave it.
--cards also draws the picture that shows when a page is shared. That needs playwright and Chrome.
"""
import base64, hashlib, html, json, re, sys, zlib
from pathlib import Path
from urllib.parse import quote

root = Path(__file__).resolve().parent.parent
site = 'https://rocketgpt.net'
checked = 'December 28, 2026'
stamp = 1798416000000


def answers():
    for block in (root / 'scripts/claims.txt').read_text(encoding='utf-8').strip().split('\n\n'):
        slug, question, *body, total = block.split('\n')
        if hashlib.sha256('\n'.join(body).encode()).hexdigest()[:8] != total[4:]:
            raise SystemExit(f'{slug}: the answer no longer matches its checksum')
        claim, reply, *papers = body
        verdict, text = re.match(r'\*\*(.+?)\.\*\* (.+)', reply).groups()
        fields = ('id', 'title', 'authors', 'year', 'venue', 'url')
        yield {'slug': slug[5:], 'question': question[9:], 'claim': claim, 'reply': reply, 'verdict': verdict, 'text': text,
               'papers': [dict(zip(fields, paper.split('|'))) for paper in papers]}


def share_link(a):
    """The same kind of link the Share button makes, so the answer opens in Rocket 2.0 for follow-ups."""
    packed = {'v': 1, 't': 'check', 'q': a['claim'], 'd': stamp, 'r': [[a['claim'], f"## {a['claim']}\n\n{a['reply']}"]],
              's': [p['id'] for p in a['papers']], 'c': [{'text': a['claim'], 'papers': list(range(1, len(a['papers']) + 1))}]}
    squeeze = zlib.compressobj(9, zlib.DEFLATED, -15)
    data = squeeze.compress(json.dumps(packed, ensure_ascii=False, separators=(',', ':')).encode()) + squeeze.flush()
    return '/rocketgpt.html#a=' + base64.urlsafe_b64encode(data).decode().rstrip('=')


def cite(text):
    text = html.escape(text, quote=False)
    text = re.sub(r'\s*\[(\d+)\]', lambda m: f' <a class="cite" href="#paper-{m[1]}" aria-label="Paper {m[1]}">{m[1]}</a>', text)
    return text if text.rstrip().endswith(('.', '</a>')) else text + '.'


def page(a, others):
    e = html.escape
    shell = (root / 'research.html').read_text(encoding='utf-8')
    url, picture = f"{site}/claims/{a['slug']}.html", f"{site}/claims/{a['slug']}.png"
    summary = f"Verdict: {a['verdict']}. Rocket 2.0 checked this against {len(a['papers'])} published papers. See what they found, with a link to each one."
    head, rest = shell.split('<main class="wrap">')
    foot = rest.split('</main>')[1]
    head = re.sub(r'<title>.*?</title>', f"<title>{e(a['question'])} | RocketGPT</title>", head)
    for name, value in (('name="description"', summary), ('property="og:title"', a['question']), ('property="og:description"', summary), ('property="og:url"', url), ('property="og:image"', picture),
                        ('property="og:image:alt"', f"{a['claim']} Verdict: {a['verdict']}."), ('name="twitter:title"', a['question']), ('name="twitter:description"', summary), ('name="twitter:image"', picture), ('property="og:type"', 'article')):
        head = re.sub(rf'(<meta {re.escape(name)} content=")[^"]*"', lambda m, v=value: m[1] + e(v) + '"', head)
    head = re.sub(r'(<link rel="canonical" href=")[^"]*"', lambda m: m[1] + url + '"', head).replace(' aria-current="page"', '')
    head = re.sub(r'<link rel="stylesheet" href="research.css[^>]*>', '<link rel="stylesheet" href="claims.css?v=20261228" />', head)
    head = re.sub(r'(href|src)="(?=(?:site|claims|assets)[./])', r'\1="/', head)
    foot = re.sub(r'\s*<script src="(?:rocketcheck|research)\.js[^>]*></script>', '', foot).replace('</body>', '  <script src="/claims.js?v=20261228" defer></script>\n</body>')
    papers = '\n'.join(f'''        <li id="paper-{n}"><a href="{e(p['url'])}" target="_blank" rel="noopener noreferrer">{e(p['title'].rstrip('.'))}</a><span>{e(p['authors'].replace('*', ''))}, {p['year']}{'' if p['venue'] == 'PubMed' else ', ' + e(p['venue'])}</span></li>''' for n, p in enumerate(a['papers'], 1))
    more = '\n'.join(f'''        <li><a href="/claims/{o['slug']}.html">{e(o['question'])}</a></li>''' for o in others)
    kind = a['verdict'].lower()
    gloss = '\n      <p class="claim-note">MI means a heart attack. CVD means disease of the heart and blood vessels.</p>' if 'CVD' in a['text'] else ''
    return head + f'''<main class="wrap claim">
    <article>
      <h1>{e(a['question'])}</h1>
      <p class="claim-line">We checked the claim “{e(a['claim'].rstrip('.'))}”</p>
      <p class="claim-verdict"><strong class="verdict verdict-{kind}">{e(a['verdict'])}</strong></p>
      <p class="claim-answer">{cite(a['text'])}</p>{gloss}
      <div class="claim-actions">
        <button class="button" id="shareClaim" type="button" data-text="“{e(a['claim'].rstrip('.'))}” Verdict: {kind}. The papers behind it:">Share this</button>
        <a class="button button-quiet" href="{share_link(a)}">Ask a follow-up</a>
      </div>
      <h2>The papers behind it</h2>
      <ol class="claim-papers">
{papers}
      </ol>
      <p class="claim-note">This is a real Rocket 2.0 answer from {checked}, in its own words. It read the papers’ abstracts, not the full papers, and it can be wrong, so open them before you rely on this. It isn’t medical advice. <a href="/research.html">See how often it is right</a>.</p>
    </article>
    <aside class="claim-try" aria-labelledby="try-title">
      <h2 id="try-title">Heard something you’re not sure about?</h2>
      <form action="/rocketgpt.html" method="get">
        <label class="sr-only" for="claimInput">A claim to check</label>
        <input id="claimInput" name="prompt" maxlength="4000" required placeholder="Paste any claim" autocomplete="off" />
        <input type="hidden" name="tool" value="check" />
        <input type="hidden" name="launch" value="1" />
        <button class="button" type="submit">Check it</button>
      </form>
      <p>Free, with no account.</p>
      <h3>More checked claims</h3>
      <ul>
{more}
      </ul>
    </aside>
  </main>''' + foot


def card(a):
    colors = {'Supported': ('#a9d18e', '#16231a'), 'Contradicted': ('#e8634a', '#1b0d0a'), 'Mixed': ('#f0c765', '#231a06')}[a['verdict']]
    font = (root / 'assets/fonts/schibsted-grotesk.woff2').as_uri()
    return f'''<!doctype html><meta charset="utf-8"><style>@font-face{{font-family:S;src:url({font});font-weight:400 900}}
*{{margin:0;box-sizing:border-box}}body{{width:1200px;height:630px;background:#20442d;color:#fff;font-family:S;padding:76px 80px;position:relative;overflow:hidden}}
h1{{font-size:{76 if len(a['claim']) < 48 else 66}px;line-height:1.08;letter-spacing:-.03em;font-weight:700;max-width:900px;margin-top:64px;text-wrap:balance}}b{{font-size:34px;font-weight:650;letter-spacing:-.02em}}
.v{{position:absolute;left:80px;bottom:76px;display:flex;align-items:center;gap:26px;font-size:30px;color:#dcead4}}.v strong{{background:{colors[0]};color:{colors[1]};font-size:44px;font-weight:700;letter-spacing:-.02em;padding:10px 28px 13px;border-radius:14px}}
img{{position:absolute;right:64px;top:64px;height:150px}}</style><b>RocketGPT</b><img src="{(root / 'rocketgpt-logo.svg').as_uri()}"><h1>“{html.escape(a['claim'].rstrip('.'))}”</h1>
<div class="v"><strong>{a['verdict']}</strong>{len(a['papers'])} published papers checked</div>'''


if __name__ == '__main__':
    every = list(answers())
    (root / 'claims').mkdir(exist_ok=True)
    for a in every:
        (root / f"claims/{a['slug']}.html").write_text(page(a, [o for o in every if o is not a]), encoding='utf-8')
    sitemap = root / 'sitemap.xml'
    text = sitemap.read_text(encoding='utf-8')
    for a in every:
        address = f"{site}/claims/{a['slug']}.html"
        if address not in text:
            text = text.replace('</urlset>', f'  <url>\n    <loc>{address}</loc>\n    <changefreq>yearly</changefreq>\n    <priority>0.7</priority>\n  </url>\n</urlset>')
    sitemap.write_text(text, encoding='utf-8')
    if '--cards' in sys.argv:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--no-sandbox', '--allow-file-access-from-files'])
            view = browser.new_page(viewport={'width': 1200, 'height': 630})
            draft = root / 'claims/.card.html'
            for a in every:
                draft.write_text(card(a), encoding='utf-8'); view.goto(draft.as_uri()); view.wait_for_timeout(250)
                view.screenshot(path=str(root / f"claims/{a['slug']}.png"))
            draft.unlink(); browser.close()
    print(len(every), 'pages')
