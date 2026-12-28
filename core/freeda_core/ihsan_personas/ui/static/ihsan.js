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

// undo is not a card action — it reverses one, inside its fifteen seconds
document.addEventListener('click', async (event) => {
  const button = event.target.closest('[data-action="undo"]');
  if (!button) return;
  const item = button.getAttribute('data-item');
  if (!item) return;
  event.preventDefault();
  const response = await fetch('/action/undo', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ item }),
  });
  if (response.ok) window.location.reload();
});

// the countdown the server rendered is the truth at render time; this only
// counts it down honestly and closes the affordance when the window closes
document.querySelectorAll('[data-undo-left]').forEach((el) => {
  let left = parseInt(el.getAttribute('data-undo-left'), 10);
  const tick = () => {
    left -= 1;
    if (left <= 0) {
      el.textContent = 'the undo window has closed';
      const undo = el.closest('.card-actions')?.querySelector('[data-action="undo"]');
      if (undo) undo.disabled = true;
      clearInterval(timer);
    } else {
      el.textContent = left + 's left to undo';
    }
  };
  const timer = setInterval(tick, 1000);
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

// the settings page: Change opens the editor in place — new value, cancel,
// save, as the mockup draws it — and save posts through the permission model.
// a refusal is shown in the row, because the refusal is the model working.
document.addEventListener('click', (event) => {
  const open = event.target.closest('[data-action="change-setting"]');
  if (!open) return;
  const row = open.closest('.setting-row');
  if (row.querySelector('[data-setting-editor]')) return;
  const current = row.querySelector('.current-value').textContent;
  const editor = document.createElement('span');
  editor.setAttribute('data-setting-editor', '');
  editor.innerHTML = `<input type="text" value="${current.replace(/"/g, '&quot;')}" data-new-value>
    <button data-setting-save="${open.getAttribute('data-setting')}">Save</button>
    <button data-setting-cancel>Cancel</button>`;
  open.replaceWith(editor);
});
document.addEventListener('click', (event) => {
  if (event.target.closest('[data-setting-cancel]')) {
    window.location.reload();
    return;
  }
  const save = event.target.closest('[data-setting-save]');
  if (!save) return;
  const row = save.closest('.setting-row');
  const value = row.querySelector('[data-new-value]').value;
  fetch('/settings-change', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ setting: save.getAttribute('data-setting-save'), value }),
  }).then((r) => r.json()).then((result) => {
    if (result.refused) {
      const note = document.createElement('p');
      note.className = 'what-it-does';
      note.textContent = result.refused;
      row.appendChild(note);
    } else {
      window.location.reload();
    }
  });
});

// the search filters the rows — the box does what it says
document.addEventListener('input', (event) => {
  if (!event.target.matches('[data-search]')) return;
  const query = event.target.value.toLowerCase();
  document.querySelectorAll('.setting-row[data-key]').forEach((row) => {
    row.style.display = row.textContent.toLowerCase().includes(query) ? '' : 'none';
  });
});

// the activity log's search — search only, no filters, and it searches:
// entries that do not match hide; a day left empty folds itself away
document.addEventListener('input', (event) => {
  if (!event.target.matches('[data-role="search-only"]')) return;
  const query = event.target.value.toLowerCase();
  document.querySelectorAll('.log-day').forEach((day) => {
    let visible = 0;
    day.querySelectorAll('li').forEach((row) => {
      const show = row.textContent.toLowerCase().includes(query);
      row.style.display = show ? '' : 'none';
      if (show) visible += 1;
    });
    day.style.display = visible ? '' : 'none';
  });
});
