"""Live-board status labels (standing rules, not a dated snapshot).

Originally pinned 2026-11-30; kept undated so it guards the rules themselves.

Only Dan Greaney is Declared (FEC Form 2 P80009384). Jo Jorgensen runs an
exploratory committee (C00953760). Nine others were keyword-escalated to
Declared and are corrected here. Royce White is an open question for Dave
(TODO(Dave) in config.yaml): he must never be auto-Declared.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from hatring.classify import Classified
from hatring.merge import Dataset
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent
RECS = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))
BY_ID = {r["id"]: r for r in RECS}


def label(pid):
    return derive_status(BY_ID[pid]["keys"])[1]


def test_greaney_is_declared_with_fec_id():
    assert label("greaney") == "Declared"
    assert "P80009384" in BY_ID["greaney"].get("fec_ids", [])
    assert BY_ID["greaney"]["bucket"] == "formal"


def test_jorgensen_is_exploratory():
    assert label("jorgensen") == "Exploratory"
    assert BY_ID["jorgensen"]["bucket"] == "formal"


@pytest.mark.parametrize("pid", ["newsom", "cruz", "vance", "kelly",
                                 "khanna", "lemon", "hunter", "rubio"])
def test_not_declared(pid):
    assert label(pid) not in ("Declared", "Exploratory"), pid
    assert "declared" not in BY_ID[pid]["keys"], pid


# Ruled out by Dave's decision (Whitmer, AOC, Carlson on 2026-12-14/15; Hunter
# Biden earlier). A ruled-out candidate must never carry an escalation key.
RULED_OUT = ["aoc", "whitmer", "carlson", "hunter"]


@pytest.mark.parametrize("pid", RULED_OUT)
def test_ruled_out_never_declared(pid):
    assert "ruledOut" in BY_ID[pid]["keys"], pid
    assert label(pid) == "Ruled out", pid
    assert not ({"declared", "exploratory"} & set(BY_ID[pid]["keys"])), pid
    assert BY_ID[pid]["bucket"] == "out", pid


def test_bovino_is_exploratory():
    assert label("bovino") == "Exploratory"


def test_hunter_biden_ruled_out():
    # His own headline: "definitely not running".
    assert label("hunter") == "Ruled out"
    assert BY_ID["hunter"]["bucket"] == "out"


def test_only_greaney_declared_on_board():
    assert sorted(r["id"] for r in RECS
                  if derive_status(r["keys"])[1] == "Declared") == ["greaney"]


def test_royce_white_not_auto_declared():
    white = [r for r in RECS if r["id"] == "royce-white" or r["name"] == "Royce White"]
    assert all(derive_status(r["keys"])[1] != "Declared" for r in white)
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert not any(w.get("id") == "royce-white" for w in cfg.get("watchlist", []))


def test_formal_bucket_matches_status_label():
    """The "Formal" tile counts bucket == formal; badges use the status label."""
    for r in RECS:
        formal_label = derive_status(r["keys"])[1] in ("Declared", "Exploratory")
        assert (r["bucket"] == "formal") == formal_label, (r["id"], r["bucket"])


def test_trusted_escalation_waits_for_review_and_bucket_stays(tmp_path):
    rec = {"id": "landrieu", "name": "Mitch Landrieu", "party": "Democrat",
           "role": "x", "bucket": "considering", "keys": ["earlyState"],
           "conf": "Medium", "delta": 0, "lastSignal": "2026-09-01",
           "headline": "h", "why": "w", "quote": "", "tags": []}
    c = Classified(person_id="landrieu", name_guess="Mitch Landrieu",
                   keys=["declared"], confidence="High",
                   headline="Mitch Landrieu announces 2028 presidential campaign",
                   url="https://apnews.com/x", source="Associated Press",
                   date="2026-11-30", trusted=True)
    ds = Dataset([rec], today=date(2026, 11, 30))
    ds.update([c], [], tmp_path / "signals.jsonl")
    # AUD-005: a news escalation is held for review; the bucket does not move.
    assert derive_status(ds.by_id["landrieu"]["keys"])[1] != "Declared"
    assert ds.by_id["landrieu"]["bucket"] == "considering"
    assert any(r.get("kind") == "escalation" for r in ds.review)
