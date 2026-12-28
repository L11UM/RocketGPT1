/* Turns a model's Markdown reply into DOM nodes. Text is only ever inserted as text, never as HTML. */
(() => {
  'use strict';

  const inlinePattern = /(`[^`\n]+`)|(\*\*(?=\S)[\s\S]+?\*\*)|(\*(?=[^\s*])[^*\n]+\*)|(\[[^\]\n]+\]\(https?:\/\/[^\s)]+\))|((?:\[|【)\d+(?:\s*[,–-]\s*\d+)*(?:\]|】))/;

  function citationNumbers(token) {
    const numbers = [];
    for (const part of token.replace(/[[\]【】]/g, '').split(',')) {
      const [start, end = start] = part.split(/[–-]/).map(Number);
      for (let number = start; number <= end && numbers.length < 20; number += 1) numbers.push(number);
    }
    return numbers;
  }

  function appendInline(parent, text, cite) {
    let rest = text;
    while (rest) {
      const match = rest.match(inlinePattern);
      if (!match) break;
      const token = match[0];
      const before = rest.slice(0, match.index);
      if (before) parent.append(cite && match[5] ? before.replace(/\s+$/, ' ') : before);
      rest = rest.slice(match.index + token.length);
      if (match[1]) {
        const code = document.createElement('code');
        code.textContent = token.slice(1, -1);
        parent.append(code);
      } else if (match[2] || match[3]) {
        const node = document.createElement(match[2] ? 'strong' : 'em');
        appendInline(node, token.slice(match[2] ? 2 : 1, match[2] ? -2 : -1), cite);
        parent.append(node);
      } else if (match[4]) {
        const [, label, href] = token.match(/^\[([^\]]+)\]\((.+)\)$/);
        const link = document.createElement('a');
        link.href = href;
        link.rel = 'noopener noreferrer';
        link.target = '_blank';
        link.textContent = label;
        parent.append(link);
      } else if (cite) {
        citationNumbers(token).forEach((number) => {
          const node = cite(number);
          if (node) parent.append(node);
        });
      } else {
        parent.append(token);
      }
    }
    if (rest) parent.append(rest);
  }

  function codeBlock(text, language) {
    const block = document.createElement('div');
    block.className = 'result-code';
    const bar = document.createElement('div');
    bar.className = 'result-code-bar';
    const label = document.createElement('span');
    label.textContent = language || 'code';
    const copy = document.createElement('button');
    copy.type = 'button';
    copy.textContent = 'Copy code';
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(text);
        copy.textContent = 'Copied';
      } catch {
        copy.textContent = 'Copy unavailable';
      }
      window.setTimeout(() => { copy.textContent = 'Copy code'; }, 1800);
    });
    bar.append(label, copy);
    const pre = document.createElement('pre');
    pre.tabIndex = 0;
    const code = document.createElement('code');
    code.textContent = text;
    pre.append(code);
    block.append(bar, pre);
    return block;
  }

  const splitRow = (line) => line.trim().replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim());

  function tableBlock(rows, cite) {
    const wrap = document.createElement('div');
    wrap.className = 'result-table';
    const table = document.createElement('table');
    rows.forEach((row, index) => {
      const line = document.createElement('tr');
      row.forEach((text) => {
        const cell = document.createElement(index ? 'td' : 'th');
        appendInline(cell, text, cite);
        line.append(cell);
      });
      table.append(line);
    });
    wrap.append(table);
    return wrap;
  }

  function render(container, content, { cite } = {}) {
    container.replaceChildren();
    const text = cite ? content.replace(/([\]】])\s*,\s*(?=[[【]\d)/g, '$1') : content;
    const lines = text.replace(/\r\n?/g, '\n').split('\n');
    let paragraph = [];
    let list;

    const flush = () => {
      if (paragraph.length) {
        const node = document.createElement('p');
        appendInline(node, paragraph.join('\n'), cite);
        container.append(node);
        paragraph = [];
      }
      list = undefined;
    };

    for (let index = 0; index < lines.length; index += 1) {
      const line = lines[index];
      const fence = line.match(/^\s*```\s*([\w+#.-]*)/);
      if (fence) {
        flush();
        const code = [];
        index += 1;
        while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
          code.push(lines[index]);
          index += 1;
        }
        container.append(codeBlock(code.join('\n'), fence[1]));
        continue;
      }
      if (line.includes('|') && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(lines[index + 1] || '')) {
        flush();
        const rows = [splitRow(line)];
        index += 2;
        while (index < lines.length && lines[index].includes('|')) {
          rows.push(splitRow(lines[index]));
          index += 1;
        }
        index -= 1;
        container.append(tableBlock(rows, cite));
        continue;
      }
      if (!line.trim()) {
        // Keep a list open across one blank line, so numbered steps do not restart at 1.
        if (paragraph.length) flush();
        continue;
      }
      if (/^\s*([-*_])\s*(?:\1\s*){2,}$/.test(line)) {
        flush();
        continue;
      }
      const heading = line.match(/^#{1,6}\s+(.+?)\s*#*$/) || line.match(/^\*\*([^*]+)\*\*:?\s*$/);
      if (heading) {
        flush();
        const node = document.createElement('h3');
        appendInline(node, heading[1].replace(/^\*\*|\*\*$/g, ''), cite);
        container.append(node);
        continue;
      }
      const item = line.match(/^\s*(?:[-*+•]|(\d+)[.)])\s+(.+)$/);
      if (item) {
        const type = item[1] ? 'OL' : 'UL';
        if (!list || list.tagName !== type) {
          flush();
          list = document.createElement(type);
          if (item[1]) list.start = Number(item[1]);
          container.append(list);
        }
        const node = document.createElement('li');
        appendInline(node, item[2], cite);
        list.append(node);
        continue;
      }
      if (list && /^\s{2,}\S/.test(line)) {
        list.lastElementChild.append(' ');
        appendInline(list.lastElementChild, line.trim(), cite);
        continue;
      }
      list = undefined;
      paragraph.push(line.trim());
    }
    flush();
  }

  window.RocketRender = { render };
})();
