/* Runs in the page head so the right theme is set before anything is drawn. */
(() => {
  'use strict';

  const storageKey = 'rocketgpt-color-theme';
  const root = document.documentElement;
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)');
  let saved = '';
  try {
    saved = localStorage.getItem(storageKey) || '';
  } catch {
    // Theme preferences are optional when browser storage is unavailable.
  }

  function applyTheme() {
    const theme = saved === 'light' || saved === 'dark' ? saved : prefersDark.matches ? 'dark' : 'light';
    root.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#0f1813' : '#ffffff');
    document.querySelector('.theme-toggle')?.setAttribute('aria-label', `Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`);
  }

  applyTheme();
  prefersDark.addEventListener('change', applyTheme);

  // Fetches a page when someone is about to open it, so moving around the site feels instant.
  if (HTMLScriptElement.supports?.('speculationrules')) {
    const rules = document.createElement('script');
    rules.type = 'speculationrules';
    rules.textContent = JSON.stringify({ prefetch: [{ where: { href_matches: '/*' }, eagerness: 'moderate' }] });
    document.head.append(rules);
  }

  document.addEventListener('DOMContentLoaded', () => {
    applyTheme();
    document.querySelector('.theme-toggle')?.addEventListener('click', () => {
      saved = root.dataset.theme === 'dark' ? 'light' : 'dark';
      try {
        localStorage.setItem(storageKey, saved);
      } catch {
        // The selected theme remains active until this page is closed.
      }
      applyTheme();
    });

    const header = document.querySelector('.site-header');
    const menuButton = document.querySelector('.menu-toggle');
    const setMenu = (open) => {
      header.classList.toggle('menu-open', open);
      menuButton.setAttribute('aria-expanded', String(open));
    };
    menuButton?.addEventListener('click', () => setMenu(!header.classList.contains('menu-open')));
    document.addEventListener('click', (event) => {
      if (menuButton && !header.contains(event.target)) setMenu(false);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && header?.classList.contains('menu-open')) {
        setMenu(false);
        menuButton.focus();
      }
    });
  });
})();
