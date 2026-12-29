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
  const stopwords = new Set(('a an and are as at be been by can could did do does for from get give good had has have help how i if in into is it its make makes many may me might more most much my need of on or our people really should so some tell than that the their them there these they thing things this to use was we were what when where which who why will with would you your best better about affect effect effects improve increase reduce cause like itself study studies research find found evidence any actually').split(' '));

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
      id: String(work.id || '').split('/').pop(),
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

  // The first search goes by meaning. The others match keywords, for when that one is busy or finds little.
  // A follow-up passes `topic`, the question the conversation started with, to stay on the subject.
  function buildUrls(question, { since, reviews, topic } = {}) {
    const filters = ['has_abstract:true', 'is_retracted:false'];
    if (since) filters.push(`publication_year:${since}-${new Date().getFullYear() + 1}`);
    if (reviews) filters.push('type:review');
    const build = (parameters, extra = []) => `${endpoint}?${new URLSearchParams({
      ...parameters, filter: [...filters, ...extra].join(','), 'per-page': '20', select: fields
    })}`;
    const byKeyword = (query) => build({}, [`title_and_abstract.search:${query}`]);
    const words = keywords(question);
    if (topic) {
      const subject = keywords(topic).slice(0, 2);
      const fresh = words.filter((word) => !subject.includes(word));
      return [
        build({ 'search.semantic': followUpQuery(question, topic) }),
        byKeyword([fresh.length ? `(${fresh.join(' OR ')})` : '', ...subject].filter(Boolean).join(' AND '))
      ];
    }
    return [
      build({ 'search.semantic': question.slice(0, 600) }),
      byKeyword(words.join(' ')),
      byKeyword(words.join(' OR '))
    ];
  }

  // Key terms work better than a sentence here: the new question leads, and two words of the topic keep it on track.
  function followUpQuery(ask, topic) {
    return [...new Set([...keywords(ask), ...keywords(topic).slice(0, 2)])].join(' ');
  }

  /* Finds short forms, such as CPR, that the papers neither use nor write out in full. */
  function missingNames(text, sources) {
    const evidence = sources.filter(Boolean).map((source) => `${source.title} ${source.abstract}`).join('\n').toLowerCase();
    return [...new Set(text.match(/\b[A-Z]{3,6}(?=s?\b)/g) || [])].filter((name) => {
      const [first, ...rest] = name.toLowerCase();
      const last = rest.pop();
      const middle = rest.map((letter) => `(?:[a-z]*[\\s,-]+|[a-z]{4,})${letter}`).join('');
      return !evidence.includes(name.toLowerCase()) && !new RegExp(`\\b${first}${middle}[a-z]*[\\s,-]+${last}[a-z]{2,}`).test(evidence);
    });
  }

  // Small models skip a general warning, so the gap is found here and stated outright.
  function namesNote(question, sources) {
    const names = missingNames(question, sources).join(' or ');
    return names ? `\n\nImportant: none of the papers mention ${names}. Your first sentence must be: "These papers do not mention ${names} by name." Then say what the closest papers found and exactly whom they studied. Do not claim a result for ${names}.` : '';
  }

  // Datasets, corrections and trial registrations have abstracts but no findings.
  const paperTypes = new Set(['', 'article', 'review', 'preprint', 'book', 'book-chapter', 'dissertation', 'report']);
  const isPaper = ({ type, url, title }) => paperTypes.has(type) && !/\/ct1-nct|figshare|clinicaltrials\.gov/i.test(url) && !/^(data and|replication package|correction|erratum)/i.test(title);

  // Keyword matches say little about quality, so well-cited papers move up without burying a close new match.
  const byStanding = (works) => works.map((work, index) => ({ work, score: Math.log10((work.cited_by_count || 0) + 1) - index * 0.08 }))
    .sort((a, b) => b.score - a.score).map(({ work }) => work);

  function pickSources(works, limit = maxSources) {
    const seen = new Set();
    return works.map(toSource).filter((source) => {
      const key = source.title.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
      if (!key || !source.url || !isPaper(source) || source.abstract.length < 120 || seen.has(key)) return false;
      seen.add(key);
      return true;
    }).slice(0, limit);
  }

  /* The closest papers, plus reviews of many studies found a little further down. One popular but weak study is then not the whole story. */
  function pickEvidence(sources, closest, reviews) {
    const near = sources.slice(0, closest);
    const isReview = ({ title, venue, type }) => type === 'review' || /systematic(?:ally)? review|meta-?analy|umbrella review|cochrane/i.test(`${title} ${venue}`);
    const rest = sources.slice(closest);
    const extra = rest.filter(isReview).slice(0, reviews);
    return [...near, ...extra, ...rest.filter((source) => !extra.includes(source)).slice(0, reviews - extra.length)];
  }

  /* Searches by meaning first, and falls back to matching keywords when that is unavailable or finds little. */
  async function findSources(question, options = {}, signal) {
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
        const works = (await response.json()).results || [];
        const found = pickSources(url.includes('search.semantic') ? works : byStanding(works), options.limit);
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

  /* Loads papers again by their index numbers, in order. Used by shared answers, so nobody can slip in a made-up paper. */
  async function loadSources(ids, signal) {
    const wanted = ids.filter((id) => /^W\d{1,12}$/.test(id)).slice(0, 40);
    if (!wanted.length) return [];
    const query = new URLSearchParams({ filter: `ids.openalex:${wanted.join('|')}`, 'per-page': '50', select: fields });
    const response = await fetch(`${endpoint}?${query}`, { signal });
    if (!response.ok) throw new Error(`The paper index is unavailable right now (HTTP ${response.status}).`);
    const found = new Map(((await response.json()).results || []).map(toSource).map((source) => [source.id, source]));
    return ids.map((id) => found.get(id) || {
      id, title: 'This paper is no longer in the index', year: null, authors: '', venue: '', type: '', citations: 0, url: 'https://openalex.org/', freeUrl: '', abstract: ''
    });
  }

  /* ---------- Checking claims ---------- */

  // Full stops inside a shortened word, as in "D.A.R.E." or "e.g.", do not end a sentence.
  const dots = /\b(?:\p{L}\.)+(?=\p{L}\.)|\b(?:\p{L}\.){2,}(?=\s+[\p{Ll}\d(]|[,;)])|(?<=\.)\p{L}\.(?=\s+[\p{Ll}\d(]|[,;)])|\b(?:vs|al|Dr|Prof|St|approx|Fig)\.(?=\s)/gu;
  const sentencesIn = (text) => (text.replace(/\s+/g, ' ').replace(dots, (word) => word.replaceAll('.', '\u2024')).match(/[^.!?]+(?:[.!?](?=\d)[^.!?]*)*(?:[.!?]+["”’)]*|$)/g) || []).map((part) => part.replaceAll('\u2024', '.').trim()).filter(Boolean);

  /* Picks the statements in a text that a study could settle, keeping their order. */
  function pickClaims(text, limit = 4) {
    const lines = text.split(/\n+/).map((line) => line.replace(/^\s*(?:[-*•>#]+|\d+[.)])\s*/, '').replace(/[*_`]+/g, '').replace(/\[\d[\d,\s]*\]|https?:\/\/\S+/g, '').trim());
    const sentences = [...new Set(lines.flatMap(sentencesIn))].filter((sentence) => sentence.length <= 400);
    if (sentences.length <= 1) return sentences.length ? sentences : text.trim() ? [clip(text.trim(), 400)] : [];
    const effect = /\b(caus|increas|decreas|reduc|improv|prevent|lead|linked|associat|boost|lower|rais|cure|treat|help|harm|kill|protect|affect|damag|predict|makes?|more|less|better|worse|than|faster|doubl)/i;
    const score = (sentence) => {
      const words = sentence.split(/\s+/).length;
      if (words < 3 || (words < 4 && !effect.test(sentence)) || /\?$/.test(sentence)) return 0;
      return 1
        + (effect.test(sentence) ? 2 : 0)
        + (/\d/.test(sentence) ? 1 : 0)
        + (/\b(stud(y|ies)|research|trial|scientists|evidence|percent)\b|%/i.test(sentence) ? 1 : 0)
        - (/\b(I|my|we|our|you should|let me|here'?s|thanks|follow|subscribe|in conclusion|overall)\b/i.test(sentence) ? 1.5 : 0);
    };
    return sentences.map((sentence, index) => ({ sentence, index, value: score(sentence) })).filter(({ value }) => value > 0)
      .sort((a, b) => b.value - a.value || a.index - b.index).slice(0, limit).sort((a, b) => a.index - b.index).map(({ sentence }) => sentence);
  }

  const verdicts = ['Supported', 'Mixed', 'Contradicted', 'Not enough evidence'];

  function buildCheck(claims, sources, room = Infinity) {
    const list = claims.map(({ text, papers }, index) => `${index + 1}. ${text}\n   Papers found for it: ${papers.length ? papers.map((number) => `[${number}]`).join(' ') : 'none'}`).join('\n');
    const about = (index) => claims.filter(({ papers }) => papers.includes(index + 1)).map(({ text }) => text).join(' ');
    return `Papers:
${listPapers(sources, room - list.length - 2100, false, (abstract, length, index) => gist(abstract, about(index), length))}

End of papers.

Check each claim below against these abstracts only. The claims may be wrong. Do not use what you already believe.

Claims:
${list}

Rules:
- Weigh all the papers found for a claim together. Reviews of many studies and large trials count for more than one small or old study.
- Supported: most of the evidence backs the claim, for the people and the size it names.
- Contradicted: the claim was tested and most of the evidence found no such effect or link, or found the opposite. This holds even when the authors ask for more research, or when one small study or subgroup differed.
- Mixed: there is good evidence on both sides, or one part of the claim is right and another part is wrong.
- Not enough evidence: no abstract tests the claim.
- Judge only what the claim says. A finding about a different outcome, group or product does not change the verdict.
- Say what the papers found and in whom, in plain words, and end with the paper numbers in square brackets.

Answer with exactly one numbered line per claim, in this shape:

1. <Supported, Mixed, Contradicted or Not enough evidence>: <what the papers found, in one or two sentences> [n]`;
  }

  /* Models also cite papers as [1-5], [1; 2] or 【1】. Everything else here expects [1, 2, 3]. Years such as [2010-2015] stay as they are. */
  const plainCitations = (text) => text.replace(/[[【]\s*(\d[\d,;\s\u2010-\u2015-]*)[\]】]/g, (whole, inside) => {
    const numbers = inside.replace(/\s*[\u2010-\u2015-]+\s*/g, '-').split(/[,;\s]+/).filter(Boolean).flatMap((part) => {
      const [from, to = from] = part.split('-').map(Number);
      return from <= to && to <= 60 ? Array.from({ length: to - from + 1 }, (_, step) => from + step) : [NaN];
    });
    return numbers.every(Number.isFinite) ? `[${[...new Set(numbers)].join(', ')}]` : whole;
  });

  /* Turns the model's lines into the final layout. A verdict that names no paper does not count. */
  function readVerdicts(claims, reply) {
    const found = new Map();
    let current = 0;
    reply.split('\n').forEach((line) => {
      const start = line.match(/^\W*(\d{1,2})[.):]\s*\W{0,3}(supported|mixed(?: evidence)?|contradicted|not supported|not enough evidence)\W{0,4}\s*(.*)$/i);
      if (start) {
        current = Number(start[1]);
        found.set(current, { verdict: start[2].toLowerCase(), text: start[3].trim() });
      } else if (current && line.trim() && !/^#/.test(line)) {
        found.get(current).text += ` ${line.trim()}`;
      }
    });
    if (!found.size) return null;
    return claims.map(({ text }, index) => {
      const entry = found.get(index + 1);
      const cited = /\[\d[\d,\s]*\]/.test(entry?.text || '');
      const named = !entry ? '' : /^mixed/.test(entry.verdict) ? 'Mixed' : entry.verdict === 'supported' ? 'Supported' : entry.verdict === 'contradicted' ? 'Contradicted' : '';
      const verdict = named && cited ? named : 'Not enough evidence';
      const why = entry?.text || 'These papers did not settle it.';
      return `## ${text.replace(/\s+/g, ' ')}\n\n**${verdict}.** ${why}`;
    }).join('\n\n');
  }

  // Shortens text from the middle, because the aim is usually at the start and the finding at the end.
  function clip(text, length) {
    if (text.length <= length) return text;
    const head = Math.floor((length - 5) * 0.45);
    return `${text.slice(0, head).trimEnd()} […] ${text.slice(text.length - (length - 5 - head)).trimStart()}`;
  }

  /*
   * Fits an abstract into `length` characters by keeping whole sentences: its conclusion first, then those that report a
   * result on the claim's subject. A claim check can then weigh more papers in the same space.
   */
  function gist(abstract, claim, length) {
    if (abstract.length <= length) return abstract;
    const sentences = sentencesIn(abstract);
    const wanted = keywords(claim).map((word) => word.slice(0, 6));
    const value = (sentence, index) => (index === sentences.length - 1 ? 4 : 0)
      + (/\b(conclu|found|results?|showed|significant|associated|evidence|no (?:difference|effect))/i.test(sentence) ? 2 : 0)
      + wanted.filter((word) => sentence.toLowerCase().includes(word)).length + index / sentences.length;
    const kept = new Set();
    let used = 0;
    sentences.map((sentence, index) => ({ sentence, index, value: value(sentence, index) })).sort((a, b) => b.value - a.value)
      .forEach(({ sentence, index }) => {
        if (used + sentence.length + 3 > length) return;
        kept.add(index);
        used += sentence.length + 3;
      });
    if (used < length / 3) return clip(abstract, length);
    return sentences.map((sentence, index) => (kept.has(index) ? sentence : '…')).filter((part, index, all) => part !== '…' || all[index - 1] !== '…').join(' ');
  }

  // Lists every paper within `room` characters, shortening only the longest abstracts when they do not all fit.
  // Author names are left out on purpose: given names, the model writes those instead of the paper numbers.
  function listPapers(sources, room = Infinity, newestFirst = false, shorten = clip) {
    let longest = maxAbstract;
    const write = () => sources.map((source, index) => source
      && `[${index + 1}] ${source.title} (${[source.year, source.type].filter(Boolean).join(', ')})\n${shorten(source.abstract, longest, index)}`).filter(Boolean)[newestFirst ? 'reverse' : 'slice']().join('\n\n');
    let list = write();
    while (list.length > room && longest > 300) {
      longest -= 50;
      list = write();
    }
    return list;
  }

  function buildPrompt(question, sources, room = Infinity) {
    const papers = listPapers(sources, room - question.length - 1500);
    // The papers come first: small models follow instructions best when they are the last thing they read.
    return `Papers:
${papers}

End of papers.

Answer this research question using only the paper abstracts above.
Question: ${question}

Rules:
- Every sentence ends with the number of its paper in square brackets. Use two or three numbers when papers agree, never more than three.
- Say what kind of study it is instead of naming its authors or title.
- Use only facts and numbers that are in these abstracts, exactly as given.
- Give both sides when papers disagree. If the papers do not answer the question, say so in the first sentence.
- Skip papers that do not bear on the question.
- Use plain language, and explain any technical term you cannot avoid.

Fill in this shape, keeping both headings and the line breaks. Replace everything in angle brackets, and use three to five findings and two or three limits:

<direct answer in two sentences> [n]

## What the papers found

- <one finding in one or two sentences> [n]
- <a different finding> [n]
- <a finding that points the other way, if there is one> [n]

## Where the evidence is weak

- <a gap, limit or disagreement stated in the abstracts, in one sentence> [n]
- <another limit> [n]${namesNote(question, sources)}`;
  }

  /* In a long conversation, keeps the newest papers and the ones already cited. Gaps hold the numbering in place. */
  function relevantSources(sources, replies, limit = 15) {
    if (sources.length <= limit) return sources;
    const cited = [...replies].reverse().flatMap((reply) => (reply.match(/\[[\d,\s]+\]/g) || []).flatMap((mark) => mark.match(/\d+/g))).map(Number);
    const newest = sources.map((_, index) => index + 1).reverse();
    const keep = new Set([...new Set([...newest.slice(0, 5), ...cited, ...newest])].slice(0, limit));
    return sources.map((source, index) => (keep.has(index + 1) ? source : null));
  }

  // `earlier` is passed when the follow-up brought in new papers: only the gist, since given a whole earlier answer
  // a small model repeats it.
  function buildFollowUp(request, sources, room = Infinity, earlier = null) {
    const context = earlier ? `Earlier question: ${clip(earlier.ask, 400)}\nAlready answered: ${clip(earlier.reply.split('\n')[0], 400)}\n\n` : '';
    return `Papers:
${listPapers(sources, room - request.length - context.length - 1400, Boolean(earlier))}

End of papers.

${context}Follow-up: ${request}
${earlier ? `\nAnswer only the follow-up, starting from what is new in it. Do not repeat the earlier answer. If the papers only partly cover the people or thing asked about, say which part.\n` : ''}
Answer the follow-up using only the abstracts above, and mainly the ones closest to it.

Rules:
- Every sentence ends with the number of its paper in square brackets. Never use more than three numbers together.
- Refer to studies by what they are, such as "a trial with nurses", never as "paper 3".
- Use only facts and numbers that are in these abstracts. Say in whom or what each was found.

Fill in this shape, keeping the line breaks. Replace everything in angle brackets:

<direct answer in one or two sentences> [n]

- <a finding behind that answer> [n]
- <a different finding> [n]
- <a gap or limit> [n]${namesNote(request, sources)}`;
  }

  const root = (word) => word.toLowerCase().slice(0, 6);
  const numbersIn = (text) => (text.replace(/(\d),(?=\d{3})/g, '$1').match(/\d+(?:\.\d+)?/g) || []);

  /*
   * Compares one sentence with the abstracts it cites. This catches invented figures and unrelated citations by
   * matching numbers and words. It cannot tell whether the meaning is right.
   */
  // Saying that the papers leave something out needs no source of its own.
  const statesGap = (text) => /^(these|the) (papers|studies|abstracts) do not mention\b/i.test(text.trim())
    || /\b(papers|studies|abstracts|trials|reviews?)\b[^.]*\b(do|does|did) not (specifically )?(mention|address|study|cover|include)\b/i.test(text);

  function checkPoint(text, cited) {
    const gap = statesGap(text);
    if (gap && !cited.length) return { status: 'ok', reason: '' };
    if (!cited.length) return { status: 'unsourced', reason: 'No paper is linked to this point.' };
    const evidence = cited.map((source) => `${source.title} ${source.year || ''} ${source.abstract}`).join(' ');
    const known = new Set(numbersIn(evidence));
    const missing = [...new Set(numbersIn(text))].filter((number) => Number(number) > 9 && !known.has(number));
    if (missing.length) {
      return { status: 'check', reason: `${missing.join(', ')} ${missing.length > 1 ? 'are' : 'is'} not in the linked abstract${cited.length > 1 ? 's' : ''}.` };
    }
    const unnamed = missingNames(text, cited);
    if (unnamed.length && !gap) {
      return { status: 'check', reason: `The linked abstract${cited.length > 1 ? 's do' : ' does'} not mention ${unnamed.join(' or ')}.` };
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

  /* Removes the template's angle brackets when the model leaves them around a sentence. */
  /* Also gives each finding its own bullet when several are run together. */
  const tidy = (text) => plainCitations(text).replace(/(^|\n)([-*]\s+)?<(?=[\p{Lu}\d])([^<>\n]*)(?:>|(?=\n|$))/gu, '$1$2$3')
    .split('\n').map((line) => (/^[-*]\s/.test(line) ? line.replace(/(\[\d[\d,\s]*\]\.?)\s+(?=\p{Lu})/gu, '$1\n- ') : line)).join('\n');

  /* Drops the question when the model repeats it before answering. */
  function trimEcho(answer, question) {
    const [first, ...rest] = answer.split('\n');
    const bare = (text) => text.toLowerCase().replace(/^question:/, '').replace(/[^\p{L}\p{N}]/gu, '');
    return rest.length && bare(first) === bare(question) ? rest.join('\n').trim() : answer;
  }

  return { loadSources, pickClaims, buildCheck, readVerdicts, verdicts, sentencesIn, tidy, trimEcho, buildPrompt, buildFollowUp, clip, followUpQuery, gist, missingNames, pickEvidence, relevantSources, buildUrls, checkPoint, listPapers, findSources, formatReferences, keywords, pickSources, readAbstract };
});
