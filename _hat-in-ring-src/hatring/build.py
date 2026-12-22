"""Render the self-contained dashboard HTML from candidates.json.

The pipeline is the source of truth: it injects the merged dataset as the JS
SEED constant and stamps the build date (which drives the dashboard's recency
maths). Output is a single hostable .html file with no external data deps.
"""
from __future__ import annotations
import json
import logging
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageOps

from . import series, money, geo, brief, pages, versus, timeline, news as newsmod
from .scoring import enrich

log = logging.getLogger("hatring.build")

# Fields the dashboard never needs (keep the payload lean & avoid leaking
# internals). `history` is dropped because the compact `series` (attached below)
# is its public-facing replacement; raw `fec_ids` stay server-side.
_DROP = {"history", "fec_ids", "evidence"}

# where pulled candidate portraits live, relative to the repo root
_ASSET_DIR = Path("assets") / "candidates"
_PORTRAIT_MAX_SIZE = (640, 800)
_THUMBNAIL_SIZES = {"thumb": (96, 120), "thumb2x": (192, 240)}

# ---- public data contract (see docs/SPEC.md "Public data contract") -------
# Consumers (the iOS app, embeds, estate tooling) read data/latest.json instead
# of scraping index.html. Versioned by this string; additive changes only, a
# breaking change becomes hatinring.v2 at a new path.
LATEST_SCHEMA = "hatinring.v1"
LATEST_PATH = Path("data") / "latest.json"

# Explicit ALLOWLIST of the candidate fields the feed publishes.
#
# This is an allowlist and not a denylist (cf. _DROP) on purpose: a curated,
# internal, or review-queue field added to a record in future is excluded by
# default. A denylist publishes anything nobody remembered to deny.
_LATEST_CANDIDATE_FIELDS = (
    # identity + curated editorial
    "id", "name", "party", "role", "bucket", "conf", "why", "quote", "tags",
    "headline", "sourceUrl", "pollLead",
    # scoring (both axes, as the dashboard shows them)
    "keys", "score", "tier", "statusLabel", "delta", "lastSignal",
    "series", "slope7", "slope30",
    # early-state activity tallies
    "early_states", "early_states_last",
    # portraits (repo-relative, resolve against the site root)
    "img", "thumb", "thumb2x",
)


CANONICAL_URL = "https://hatinring.com/"
PAGE_DESC = ("Who's running for president in 2028? Daily-updated tracker of 40+ "
             "potential candidates — declared, exploratory, and considering — "
             "from FEC filings and news.")
OG_IMAGE = CANONICAL_URL + "assets/share/latest.png"   # PNG: social platforms can't render SVG previews


def _html_esc(s) -> str:
    return (str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _attach_source_urls(records: list[dict], data_dir: Path) -> None:
    """Backfill a clickable `sourceUrl` per record from the news audit log, so the
    drawer shows a source trail even for records merged before sourceUrl existed.
    The last news row for a person in signals.jsonl is their most recent URL.
    Never overwrites a sourceUrl already set by merge."""
    audit = data_dir / "signals.jsonl"
    if not audit.exists():
        return
    latest: dict[str, str] = {}
    for line in audit.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") == "news" and row.get("person") and row.get("url"):
            latest[row["person"]] = row["url"]       # later lines win (more recent)
    for r in records:
        if not r.get("sourceUrl") and latest.get(r.get("id")):
            safe = newsmod.safe_link(latest[r["id"]])   # AUD-036: never publish a non-http(s) link
            if safe:
                r["sourceUrl"] = safe


def _attach_images(records: list[dict], repo_root: Path) -> None:
    """Set each record's `img` to its lead portrait (a repo-relative path).

    Source of truth is assets/candidates/_index.json (written by the image
    puller); a record only gets `img` if its lead file is present on disk, so
    candidates with no pulled image simply render without an avatar.
    """
    index_path = repo_root / _ASSET_DIR / "_index.json"
    if not index_path.exists():
        return
    leads = {row["id"]: row["files"][0]
             for row in json.loads(index_path.read_text(encoding="utf-8"))
             if row.get("files")}
    for r in records:
        rel = leads.get(r.get("id"))
        if rel and (repo_root / rel).exists():
            r["img"] = rel
            source = Path(rel)
            r["thumb"] = str(source.with_name(f"{source.stem}-thumb-96.webp"))
            r["thumb2x"] = str(source.with_name(f"{source.stem}-thumb-192.webp"))


def _copy_assets(records: list[dict], repo_root: Path, out_dir: Path) -> int:
    """Stage each referenced portrait next to the output so Pages serves it.

    The Pages artifact is only the output dir (e.g. public/), so images must be
    copied alongside index.html at the same relative path the SEED references.
    """
    copied = 0
    for r in records:
        rel = r.get("img")
        if not rel:
            continue
        src, dst = repo_root / rel, out_dir / rel
        if src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            suffix = src.suffix.lower()
            if suffix in {".jpg", ".jpeg", ".png"}:
                with Image.open(src) as opened:
                    image = ImageOps.exif_transpose(opened)
                    for key, size in _THUMBNAIL_SIZES.items():
                        thumb_rel = r.get(key)
                        if not thumb_rel:
                            continue
                        thumb = image.copy()
                        thumb.thumbnail(size, Image.Resampling.LANCZOS)
                        thumb_dst = out_dir / thumb_rel
                        thumb_dst.parent.mkdir(parents=True, exist_ok=True)
                        thumb.convert("RGB").save(
                            thumb_dst, format="WEBP", quality=74, method=6,
                        )
                    if src.resolve() == dst.resolve():
                        copied += 1
                        continue
                    image.thumbnail(_PORTRAIT_MAX_SIZE, Image.Resampling.LANCZOS)
                    if suffix in {".jpg", ".jpeg"}:
                        image.convert("RGB").save(
                            dst, format="JPEG", quality=80, optimize=True,
                            progressive=True,
                        )
                    else:
                        image.save(dst, format="PNG", optimize=True, compress_level=9)
            else:
                if src.resolve() != dst.resolve():
                    shutil.copy2(src, dst)
            copied += 1
    return copied


def _public(records: list[dict]) -> list[dict]:
    out = []
    for r in records:
        out.append({k: v for k, v in r.items() if k not in _DROP})
    return out


def _js_literal(obj) -> str:
    """Serialize to a JS literal that's safe to inject into an inline <script>.

    Jinja autoescape is off for the JS payload, so a value containing "</script>"
    (e.g. a hostile ingested headline) could break out. Escaping "<" plus the JS
    line/paragraph separators closes that — all three round-trip identically through
    the JS string parser. sort_keys keeps the output byte-stable.
    """
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True)
    bs = chr(92)  # literal backslash, built at runtime so the u-escape stays 6 chars
    return (s.replace("<", bs + "u003c")
             .replace(chr(0x2028), bs + "u2028")
             .replace(chr(0x2029), bs + "u2029"))



