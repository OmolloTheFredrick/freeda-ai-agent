# 0103: A timed-out code turn keeps its block parts on the continuation

- Date: 2026-11-28
- Status: accepted
- Source: incident 010 follow-up; resolves the run-on attribution open item in 0102

## Question

Where does the run-on narration in `IMG_0959` come from, and how does a timed-out
OpenCode turn's text reach the canonical log?

## Finding

- The canonical assistant row for the fan turn
  (`~/.freeda/conversations/c-1795591061-5ea1b1.jsonl`, `ts 1795866586`, line 270)
  held 19 blocks. `blocks[0]` was a single `text` block of **1675** characters: the
  whole fan-turn narration glued with no separators ("...laid out.Now let me
  look..."), ending "...relaunch it once to load the new fan." Blocks 1-17 were the
  continued turn's `reasoning`/`text`/`tool` records and block 18 was the final
  answer ("Done. Both new apps..."). The short `IMG_0959` paragraph and the final
  answer in `IMG_0958` are the same turn on two surfaces.
- That row was written by `freeda_core/coding_agents/opencode.py` after a
  timeout-resume. `local_qwen_client._queue_code_resume` stored
  `"partial": "".join(self._code_streamed)`, and `_code_streamed` is a flat list of
  `text` deltas (appended by the adapter's text handler), so part boundaries were
  already gone. The adapter then prepended that string as a single
  `{"type": "text"}` block (`opencode.py`, the `carry` path).
- The native transcript for the same turn (OpenCode export of the fan session,
  `ses_dde1f35ecffeK4B6T4MUc6PpHY`) keeps those text parts separated by
  `reasoning`/`tool` records. `_opencode_history_rows.append_block` is therefore
  **not** the source of `IMG_0959`'s run-on, which disproves the earlier attribution
  in 0102 for this image. The helper can still merge two adjacent text parts; that
  remains a separate open item.

## Consequence

- `local_qwen_client` mirrors the adapter's `assistant_blocks` on `_code_blocks`;
  `_queue_code_resume` snapshots them into the resume alongside the legacy flat
  `partial`.
- On resume, the OpenCode adapter restores those blocks in order (a `running` tool
  becomes `stopped`) and forces the first fresh text to open a new block, so the
  carried narration and the new attempt never run together. Resume state without
  `blocks` still falls back to the joined partial.
- Tests: `tests/test_coding_agents.py::test_code_resume_carries_the_structured_blocks`,
  `::test_opencode_adapter_keeps_carried_blocks_apart`, and
  `::test_opencode_adapter_legacy_resume_partial_still_carried`.
- Verification on 2026-11-28: focused file **30 passed**; full suite **1015 ->
  1018 passed** (my run `1018 passed in 52.97s`, repeated on the committed tree
  as `1018 passed in 59.90s`); evals **41/41** and **11/11**. No live
  desktop/phone pass. Commit `d317517`.
- Deployed 2026-11-28: mobile bridge re-exec'd in place (pid `35214`;
  `bridge.info` `startedAt` `1795870322` -> `1795871008`, `uptime` 9.8 s);
  desktop workspace re-exec'd in place at 15:59:25 (pid `89963`,
  `~/.freeda/logs/workspace.log`), after `d317517`.