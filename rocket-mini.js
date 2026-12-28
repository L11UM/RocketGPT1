import { Wllama, LoggerWithoutDebug } from './assets/wllama/wllama.min.js';
import { choose, messagesFor, split } from './rocket-mini-core.mjs';

const ui = Object.fromEntries([...document.querySelectorAll('[id]')].map((node) => [node.id, node]));
const megabyte = 1024 * 1024;
const segment = 32 * megabyte;
// Fixed versions, so the size below always matches the file.
const models = {
  '4b': { name: 'Qwen3.5 4B', size: 2740937888, url: 'https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf' },
  '2b': { name: 'Qwen3.5 2B', size: 1280835840, url: 'https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf' },
  '0.8b': { name: 'Qwen3.5 0.8B', size: 532517120, url: 'https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0/Qwen3.5-0.8B-Q4_K_M.gguf' }
};
let engine;
let model;
let run;
let documentAdded;
let getting;
let chats = [];
let chat;

/* ---------- Keeping the model on this device ---------- */

// The model is kept as many small files, so a download that is cut off can carry on where it stopped.
const folder = async () => (await navigator.storage.getDirectory()).getDirectoryHandle('rocket-mini', { create: true });
const partName = (index) => `part-${String(index).padStart(4, '0')}`;

async function writeFile(directory, name, contents) {
  const handle = await directory.getFileHandle(name, { create: true });
  const stream = await handle.createWritable();
  await stream.write(contents);
  await stream.close();
}

async function readInfo() {
  try {
    const directory = await folder();
    return JSON.parse(await (await (await directory.getFileHandle('info.json')).getFile()).text());
  } catch {
    return null;
  }
}

async function storedBlob(info) {
  const directory = await folder();
  const parts = [];
  for (let index = 0; index < Math.ceil(info.size / segment); index += 1) parts.push(await (await directory.getFileHandle(partName(index))).getFile());
  const blob = new Blob(parts);
  if (blob.size !== info.size) throw new Error('Part of the model is missing. Remove it and get it again.');
  return blob;
}

async function partsReady(directory, size) {
  let index = 0;
  for (; index < Math.ceil(size / segment); index += 1) {
    try {
      const file = await (await directory.getFileHandle(partName(index))).getFile();
      if (file.size !== Math.min(segment, size - index * segment)) break;
    } catch {
      break;
    }
  }
  return index;
}

async function clearModel() {
  try {
    await (await navigator.storage.getDirectory()).removeEntry('rocket-mini', { recursive: true });
  } catch {
    // Nothing was stored.
  }
}

async function makeRoom(size) {
  await navigator.storage.persist?.();
  const { quota = Infinity, usage = 0 } = await navigator.storage.estimate();
  if (quota - usage < size * 1.02) throw new Error(`This needs ${(size / 1e9).toFixed(1)} GB of free space, and the browser can only offer ${(Math.max(0, quota - usage) / 1e9).toFixed(1)} GB.`);
}

/* `pieces` gives the bytes from any starting point, so a file and a download are stored the same way. */
async function keep(info, pieces, signal) {
  const previous = await readInfo();
  if (!previous || previous.source !== info.source || previous.size !== info.size) await clearModel();
  const directory = await folder();
  let index = await partsReady(directory, info.size);
  await makeRoom(info.size - index * segment);
  await writeFile(directory, 'info.json', JSON.stringify({ ...info, done: false }));
  let held = new Uint8Array(Math.min(segment, info.size - index * segment));
  let filled = 0;
  const began = performance.now();
  const start = index * segment;
  let total = start;
  if (total < info.size) {
    for await (const piece of pieces(start, signal)) {
      let at = 0;
      while (at < piece.length) {
        const take = Math.min(piece.length - at, held.length - filled);
        held.set(piece.subarray(at, at + take), filled);
        filled += take;
        at += take;
        if (filled === held.length) {
          await writeFile(directory, partName(index), held);
          index += 1;
          filled = 0;
          held = new Uint8Array(Math.min(segment, Math.max(0, info.size - index * segment)));
          if (!held.length) break;
        }
      }
      total = Math.min(info.size, total + piece.length);
      const left = (info.size - total) / ((total - start) / (performance.now() - began)) / 60000;
      showProgress(`${info.verb}: ${Math.floor((total / info.size) * 100)}%${total - start > 20 * megabyte && left > 1 ? `, about ${Math.ceil(left)} min left` : ''}`, total / info.size);
      if (signal.aborted) throw new DOMException('Stopped', 'AbortError');
    }
  }
  if (index < Math.ceil(info.size / segment)) throw new Error('The connection dropped. Try again and it will carry on from here.');
  await writeFile(directory, 'info.json', JSON.stringify({ ...info, done: true }));
}

