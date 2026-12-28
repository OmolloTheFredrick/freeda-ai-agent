// the paper reader's two tools — local to the reading, never sent anywhere
// highlight: press the tool, then press a line; the line keeps the mark.
// it is the member's own mark on their own copy, like the pencil it replaces.
document.addEventListener('click', (event) => {
  const tool = event.target.closest('[data-highlight-tool]');
  if (tool) {
    document.body.classList.toggle('highlight-armed');
    tool.classList.toggle('dk');
    return;
  }
  if (document.body.classList.contains('highlight-armed')) {
    const line = event.target.closest('.ln');
    if (line) line.classList.toggle('hl');
  }
});

// show-changes reveals what the update changed — the corrected line, not a popup
document.addEventListener('click', (event) => {
  const toggle = event.target.closest('[data-show-changes]');
  if (!toggle) return;
  event.preventDefault();
  document.querySelectorAll('.ln-change').forEach((el) => el.classList.toggle('shown'));
  toggle.textContent = toggle.textContent.includes('Show') ? 'Hide changes' : 'Show changes';
});

// signing and approving are not decorations: each press posts to the server,
// the kernel answers — including refusing — and the page re-renders the record
async function portalPost(path, payload) {
  const response = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
  });
  return response.json();
}

document.addEventListener('click', async (event) => {
  const interest = event.target.closest('[data-interest]');
  if (interest) {
    const result = await portalPost('/portal/api/interest', {answer: interest.dataset.interest});
    if (!result.error) window.location.reload();
    return;
  }
  const sign = event.target.closest('[data-action="sign"]');
  if (sign) {
    const result = await portalPost('/portal/api/sign', {});
    if (result.refused) {
      sign.insertAdjacentText('afterend', ' ' + result.refused);
      return;
    }
    window.location.reload();
    return;
  }
  const chair = event.target.closest('[data-chair-action]');
  if (chair) {
    const result = await portalPost('/portal/api/chair-action',
      {action: chair.dataset.chairAction, request: chair.dataset.request});
    if (!result.refused) window.location.reload();
    return;
  }
  // the 15 seconds are the kernel's, not the button's: the press always posts,
  // and when they have passed the refusal says so — that answer is the mechanism
  const undo = event.target.closest('[data-chair-undo]');
  if (undo) {
    const result = await portalPost('/portal/api/chair-undo', {request: undo.dataset.chairUndo});
    if (result.refused) {
      undo.insertAdjacentText('afterend', ' ' + result.refused);
      undo.remove();
      return;
    }
    window.location.reload();
  }
});

// saving a comment is the kernel's business: visibility is widened only,
// the deletion rule is the kernel's answer, and the outcome shows on the page
document.addEventListener('click', async (event) => {
  const save = event.target.closest('[data-save-comment]');
  if (!save) return;
  const card = save.closest('.card');
  const text = card.querySelector('[data-comment-text]').value;
  const picked = card.querySelector('input[name="w"]:checked');
  const result = await portalPost('/portal/api/comment',
    {text, visibility: picked ? picked.value : 'only-me'});
  const outcome = card.querySelector('[data-comment-outcome]');
  outcome.hidden = false;
  outcome.textContent = result.refused ? result.refused
    : `Saved — visible to ${picked ? picked.closest('label').textContent.trim().split(/\\s{2,}/)[0] : 'only you'}; ${result.deletion}.`;
  if (!result.refused) card.querySelector('[data-comment-text]').value = '';
});

// the declaration: adding and signing are posts into the declarations kernel
document.addEventListener('click', async (event) => {
  const add = event.target.closest('[data-add-interest]');
  if (add) {
    const input = document.querySelector('[data-interest-detail]');
    const result = await portalPost('/portal/api/interest-add',
      {detail: input.value, category: 'Directorships'});
    if (!result.refused) window.location.reload();
    return;
  }
  const signDecl = event.target.closest('[data-sign-declaration]');
  if (signDecl) {
    const result = await portalPost('/portal/api/declare-sign', {});
    if (result.refused) {
      signDecl.insertAdjacentText('afterend', ' ' + result.refused);
      return;
    }
    window.location.reload();
  }
});
