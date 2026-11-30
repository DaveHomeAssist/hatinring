# Changelog

All material Hat in Ring product, evidence, and engineering changes are recorded here, newest first.

## 2026-11-30

### Evidence and accuracy

- Corrected public status labels (human review, Nov 30 2026): only Dan Greaney is Declared (FEC Form 2, P80009384). Jo Jorgensen moves to Exploratory (exploratory committee C00953760). Newsom, Cruz, Vance, Kelly, Ocasio-Cortez, Khanna and Lemon move back to Actively considering; Hunter Biden moves to Ruled out ("definitely not running"); Rubio moves to Positioning ("not planning a run"). Removed the keyword-generated Declared/Exploratory transitions and evidence rows for those ten, reset their momentum deltas, and corrected the matching snapshot tiers so the timeline does not rebuild the bogus moves. Each corrected record carries a `statusReviewed` stamp.
- Royce White is NOT added. His committee filed an FEC termination report on Nov 23 2026; how to treat him is an open question for Dave (`TODO(Dave)` in `config.yaml`).
- The "Formal" tile and the status badges now agree: bucket `formal` is exactly the Declared + Exploratory records (Greaney, Jorgensen, Bovino), and any future Declared/Exploratory escalation moves the record into the `formal` bucket.

### Classifier and review gate (ported from the unpushed 2026-10-19 fix 7c801dae)

- Automation never sets Declared or Exploratory from keyword matches alone. News escalations apply only from an allowlisted source (AP, Reuters, NYT, WaPo, Politico, the FEC, or a candidate's `official_domains`); everything else goes to the review queue as `kind: escalation`.
- Conditional, hedged and question phrasing ("if", "may", "might", "could", "considering", "suggests") no longer fires Declared/Exploratory, and an explicit denial ("not running", "won't run", "rules out", "definitely not", "shoots down") cancels every escalation in the item.
- `tests/test_escalation_guard.py` pins the real headlines that caused the bad labels and asserts every Declared record has an FEC id, a human review stamp, or trusted-source evidence; `tests/test_status_labels_2026_11_30.py` pins today's labels. See `docs/handoffs/2026-10-19-escalation-guard.md`.

### Mobile

- At phone widths the summary tiles wrap into a grid (3-up up to 768px, 2-up up to 480px) instead of a side-scrolling strip, and the leaderboard hides Lane, Last signal and Confidence (still on each dossier) below 480px so the table fits a 390px screen.

## 2026-08-13

### Accessibility

- Raised the Exploratory status color to WCAG AA contrast against white text.
- Replaced focusable table headers and rows with native sort and dossier buttons while retaining `aria-sort` on header cells.
- Standardized desktop and mobile interactive targets at 44px minimum with visible focus treatment.
- Removed the candidate-card headline clamp so WCAG text spacing and narrow-screen reflow no longer clip summaries.

## 2026-08-12

### Performance

- Added generator-owned 96px and 192px WebP portrait thumbnails for every referenced candidate image.
- Updated leaderboard, cards, dossier directory, and Wire avatar delivery with responsive srcset, explicit dimensions, lazy loading, and asynchronous decode.
- Retained the larger optimized portrait only for dossier and static candidate-page contexts that need it.

### Security and operations

- Added pinned dependency, secret, and configuration scanning.
- Enabled Dependabot vulnerability alerts, automated security fixes, and weekly Python and Actions updates.
