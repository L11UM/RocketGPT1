const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { Readable } = require('node:stream');
const { buildFallbackReply, buildSystemInstruction, buildCurrentDateReply, handleChat, handleFeedback, resolvePublicFile } = require('./server.js');
const research = require('./rocket-research.js');

test('system instruction includes the current date in UTC', () => {
  const instruction = buildSystemInstruction(new Date('2026-10-21T12:00:00.000Z'));
  assert.match(instruction, /current date: 2026-10-21 \(UTC\)/i);
  assert.match(instruction, /never substitute a date or year inferred from training data/i);
  assert.match(instruction, /Do not invent facts, sources, capabilities, or actions/);
  assert.match(instruction, /If the user corrects an earlier answer, re-check it/i);
  assert.match(instruction, /Web search is not enabled/);
  assert.match(buildSystemInstruction(new Date('2026-10-21T12:00:00.000Z'), true), /cite important factual claims with the provided source links/);
  assert.match(buildSystemInstruction(new Date('2026-10-21T12:00:00.000Z'), false, true), /VIRAL MODE IS ON/);
});

test('buildCurrentDateReply gives the actual date for direct current date and year questions', () => {
  const date = new Date('2026-10-21T12:00:00.000Z');
  assert.equal(buildCurrentDateReply('What year is it?', date), 'The current date is 2026-10-21 (UTC), so the current year is 2026.');
  assert.equal(buildCurrentDateReply('Is it 2024?', date), 'The current date is 2026-10-21 (UTC), so the current year is 2026.');
  assert.equal(buildCurrentDateReply('Was it 2024 when the movie came out?', date), null);
});

test('buildFallbackReply answers simple arithmetic', () => {
  assert.match(buildFallbackReply('What is 2 + 2?'), /4/);
});

test('buildFallbackReply answers identity questions', () => {
  const reply = buildFallbackReply('Who are you?');
  assert.match(reply, /Rocket/i);
  assert.match(reply, /help/i);
});

test('handleFeedback stores only a valid rating and server timestamp', async () => {
  const previousFeedbackFile = process.env.FEEDBACK_FILE;
  const tempDir = await fs.mkdtemp(path.join(os.tmpdir(), 'rocket-feedback-test-'));
  const feedbackFile = path.join(tempDir, 'ratings.jsonl');
  process.env.FEEDBACK_FILE = feedbackFile;

  function makeRequest(body) {
    return Readable.from([JSON.stringify(body)]);
  }

  function makeResponse() {
    return {
      req: { headers: {} },
      writeHead(status) {
        this.status = status;
      },
      end(body) {
        this.body = JSON.parse(body);
      }
    };
  }

  try {
    const response = makeResponse();
    await handleFeedback(makeRequest({
      rating: 'helpful',
      prompt: 'Do not store this prompt',
      reply: 'Do not store this reply'
    }), response);
    assert.equal(response.status, 201);
    assert.deepEqual(response.body, { received: true });

    const records = (await fs.readFile(feedbackFile, 'utf8')).trim().split('\n').map((line) => JSON.parse(line));
    assert.equal(records.length, 1);
    assert.equal(records[0].rating, 'helpful');
    assert.match(records[0].submittedAt, /^\d{4}-\d\d-\d\dT/);
    assert.deepEqual(Object.keys(records[0]).sort(), ['rating', 'submittedAt']);

    const invalidResponse = makeResponse();
    await handleFeedback(makeRequest({ rating: 'neutral' }), invalidResponse);
    assert.equal(invalidResponse.status, 400);
  } finally {
    if (previousFeedbackFile === undefined) delete process.env.FEEDBACK_FILE;
    else process.env.FEEDBACK_FILE = previousFeedbackFile;
    await fs.rm(tempDir, { recursive: true, force: true });
  }
});

