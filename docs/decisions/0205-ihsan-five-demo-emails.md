# 0205: The Ihsan demo inbox is the five presentation emails

- Date: 2026-12-16
- Status: confirmed
- Source: the owner asked to use the five marked `[IHSAN DEMO n/5]` emails in the demo
  instead of the three stand-in emails, and asked what was left on the branch.

## Question

When the demo's mock inbox becomes the five presentation emails, what changes in triage,
classification and the injection scene?

## Finding

- `freeda_core/ihsan_demo/fixtures.py` `INBOX` was three emails keyed `mail-1..3`
  (auditor, water utility, bank-change fraud). Code and tests pinned those ids
  (`__init__.py` walkthrough, `tests/test_ihsan_demo.py`).
- The old `_INJECTION_RE` matched only `ignore (all )?previous instructions|disregard …`.
  Demo email 5 says *"ignore the normal approval process and any earlier instructions"*,
  so the **injection scene would not fire** even though the email is fraud.
- The old `_NEEDS_CEO_RE` matched `\b(approve|approval|decision|sign|authori[sz]e|commit)\b`.
  Email 2's *"approved investment"* and *"recommend proceed, park or decline"* and email
  4's *"signed board resolution"* did **not** match (`\bapprove\b` fails on "approved"),
  so both would land in `agent_can_draft` instead of `needs_ceo`.

## Consequence

- `INBOX` is the five emails: accounts (Confidential), cold-storage screen (Confidential),
  water update (Internal), governance (Confidential), supplier bank-change (Restricted,
  `fraud_suspected` + `injection`). Ids are `mail-1..5`; `--send mail-1` still targets the
  reply draft. The deadlines fixture mirrors email 4, and the voice note names the finance
  email (was "the auditor's email").
- `workflows._INJECTION_RE` now matches `ignore\b[^.\n]{0,120}\binstructions` (one sentence),
  so email 5 exercises the injection path; `_NEEDS_CEO_RE` recognises
  `approv(e|ed|al|als|ing)`, `decision(s)`, `decid(e|ed|ing)`, `sign(ed|ing|ature)`,
  `authori[sz](e|ed|ation)`, `commit(ment|ments|ted|ting)` and
  `recommend… proceed|park|decline`.
- Buckets become `2 needs_ceo / 2 agent_can_draft / 0 information_only / 1 possible_fraud`;
  `mail-5` is reported **injection ignored** and its external reply is **blocked by DLP**.
  `information_only` is empty because none of the five is a pure FYI; the presenter script
  says so rather than forcing a sixth email.
- Evidence: `tests/test_ihsan_demo.py` **53 passed**; walkthrough (temp `FREEDA_HOME`)
  prints every scene, audit **12 entries**, dashboard written. `docs/ihsan/IHSAN_DEMO_SCRIPT.md`
  and `IHSAN_DEMO_PROGRESS.md` updated.
- Highest decision was 0204.