"""News never adds Declared / Exploratory to a ruled-out candidate.

2026-12-16: a resurfaced copy of AP's Dec 8 story, "Rep. Ocasio-Cortez announces
2028 campaign to replace Sen. Schumer, passing on presidential run", came back
under a new Google News URL. The Dec 11 other-office lookahead did not cover
"campaign to replace ...", and "passing on presidential run" was not read as a
denial, so AP (trusted) put `declared` back on AOC's keys. Her label stayed
"Ruled out" (ruledOut outranks declared), but test_not_declared[aoc] failed and
the daily publish was blocked, the same way as on Dec 9-11.

Dave ruled out AOC, Whitmer and Carlson (Dec 14-15). The merge now holds any
news escalation on a ruled-out record for human review.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from hatring.classify import Classified, classify_item
from hatring.merge import RULED_OUT_HOLD_NOTE, Dataset
from hatring.news import NewsItem
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent
RECS = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))
BY_ID = {r["id"]: r for r in RECS}
WATCH = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["watchlist"]

RULED_OUT = ["aoc", "whitmer", "carlson"]
OFFENDING = ("Rep. Ocasio-Cortez announces 2028 campaign to replace Sen. Schumer, "
             "passing on presidential run - AP News")


def cls(title, source="AP News", url="https://news.google.com/rss/articles/x"):
    return classify_item(NewsItem(title=title, summary="", url=url, source=source,
                                  published="2026-12-08", query="q"), WATCH)


def test_the_offending_ap_headline_does_not_declare():
    c = cls(OFFENDING)
    assert c is None or "declared" not in c.keys


@pytest.mark.parametrize("title", [
    "Ocasio-Cortez announces 2028 campaign to replace Sen. Schumer",
    "AOC launches bid to replace Schumer",
    "Ocasio-Cortez declares Senate candidacy, forgoing a presidential run",
])
def test_other_office_and_passing_phrasings_do_not_declare(title):
    c = cls(title)
    assert c is None or "declared" not in c.keys


@pytest.mark.parametrize("title", [
    "'Simpsons' writer Dan Greaney announces 2028 presidential campaign",
    "Dan Greaney announces run for president",
])
def test_genuine_presidential_launches_still_declare(title):
    c = cls(title, source="Reuters", url="https://www.reuters.com/x")
    assert c is not None and "declared" in c.keys


def _trusted(pid, keys, headline):
    return Classified(person_id=pid, name_guess=BY_ID[pid]["name"], keys=keys,
                      confidence="Very high", headline=headline,
                      url="https://apnews.com/article/resurfaced", source="AP News",
                      date="2026-12-08", trusted=True)


@pytest.mark.parametrize("pid", RULED_OUT)
@pytest.mark.parametrize("keys", [["declared"], ["exploratory"], ["declared", "donors"]])
def test_trusted_news_escalation_on_ruled_out_is_held_for_review(tmp_path, pid, keys):
    recs = json.loads(json.dumps(RECS))
    ds = Dataset(recs, today=date(2026, 12, 16))
    ds.update([_trusted(pid, keys, f"{BY_ID[pid]['name']} announces 2028 campaign")],
              [], tmp_path / "signals.jsonl")
    rec = ds.by_id[pid]
    assert not ({"declared", "exploratory"} & set(rec["keys"])), pid
    assert derive_status(rec["keys"]) == (0, "Ruled out")
    assert rec["bucket"] == "out"
    # Since AUD-005 every news escalation is held, so the note is the general one.
    held = [i for i in ds.review if i.get("kind") == "escalation"]
    assert held and held[0]["name"] == BY_ID[pid]["name"]
    assert held[0]["kind"] == "escalation"


def test_non_escalation_keys_still_apply_to_ruled_out(tmp_path):
    recs = json.loads(json.dumps(RECS))
    ds = Dataset(recs, today=date(2026, 12, 16))
    ds.update([_trusted("carlson", ["declared", "staffing"], "x")], [], tmp_path / "s.jsonl")
    assert "staffing" in ds.by_id["carlson"]["keys"]
    assert "declared" not in ds.by_id["carlson"]["keys"]


def test_trusted_escalation_is_held_for_review_for_every_candidate(tmp_path):
    rec = {"id": "landrieu", "name": "Mitch Landrieu", "party": "Democrat",
           "role": "x", "bucket": "considering", "keys": ["earlyState"],
           "conf": "Medium", "delta": 0, "lastSignal": "2026-09-01",
           "headline": "h", "why": "w", "quote": "", "tags": []}
    ds = Dataset([rec], today=date(2026, 12, 16))
    c = Classified(person_id="landrieu", name_guess="Mitch Landrieu", keys=["declared"],
                   confidence="High", headline="Landrieu announces presidential campaign",
                   url="https://apnews.com/y", source="AP News", date="2026-12-16",
                   trusted=True)
    ds.update([c], [], tmp_path / "s.jsonl")
    # AUD-005: news never sets Declared by itself; the escalation waits for review.
    assert derive_status(rec["keys"])[1] != "Declared"
    assert "declared" not in rec["keys"]
    assert any(i.get("kind") == "escalation" for i in ds.review)
