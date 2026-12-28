(() => {
  'use strict';

  const button = document.getElementById('shareClaim');
  const label = button.textContent;
  const url = document.querySelector('link[rel="canonical"]').href;
  button.addEventListener('click', async () => {
    try {
      if (navigator.share && window.matchMedia('(pointer: coarse)').matches) {
        await navigator.share({ text: button.dataset.text, url });
        return;
      }
      await navigator.clipboard.writeText(url);
      button.textContent = 'Link copied';
    } catch (error) {
      if (error.name === 'AbortError') return;
      button.textContent = 'Copy the address above';
    }
    window.setTimeout(() => { button.textContent = label; }, 1800);
  });
})();
