# 0228: The Home integration script was cut short by a literal `</script>` in a comment

- Date: 2026-12-17
- Status: accepted
- Source: the owner's screenshot after a workspace restart — raw JavaScript rendered
  under the Home page

## Question
Why did the Home show the Ihsan integration JavaScript as page text, and why did the scans
card, pills and modal not appear?

## Finding
- `workspace_home_claude.html` had a JavaScript line comment containing a literal
  `<script …>…</script>` (the "accepted scan-record shapes" note). The HTML tokenizer ends
  a script element at the first `</script>`, so the rest of the integration IIFE was parsed
  as text and rendered under the page.
- The server-side widgets (notification bell, inbox rows) still rendered because
  `home_html()` injects them in Python; only the script-built scans card, pills, modal and
  click-through were dead.
- The external agent's drop had already reworded that comment; our folded copy kept the
  literal tags, so the bug came along with the fold.

## Consequence
- Reworded the comment to name the element ("a JSON script element carrying the
  data-ihsan-scans attribute…") instead of writing the tags. The integration block now
  parses and runs.
- `tests/test_ihsan_home.py::test_home_integration_script_is_not_cut_short` fails if any
  `//` comment carries `</script>`, or if a `</script>` appears between that comment and
  `window.FreedaIhsan` — so the truncation cannot come back silently.