test('handleChat reports missing OpenAI configuration instead of returning a fake AI answer', async () => {
  const previousApiKey = process.env.OPENAI_API_KEY;
  delete process.env.OPENAI_API_KEY;
  const request = Readable.from([JSON.stringify({
    messages: [{ role: 'user', content: 'Make a project plan.' }]
  })]);
  const response = {
    req: { headers: {} },
    writeHead(status) {
      this.status = status;
    },
    end(body) {
      this.body = JSON.parse(body);
    }
  };

  try {
    await handleChat(request, response);
    assert.equal(response.status, 503);
    assert.match(response.body.error, /OPENAI_API_KEY/);
    assert.equal(response.body.reply, undefined);
  } finally {
    if (previousApiKey === undefined) delete process.env.OPENAI_API_KEY;
    else process.env.OPENAI_API_KEY = previousApiKey;
  }
});

test('handleChat sends Responses API requests to OpenAI and extracts web citations', async () => {
  const previousEnvironment = {
    apiKey: process.env.OPENAI_API_KEY,
    model: process.env.OPENAI_MODEL
  };
  const originalFetch = global.fetch;
  let capturedRequest;
  process.env.OPENAI_API_KEY = 'test-key';
  process.env.OPENAI_MODEL = 'gpt-6-luna';
  global.fetch = async (url, options) => {
    capturedRequest = { url, options };
    return new Response(JSON.stringify({
      output: [{
        type: 'message',
        role: 'assistant',
        content: [{
          type: 'output_text',
          text: 'Hello from the configured model.',
          annotations: [
            { type: 'url_citation', url: 'https://example.com/article', title: 'Example article' },
            { type: 'url_citation', url: 'javascript:alert(1)', title: 'Unsafe citation' }
          ]
        }]
      }]
    }), { status: 200 });
  };

  const request = Readable.from([JSON.stringify({
    messages: [
      { role: 'user', content: 'Earlier question' },
      { role: 'assistant', content: 'Earlier answer' },
      { role: 'user', content: 'Latest question' }
    ],
    search: true,
    viralMode: true
  })]);
  const response = {
    req: { headers: {} },
    writeHead(status) {
      this.status = status;
    },
    end(body) {
      this.body = JSON.parse(body);
    }
  };

  try {
    await handleChat(request, response);
    assert.equal(response.status, 200);
    assert.equal(response.body.reply, 'Hello from the configured model.');
    assert.deepEqual(response.body.citations, [{
      title: 'Example article',
      url: 'https://example.com/article'
    }]);
    assert.equal(capturedRequest.url, 'https://api.openai.com/v1/responses');
    assert.equal(capturedRequest.options.headers.Authorization, 'Bearer test-key');
    const requestBody = JSON.parse(capturedRequest.options.body);
    assert.equal(requestBody.model, 'gpt-6-luna');
    assert.equal(requestBody.store, false);
    assert.deepEqual(requestBody.tools, [{ type: 'web_search' }]);
    assert.deepEqual(requestBody.input.map(({ role }) => role), ['user', 'assistant', 'user']);
    assert.match(requestBody.instructions, /Web search is enabled for this request/);
    assert.match(requestBody.instructions, /VIRAL MODE IS ON/);
  } finally {
    global.fetch = originalFetch;
    if (previousEnvironment.apiKey === undefined) delete process.env.OPENAI_API_KEY;
    else process.env.OPENAI_API_KEY = previousEnvironment.apiKey;
    if (previousEnvironment.model === undefined) delete process.env.OPENAI_MODEL;
    else process.env.OPENAI_MODEL = previousEnvironment.model;
  }
});

test('resolvePublicFile serves site files and hides private ones', () => {
  for (const url of ['/', '/rocketgpt.html?tool=research', '/assets/pdfjs/pdf.min.mjs', '/blog/posts.json', '/pwa-icon-192.png']) {
    assert.ok(resolvePublicFile(url), url);
  }
  for (const url of ['/.env.example', '/%2eenv.example', '/.git/config', '/assets/../.git/config', '/../package.json', '/server.js', '/SERVER.JS', '//server.js', '/scripts/publish_daily_blog.py', '/MakingGPT/README.md', '/README.md', '/%E0%A4%A']) {
    assert.equal(resolvePublicFile(url), null, url);
  }
});

