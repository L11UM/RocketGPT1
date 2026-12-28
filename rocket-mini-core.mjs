/* The parts of Rocket Mini that need no browser. The prompt must match MakingGPT/rocket_mini/mini.py, because the model is trained on it. */

export const system = 'You are Rocket Mini, a small AI model from RocketGPT. Be clear, useful and brief. If you are not sure, say so. '
  + 'When you are given numbered sources, answer only from them and put the source number, like [1], after what it supports. '
  + 'If the sources do not contain the answer, say that they do not.';

export const withSources = (question, passages) => `Sources:\n${passages.map((text, index) => `[${index + 1}] ${text}`).join('\n\n')}\n\nQuestion: ${question}`;

/* Splits a document into passages of about 120 to 180 words, on sentence ends where it can. */
export function split(text) {
  const parts = text.replace(/\s+/g, ' ').match(/[^.!?]+(?:[.!?]+(?=\s|$)|[.!?]+(?=\S)[^.!?]*)*[.!?]*\s*/g) || [];
  const passages = [];
  let current = [];
  const close = () => { if (current.length) passages.push(current.join(' ')); current = []; };
  parts.forEach((part) => {
    const words = part.trim().split(' ').filter(Boolean);
    if (current.length && current.length + words.length > 180) close();
    while (words.length > 180) passages.push(words.splice(0, 160).join(' '));
    current.push(...words);
    if (current.length >= 120) close();
  });
  close();
  return passages;
}

const common = new Set('about after also been before being could does doing during each from have having here into just like made make many more most much only other over same should some such than that their them then there these they this those through under very what when where which while will with would your document text file tell give please explain'.split(' '));
const roots = (text) => (text.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) || []).filter((word) => !common.has(word)).map((word) => word.replace(/(?:ing|ies|ed|es|s)$/, '').slice(0, 8));

/* The passages that best match the question, in the order they appear. Broad requests get the start of the document. */
export function choose(question, passages, limit = 4) {
  if (passages.length <= limit) return passages;
  const broad = /\b(summar|overview|main (point|idea)|key (point|takeaway)|what is (this|it) about|tl;?dr)/i.test(question);
  const wanted = [...new Set(roots(question))];
  if (broad || !wanted.length) return passages.slice(0, limit + 2);
  const bags = passages.map((text) => new Set(roots(text)));
  const rarity = new Map(wanted.map((word) => [word, Math.log(1 + passages.length / (1 + bags.filter((bag) => bag.has(word)).length))]));
  const ranked = bags.map((bag, index) => ({ index, score: wanted.reduce((sum, word) => sum + (bag.has(word) ? rarity.get(word) : 0), 0) }))
    .filter(({ score }) => score > 0).sort((a, b) => b.score - a.score || a.index - b.index).slice(0, limit);
  return (ranked.length ? ranked.sort((a, b) => a.index - b.index).map(({ index }) => passages[index]) : passages.slice(0, 2));
}

/* Keeps the newest turns that fit. Older sources are dropped first, because they are the longest part. */
export function messagesFor(turns, room = 17000) {
  const kept = [];
  let used = system.length;
  for (let at = turns.length - 1; at >= 0; at -= 1) {
    const turn = turns[at];
    const newest = at === turns.length - 1;
    const asked = newest && turn.passages?.length ? withSources(turn.ask, turn.passages) : turn.ask;
    const size = asked.length + (turn.reply || '').length;
    if (!newest && (used + size > room || !turn.reply)) break;
    used += size;
    kept.unshift({ role: 'user', content: asked }, ...(newest ? [] : [{ role: 'assistant', content: turn.reply }]));
  }
  return [{ role: 'system', content: system }, ...kept];
}
