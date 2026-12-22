"""Regressions for the 2026-12-22 daily ingest failure (3 failed tests).

1. review_queue[336] (Ted Cruz, held WSJ "testing the waters" escalation) carried a
   "trusted" field that the queue schema and review.html reject.
2. Rubio, human-reviewed as "Positioning" on 2026-11-30, was moved to
   "Actively considering" by an aggregator headline ("Marco Rubio is considering a
   bid for the 2028 presidential election", Informat.ro, 2026-12-21).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from hatring.classify import classify_item
from hatring.merge import Dataset, NEWS_ESCALATION_REVIEW_NOTE, REVIEWED_STATUS_HOLD_NOTE
from hatring.news import NewsItem
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent
RECS = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))
BY_ID = {r["id"]: r for r in RECS}
QUEUE_FIELDS = {"name", "headline", "url", "source", "date", "keys",
                "note", "fec_id", "rid", "kind"}


def cls(title, source="WSJ", url="https://news.google.com/rss/articles/x", published="2026-09-02"):
    import yaml
    wl = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["watchlist"]
    return classify_item(NewsItem(title=title, summary="", url=url, source=source,
                                  published=published, query="q"), wl)


def _rec(pid, name, keys, reviewed=None):
    r = {"id": pid, "name": name, "party": "Republican", "role": "x",
         "bucket": "considering", "keys": list(keys), "conf": "Medium",
         "delta": 0, "lastSignal": "2026-09-01", "headline": "h", "why": "w",
         "quote": "", "tags": []}
    if reviewed:
        r["statusReviewed"] = {"date": "2026-11-30", "status": reviewed, "by": "human review"}
    return r


# ---- 1. review queue never carries "trusted" -----------------------------

CRUZ_WSJ = "Ted Cruz Is Testing the Waters for a 2028 Run\u2014and Taking Swipes at JD Vance - WSJ"


@pytest.mark.parametrize("source,url", [
    ("WSJ", "https://news.google.com/rss/articles/cruz-wsj"),
    ("Associated Press", "https://apnews.com/cruz-wsj"),
])
def test_held_escalation_review_item_has_only_schema_fields(tmp_path, source, url):
    c = cls(CRUZ_WSJ, source=source, url=url)
    assert c is not None and c.person_id == "cruz" and "exploratory" in c.keys
    ds = Dataset([_rec("cruz", "Ted Cruz", ["consideringQuote", "donors"])],
                 today=date(2026, 12, 22))
    ds.update([c], [], tmp_path / "signals.jsonl")
    held = [r for r in ds.review if r.get("kind") == "escalation"]
    assert held, "the news escalation should be held for review"
    for item in ds.review:
        assert set(item) <= QUEUE_FIELDS, set(item) - QUEUE_FIELDS
    assert "exploratory" not in ds.by_id["cruz"]["keys"]


def test_reconcile_drops_trusted_from_prior_queue(tmp_path, monkeypatch):
    from hatring import pipeline
    data = tmp_path / "data"
    data.mkdir()
    prior = [{"name": "Ted Cruz", "headline": CRUZ_WSJ, "url": "https://x/1",
              "source": "WSJ", "date": "2026-09-02", "keys": ["exploratory"],
              "note": "escalation \u2014 needs a trusted source or human review",
              "kind": "escalation", "rid": "6eae417ada53", "trusted": False}]
    (data / "review_queue.json").write_text(json.dumps(prior), encoding="utf-8")
    (data / "review_resolved.json").write_text("[]", encoding="utf-8")
    (data / "review_decisions.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(pipeline, "DATA", data)
    ds = Dataset([], today=date(2026, 12, 22))
    ds.review.append({"name": "Marco Rubio", "headline": "h", "url": "https://x/2",
                      "source": "AP News", "date": "2026-12-22", "keys": ["declared"],
                      "note": NEWS_ESCALATION_REVIEW_NOTE, "kind": "escalation",
                      "rid": "aaaaaaaaaaaa", "trusted": True})
    pipeline.reconcile_review(ds, date(2026, 12, 22))
    written = json.loads((data / "review_queue.json").read_text(encoding="utf-8"))
    assert len(written) == 2
    for item in written:
        assert "trusted" not in item
        assert set(item) <= QUEUE_FIELDS


def test_committed_review_queue_has_only_schema_fields():
    for i, item in enumerate(json.loads((ROOT / "data" / "review_queue.json").read_text(encoding="utf-8"))):
        assert set(item) <= QUEUE_FIELDS, (i, set(item) - QUEUE_FIELDS)


# ---- 2. news cannot lift a human-reviewed status -------------------------

RUBIO_KEYS = ["endorsedOther", "staffing", "earlyState", "softConsidering", "donors"]
RUBIO_INFO = "Marco Rubio is considering a bid for the 2028 presidential election - Informat.ro"


def test_aggregator_considering_headline_does_not_move_reviewed_rubio(tmp_path):
    c = cls(RUBIO_INFO, source="Informat.ro", url="https://news.google.com/rss/articles/rubio-info",
            published="2026-12-21")
    assert c is not None and c.person_id == "rubio" and "consideringQuote" in c.keys
    rec = _rec("rubio", "Marco Rubio", RUBIO_KEYS, reviewed="Positioning")
    ds = Dataset([rec], today=date(2026, 12, 22))
    ds.update([c], [], tmp_path / "signals.jsonl")
    out = ds.by_id["rubio"]
    assert "consideringQuote" not in out["keys"]
    assert derive_status(out["keys"])[1] == "Positioning"
    held = [r for r in ds.review if r.get("note") == REVIEWED_STATUS_HOLD_NOTE]
    assert held and held[0]["keys"] == ["consideringQuote"]
    for item in ds.review:
        assert set(item) <= QUEUE_FIELDS


def test_other_keys_on_the_same_item_still_apply(tmp_path):
    rec = _rec("rubio", "Marco Rubio", ["endorsedOther", "softConsidering"], reviewed="Positioning")
    c = cls("Marco Rubio is considering a bid for the 2028 presidential election as donors gather in Iowa",
            source="Informat.ro", published="2026-12-21")
    assert {"consideringQuote", "donors", "earlyState"} <= set(c.keys)
    ds = Dataset([rec], today=date(2026, 12, 22))
    ds.update([c], [], tmp_path / "signals.jsonl")
    out = ds.by_id["rubio"]["keys"]
    assert "consideringQuote" not in out and "donors" in out and "earlyState" in out


def test_human_confirmed_review_can_still_raise_rubio(tmp_path):
    ds = Dataset([_rec("rubio", "Marco Rubio", RUBIO_KEYS, reviewed="Positioning")],
                 today=date(2026, 12, 22))
    assert ds.apply_review_item({"name": "Marco Rubio", "keys": ["consideringQuote"],
                                 "headline": "confirmed", "date": "2026-12-22"})
    assert derive_status(ds.by_id["rubio"]["keys"])[1] == "Actively considering"


def test_unreviewed_candidate_still_gets_considering_from_news(tmp_path):
    c = cls("Wes Moore is considering a bid for the 2028 presidential election", source="Informat.ro",
            published="2026-12-21")
    assert c is not None and c.person_id == "moore" and "consideringQuote" in c.keys
    ds = Dataset([_rec("moore", "Wes Moore", ["earlyState"])], today=date(2026, 12, 22))
    ds.update([c], [], tmp_path / "signals.jsonl")
    assert "consideringQuote" in ds.by_id["moore"]["keys"]


def test_considering_within_reviewed_status_still_applies(tmp_path):
    # Reviewed as "Actively considering": adding consideringQuote does not raise it.
    c = cls("Ted Cruz is considering a bid for the 2028 presidential election", source="Informat.ro",
            published="2026-12-21")
    assert c is not None and "consideringQuote" in c.keys
    ds = Dataset([_rec("cruz", "Ted Cruz", ["donors"], reviewed="Actively considering")],
                 today=date(2026, 12, 22))
    ds.update([c], [], tmp_path / "signals.jsonl")
    assert "consideringQuote" in ds.by_id["cruz"]["keys"]


def test_committed_rubio_is_reviewed_positioning():
    rubio = BY_ID["rubio"]
    assert rubio["statusReviewed"]["status"] == "Positioning"
    assert derive_status(rubio["keys"])[1] == "Positioning"
