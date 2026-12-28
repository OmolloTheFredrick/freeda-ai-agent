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

// the count boxes filter — the mockup's one piece of band interactivity.
// rows carry data-urgency; a box hides every row that is not its urgency,
// "all" restores. sections left empty by the filter fold themselves away.
document.addEventListener('click', (event) => {
  const box = event.target.closest('[data-filter]');
  if (!box) return;
  const filter = box.getAttribute('data-filter');
  document.querySelectorAll('[data-filter]').forEach((b) =>
    b.classList.toggle('filter-active', b.getAttribute('data-filter') === filter));
  document.querySelectorAll('.item[data-urgency]').forEach((row) => {
    row.style.display = (filter === 'all' || row.getAttribute('data-urgency') === filter) ? '' : 'none';
  });
  document.querySelectorAll('section[data-group]').forEach((section) => {
    const visible = section.querySelectorAll('.item[data-urgency]:not([style*="none"])').length;
    const anyRows = section.querySelectorAll('.item[data-urgency]').length;
    section.style.display = (filter !== 'all' && anyRows > 0 && visible === 0) ? 'none' : '';
  });
});

// primary actions post to the shell and reload — the state genuinely changes
document.addEventListener('click', async (event) => {
  const button = event.target.closest('[data-primary]');
  if (!button) return;
  event.preventDefault();
  const response = await fetch('/primary-action', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: window.location.pathname }),
  });
  if (response.ok) window.location.reload();
});
