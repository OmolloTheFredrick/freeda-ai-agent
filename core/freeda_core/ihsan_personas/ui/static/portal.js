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
