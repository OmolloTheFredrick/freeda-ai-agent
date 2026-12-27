# prototypes/ — non-production experiments and demos

Nothing in this directory is part of the product. Nothing here is imported by
product code, the CLI, or the tests. Contents:

- `hello_iskg.py`, `g4vtest.py` — early library experiments.
- `ihsan-demo-dashboard.html`, `inbox_dashboard.html` — UI design demos.
- `freeda_ai_assistant_mobile_ui.html` — the mobile UI design mockup (the
  implemented phone app lives in `freeda-mobile/`).
- `music-player-isolated/` — a standalone HTML/CSS/JS music player prototype
  (the product players are `music_player.py` and friends).

Do not add product code here; do not delete things from here without checking
`git log` — these files are kept for design reference only.
