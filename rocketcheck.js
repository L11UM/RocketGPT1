/* Page side of RocketCheck, the small claim checker RocketGPT trained. It downloads only when someone asks for it. */
(() => {
  'use strict';

  let worker;
  let nextId = 0;
  const waiting = new Map();

  function start() {
    worker = new Worker(new URL('rocketcheck-worker.mjs?v=20261228c', document.baseURI), { type: 'module' });
    worker.addEventListener('message', ({ data }) => {
      if (data.type === 'download') {
        waiting.forEach(({ onProgress }) => onProgress(`Getting the model: ${Math.round(data.progress * 100)}%`));
        return;
      }
      const job = waiting.get(data.id);
      if (!job) return;
      if (data.type === 'progress') job.onProgress(`Reading point ${Math.min(data.done + 1, data.total)} of ${data.total}`);
      else {
        waiting.delete(data.id);
        if (data.type === 'result') job.resolve(data.results);
        else job.reject(new Error(data.message));
      }
    });
    worker.addEventListener('error', () => {
      waiting.forEach(({ reject }) => reject(new Error('This browser could not run the model.')));
      waiting.clear();
      worker = undefined;
    });
  }

  function check(points, onProgress = () => {}) {
    if (!worker) start();
    return new Promise((resolve, reject) => {
      nextId += 1;
      waiting.set(nextId, { resolve, reject, onProgress });
      onProgress('Starting…');
      worker.postMessage({ id: nextId, points });
    });
  }

  window.RocketCheck = { check, supported: typeof Worker === 'function' && typeof WebAssembly === 'object' };
})();
