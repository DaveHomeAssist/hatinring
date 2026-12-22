"""AUD-005 classifier guards (queue Q-005).

* News-sourced Declared / Exploratory never reach the board on their own; they
  wait in the review queue (kind=escalation), trusted outlet or not.
* Considering keys about another office, and question headlines, set neither
  Declared nor considering.
* Attribution follows the headline subject, not the first watchlist match.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from hatring.classify import classify_item
from hatring.merge import Dataset, NEWS_ESCALATION_REVIEW_NOTE
from hatring.news import NewsItem
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent
WL = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["watchlist"]
RECS = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))


def cls(title, source="Politico", url="https://www.politico.com/x", summary=""):
    return classify_item(NewsItem(title=title, summary=summary, url=url, source=source,
                                  published="2026-12-21", query="q"), WL)


def keys(c):
    return set(c.keys) if c else set()


def test_aoc_senate_run_cannot_declare():
    assert "declared" not in keys(cls("AOC announces run for the Senate"))


@pytest.mark.parametrize("title", [
    "Will Gavin Newsom run for president?",
    "Is Kamala Harris running in 2028?",
    "Could Josh Shapiro launch a 2028 presidential bid?",
    "U.S. Rep. Jamie Raskin said he is not ruling out a run for president in 2028. Would you vote for him?",
])
def test_question_headline_sets_no_declared_or_considering(title):
    assert not ({"declared", "exploratory", "consideringQuote", "softConsidering"} & keys(cls(title)))


def test_question_hook_followed_by_statement_still_classifies():
    c = cls("Who Is Dan Greaney? The Simpsons 'Prophet' Announces Presidential Run - Yahoo",
            source="Yahoo")
    assert "declared" in keys(c)


@pytest.mark.parametrize("title", [
    "Gallego considering a run for governor of Arizona",
    "Slotkin mulling a run for Senate leadership",
    "Mark Kelly exploring a bid for Senate leader",
    "AOC refuses to rule out run against Senate leader Chuck Schumer - The Guardian",
])
def test_considering_another_office_is_not_presidential(title):
    assert not ({"consideringQuote", "softConsidering"} & keys(cls(title)))


@pytest.mark.parametrize("title", [
    "Gallego considering a run for president",
    "Slotkin mulling a 2028 presidential bid",
    "Rahm Emanuel says he's mulling a 2028 run for president - nhpr.org",
])
def test_presidential_considering_still_counts(title):
    assert {"consideringQuote", "softConsidering"} & keys(cls(title))


def test_subject_is_the_speaker_not_the_first_watchlist_match():
    c = cls("Ro Khanna says AOC's 2028 bid won't rule out his own chances")
    assert c is not None and c.person_id == "khanna"


def test_subject_is_earliest_named_person():
    c = cls("Buttigieg, Newsom and Vance top way-too-early 2028 New Hampshire poll - Politico")
    assert c is not None and c.person_id == "buttigieg"
    c = cls("Marco Rubio May Skip 2028 Presidential Bid if JD Vance Enters Race as Donor Pressure, Political Risk - x")
    assert c is not None and c.person_id == "rubio"


def _rec(pid, name, keys_):
    return {"id": pid, "name": name, "party": "Democrat", "role": "x",
            "bucket": "considering", "keys": list(keys_), "conf": "Medium",
            "delta": 0, "lastSignal": "2026-09-01", "headline": "h", "why": "w",
            "quote": "", "tags": []}


@pytest.mark.parametrize("key", ["declared", "exploratory"])
def test_trusted_news_escalation_goes_to_review(tmp_path, key):
    ds = Dataset([_rec("newsom", "Gavin Newsom", ["earlyState"])], today=date(2026, 12, 21))
    c = cls("Gavin Newsom announces 2028 presidential campaign" if key == "declared"
            else "Gavin Newsom forms exploratory committee for president",
            source="Associated Press", url="https://apnews.com/x")
    assert c.trusted and key in c.keys
    ds.update([c], [], tmp_path / "signals.jsonl")
    rec = ds.by_id["newsom"]
    assert key not in rec["keys"]
    assert derive_status(rec["keys"])[1] not in ("Declared", "Exploratory")
    held = [r for r in ds.review if r.get("kind") == "escalation"]
    assert held and key in held[0]["keys"]
    # Trust is recorded in the note; the queue schema has no "trusted" field.
    assert held[0]["note"] == NEWS_ESCALATION_REVIEW_NOTE
    assert "trusted" not in held[0]


def test_human_confirmed_review_still_declares(tmp_path):
    ds = Dataset([_rec("newsom", "Gavin Newsom", ["earlyState"])], today=date(2026, 12, 21))
    assert ds.apply_review_item({"name": "Gavin Newsom", "keys": ["declared"],
                                 "headline": "confirmed", "date": "2026-12-21"})
    assert derive_status(ds.by_id["newsom"]["keys"])[1] == "Declared"


def test_board_unchanged_only_greaney_declared():
    assert [r["id"] for r in RECS if derive_status(r["keys"])[1] == "Declared"] == ["greaney"]
