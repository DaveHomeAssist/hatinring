"""Merge classified signals + FEC signals into the candidate dataset.

Responsibilities:
  * dedupe incoming signals against an append-only audit log (signals.jsonl)
    keyed by (person, signal_key, url) so re-running is idempotent;
  * apply new signal keys to the matching record and advance lastSignal while
    preserving human-authored headline, quote, and narrative fields;
  * record a status-history entry whenever the tier changes;
  * recompute the 7-day delta from momentum snapshots;
  * auto-create records for new FEC filers not yet tracked;
  * route unmatched news (discovery) to a review queue instead of polluting
    the live dataset.

Human-curated fields (why, role, bucket overrides, headline, quote) are never
overwritten by automation. New source material remains available in the dated
evidence trail while automation adds keys and refreshes the signal date.
"""
from __future__ import annotations
import hashlib
import json
import logging
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path

from .scoring import momentum as _momentum, derive_status as _status

log = logging.getLogger("hatring.merge")

_KEY_STRENGTH = {"declared": 5, "exploratory": 4, "consideringQuote": 3,
                 "ruledOut": 3, "softConsidering": 2, "barred": 6}

_DOWNGRADE_KEYS = {"ruledOut", "barred"}
# Status escalations toward a run. News may only apply these when the item came
# from a trusted source (classify.is_trusted); everything else waits for a
# human `confirm` in data/review_decisions.json. FEC filings are authoritative
# and use apply_fec, which this gate does not touch.
_ESCALATION_KEYS = {"declared", "exploratory"}
ESCALATION_NOTE = "escalation — needs a trusted source or human review"
NEWS_ESCALATION_REVIEW_NOTE = "news escalation from a trusted outlet — confirm before applying (AUD-005)"
RULED_OUT_HOLD_NOTE = "escalation on a ruled-out candidate — confirm before applying"
REVIEWED_STATUS_HOLD_NOTE = ("escalation above a human-reviewed status — "
                            "confirm before applying")
# Tier of each reviewable status label (scoring.derive_status).
_REVIEWED_TIER = {"Ruled out": 0, "Ineligible (22nd Amdt)": 0, "Inactive": 0,
                  "Floated / not ruling out": 1, "Positioning": 2,
                  "Actively considering": 3, "Exploratory": 4, "Declared": 5}


def review_rid(name: str, url: str, keys) -> str:
    """Stable id for a review-queue item so it dedups across pipeline runs."""
    basis = f"{name}|{url}|{','.join(sorted(keys or []))}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:12]


def _review_kind(item: dict) -> str:
    if item.get("fec_id"):
        return "fec"
    if (item.get("note") or "").startswith("escalation"):
        return "escalation"
    if item.get("note") or (_DOWNGRADE_KEYS & set(item.get("keys") or [])):
        return "denial"
    return "discovery"


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s or "unnamed"


def _sig_id(person_id: str, key: str, url: str) -> str:
    return f"{person_id}|{key}|{url}"


# How far apart two identical headlines may sit and still count as the same
# story. Syndication lands within hours; a genuinely new story that happens to
# reuse a headline (an anniversary, a recurring event) is far enough away to be
# treated as new.
CROSS_SOURCE_WINDOW_DAYS = 3          # 72h


_TITLE_TRAIL = re.compile(r"\s+[-|–—]\s+[^-|–—]{2,40}$")
# Apostrophes are DELETED rather than turned into a space, so "won't" folds to
# "wont" and matches a straight-quoted copy of the same headline. Everything
# else becomes a separator.
_TITLE_APOS = re.compile(r"['\u2018\u2019\u02bc\u0060\u00b4]")
_TITLE_NOISE = re.compile(r"[^a-z0-9 ]+")


def normalize_title(title: str) -> str:
    """Fold a headline to a comparable form for cross-source dedupe.

    Strips the trailing " - Outlet" attribution, unicode-normalizes (so a smart
    apostrophe and a straight one agree), lowercases, drops punctuation, and
    collapses whitespace. Deliberately conservative: it does NOT stem or reorder
    words, so two genuinely different stories cannot collide.
    """
    t = _TITLE_TRAIL.sub("", title or "")
    t = unicodedata.normalize("NFKD", t)
    t = _TITLE_APOS.sub("", t)
    t = _TITLE_NOISE.sub(" ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def _title_sid(person_id: str, key: str, title: str) -> str:
    """Secondary dedupe key: same person + same signal keys + same headline.

    The primary key is URL-based, which double-counts one story syndicated to
    three outlets at three URLs — and inflating raw signal counts inflates
    momentum, which is the product's core metric. Empty titles yield no key.
    """
    norm = normalize_title(title)
    if not norm:
        return ""
    digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]
    return f"{person_id}|{key}|t:{digest}"