const fromFile = (file) => async function* pieces(start) {
  for (let at = start; at < file.size; at += 8 * megabyte) yield new Uint8Array(await file.slice(at, at + 8 * megabyte).arrayBuffer());
};

const fromWeb = (url) => async function* pieces(start, signal) {
  let response;
  try {
    response = await fetch(url, { signal, headers: start ? { Range: `bytes=${start}-` } : {} });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('Hugging Face could not be reached. Check your connection and try again.');
  }
  if (!response.ok || (start && response.status !== 206)) throw new Error(`The download could not start (HTTP ${response.status}). Try again later.`);
  const reader = response.body.getReader();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      yield value;
    }
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new Error('The connection dropped. Try again and it will carry on from here.');
  }
};

/* ---------- Setting up ---------- */

function showProgress(text, part) {
  ui.choices.hidden = true;
  ui.setupProblem.hidden = true;
  ui.progress.hidden = false;
  ui.progressText.textContent = text;
  if (part === undefined) ui.progressBar.removeAttribute('value');
  else ui.progressBar.value = part;
}

function showSetup(problem) {
  ui.setup.hidden = false;
  [ui.talk, ui.composer, ui.newChat, ui.chatsButton, ui.chats, ui.progress].forEach((node) => { node.hidden = true; });
  ui.choices.hidden = false;
  ui.setupProblem.hidden = !problem;
  ui.setupProblem.textContent = problem || '';
  const apple = /iPhone|iPad/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  ui.installTip.hidden = !apple || navigator.standalone === true;
}

async function getModel(info, pieces) {
  if (getting) return;
  getting = new AbortController();
  let awake;
  const stayAwake = async () => { try { awake = await navigator.wakeLock?.request('screen'); } catch { /* The screen may turn off. */ } };
  const back = () => { if (document.visibilityState === 'visible') stayAwake(); };
  document.addEventListener('visibilitychange', back);
  stayAwake();
  ui.cancelGet.hidden = false;
  showProgress(`${info.verb}…`, 0);
  try {
    if (!navigator.storage?.getDirectory) throw new Error('This browser cannot store a model. Update it, or try a current version of Safari, Chrome or Edge.');
    await keep(info, pieces, getting.signal);
    await openModel();
  } catch (error) {
    showSetup(error.name === 'AbortError' ? 'Stopped. What you already have is kept, so you can carry on later.' : error.name === 'QuotaExceededError' ? 'This device ran out of space.' : error.message);
  } finally {
    getting = undefined;
    document.removeEventListener('visibilitychange', back);
    awake?.release();
  }
}

async function openModel() {
  const info = await readInfo();
  if (!info?.done) {
    showSetup(info ? `${info.name} is only partly here. Choose it again to carry on.` : '');
    return;
  }
  ui.setup.hidden = false;
  ui.cancelGet.hidden = true;
  showProgress(`Opening ${info.name}…`);
  try {
    const blob = await storedBlob(info);
    if (new TextDecoder().decode(await blob.slice(0, 4).arrayBuffer()) !== 'GGUF') {
      await clearModel();
      throw new Error('That is not a model file. Choose one that ends in .gguf.');
    }
    await engine?.exit();
    engine = new Wllama({ default: new URL('assets/wllama/wllama.wasm', document.baseURI).href }, { logger: LoggerWithoutDebug, suppressNativeLog: true });
    engine.setCompat({ wasm: new URL('assets/wllama/wllama-compat.wasm', document.baseURI).href });
    await engine.loadModel([blob], { n_ctx: 8192, n_parallel: 1 });
    model = info;
    ui.modelLine.textContent = `Using ${info.name}, ${(info.size / 1e9).toFixed(1)} GB, stored on this device.`;
    ui.setup.hidden = true;
    [ui.talk, ui.composer, ui.newChat, ui.chatsButton].forEach((node) => { node.hidden = false; });
    draw();
  } catch (error) {
    engine = undefined;
    showSetup(/not a model|missing/.test(error.message) ? error.message : `This device could not open ${info.name}. Close other apps and reload, or try a smaller model.`);
    if (!/not a model|missing/.test(error.message)) ui.setupProblem.append(' ', textButton('Remove it', removeModel));
  }
}

