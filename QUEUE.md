# Hat-in-Ring queue (hatinring.com) — 2 weeks from Dec 21, 2026

> **One task list:** `DB | Agent Work Queue` in Dave's Notion is the task list for every agent, and its page holds the full rules. This file is this repo's claim lock and working copy of those rows. Claim here first by push, then set the matching row (Queue Key `hatinring/Q-001`) to agree. Every new task gets a row too. Close both in the same session, with the date, the result and a commit or PR link. If the two disagree, check git and the PR, then correct both. If you cannot write to Notion, update this file and say so in your report.

## How to Claim
1. Sync: `git fetch origin && git pull --rebase origin main`.
2. Pick the highest-priority `open` task whose dependencies are `done` (a `claimed` task may be reclaimed only if its `lease_until` expired more than 15 minutes ago and its branch/PR has no commits in the last 30 minutes).
3. Claim: set `status: claimed`, `claimed_by` (e.g. `grokbot:wire-desk`, `codex:mickey`, `claude:duncan`), `claimed_at`, and `lease_until` (+2h). Commit `queue: claim Q-XXX (<agent>)` and push to `main`.
4. If the push is rejected, `git pull --rebase origin main` and re-read this file. If someone else claimed your task, drop your claim and pick the next `open` task. Never force-push or overwrite an active claim.
5. Do the work on a feature branch, open a PR, run the full `pytest -q` in `_hat-in-ring-src` locally, and merge when CI is green (merges and deploys do not wait for Dave's yes, per Dave's Dec 15 rule). No force-push, no `--no-verify`.
6. Close: mark `[x]`, `status: done`, fill `branch_or_pr` and verification proof in `notes:`, commit `queue: complete Q-XXX (<agent>)`, push. Blocked: `status: blocked`, `claimed_by: none`, exact blocker in `notes:`. Handoff: push the WIP branch, `status: open`, `claimed_by: none`, resume notes plus branch name in `notes:`.
7. Park as `blocked` (never run autonomously): spending, destructive deletions, and external sends. Notion writes are allowed. One active claim per agent unless tasks are independent. Never remove or disable analytics.

