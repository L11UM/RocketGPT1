/* Finds published papers for a question through OpenAlex (https://openalex.org) and prepares them for the model. */
((root, factory) => {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.RocketResearch = api;
})(typeof self === 'undefined' ? this : self, () => {
  'use strict';

  const endpoint = 'https://api.openalex.org/works';
  const fields = 'id,doi,title,publication_year,authorships,primary_location,open_access,cited_by_count,type,abstract_inverted_index';
  const maxSources = 10;
  const maxAbstract = 2400;
  const stopwords = new Set(('a an and are as at be been by can could did do does for from get give good had has have help how i if in into is it its make makes many may me might more most much my need of on or our people really should so some tell than that the their them there these they thing things this to use was we were what when where which who why will with would you your best better about affect effect effects').split(' '));

  function keywords(question) {
    const words = question.toLowerCase().match(/[\p{L}\p{N}][\p{L}\p{N}-]*/gu) || [];
    const useful = [...new Set(words.filter((word) => word.length > 1 && !stopwords.has(word)))];
    return (useful.length ? useful : words).slice(0, 7);
  }

  function readAbstract(index) {
    if (!index) return '';
    const words = [];
    Object.entries(index).forEach(([word, positions]) => positions.forEach((position) => { words[position] = word; }));
    return words.join(' ').replace(/\s+/g, ' ').replace(/^abstract[:.\s]+/i, '').trim();
  }

  const plain = (text) => String(text || '').replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim();
  const webUrl = (url) => (/^https?:\/\//i.test(url || '') ? url : '');

  function toSource(work) {
    const authors = (work.authorships || []).map((entry) => entry.author?.display_name).filter(Boolean);
    return {
      title: plain(work.title),
      year: work.publication_year || null,
      authors: authors.length > 2 ? `${authors[0]} et al.` : authors.join(' and '),
      venue: plain(work.primary_location?.source?.display_name),
      type: work.type || '',
      citations: work.cited_by_count || 0,
      url: webUrl(work.doi) || webUrl(work.primary_location?.landing_page_url) || webUrl(work.id),
      freeUrl: work.open_access?.is_oa ? webUrl(work.open_access.oa_url) : '',
      abstract: plain(readAbstract(work.abstract_inverted_index))
    };
  }

  function buildUrls(question, { since, reviews } = {}) {
    const filters = ['has_abstract:true', 'is_retracted:false'];
    if (since) filters.push(`publication_year:${since}-${new Date().getFullYear() + 1}`);
    if (reviews) filters.push('type:review');
    const build = (parameters, extra = []) => `${endpoint}?${new URLSearchParams({
      ...parameters, filter: [...filters, ...extra].join(','), 'per-page': '20', select: fields
    })}`;
    return [
      build({ 'search.semantic': question.slice(0, 600) }),
      build({}, [`title_and_abstract.search:${keywords(question).join(' ')}`])
    ];
  }

  function pickSources(works) {
    const seen = new Set();
    return works.map(toSource).filter((source) => {
      const key = source.title.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
      if (!key || !source.url || source.abstract.length < 120 || seen.has(key)) return false;
      seen.add(key);
      return true;
    }).slice(0, maxSources);
  }

  /* Searches by meaning first, and falls back to matching keywords when that is unavailable or finds little. */
  async function findSources(question, options, signal) {
    let sources = [];
    let failure;
    for (const url of buildUrls(question, options)) {
      try {
        const response = await fetch(url, { signal });
        if (!response.ok) {
          throw new Error(response.status === 429
            ? 'The paper index has reached its free limit for your connection today. It resets at midnight UTC.'
            : `The paper index is unavailable right now (HTTP ${response.status}).`);
        }
        const found = pickSources((await response.json()).results || []);
        if (found.length > sources.length) sources = found;
        if (sources.length >= 4) return sources;
      } catch (error) {
        if (error.name === 'AbortError') throw error;
        failure = error.name === 'TypeError' ? new Error('Could not reach the paper index. Check your connection and try again.') : error;
      }
    }
    if (!sources.length && failure) throw failure;
    return sources;
  }

  function listPapers(sources, start = 1) {
    return sources.map((source, index) => {
      const text = source.abstract.length > maxAbstract ? `${source.abstract.slice(0, maxAbstract)}…` : source.abstract;
      return `[${index + start}] ${source.title} (${[source.authors, source.year, source.type].filter(Boolean).join(', ')})\n${text}`;
    }).join('\n\n');
  }

  function buildPrompt(question, sources) {
    const papers = listPapers(sources);
    // The papers come first: small models follow instructions best when they are the last thing they read.
    return `Papers:
${papers}

End of papers.

Answer this research question using only the paper abstracts above.
Question: ${question}

Write all three parts, in this order:
1. A direct answer in two or three sentences, with no heading. Do not repeat the question.
2. The heading "## What the papers found", then three to five bullets. Group papers that agree into one bullet instead of giving each paper its own.
3. The heading "## Where the evidence is weak", then one to three bullets on disagreements, gaps or limits stated in the abstracts.

Rules:
- End every sentence that makes a claim, including the opening answer, with the bracketed number of the paper it came from. Use only the numbers listed.
- Put the bracketed number last, just before the full stop. Never start a sentence with it; name the kind of study instead.
- Do not add facts, examples or numbers that are not in these abstracts.
- Skip papers that do not bear on the question. If the papers do not answer it, say so plainly in the first sentence.
- Say what kind of evidence each finding is (trial, review, survey, animal study) when the abstract says so.
- Use plain language a non-specialist can follow, and explain any technical term you cannot avoid.`;
  }

  const root = (word) => word.toLowerCase().slice(0, 6);
  const numbersIn = (text) => (text.replace(/(\d),(?=\d{3})/g, '$1').match(/\d+(?:\.\d+)?/g) || []);

  /*
   * Compares one sentence with the abstracts it cites. This catches invented figures and unrelated citations by
   * matching numbers and words. It cannot tell whether the meaning is right.
   */
  function checkPoint(text, cited) {
    if (!cited.length) return { status: 'unsourced', reason: 'No paper is linked to this point.' };
    const evidence = cited.map((source) => `${source.title} ${source.year || ''} ${source.abstract}`).join(' ');
    const known = new Set(numbersIn(evidence));
    const missing = [...new Set(numbersIn(text))].filter((number) => Number(number) > 9 && !known.has(number));
    if (missing.length) {
      return { status: 'check', reason: `${missing.join(', ')} ${missing.length > 1 ? 'are' : 'is'} not in the linked abstract${cited.length > 1 ? 's' : ''}.` };
    }
    const words = [...new Set((text.match(/\p{L}{5,}/gu) || []).filter((word) => !stopwords.has(word.toLowerCase())).map(root))];
    const vocabulary = new Set((evidence.match(/\p{L}{4,}/gu) || []).map(root));
    const shared = words.filter((word) => vocabulary.has(word)).length;
    if (words.length >= 4 && shared / words.length < 0.3) {
      return { status: 'check', reason: 'This shares few words with the linked paper.' };
    }
    return { status: 'ok', reason: '' };
  }

  function formatReferences(sources) {
    return sources.map((source, index) => `[${index + 1}] ${[
      source.authors, source.year ? `(${source.year})` : '', `${source.title}.`, source.venue ? `${source.venue}.` : '', source.url
    ].filter(Boolean).join(' ')}`).join('\n');
  }

  /* Drops the question when the model repeats it before answering. */
  function trimEcho(answer, question) {
    const [first, ...rest] = answer.split('\n');
    const bare = (text) => text.toLowerCase().replace(/^question:/, '').replace(/[^\p{L}\p{N}]/gu, '');
    return rest.length && bare(first) === bare(question) ? rest.join('\n').trim() : answer;
  }

  return { trimEcho, buildPrompt, buildUrls, checkPoint, listPapers, findSources, formatReferences, keywords, pickSources, readAbstract };
});