async function removeModel() {
  await engine?.exit();
  engine = undefined;
  await clearModel();
  showSetup('');
}

/* ---------- Chats ---------- */

function loadChats() {
  try {
    chats = JSON.parse(localStorage.getItem('rocket-mini-chats') || '[]');
  } catch {
    chats = [];
  }
}

function saveChats() {
  chats = [chat, ...chats.filter(({ id }) => id !== chat.id)].filter(({ turns }) => turns.length).slice(0, 40);
  for (;;) {
    try {
      localStorage.setItem('rocket-mini-chats', JSON.stringify(chats));
      return;
    } catch {
      if (chats.length < 2) return;
      chats.pop();
    }
  }
}

function newChat() {
  run?.abort();
  chat = { id: `${Date.now()}`, turns: [] };
  documentAdded = undefined;
  ui.chats.hidden = true;
  ui.chatsButton.setAttribute('aria-expanded', 'false');
  draw();
  ui.ask.focus();
}

function textButton(label, action) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'text-button';
  button.textContent = label;
  button.addEventListener('click', () => action(button));
  return button;
}

function drawReply(article, turn) {
  const reply = article.querySelector('.reply');
  const cite = turn.passages?.length ? (number) => {
    if (!turn.passages[number - 1]) return null;
    const mark = document.createElement('sup');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'cite';
    button.textContent = number;
    button.setAttribute('aria-label', `Show passage ${number}`);
    button.addEventListener('click', () => {
      const open = article.querySelector('.passage');
      const same = open?.dataset.number === String(number);
      open?.remove();
      if (same) return;
      const box = document.createElement('div');
      box.className = 'passage';
      box.dataset.number = number;
      const title = document.createElement('strong');
      title.textContent = `Passage ${number} from ${turn.document}`;
      box.append(title, turn.passages[number - 1]);
      reply.after(box);
    });
    mark.append(button);
    return mark;
  } : undefined;
  window.RocketRender.render(reply, turn.reply, cite ? { cite } : {});
}

function drawTurn(turn) {
  const article = document.createElement('article');
  article.className = 'turn';
  const asked = document.createElement('p');
  asked.className = 'asked';
  asked.textContent = turn.ask;
  const reply = document.createElement('div');
  reply.className = 'reply';
  const foot = document.createElement('div');
  foot.className = 'turn-foot';
  article.append(asked, reply, foot);
  ui.thread.append(article);
  if (turn.reply) drawReply(article, turn);
  return article;
}

function finishTurn(article, turn) {
  const foot = article.querySelector('.turn-foot');
  foot.replaceChildren(textButton('Copy', async (button) => {
    try {
      await navigator.clipboard.writeText(turn.reply);
      button.textContent = 'Copied';
    } catch {
      button.textContent = 'Copy unavailable';
    }
    window.setTimeout(() => { button.textContent = 'Copy'; }, 1600);
  }));
  if (turn.taught) foot.append('Saved for training');
  else if (!turn.stopped) foot.append(textButton('Good answer', () => teach(turn, turn.reply, article)));
  foot.append(textButton('Correct it', () => correct(article, turn)));
  if (turn === chat.turns.at(-1)) {
    const retry = textButton('Try again', () => { if (!run) { chat.turns.pop(); article.remove(); answer(turn.ask, turn.passages, turn.document); } });
    retry.dataset.retry = '';
    foot.append(retry);
  }
  if (turn.stopped) foot.append(turn.stopped);
}

/* ---------- Lessons: answers to train the next Rocket Mini on ---------- */

function lessons() {
  try {
    return JSON.parse(localStorage.getItem('rocket-mini-lessons') || '[]');
  } catch {
    return [];
  }
}

