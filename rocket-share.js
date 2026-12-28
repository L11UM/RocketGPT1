/*
 * Links that carry a whole answer. The answer is packed into the part of the address after "#", which browsers never
 * send to a server. Papers travel only as index numbers and are loaded fresh, so a link cannot bring its own evidence.
 */
(() => {
  'use strict';

  const longest = 12_000;

  const toBase64 = (bytes) => btoa(Array.from(bytes, (byte) => String.fromCharCode(byte)).join('')).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const fromBase64 = (text) => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (letter) => letter.charCodeAt(0));
  const pump = async (bytes, stream) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(stream)).arrayBuffer());

  // Documents are left out on purpose: answers about them can hold private details.
  const canShare = (work) => Boolean(window.CompressionStream) && ['text', 'research', 'check', 'code'].includes(work.tool)
    && work.turns.length > 0 && work.sources.every((source) => /^W\d+$/.test(source.id || ''));

  async function link(work) {
    const packed = {
      v: 1, t: work.tool, q: work.label, d: work.createdAt,
      r: work.turns.map(({ ask, reply }) => [ask, reply]),
      s: work.sources.map(({ id }) => id),
      ...(work.claims ? { c: work.claims } : {})
    };
    const bytes = await pump(new TextEncoder().encode(JSON.stringify(packed)), new CompressionStream('deflate-raw'));
    const url = `${window.location.origin}${window.location.pathname}#a=${toBase64(bytes)}`;
    if (url.length > longest) throw new Error('This conversation is too long for a link. Download it instead.');
    return url;
  }

  async function read(hash) {
    const text = hash.match(/^#a=([\w-]+)$/)?.[1];
    if (!text || text.length > longest) return null;
    const bytes = await pump(fromBase64(text), new DecompressionStream('deflate-raw'));
    if (bytes.length > 200_000) return null;
    const { v, t, q, d, r, s, c } = JSON.parse(new TextDecoder().decode(bytes));
    const isText = (value) => typeof value === 'string';
    if (v !== 1 || !['text', 'research', 'check', 'code'].includes(t) || !isText(q) || !Array.isArray(r) || !r.length || !Array.isArray(s)
      || !r.every((turn) => Array.isArray(turn) && turn.every(isText)) || !s.every(isText)) return null;
    const claims = Array.isArray(c) && c.every((claim) => isText(claim?.text) && Array.isArray(claim.papers)) ? c.map(({ text: claim, papers }) => ({ text: claim, papers: papers.map(Number) })) : undefined;
    return { tool: t, label: q.slice(0, 4000), createdAt: Number(d) || Date.now(), turns: r.map(([ask, reply]) => ({ ask, reply, prompt: ask })), ids: s, claims };
  }

  window.RocketShare = { canShare, link, read };
})();
