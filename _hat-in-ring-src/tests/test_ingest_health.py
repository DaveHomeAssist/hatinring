"""Honest freshness on a news outage (AUD-009, queue Q-002).

Before this, every feed could come back empty and the run still exited 0 and
stamped freshness.json with today's date, so the staleness banner could never
fire. Now each source reports ok/failed, the stats land in freshness.json and
data/ingest_health.jsonl, and the run exits 3 when it fetched 0 items or fewer
than half the sources answered.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from hatring import fec as fecmod
from hatring import news as newsmod
from hatring import pipeline as P

ROOT = Path(__file__).resolve().parent.parent
TODAY = "2026-12-22"


class _Feed:
    def __init__(self, entries=(), status=200, bozo=0):
        self.entries = list(entries)
        self.status = status
        self.bozo = bozo


def _entry(i):
    return {"title": f"Newsom weighs a 2028 run {i} - Politico", "summary": "",
            "link": f"https://example.com/{i}", "published_parsed": (2026, 12, 21, 0, 0, 0, 0, 0, 0)}


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    data = tmp_path / "data"
    shutil.copytree(ROOT / "data", data)
    monkeypatch.setattr(P, "DATA", data)
    monkeypatch.setattr(newsmod.time, "sleep", lambda *_: None)

    class _NoFec:
        def signals(self, *a, **k):
            return []
    monkeypatch.setattr(fecmod, "FecClient", _NoFec)
    return data


def _run(data):
    return P.main(["--news", "--today", TODAY])


def test_every_feed_empty_or_failing_exits_nonzero(sandbox, monkeypatch):
    def boom(*a, **k):
        raise OSError("network down")
    monkeypatch.setattr(newsmod.feedparser, "parse", boom)
    before = (sandbox / "freshness.json").read_text()
    assert _run(sandbox) == 3
    health = json.loads((sandbox / "freshness.json").read_text())["ingest"]
    assert health["healthy"] is False
    assert health["items"] == 0
    assert health["feeds_ok"] == 0
    rows = [json.loads(l) for l in (sandbox / "ingest_health.jsonl").read_text().splitlines()]
    assert rows[-1]["date"] == TODAY and rows[-1]["healthy"] is False
    assert before  # previous stamp existed


def test_feeds_answer_but_return_nothing_exits_nonzero(sandbox, monkeypatch):
    monkeypatch.setattr(newsmod.feedparser, "parse", lambda *a, **k: _Feed())
    assert _run(sandbox) == 3
    health = json.loads((sandbox / "freshness.json").read_text())["ingest"]
    assert health["items"] == 0
    assert "news ingest returned 0 items" in health["problems"]


def test_healthy_run_records_stats_and_exits_zero(sandbox, monkeypatch):
    monkeypatch.setattr(newsmod.feedparser, "parse",
                        lambda *a, **k: _Feed([_entry(1), _entry(2)]))
    assert _run(sandbox) == 0
    fresh = json.loads((sandbox / "freshness.json").read_text())
    assert fresh["as_of"] == TODAY and fresh["mode"] == "pipeline"   # old fields kept
    ing = fresh["ingest"]
    assert ing["healthy"] is True and ing["items"] >= 2
    assert ing["feeds_ok"] == ing["feeds_total"] >= 14
    assert (sandbox / "ingest_health.jsonl").exists()


def test_one_dead_feed_shows_not_ok_but_run_stays_healthy(sandbox, monkeypatch):
    def parse(url, agent=None):
        if "thehill.com" in url:
            raise OSError("dead outlet")
        return _Feed([_entry(abs(hash(url)) % 10000)])
    monkeypatch.setattr(newsmod.feedparser, "parse", parse)
    assert _run(sandbox) == 0
    ing = json.loads((sandbox / "freshness.json").read_text())["ingest"]
    by_id = {s["id"]: s for s in ing["sources"]}
    assert by_id["thehill"]["ok"] is False
    assert by_id["politico"]["ok"] is True


def test_http_error_marks_feed_not_ok(monkeypatch):
    monkeypatch.setattr(newsmod.feedparser, "parse", lambda *a, **k: _Feed(status=503))
    st: dict = {}
    newsmod.fetch_feed({"id": "x", "name": "X", "kind": "direct", "url": "https://x/rss"}, status=st)
    assert st["ok"] is False and "503" in st["error"]


def test_majority_of_feeds_dead_exits_nonzero(sandbox, monkeypatch):
    def parse(url, agent=None):
        if "news.google.com" in url:
            return _Feed([_entry(abs(hash(url)) % 10000)])
        raise OSError("dead outlet")
    monkeypatch.setattr(newsmod.feedparser, "parse", parse)
    rc = _run(sandbox)
    ing = json.loads((sandbox / "freshness.json").read_text())["ingest"]
    # 13 registry feeds dead + gnews ok = 1/14
    assert ing["feeds_ok"] < ing["feeds_total"] / 2
    assert rc == 3


def test_build_keeps_ingest_block(sandbox, monkeypatch, tmp_path):
    monkeypatch.setattr(newsmod.feedparser, "parse", lambda *a, **k: _Feed([_entry(3)]))
    assert _run(sandbox) == 0
    assert P.main(["--build", "--out", str(tmp_path / "d.html"), "--today", TODAY]) == 0
    assert "ingest" in json.loads((sandbox / "freshness.json").read_text())


def test_rerun_same_day_replaces_health_row(sandbox, monkeypatch):
    monkeypatch.setattr(newsmod.feedparser, "parse", lambda *a, **k: _Feed([_entry(4)]))
    assert _run(sandbox) == 0
    assert _run(sandbox) == 0
    rows = [json.loads(l) for l in (sandbox / "ingest_health.jsonl").read_text().splitlines()]
    assert sum(1 for r in rows if r["date"] == TODAY) == 1


def test_trusted_source_zero_three_days_alerts(sandbox):
    cfg = {"feeds": [{"id": "apnews", "name": "AP News"}, {"id": "thehill", "name": "The Hill"}]}
    from datetime import date
    for d in ("2026-12-19", "2026-12-20"):
        P.record_ingest_health(date.fromisoformat(d), {"sources": [
            {"id": "apnews", "ok": True, "items": 0}, {"id": "thehill", "ok": True, "items": 3}],
            "items": 3}, cfg)
    summary, problems = P.record_ingest_health(date(2026, 12, 21), {"sources": [
        {"id": "apnews", "ok": True, "items": 0}, {"id": "thehill", "ok": True, "items": 3}],
        "items": 3}, cfg)
    assert not problems
    assert summary["alerts"] == ["trusted source apnews returned 0 items 3 days running"]
