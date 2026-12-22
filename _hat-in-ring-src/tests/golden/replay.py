"""Golden replay harness (AUD-007): re-classify stored headlines and list changes.

Offline and deterministic. Inputs are the frozen data files under tests/golden/snapshot/ (copied from data/ on 2026-12-21):

* data/candidates.json  - per-candidate evidence entries (headline, url, date, keys)
* data/review_queue.json - queued items (headline, url, date, source, keys)
* data/signals.jsonl    - the append-only signal audit log (url, person, keys, d)

Each stored headline is re-classified with the current classify.classify_item
and compared with the keys recorded when it was stored. The report lists every
item whose classification changed, so a classifier change (AUD-005, AUD-006)
can be reviewed as a diff instead of a handful of pinned examples.

Usage (from _hat-in-ring-src):

    python -m tests.golden.replay                 # full stored history
    python -m tests.golden.replay --days 7        # items dated in the last 7 days
    python -m tests.golden.replay --days 7 --as-of 2026-12-21
    python -m tests.golden.replay --check         # compare with the committed baseline
    python -m tests.golden.replay --write-baseline

--days anchors on --as-of or, by default, on the newest stored date, so the
output does not drift with the wall clock.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from hatring.classify import classify_item  # noqa: E402
from hatring.news import NewsItem  # noqa: E402

# Frozen copy of data/ as of 2026-12-21, so the baseline does not drift with the daily ingest.
DATA = Path(__file__).resolve().parent / "snapshot"
BASELINE = Path(__file__).resolve().parent / "replay_baseline.json"


def _load_watchlist() -> list[dict]:
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["watchlist"]


def _split_source(headline: str) -> str:
    """Google News headlines end with ' - Source'; evidence rows carry no source field."""
    if " - " in headline:
        tail = headline.rsplit(" - ", 1)[1].strip()
        if 0 < len(tail) <= 45:
            return tail
    return ""


def stored_items(data: Path = DATA) -> list[dict]:
    """Every stored headline with its recorded person/keys, de-duplicated by (url, headline)."""
    items: dict[tuple[str, str], dict] = {}
    for rec in json.loads((data / "candidates.json").read_text(encoding="utf-8")):
        for e in rec.get("evidence") or []:
            h = (e.get("headline") or "").strip()
            if not h:
                continue
            items.setdefault((e.get("url") or "", h), {
                "headline": h, "url": e.get("url") or "", "source": _split_source(h),
                "date": e.get("date") or "", "stored_person": rec["id"],
                "stored_keys": sorted(e.get("keys") or []), "origin": "evidence",
            })
    for q in json.loads((data / "review_queue.json").read_text(encoding="utf-8")):
        h = (q.get("headline") or "").strip()
        if not h:
            continue
        items.setdefault((q.get("url") or "", h), {
            "headline": h, "url": q.get("url") or "", "source": q.get("source") or _split_source(h),
            "date": q.get("date") or "", "stored_person": None,
            "stored_keys": sorted(q.get("keys") or []), "origin": "review:" + (q.get("kind") or ""),
        })
    by_url: dict[str, dict] = {}
    n_signals = 0
    for line in (data / "signals.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        s = json.loads(line)
        n_signals += 1
        if s.get("url"):
            by_url.setdefault(s["url"], s)
    out = []
    for it in items.values():
        s = by_url.get(it["url"])
        it["signal_day"] = (s or {}).get("d") or ""
        it["in_signal_log"] = s is not None
        if s is not None and it["stored_person"] is None and s.get("person"):
            it["stored_person"] = s["person"]
        out.append(it)
    out.sort(key=lambda i: (i["date"], i["headline"], i["url"]))
    stored_items.signal_rows = n_signals  # type: ignore[attr-defined]
    return out


def _classify(it: dict, watchlist: list[dict]) -> dict:
    c = classify_item(NewsItem(title=it["headline"], summary="", url=it["url"],
                               source=it["source"], published=it["date"] or "2026-01-01",
                               query="replay"), watchlist)
    if c is None:
        return {"person": None, "keys": [], "dropped": True}
    return {"person": c.person_id, "keys": sorted(c.keys), "dropped": False}


def replay(days: int | None = None, as_of: str | None = None, data: Path = DATA) -> dict:
    watchlist = _load_watchlist()
    items = stored_items(data)
    window = None
    if days:
        anchor = as_of or max((i["date"] for i in items if i["date"]), default=date.today().isoformat())
        start = (date.fromisoformat(anchor) - timedelta(days=days - 1)).isoformat()
        window = {"from": start, "to": anchor}
        items = [i for i in items if i["date"] and start <= i["date"] <= anchor]
    changes = []
    for it in items:
        now = _classify(it, watchlist)
        key_changed = now["keys"] != it["stored_keys"]
        person_changed = (it["stored_person"] is not None and not it["origin"].startswith("review")
                          and now["person"] != it["stored_person"])
        if key_changed or person_changed:
            changes.append({
                "date": it["date"], "headline": it["headline"], "origin": it["origin"],
                "stored_person": it["stored_person"], "stored_keys": it["stored_keys"],
                "now_person": now["person"], "now_keys": now["keys"], "now_dropped": now["dropped"],
            })
    return {
        "window": window,
        "items": len(items),
        "signal_log_rows": getattr(stored_items, "signal_rows", None),
        "items_in_signal_log": sum(1 for i in items if i["in_signal_log"]),
        "changed": len(changes),
        "changes": changes,
    }


def format_report(rep: dict) -> str:
    w = rep["window"]
    head = (f"replay {w['from']}..{w['to']}" if w else "replay full stored history")
    lines = [f"{head}: {rep['items']} stored headlines "
             f"({rep['items_in_signal_log']} matched in signals.jsonl, "
             f"{rep['signal_log_rows']} signal rows), {rep['changed']} changed"]
    for c in rep["changes"]:
        lines.append(f"  {c['date']} [{c['origin']}] {c['headline'][:110]}")
        lines.append(f"      stored: {c['stored_person']} {c['stored_keys']}")
        lines.append(f"      now:    {c['now_person']} {c['now_keys']}"
                     + (" (dropped)" if c["now_dropped"] else ""))
    return "\n".join(lines)


def baseline_view() -> dict:
    """The committed baseline keeps the change lists, which is what a diff compares."""
    return {"full": replay(), "last_7_days": replay(days=7)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--check", action="store_true", help="exit 1 if the replay differs from the baseline")
    ap.add_argument("--write-baseline", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.check or a.write_baseline:
        view = baseline_view()
        if a.write_baseline:
            BASELINE.write_text(json.dumps(view, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            print(f"wrote {BASELINE}")
            return 0
        old = json.loads(BASELINE.read_text(encoding="utf-8"))
        if old == view:
            print("replay matches baseline: " + format_report(view["full"]).splitlines()[0])
            return 0
        for k in ("full", "last_7_days"):
            if old.get(k) != view.get(k):
                print(f"--- baseline {k}\n{format_report(old[k])}\n+++ current {k}\n{format_report(view[k])}")
        return 1
    rep = replay(days=a.days, as_of=a.as_of)
    print(json.dumps(rep, indent=1, ensure_ascii=False) if a.json else format_report(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