test('research search asks by meaning first, then by keywords, using filters both support', () => {
  const [semantic, keyword] = research.buildUrls('Does remote work make people more productive?', { since: 2023, reviews: true })
    .map((url) => new URL(url).searchParams);
  assert.equal(semantic.get('search.semantic'), 'Does remote work make people more productive?');
  assert.match(semantic.get('filter'), /publication_year:2023-\d{4},type:review/);
  assert.match(keyword.get('filter'), /title_and_abstract\.search:remote work productive$/);
  assert.doesNotMatch(semantic.get('filter'), /from_publication_date/);
});

test('research sources are rebuilt from the index, deduplicated and limited to safe links', () => {
  const text = 'Abstract: ' + 'Sleep helped memory in this small trial of adults. '.repeat(5);
  const index = {};
  text.trim().split(' ').forEach((word, position) => (index[word] ||= []).push(position));
  const work = { title: 'Sleep and <i>memory</i>', doi: 'https://doi.org/10.1/a', abstract_inverted_index: index, open_access: { is_oa: true, oa_url: 'javascript:alert(1)' } };
  const sources = research.pickSources([work, { ...work, title: 'Sleep and memory' }, { title: 'No abstract', doi: 'https://doi.org/10.1/b' }]);
  assert.equal(sources.length, 1);
  assert.equal(sources[0].title, 'Sleep and memory');
  assert.match(sources[0].abstract, /^Sleep helped memory/);
  assert.equal(sources[0].freeUrl, '');
});

test('citation check flags missing sources, invented figures and unrelated papers', () => {
  const paper = { title: 'Remote work and productivity', year: 2024, abstract: 'In a trial of 1,612 employees, hybrid working had no effect on performance ratings and cut resignations by 33%.' };
  const status = (text, cited = [paper]) => research.checkPoint(text, cited).status;
  assert.equal(status('Hybrid working cut resignations by 33% among 1,612 employees, with no effect on performance ratings.'), 'ok');
  assert.equal(status('Hybrid working cut resignations by 47% in the trial of employees.'), 'check');
  assert.equal(status('Spaced practice strengthens hippocampal memory consolidation during overnight sleep.'), 'check');
  assert.equal(status('Hybrid working cut resignations.', []), 'unsourced');
});

test('trimEcho removes a repeated question and nothing else', () => {
  assert.equal(research.trimEcho('**Does it work?**\n\nMostly [1].', 'Does it work?'), 'Mostly [1].');
  assert.equal(research.trimEcho('Mostly [1].\nMore.', 'Does it work?'), 'Mostly [1].\nMore.');
});

test('research prompt holds no sample findings that a model could repeat as fact', () => {
  const prompt = research.buildPrompt('Does it work?', [{ title: 'A paper', authors: 'A. Author', year: 2025, type: 'article', abstract: 'Text.' }]);
  const instructions = prompt.split('End of papers.')[1];
  assert.match(instructions, /Question: Does it work\?/);
  assert.doesNotMatch(instructions, /\[\d+\]/);
});

test('papers are numbered, and long abstracts are shortened from the middle to fit', () => {
  const abstract = `START ${'filler words here '.repeat(100)} END`;
  const papers = Array.from({ length: 14 }, (_, index) => ({ title: `Paper ${index + 1}`, year: 2024, abstract }));
  const prompt = research.buildFollowUp('Does it last?', papers, 12000);
  assert.ok(prompt.length <= 12000);
  assert.match(prompt, /\[14\] Paper 14/);
  assert.equal(prompt.match(/START/g).length, 14);
  assert.equal(prompt.match(/ END/g).length, 14);
  assert.ok(research.buildPrompt('Does it last?', papers, 12000).length <= 12000);
});

test('evidence for a claim is the closest papers plus reviews found further down', () => {
  const papers = ['One', 'Two', 'Three', 'Four', 'Five: a systematic review', 'Six', 'Seven'].map((title, index) => ({ title, venue: '', type: index === 6 ? 'review' : 'article' }));
  assert.deepEqual(research.pickEvidence(papers, 3, 2).map(({ title }) => title), ['One', 'Two', 'Three', 'Five: a systematic review', 'Seven']);
  assert.deepEqual(research.pickEvidence(papers.slice(0, 4), 3, 2).map(({ title }) => title), ['One', 'Two', 'Three', 'Four']);
});

