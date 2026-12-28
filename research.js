(() => {
  'use strict';

  const element = (id) => document.getElementById(id);
  const [form, claim, passage, run, next, status, result, verdict, why, caveat] = ['bench', 'benchClaim', 'benchPassage', 'benchRun', 'benchNext', 'benchStatus', 'benchResult', 'benchVerdict', 'benchWhy', 'benchCaveat'].map(element);
  const examples = [
    [claim.value, passage.value],
    ['Regular exercise improves sleep.', 'Adults who walked for 30 minutes a day fell asleep faster and slept longer than those who did not exercise. The benefit lasted through the six-month trial.',
      'RocketCheck gets this one wrong. Sleeping longer and falling asleep faster support the claim. Everyday comparisons like this confuse it.'],
    ['Listening to music makes people better at math.', 'Forty students listened to classical music for ten minutes each morning. We recorded their mood and how much they enjoyed the sessions.'],
    ["Drinking coffee stunts children's growth.", 'We followed 300 teenagers for five years. Those who drank coffee every day grew just as tall as those who never drank it.',
      'RocketCheck gets this one wrong. The passage found no difference in height, so it disputes the claim. We kept it here because mistakes like this still happen.']
  ];
  const answers = {
    supports: ['Backs the claim', 'RocketCheck reads this passage as evidence for the claim.'],
    refutes: ['Disputes the claim', 'RocketCheck reads this passage as evidence against the claim.'],
    unclear: ["Doesn't settle it", 'RocketCheck found nothing here that clearly backs or disputes the claim.']
  };
  let shown = 0;
  let turn = 0;

  if (!window.RocketCheck?.supported) {
    run.disabled = true;
    status.textContent = 'This browser is too old to run the model.';
  }

  next.addEventListener('click', () => {
    shown = (shown + 1) % examples.length;
    [claim.value, passage.value] = examples[shown];
    result.hidden = true;
  });
  form.addEventListener('input', () => { result.hidden = true; });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    turn += 1;
    const mine = turn;
    run.disabled = next.disabled = claim.readOnly = passage.readOnly = true;
    result.hidden = true;
    try {
      const text = passage.value.trim();
      const [{ verdict: answer, passages: [deciding] }] = await window.RocketCheck.check([{ claim: claim.value.trim(), papers: [text] }], (progress) => { if (mine === turn) status.textContent = progress; });
      const [label, reason] = answers[answer];
      verdict.textContent = label;
      verdict.className = `verdict verdict-${answer}`;
      why.textContent = deciding && deciding.length < text.length - 5 ? `${reason} This part decided it: “${deciding}”` : reason;
      const known = examples.find(([exampleClaim, examplePassage]) => exampleClaim === claim.value && examplePassage === passage.value)?.[2];
      caveat.hidden = !known;
      caveat.textContent = known || '';
      result.hidden = false;
      status.textContent = 'Checked on this device.';
    } catch (error) {
      status.textContent = `${error.message} Check your connection and try again.`;
    } finally {
      run.disabled = next.disabled = claim.readOnly = passage.readOnly = false;
    }
  });
})();
