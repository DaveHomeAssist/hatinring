# Handoff: escalation guard and label correction (2026-10-19)

> 2026-11-30: this code was written Oct 19 (commit 7c801dae) but never pushed.
> It was ported onto current main on Nov 30 without its Oct data. The label
> corrections were redone against Nov 30 facts (see CHANGELOG 2026-11-30);
> Royce White is not added (open question for Dave, see config.yaml).

## Why
The rules classifier put five non-candidates on the live board as Declared
(Newsom, Cruz, Vance, Kelly, Hunter Biden) from headlines such as "...if he
launches a presidential campaign?", "...may have launched his campaign" and
"...definitely not running". Nothing reviewed it: the review queue had 176
pending items and no decisions.

## The rule
Declared and Exploratory are escalations toward a run. The pipeline applies
one only when:

1. it comes from the FEC (`apply_fec`, authoritative), or
2. the news item is from a trusted source: `classify.TRUSTED_SOURCES` /
   `TRUSTED_DOMAINS` (AP, Reuters, NYT, WaPo, Politico, FEC) or a domain in
   the person's `official_domains` in `config.yaml`, or
3. a human confirms the queued item (`data/review_decisions.json`,
   `{"rid": ..., "action": "confirm"}`), which runs `apply_review_item`.

Anything else lands in `data/review_queue.json` with `kind: "escalation"`
and the note "escalation — needs a trusted source or human review". Other
keys on the same item (staffing, donors, ...) still apply.

Before trust is even checked, `classify_item` drops Declared/Exploratory
inside a conditional, hedged or question clause, demotes a conditional
"considering" quote to softConsidering, and drops every escalation when the
item also carries an explicit denial.

## Where the corrections live
`data/candidates.json` is the persistent store: each daily run loads it and
only ever adds keys, and the old signals are already in `signals.jsonl`, so
they are never re-applied. Corrected records carry a `statusReviewed` stamp
(date, status, source URL). Matching `momentum_snapshots.jsonl` tier values
were corrected so the timeline does not rebuild the removed moves. Momentum
scores (`s`) in those snapshots were left as recorded.

## Known gaps (not fixed here)
- Person matching takes the first watchlist alias in the headline, so a story
  about Cruz that names Vance can land on Vance. Escalations from those are
  now held for review, but lower-tier keys can still be misattributed.
- 176 review items are still unworked; escalations will add to them.
- Bovino and Jorgensen (Exploratory) were not re-verified.

## Adding a trusted source
Edit `TRUSTED_SOURCES` / `TRUSTED_DOMAINS` in `hatring/classify.py`, add a
case to `tests/test_escalation_guard.py::test_trusted_source_allowlist`, and
note it in `CHANGELOG.md`.
