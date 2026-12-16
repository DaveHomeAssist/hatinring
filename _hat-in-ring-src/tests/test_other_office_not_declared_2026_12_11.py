"""A run for ANOTHER office is not a presidential declaration (2026-12-11).

On 2026-12-08 Politico's "AOC announces run for the Senate" (she is running for
Schumer's NY Senate seat in 2028 and passing on a presidential run: AP, NBC, CBS,
WaPo, BBC) matched the bare "announces run" branch of the `declared` rule, was
trusted (politico.com), and put AOC on the live board as Declared. That flipped the
pinned tests in test_status_labels.py (then named test_status_labels_2026_11_30.py) and blocked the daily ingest.
"""
from __future__ import annotations

import pytest

from hatring.classify import classify_item
from hatring.news import NewsItem

WATCH = [
    {"id": "aoc", "name": "Alexandria Ocasio-Cortez",
     "aliases": ["Ocasio-Cortez", "AOC"]},
    {"id": "greaney", "name": "Dan Greaney", "aliases": ["Dan Greaney"]},
    {"id": "royce-white", "name": "Royce White", "aliases": ["Royce White"]},
]

POLITICO = "https://www.politico.com/news/2026/12/08/aoc-2028-senate-new-york-01197823"


def cls(title, source="Politico", url=POLITICO):
    return classify_item(NewsItem(title=title, summary="", url=url, source=source,
                                  published="2026-12-08", query="q"), WATCH)


def keys(c):
    return c.keys if c else []


def test_the_offending_politico_headline_does_not_declare():
    assert "declared" not in keys(cls("AOC announces run for the Senate"))


@pytest.mark.parametrize("title", [
    "AOC announces run for the Senate",
    "Ocasio-Cortez announces run for U.S. Senate in 2028",
    "Ocasio-Cortez launches bid for Senate to replace Schumer",
    "Ocasio-Cortez announces campaign for governor",
    "AOC declares run for re-election",
    "Ocasio-Cortez launches run for mayor",
])
def test_other_office_runs_never_declare(title):
    assert "declared" not in keys(cls(title))


@pytest.mark.parametrize("title", [
    "Royce White announces 2028 presidential campaign",
    "'Simpsons' writer Dan Greaney launches presidential bid",
    "Dan Greaney announces run for president",
    "Dan Greaney announces bid",
    "Dan Greaney files statement of candidacy",
])
def test_genuine_presidential_launches_still_declare(title):
    assert "declared" in keys(cls(title, source="Reuters", url="https://www.reuters.com/x"))
