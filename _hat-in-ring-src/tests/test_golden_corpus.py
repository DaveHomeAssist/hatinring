"""Golden headline corpus and replay harness (AUD-007).

A ratchet over classify.classify_item: every corpus row records the classifier's
CURRENT output (person, keys, trusted, discovery, dropped). Any change fails
here with a readable diff. When a change is intended (AUD-005, AUD-006), review
the diff, then refresh with

    UPDATE_GOLDEN=1 pytest -q tests/test_golden_corpus.py

and explain the change in the commit message. Rows are never hand-labelled as
"correct": known false positives (e.g. audit probe headlines that still fire
Declared) are recorded as they behave today, so fixing them shows up as a diff.

The replay compares stored headlines (evidence, review queue, signal log) with
the current classifier over the full history and the last 7 days, against
tests/golden/replay_baseline.json. Stored data grows daily, so the replay test
checks invariants and prints the report; compare strictly with
`python -m tests.golden.replay --check` before and after a classifier change.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
import yaml

from hatring.classify import classify_item
from hatring.news import NewsItem
from tests.golden import replay as rp

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CORPUS = HERE / "golden" / "headlines.jsonl"
WATCHLIST = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["watchlist"]


def _rows() -> list[dict]:
    return [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines() if l.strip()]


def _run(r: dict) -> dict:
    c = classify_item(NewsItem(title=r["title"], summary=r.get("summary", ""), url=r["url"],
                               source=r["source"], published="2026-12-21", query="q",
                               scoped=r.get("scoped", True)), WATCHLIST)
    if c is None:
        return {"person": None, "keys": [], "trusted": False, "discovery": False, "dropped": True}
    return {"person": c.person_id, "keys": list(c.keys), "trusted": bool(c.trusted),
            "discovery": bool(c.discovery), "dropped": False}


def test_corpus_is_well_formed():
    rows = _rows()
    assert len(rows) >= 250
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    origins = {r["origin"] for r in rows}
    for need in ("incident-2026-10-19", "incident-2026-12-08", "incident-2026-12-16",
                 "audit-probe", "genuine-launch", "stored-evidence", "stored-review"):
        assert need in origins, need
    assert sum(1 for r in rows if r["origin"].startswith("stored-")) >= 200


def test_golden_corpus_matches_classifier():
    rows = _rows()
    t0 = time.perf_counter()
    diffs = []
    for r in rows:
        now = _run(r)
        if now != r["golden"]:
            diffs.append((r, now))
    elapsed = time.perf_counter() - t0
    if os.environ.get("UPDATE_GOLDEN") == "1":
        for r, now in diffs:
            r["golden"] = now
        CORPUS.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                          encoding="utf-8")
        pytest.skip(f"golden corpus refreshed: {len(diffs)} rows updated")
    if diffs:
        lines = [f"{len(diffs)} of {len(rows)} golden rows changed:"]
        for r, now in diffs:
            lines.append(f"  {r['id']} [{r['origin']}] {r['title'][:100]}")
            lines.append(f"      golden: {r['golden']}")
            lines.append(f"      now:    {now}")
        lines.append("If intended, review and refresh with UPDATE_GOLDEN=1.")
        pytest.fail("\n".join(lines))
    assert elapsed < 2.0, f"corpus took {elapsed:.2f}s"


def test_replay_runs_offline_and_reports():
    full = rp.replay()
    week = rp.replay(days=7)
    assert full["items"] > 500
    assert full["signal_log_rows"] >= 768
    assert week["window"] is not None
    assert week["items"] <= full["items"]
    assert rp.BASELINE.exists()
    print(rp.format_report(week))


def test_replay_baseline_is_readable():
    base = json.loads(rp.BASELINE.read_text(encoding="utf-8"))
    assert set(base) == {"full", "last_7_days"}
    for k in base:
        assert {"items", "changed", "changes"} <= set(base[k])
