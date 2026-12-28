/* Reads a file into text inside the browser. The file itself is never uploaded. */
(() => {
  'use strict';

  const maxBytes = 20 * 1024 * 1024;
  let pdfLibrary;

  async function readPdf(file) {
    if (!pdfLibrary) {
      const base = new URL('assets/pdfjs/', document.baseURI);
      pdfLibrary = await import(new URL('pdf.min.mjs', base).href);
      pdfLibrary.GlobalWorkerOptions.workerSrc = new URL('pdf.worker.min.mjs', base).href;
    }
    const pdf = await pdfLibrary.getDocument({ data: await file.arrayBuffer() }).promise;
    const pages = [];
    for (let number = 1; number <= Math.min(pdf.numPages, 200); number += 1) {
      const content = await (await pdf.getPage(number)).getTextContent();
      pages.push(content.items.map((item) => `${item.str || ''}${item.hasEOL ? '\n' : ''}`).join(''));
    }
    await pdf.destroy?.();
    return pages.join('\n\n');
  }

  async function read(file) {
    if (file.size > maxBytes) throw new Error('That file is over 20 MB. Try a smaller one.');
    let text;
    if (/\.pdf$/i.test(file.name) || file.type === 'application/pdf') {
      try {
        text = await readPdf(file);
      } catch {
        throw new Error('That PDF could not be opened. It may be damaged or password protected.');
      }
      if (text.trim().length < 20) throw new Error('No text was found in that PDF. It is probably a scan or a photo.');
    } else {
      text = await file.text();
      if (text.slice(0, 4000).includes('\u0000')) throw new Error('Rocket 2.0 can read PDFs and plain-text files, but not that file type.');
    }
    return text.replace(/\r\n?/g, '\n').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  const isCode = (name) => /\.(py|m?js|tsx?|jsx|css|sql|java|go|rb|php|c|h|cpp|cs|rs|sh|ya?ml)$/i.test(name);

  /* Fits a long document into one request: the best-matching passages for a question, otherwise the beginning. */
  function fit(text, limit, question) {
    if (text.length <= limit) return { text, trimmed: false };
    if (!question) return { text: text.slice(0, limit), trimmed: true };
    const words = window.RocketResearch.keywords(question).map((word) => word.replace(/(?:ing|ed|es|s)$/, ''));
    const chunks = [];
    for (let start = 0; start < text.length; start += 1100) chunks.push(text.slice(start, start + 1250));
    const ranked = chunks.map((chunk, index) => {
      const lower = chunk.toLowerCase();
      return { index, score: words.reduce((sum, word) => sum + Math.min(lower.split(word).length - 1, 4) + (lower.includes(word) ? 3 : 0), index === 0 ? 1 : 0) };
    }).sort((a, b) => b.score - a.score || a.index - b.index).slice(0, Math.floor(limit / 1270));
    return { text: ranked.sort((a, b) => a.index - b.index).map(({ index }) => chunks[index]).join('\n[…]\n'), trimmed: true };
  }

  window.RocketFiles = { fit, isCode, read };
})();