Full protocol: `/home/box/Dave/queues/CLAIM-PROTOCOL.md` (box). Audit definitions: `audit-11-reconciliation.md` (AUD-### IDs below).

## Current state (Dec 21, 2026)
- Live site is fresh: `data/latest.json` `as_of` 2026-12-21. Daily ingest and Pages deploy have been green Dec 15 and Dec 17–21.
- Recently completed: AUD-001 (Pages deploy split, #21), AUD-002 (Whitmer, AOC, Carlson ruled out), AUD-011 (FEC key and money panel live Dec 15), AUD-020 and AUD-022 (see Dec 14–16 fixes).
- Phillies Wire is out of scope here (paused until Feb 2027).

## Phase 1 — Safety net and hardening (open)

- [x] **Q-001** — AUD-007: Golden headline corpus and 7-day replay harness (unblocks Q-005 and Q-006)
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-21T23:50:10-05:00`
  - `lease_until:` `2026-12-22T01:50:10-05:00`
  - `branch_or_pr:` `feat/q-001-golden-corpus`
  - `done_when:` `tests/golden/` holds a corpus of the historical false positives (Oct 19, Nov 30, Dec 8, Dec 16 incidents plus the audit probe list) and sampled real headlines, each with title, source, expected person and expected keys; a test runs the corpus under pytest (so it runs in the daily ingest's test step) and reports a readable diff on change; a replay script re-classifies stored headlines for the last 7 days and lists status changes against a committed baseline, and the replay over the stored signal history shows only the expected diff. No behaviour change to the classifier or pipeline.
  - `notes:` Done Dec 21: merged d5022376 (#25, commit 5111f6a3). 266-row golden corpus (tests/golden/headlines.jsonl) ratcheted to current output; tests/test_golden_corpus.py runs in pytest (401 passed, was 397). Replay: python -m tests.golden.replay [--days 7|--check] over frozen Dec 21 snapshot; full history 622 stored headlines / 141 differ from stored, last 7 days 17 / 6 changed; baseline matches. Test-only, no classifier or pipeline change.

- [x] **Q-002** — AUD-009: Honest freshness on news outage
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-22T00:02:09-05:00`
  - `lease_until:` `2026-12-22T02:02:09-05:00`
  - `branch_or_pr:` `https://github.com/DaveHomeAssist/hatinring/pull/28`
  - `done_when:` Fetch returns per-source status; ingest stats (feeds ok/total, items) are written into `freshness.json` and a committed `ingest_health.jsonl`; the job fails when items == 0 or feeds ok < 50%; a test with feedparser patched empty exits non-zero, and one dead feed shows `ok:false`. Changes to the public freshness contract must stay backward compatible with the dashboard.
  - `notes:` Done Dec 22: merged be60f3aa (#28, commit 850f04c9). Per-source status from fetch; freshness.json gains an ingest block (feeds ok/total, items, problems) and data/ingest_health.jsonl gets one row per day; news ingest exits 3 when items==0 or feeds ok <50 percent, so the workflow skips commit and fires the pipeline-failure alert. tests/test_ingest_health.py: empty feedparser exits 3, one dead feed shows ok:false. Local 427 passed; CI green. Not included: on-page text (failed run is not published, existing 48h banner covers it).

- [x] **Q-003** — AUD-030: Add workflow and socket timeouts
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-21T23:55:34-05:00`
  - `lease_until:` `2026-12-22T01:55:34-05:00`
  - `branch_or_pr:` `feat/q-003-timeouts`
  - `done_when:` `timeout-minutes: 20` on the ingest job and `10` on the deploy jobs; `news.fetch_query` runs inside the existing `_socket_timeout`; a test against a black-hole host ends inside the timeout.
  - `notes:` Done Dec 21: merged (#26). timeout-minutes 20 on ingest, 10 on deploy build and deploy jobs; news.fetch_query wrapped in _socket_timeout (20 s) and returns [] on failure. tests/test_timeouts.py: black-hole host ends inside the timeout. Local 404 passed; CI security baseline green.

- [x] **Q-004** — AUD-036: Enforce `http`/`https` news link scheme
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-21T23:57:24-05:00`
  - `lease_until:` `2026-12-22T01:57:24-05:00`
  - `branch_or_pr:` `feat/q-004-link-scheme`
  - `done_when:` Only `http` and `https` links are kept at ingest; a unit test with a `javascript:` item passes; the dashboard renders such an item with an inert link.
  - `notes:` Done Dec 21: merged (#27). news.safe_link keeps only absolute http/https links at ingest; sourceUrl backfill checked too; candidate pages already scheme-check links. tests/test_link_scheme.py covers javascript: at ingest and inert candidate-page render. Local 418 passed; CI security baseline green.

## Phase 2 — Classifier and FEC correctness (after Q-001)

- [x] **Q-005** — AUD-005: Classifier guards for news-sourced Declared/Exploratory, considering keys, and subject attribution
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-22T00:09:01-05:00`
  - `lease_until:` `2026-12-22T02:09:01-05:00`
  - `branch_or_pr:` `https://github.com/DaveHomeAssist/hatinring/pull/29`
  - `done_when:` News-sourced Declared and Exploratory route to review (trust gate kept and tightened); office and question-mark guards on the considering keys; attribution follows the headline subject, not the first watchlist match; golden corpus shows no unreviewed diff; "AOC announces run for the Senate" and a "?" headline cannot set Declared or considering. Do not just widen the denylist; no LLM classifier.
  - `notes:` Done Dec 22: merged (#29, branch feat/q-005-classifier-guards). Every news Declared/Exploratory is held for review (trusted flag kept on the review item); considering keys about another office and question headlines set no Declared/considering; attribution follows the headline subject. Golden corpus reviewed diff: 4/266 rows (g038, g039, g040, g058), replay 7 more intended changes; baselines updated. Review volume bounded: 15/622 stored headlines classify declared/exploratory. Local 446 passed; CI green. Board unchanged: only Greaney Declared.

- [x] **Q-006** — AUD-006: FEC match by candidate ID only
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-22T00:15:01-05:00`
  - `lease_until:` `2026-12-22T02:15:01-05:00`
  - `branch_or_pr:` `https://github.com/DaveHomeAssist/hatinring/pull/30`
  - `done_when:` FEC filers bind by candidate ID only (`fec_ids` in `candidates.json`); unmatched filers go to review; mocks cover namesake, terminated committee (Royce White), and pagination/backoff; namesake test passes; `fec.py` coverage above 80%.
  - `notes:` Done Dec 22: merged (#30). FEC filers bind by candidate ID only; name-only matches (namesake) go to review as kind fec-unmatched; terminated committees no longer map to declared. tests/test_fec_aud006.py covers namesake, 429/backoff, pagination, mapping, terminated committee. fec.py coverage 99 percent (was 67). Local 458 passed; CI green.

## Phase 3 — Public history cleanup

- [x] **Q-007** — AUD-016: Correct false Landrieu and Yang Declared events and deduplicate timeline rows
  - `status:` `done`
  - `claimed_by:` `none`
  - `claimed_at:` `2026-12-22T00:20:35-05:00`
  - `lease_until:` `2026-12-22T02:20:35-05:00`
  - `branch_or_pr:` https://github.com/DaveHomeAssist/hatinring/pull/31 (merged f1ebffc5; feature commit c9bf681d)
  - `done_when:` The Landrieu "Declared" (Apr 19) and Yang "Declared" (Oct 1, 2025) events are removed or marked corrected; Landrieu's displayed mezha.net headline is replaced with the MS NOW Nov 12 item; reconstructed rows within 2 days are de-duplicated; no Declared transition remains in the timeline except Greaney; no (id, from, to) appears twice. Data correction only; no destructive deletion of history beyond marking corrected.
  - `notes:` Done 2026-12-22. History entries kept and marked corrected (not deleted). timeline.json 32 -> 20 events. tests/test_timeline_corrections.py (6 new); full suite 464 passed. Security baseline green. Deploy green; live data/latest.json timeline has 20 events, 0 Declared rows, 0 mezha.net, no duplicate (id, from, to); /c/landrieu/ shows the MS NOW headline. The iOS Build check was cancelled before running because its runner label macos-14-arm64-us-default is not supported (same on Dec 15); not caused by this change.

## Parked (blocked)

- [ ] **Q-008** — AUD-004: Review-queue lane and 30-day expiry
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Review queue has a working lane and items expire after 30 days.
  - `notes:` Needs Dave's policy call: auto-apply 2 trusted denials within 48h, or manual weekly review.

- [ ] **Q-009** — AUD-008: Test-gate split
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Contract tests block the ingest; editorial checks quarantine the record and still publish.
  - `notes:` Needs Dave's yes on the contract-block vs editorial-quarantine split.

- [ ] **Q-010** — AUD-013: Fix Rubio bucket to `soft` and refresh headline
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Rubio stays at Positioning with bucket `soft` and a current headline.
  - `notes:` Needs Dave's yes.

- [ ] **Q-011** — AUD-010: Single canonical status model
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Board counts agree from one canonical status model.
  - `notes:` Depends on Q-010.

- [ ] **Q-012** — AUD-024: Protect `main` against force-push and deletion
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Branch protection blocks force-push and deletion on `main` without requiring reviews (so the 6 AM ingest keeps working).
  - `notes:` Needs Dave's yes.

- [ ] **Q-013** — AUD-037: Close issue #19 and auto-close on recovery
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Issue #19 closed; pipeline-failure issues close automatically on recovery.
  - `notes:` Needs Dave's yes.

- [ ] **Q-014** — Optional cosmetic fix: strip `T00:00:00` from money panel coverage date
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Money panel shows the coverage date as a date only.
  - `notes:` Waiting on Dave.

- [x] **Q-015** — Refresh stale `SFT | Hat In Ring` Notion `Next Step` and Open Items table
  - `status:` `done`
  - `claimed_by:` `grokbot:wire-desk`
  - `claimed_at:` `2026-12-28T00:08:00-05:00`
  - `lease_until:` `2026-12-28T02:08:00-05:00`
  - `branch_or_pr:` `main (Notion-only task; claim a6ff3840)`
  - `done_when:` Notion page reflects current state.
  - `notes:` Done 2026-12-28 (about 12:15 AM ET). Updated https://www.notion.so/3b5255fc8f4481208814c86b6853dfd5 (SFT | Hat In Ring): Next Action and Next Step rewritten to the Dec 28 state, Last Update set to 2026-12-28, and a dated Dec 28 status entry with commit links, live URL and the Dec 15 to 27 watch table appended. The stale Open items (Dec 14) table is no longer on the page (moved Dec 26 to LOG | Hat In Ring | Project page updates, 442255fc8f44814c8efdfa91ca83c0b7, kept as history); the new entry records that its rule-out and money-fix rows are out of date. Re-fetched and verified. Live check: latest.json HTTP 200, as_of 2026-12-27. DB | Agent Work Queue row hatinring/Q-015 left for Sgt Pepper.

- [ ] **Q-016** — AUD-001 14-day deploy-fix watch summary
  - `status:` `blocked`
  - `claimed_by:` `none`
  - `claimed_at:` `none`
  - `lease_until:` `none`
  - `branch_or_pr:` `none`
  - `done_when:` Summary of deploy runs Dec 15–28 written after the window ends.
  - `notes:` Ledger verified Dec 28, about 12:10 AM ET (gh run list). Dec 15 success (ingest 49526733299, deploy 49527129290). Dec 16 scheduled ingest failed 49782673909 (AOC label test), deploy skipped; fixed and rerun 49804969750, deploy 49805452390. Dec 17 to 21 success every day (deploys 50039388427, 50283176227, 50480140434, 50617484137, 50787779101). Dec 22 scheduled ingest failed 51042182764 (review-queue schema and Rubio tests), deploy skipped; fixed by cdce9755, rerun 51069028102, deploy 51069543571. Dec 23 scheduled ingest failed 51317368561 (tests/test_ingest_health.py::test_trusted_source_zero_three_days_alerts, expected 3 days running, got 4), deploy skipped 51317843711, no same-day rerun; site kept Dec 22 data until Dec 24. Dec 24 to 27 success every day (deploys 51572794194, 51775765783, 51939205209, 52099791288). Day 14, the Dec 28 6:00 AM ET scheduled run, is the final check before closing Q-016.