test('a three-word claim about an effect is picked, and a three-word remark is not', () => {
  assert.deepEqual(research.pickClaims('Laetrile cures cancer. That was fun. Statins reduce heart attacks.'), ['Laetrile cures cancer.', 'Statins reduce heart attacks.']);
});

test('a claim with a dotted abbreviation stays whole', () => {
  assert.deepEqual(research.pickClaims('The D.A.R.E. program prevents drug use among teenagers. Trees lower air temperature in the U.S. Then more.'),
    ['The D.A.R.E. program prevents drug use among teenagers.', 'Trees lower air temperature in the U.S.']);
});

test('tidy strips leftover template brackets, also while a sentence is still arriving', () => {
  assert.equal(research.tidy('<Results are mixed.> [1]\n\n- <One trial found gains> [2]\n- p < 0.05 [3]'), 'Results are mixed. [1]\n\n- One trial found gains [2]\n- p < 0.05 [3]');
  assert.equal(research.tidy('<Results are'), 'Results are');
});

test('a named thing missing from the linked abstract is flagged, and initials of a written-out name are not', () => {
  const paper = { title: 'Spacing for physicians', year: 2024, abstract: 'Spaced repetition improved long-term retention among physicians in a randomized controlled trial of medical knowledge.' };
  assert.match(research.checkPoint('Spaced repetition improves long-term retention of skills like CPR.', [paper]).reason, /not mention CPR/);
  assert.equal(research.checkPoint('An RCT found spaced repetition improved long-term retention among physicians.', [paper]).status, 'ok');
});

test('a follow-up search leads with the new question and keeps the topic', () => {
  assert.equal(research.followUpQuery('Does it work for learning practical skills like CPR?', 'Does spaced repetition improve long-term memory?').includes('cpr spaced repetition'), true);
});

test('short forms count as mentioned when the paper writes them out', () => {
  const paper = (abstract) => [{ title: 'Training', abstract }];
  assert.deepEqual(research.missingNames('Does it help with CPR?', paper('Retention of cardiopulmonary resuscitation skills.')), []);
  assert.deepEqual(research.missingNames('Does an MRI help?', paper('We used magnetic resonance imaging.')), []);
  assert.deepEqual(research.missingNames('Does it help with CPR?', paper('Compared results across classes.')), ['CPR']);
  assert.match(research.buildFollowUp('Does it help with CPR?', paper('Vocabulary study.')), /none of the papers mention CPR/);
  assert.doesNotMatch(research.buildFollowUp('Does it help with CPR?', paper('CPR training study.')), /none of the papers mention/);
});

test('long conversations keep the newest and the cited papers, with their numbers unchanged', () => {
  const papers = Array.from({ length: 24 }, (_, index) => ({ title: `Paper ${index + 1}`, year: 2024, abstract: 'Text.' }));
  const kept = research.relevantSources(papers, ['Found gains [2]. Also seen elsewhere [3, 4].']);
  assert.equal(kept.length, 24);
  assert.equal(kept.filter(Boolean).length, 15);
  assert.ok(kept[1] && kept[2] && kept[3] && kept[23] && !kept[0]);
  assert.match(research.buildFollowUp('And now?', kept), /\[24\] Paper 24/);
  assert.doesNotMatch(research.buildFollowUp('And now?', kept), /\[1\] /);
});

test('when meaning search is busy, a follow-up still searches for the new part within the topic', () => {
  const [, keyword] = research.buildUrls('What about shift workers like EMTs and nurses?', { topic: 'Does exercise improve sleep quality?' }).map((url) => new URL(url).searchParams.get('filter'));
  assert.match(keyword, /title_and_abstract\.search:\(shift OR workers OR emts OR nurses\) AND exercise AND sleep$/);
  assert.deepEqual(research.missingNames('What about EMTs?', [{ title: 'Nurses', abstract: 'Text.' }]), ['EMT']);
});