function teach(turn, reply, article) {
  const at = chat.turns.indexOf(turn);
  const messages = [...messagesFor(chat.turns.slice(0, at + 1)), { role: 'assistant', content: reply }];
  const id = `${chat.id}-${at}`;
  try {
    localStorage.setItem('rocket-mini-lessons', JSON.stringify([...lessons().filter((lesson) => lesson.id !== id), { id, messages }]));
  } catch {
    ui.status.textContent = 'There is no room for more saved answers. Download them from Chats, then delete them.';
    return;
  }
  turn.reply = reply;
  turn.taught = true;
  delete turn.stopped;
  drawReply(article, turn);
  finishTurn(article, turn);
  saveChats();
}

function correct(article, turn) {
  const reply = article.querySelector('.reply');
  const box = document.createElement('textarea');
  box.className = 'correction';
  box.value = turn.reply;
  box.setAttribute('aria-label', 'The answer it should have given');
  reply.replaceChildren(box);
  article.querySelector('.turn-foot').replaceChildren(
    textButton('Save the right answer', () => { if (box.value.trim()) teach(turn, box.value.trim(), article); }),
    textButton('Cancel', () => { drawReply(article, turn); finishTurn(article, turn); })
  );
  box.focus();
}

function drawLessons() {
  const count = lessons().length;
  ui.lessonLine.textContent = count ? `${count} answer${count === 1 ? '' : 's'} saved to train the next Rocket Mini.` : 'Mark good answers, or correct bad ones, to train the next Rocket Mini.';
  ui.getLessons.hidden = ui.clearLessons.hidden = !count;
}

ui.getLessons.addEventListener('click', () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([lessons().map(({ messages }) => `${JSON.stringify({ messages })}\n`).join('')], { type: 'application/x-ndjson' }));
  link.download = 'team.jsonl';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 10000);
});

function draw() {
  drawLessons();
  ui.thread.replaceChildren();
  chat.turns.forEach((turn) => finishTurn(drawTurn(turn), turn));
  ui.empty.hidden = chat.turns.length > 0;
  ui.documentLine.hidden = !documentAdded;
  if (documentAdded) ui.documentName.textContent = `Asking about ${documentAdded.name}`;
  ui.chatList.replaceChildren(...chats.map((saved) => {
    const item = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = saved.turns[0].ask;
    if (saved.id === chat.id) button.setAttribute('aria-current', 'true');
    button.addEventListener('click', () => {
      run?.abort();
      chat = saved;
      documentAdded = undefined;
      ui.chats.hidden = true;
      draw();
      ui.setup.parentElement.scrollTop = 1e9;
    });
    item.append(button);
    return item;
  }));
}

/* ---------- Answering ---------- */

async function answer(ask, passages, from) {
  const mine = chat;
  const turn = { ask, reply: '', ...(passages?.length ? { passages, document: from } : {}) };
  const page = ui.setup.parentElement;
  chat.turns.push(turn);
  chat.turns.slice(0, -1).at(-1) && ui.thread.lastElementChild?.querySelector('[data-retry]')?.remove();
  const article = drawTurn(turn);
  ui.empty.hidden = true;
  page.scrollTop = page.scrollHeight;
  run = new AbortController();
  const { signal } = run;
  ui.send.textContent = 'Stop';
  ui.status.textContent = passages?.length ? 'Reading the document…' : 'Thinking…';
  let drawn = 0;
  const show = (final) => {
    const now = performance.now();
    if (!final && now - drawn < 70) return;
    drawn = now;
    const near = page.scrollHeight - page.scrollTop - page.clientHeight < 120;
    drawReply(article, turn);
    if (near) page.scrollTop = page.scrollHeight;
  };
  try {
    const stream = await engine.createChatCompletion({
      messages: messagesFor(chat.turns), stream: true, max_tokens: 1200, temperature: 0.4, top_p: 0.9, abortSignal: signal, chat_template_kwargs: { enable_thinking: false }
    });
    for await (const chunk of stream) {
      const text = chunk.choices[0]?.delta?.content;
      if (chunk.choices[0]?.finish_reason === 'length') turn.stopped = 'It reached its length limit.';
      if (text) {
        ui.status.textContent = '';
        turn.reply += text;
        show();
      }
      if (signal.aborted) break;
    }
    if (signal.aborted) turn.stopped = 'Stopped.';
    else if (!turn.reply.trim()) throw new Error('empty');
  } catch (error) {
    if (signal.aborted || error.name === 'AbortError') turn.stopped = 'Stopped.';
    else {
      turn.stopped = turn.reply ? 'It was cut off.' : '';
      ui.status.textContent = 'The model could not answer that. Try again, or start a new chat.';
    }
  }
  run = undefined;
  ui.send.textContent = 'Send';
  if (/^(Thinking|Reading)/.test(ui.status.textContent)) ui.status.textContent = '';
  if (!turn.reply) {
    mine.turns.pop();
    article.remove();
    if (mine === chat && !ui.ask.value) ui.ask.value = ask;
    ui.empty.hidden = chat.turns.length > 0;
    return;
  }
  turn.reply = turn.reply.trim();
  if (mine === chat) {
    show(true);
    finishTurn(article, turn);
    saveChats();
  }
}