def _latest_payload(enriched: list[dict], briefing: dict, events: list[dict],
                    built: date) -> dict:
    """Build the public payload. Pure + deterministic: every value derives from
    the arguments, so two builds from identical inputs are byte-identical."""
    candidates = [
        {k: r[k] for k in _LATEST_CANDIDATE_FIELDS if k in r}
        for r in enriched
    ]
    # Money is a SEPARATE axis (never folded into momentum) and is published as
    # its own id-keyed block rather than duplicated onto each candidate. Absent
    # id == has not filed, which is not the same as zero.
    financials = {r["id"]: r["money"] for r in enriched if r.get("money")}
    return {
        "schema": LATEST_SCHEMA,
        "as_of": built.isoformat(),
        "candidates": candidates,
        "briefing": briefing,
        "financials": financials,
        # Additive under hatinring.v1 (consumers ignore unknown fields).
        "timeline": events,
    }


def emit_latest_json(enriched: list[dict], briefing: dict, events: list[dict],
                     built: date, out_dir: Path) -> Path:
    """Write the public feed to <site root>/data/latest.json.

    Staged next to index.html (not into the pipeline's own data/ dir) because
    the Pages artifact excludes _hat-in-ring-src/ — this is the copy the world
    actually fetches from hatinring.com/data/latest.json.
    """
    out = Path(out_dir) / LATEST_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = _latest_payload(enriched, briefing, events, built)
    # sort_keys + a fixed indent: byte-stable across runs and readable in diffs.
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False,
                              sort_keys=True) + "\n", encoding="utf-8")
    log.info("build: wrote %s (%d candidates, %d financials, %d timeline events)",
             out, len(payload["candidates"]), len(payload["financials"]),
             len(payload["timeline"]))
    return out


