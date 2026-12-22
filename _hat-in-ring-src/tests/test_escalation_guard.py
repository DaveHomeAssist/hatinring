"""Escalation guard: keyword matches alone never put anyone at Declared.

Every headline below is a real item that the pre-2026-10-19 classifier turned
into a Declared (tier 5) or Exploratory status on the live board. See
docs/handoffs/2026-10-19-escalation-guard.md for the rule.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from hatring.classify import classify_item, is_trusted, Classified
from hatring.merge import Dataset
from hatring.news import NewsItem
from hatring.scoring import derive_status

ROOT = Path(__file__).resolve().parent.parent

WATCH = [
    {"id": "newsom", "name": "Gavin Newsom", "aliases": ["Gavin Newsom", "Newsom"]},
    {"id": "harris", "name": "Kamala Harris", "aliases": ["Kamala Harris", "Harris"]},
    {"id": "kelly", "name": "Mark Kelly", "aliases": ["Mark Kelly"]},
    {"id": "cruz", "name": "Ted Cruz", "aliases": ["Ted Cruz"]},
    {"id": "hunter", "name": "Hunter Biden", "aliases": ["Hunter Biden"]},
    {"id": "landrieu", "name": "Mitch Landrieu", "aliases": ["Mitch Landrieu"]},
    {"id": "smith", "name": "Stephen A. Smith", "aliases": ["Stephen A. Smith"]},
    {"id": "whitmer", "name": "Gretchen Whitmer", "aliases": ["Gretchen Whitmer", "Whitmer"]},
    {"id": "greaney", "name": "Dan Greaney", "aliases": ["Dan Greaney"]},
    {"id": "royce-white", "name": "Royce White", "aliases": ["Royce White"],
     "official_domains": ["roycewhiteforamerica.com"]},
]


def mk(title, source="Some Outlet", summary="", url="https://news.google.com/rss/articles/x"):
    return NewsItem(title=title, summary=summary, url=url, source=source,
                    published="2026-10-19", query="q")


def cls(title, **kw):
    return classify_item(mk(title, **kw), WATCH)


ESCALATING = {"declared", "exploratory", "consideringQuote"}


# --------------------------------------------------------------------------- #
# Conditional / hedged / negated phrasing never escalates (real headlines)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("title,source", [
    # Newsom: conditional opinion column (CalMatters)
    ("Opinion | Which version of Gavin Newsom will voters see if he launches "
     "a presidential campaign?", "calmatters.org"),
    # Newsom: denial wrapped around a conditional "enters the race"
    ("Gavin Newsom says he will not run for president if Kamala Harris enters "
     "the race", "The New Voice of Ukraine"),
    # Kelly: hedge "may have launched"
    ("Trump’s call for Mark Kelly’s execution may have launched his campaign "
     "for president", "Arizona Mirror"),
    # Cruz: someone else suggesting he announce
    ("Fox’s Larry Kudlow Suggests Ted Cruz Announce Presidential Bid in "
     "November: ‘You Might Wanna Think About It’", "Yahoo"),
    # Hunter Biden: explicit denials
    ("Hunter Biden reveals he's 'definitely not running' for office despite "
     "media tour", "Fox News"),
    ("‘Real Time’: Hunter Biden Shoots Down Presidential Bid, Jokes “Check If I "
     "Relapsed” If He Ever Announces Run", "Deadline"),
])
def test_real_conditional_or_negated_headlines_do_not_escalate(title, source):
    for src in (source, "Reuters"):              # not even from a trusted outlet
        c = cls(title, source=src)
        keys = set(c.keys) if c else set()
        assert not (keys & ESCALATING), (title, src, keys)


@pytest.mark.parametrize("phrase", [
    "Gavin Newsom could launch a presidential campaign next year",
    "Gavin Newsom might announce a 2028 presidential bid",
    "Gavin Newsom may launch his presidential campaign in January",
    "Will Gavin Newsom launch a presidential campaign?",
    "Gavin Newsom is considering when to launch a presidential campaign",
    "Gavin Newsom says he is not running and won't run in 2028",
    "Gavin Newsom rules out a 2028 bid, won't launch a campaign",
    "Gavin Newsom definitely not launching a presidential campaign",
])
def test_conditional_and_negation_vocabulary(phrase):
    c = cls(phrase, source="Reuters")
    keys = set(c.keys) if c else set()
    assert "declared" not in keys and "exploratory" not in keys, keys


def test_may_consider_is_demoted_to_soft():
    # mezha.net: "Hunter Biden Says He May Consider a 2028 Presidential Run"
    c = cls("Hunter Biden Says He May Consider a 2028 Presidential Run", source="mezha.net")
    assert c.keys == ["softConsidering"]


def test_open_to_run_stays_soft_not_ruled_out():
    # Stephen A. Smith "open to 2028 run" must not read as a denial.
    c = cls("Stephen A. Smith Says He's Open to 2028 Run After Pastor's Advice: "
            "'You Don't Know What God Has Planned'", source="Beliefnet")
    assert "softConsidering" in c.keys and "ruledOut" not in c.keys


def test_genuine_launch_still_declares():
    for title in ("'Simpsons' writer Dan Greaney launches presidential bid",
                  "Royce White announces 2028 presidential campaign"):
        assert "declared" in cls(title, source="Reuters").keys


# --------------------------------------------------------------------------- #
# Trust allowlist
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("source,url,ok", [
    ("Associated Press", "", True), ("Reuters", "", True),
    ("The New York Times", "", True), ("The Washington Post", "", True),
    ("Politico", "", True), ("FEC", "", True),
    ("", "https://www.politico.com/news/2026/x", True),
    ("", "https://apnews.com/article/x", True),
    ("", "https://www.fec.gov/data/candidate/P80010549/", True),
    ("mezha.net", "https://mezha.net/x", False),
    ("The Hill", "https://thehill.com/x", False),
    ("Fox News", "", False), ("calmatters.org", "", False),
    ("", "https://politico.com.evil.example/x", False),
])
def test_trusted_source_allowlist(source, url, ok):
    assert is_trusted(source, url) is ok


def test_official_candidate_domain_is_trusted():
    c = cls("Royce White announces 2028 presidential campaign", source="Royce White for America",
            url="https://roycewhiteforamerica.com/launch")
    assert c.trusted and "declared" in c.keys
    assert not cls("Royce White announces 2028 presidential campaign",
                   source="Mediaite", url="https://www.mediaite.com/x").trusted


# --------------------------------------------------------------------------- #
# Merge gate: untrusted escalation -> review queue, never the board
# --------------------------------------------------------------------------- #
def _rec(pid="landrieu", keys=("earlyState", "donors")):
    return {"id": pid, "name": "Mitch Landrieu", "party": "Democrat", "role": "x",
            "bucket": "considering", "keys": list(keys), "conf": "Medium",
            "delta": 0, "lastSignal": "2026-09-01", "headline": "h", "why": "w",
            "quote": "", "tags": []}


def test_untrusted_declared_goes_to_review_not_board(tmp_path):
    # mezha.net: "Mitch Landrieu launches surprise 2028 presidential bid"
    item = mk("Mitch Landrieu launches surprise 2028 presidential bid in New Orleans",
              source="mezha.net", summary="Mitch Landrieu launches his presidential campaign.")
    c = classify_item(item, WATCH)
    assert "declared" in c.keys and c.trusted is False
    ds = Dataset([_rec()], today=date(2026, 10, 19))
    ds.update([c], [], tmp_path / "signals.jsonl")
    rec = ds.by_id["landrieu"]
    assert "declared" not in rec["keys"]
    assert derive_status(rec["keys"])[1] != "Declared"
    assert not rec.get("history")
    held = [r for r in ds.review if r.get("kind") == "escalation"]
    assert held and held[0]["keys"] == ["declared"] and held[0]["name"] == "Mitch Landrieu"
    assert all("declared" not in e["keys"] for e in rec.get("evidence", []))


def test_untrusted_exploratory_is_held_but_other_keys_apply(tmp_path):
    c = Classified(person_id="landrieu", name_guess="Mitch Landrieu",
                   keys=["exploratory", "staffing"], confidence="Low",
                   headline="Landrieu testing the waters, hires staff",
                   url="http://x/1", source="WSJ", date="2026-10-19")
    ds = Dataset([_rec()], today=date(2026, 10, 19))
    ds.update([c], [], tmp_path / "signals.jsonl")
    assert "exploratory" not in ds.by_id["landrieu"]["keys"]
    assert "staffing" in ds.by_id["landrieu"]["keys"]
    assert any(r.get("kind") == "escalation" for r in ds.review)


def test_trusted_declared_is_held_for_review(tmp_path):
    c = classify_item(mk("Mitch Landrieu announces 2028 presidential campaign",
                         source="Associated Press"), WATCH)
    ds = Dataset([_rec()], today=date(2026, 10, 19))
    ds.update([c], [], tmp_path / "signals.jsonl")
    # AUD-005: even a trusted news Declared is held for review, not applied.
    assert derive_status(ds.by_id["landrieu"]["keys"])[1] != "Declared"
    assert any(r.get("kind") == "escalation" for r in ds.review)


def test_human_confirmed_escalation_applies(tmp_path):
    ds = Dataset([_rec()], today=date(2026, 10, 19))
    assert ds.apply_review_item({"name": "Mitch Landrieu", "keys": ["declared"],
                                 "headline": "confirmed", "date": "2026-10-19"})
    assert derive_status(ds.by_id["landrieu"]["keys"])[1] == "Declared"


# --------------------------------------------------------------------------- #
# Committed dataset invariant: Declared needs provenance
# --------------------------------------------------------------------------- #
def test_every_declared_record_has_provenance():
    """A Declared record must carry an FEC id, a human review stamp, or a
    trusted-source evidence entry. Keyword-only Declared fails the daily run."""
    recs = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))
    for r in recs:
        if derive_status(r.get("keys", []))[1] != "Declared":
            continue
        ok = (bool(r.get("fec_ids"))
              or (r.get("statusReviewed") or {}).get("status") == "Declared"
              or any(e.get("trusted") and "declared" in e.get("keys", [])
                     for e in r.get("evidence", [])))
        assert ok, f"{r['id']} is Declared with no FEC id, review or trusted source"