def _load_jsonl(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {json.loads(l)["sid"] for l in path.read_text(encoding="utf-8").splitlines() if l.strip()}


def _load_audit(path: Path) -> tuple[set[str], dict[str, list[str]]]:
    """Return (seen sids, {title-sid: [dates seen]}).

    Rows written before cross-source dedupe existed carry no `tsid`; they simply
    contribute nothing to the title index, so the upgrade is backwards
    compatible and needs no migration of signals.jsonl.
    """
    seen: set[str] = set()
    titles: dict[str, list[str]] = {}
    if not path.exists():
        return seen, titles
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "sid" in row:
            seen.add(row["sid"])
        tsid, d = row.get("tsid"), row.get("d")
        if tsid and d:
            titles.setdefault(tsid, []).append(d)
    return seen, titles


def _within_window(dates: list[str], when: str, days: int = CROSS_SOURCE_WINDOW_DAYS) -> bool:
    """True if any recorded date is within `days` of `when` (both YYYY-MM-DD)."""
    try:
        ref = date.fromisoformat(when[:10])
    except (TypeError, ValueError):
        return False
    for d in dates:
        try:
            other = date.fromisoformat(d[:10])
        except (TypeError, ValueError):
            continue
        if abs((ref - other).days) <= days:
            return True
    return False


def _append_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


# The dashboard's "Formal" tile counts bucket == "formal" while the badges show
# the key-derived status label. Keep them in step: whenever an escalation lands
# (Declared / Exploratory), the record's posture bucket becomes "formal" too.
_FORMAL_TIERS = {4, 5}


def _sync_formal_bucket(rec: dict) -> None:
    if _status(rec.get("keys", []))[0] in _FORMAL_TIERS:
        rec["bucket"] = "formal"


def _strength(keys) -> int:
    return max((_KEY_STRENGTH.get(k, 1) for k in keys), default=0)


class Dataset:
    def __init__(self, records: list[dict], today: date | None = None):
        self.records = records
        self.by_id = {r["id"]: r for r in records}
        self.today = today or date.today()
        self.review: list[dict] = []      # discovery items needing a human

    # ---- snapshots for delta -------------------------------------------
    def _snapshot(self) -> dict[str, int]:
        return {r["id"]: _momentum(r.get("keys", []), r["lastSignal"], self.today)
                for r in self.records}

    # ---- applying one classified news signal ---------------------------
    def apply_news(self, c) -> bool:
        if c.discovery or not c.person_id or c.person_id not in self.by_id:
            self.review.append({"name": c.name_guess, "headline": c.headline,
                                 "url": c.url, "source": c.source,
                                 "date": c.date, "keys": c.keys})
            return False
        rec = self.by_id[c.person_id]
        changed = False
        before_tier = _status(rec.get("keys", []))[0]
        # High-impact downgrades (explicit denials / ineligibility) are NOT applied
        # automatically — one ambiguously-worded headline shouldn't nuke a record.
        # They go to review for human confirmation (the spec's "source conflict").
        DOWNGRADES = {"ruledOut", "barred"}
        if DOWNGRADES & set(c.keys):
            self.review.append({"name": rec["name"], "headline": c.headline,
                                "url": c.url, "source": c.source, "date": c.date,
                                "keys": [k for k in c.keys if k in DOWNGRADES],
                                "note": "denial/downgrade — confirm before applying"})
        # Escalations (Declared / Exploratory) from an untrusted outlet are never
        # applied on keyword evidence alone: hold them for a human, apply the rest.
        held = set()
        # AUD-005: NO news item puts Declared / Exploratory on the board by
        # itself, trusted outlet or not. Every news escalation is held for human
        # review (kind=escalation); only an FEC filing or a confirmed review
        # decision sets it. The trust flag is kept and marks priority.
        if _ESCALATION_KEYS & set(c.keys):
            held = _ESCALATION_KEYS & set(c.keys)
            note = (NEWS_ESCALATION_REVIEW_NOTE if getattr(c, "trusted", False)
                    else ESCALATION_NOTE)
            self.review.append({"name": rec["name"], "headline": c.headline,
                                "url": c.url, "source": c.source, "date": c.date,
                                "keys": sorted(held), "note": note,
                                "kind": "escalation"})
        # A human-reviewed status is a standing editorial decision. News may not
        # raise the derived label above it by adding consideringQuote (Rubio,
        # reviewed "Positioning" on 2026-11-30, was flipped to "Actively
        # considering" by an aggregator headline on 2026-12-22 and blocked the
        # publish). Hold that key for a human; only a confirmed review decision
        # moves a reviewed candidate up. Other keys on the item still apply.
        reviewed = (rec.get("statusReviewed") or {}).get("status")
        if ("consideringQuote" in c.keys and "consideringQuote" not in held
                and "consideringQuote" not in rec.get("keys", []) and reviewed):
            ceiling = _REVIEWED_TIER.get(reviewed)
            trial = list(rec.get("keys", [])) + [
                k for k in c.keys if k not in DOWNGRADES and k not in held]
            if ceiling is not None and _status(trial)[0] > ceiling:
                held = held | {"consideringQuote"}
                self.review.append({"name": rec["name"], "headline": c.headline,
                                    "url": c.url, "source": c.source, "date": c.date,
                                    "keys": ["consideringQuote"],
                                    "note": REVIEWED_STATUS_HOLD_NOTE,
                                    "kind": "escalation"})
        for k in c.keys:
            if k in DOWNGRADES or k in held:
                continue
            if k not in rec["keys"]:
                rec["keys"].append(k)
                changed = True
        # Early-state activity tally (Big Board). Automation-ADDED activity data,
        # not a curated field, so it's safe to accumulate. Idempotent: update()
        # only calls apply_news for signals not already in the dedup log.
        if "earlyState" in c.keys and getattr(c, "states", None):
            es = rec.setdefault("early_states", {})
            last = rec.setdefault("early_states_last", {})
            for stt in c.states:
                es[stt] = es.get(stt, 0) + 1
                last[stt] = c.date
                changed = True
        # Dated, sourced evidence trail for the per-candidate page (bounded). One
        # entry per applied news signal; idempotent (update() skips seen sids).
        # Kept OUT of the dashboard SEED via build._DROP.
        applied_keys = [k for k in c.keys if k not in DOWNGRADES and k not in held]
        if applied_keys:
            ev = {"date": c.date, "headline": c.headline, "url": c.url,
                  "keys": applied_keys, "conf": c.confidence}
            if getattr(c, "trusted", False):
                ev["trusted"] = True
            rec.setdefault("evidence", []).append(ev)
            rec["evidence"] = rec["evidence"][-24:]
            changed = True
        # Refresh the signal date, but never overwrite human-authored display
        # copy. The incoming headline/quote/source remain in `evidence`, which
        # gives reviewers an attributable trail without silently republishing
        # machine-selected copy as curated editorial text.
        if c.date >= rec.get("lastSignal", "0000-00-00"):
            rec["lastSignal"] = c.date
            if not rec.get("headline"):
                rec["headline"] = c.headline
                rec["sourceUrl"] = c.url
            if c.quote and not rec.get("quote"):
                rec["quote"] = c.quote
            changed = True
        after_tier = _status(rec.get("keys", []))[0]
        if after_tier != before_tier:
            rec.setdefault("history", []).append(
                {"date": c.date, "from": before_tier, "to": after_tier,
                 "reason": c.headline})
            _sync_formal_bucket(rec)
        return changed

    # ---- applying one FEC signal (authoritative) -----------------------
    def apply_fec(self, sig, autocreate: bool = False) -> bool:
        rec = None
        for r in self.records:
            if sig.fec_id and sig.fec_id in (r.get("fec_ids") or []):
                rec = r
                break
        # AUD-006: bind by FEC candidate ID only. A name-only match can put a
        # namesake's filing on the wrong person (reproduced with Mark Kelly), so a
        # filer whose ID is not on any record is never bound by name; it goes to
        # review below (or is created only when fec_autocreate is on).
        name_match = None
        if rec is None:
            dn = sig.display_name().lower()
            name_match = next((r for r in self.records if r["name"].lower() == dn), None)
        fdate = (sig.filing_date or self.today.isoformat())[:10]
        if rec is None and not autocreate:
            # Unknown FEC filer — the registry is full of perennial/nuisance
            # candidates. Only surface ones that cleared a real bar (a registered
            # principal committee); drop the rest as noise. Matched watchlist
            # people always apply, regardless of committee status.
            if sig.committee_id or name_match is not None:
                item = {"name": sig.display_name(), "headline": sig.headline,
                        "url": f"https://www.fec.gov/data/candidate/{sig.fec_id}/",
                        "source": "FEC", "date": fdate,
                        "keys": [sig.key], "fec_id": sig.fec_id}
                if name_match is not None:
                    item["kind"] = "fec-unmatched"
                    item["note"] = (f"FEC filer {sig.fec_id} matches {name_match['name']} by name only; "
                                    "confirm the candidate ID before applying")
                self.review.append(item)
            return False
        if rec is None:                       # brand-new filer -> create
            rec = {
                "id": "fec-" + sig.fec_id.lower(),
                "name": sig.display_name(), "party": sig.party,
                "role": "FEC-registered candidate", "bucket": "formal",
                "keys": [sig.key], "conf": sig.confidence, "delta": 0,
                "lastSignal": fdate, "headline": sig.headline,
                "why": "Surfaced from FEC filings; not yet curated.",
                "quote": "", "tags": ["FEC", sig.fec_id],
                "fec_ids": [sig.fec_id],
            }
            self.records.append(rec)
            self.by_id[rec["id"]] = rec
            log.info("FEC: new filer %s (%s)", rec["name"], sig.fec_id)
            return True
        # FEC is authoritative for filings, but an unexpected denial or
        # eligibility downgrade must still use the same human-confirmation
        # path as news. This protects the board if upstream classification or
        # a fixture ever emits a downgrade key on the FEC channel.
        if sig.key in _DOWNGRADE_KEYS:
            self.review.append({
                "name": rec["name"], "headline": sig.headline,
                "url": f"https://www.fec.gov/data/candidate/{sig.fec_id}/",
                "source": "FEC", "date": fdate, "keys": [sig.key],
                "fec_id": sig.fec_id,
                "note": "FEC downgrade — confirm before applying",
            })
            return False

        # known person: ensure FEC id + declarative key recorded
        rec.setdefault("fec_ids", [])
        if sig.fec_id and sig.fec_id not in rec["fec_ids"]:
            rec["fec_ids"].append(sig.fec_id)
        changed = False
        if sig.key not in rec["keys"]:
            before = _status(rec["keys"])[0]
            rec["keys"].append(sig.key)
            after = _status(rec["keys"])[0]
            if after != before:
                rec.setdefault("history", []).append(
                    {"date": fdate, "from": before, "to": after,
                     "reason": sig.headline})
            rec["conf"] = sig.confidence
            _sync_formal_bucket(rec)
            changed = True
        return changed

    # ---- orchestrated update ------------------------------------------
    def update(self, classified: list, fec_signals: list, audit: Path,
               fec_autocreate: bool = False):
        before = self._snapshot()
        seen, title_dates = _load_audit(audit)
        fresh_rows: list[dict] = []

        for sig in fec_signals:
            sid = _sig_id(sig.fec_id, sig.key, "fec")
            if sid in seen:
                continue
            reviews_before = len(self.review)
            did_apply = self.apply_fec(sig, autocreate=fec_autocreate)
            # Audit both applied changes and items routed to human review. An
            # unactionable unknown filer is intentionally left unlogged so a
            # later qualifying committee record can still be reconsidered.
            if did_apply or len(self.review) > reviews_before:
                fresh_rows.append({"sid": sid, "type": "fec",
                                   "fec_id": sig.fec_id, "key": sig.key,
                                   "applied": did_apply})

        applied = 0
        cross_dupes = 0
        for c in classified:
            who = c.person_id or c.name_guess
            keyjoin = ",".join(c.keys)
            sid = _sig_id(who, keyjoin, c.url)
            if sid in seen:
                continue
            # Cross-source dedupe: the SAME story syndicated to several outlets
            # arrives at several URLs, so the URL key alone lets one event be
            # counted three times. A matching normalized headline for the same
            # person + keys inside the 72h window is the same story.
            tsid = _title_sid(who, keyjoin, c.headline)
            if tsid and _within_window(title_dates.get(tsid, []), c.date):
                cross_dupes += 1
                # Recorded (not applied) so re-runs stay idempotent and the
                # suppression is auditable rather than invisible.
                fresh_rows.append({"sid": sid, "type": "news", "url": c.url,
                                   "person": c.person_id, "keys": c.keys,
                                   "applied": False, "tsid": tsid, "d": c.date,
                                   "dupe_of": "cross-source"})
                seen.add(sid)
                continue
            ok = self.apply_news(c)
            row = {"sid": sid, "type": "news", "url": c.url,
                   "person": c.person_id, "keys": c.keys, "applied": ok}
            if tsid:
                row["tsid"] = tsid
                row["d"] = c.date
                title_dates.setdefault(tsid, []).append(c.date)
            fresh_rows.append(row)
            seen.add(sid)
            applied += int(ok)

        # Record actual momentum movement, but preserve the last known delta on
        # a no-op rerun. Otherwise an identical second run changes the dataset
        # solely by resetting every delta to zero.
        after = self._snapshot()
        for r in self.records:
            movement = after.get(r["id"], 0) - before.get(r["id"], 0)
            if movement:
                r["delta"] = movement

        _append_jsonl(audit, fresh_rows)
        # Stamp every review item with a stable id + kind so the queue can be
        # persisted and deduped across runs (see pipeline.reconcile_review).
        for item in self.review:
            item.setdefault("rid", review_rid(item.get("name", ""),
                                              item.get("url", ""), item.get("keys")))
            item.setdefault("kind", _review_kind(item))
        log.info("merge: %d news applied, %d new audit rows, %d review-queue, "
                 "%d cross-source duplicates suppressed",
                 applied, len(fresh_rows), len(self.review), cross_dupes)
        return self

    # ---- applying a human-confirmed review item ------------------------
    def apply_review_item(self, item: dict) -> bool:
        """Apply a review item a human CONFIRMED: add its keys to the named
        person (creating a minimal record if they're not tracked yet). This is
        the only path by which a denial/downgrade or a discovery reaches the
        live dataset — it never happens automatically."""
        name = (item.get("name") or "").strip()
        raw_keys = item.get("keys")
        keys = list(raw_keys) if isinstance(raw_keys, list) else []   # never char-explode a string
        if not name or not keys:
            return False
        rec = next((r for r in self.records if r["name"].lower() == name.lower()), None)
        if rec is None:
            # The id is the public /c/<id>/ URL, so prefer a human-readable name
            # slug. Distinct names can slug-collide -> on collision disambiguate
            # with the collision-resistant rid (then a numeric guard); the rid
            # itself stays an internal review-queue field.
            base = _slug(name)
            new_id = base
            if new_id in self.by_id:
                rid = (item.get("rid") or "").strip()
                new_id = f"{base}-{rid}" if rid else base
            n = 2
            while new_id in self.by_id:
                new_id, n = f"{base}-{n}", n + 1
            rec = {
                "id": new_id,
                "name": name,
                "party": item.get("party", "Independent"),
                "role": item.get("role", "Confirmed from review queue"),
                "bucket": "out" if (_DOWNGRADE_KEYS & set(keys)) else "soft",
                "keys": [], "conf": item.get("conf", "Medium"), "delta": 0,
                "lastSignal": (item.get("date") or self.today.isoformat())[:10],
                "headline": (item.get("headline") or "").strip() or "Confirmed from review queue",
                "why": "Confirmed from the review queue.",
                "quote": "", "tags": [t for t in [item.get("source")] if t],
            }
            if item.get("fec_id"):
                rec["fec_ids"] = [item["fec_id"]]
            self.records.append(rec)
            self.by_id[rec["id"]] = rec
        before_tier = _status(rec.get("keys", []))[0]
        changed = False
        for k in keys:
            if k not in rec["keys"]:
                rec["keys"].append(k)
                changed = True
        # A confirmed denial/downgrade must also move bucket so the dashboard's
        # bucket-driven stats/filter/feed agree with the now-lowered tier.
        if changed and (_DOWNGRADE_KEYS & set(keys)):
            rec["bucket"] = "out"
        after_tier = _status(rec.get("keys", []))[0]
        if changed and after_tier != before_tier:
            rec.setdefault("history", []).append(
                {"date": (item.get("date") or self.today.isoformat())[:10],
                 "from": before_tier, "to": after_tier,
                 "reason": "confirmed from review: " + item.get("headline", "")})
        if changed:
            _sync_formal_bucket(rec)
        return changed