def render(candidates_path: Path, template_dir: Path, out_path: Path,
           built: date | None = None) -> Path:
    built = built or date.today()
    candidates_path = Path(candidates_path)
    records = json.loads(candidates_path.read_text(encoding="utf-8"))
    # candidates.json lives in data/, so the repo root is its parent's parent.
    data_dir = candidates_path.parent
    repo_root = data_dir.parent
    _attach_images(records, repo_root)            # adds `img` where a portrait exists
    geo.backfill_early_states(records)            # make early-state activity demoable now
    _attach_source_urls(records, data_dir)        # clickable per-candidate source trail
    series.attach(records, built, data_dir / "momentum_snapshots.jsonl")  # series/slope7/slope30
    money.attach(records, data_dir / "financials.json")                   # separate money axis
    # The review queue lives next to candidates.json; inline it so the dashboard's
    # review screen has data with no external fetch. Absent file -> empty queue.
    review_path = data_dir / "review_queue.json"
    review = json.loads(review_path.read_text(encoding="utf-8")) if review_path.exists() else []
    pending = [x for x in review if isinstance(x, dict)]
    # Briefing is recomputed at build so the page is always current (pipeline.run
    # also writes the committed data/briefing.json artifact).
    briefing = brief.build_briefing(records, len(pending), built)
    # Race timeline: recomputed at build so the page is current (pipeline.run
    # also writes the committed data/timeline.json artifact).
    events = timeline.build_timeline(records, data_dir / "momentum_snapshots.jsonl")
    # Static, crawlable top-15 summary so SEO isn't JS-dependent (mission SEO pass).
    enriched = sorted((enrich(r, built) for r in records),
                      key=lambda r: r["score"], reverse=True)
    # Link every candidate to its static page: gives crawlers real internal links
    # to all /c/<id>/ pages straight from the (no-JS) homepage.
    crawl_rows = "".join(
        f"<tr><td>{i+1}</td>"
        f"<td><a href=\"/c/{_html_esc(r['id'])}/\">{_html_esc(r['name'])}</a></td>"
        f"<td>{_html_esc(r['party'])}</td><td>{_html_esc(r['statusLabel'])}</td>"
        f"<td>{r['score']}</td></tr>" for i, r in enumerate(enriched))
    # ItemList JSON-LD mirroring the crawl table: a positioned link to every
    # candidate page for structured-data consumers (SEO audit fix). Rendered
    # through _js_literal so "<" can never break out of the inline script.
    itemlist_json = _js_literal({
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "2028 U.S. presidential candidate tracker",
        "numberOfItems": len(enriched),
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": r["name"],
             "url": f"{CANONICAL_URL}c/{r['id']}/"}
            for i, r in enumerate(enriched)],
    })
    env = Environment(
        loader=FileSystemLoader(str(template_dir)),
        autoescape=select_autoescape(enabled_extensions=()),  # we inject JS/JSON, not HTML
    )
    tmpl = env.get_template("dashboard.html.j2")
    html = tmpl.render(
        seed_json=_js_literal(_public(records)),
        review_json=_js_literal(review),
        briefing_json=_js_literal(briefing),
        timeline_json=_js_literal(events),
        # Anchor with Z so the browser parses the build stamp as UTC; otherwise it is
        # read in the viewer's local TZ and daysSince() can flip the 30/90-day recency
        # bands at date-line offsets, diverging from the Python scoring engine.
        generated_at=json.dumps(built.isoformat() + "T12:00:00Z"),
        generated_at_human=datetime.now(timezone.utc).strftime("%b %d %Y %H:%M"),
        # f-string day: strftime("%-d") is glibc-only and crashes on Windows
        as_of=f"{built:%B} {built.day}, {built.year}",
        as_of_json=json.dumps(f"{built:%B} {built.day}, {built.year}"),
        # Date-stamped og:image so social scrapers re-fetch the daily card
        # instead of serving a stale cached preview.
        canonical_url=CANONICAL_URL, page_desc=PAGE_DESC,
        og_image=f"{OG_IMAGE}?d={built.isoformat()}",
        itemlist_json=itemlist_json,
        crawl_rows=crawl_rows, crawl_count=len(records),
    )
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)  # e.g. public/ for the Pages artifact
    out_path.write_text(html, encoding="utf-8")
    imgs = _copy_assets(records, repo_root, out_path.parent)  # stage portraits beside index.html
    brief.write_share_assets(briefing, out_path.parent)       # share.html + assets/share/*.svg
    # /vs/<a>-vs-<b>/ head-to-head pages; rendered first because the candidate
    # pages' "Head-to-head" nav is computed from the returned pair list.
    vs_pages = versus.render_vs_pages(records, template_dir, out_path.parent,
                                      built, CANONICAL_URL, OG_IMAGE)
    vs_links: dict[str, list[dict]] = {}
    for p in vs_pages:
        vs_links.setdefault(p["a_id"], []).append({"slug": p["slug"], "other_name": p["b_name"]})
        vs_links.setdefault(p["b_id"], []).append({"slug": p["slug"], "other_name": p["a_name"]})
    npages = pages.render_candidate_pages(records, template_dir, out_path.parent,
                                          built, CANONICAL_URL, OG_IMAGE,
                                          vs_links=vs_links)  # /c/<id>/
    pages.build_sitemap(records, out_path.parent, CANONICAL_URL,          # sitemap incl. all pages
                        extra_urls=[(p["url"], p["lastmod"]) for p in vs_pages])
    brief.write_feed(data_dir, out_path.parent)   # /feed.xml from data/feed_items.json (read-only)
    emit_latest_json(enriched, briefing, events, built, out_path.parent)  # /data/latest.json
    log.info("build: wrote %s (%d records, %d imgs, %d pages, %d vs pages, %d bytes)",
             out_path, len(records), imgs, npages, len(vs_pages), len(html))
    return out_path