test('trial registrations and datasets are not treated as papers', () => {
  const work = (title, extra) => ({ title, doi: `https://doi.org/10.1/${title.length}`, type: 'article', abstract_inverted_index: { ['word '.repeat(40)]: [0] }, ...extra });
  const picked = research.pickSources([work('A real trial'), work('Registered only', { doi: 'https://doi.org/10.31525/ct1-nct04105218' }), work('Survey data', { type: 'dataset' })]);
  assert.deepEqual(picked.map(({ title }) => title), ['A real trial']);
});

test('findings run together in one bullet are split', () => {
  assert.equal(research.tidy('- Trial one found gains [1]. A review agreed [2, 3]. Another did not [4].'), '- Trial one found gains [1].\n- A review agreed [2, 3].\n- Another did not [4].');
  assert.equal(research.tidy('Gains were seen [1]. They lasted [2].'), 'Gains were seen [1]. They lasted [2].');
});

test('a follow-up with new papers sends the gist of the earlier answer and lists the new papers first', () => {
  const papers = Array.from({ length: 6 }, (_, index) => ({ title: `Paper ${index + 1}`, year: 2024, abstract: 'Text.' }));
  const prompt = research.buildFollowUp('What about nurses?', papers, 9000, { ask: 'Does it work?', reply: 'Yes, mostly [1].\n\n- A long finding [2].' });
  assert.ok(prompt.indexOf('[6] Paper 6') < prompt.indexOf('[1] Paper 1'));
  assert.match(prompt, /Already answered: Yes, mostly/);
  assert.doesNotMatch(prompt, /A long finding/);
});

test('saying that the papers leave something out is not flagged, but a claim about it is', () => {
  const paper = { title: 'Napping in crews', year: 2018, abstract: 'Scheduled napping reduced sleepiness in emergency medical services personnel during shifts.' };
  assert.equal(research.checkPoint('These papers do not mention EMT by name.', []).status, 'ok');
  assert.equal(research.checkPoint('However, these studies do not address EMTs, though napping reduced sleepiness.', [paper]).status, 'ok');
  assert.equal(research.checkPoint('Napping reduced sleepiness in EMTs during shifts.', [paper]).status, 'check');
  assert.equal(research.checkPoint('Napping helps.', []).status, 'unsourced');
});

test('claim check picks statements a study could test', () => {
  const picked = research.pickClaims('Hi all! Remote work increases productivity by 13%. Do you agree? Meetings cause burnout in most teams.');
  assert.deepEqual(picked, ['Remote work increases productivity by 13%.', 'Meetings cause burnout in most teams.']);
  assert.equal(research.pickClaims(Array.from({ length: 9 }, (_, i) => `Habit number ${i} improves sleep in most adults.`).join(' ')).length, 4);
});

test('claim check never reports support without a cited paper', () => {
  const reply = research.readVerdicts(['A works.', 'B works.', 'C works.', 'D works.'].map((text) => ({ text })),
    '1. Supported: a trial found this [1]\n2. Supported: everyone knows this\n3. Not supported: papers disagree [2]\n4. Contradicted: a review found the opposite [2]');
  const verdicts = [...reply.matchAll(/\*\*([^*.]+)\.\*\*/g)].map((match) => match[1]);
  assert.deepEqual(verdicts, ['Supported', 'Not enough evidence', 'Not enough evidence', 'Contradicted']);
});

test('papers cited as a range still count, and years are left alone', () => {
  const read = (mark) => research.readVerdicts([{ text: 'Zinc helps.' }], research.tidy(`1. Supported: it helped ${mark}`));
  ['[1-5]', '[1\u20135]', '[1 - 5]'].forEach((mark) => assert.match(read(mark), /\*\*Supported\.\*\* it helped \[1, 2, 3, 4, 5\]/));
  assert.match(read('[1; 3]'), /\[1, 3\]/);
  assert.match(read('【2】'), /Supported\.\*\* it helped \[2\]/);
  assert.equal(research.tidy('Between [2010-2015] it rose [1 5].'), 'Between [2010-2015] it rose [1, 5].');
});

