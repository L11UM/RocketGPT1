/* Runs RocketCheck away from the page, so reading papers never freezes it. Nothing is sent anywhere. */
import * as ort from './assets/ort/ort.wasm.min.mjs';
import { createTokenizer, decide, passages, question } from './rocketcheck-core.mjs?v=20261228';

const base = new URL('./', import.meta.url);
ort.env.wasm.wasmPaths = new URL('assets/ort/', base).href;
ort.env.wasm.numThreads = 1;
let ready;

async function download(url, onProgress) {
  const response = await fetch(url);
  if (!response.ok) throw new Error('The model could not be downloaded.');
  const total = Number(response.headers.get('x-model-size')) || 23_300_000;
  const reader = response.body.getReader();
  const parts = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    size += value.length;
    onProgress(Math.min(size / total, 0.99));
  }
  return new Uint8Array(await new Blob(parts).arrayBuffer());
}

async function load() {
  const [vocabulary, model] = await Promise.all([
    fetch(new URL('assets/rocketcheck/vocab.txt', base)).then((response) => response.text()),
    download(new URL('assets/rocketcheck/rocketcheck-1.onnx', base), (progress) => postMessage({ type: 'download', progress }))
  ]);
  return { tokenizer: createTokenizer(vocabulary), session: await ort.InferenceSession.create(model) };
}

async function score({ tokenizer, session }, claim, evidence) {
  const { ids, types } = tokenizer.pair(claim, evidence);
  const tensor = (values) => new ort.Tensor('int64', BigInt64Array.from(values, BigInt), [1, values.length]);
  const { probabilities } = await session.run({ input_ids: tensor(ids), attention_mask: tensor(ids.map(() => 1)), token_type_ids: tensor(types) });
  return [...probabilities.data];
}

/* points: [{ claim, papers: [abstract, …] }]. Each paper gets its own verdict and
   the passage that decided it, and the point gets one verdict from all of them. */
self.addEventListener('message', async ({ data: { id, points } }) => {
  try {
    ready ||= load();
    const model = await ready;
    const results = [];
    for (const { claim, papers } of points) {
      const perPaper = [];
      const deciding = [];
      for (const abstract of papers) {
        const chosen = passages(claim, abstract);
        const scores = [];
        for (const passage of chosen) scores.push(await score(model, claim, passage));
        perPaper.push(scores);
        const side = { supports: 0, refutes: 1 }[decide(scores)];
        deciding.push(side === undefined ? '' : chosen[scores.reduce((best, row, at) => (row[side] > scores[best][side] ? at : best), 0)]);
      }
      results.push({ verdict: decide(perPaper.flat()), point: question(perPaper.flat()), papers: perPaper.map(decide), passages: deciding });
      postMessage({ type: 'progress', id, done: results.length, total: points.length });
    }
    postMessage({ type: 'result', id, results });
  } catch (error) {
    ready = undefined;
    postMessage({ type: 'error', id, message: error.message });
  }
});
