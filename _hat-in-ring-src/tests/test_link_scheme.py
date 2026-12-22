"""News link scheme allowlist (AUD-036, queue Q-004).

Only absolute http/https links survive ingest; a javascript: (or data:, or
relative) feed link is stored as an empty link, and the candidate page renders
an empty link as no link at all (inert).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from hatring import news as newsmod
from hatring import pages

ROOT = Path(__file__).resolve().parent.parent


class _E(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def _items(link):
    return newsmod._to_items([_E(title="Newsom weighs a 2028 run - Politico", summary="", link=link)],
                             limit=5, query="q", source_id="gnews", scoped=True, fallback_source="")


@pytest.mark.parametrize("link", [
    "javascript:alert(1)",
    "JavaScript:alert(document.domain)",
    "  javascript:alert(1)",
    "data:text/html,x",
    "vbscript:msgbox(1)",
    "//evil.example/x",
    "/relative/path",
    "https://",
    "",
])
def test_non_http_links_are_dropped_at_ingest(link):
    items = _items(link)
    assert len(items) == 1
    assert items[0].url == ""


@pytest.mark.parametrize("link", [
    "https://news.google.com/rss/articles/abc?oc=5",
    "http://example.com/story",
    "HTTPS://Example.com/Story",
])
def test_http_and_https_links_are_kept(link):
    assert _items(link)[0].url == link


def test_direct_feed_javascript_link_is_dropped(monkeypatch):
    parsed = type("F", (), {"entries": [_E(title="Alpha weighs a 2028 run", summary="",
                                           link="javascript:alert(1)")], "bozo": 0})()
    monkeypatch.setattr(newsmod.feedparser, "parse", lambda *a, **k: parsed)
    items = newsmod.fetch_feed({"id": "x", "name": "The Hill", "kind": "direct",
                                "url": "https://example.com/rss"}, limit=5)
    assert items and items[0].url == ""


def test_candidate_page_renders_hostile_link_inert(tmp_path):
    recs = json.loads((ROOT / "data" / "candidates.json").read_text(encoding="utf-8"))
    rec = dict(recs[0])
    rec["sourceUrl"] = "javascript:alert(1)"
    rec["evidence"] = [{"date": "2026-12-21", "headline": "Hostile link item",
                        "url": "javascript:alert(1)", "keys": ["donors"], "conf": "Low"}]
    pages.render_candidate_pages([rec], ROOT / "templates", tmp_path, date(2026, 12, 21),
                                 "https://hatinring.com/", "https://hatinring.com/og.png")
    html_files = list(tmp_path.rglob("*.html"))
    assert html_files
    for f in html_files:
        text = f.read_text(encoding="utf-8")
        assert "javascript:" not in text.lower()
        assert "Hostile link item" in text
