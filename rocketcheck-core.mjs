/*
 * The parts of RocketCheck that need no browser: turning text into the model's tokens, choosing which sentences of an
 * abstract to read, and turning scores into a verdict. RocketCheck/README.md explains how the model was trained.
 */

const classifier = 101;
const separator = 102;
const unknown = 100;
export const maxTokens = 224;

/* The thresholds come from the validation set, not the test set. See RocketCheck/evaluate.py. */
export const thresholds = { supports: 0.4, refutes: 0.4 };

export function createTokenizer(vocabularyText) {
  const vocabulary = new Map(vocabularyText.split('\n').map((token, index) => [token, index]));

  function pieces(word) {
    if (word.length > 100) return [unknown];
    const found = [];
    let start = 0;
    while (start < word.length) {
      let end = word.length;
      let id;
      for (; end > start; end -= 1) {
        id = vocabulary.get((start ? '##' : '') + word.slice(start, end));
        if (id !== undefined) break;
      }
      if (id === undefined) return [unknown];
      found.push(id);
      start = end;
    }
    return found;
  }

  function encode(text) {
    const cleaned = text
      .replace(/[\u0000\ufffd]/g, '')
      .replace(/[\t\n\r]/g, ' ')
      .replace(/[\p{Cc}\p{Cf}]/gu, '')
      .replace(/[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]/g, ' $& ')
      .toLowerCase()
      .normalize('NFD')
      .replace(/\p{Mn}/gu, '');
    // Every punctuation mark, and every ASCII symbol, is a word of its own.
    return cleaned.replace(/[\p{P}!-/:-@[-`{-~]/gu, ' $& ').split(/\s+/u).filter(Boolean).flatMap(pieces);
  }

  return {
    encode,
    pair(claim, evidence) {
      const first = encode(claim);
      const second = encode(evidence);
      const ids = [classifier, ...first, separator, ...second, separator].slice(0, maxTokens);
      return { ids, types: ids.map((_, index) => (index < first.length + 2 ? 0 : 1)) };
    }
  };
}

const splitSentences = (text) => (text.replace(/\s+/g, ' ').match(/[^.!?]+(?:[.!?](?=\d)[^.!?]*)*(?:[.!?]+|$)/g) || []).map((part) => part.trim()).filter((part) => part.length > 12);
const rootsOf = (text) => new Set((text.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) || []).map((word) => word.slice(0, 6)));

/* The model learned on one to three sentences at a time, so an abstract is read in pairs of sentences. */
export function passages(claim, abstract, limit = 5) {
  const sentences = splitSentences(abstract);
  if (sentences.length <= 2) return sentences.length ? [sentences.join(' ')] : [];
  const wanted = rootsOf(claim);
  const conclusion = /\b(conclu|found|result|suggest|show|significant|associated|improv|reduc|increas|decreas|no (?:difference|effect|evidence))/i;
  return sentences.slice(0, -1).map((sentence, index) => `${sentence} ${sentences[index + 1]}`)
    .map((text, index) => {
      const roots = rootsOf(text);
      return { text, index, score: [...wanted].filter((word) => roots.has(word)).length + (conclusion.test(text) ? 0.5 : 0) };
    })
    .sort((a, b) => b.score - a.score || b.index - a.index).slice(0, limit).map(({ text }) => text);
}

/* `scores` holds [supports, refutes, neutral] for each passage of one paper, or of all papers cited together. */
export function decide(scores) {
  if (!scores.length) return 'unclear';
  const supports = Math.max(...scores.map((score) => score[0]));
  const refutes = Math.max(...scores.map((score) => score[1]));
  if (supports >= thresholds.supports && supports >= refutes) return 'supports';
  if (refutes >= thresholds.refutes) return 'refutes';
  return 'unclear';
}

/*
 * A gentler question for points in an answer, which are usually right: is there a reason to doubt this one? "refutes" needs
 * clear evidence, and "unclear" means the papers say almost nothing like it. RocketCheck/points.py shows how the cutoffs
 * were chosen: false alarms on correct points fell from 95 to 42 of 175, and 171 of 175 wrong papers are still caught.
 */
export const doubt = { supports: 0.2, refutes: 0.7, lead: 0.5 };

export function question(scores) {
  if (!scores.length) return 'unclear';
  const supports = Math.max(...scores.map((score) => score[0]));
  const refutes = Math.max(...scores.map((score) => score[1]));
  if (refutes >= doubt.refutes && refutes - supports >= doubt.lead) return 'refutes';
  return supports < doubt.supports ? 'unclear' : 'supports';
}
