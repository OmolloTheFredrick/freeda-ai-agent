// The one piece of page behaviour: data-action clicks post to the shell.
// Everything else is server-rendered state — the page never decides anything.
document.addEventListener('click', async (event) => {
  const button = event.target.closest('[data-action]');
  if (!button) return;
  const action = button.getAttribute('data-action');
  const item = button.getAttribute('data-item') || button.closest('[data-item]')?.getAttribute('data-item');
  if (!item) return;                       // page-level actions (record, speak) are not card actions
  const CARD_ACTIONS = ['approve', 'edit', 'reject', 'remind-me-later'];
  if (!CARD_ACTIONS.includes(action)) return;   // open/decide/review navigate — they never act
  event.preventDefault();
  const response = await fetch('/action', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item, action }),
  });
  if (response.ok) window.location.reload();
});

// folded bands open on click — the fold is a courtesy, not a hiding place
document.addEventListener('click', (event) => {
  const band = event.target.closest('section[data-band][data-state="folded"]');
  if (band) band.setAttribute('data-state', 'open');
});
