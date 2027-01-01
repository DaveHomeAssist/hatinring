"""Money Movement — FEC financial totals for tracked filers.

Kept strictly SEPARATE from momentum: money is a distinct seriousness axis and
is NEVER folded into the score (mission constraint 9). Non-filers are simply
absent from the artifact (the dashboard shows "not filed"), never zero — so a
declared filer with $0 is not conflated with someone who hasn't filed at all.

Writes data/financials.json: { candidate_id: {receipts, disbursements,
cash_on_hand, debts, committee, coverage_end, cycle, source, fetched} }.
Uses FEC_API_KEY when present; falls back to DEMO_KEY when it is unset or empty
(heavily rate-limited — failures are caught and the prior artifact is kept).

`cycle` is the ELECTION year (2028). FEC files a 2028 presidential campaign's
totals under the 2026 reporting cycle until 2027 starts; the client resolves
that (see fec.reporting_cycles), so this module never passes 2028 to the API.
"""
from __future__ import annotations
import json
import logging
from datetime import date
from pathlib import Path

from .fec import FecClient

log = logging.getLogger("hatring.money")


def refresh(records: list[dict], out_path: Path, cycle: int = 2028,
            client: FecClient | None = None, today: date | None = None) -> dict:
    """Fetch totals for every record that has fec_ids; merge into the artifact.

    Returns the financials dict. Existing entries are preserved when a fetch
    fails so a transient FEC/DEMO_KEY error never blanks the panel.
    """
    client = client or FecClient()
    today = today or date.today()
    fin: dict[str, dict] = {}
    if out_path.exists():
        try:
            fin = json.loads(out_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            fin = {}
    fetched = 0
    for r in records:
        for fid in (r.get("fec_ids") or []):
            # Pass the caller's clock through so the FEC reporting cycle is
            # resolved from the same `today` (pipeline --today / tests), not
            # the wall clock. Before this, a simulated 2026-12-14 refresh
            # started asking for cycle 2028 once the real date hit 2027.
            tot = client.candidate_totals(fid, cycle=cycle, today=today)
            if tot:
                tot["fetched"] = today.isoformat()
                fin[r["id"]] = tot
                fetched += 1
                break
    out_path.write_text(json.dumps(fin, indent=2), encoding="utf-8")
    filers = sum(1 for r in records if r.get("fec_ids"))
    log.info("money: %d/%d filer records have financials", fetched, filers)
    if filers and not fetched:
        # Loud, but never fatal: the prior artifact is kept as-is.
        hint = (" FEC_API_KEY is unset (DEMO_KEY is heavily rate-limited)."
                if getattr(client, "using_demo_key", False) else "")
        log.warning("money: 0/%d filers returned totals this run — keeping the "
                    "prior artifact.%s", filers, hint)
    return fin


def attach(records: list[dict], fin_path: Path) -> int:
    """Attach `money` to records from the artifact (build-time, read-only).
    Records without an entry get no `money` key -> dashboard shows 'not filed'."""
    if not fin_path.exists():
        return 0
    try:
        fin = json.loads(fin_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return 0
    n = 0
    for r in records:
        m = fin.get(r["id"])
        if m:
            r["money"] = m
            n += 1
    return n