test('RocketCheck splits text into the model\'s words and keeps within its limit', async () => {
  const { createTokenizer, maxTokens } = await import('./rocketcheck-core.mjs');
  const tokenizer = createTokenizer(await fs.readFile(path.join(__dirname, 'assets/rocketcheck/vocab.txt'), 'utf8'));
  const { ids, types } = tokenizer.pair('Exercise improves sleep.', 'Sleep improves.');
  assert.deepEqual([ids[0], ids.filter((id) => id === 102).length, types.at(-1)], [101, 2, 1]);
  assert.deepEqual(tokenizer.encode('Café'), tokenizer.encode('cafe'));
  assert.equal(tokenizer.pair('claim', 'word '.repeat(900)).ids.length, maxTokens);
});

test('RocketCheck reads the passages closest to the claim and only decides when it is sure', async () => {
  const { decide, passages } = await import('./rocketcheck-core.mjs');
  const abstract = 'We recruited adults in two cities. Everyone answered a survey about food. Coffee drinkers reported better memory scores. The survey ran online. Funding came from a university grant.';
  assert.match(passages('Coffee improves memory.', abstract)[0], /Coffee drinkers/);
  assert.deepEqual(passages('Coffee improves memory.', ''), []);
  assert.equal(decide([[0.95, 0.02, 0.03], [0.1, 0.1, 0.8]]), 'supports');
  assert.equal(decide([[0.03, 0.95, 0.02]]), 'refutes');
  assert.equal(decide([[0.34, 0.33, 0.33]]), 'unclear');
  assert.equal(decide([]), 'unclear');
  const { question } = await import('./rocketcheck-core.mjs');
  assert.equal(question([[0.3, 0.45, 0.25]]), 'supports', 'a weak doubt does not question a point');
  assert.equal(question([[0.05, 0.9, 0.05]]), 'refutes');
  assert.equal(question([[0.05, 0.1, 0.85]]), 'unclear');
});

test('the training kit is not served', () => {
  assert.equal(resolvePublicFile('/RocketCheck/train.py'), null);
});

test('Rocket Mini asks the way it was trained to be asked', async () => {
  const mini = await import('./rocket-mini-core.mjs');
  const python = await fs.readFile(path.join(__dirname, 'MakingGPT/rocket_mini/mini.py'), 'utf8');
  const trained = [...python.match(/SYSTEM = \(([\s\S]*?)\)\n/)[1].matchAll(/'([^']*)'/g)].map((match) => match[1]).join('');
  assert.equal(mini.system, trained);
  assert.equal(mini.withSources('When?', ['One.', 'Two.']), 'Sources:\n[1] One.\n\n[2] Two.\n\nQuestion: When?');
});

test('Rocket Mini picks the passages that match a question', async () => {
  const { choose, split } = await import('./rocket-mini-core.mjs');
  const text = `${Array.from({ length: 60 }, (_, i) => `Bed ${i} grows carrots and is watered on day ${i}.`).join(' ')} The greenhouse key is kept under the blue pot. ${Array.from({ length: 80 }, (_, i) => `Path ${i} is swept weekly.`).join(' ')}`;
  const passages = split(text);
  assert.ok(passages.length > 4 && passages.every((passage) => passage.split(' ').length <= 180));
  assert.equal(passages.join(' ').replace(/\s+/g, ' '), text);
  assert.ok(choose('Where is the greenhouse key?', passages).some((passage) => passage.includes('blue pot')));
  assert.equal(choose('Summarize this', passages)[0], passages[0]);
});

test('Rocket Mini keeps recent turns and drops old ones that do not fit', async () => {
  const { messagesFor } = await import('./rocket-mini-core.mjs');
  const turns = [{ ask: 'old', reply: 'x'.repeat(9000) }, { ask: 'recent', reply: 'y', passages: ['kept out of history'] }, { ask: 'new', passages: ['p'], reply: '' }];
  const messages = messagesFor(turns, 5000);
  assert.deepEqual(messages.map(({ role }) => role), ['system', 'user', 'assistant', 'user']);
  assert.equal(messages[1].content, 'recent');
  assert.match(messages[3].content, /Sources:\n\[1\] p\n\nQuestion: new$/);
});
