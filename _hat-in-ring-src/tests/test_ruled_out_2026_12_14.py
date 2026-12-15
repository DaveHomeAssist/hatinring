"""Whitmer, Ocasio-Cortez and Carlson ruled out (human-confirmed 2026-12-14).

Dave's call, audit DATA-001/002/003. Each is an on-record statement from a
trusted outlet, confirmed through the review-queue path (review_decisions.json
-> Dataset.apply_review_item) rather than edited in by hand:

  * Whitmer  - AP interview, Dec 10 2026: "I am not running for president in 2028."
  * Ocasio-Cortez - AP, Dec 8 2026: runs for Senate, forgoes a presidential campaign.
  * Carlson  - Forbes via Yahoo, Dec 14 2026: told Politico Playbook he has no plans to run.

Rubio is deliberately NOT here: he is still "Positioning" (has never said no).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from hatring.classify import Classified
from hatring.merge import Dataset
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent
RECS = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))
BY_ID = {r["id"]: r for r in RECS}
QUEUE = json.loads((ROOT / "data" / "review_queue.json").read_text(encoding="utf-8"))
RESOLVED = set(json.loads((ROOT / "data" / "review_resolved.json").read_text(encoding="utf-8")))

RULED_OUT = ["whitmer", "aoc", "carlson"]
SOURCES = {
    "whitmer": "apnews.com/article/gretchen-whitmer-2028",
    "aoc": "apnews.com/article/alexandria-ocasiocortez-schumer",
    "carlson": "yahoo.com/news/politics/articles/tucker-carlson-rules-2028-run",
}


@pytest.mark.parametrize("pid", RULED_OUT)
def test_ruled_out_label_and_bucket(pid):
    assert derive_status(BY_ID[pid]["keys"]) == (0, "Ruled out")
    assert BY_ID[pid]["bucket"] == "out"
    assert "ruledOut" in BY_ID[pid]["keys"]


@pytest.mark.parametrize("pid", RULED_OUT)
def test_reviewed_with_a_cited_source(pid):
    rev = BY_ID[pid]["statusReviewed"]
    assert rev["status"] == "Ruled out" and rev["date"] == "2026-12-14"
    assert SOURCES[pid] in rev["url"]
    assert SOURCES[pid] in BY_ID[pid]["sourceUrl"]
    assert BY_ID[pid]["history"][-1]["to"] == 0     # transition recorded for the timeline


def test_confirmed_items_resolved_and_not_requeued():
    from hatring.merge import review_rid
    in_queue = {i["rid"] for i in QUEUE}
    for pid in RULED_OUT:
        url = "https://" + {
            "whitmer": "apnews.com/article/gretchen-whitmer-2028-trump-democrats-michigan-b9d0fbf16190784897455ade1e518211",
            "aoc": "apnews.com/article/alexandria-ocasiocortez-schumer-progressive-2028-senate-aoc-0f3eb6e13ac03d44ccf60da3d29a751c",
            "carlson": "www.yahoo.com/news/politics/articles/tucker-carlson-rules-2028-run-151707814.html",
        }[pid]
        rid = review_rid(BY_ID[pid]["name"], url, ["ruledOut"])
        assert rid in RESOLVED and rid not in in_queue, pid
    assert not (in_queue & RESOLVED)                  # nothing is both pending and resolved


def test_review_decisions_inbox_is_consumed():
    assert json.loads((ROOT / "data" / "review_decisions.json").read_text(encoding="utf-8")) == []


def test_rubio_is_not_swept_up():
    assert derive_status(BY_ID["rubio"]["keys"])[1] == "Positioning"


@pytest.mark.parametrize("pid", RULED_OUT)
@pytest.mark.parametrize("keys", [["consideringQuote"], ["softConsidering", "mediaBlitz"],
                                  ["earlyState", "donors"]])
def test_next_daily_ingest_cannot_flip_them_back(tmp_path, pid, keys):
    """News only ADDS keys and ruledOut outranks every softer key, so an
    'actively considering' headline on the next run cannot un-rule them out."""
    recs = json.loads(json.dumps(RECS))
    ds = Dataset(recs, today=date(2026, 12, 15))
    name = BY_ID[pid]["name"]
    c = Classified(person_id=pid, name_guess=name, keys=keys, confidence="High",
                   headline=f"{name} weighing a 2028 run, allies say",
                   url="https://example.test/x", source="Politico",
                   date="2026-12-15", trusted=True)
    ds.update([c], [], tmp_path / "signals.jsonl")
    assert derive_status(ds.by_id[pid]["keys"]) == (0, "Ruled out")
    assert ds.by_id[pid]["bucket"] == "out"


def test_tiles_recounted():
    by_label: dict[str, int] = {}
    for r in RECS:
        lab = derive_status(r["keys"])[1]
        by_label[lab] = by_label.get(lab, 0) + 1
    assert by_label["Declared"] == 1
    assert sum(by_label.values()) == 41
    latest = json.loads((ROOT.parent / "data" / "latest.json").read_text(encoding="utf-8"))
    rows = {c["id"]: c for c in latest["candidates"]}
    for pid in RULED_OUT:
        assert rows[pid]["statusLabel"] == "Ruled out" and rows[pid]["tier"] == 0
