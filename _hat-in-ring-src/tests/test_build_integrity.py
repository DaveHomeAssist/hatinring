"""Build-output integrity + embedded-dashboard-JS invariants.

These tests render the dashboard fully OFFLINE and deterministically (a pinned
`built` date, an inline synthetic dataset — no network, no dependence on
``data/seed.json`` which is gitignored, no dependence on today's date) and
assert the contracts that make a published build trustworthy:

  1. The HTML is well-formed (balanced tags, exactly one closing </script>).
  2. It carries the structural anchors: <!DOCTYPE>, <title>, and the freshness
     stamp (id="asof" + the "auto-built <human timestamp>" buildstamp).
  3. The embedded JS is syntactically valid (validated with `node --check`).
  4. The injected SEED is valid JSON.
  5. The build's privacy/leanness contract holds: the ``_DROP`` fields
     (``history``, ``fec_ids``) never leak into the rendered output, even when
     present (with secret payloads) on the input records.
  6. Re-rendering the same inputs is byte-stable except for the single human
     build timestamp (``generated_at_human`` = ``datetime.now()``).

The ``node --check`` tests skip automatically if node isn't on PATH.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path
from unittest import mock

import pytest
from PIL import Image

from hatring import build as buildmod
from hatring.build import render

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
BUILT = date(2026, 6, 13)  # pinned: tests must not depend on today's date
SCRIPT_CLOSE_COUNT = 7


def _dataset(with_drop_fields: bool = True) -> list[dict]:
    """A small, fully-specified dataset that exercises the renderer.

    Records carry the ``_DROP`` fields (``history``, ``fec_ids``) with sentinel
    payloads so the privacy contract is actually exercised rather than vacuously
    true on data that happens not to contain them.
    """
    recs = [
        {
            "id": "alpha", "name": "Alpha Candidate", "party": "Democrat",
            "role": "Governor", "bucket": "considering",
            "keys": ["consideringQuote", "earlyState"], "conf": "High",
            "delta": 3, "lastSignal": "2026-05-15", "headline": "Alpha weighs a run",
            "why": "Strong early-state ties", "quote": "I'm thinking about it",
            "tags": ["midwest"], "pollLead": "",
        },
        {
            "id": "bravo", "name": "Bravo Candidate", "party": "Republican",
            "role": "Senator", "bucket": "formal",
            "keys": ["declared"], "conf": "Very high",
            "delta": -1, "lastSignal": "2026-06-01", "headline": "Bravo files FEC Form 2",
            "why": "Formal launch", "quote": "", "tags": [],
        },
    ]
    if with_drop_fields:
        recs[0]["history"] = [{"secret": "HIST_SENTINEL", "date": "2026-01-01"}]
        recs[0]["fec_ids"] = ["FEC_SENTINEL_P00"]
        recs[1]["history"] = [{"secret": "HIST_SENTINEL_2"}]
        recs[1]["fec_ids"] = ["FEC_SENTINEL_S01"]
    return recs


def _write_dataset(tmp_path, recs) -> Path:
    p = tmp_path / "candidates.json"
    p.write_text(json.dumps(recs, ensure_ascii=False), encoding="utf-8")
    return p


def _render(tmp_path, recs=None, built=BUILT, name="index.html") -> str:
    recs = _dataset() if recs is None else recs
    out = tmp_path / name
    render(_write_dataset(tmp_path, recs), TEMPLATES, out, built=built)
    return out.read_text(encoding="utf-8")


def _extract_js(html: str) -> str:
    """Isolate the DC component script that powers the dashboard."""
    m = re.search(r"<script\b[^>]*\bdata-dc-script\b[^>]*>(.*?)</script>", html, re.S)
    assert m, "no data-dc-script block found"
    main = m.group(1)
    assert "TODAY = new Date" in main, "could not find the dashboard script date anchor"
    return main


def _extract_seed(html: str) -> str:
    m = re.search(r"\n\s*SEED\s*=\s*(.*?);\n\s*REVIEW\s*=", _extract_js(html), re.S)
    assert m, "SEED constant not found in output"
    return m.group(1)


# ----------------------------------------------------------------------------
# 1. structural anchors + freshness stamp
# ----------------------------------------------------------------------------
def test_structural_anchors_present(tmp_path):
    html = _render(tmp_path)
    assert html.lstrip().startswith("<!DOCTYPE html>"), "missing doctype"
    assert "<title>Who's Running for President in 2028? Candidate Tracker — Hat-in-Ring Radar</title>" in html
    # freshness stamp: id="asof" rendered to the human as_of date, plus buildstamp
    assert 'id="asof"' in html
    assert "data as of June 13, 2026" in html, "noscript as_of not rendered from built date"
    assert 'asOf:"June 13, 2026"' in html, "DC asOf not rendered from built date"
    assert 'class="buildstamp"' in html
    assert re.search(r"auto-built [A-Z][a-z]{2} \d{1,2} \d{4} \d{2}:\d{2}", html), \
        "missing 'auto-built <human timestamp>' freshness stamp"


def test_mobile_layout_contract_present(tmp_path):
    html = _render(tmp_path)
    assert "@media (max-width:768px)" in html
    for token in (
        "button,input,select{min-height:44px!important}",
        "button{min-width:44px!important}",
        "input,select{font-size:16px!important}",
        "class=\"hir-header-inner\"",
        "class=\"hir-stats\"",
        # 2026-11-30: tiles are a wrapping grid (3-up <=768px, 2-up <=480px)
        # instead of a side-scrolling strip, and the leaderboard sheds low-
        # priority columns on phones so nothing runs off the right edge.
        ".hir-stats{display:grid!important;grid-template-columns:repeat(3,minmax(0,1fr))!important",
        "@media (max-width:480px)",
        ".hir-stats{grid-template-columns:repeat(2,minmax(0,1fr))!important}",
        "class=\"hir-board\"",
        ".hir-board{min-width:0!important",
        "class=\"hir-field-grid\"",
        "class=\"hir-dossier-layout\"",
        "class=\"hir-wire-river\"",
    ):
        assert token in html, f"missing mobile layout token: {token}"

    assert "color:#7A7460;font-size:11.5px" not in html


def test_accessibility_regression_contract(tmp_path):
    html = _render(tmp_path)

    assert ".hir-app button,.hir-app input,.hir-app select{min-height:44px}" in html
    assert ".hir-app button{min-width:44px}" in html

    # Exploratory badges use white text. Keep their contrast above WCAG AA.
    def channel(v: int) -> float:
        srgb = v / 255
        return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4

    rgb = (0xA8, 0x5E, 0x16)
    luminance = 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2])
    white_contrast = 1.05 / (luminance + 0.05)
    assert white_contrast >= 4.5
    assert "c:'#A85E16'" in html
    assert "#B26A1C" not in html

    # Sort controls and dossier actions must be native controls, not focusable
    # table headers or entire rows.
    assert '<th onClick="{{ col.sort }}"' not in html
    assert '<tr onClick="{{ r.open }}"' not in html
    assert '<th aria-sort="{{ col.ariaSort }}"' in html
    assert '<button type="button" onClick="{{ col.sort }}"' in html
    assert 'aria-label="{{ r.openLabel }}"' in html
    assert "openLabel:'Open '+x.name+' dossier'" in html

    # Candidate summaries must remain readable with WCAG text spacing and reflow.
    assert 'class="hir-card-summary"' in html
    assert "-webkit-line-clamp" not in html


def test_portrait_copy_is_resized_and_metadata_free(tmp_path):
    repo_root = tmp_path / "source"
    out_dir = tmp_path / "public"
    rel = Path("assets/candidates/alpha/lead.jpg")
    src = repo_root / rel
    src.parent.mkdir(parents=True)
    Image.new("RGB", (1600, 2200), "#6a6450").save(src, quality=95)

    thumb = Path("assets/candidates/alpha/lead-thumb-96.webp")
    thumb2x = Path("assets/candidates/alpha/lead-thumb-192.webp")
    copied = buildmod._copy_assets([
        {"img": str(rel), "thumb": str(thumb), "thumb2x": str(thumb2x)}
    ], repo_root, out_dir)
    dst = out_dir / rel

    assert copied == 1 and dst.exists()
    with Image.open(dst) as optimized:
        assert optimized.size[0] <= 640
        assert optimized.size[1] <= 800
        assert optimized.format == "JPEG"
        assert not optimized.getexif()
    with Image.open(out_dir / thumb) as one_x:
        assert one_x.width <= 96 and one_x.height <= 120
        assert one_x.format == "WEBP"
    with Image.open(out_dir / thumb2x) as two_x:
        assert two_x.width <= 192 and two_x.height <= 240
        assert two_x.format == "WEBP"


# ----------------------------------------------------------------------------
# 2. HTML well-formedness (balanced tags, single closing script)
# ----------------------------------------------------------------------------
def test_html_is_well_formed(tmp_path):
    from html.parser import HTMLParser

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr"}

    class _P(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack, self.errors = [], []

        def handle_starttag(self, tag, attrs):
            if tag not in VOID:
                self.stack.append(tag)

        def handle_endtag(self, tag):
            if tag in VOID:
                return
            if tag in [t for t in self.stack]:
                while self.stack and self.stack[-1] != tag:
                    self.stack.pop()
                if self.stack:
                    self.stack.pop()
            else:
                self.errors.append(f"stray </{tag}>")

    html = _render(tmp_path)
    p = _P()
    p.feed(html)
    p.close()
    assert not p.stack, f"unclosed tags: {p.stack}"
    assert not p.errors, f"tag errors: {p.errors}"
    # Seven closing </script>: WebSite JSON-LD, ItemList JSON-LD, React,
    # ReactDOM, support.js, the resilience watchdog, and the DC
    # component script. Escaped data must not add another close tag.
    assert html.count("</script>") == SCRIPT_CLOSE_COUNT, \
        "unexpected </script> count (script-context breakout?)"
    assert html.count('data-dc-script') == 1


# ----------------------------------------------------------------------------
# 3. SEED is valid JSON
# ----------------------------------------------------------------------------
def test_seed_is_valid_json(tmp_path):
    html = _render(tmp_path)
    seed = json.loads(_extract_seed(html))  # raises on malformed JSON
    assert isinstance(seed, list) and len(seed) == 2
    assert {r["id"] for r in seed} == {"alpha", "bravo"}


# ----------------------------------------------------------------------------
# 4. privacy / leanness: _DROP fields never leak
# ----------------------------------------------------------------------------
def test_drop_fields_not_leaked(tmp_path):
    # sanity: the build module's contract names exactly these fields
    assert buildmod._DROP == {"history", "fec_ids", "evidence"}
    recs = _dataset(with_drop_fields=True)
    # precondition: the INPUT really does carry both drop fields + sentinels
    assert any("history" in r for r in recs) and any("fec_ids" in r for r in recs)
    html = _render(tmp_path, recs=recs)
    seed = json.loads(_extract_seed(html))
    for r in seed:
        assert "history" not in r, "history leaked into SEED"
        assert "fec_ids" not in r, "fec_ids leaked into SEED"
    # belt-and-braces: neither the field token nor the secret payload anywhere
    for token in ('"history"', '"fec_ids"', "HIST_SENTINEL", "FEC_SENTINEL"):
        assert token not in html, f"{token!r} leaked into rendered HTML"


# ----------------------------------------------------------------------------
# 5. embedded JS is syntactically valid (node --check)
# ----------------------------------------------------------------------------
@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
def test_embedded_js_syntax_valid(tmp_path):
    html = _render(tmp_path)
    js = _extract_js(html)
    js_file = tmp_path / "embedded.js"
    js_file.write_text(js, encoding="utf-8")
    res = subprocess.run(
        [shutil.which("node"), "--check", str(js_file)],
        capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0, (
        "embedded dashboard JS failed `node --check`:\n"
        f"STDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    )


# ----------------------------------------------------------------------------
# 6. byte-stability except for the human timestamp
# ----------------------------------------------------------------------------
class _FixedDateTime(datetime):
    """datetime subclass with a pinned now() for deterministic build stamps."""
    _now = datetime(2026, 6, 13, 10, 0, 0)

    @classmethod
    def now(cls, tz=None):
        return cls._now


def _render_with_now(tmp_path, fixed_now, name):
    fdt = type("FDT", (_FixedDateTime,), {"_now": fixed_now})
    with mock.patch.object(buildmod, "datetime", fdt):
        out = tmp_path / name
        render(_write_dataset(tmp_path, _dataset()), TEMPLATES, out, built=BUILT)
        return out.read_text(encoding="utf-8")


def test_rebuild_byte_stable_except_human_timestamp(tmp_path):
    # identical now() -> byte-identical output
    a = _render_with_now(tmp_path, datetime(2026, 6, 13, 10, 0), "a.html")
    b = _render_with_now(tmp_path, datetime(2026, 6, 13, 10, 0), "b.html")
    assert a == b, "renders with identical inputs are not byte-identical"

    # different now() -> only the human-timestamp lines differ
    c = _render_with_now(tmp_path, datetime(2026, 6, 13, 23, 59), "c.html")
    diff = [
        (x, y)
        for x, y in zip(a.splitlines(), c.splitlines())
        if x != y
    ]
    # every differing line must be a human-timestamp carrier
    for x, y in diff:
        assert ("auto-built" in x or "auto-generated" in x), \
            f"unexpected non-timestamp diff:\n  {x!r}\n  {y!r}"
    assert diff, "expected the human timestamp to differ but nothing changed"
    # masking the timestamp makes them byte-identical
    mask = lambda s: re.sub(
        r"(auto-built|auto-generated) [A-Z][a-z]{2} \d{1,2} \d{4} \d{2}:\d{2}",
        r"\1 TS", s)
    assert mask(a) == mask(c), "non-timestamp content diverged across rebuilds"


# ----------------------------------------------------------------------------
# 7. KNOWN DEFECT (documented): a record containing the literal "</script>"
#    breaks out of the inline <script> context. json.dumps does NOT escape
#    "<", ">", or "/", and the template disables Jinja autoescape, so any
#    ingested field (news headline / FEC name) carrying "</script>" yields a
#    malformed build + an HTML-injection sink. Marked xfail so the suite stays
#    green today (real data is currently clean) while the regression is pinned;
#    fix = escape "<" as "<" (or html-escape) before injecting SEED.
# ----------------------------------------------------------------------------
def test_script_breakout_is_neutralised(tmp_path):
    recs = _dataset(with_drop_fields=False)
    recs[0]["headline"] = "</script><img src=x onerror=alert(1)>"
    html = _render(tmp_path, recs=recs)
    # Escaped properly -> the malicious "</script>" in the headline does NOT add a
    # closing tag, so the count stays at the legitimate structural count.
    assert html.count("</script>") == SCRIPT_CLOSE_COUNT


# ----------------------------------------------------------------------------
# 8. v2: momentum trajectory `series` is attached + bounded; SEO meta present
# ----------------------------------------------------------------------------
def test_trajectory_series_attached_and_bounded(tmp_path):
    from hatring import series as seriesmod
    seed = json.loads(_extract_seed(_render(tmp_path)))
    for r in seed:
        assert "series" in r and isinstance(r["series"], list)
        assert len(r["series"]) <= seriesmod.MAX_POINTS
        assert "slope7" in r and "slope30" in r


def test_seo_and_share_metadata_present(tmp_path):
    html = _render(tmp_path)
    for needle in ('rel="canonical"', 'property="og:image"', 'name="twitter:card"',
                   'application/ld+json', 'hatinring.com', 'Content-Security-Policy',
                   "object-src 'none'", 'name="twitter:image:alt"'):
        assert needle in html, f"missing SEO/share tag: {needle}"
    # static crawl summary present so SEO isn't JS-dependent
    assert 'id="crawl-summary"' in html and "<noscript>" in html
