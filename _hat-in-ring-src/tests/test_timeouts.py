"""Workflow and socket timeouts (AUD-030, queue Q-003).

A stalled connection must end inside a bound instead of holding the daily run
(default job timeout is 6 hours, and the ingest concurrency group does not
cancel, so one hung call would block every later day).
"""
from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import yaml

from hatring import news as newsmod

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT.parent / ".github" / "workflows"


class _BlackHole:
    """Accepts TCP connections and never answers."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.conns: list[socket.socket] = []
        self.stop = False
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        self.sock.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.sock.accept()
                self.conns.append(c)
            except OSError:
                pass

    def close(self):
        self.stop = True
        for c in self.conns:
            c.close()
        self.sock.close()


def test_fetch_query_against_black_hole_ends_inside_timeout(monkeypatch):
    hole = _BlackHole()
    monkeypatch.setattr(newsmod, "RSS", f"http://127.0.0.1:{hole.port}/rss?q={{q}}")
    prev = socket.getdefaulttimeout()
    try:
        t0 = time.monotonic()
        items = newsmod.fetch_query("Newsom 2028 president", timeout=1.0)
        elapsed = time.monotonic() - t0
    finally:
        hole.close()
    assert items == []
    assert elapsed < 5.0, f"fetch_query took {elapsed:.1f}s against a black hole"
    assert socket.getdefaulttimeout() == prev, "default socket timeout not restored"


def test_fetch_query_sets_socket_timeout_during_parse(monkeypatch):
    seen = {}

    def fake_parse(url, agent=None):
        seen["timeout"] = socket.getdefaulttimeout()
        return type("F", (), {"entries": [], "bozo": 0})()

    monkeypatch.setattr(newsmod.feedparser, "parse", fake_parse)
    newsmod.fetch_query("q", timeout=7.0)
    assert seen["timeout"] == 7.0


def _jobs(name):
    return yaml.safe_load((WF / name).read_text(encoding="utf-8"))["jobs"]


def test_workflow_jobs_have_timeouts():
    assert _jobs("hat-in-ring.yml")["update"]["timeout-minutes"] == 20
    deploy = _jobs("deploy-pages.yml")
    assert deploy["build"]["timeout-minutes"] == 10
    assert deploy["deploy"]["timeout-minutes"] == 10
