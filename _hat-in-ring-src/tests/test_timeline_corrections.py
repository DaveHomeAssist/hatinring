"""AUD-016 (Q-007): corrected false Declared events and deduplicated timeline."""
import json
from collections import Counter
from pathlib import Path

from hatring import timeline

SRC = Path(__file__).resolve().parents[1]
DATA = SRC / "data"


def _records():
    raw = json.loads((DATA / "candidates.json").read_text())
    return raw["candidates"] if isinstance(raw, dict) else raw


def _built():
    return timeline.build_timeline(_records(), DATA / "momentum_snapshots.jsonl")


def test_corrected_history_kept_but_marked():
    recs = {r["id"]: r for r in _records()}
    for cid, d in (("landrieu", "2026-04-19"), ("yang", "2025-10-01")):
        hits = [h for h in recs[cid].get("history", []) if h.get("date") == d and h.get("to") == 5]
        assert hits and all(h.get("corrected") is True for h in hits), (cid, hits)


def test_no_false_declared_in_timeline():
    events = _built()
    declared = [(e["id"], e["date"]) for e in events if e["to"] == 5]
    assert all(cid == "greaney" for cid, _ in declared), declared
    assert ("landrieu", "2026-04-19") not in [(e["id"], e["date"]) for e in events]
    assert ("yang", "2025-10-01") not in [(e["id"], e["date"]) for e in events]
    assert not any("mezha.net" in (e.get("reason") or "") for e in events)


def test_no_duplicate_transition_from_reconstruction():
    events = _built()
    counts = Counter((e["id"], e["from"], e["to"]) for e in events if e.get("reconstructed"))
    repeats = [k for k in counts if sum(
        1 for e in events if (e["id"], e["from"], e["to"]) == k) > 1]
    assert repeats == [], repeats


def test_dedupe_drops_reconstructed_repeat_keeps_recorded():
    ev = [
        {"id": "a", "date": "2026-08-10", "from": 2, "to": 3, "reconstructed": False},
        {"id": "a", "date": "2026-08-11", "from": 2, "to": 3, "reconstructed": True},
        {"id": "b", "date": "2026-09-01", "from": 2, "to": 3, "reconstructed": True},
        {"id": "b", "date": "2026-09-20", "from": 3, "to": 2, "reconstructed": True},
    ]
    out = timeline._dedupe(ev)
    assert [(e["id"], e["date"]) for e in out] == [("a", "2026-08-10"), ("b", "2026-09-01"), ("b", "2026-09-20")]


def test_landrieu_headline_is_the_ms_now_evidence():
    recs = {r["id"]: r for r in _records()}
    h = recs["landrieu"].get("headline", "")
    assert "mezha.net" not in h
    assert "MS NOW" in h


def test_committed_timeline_artifact_matches_build():
    committed = json.loads((DATA / "timeline.json").read_text())
    committed = committed["events"] if isinstance(committed, dict) else committed
    assert committed == _built()