ui.composer.addEventListener('submit', (event) => {
  event.preventDefault();
  if (run) { run.abort(); return; }
  const ask = ui.ask.value.trim();
  if (!ask) return;
  ui.ask.value = '';
  answer(ask, documentAdded && choose(ask, documentAdded.passages), documentAdded?.name);
});
ui.ask.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (!run) ui.composer.requestSubmit();
  }
});
ui.documentFile.addEventListener('change', async () => {
  const [file] = ui.documentFile.files;
  ui.documentFile.value = '';
  if (!file) return;
  ui.status.textContent = 'Opening the document…';
  try {
    const passages = split(await window.RocketFiles.read(file));
    if (!passages.length) throw new Error('That file has no text in it.');
    documentAdded = { name: file.name, passages };
    ui.documentLine.hidden = false;
    ui.documentName.textContent = `Asking about ${file.name}`;
    ui.status.textContent = '';
    ui.ask.focus();
  } catch (error) {
    ui.status.textContent = error.message;
  }
});
ui.removeDocument.addEventListener('click', () => { documentAdded = undefined; ui.documentLine.hidden = true; });
ui.modelFile.addEventListener('change', () => {
  const [file] = ui.modelFile.files;
  ui.modelFile.value = '';
  if (!file) return;
  const name = file.name.replace(/\.gguf$/i, '').replace(/[-_.]q\d.*$/i, '').replace(/[-_]+/g, ' ').replace(/^rocket mini$/i, 'Rocket Mini');
  getModel({ name, size: file.size, source: `file:${file.name}:${file.lastModified}`, verb: 'Copying the model' }, fromFile(file));
});
document.querySelectorAll('[data-model]').forEach((button) => button.addEventListener('click', () => {
  const { name, size, url } = models[button.dataset.model];
  getModel({ name, size, source: url, verb: `Getting ${name}` }, fromWeb(url));
}));
ui.cancelGet.addEventListener('click', () => getting?.abort());
ui.newChat.addEventListener('click', newChat);
ui.chatsButton.addEventListener('click', () => {
  ui.chats.hidden = !ui.chats.hidden;
  ui.chatsButton.setAttribute('aria-expanded', String(!ui.chats.hidden));
  if (!ui.chats.hidden) draw();
});
document.addEventListener('click', (event) => {
  if (!ui.chats.hidden && !ui.chats.contains(event.target) && event.target !== ui.chatsButton) ui.chats.hidden = true;
});
// Both of these delete something for good, so they ask for a second press.
function confirmPress(button, action) {
  const label = button.textContent;
  button.addEventListener('click', () => {
    if (button.dataset.sure) { delete button.dataset.sure; button.textContent = label; action(); return; }
    button.dataset.sure = '1';
    button.textContent = 'Press again to delete';
    window.setTimeout(() => { delete button.dataset.sure; button.textContent = label; }, 4000);
  });
}
confirmPress(ui.removeModel, removeModel);
confirmPress(ui.clearLessons, () => { localStorage.removeItem('rocket-mini-lessons'); drawLessons(); });
confirmPress(ui.clearChats, () => {
  chats = [];
  localStorage.removeItem('rocket-mini-chats');
  newChat();
});

if ('serviceWorker' in navigator) navigator.serviceWorker.register('rocket-mini-sw.js', { scope: 'rocket-mini.html' }).catch(() => {});
loadChats();
chat = { id: `${Date.now()}`, turns: [] };
openModel();
window.RocketMini = { ready: () => Boolean(model && engine) };
