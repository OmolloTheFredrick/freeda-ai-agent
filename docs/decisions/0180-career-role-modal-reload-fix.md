# 0180: the role modal was reloaded away by the Home re-render

- Date: 2026-12-09
- Status: confirmed
- Source: owner report; `workspace_improvements.html`, `workspace_home.html`; commit `8b62b28`

## Question
The "+ About This Role" modal opened for a few milliseconds, the page refreshed,
and the modal disappeared. Why?

## Finding
The Home host (`workspace_improvements.html`) re-renders the whole Home iframe
after every recognised message: the listener ends with

    try { const html = await bridgeCall('home_html'); if (html && frame) frame.srcdoc = html; }

That is correct for state changes (shortlist / dismiss / add_link), but the new
read-only `detail` request fell through to it too. Replying to `detail` called
`career_role_detail`, posted the payload back, then immediately replaced
`homeFrame.srcdoc`. Reassigning `srcdoc` reloads the iframe, which destroys the
modal that lives inside it — hence the brief flash and the "refresh".

## Consequence
- The `detail` branch in the host listener now **returns before** the
  `home_html` re-render. State-changing career actions still re-render as before.
- `tests/test_career_home.py` asserts the early `return;` sits between the
  `detail` branch and the `home_html` re-render, so this cannot silently regress.

## Evidence
- `tests/test_career_home.py` **14 passed**; full suite **1,424 passed, 5 failed**
  (the same 5 pre-existing).
- Root cause is the unconditional re-render at `workspace_improvements.html`
  (the trailing `try { ... home_html ... srcdoc ... }` block), observed in the
  code; no live window was opened to confirm the visual, the mechanism is the
  `srcdoc` reassignment.