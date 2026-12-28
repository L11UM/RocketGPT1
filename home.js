(() => {
  'use strict';

  const prompts = [
    'What is one ordinary thing I could explain in a way that makes someone see it differently?',
    'Help me turn one small win from this week into a useful, honest story.',
    'Give me five thoughtful questions to ask before I say yes to a new project.',
    'Suggest a tiny creative challenge I can finish in 20 minutes with things I already have.'
  ];
  const daily = prompts[Math.floor(Date.now() / 86_400_000) % prompts.length];
  document.getElementById('dailyPrompt').textContent = daily;
  document.getElementById('dailyPromptLink').href = `/rocketgpt.html?${new URLSearchParams({ prompt: daily })}`;

  const shareButton = document.getElementById('shareRocket');
  const shareStatus = document.getElementById('shareStatus');
  shareButton.addEventListener('click', async () => {
    const shareData = {
      title: 'RocketGPT',
      text: 'Paste any claim and see what published papers say about it. Free, no account.',
      url: 'https://rocketgpt.net/'
    };
    try {
      if (navigator.share) {
        await navigator.share(shareData);
        return;
      }
      await navigator.clipboard.writeText(shareData.url);
      shareStatus.textContent = 'Link copied.';
    } catch (error) {
      if (error.name !== 'AbortError') shareStatus.textContent = 'Sharing is unavailable in this browser.';
    }
  });
})();
