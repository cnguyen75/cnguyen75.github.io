#!/usr/bin/env python3
"""Build the track pages. Python 3 standard library only.

    python3 build.py            pages marked ready only: what gets committed
    python3 build.py --drafts   also the drafts, with a "draft" marker, for local preview

Content lives in one Markdown file per track:

    content/tracks/NN-slug.md   ready pages (committed)
    content/drafts/NN-slug.md   drafts (git-ignored; nothing about them is committed)

with any files the page uses (SVG figures, demo data, audio) in a folder named
after the slug next to it. Each file becomes tracks/<slug>/index.html. The build
also writes sitemap.xml, tracks/.gitignore (so only ready pages can be committed)
and the links from the main page's track rows. See README.md, "Track pages".

The Lately pages use the "data" register: content/lately/<feed>.md, one per
feed, becomes lately/<feed>/index.html through the same page template as the
track pages (they are tracks 22 to 26). Those files name statistics, not
numbers; js/lately-depth.js draws them from data/lately.json in the browser, so
no data is ever written into the built pages. See README.md, "Lately in depth".
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import datetime
import html
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import quote


ROOT = Path(__file__).resolve().parent
SITE = "https://cnguyen75.github.io/"
WPM = 230  # reading pace for timestamps and the play control
FIGURE_SECS = 6  # time given to each figure, code excerpt or demo; play holds still for part of it
REGISTERS = ("album", "plain", "progress")
REQUIRED = ("track", "slug", "title", "register", "ready")
REQUIRED_BY_REGISTER = {
    "album": ("one_line",),
    "plain": ("one_line",),
    "progress": ("with", "as_of"),
}
# The progress register (ongoing research) has fixed sections, in this order.
PROGRESS_SECTIONS = (
    "question",
    "approach",
    "where it stands",
    "results",
    "what's next",
    "log",
    "built with",
    "my role",
)
PROGRESS_OPTIONAL = (
    "results",
    "log",
    "built with",
    "my role",
)  # my role: only on pages about work led with others
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTHS_LONG = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
LIVE_DATA = "data/lately.json"  # written by the pipeline; the site is not built without it
OUT_MARK = ".built-by-build-py"  # marks folders this script may delete
SITE_DIR = "_site"  # a build assembles the publishable site here; git-ignored
PREVIEW_DIR = "_site-drafts"  # --drafts assembles it here instead, drafts included; git-ignored
# Everything the site is made of, by name at the repo root, plus data/lately.json. Nothing else
# is copied into _site or _site-drafts; a test checks their contents against this list.
SITE_FILES = (
    ".nojekyll",
    "index.html",
    "sitemap.xml",
    "favicon.svg",
    "favicon-32.png",
    "apple-touch-icon.png",
    "css",
    "js",
    "fonts",
    "images",
    "resume",
    "lately",
    "tracks",
    "01",
    "02",
    "03",
    "04",
    "05",
    "06",
    "07",
    "08",
)
NOT_COPIED = {".gitignore", OUT_MARK, ".DS_Store", "__pycache__"}
# Page views are counted by one image from this host, no script and no cookie; every page a
# visitor reads loads it once with the page's site-relative path.
COUNT_URL = "https://cnguyen75.goatcounter.com/count"
COUNT_HOST = "https://cnguyen75.goatcounter.com"
# Every page carries this policy, so nothing but the count image loads from another host and no
# inline style or script runs; the build fails on a page that would break it (check_pages).
CSP = (
    f"default-src 'self'; img-src 'self' data: {COUNT_HOST}; style-src 'self'; script-src 'self'; "
    "font-src 'self'; base-uri 'none'; form-action 'none'"
)
CSP_META = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
ASSET_REF = re.compile(
    r'<(?:script|link|img|source|iframe|video|audio|object|embed)\b[^>]*?\s(?:src|href)="([^"]+)"'
)
CSS_URL = re.compile(r"url\(\s*['\"]?([^'\")]+)")
INLINE_CODE = re.compile(r"<style\b|\sstyle=\"|<script\b(?![^>]*\ssrc=)|\son[a-z]+=\"", re.I)
# Nothing shaped like a secret or a person's details may reach the published data file.
PRIVATE_SHAPES = (
    ("a key (32 or more hex characters)", re.compile(r"\b[0-9a-fA-F]{32,}\b")),
    (
        "a key (32 or more base64 characters)",
        re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/=]{32,}(?![A-Za-z0-9+/=])"),
    ),
    ("an email address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    (
        "a phone number",
        re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?!\d)"),
    ),
    (
        "a street address",
        re.compile(
            r"\b\d{1,5}\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*\s+"
            r"(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Ln|Lane|Way|"
            r"Ct|Court|Pl|Place)\b"
        ),
    ),
    ("a path under /Users/", re.compile(r"/Users/")),
)
# A work's title may read like a street address ("21 Jump Street"); these keys skip that pattern.
TITLE_KEYS = {"title", "name", "album", "artist", "track", "label"}

# Plain-text component markers, as handoff drafts write them ("STEPS:", "FIGURE: path", ...).
# A marker starts a block that runs to the next blank line; the second group only
# ever follows one of the first.
MARKER = re.compile(r"([A-Z][A-Z-]*[A-Z]):\s*(.*)$")
MARKER_BLOCKS = (
    "STEPS",
    "EXCERPT",
    "DEMO",
    "STATS",
    "FIGURE",
    "TABLE",
    "BUILT-WITH",
    "LINKS",
    "PAPERS",
    "AUDIO-PAIR",
    "AUDIO-GRID",
)
# The rows a BUILT-WITH: block takes, in the order they are shown; "papers" is also where a
# PAPERS: block in the same section is drawn.
BUILT_WITH_ROWS = (
    "code",
    "languages and frameworks",
    "data",
    "compute",
    "papers",
    "attribution",
    "made with",
)
MARKER_FIELDS = (
    "CAPTION",
    "BEHAVIOUR",
    "DEMO-CAPTION",
    "ATTRIBUTION",
    "AUDIO-NOTE",
    "ALT",
    "OVERLAY",
)
MARKER_BLOCK_FIELDS = {  # the field lines each marker block takes; the others take none
    "EXCERPT": {"CAPTION"},
    "FIGURE": {"CAPTION", "ALT", "OVERLAY"},
    "AUDIO-PAIR": {"CAPTION"},
    "DEMO": {"BEHAVIOUR", "DEMO-CAPTION", "ATTRIBUTION"},
    "AUDIO-GRID": {"BEHAVIOUR", "AUDIO-NOTE", "ATTRIBUTION", "CAPTION"},
}
# Cells in one row of the table-like blocks, as (fewest, most) when the last cell is optional.
STEP_CELLS = 2  # N. title | text
STAT_CELLS = (2, 3)  # value | label [| note]
BUILT_WITH_CELLS = (2, 3)  # label | text [| https://link]
LINK_CELLS = 2  # label | https://...
PAPER_CELLS = (4, 5)  # arXiv id | authors | year | title [| note]
CLIP_CELLS = (2, 3)  # file | label [| tags]
GRID_COLUMN_CELLS = 3  # system | label | real or synthetic
TABLE_MIN_ROWS = 2  # a header row and at least one row
AUDIO_CLIPS = 2  # ::: audio: one real clip and one synthetic
DEMO_FILES = 2  # ::: demo: a .json and a .js
ATTRIBUTION_WHEN_PARTS = 3  # source | credit | https://link


# The data register (content/lately/<feed>.md -> lately/<feed>/)
DATA_FEEDS = ("fantasy", "watching", "listening", "eating", "lifting")
DATA_REQUIRED = ("register", "feed", "title", "source")
# Every page has these two groups ("# What's happening", "# Why"), in this order; each
# ## section sits in one. Cards in Why are questions and show "not enough data yet" with
# n and min_n; sections in What's happening are hidden until they have data.
DATA_GROUPS = ("What's happening", "Why")
DATA_GROUP_IDS = {"What's happening": "whats-happening", "Why": "why"}
# Blocks of the feed itself (not the analysis) that js/lately.js draws into a FEED: slot.
FEED_BLOCKS = (
    "fantasy.lineup",
    "fantasy.survival",
    "fantasy.carry",
    "watching.hours",
    "watching.rankings",
    "watching.tiers",
    "listening.recent",
    "eating.recent",
    "lifting.lifts",
    "lifting.training",
    "lifting.body_weight",
)
# Each page credits its source by name and link; these four require it.
DATA_ATTRIBUTION = {
    "watching": "Simkl",
    "listening": "ListenBrainz",
    "eating": "Beli",
    "lifting": "Hevy",
}
SHORT_WORDS = 2  # a data-page section's short: name, the reading bar's segment label
# Statistics in the analysis schema that no page shows, as {path: reason}. Every other
# statistic must be on exactly one page. The pages hold the cards that have data or a dated
# arrival and answer something no other card does; the pipeline keeps computing these.
DATA_LEFT_OUT = {
    "fantasy.teams[].record_vs_median": "the quadrant's all-play share says it",
    "fantasy.teams[].margins": "week-by-week results are in the lineup grid",
    "fantasy.teams[].position_share": "no question of its own",
    "fantasy.teams[].start_sit": "no question of its own",
    "fantasy.teams[].consistency": "no question of its own",
    "grading.playoff_odds[].odds_over_time": "the playoff-odds card shows the current odds",
    "watching.hours_by_month": "no question of its own",
    "watching.release_decades": "the S-by-decade bars under the taste profile say it",
    "watching.runtime": "no question of its own",
    "watching.countries.show": "no question of its own",
    "watching.countries.film": "no question of its own",
    "watching.countries.anime": "no question of its own",
    "watching.tier_distribution.*": "the tier board shows every tiered title",
    "watching.tier_genres_decades": "drawn as the tier board's row summaries",
    "watching.tier_model": "the taste profile's accuracy says it",
    "watching.language": "too few non-English films to answer",
    "watching.critics_vs_audience": "not available from the source",
    "watching.taste_drift": "no dated arrival",
    "watching.first_episode_drops": "completion answers it",
    "watching.pace": "no question of its own",
    "watching.pace_vs_tier": "no dated arrival",
    "watching.tier_completion_pace": "completion answers it",
    "watching.backlog": "no dated arrival",
    "listening.discovery": "dig back or keep up answers it",
    "listening.comebacks": "no question of its own",
    "listening.heatmap": "plays by weekday and hour says it (its n still dates the archive)",
    "listening.first_repeat": "no dated arrival",
    "listening.album_listener": "not available from the source",
    "lifting.progress.*": "the strength index's per-lift list says it",
    "lifting.retention.*": "the strength index's per-lift list says it",
    "lifting.lag_check": "no dated arrival",
    "lifting.volume_lag": "no question of its own",
    "lifting.consistency": "no question of its own",
    "cross.rhythm.restaurants": "no question of its own",
    "eating.contrarian": "not available from the source",
    "eating.rerank_drift": "replaced on the page by safe_bet (2026-10-18)",
}
SCHEMA_PATH = "data/lately.schema.json"


@dataclass(frozen=True)
class SiteContext:
    """What a page needs from the rest of its build: the tracklist, whose first `listed`
    entries are the main page's tracks, and the pages built alongside it by track number."""

    tracklist: list[tuple[int, str, str, str]]
    listed: int
    pages_here: dict[int, dict]


class ContentError(Exception):
    pass


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def new_tab(url: str) -> str:
    """Attributes for a link: one to another site opens in a new tab with rel="noopener";
    a link within the site (relative, #anchor, mailto:, or this site's own URL) stays put."""
    return (
        ' target="_blank" rel="noopener"'
        if re.match(r"https?://", url) and not url.startswith(SITE)
        else ""
    )


# ---------- reading content files ----------


def read_page(path: Path) -> dict:
    meta, body = _read_front_matter(path)
    _check_front_matter(meta, path.name)
    meta["ready"] = meta["ready"] == "true"
    meta["track"] = meta["track"].zfill(2)
    meta["source"] = path
    meta["assets"] = path.parent / meta["slug"]
    if meta.get("live"):  # {field:kind} placeholders read from a results file in the asset folder
        body = fill_live_lines(body, meta["assets"] / meta["live"], path.name)
    meta["sections"] = parse_sections(body, path.name)
    if meta.get("part"):
        meta["part_label"], meta["part_other"] = _parse_part(meta["part"], path.name)
    if meta["register"] == "progress":
        check_progress(meta, path.name)
    return meta


def _read_front_matter(path: Path) -> tuple[dict, str]:
    """(front matter as strings, body) of a content file."""
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ContentError(f"{path.name}: no front matter")
    meta = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, sep, v = line.partition(":")
        if not sep:
            raise ContentError(f"{path.name}: bad front matter line {line!r}")
        meta[k.strip()] = v.strip()
    return meta, m.group(2)


def _check_front_matter(meta: dict, name: str) -> None:
    if meta.get("register") not in REGISTERS:
        raise ContentError(f"{name}: register must be album, plain or progress")
    missing = [k for k in REQUIRED + REQUIRED_BY_REGISTER[meta["register"]] if not meta.get(k)]
    if missing:
        raise ContentError(f"{name}: front matter is missing {', '.join(missing)}")
    if meta["ready"] not in ("true", "false"):
        raise ContentError(f"{name}: ready must be true or false")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", meta["slug"]):
        raise ContentError(f"{name}: slug must be lowercase words joined by hyphens")
    if meta.get("when") and ("—" in meta["when"] or not re.fullmatch(r"[a-z0-9 ,]+", meta["when"])):
        raise ContentError(
            f"{name}: when: is the months in words, lowercase, e.g. 'aug 2026 to present' or "
            f"'2025, rebuilt 2026'"
        )


def _parse_part(part: str, name: str) -> tuple[str, str]:
    """(label, other part's track number) from "part one · 2014–15 | 12", for a page in a
    two-part story."""
    label, sep, other = (x.strip() for x in part.partition("|"))
    if not (label and sep and re.fullmatch(r"\d+", other)):
        raise ContentError(f"{name}: part must be 'label | number of the other part'")
    return label, other.zfill(2)


def check_progress(meta: dict, name: str) -> None:
    """Front matter and section order for the progress register."""
    meta["as_of_date"] = parse_date(meta["as_of"], f"{name}: as_of", month_only=False)
    if meta.get("link"):
        label, sep, url = meta["link"].partition("|")
        if not sep or not label.strip() or not re.fullmatch(r"https://\S+", url.strip()):
            raise ContentError(f"{name}: link must be 'label | https://...'")
        meta["link_label"], meta["link_url"] = label.strip(), url.strip()
    titles = [s["title"] for s in meta["sections"]]
    expected = [t for t in PROGRESS_SECTIONS if t in titles or t not in PROGRESS_OPTIONAL]
    if titles != expected:
        raise ContentError(
            f"{name}: progress sections must be, in order: "
            + ", ".join(
                t + (" (optional)" if t in PROGRESS_OPTIONAL else "") for t in PROGRESS_SECTIONS
            )
            + f"; found: {', '.join(titles)}"
        )


def parse_date(s: str, what: str, *, month_only: bool = True) -> tuple[str, str]:
    """(datetime attribute, display text) for YYYY-MM-DD, or YYYY-MM when month_only is allowed."""
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", s)
    if not m or (m.group(3) is None and not month_only):
        raise ContentError(
            f"{what} must be YYYY-MM-DD" + (" or YYYY-MM" if month_only else "") + f", not {s!r}"
        )
    y, mo = int(m.group(1)), int(m.group(2))
    if not 1 <= mo <= len(MONTHS):
        raise ContentError(f"{what}: no month {mo}")
    if m.group(3) is None:
        return s, f"{MONTHS[mo - 1]} {y}"
    try:
        datetime.date(y, mo, int(m.group(3)))
    except ValueError as e:
        raise ContentError(f"{what}: {s} is not a date") from e
    return s, f"{int(m.group(3))} {MONTHS[mo - 1]} {y}"


def parse_sections(body: str, name: str) -> list[dict]:
    sections, cur = [], None
    for line in body.splitlines():
        h = re.match(r"## (.+?)(?:\s+\{#([a-z0-9-]+)\})?\s*$", line)
        if h:
            title = h.group(1).strip()
            cur = {"title": title, "id": h.group(2) or slugify(title), "lines": []}
            sections.append(cur)
            continue
        if cur is None and line.strip():
            raise ContentError(f"{name}: text before the first ## section")
        if cur is not None:
            cur["lines"].append(line)
    if not sections:
        raise ContentError(f"{name}: no sections")
    ids = [s["id"] for s in sections]
    if len(set(ids)) != len(ids):
        raise ContentError(f"{name}: two sections share an id")
    return sections


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ---------- the data register ----------


def _schema_node(schema: dict, node: dict) -> dict:
    while "$ref" in node:
        node = schema["$defs"][node["$ref"].split("/")[-1]]
    return node


# A statistic: analysis_stat, or one of its fixed-shape variants (analysis_stat_quadrant...),
# which carry the same required fields.
STAT_FIELDS = {"status", "n", "min_n", "as_of", "how"}


def _is_stat(node: dict) -> bool:
    return isinstance(node.get("properties"), dict) and set(node["properties"]) >= STAT_FIELDS


def stat_paths(schema: dict, pattern: str | None = None) -> list[str]:
    """Every statistic under analysis, as paths such as fantasy.teams[].playoff_odds,
    lifting.progress.* (a map keyed by the data) or watching.completion.show. With a
    pattern, only the ones it names: "teams[]" steps into a list, and "*" takes a map's
    keys or every statistic among fixed properties. KeyError if it names nothing."""
    steps = (
        None
        if pattern is None
        else [
            x
            for part in pattern.split(".")
            for x in ([part[:-2], "[]"] if part.endswith("[]") else [part])
        ]
    )
    walk = _StatWalk(schema)
    walk.node(schema["properties"]["analysis"], [], steps)
    return walk.paths


class _StatWalk:
    """The schema walk behind stat_paths(): steps is None to take every statistic, or the
    pattern's remaining steps."""

    def __init__(self, schema: dict) -> None:
        self.schema = schema
        self.paths: list[str] = []

    def node(self, node: dict, path: list[str], steps: list[str] | None) -> None:
        node = _schema_node(self.schema, node)
        if _is_stat(node):
            if steps:
                raise KeyError(".".join(path))
            self.paths.append(".".join(path))
        elif node.get("type") == "array":
            if steps is not None and (not steps or steps[0] != "[]"):
                raise KeyError(".".join(path) + " is a list; write it with []")
            items_path = path[:-1] + [path[-1] + "[]"]
            self.node(node["items"], items_path, None if steps is None else steps[1:])
        elif steps is None:
            self._every_property(node, path)
        else:
            self._named_property(node, path, steps)

    def _every_property(self, node: dict, path: list[str]) -> None:
        for k, v in node.get("properties", {}).items():
            self.node(v, path + [k], None)
        extra = node.get("additionalProperties")
        if isinstance(extra, dict):
            self.node(extra, path + ["*"], None)

    def _named_property(self, node: dict, path: list[str], steps: list[str]) -> None:
        if not steps:
            raise KeyError(".".join(path) or "analysis")
        props, extra = node.get("properties", {}), node.get("additionalProperties")
        step, rest = steps[0], steps[1:]
        if step == "*" and isinstance(extra, dict):
            self.node(extra, path + ["*"], rest)
        elif step == "*":
            for k, v in props.items():
                self.node(v, path + [k], rest)
        elif step in props:
            self.node(props[step], path + [step], rest)
        else:
            raise KeyError(".".join(path + [step]))


def read_data_page(path: Path, schema: dict) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ContentError(f"{path.name}: no front matter")
    meta = {}
    for line in m.group(1).splitlines():
        if line.strip():
            k, sep, v = line.partition(":")
            if not sep:
                raise ContentError(f"{path.name}: bad front matter line {line!r}")
            meta[k.strip()] = v.strip()
    _check_data_front_matter(meta, path)
    meta["sources"] = _parse_sources(meta, path.name)
    meta["source_file"] = path
    # Shaped like a track page's front matter, so render() and write_pages() take it: always
    # ready, written to lately/<feed>/, no asset folder (so no preview card), the track number
    # from the main page's panel (set by read_data_pages()).
    meta["ready"] = True
    meta["slug"] = meta["feed"]
    meta["assets"] = path.parent / meta["feed"]
    meta["status_label"] = "live · updated daily"
    if meta.get("attribution_when"):
        meta["attribution_when"] = _parse_attribution_when(meta["attribution_when"], path.name)
    if meta.get("attributions_when"):
        meta["attributions_when"] = _parse_attributions_when(
            meta["attributions_when"], schema, path.name
        )
    meta["groups"] = parse_data_body(m.group(2), path.name)
    meta["sections"] = [s for g in meta["groups"] for s in g["sections"]]
    meta["stats"] = []
    for sec in meta["sections"]:
        _read_data_section(sec, schema, path.name)
        meta["stats"] += [leaf for leaves in sec["stats"] for leaf in leaves]
    check_aliases(meta)
    return meta


def _check_data_front_matter(meta: dict, path: Path) -> None:
    missing = [k for k in DATA_REQUIRED if not meta.get(k)]
    if missing:
        raise ContentError(f"{path.name}: front matter is missing {', '.join(missing)}")
    if meta["register"] != "data":
        raise ContentError(f"{path.name}: content/lately/ pages use register: data")
    if meta["feed"] not in DATA_FEEDS or path.stem != meta["feed"]:
        raise ContentError(
            f"{path.name}: feed must be one of {', '.join(DATA_FEEDS)} and match the file name"
        )


def _parse_sources(meta: dict, name: str) -> list[tuple[str, str]]:
    """[(name, url)] from "source: Name | https://..., Name | https://..."; the feed's
    required credit must be among them."""
    sources = []
    for part in meta["source"].split(","):
        source, sep, url = part.partition("|")
        if not sep or not source.strip() or not re.fullmatch(r"https://\S+", url.strip()):
            raise ContentError(f"{name}: source must be 'Name | https://...', comma-separated")
        sources.append((source.strip(), url.strip()))
    need = DATA_ATTRIBUTION.get(meta["feed"])
    if need and need not in [n for n, _ in sources]:
        raise ContentError(f"{name}: the {meta['feed']} page must credit {need}")
    return sources


def _parse_attribution_when(value: str, name: str) -> tuple[str, ...]:
    """(source, credit, url) from "yahoo | Fantasy data provided by Yahoo Fantasy | https://...":
    a credit line shown only when that source is in analysis.meta.sources_included."""
    parts = [x.strip() for x in value.split("|")]
    if (
        len(parts) != ATTRIBUTION_WHEN_PARTS
        or not all(parts)
        or not re.fullmatch(r"[a-z]+", parts[0])
        or not re.fullmatch(r"https://\S+", parts[2])
    ):
        raise ContentError(f"{name}: attribution_when must be 'source | text | https://...'")
    return tuple(parts)


def _parse_attributions_when(value: str, schema: dict, name: str) -> list[str]:
    """The statistics in "watching.by_director, watching.crowd_agreement": the credits in
    analysis.meta.attributions are printed in the footer while any of them is ok."""
    paths = [x.strip() for x in value.split(",") if x.strip()]
    for pth in paths:
        try:
            stat_paths(schema, pth)
        except KeyError as e:
            raise ContentError(
                f"{name}: attributions_when: {pth} is not a statistic in {SCHEMA_PATH} "
                f"({e.args[0]})"
            ) from e
    return paths


def _read_data_section(sec: dict, schema: dict, name: str) -> None:
    """Reads a data-page section's marker lines into sec: its statistics and feed blocks
    (slots), notes, aliases, source, primary statistic (how), and short name."""
    sec.update(stats=[], slots=[], notes=[], aliases=[], source=None, how=None, short=None)
    for line in sec["lines"]:
        if not line.strip():
            continue
        marker = re.fullmatch(r"(STAT|FEED|NOTE|ALIAS|SOURCE|HOW|short):\s*(\S.*?)\s*", line)
        if not marker:
            raise ContentError(
                f"{name}: under '## {sec['title']}' only short:, STAT:, FEED:, NOTE:, "
                f"ALIAS:, SOURCE: and HOW: lines are allowed, not {line.strip()!r}"
            )
        _read_section_line(sec, marker, schema, name)
    if not sec["slots"]:
        raise ContentError(f"{name}: '## {sec['title']}' has no STAT: or FEED: line")
    if not sec["short"]:
        raise ContentError(
            f"{name}: '## {sec['title']}' lacks short: (its name in the reading bar, at "
            f"most two words)"
        )
    if sec["how"] and sec["how"][0] not in [leaf for leaves in sec["stats"] for leaf in leaves]:
        raise ContentError(
            f"{name}: HOW: {sec['how'][0]} is not one of the statistics '## {sec['title']}' shows"
        )


def _read_section_line(sec: dict, marker: re.Match[str], schema: dict, name: str) -> None:
    kind, arg = marker.group(1), marker.group(2)
    if kind in ("short", "HOW", "SOURCE") and sec[kind.lower()] is not None:
        raise ContentError(f"{name}: under '## {sec['title']}' only one {kind}: line is allowed")
    if kind == "STAT":
        leaves = _stat_leaves(arg, schema, name)
        sec["stats"].append(leaves)  # one slot per STAT: line, naming every statistic it covers
        sec["slots"].append(("stat", leaves))
    if kind == "FEED":
        sec["slots"].append(("feed", _checked_feed(arg, name)))
    if kind == "NOTE":
        sec["notes"].append(arg)
    if kind == "ALIAS":
        sec["aliases"].append(_checked_alias(arg, name))
    if kind == "short":
        sec["short"] = _checked_short(arg, name)
    if kind == "HOW":
        sec["how"] = _parse_how(arg, name)
    if kind == "SOURCE":
        # Where this section's data comes from when it isn't the page's credit (the survival
        # cards read the Apple Music library export, not ListenBrainz).
        sec["source"] = arg


def _checked_short(arg: str, name: str) -> str:
    """The section's name in the reading bar: at most two words, so the bar fits one row."""
    if len(arg.split()) > SHORT_WORDS or not re.fullmatch(r"[a-z0-9][a-z0-9' -]*", arg):
        raise ContentError(f"{name}: short: {arg!r} must be at most {SHORT_WORDS} lowercase words")
    return arg


def _parse_how(arg: str, name: str) -> tuple[str, bool]:
    """(path, is_open) for the section's primary statistic, whose "how" sentence is the one
    shown (the first listed when there is no HOW: line), and "open" to unfold it by default."""
    hp, _, flag = arg.partition(" ")
    if flag.strip() not in ("", "open"):
        raise ContentError(f"{name}: HOW: takes a statistic path and, at most, the word open")
    return (hp.strip(), flag.strip() == "open")


def _checked_alias(arg: str, name: str) -> str:
    """The id of a card this one absorbed: a deep link to it lands here."""
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", arg):
        raise ContentError(
            f"{name}: ALIAS: {arg} must be a section id (lowercase words joined by hyphens)"
        )
    return arg


def _checked_feed(arg: str, name: str) -> str:
    if arg not in FEED_BLOCKS:
        raise ContentError(
            f"{name}: FEED: {arg} is not a block js/lately.js draws ({', '.join(FEED_BLOCKS)})"
        )
    return arg


def _stat_leaves(arg: str, schema: dict, name: str) -> list[str]:
    try:
        return stat_paths(schema, arg)
    except KeyError as e:
        raise ContentError(
            f"{name}: STAT: {arg} is not a statistic in {SCHEMA_PATH} ({e.args[0]})"
        ) from e


def parse_data_body(body: str, name: str) -> list[dict]:
    """A data page's body: "# What's happening" and "# Why", each holding ## sections (a
    section may fix its id with {#id} so a retitled card keeps its deep link)."""
    groups, cur = [], None
    for line in body.splitlines():
        g = re.match(r"# (.+?)\s*$", line)
        if g:
            title = g.group(1).strip()
            if title not in DATA_GROUPS:
                raise ContentError(
                    f"{name}: groups are '# {DATA_GROUPS[0]}' and '# {DATA_GROUPS[1]}', not '# "
                    f"{title}'"
                )
            cur = {"title": title, "id": DATA_GROUP_IDS[title], "lines": []}
            groups.append(cur)
            continue
        if cur is None and line.strip():
            raise ContentError(f"{name}: text before the first # group")
        if cur is not None:
            cur["lines"].append(line)
    if [g["title"] for g in groups] != list(DATA_GROUPS):
        raise ContentError(
            f"{name}: a data page has the groups '# {DATA_GROUPS[0]}' then '# {DATA_GROUPS[1]}', "
            f"once each"
        )
    ids = set()
    for g in groups:
        g["sections"] = parse_sections("\n".join(g["lines"]), name)
        for s in g["sections"]:
            s["group"] = g["id"]
            if s["id"] in ids:
                raise ContentError(f"{name}: two sections share an id")
            ids.add(s["id"])
    return groups


def check_aliases(meta: dict) -> None:
    """An alias never repeats a section id or another alias."""
    ids = {s["id"] for s in meta["sections"]}
    seen = set()
    for s in meta["sections"]:
        for a in s["aliases"]:
            if a in ids or a in seen:
                raise ContentError(
                    f"{meta['source_file'].name}: ALIAS: {a} is already a section id or alias"
                )
            seen.add(a)


def check_data_coverage(pages: list[dict], schema: dict) -> None:
    """Every statistic is on exactly one page, or listed in DATA_LEFT_OUT."""
    seen = {}
    for meta in pages:
        for leaf in meta["stats"]:
            if leaf in seen:
                raise ContentError(f"{leaf} is on both {seen[leaf]} and {meta['feed']}")
            seen[leaf] = meta["feed"]
    for leaf in stat_paths(schema):
        if leaf in seen and leaf in DATA_LEFT_OUT:
            raise ContentError(f"{leaf} is in DATA_LEFT_OUT but {seen[leaf]} shows it")
        if leaf not in seen and leaf not in DATA_LEFT_OUT:
            raise ContentError(
                f"{leaf} is in the analysis schema but on no page; add it to a page or to "
                f"DATA_LEFT_OUT"
            )


def lately_numbers(index_html: str) -> dict[str, int]:
    """Side D's panels are tracks too: {feed: the number on its panel}."""
    return {
        feed: num
        for feed, num in re.findall(
            r'id="panel-(\w+)"[^>]*>\s*<div class="panel-head">\s*<span '
            r'class="track-no">(\d\d)</span>',
            index_html,
        )
    }


def read_data_pages(schema: dict, index_html: str) -> list[dict]:
    """The data pages, numbered from the main page's panels and checked for coverage."""
    pages = [read_data_page(p, schema) for p in sorted((ROOT / "content" / "lately").glob("*.md"))]
    check_data_coverage(pages, schema)
    numbers = lately_numbers(index_html)
    for m in pages:
        if m["feed"] not in numbers:
            raise ContentError(f"the {m['feed']} panel on the main page has no track number")
        m["track"] = m["number"] = numbers[m["feed"]]
    return pages


def ready_track_pages() -> dict[int, dict]:
    """The ready track pages' front matter, {number: meta}, for previous and next links."""
    return {
        m["track"]: m
        for m in (read_page(p) for p in sorted((ROOT / "content" / "tracks").glob("*.md")))
    }


def build_data_pages(schema: dict) -> list[dict]:
    """Writes lately/<feed>/ from content/lately/ against the committed main page and ready
    track pages (main() does the same inside the full build). Returns the pages."""
    index_html = (ROOT / "index.html").read_text(encoding="utf-8")
    tracklist = read_tracklist(index_html)
    pages = read_data_pages(schema, index_html)
    pages_here = dict(ready_track_pages(), **{m["track"]: m for m in pages})
    write_pages(ROOT / "lately", pages, SiteContext(tracklist, len(tracklist), pages_here))
    (ROOT / "lately" / ".gitignore").write_text(
        f"# Written by build.py.\n{OUT_MARK}\n", encoding="utf-8"
    )
    return pages


def render_data_page(meta: dict) -> str:
    """One data page's document against the committed main page (tests and tools)."""
    index_html = (ROOT / "index.html").read_text(encoding="utf-8")
    tracklist = read_tracklist(index_html)
    numbers = lately_numbers(index_html)
    if meta["feed"] not in numbers:
        raise ContentError(f"the {meta['feed']} panel on the main page has no track number")
    meta["track"] = meta["number"] = numbers[meta["feed"]]
    return render(meta, SiteContext(tracklist, len(tracklist), {meta["track"]: meta}))[0]


# ---------- Markdown subset ----------
# Paragraphs, "> " lead paragraph (or a page's opening paragraph if bold throughout), "- " lists,
# **bold**, *italic*, `code`, [text](https://...), component blocks fenced by
# "::: name args" ... ":::", and the plain-text markers above.

# Track pages a [text](track:NN) link may point at from the page being rendered:
# {number: href}, set by render() with the same rule as previous and next.
TRACK_LINKS = {}


def page_folder(meta: dict) -> str:
    return "lately" if meta.get("register") == "data" else "tracks"


def href_to(frm: dict, to: dict) -> str:
    """The relative link from one built page to another: both sit two levels deep, in
    tracks/<slug>/ or lately/<feed>/."""
    if page_folder(frm) == page_folder(to):
        return f"../{to['slug']}/"
    return f"../../{page_folder(to)}/{to['slug']}/"


def hoist_style_attributes(svg: str) -> tuple[str, str]:
    """The svg with every style attribute replaced by data-s="n", and the rules that put the
    same declarations back on those elements; equal declarations share one number."""
    numbers: dict[str, int] = {}

    def swap(m: re.Match[str]) -> str:
        n = numbers.setdefault(m.group(1).strip(), len(numbers) + 1)
        return f' data-s="{n}"'

    svg = re.sub(r'\sstyle="([^"]*)"', swap, svg)
    rules = "\n".join(f'.tp-chart-svg [data-s="{n}"] {{{d}}}' for d, n in numbers.items())
    return svg, rules


def scope_css(rules: str, fig_id: str) -> str:
    """The rules of an inlined SVG, each selector scoped to that svg's id (".tp-chart-svg" at
    the start of a selector means the svg itself)."""
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", rules):
        scoped = []
        for part in sel.split(","):
            part = part.strip()
            if part.startswith(".tp-chart-svg"):
                part = f"#{fig_id}" + part[len(".tp-chart-svg") :]
            else:
                part = f"#{fig_id} {part}"
            scoped.append(part)
        out.append(f"{', '.join(scoped)} {{{body.strip()}}}")
    return "\n".join(out)


def inline(s: str) -> str:
    out, last = [], 0
    for m in re.finditer(r"\[([^\]]+)\]\(([^)\s]+)\)", s):
        out.append(inline_text(s[last : m.start()]))
        url = m.group(2)
        last = m.end()
        track = re.fullmatch(r"track:(\d+)", url)
        if track:
            # Another track's page: a link only when that page is linkable from this one,
            # otherwise the text alone.
            href = TRACK_LINKS.get(track.group(1).zfill(2))
            out.append(
                f'<a href="{href}">{inline_text(m.group(1))}</a>'
                if href
                else inline_text(m.group(1))
            )
            continue
        if not re.match(r"(https://|mailto:|#|\.\./)", url):
            raise ContentError(f"link {url!r} must be https://, mailto:, #anchor or relative")
        out.append(f'<a href="{esc(url)}"{new_tab(url)}>{inline_text(m.group(1))}</a>')
    out.append(inline_text(s[last:]))
    return "".join(out)


def inline_text(s: str) -> str:
    s = esc(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)


def bar_fill_position(value: float, zero: float, span: float) -> str:
    """A bar's data-width (and data-left when the list has a zero line) as attributes, in
    percent of the track; js/track.js applies them, as the page's policy allows no style
    attributes. A negative bar grows left from the zero line."""
    width = abs(value) / span * 100
    if zero == 0:
        return f'data-width="{width:.1f}"'
    left = zero - width if value < 0 else zero
    return f'data-left="{left:.1f}" data-width="{width:.1f}"'


def words(s: str) -> int:
    return len(re.findall(r"[\w’'–-]+", re.sub(r"<[^>]+>", " ", s)))


def has_cells(row: list[str], cells: tuple[int, int]) -> bool:
    fewest, most = cells
    return fewest <= len(row) <= most


def cell_at(row: list[str], index: int) -> str:
    """The row's cell at index, or "" when the row is shorter."""
    return row[index] if index < len(row) else ""


def stat_row(cells: list[tuple[str, str, str]]) -> str:
    """The stat tiles of a track page, (value, label, note) each, in the shared .stats component."""
    items = "".join(
        f'<div class="stat"><div class="stat-label">{inline(label)}</div><div '
        f'class="stat-value">{inline(value)}</div>'
        + (f'<div class="stat-note">{inline(note)}</div>' if note else "")
        + "</div>"
        for value, label, note in cells
    )
    return f'<div class="stats stats--row">{items}</div>'


@dataclass(frozen=True)
class MarkerBlock:
    """A marker block as its renderer takes it: "KIND: arg", its row lines and their cells,
    its field lines (CAPTION: and the like), and the caption and notes drawn from those."""

    source_name: str
    kind: str
    arg: str
    rows: list[str]
    cells: list[list[str]]
    fields: dict[str, str]
    caption_html: str
    notes_html: str

    def need(self, ok: object, what: str) -> None:
        if not ok:
            raise ContentError(f"{self.source_name}: {self.kind}: {what}")


def _marker_rows_and_fields(lines: list[str], kind: str, name: str) -> tuple[list[str], dict]:
    """(row lines, {field: value}) of a marker block's lines after its first."""
    rows, fields = [], {}
    for line in lines:
        m = MARKER.match(line)
        marker = m.group(1) if m else None
        if marker in MARKER_FIELDS:
            if marker in fields:
                raise ContentError(f"{name}: two {marker}: lines in one {kind}: block")
            fields[marker] = m.group(2).strip()
            continue
        if marker in MARKER_BLOCKS:
            raise ContentError(f"{name}: {marker}: needs a blank line before it")
        if kind != "EXCERPT" and fields:
            raise ContentError(f"{name}: {kind}: has text after its {', '.join(fields)} line")
        rows.append(line)
    extra = set(fields) - MARKER_BLOCK_FIELDS.get(kind, set())
    if extra:
        raise ContentError(f"{name}: {kind}: does not take {', '.join(sorted(extra))}:")
    return rows, fields


@dataclass(frozen=True)
class ComponentBlock:
    """A ::: component as its renderer takes it: the words after its name, its row lines and
    their cells, and its caption:, description: and alt: lines."""

    args: str
    rows: list[str]
    cells: list[list[str]]
    fields: dict[str, list[str]]
    caption: str | None


def _component_fields_and_rows(body: list[str], name: str) -> tuple[dict, list[str]]:
    """({field: [values]}, row lines) of a ::: component's body. A code component keeps every
    line, blank ones included, and takes only caption:."""
    fields, rows = {}, []
    for line in body:
        if name == "code":
            if line.startswith("caption:"):
                fields["caption"] = [line[8:].strip()]
            else:
                rows.append(line)
            continue
        m = re.match(r"(caption|description|alt):\s*(.*)$", line)
        if m:
            fields.setdefault(m.group(1), []).append(m.group(2))
        elif line.strip():
            rows.append(line)
    return fields, rows


def _grid_columns(cols_path: Path, name: str) -> list[list[str]]:
    """[system, label, real or synthetic] per line of an audio grid's grid-columns.txt."""
    if not cols_path.is_file():
        raise ContentError(f"{name}: AUDIO-GRID: needs {cols_path.relative_to(ROOT)}")
    cols = [
        [x.strip() for x in line.split("|")]
        for line in cols_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not all(len(c) == GRID_COLUMN_CELLS and c[2] in ("real", "synthetic") for c in cols):
        raise ContentError(
            f"{name}: grid-columns.txt lines are 'system | label | real or synthetic'"
        )
    return cols


def _grid_cell(sentence: str, label: str, tags: list[str], src: str) -> str:
    kinds = _tag_spans(tags)
    return (
        f'<td><span class="tp-grid-col" aria-hidden="true">{esc(label)}</span>'
        f'<audio controls preload="none" src="{esc(src)}" '
        f'aria-label="{esc(", ".join([f"Sentence {sentence}", label] + tags))}"></audio>'
        + (f'<span class="tp-clip-tags">{kinds}</span>' if kinds else "")
        + "</td>"
    )


def _tag_spans(tags: list[str]) -> str:
    """A clip's tags: "synthetic" in the clip-kind face, the rest as plain tags."""
    return "".join(
        f'<span class="tp-clip-kind">{esc(t)}</span>'
        if t == "synthetic"
        else f'<span class="tp-tag">{esc(t)}</span>'
        for t in tags
    )


def _is_paragraph_line(line: str) -> bool:
    """Whether a section line continues a paragraph rather than starting another block."""
    return bool(line.strip()) and not (
        line.startswith((":::", "- ", "HELD:", "DIAGRAM:")) or MARKER.match(line)
    )


class Page:
    """Renders one page's body and keeps what the page head needs."""

    def __init__(self, meta: dict) -> None:
        self.meta = meta
        self.figures = 0
        self.scripts = []  # page-only scripts (demo slots)
        self.styles = []  # page-only stylesheets (demo.css next to demo.js)
        self.copies = []  # asset files to copy next to the page, or (css text, name) to write
        self.css = []  # rules hoisted out of inlined SVGs, written as figures.css
        self.held = 0  # HELD: notes (content waiting on a collaborator); a ready page may have none

    def asset(self, name: str, *, inline_svg: bool = False, copy: bool = True) -> str:
        """A file in the page's asset folder. Marker drafts name it as <slug>/path."""
        if name.startswith(self.meta["slug"] + "/"):
            name = name[len(self.meta["slug"]) + 1 :]
        if name.startswith(("/", ".")) or ".." in name.split("/") or "\\" in name:
            raise ContentError(f"asset {name!r} must be a path inside the page's folder")
        path = self.meta["assets"] / name
        if not path.is_file():
            raise ContentError(
                f"{self.meta['source'].name}: missing asset {path.relative_to(ROOT)}"
            )
        if inline_svg:
            svg = path.read_text(encoding="utf-8")
            svg = re.sub(r"<\?xml[^>]*\?>\s*|<!DOCTYPE[^>]*>\s*", "", svg).strip()
            if not svg.startswith("<svg") or re.search(r"<script|\son\w+=", svg, re.I):
                raise ContentError(f"{name}: must be a plain <svg> with no scripts")
            return svg
        if copy and name not in [c[1] for c in self.copies]:
            self.copies.append((path, name))
        return name

    def blocks(self, lines: list[str], *, first: bool = False) -> list[tuple[str, int, str]]:
        """Returns [(html, words, kind)] for one section; kind marks figures for the play
        control."""
        out, para, i = [], [], 0

        def flush() -> None:
            if para:
                out.append(self._paragraph(para, may_lead=first and not out))
                para.clear()

        while i < len(lines):
            if _is_paragraph_line(lines[i]):
                para.append(lines[i])
                i += 1
                continue
            flush()
            block, i = self._block_at(lines, i)
            if block:
                out.append(block)
        flush()
        return out

    def _paragraph(self, para: list[str], *, may_lead: bool) -> tuple[str, int, str]:
        """Held text inside a paragraph is flagged from HELD: to the paragraph's end. A "> "
        paragraph is the lead, and so is a bold-only one when may_lead."""
        text = " ".join(line.strip() for line in para)
        if " HELD:" in text:
            before, _, held = text.partition(" HELD:")
            self.held += 1
            return f"<p>{inline(before)} {self.held_note(held, 'span')}</p>", words(text), "text"
        bold = may_lead and re.fullmatch(r"\*\*([^*]+)\*\*", text)
        if text.startswith("> ") or bold:
            lead = bold.group(1) if bold else text[2:]
            return f'<p class="tp-lead">{inline(lead)}</p>', words(text), "text"
        return f"<p>{inline(text)}</p>", words(text), "text"

    def _block_at(self, lines: list[str], i: int) -> tuple[tuple[str, int, str] | None, int]:
        """(block, index after it) for the non-paragraph line at i; a blank line is no block."""
        line = lines[i]
        if not line.strip():
            return None, i + 1
        if line.startswith(":::"):
            return self._component_at(lines, i)
        if line.startswith("- "):
            return self._list_at(lines, i)
        if line.startswith("HELD:"):
            self.held += 1
            held_html = f'<p class="tp-held">{self.held_note(line[5:], "span")}</p>'
            return (held_html, words(line), "text"), i + 1
        if line.startswith("DIAGRAM:"):
            raise ContentError(
                f"{self.meta['source'].name}: a DIAGRAM: line must be replaced by a ::: figure "
                f"block"
            )
        end = i
        while end < len(lines) and lines[end].strip():
            end += 1
        return self.marker(lines[i:end]), end

    def _component_at(self, lines: list[str], i: int) -> tuple[tuple[str, int, str], int]:
        head = lines[i][3:].strip()
        end = i + 1
        while end < len(lines) and lines[end].strip() != ":::":
            end += 1
        if end == len(lines):
            raise ContentError(f"{self.meta['source'].name}: unclosed ::: {head}")
        return self.component(head, lines[i + 1 : end]), end + 1

    @staticmethod
    def _list_at(lines: list[str], i: int) -> tuple[tuple[str, int, str], int]:
        items = []
        while i < len(lines) and (
            lines[i].startswith("- ") or (lines[i].startswith("  ") and items)
        ):
            if lines[i].startswith("- "):
                items.append(lines[i][2:].strip())
            else:
                items[-1] += " " + lines[i].strip()
            i += 1
        lis = "".join(f"<li>{inline(t)}</li>" for t in items)
        return (f"<ul>{lis}</ul>", sum(words(t) for t in items), "text"), i

    @staticmethod
    def held_note(text: str, tag: str) -> str:
        return (
            f'<{tag} class="tp-held-note"><span class="tp-held-flag">held: needs a collaborator\'s '
            f"agreement</span> "
            f"{inline(text.strip())}</{tag}>"
        )

    def log(self, lines: list[str]) -> list[tuple[str, int, str]]:
        """A progress page's ## log: 'YYYY-MM-DD | text' or 'YYYY-MM | text' per line, in file
        order."""
        name = self.meta["source"].name
        items, n = "", 0
        for line in lines:
            if not line.strip():
                continue
            m = re.fullmatch(r"(\d{4}-\d{2}(?:-\d{2})?) \| (\S.*)", line.strip())
            if not m:
                raise ContentError(
                    f"{name}: log lines are 'YYYY-MM-DD | text' or 'YYYY-MM | text', not "
                    f"{line.strip()!r}"
                )
            iso, shown = parse_date(m.group(1), f"{name}: log date")
            items += (
                f'<li class="tp-log-item"><time class="tp-log-date" '
                f'datetime="{iso}">{shown}</time><span '
                f'class="tp-log-text">{inline(m.group(2))}</span></li>'
            )
            n += words(m.group(2))
        if not items:
            raise ContentError(f"{name}: ## log has no entries")
        return [(f'<ol class="tp-log">{items}</ol>', n, "text")]

    def caption(self, text: str) -> str:
        self.figures += 1
        return f'<figcaption class="tp-caption">fig. {self.figures} · {inline(text)}</figcaption>'

    @staticmethod
    def given_caption(text: str) -> str:
        """A caption written in full by the draft, numbering included."""
        return f'<figcaption class="tp-caption">{inline(text)}</figcaption>' if text else ""

    def marker(self, group: list[str]) -> tuple[str, int, str]:
        name = self.meta["source"].name
        head = MARKER.match(group[0])
        kind, arg = head.group(1), head.group(2).strip()
        if kind not in MARKER_BLOCKS:
            where = (
                "must follow a component marker"
                if kind in MARKER_FIELDS
                else "is not a known marker"
            )
            raise ContentError(f"{name}: {kind}: {where}")
        rows, fields = _marker_rows_and_fields(group[1:], kind, name)
        block = MarkerBlock(
            source_name=name,
            kind=kind,
            arg=arg,
            rows=rows,
            cells=[[c.strip() for c in r.split("|")] for r in rows],
            fields=fields,
            caption_html=self.given_caption(fields.get("CAPTION")),
            notes_html="".join(
                f'<p class="tp-{cls}">{inline(fields[f])}</p>'
                for f, cls in (("AUDIO-NOTE", "note"), ("ATTRIBUTION", "attribution"))
                if fields.get(f)
            ),
        )
        renderers = {
            "STEPS": self._steps_block,
            "STATS": self._stats_block,
            "BUILT-WITH": self._built_with_block,
            "LINKS": self._links_block,
            "PAPERS": self._papers_block,
            "TABLE": self._table_block,
            "EXCERPT": self._excerpt_block,
            "FIGURE": self._figure_block,
            "DEMO": self._demo_block,
            "AUDIO-PAIR": self._audio_pair_block,
            "AUDIO-GRID": self._audio_grid_block,
        }
        if kind not in renderers:
            raise ContentError(f"{name}: {kind}: has no renderer")  # MARKER_BLOCKS is complete
        return renderers[kind](block)

    @staticmethod
    def _steps_block(block: MarkerBlock) -> tuple[str, int, str]:
        items = ""
        for c in block.cells:
            m = re.match(r"(\d+)\.\s+(.*)$", c[0])
            block.need(m and len(c) == STEP_CELLS, "rows are 'N. title | text'")
            items += (
                f'<div class="tp-step"><div class="tp-step-no">step {m.group(1)}</div>'
                f'<div class="tp-step-title">{inline(m.group(2))}</div><div '
                f'class="tp-step-text">{inline(c[1])}</div></div>'
            )
        return (
            f'<div class="tp-steps">{items}</div>',
            sum(words(" ".join(c)) for c in block.cells),
            "text",
        )

    @staticmethod
    def _stats_block(block: MarkerBlock) -> tuple[str, int, str]:
        block.need(
            block.cells and all(has_cells(c, STAT_CELLS) for c in block.cells),
            "rows are 'value | label | note'",
        )
        return (
            stat_row([(c[0], c[1], cell_at(c, 2)) for c in block.cells]),
            sum(words(" ".join(c)) for c in block.cells),
            "text",
        )

    @staticmethod
    def _built_with_block(block: MarkerBlock) -> tuple[str, int, str]:
        # "Built with": a two-column grid, 'label | text [| https://link]' per row, the labels
        # fixed and in BUILT_WITH_ROWS order (code, languages and frameworks, data, compute,
        # papers, attribution, made with), each at most once; rows not given are left out.
        block.need(
            block.cells
            and all(
                has_cells(c, BUILT_WITH_CELLS) and c[0] in BUILT_WITH_ROWS and c[1]
                for c in block.cells
            ),
            "rows are 'label | text [| https://link]' with a label among "
            + ", ".join(BUILT_WITH_ROWS),
        )
        block.need(len({c[0] for c in block.cells}) == len(block.cells), "has a label twice")
        block.need(
            all(
                len(c) < max(BUILT_WITH_CELLS) or re.fullmatch(r"https://\S+", c[2])
                for c in block.cells
            ),
            "a link is https://",
        )
        order = {row: i for i, row in enumerate(BUILT_WITH_ROWS)}
        items = ""
        for c in sorted(block.cells, key=lambda c: order[c[0]]):
            text = (
                f'<a href="{esc(c[2])}"{new_tab(c[2])}>{inline_text(c[1])}</a>'
                if len(c) == max(BUILT_WITH_CELLS)
                else inline(c[1])
            )
            items += (
                f'<div class="tp-built-row '
                f'tp-built-row--{slugify(c[0])}"><dt>{esc(c[0])}</dt><dd>{text}</dd></div>'
            )
        return (
            f'<dl class="tp-built">{items}</dl>',
            sum(words(" ".join(c[:2])) for c in block.cells),
            "text",
        )

    @staticmethod
    def _links_block(block: MarkerBlock) -> tuple[str, int, str]:
        # A short list of labelled links, e.g. under the credits: 'label | https://...' per row.
        block.need(
            block.cells
            and all(
                len(c) == LINK_CELLS and c[0] and re.fullmatch(r"https://\S+", c[1])
                for c in block.cells
            ),
            "rows are 'label | https://...'",
        )
        items = "".join(
            f'<li><a href="{esc(c[1])}"{new_tab(c[1])}>{inline_text(c[0])} →</a></li>'
            for c in block.cells
        )
        return (f'<ul class="tp-links">{items}</ul>', sum(words(c[0]) for c in block.cells), "text")

    @staticmethod
    def _papers_block(block: MarkerBlock) -> tuple[str, int, str]:
        # Papers this builds on: 'arXiv id | authors | year | title [| note]' per row, the title
        # and authors as the arXiv abstract page gives them; the id links to the abstract. The
        # block sits in the "built with" section and is drawn as that grid's "papers" row.
        block.need(
            block.cells
            and all(
                has_cells(c, PAPER_CELLS)
                and re.fullmatch(r"\d{4}\.\d{4,5}", c[0])
                and c[1]
                and re.fullmatch(r"\d{4}", c[2])
                and c[3]
                for c in block.cells
            ),
            "rows are 'arXiv id | authors | year | title [| note]'",
        )
        items = ""
        for c in block.cells:
            url = f"https://arxiv.org/abs/{c[0]}"
            note = f' <span class="tp-paper-note">{inline(c[4])}</span>' if cell_at(c, 4) else ""
            items += (
                f"<li>{inline(c[1])} ({esc(c[2])}). <cite>{inline(c[3])}</cite>. "
                f'<a href="{url}"{new_tab(url)}>arXiv:{esc(c[0])}</a>.{note}</li>'
            )
        return (
            f'<ul class="tp-papers-list">{items}</ul>',
            sum(words(" ".join(c)) for c in block.cells),
            "papers",
        )

    @staticmethod
    def _table_block(block: MarkerBlock) -> tuple[str, int, str]:
        block.need(
            len(block.cells) >= TABLE_MIN_ROWS and len({len(c) for c in block.cells}) == 1,
            "needs a header row and rows with the same number of cells",
        )
        head_html = "".join(f'<th scope="col">{inline(c)}</th>' for c in block.cells[0])
        numeric = re.compile(r"^[+\u2212-]?[\d,]+(\.\d+)?%?$")

        def cell(h: str, x: str) -> str:
            num_class = ' class="num"' if numeric.match(x.strip()) else ""
            return f'<td data-label="{esc(h)}"{num_class}>{inline(x)}</td>'

        body_html = "".join(
            "<tr>"
            + f'<th scope="row">{inline(c[0])}</th>'
            + "".join(cell(block.cells[0][i], c[i]) for i in range(1, len(c)))
            + "</tr>"
            for c in block.cells[1:]
        )
        return (
            f'<div class="table table--stack" role="region" aria-label="Table: '
            f'{esc(" · ".join(block.cells[0]))}">'
            f"<table><thead><tr>{head_html}</tr></thead>"
            f"<tbody>{body_html}</tbody></table></div>",
            sum(words(" ".join(c)) for c in block.cells),
            "figure",
        )

    @staticmethod
    def _excerpt_block(block: MarkerBlock) -> tuple[str, int, str]:
        block.need(block.rows, "has no lines")
        text = "\n".join(block.rows)
        return (
            f'<figure class="tp-figure"><pre class="tp-code" '
            f'tabindex="0">{esc(text)}</pre>{block.caption_html}</figure>',
            words(text) // 2,
            "figure",
        )

    def _figure_block(self, block: MarkerBlock) -> tuple[str, int, str]:
        block.need(
            block.arg.endswith(".svg") and block.caption_html,
            "needs an .svg path and a CAPTION: line",
        )
        svg = self.asset(block.arg, inline_svg=True)  # checked as a plain SVG; published as a file
        # The text alternative is the SVG's <title>, or an ALT: line for a file without one.
        title = re.search(r"<title[^>]*>(.*?)</title>", svg, re.S)
        block.need(
            title or block.fields.get("ALT"),
            f"{block.arg} has no <title>; give its text alternative on an ALT: line",
        )
        alt = block.fields.get("ALT") or html.unescape(title.group(1).strip())
        size = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
        dims = f' width="{size.group(1)}" height="{size.group(2)}"' if size else ""
        chart = f'<div class="tp-chart" tabindex="0" role="region" aria-label="Figure: {esc(alt)}">'
        if block.fields.get("OVERLAY"):
            svg = self._overlaid_svg(block, svg, alt)
            return (
                f'<figure class="tp-figure">{chart}{svg}</div>{block.caption_html}</figure>',
                0,
                "figure",
            )
        src = self.asset(block.arg)
        return (
            f'<figure class="tp-figure">{chart}'
            f'<img src="{esc(src)}" alt="{esc(alt)}"{dims} '
            f'decoding="async"></div>{block.caption_html}</figure>',
            0,
            "figure",
        )

    def _overlaid_svg(self, block: MarkerBlock, svg: str, alt: str) -> str:
        """The figure inlined with its OVERLAY: SVG's contents drawn on top, for a correction
        to a label in a figure file that is not edited. Inlining (not publishing a file) lets
        the overlay's style hide the original label; its own <style> and shapes go in after."""
        over = self.asset(block.fields["OVERLAY"], inline_svg=True, copy=False)
        inner = re.search(r"<svg[^>]*>(.*)</svg>", over, re.S)
        block.need(inner, f"{block.fields['OVERLAY']} is not an SVG")
        body = re.sub(r"\s(width|height)=\"[^\"]*\"", "", svg[: svg.index(">") + 1], count=2)
        fig_id = f"tp-svg-{len(self.css) + 1}"
        body = re.sub(
            r"^<svg",
            f'<svg class="tp-chart-svg" id="{fig_id}" role="img" aria-label="{esc(alt)}" '
            f'focusable="false"',
            body,
            count=1,
        )
        svg = body + svg[svg.index(">") + 1 : svg.rindex("</svg>")] + inner.group(1) + "</svg>"
        # The page's policy allows no inline <style> or style attribute: the figure's and
        # the overlay's rules, and each element's style, go to the page's figures.css,
        # scoped to this svg (an element keeps a data-s number in place of its style).
        rules = "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", svg, re.S))
        svg = re.sub(r"<style[^>]*>.*?</style>", "", svg, flags=re.S)
        svg, attribute_rules = hoist_style_attributes(svg)
        svg = re.sub(r"[ \t]+\n", "\n", svg)
        self.css.append(scope_css(rules + "\n" + attribute_rules, fig_id))
        return svg

    def _demo_block(self, block: MarkerBlock) -> tuple[str, int, str]:
        files = block.arg.split()
        block.need(
            files and all(f.endswith(".json") for f in files) and not block.rows,
            "needs one or more .json paths and nothing else on its lines",
        )
        data = self.asset(files[0])
        more = " ".join(self.asset(f) for f in files[1:])
        self.scripts.append(self.asset("demo.js"))
        if (self.meta["assets"] / "demo.css").is_file():
            self.styles.append(self.asset("demo.css"))
        dcap = (
            f'<figcaption class="tp-caption">{inline(block.fields["DEMO-CAPTION"])}</figcaption>'
            if block.fields.get("DEMO-CAPTION")
            else ""
        )
        return (
            f'<figure class="tp-figure"><div class="tp-demo" data-src="{esc(data)}"'
            + (f' data-more="{esc(more)}"' if more else "")
            + ' aria-live="polite">'
            f'<p class="tp-demo-fallback">This demo needs '
            f"JavaScript.</p></div>{dcap}{block.notes_html}</figure>",
            0,
            "figure",
        )

    def _audio_pair_block(self, block: MarkerBlock) -> tuple[str, int, str]:
        block.need(
            block.cells and all(has_cells(c, CLIP_CELLS) for c in block.cells),
            "rows are 'file | label | tags'",
        )
        manifest = self.audio_manifest(block.cells[0][0])
        clips = ""
        for c in block.cells:
            f, label = self.asset(c[0]), c[1]
            tags = [t.strip() for t in cell_at(c, 2).split(",")] if cell_at(c, 2) else []
            bad = set(tags) - {"synthetic", "failed to stop"}
            block.need(not bad, f"unknown tag {', '.join(bad)}")
            if manifest is not None:
                entry = manifest.get(Path(f).name)
                block.need(entry is not None, f"{f} is not in the audio manifest")
                block.need(
                    ("synthetic" in tags) == (entry["system"] != "ground_truth")
                    and ("failed to stop" in tags) == bool(entry.get("stop_failure")),
                    f"the tags for {f} disagree with the audio manifest",
                )
            clips += self.clip(f, label, tags, label)
        return (
            f'<figure class="tp-figure"><div '
            f'class="tp-clips">{clips}</div>{block.caption_html}{block.notes_html}</figure>',
            0,
            "figure",
        )

    def _audio_grid_block(self, block: MarkerBlock) -> tuple[str, int, str]:
        block.need(block.arg.endswith(".json") and not block.rows, "needs the manifest's path")
        return (self.audio_grid(block.arg, block.caption_html, block.notes_html), 0, "figure")

    def clip(self, f: str, label: str, tags: list[str], aria: str) -> str:
        kinds = _tag_spans(tags)
        return (
            f'<div class="tp-clip"><div class="tp-clip-label">{inline(label)}</div>'
            + (f'<div class="tp-clip-tags">{kinds}</div>' if kinds else "")
            + f'<audio controls preload="none" src="{esc(f)}" '
            f'aria-label="{esc(", ".join([aria] + tags))}"></audio></div>'
        )

    def audio_manifest(self, any_clip: str) -> dict[str, dict] | None:
        """{file name: clip} from manifest.json next to the clips, if there is one. Only the
        fields the page needs are read; the manifest itself is never published."""
        path = (
            self.meta["assets"]
            / Path(
                any_clip.split("/", 1)[1]
                if any_clip.startswith(self.meta["slug"] + "/")
                else any_clip
            ).parent
            / "manifest.json"
        )
        if not path.is_file():
            return None
        return {c["file"]: c for c in json.loads(path.read_text(encoding="utf-8"))["clips"]}

    def audio_grid(self, arg: str, cap: str, notes: str) -> str:
        """Sentences as rows, systems as columns. Column labels come from grid-columns.txt
        next to the manifest: 'system | label | real or synthetic' per line, in order."""
        name = self.meta["source"].name
        rel = self.asset(arg, copy=False)
        folder = Path(rel).parent
        manifest = json.loads((self.meta["assets"] / rel).read_text(encoding="utf-8"))
        cols = _grid_columns(self.meta["assets"] / folder / "grid-columns.txt", name)
        by = {(c["sentence"], c["system"]): c for c in manifest["clips"]}
        sentences = sorted({c["sentence"] for c in manifest["clips"]})
        head = '<th scope="col"><span class="sr-only">Sentence</span></th>' + "".join(
            f'<th scope="col">{esc(c[1])}</th>' for c in cols
        )
        body = ""
        for n in sentences:
            tds = ""
            for system, label, kind in cols:
                c = by.get((n, system))
                if not c:
                    raise ContentError(
                        f"{name}: the manifest has no clip for sentence {n}, {system}"
                    )
                tags = (["synthetic"] if kind == "synthetic" else []) + (
                    ["failed to stop"] if c.get("stop_failure") else []
                )
                tds += _grid_cell(n, label, tags, self.asset(str(folder / c["file"])))
            body += f'<tr data-sentence="{n}"><th scope="row">sentence {n}</th>{tds}</tr>'
        grid = (
            f'<div class="tp-grid" role="region" aria-label="Every clip, by sentence" tabindex="0">'
            f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
        )
        return (
            f'<figure class="tp-figure tp-figure--wide tp-figure--grid">{grid}{cap}{notes}</figure>'
        )

    def component(self, head: str, body: list[str]) -> tuple[str, int, str]:
        name, _, args = head.partition(" ")
        fields, rows = _component_fields_and_rows(body, name)
        block = ComponentBlock(
            args=args,
            rows=rows,
            cells=[[c.strip() for c in r.split("|")] for r in rows],
            fields=fields,
            caption=" ".join(fields.get("caption", [])) or None,
        )
        renderers = {
            "figure": self._figure_component,
            "code": self._code_component,
            "stats": self._stats_component,
            "bars": self._bars_component,
            "steps": self._steps_component,
            "audio": self._audio_component,
            "demo": self._demo_component,
        }
        if name not in renderers:
            raise ContentError(f"unknown component ::: {name}")
        return renderers[name](block)

    def _figure_component(self, block: ComponentBlock) -> tuple[str, int, str]:
        files = block.args.split()
        if not files or not block.caption or not block.fields.get("alt"):
            raise ContentError("::: figure needs a file, a caption: and an alt: line")
        alt = " ".join(block.fields["alt"])
        svgs = []
        for k, f in enumerate(files):
            svg = self.asset(f, inline_svg=True)
            cls = (
                ("tp-svg tp-svg--wide" if k == 0 else "tp-svg tp-svg--narrow")
                if len(files) > 1
                else "tp-svg tp-svg--single"
            )
            svg = re.sub(
                r"^<svg",
                f'<svg class="{cls}" role="img" aria-label="{esc(alt)}" focusable="false"',
                svg,
                count=1,
            )
            svgs.append(svg)
        desc = block.fields.get("description")
        details = ""
        if desc:
            lis = "".join(f"<li>{inline(d)}</li>" for d in desc)
            # The text alternative stays in the DOM for screen readers, visually hidden, with no
            # control.
            details = (
                f'<div class="tp-text-alt sr-only"><p>The diagram as text</p><ol>{lis}</ol></div>'
            )
        return (
            f'<figure class="tp-figure">{"".join(svgs)}{self.caption(block.caption)}{details}'
            "</figure>",
            0,
            "figure",
        )

    def _code_component(self, block: ComponentBlock) -> tuple[str, int, str]:
        text = "\n".join(block.rows).strip("\n")
        figure = f'<pre class="tp-code" tabindex="0">{esc(text)}</pre>'
        caption = self.caption(block.caption) if block.caption else ""
        return (
            f'<figure class="tp-figure">{figure}{caption}</figure>',
            words(text) // 2,
            "figure",
        )

    @staticmethod
    def _stats_component(block: ComponentBlock) -> tuple[str, int, str]:
        return (
            stat_row([(c[1], c[0], cell_at(c, 2)) for c in block.cells]),
            sum(words(" ".join(c)) for c in block.cells),
            "text",
        )

    def _bars_component(self, block: ComponentBlock) -> tuple[str, int, str]:
        if not block.args:
            raise ContentError("::: bars needs a title")
        bars = []
        for c in block.cells:
            try:
                value = float(c[1])
            except (IndexError, ValueError) as e:
                raise ContentError(f"::: bars row {c!r} needs label | number") from e
            is_negative = value < 0 or cell_at(c, 2) == "orange"
            bars.append((c, value, is_negative))
        vals = [value for _, value, _ in bars]
        low = min(vals + [0])
        span = (max(vals + [0]) - low) or 1
        zero = -low / span * 100
        zero_html = f'<span class="bar-zero" data-left="{zero:.1f}"></span>' if low < 0 else ""
        rows_html = "".join(
            f'<div class="bar{" bar--neg" if negative else ""}">'
            f'<span class="bar-label">{inline(c[0])}</span>'
            f'<span class="bar-track">{zero_html}<span class="bar-fill" '
            f"{bar_fill_position(v, zero, span)}></span></span>"
            f'<span class="bar-value">{esc(c[1])}</span></div>'
            for c, v, negative in bars
        )
        summary = "; ".join(f"{c[0]} {c[1]}" for c in block.cells)
        return (
            f'<figure class="tp-figure chart chart--card"><div '
            f'class="chart-title">{inline(block.args)}</div>'
            f'<div class="bars bars--track" role="img" aria-label="{esc(block.args)}: '
            f'{esc(summary)}">{rows_html}</div>'
            f"{self.caption(block.caption) if block.caption else ''}</figure>",
            words(block.args),
            "figure",
        )

    @staticmethod
    def _steps_component(block: ComponentBlock) -> tuple[str, int, str]:
        items = "".join(
            f'<div class="tp-step"><div class="tp-step-no">{inline(c[0])}</div>'
            f'<div class="tp-step-title">{inline(c[1])}</div><div '
            f'class="tp-step-text">{inline(c[2])}</div></div>'
            for c in block.cells
        )
        return (
            f'<div class="tp-steps">{items}</div>',
            sum(words(" ".join(c)) for c in block.cells),
            "text",
        )

    def _audio_component(self, block: ComponentBlock) -> tuple[str, int, str]:
        if len(block.cells) != AUDIO_CLIPS or not block.caption:
            raise ContentError("::: audio needs exactly two clips (real, synthetic) and a caption:")
        clips = ""
        for c in block.cells:
            kind, label, f = c[0], c[1], self.asset(c[2])
            if kind not in ("real", "synthetic"):
                raise ContentError("::: audio rows start with real or synthetic")
            clips += (
                f'<div class="tp-clip"><div class="tp-clip-kind">{esc(kind)}</div>'
                f'<div class="tp-clip-label">{inline(label)}</div>'
                f'<audio controls preload="none" src="{esc(f)}" aria-label="{esc(kind)}: '
                f'{esc(label)}"></audio></div>'
            )
        return (
            f'<figure class="tp-figure"><div '
            f'class="tp-clips">{clips}</div>{self.caption(block.caption)}</figure>',
            0,
            "figure",
        )

    def _demo_component(self, block: ComponentBlock) -> tuple[str, int, str]:
        files = block.args.split()
        if (
            len(files) != DEMO_FILES
            or not files[0].endswith(".json")
            or not files[1].endswith(".js")
        ):
            raise ContentError("::: demo needs a .json and a .js file")
        data, script = self.asset(files[0]), self.asset(files[1])
        self.scripts.append(script)
        fallback = " ".join(inline(r) for r in block.rows) or "This demo needs JavaScript."
        return (
            f'<figure class="tp-figure"><div class="tp-demo" data-src="{esc(data)}"><p '
            f'class="tp-demo-fallback">{fallback}</p></div>'
            f"{self.caption(block.caption) if block.caption else ''}</figure>",
            0,
            "figure",
        )


# ---------- the tracklist on the main page ----------


def read_tracklist(index_html: str) -> list[tuple[int, str, str, str]]:
    """[(number, title, side_label, side_id)] in page order: sides A to C, then side D's panels."""
    tracks, side, side_id = [], None, None
    pat = re.compile(
        r'<(?:h2 class="side-label"|p class="lately-label") '
        r'id="(\w+)-label">([^<]+)</(?:h2|p)>|<span class="track-no">(\d\d)</span>\s*'
        r'<div class="track-body"><h3 class="track-title"(?: id="[^"]*")?>(.*?)</h3>'
    )
    for m in pat.finditer(index_html):
        if m.group(1):
            side_id, side = m.group(1), html.unescape(m.group(2))
        elif side:
            tracks.append(
                (m.group(3), html.unescape(re.sub(r"<[^>]+>", "", m.group(4))), side, side_id)
            )
    return tracks


def find_close(s: str, start: int, tag: str) -> int:
    """Index just past the tag that closes the element opening at `start`."""
    depth, pat = 0, re.compile(rf"<(/?){tag}\b[^>]*>")
    for m in pat.finditer(s, start):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return m.end()
    raise ContentError(f"unclosed <{tag}> in index.html")


# A row's secondary external link (e.g. "github →"), shown while it has no ready page.
EXT_LINK = re.compile(
    r'<span class="track-ext"><a href="([^"]+)" target="_blank" rel="noopener">([^<]+)</a></span>'
)


def ext_link(href: str, label: str) -> str:
    return (
        f'<span class="track-ext"><a href="{href}" target="_blank" '
        f'rel="noopener">{label}</a></span>'
    )


def link_rows(index_html: str, pages: dict[int, str]) -> str:
    """Makes each track row whose page is built ({number: slug}) one link to that page:
    number, title, description and status together. A row's secondary external link
    (span.track-ext, inside the track body) can't sit inside that link, so it is kept in
    data attributes while the row is linked and put back when it isn't. Rows without a
    page are plain. Idempotent: it first undoes its own earlier changes (data-page)."""
    s = _unlink_rows(index_html)
    for number, slug in pages.items():
        s = _link_row(s, number, slug)
    return s


def _unlink_rows(index_html: str) -> str:
    s = index_html
    while True:
        m = re.search(r'<a class="(track[^"]*)" href="[^"]*" data-page="[^"]*"([^>]*)>', s)
        if not m:
            return s
        end = find_close(s, m.start(), "a")
        inner = s[m.end() : end - len("</a>")]
        ext = dict(re.findall(r'data-ext-(href|label)="([^"]*)"', m.group(2)))
        if ext:
            inner = inner.replace("</div>", ext_link(ext["href"], ext["label"]) + "</div>", 1)
        inner = re.sub(
            r'<span class="track-part-link" data-href="([^"]+)">([^<]+)</span>',
            r'<a class="track-part-link" href="\1">\2</a>',
            inner,
        )
        kept = re.search(r' id="[^"]*"', m.group(2))  # a row's own anchor stays with it
        s = (
            s[: m.start()]
            + f'<div class="{m.group(1)}"{kept.group(0) if kept else ""}>'
            + inner
            + "</div>"
            + s[end:]
        )


def _link_row(s: str, number: int, slug: str) -> str:
    m = re.search(
        rf'<(div|a) class="(track[^"]*)"([^>]*)>\s*<span class="track-no">{number}</span>', s
    )
    if not m:
        raise ContentError(f"track {number} is not on the main page")
    attrs = m.group(3).strip()  # only an id (the row's anchor) may sit beside the class
    if m.group(1) != "div" or (attrs and not re.fullmatch(r'id="[^"]+"', attrs)):
        raise ContentError(
            f'track {number}\'s row on the main page must be a plain <div class="track ..."> '
            "(an external link goes in a span.track-ext inside it, or on the track page)"
        )
    end = find_close(s, m.start(), "div")
    inner = s[s.index(">", m.start()) + 1 : end - len("</div>")]
    extra = ""
    e = EXT_LINK.search(inner)
    if e:
        extra = f' data-ext-href="{e.group(1)}" data-ext-label="{e.group(2)}"'
        inner = inner[: e.start()] + inner[e.end() :]
    # A two-part row's "continues in 11 →" link can't sit inside the row's link: it is text
    # (with its target kept) while the row is linked, and a link again when it isn't.
    inner = re.sub(
        r'<a class="track-part-link" href="([^"]+)">([^<]+)</a>',
        r'<span class="track-part-link" data-href="\1">\2</span>',
        inner,
    )
    if "<a " in inner:
        raise ContentError(
            f"track {number}'s row has a link other than its span.track-ext; a linked row "
            f"can't hold one"
        )
    return (
        s[: m.start()] + f'<a class="{m.group(2)}" href="tracks/{slug}/" '
        f'data-page="{slug}"{extra}{" " + attrs if attrs else ""}>' + inner + "</a>" + s[end:]
    )


def when_rows(
    index_html: str, metas: list[dict], tracklist: list[tuple[int, str, str, str]]
) -> str:
    """Writes each side B or C track's months (when:) onto its row on the main page, as
    span.track-when right after the title. Idempotent: an existing span is replaced; a row
    whose content file is not here (a draft on another machine) keeps the span it has.
    Rows on other sides are left alone."""
    s = index_html
    sides = {t[0]: t[3] for t in tracklist}
    for m in metas:
        if not m.get("when") or sides.get(m["track"]) not in ("research", "projects"):
            continue
        pat = re.compile(
            rf'(<span class="track-no">{m["track"]}</span>\s*<div class="track-body"><h3 '
            rf'class="track-title"[^>]*>.*?</h3>)(<span class="track-when">[^<]*</span>)?'
        )
        row = pat.search(s)
        if not row:
            raise ContentError(f"track {m['track']} is not on the main page")
        when_html = f'<span class="track-when">{esc(m["when"])}</span>'
        s = s[: row.start()] + row.group(1) + when_html + s[row.end() :]
    return s


# ---------- text read from a track's results file ----------
# A main-page row (span.track-live with data-template) or a page with "live:" in its front
# matter fills {field:kind} placeholders from a JSON results file at build time, so that
# regenerating the file before a build updates the text.

LIVE = re.compile(
    r'<span class="track-live" data-src="([^"]+)" data-template="([^"]*)">[^<]*</span>'
)
PLACEHOLDER = re.compile(
    r"\{(\w+):(count|matched|ratio|unchecked|matched_count|unchecked_count|total|voided|"
    r"ratio_all|asof|asofnote|date)\}"
)
COUNT_KINDS = (
    "count",
    "matched",
    "ratio",
    "unchecked",
    "matched_count",
    "unchecked_count",
    "total",
    "voided",
    "ratio_all",
)  # need the list; without it the sentence goes


def entries(data: dict, field: str) -> list[dict] | None:
    """Every entry of a list, voided ones included. None without the list."""
    value = data.get(field)
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else None


def counted(data: dict, field: str) -> list[dict] | None:
    """The entries of a list that count: not voided and, when the file has a clock_start,
    dated on or after it (its equity_base_snapshot, else its first_fill). None without the list."""
    value = entries(data, field)
    if value is None:
        return None
    clock = data.get("clock_start") if isinstance(data.get("clock_start"), dict) else {}
    since = clock.get("equity_base_snapshot") or clock.get("first_fill")
    return [
        x
        for x in value
        if not x.get("voided") and not (since and str(x.get("date", "")) < str(since))
    ]


def live_value(data: dict, field: str, kind: str) -> str | None:
    """One placeholder's text, or None when the field is missing.
    count: how many entries count. matched: "all 26" when every counted entry's match is
    true, else "25 of 26" (true ones of counted). ratio: always "25 of 26".
    unchecked: ", 1 not yet checked" for entries whose match is null, else "".
    matched_count and unchecked_count: those numbers alone. total: every entry, voided ones
    included; voided: how many are voided; ratio_all: "28 of 29", matched of every entry.
    asof: a YYYY-MM-DD date as the clause "as of 12 October 2026, "; asofnote: "as of 12 October
    2026" with no punctuation, for a cell that may be left empty; date: the date alone."""
    if kind in COUNT_KINDS:
        items = counted(data, field)
        return None if items is None else _count_text(items, entries(data, field), kind)
    d = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(data.get(field) or ""))
    if not (d and 1 <= int(d.group(2)) <= len(MONTHS_LONG)):
        return None
    text = f"{int(d.group(3))} {MONTHS_LONG[int(d.group(2)) - 1]} {int(d.group(1))}"
    return f"as of {text}, " if kind == "asof" else f"as of {text}" if kind == "asofnote" else text


def _count_text(items: list[dict], every: list[dict], kind: str) -> str:
    """A COUNT_KINDS placeholder's text from the counted entries and every entry."""
    n, ok = len(items), sum(1 for x in items if x.get("match") is True)
    unchecked = sum(1 for x in items if x.get("match") is None)
    texts = {
        "count": f"{n:,}",
        "matched": f"all {n:,}" if ok == n else f"{ok:,} of {n:,}",
        "ratio": f"{ok:,} of {n:,}",
        "unchecked": f", {unchecked:,} not yet checked" if unchecked else "",
        "matched_count": f"{ok:,}",
        "unchecked_count": f"{unchecked:,}",
        "total": f"{len(every):,}",
        "voided": f"{sum(1 for x in every if x.get('voided')):,}",
        "ratio_all": f"{sum(1 for x in every if x.get('match') is True):,} of {len(every):,}",
    }
    return texts[kind]


def live_data(path: Path, what: str) -> dict | None:
    """The results file as a dict, or None with a warning."""
    if not path.is_file():
        sys.stderr.write(f"warning: {what} is missing; its live text is left out\n")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        problem = str(e)
    else:
        if isinstance(data, dict):
            return data
        problem = "not an object"
    sys.stderr.write(f"warning: {what} is unreadable ({problem}); its live text is left out\n")
    return None


def fill_template(template: str, data: dict) -> tuple[str | None, list[str]]:
    """(text, missing fields): the template with its placeholders filled; text is None when a
    count placeholder's list is missing (the whole sentence goes), and a missing date leaves
    its clause out."""
    text, missing = template, []
    for field, kind in PLACEHOLDER.findall(template):
        value = live_value(data, field, kind)
        if value is None:
            missing.append(field)
            if kind in COUNT_KINDS:
                return None, missing
        text = text.replace("{" + field + ":" + kind + "}", value or "")
    return text, missing


def fill_live(index_html: str, content: Path | None = None) -> str:
    """The main page's live rows: data-src is a path under content/tracks or content/drafts,
    the template stays in the attribute, and the rendered sentence is the span's text."""
    content = content or ROOT / "content"

    def fill(m: re.Match[str]) -> str:
        src, template = m.group(1), html.unescape(m.group(2))
        path = next(
            (content / f / src for f in ("tracks", "drafts") if (content / f / src).is_file()), None
        )
        data = (
            live_data(path or content / "tracks" / src, src)
            if path
            else live_data(
                content / "tracks" / src, f"{src} (under content/tracks or content/drafts)"
            )
        )
        text = ""
        if data is not None:
            text, missing = fill_template(template, data)
            if missing:
                sys.stderr.write(
                    f"warning: {src} has no {', '.join(missing)}; "
                    + ("the sentence" if text is None else "that clause")
                    + " is left out\n"
                )
            text = text or ""
        return (
            f'<span class="track-live" data-src="{src}" '
            f'data-template="{m.group(2)}">{esc(text)}</span>'
        )

    return LIVE.sub(fill, index_html)


def fill_live_lines(body: str, path: Path, name: str) -> str:
    """A page's body with its placeholders filled from the page's results file (front matter
    "live:", a file in the asset folder). A line whose count placeholder cannot be filled is
    dropped; a missing date leaves its text out."""
    data = live_data(path, f"{name}: live file {path.name}")
    out = []
    for line in body.split("\n"):
        if not PLACEHOLDER.search(line):
            out.append(line)
            continue
        text, missing = (None, []) if data is None else fill_template(line, data)
        if missing:
            sys.stderr.write(
                f"warning: {name}: {path.name} has no {', '.join(missing)}; "
                + ("a line" if text is None else "that text")
                + " is left out\n"
            )
        if text is not None:
            out.append(text)
    return "\n".join(out)


def check_live_data() -> None:
    """The Lately data file must exist for a build (a deploy can't go out without it); one
    that is present but unreadable only warns, and the site then shows "Lately is being
    updated."."""
    live = ROOT / LIVE_DATA
    if not live.is_file():
        raise ContentError(
            f"{LIVE_DATA} is missing; the site is not built without it "
            "(the publish workflow commits it with git add -f; it is never written by hand)"
        )
    try:
        d = json.loads(live.read_text(encoding="utf-8"))
    except ValueError as e:
        problem = str(e)
    else:
        is_schema_1 = (
            isinstance(d, dict)
            and d.get("schema_version") == 1
            and isinstance(d.get("sources"), dict)
        )
        problem = None if is_schema_1 else "not schema_version 1 with a sources object"
    if problem is not None:
        sys.stderr.write(
            f"warning: {LIVE_DATA} is unreadable ({problem}); the Lately section and pages will "
            f"show 'Lately is being updated.'\n"
        )
        return
    found = private_shapes(d)
    if found:
        raise ContentError(
            f"{LIVE_DATA} holds " + "; ".join(f"{what} at {path}" for path, what in found[:5])
        )


def private_shapes(data: object, path: str = "$") -> list[tuple[str, str]]:
    """(path, what) for every string in the file shaped like a key, an email address, a phone
    number, a street address or a path under /Users/; the value itself is never reported."""
    found: list[tuple[str, str]] = []
    if isinstance(data, dict):
        for k, v in data.items():
            found += private_shapes(v, f"{path}.{k}")
        return found
    if isinstance(data, list):
        for i, v in enumerate(data):
            found += private_shapes(v, f"{path}[{i}]")
        return found
    if not isinstance(data, str):
        return found
    key = path.rsplit(".", 1)[-1].split("[")[0]
    for what, pattern in PRIVATE_SHAPES:
        if what == "a street address" and key in TITLE_KEYS:
            continue
        if pattern.search(data):
            return [(path, what)]
    return found


def check_pages(out: Path) -> None:
    """Every page in out carries the policy and nothing it would break: no asset from another
    host, no inline style or script. The site's own canonical links are first-party."""
    own = re.match(r"https?://([^/]+)", SITE).group(1)
    problems = []
    for page in sorted(out.rglob("*.html")):
        text = page.read_text(encoding="utf-8")
        rel = page.relative_to(out)
        if text.count(CSP_META) != 1:
            problems.append(f"{rel}: no Content-Security-Policy meta")
        for url in ASSET_REF.findall(text):
            host = re.match(r"https?://([^/]+)", url)
            if host and host.group(1) != own and not url.startswith(COUNT_URL + "?p="):
                problems.append(f"{rel}: loads from {host.group(1)}")
        m = INLINE_CODE.search(text)
        if m:
            problems.append(f"{rel}: inline code the policy blocks ({m.group(0).strip()})")
    for sheet in sorted(out.rglob("*.css")):
        for url in CSS_URL.findall(sheet.read_text(encoding="utf-8")):
            host = re.match(r"https?://([^/]+)", url)
            if host and host.group(1) != own:
                problems.append(f"{sheet.relative_to(out)}: loads from {host.group(1)}")
    if problems:
        raise ContentError("\n".join(problems))


# ---------- page output ----------


def count_image(path: str) -> str:
    """The view counter's image for the page at path (site-relative, e.g. /tracks/paper-trader/):
    one 1×1 image, no script, placed last in the body."""
    return (
        f'<img src="{COUNT_URL}?p={quote(path, safe="")}" alt="" width="1" height="1" '
        'loading="eager" decoding="async" referrerpolicy="no-referrer-when-downgrade">'
    )


def clock(seconds: int) -> str:
    seconds = int(round(seconds / 10.0) * 10)
    return f"{seconds // 60}:{seconds % 60:02d}"


def side_for(tracklist: list[tuple[int, str, str, str]], letter: str) -> tuple[str, str]:
    """(side label, side id) for a draft's "side: c", for tracks not on the main page yet."""
    for _, _, label, side_id in tracklist:
        if label.lower().startswith(f"side {letter.lower()}."):
            return label, side_id
    raise ContentError(f"no side {letter!r} on the main page")


# A track or Lately page, filled by render(); every value is already escaped HTML.
TRACK_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
{csp_meta}
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Colin Nguyen</title>
<meta name="description" content="{description}">
{robots}<link rel="canonical" href="{url}">
<meta name="theme-color" content="#E8E2D3">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Colin Nguyen">
<meta property="og:url" content="{url}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:image" content="{og}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{og_alt}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{description}">
<meta name="twitter:image" content="{og}">
<meta name="twitter:image:alt" content="{og_alt}">
<link rel="icon" href="../../favicon.svg" type="image/svg+xml">
<link rel="icon" href="../../favicon-32.png" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="../../apple-touch-icon.png">
<link rel="preload" href="../../fonts/archivo-latin-var.woff2" \
as="font" type="font/woff2" crossorigin>
<link rel="preload" href="../../fonts/courier-prime-400-latin.woff2" \
as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="../../css/site.css">
<link rel="stylesheet" href="../../css/track.css">
<script src="../../js/track.js" defer></script>{scripts}
</head>
<body class="{body_class}"{body_attrs}>
<a class="skip-link" href="#main">Skip to content</a>
<div class="wrap">
<div class="page tp-page">
<header class="site-header">
<a class="site-name tp-home" href="{home}">colin nguyen</a>
<a class="tp-back" href="{home}#{side_id}">← back to the tracklist</a>
</header>
<main id="main" class="tp-main" data-total="{total:.1f}"{live_timing}>
{draft_note}<section class="tp-hero" aria-labelledby="tp-title">
<p class="tp-kicker">{side_short} · track {num}{track_of}{when}</p>
<div class="tp-heading"><span class="tp-no" aria-hidden="true">{num}</span>\
<h1 class="tp-title" id="tp-title"><span class="sr-only">Track {num}: </span>{title}</h1></div>
{part}{lede}
</section>
<section class="tp-player" aria-label="Now reading">
<div class="tp-controls" hidden>
<span class="tp-controls-main">
<button type="button" class="tp-play control" aria-describedby="tp-play-help">\
<span class="tp-play-icon" aria-hidden="true"></span><span class="tp-play-text">play</span></button>
{clock_html}
<button type="button" class="tp-speed control" aria-label="Playback speed, 1×">speed 1×</button>
</span>
{badge}
</div>
<p class="tp-help" id="tp-play-help" hidden>Play scrolls the page for you at reading pace. \
Scroll, tap or press space to pause.</p>
<p class="tp-status sr-only" role="status" aria-live="polite"></p>
<nav class="tp-segs" aria-label="Sections of this page">
{segments}
</nav>
</section>
{sections}
<nav class="tp-other" aria-label="Other tracks">
{nav}
</nav>
</main>
<footer class="page-foot"><p class="views-note">Views are my own.</p>
<p class="views-note">Page views are counted without cookies.</p></footer>
</div>
</div>
{count_image}
</body>
</html>
"""
# Registers whose pages carry reading-time stamps and the clock (data: filled in the browser).
STAMPED_REGISTERS = ("album", "progress", "data")


def render(meta: dict, site: SiteContext) -> tuple[str, list[tuple[Path, str]]]:
    page = Page(meta)
    num = meta["track"]
    by_no = {t[0]: t for t in site.tracklist}
    if num not in by_no:
        raise ContentError(f"track {num} is not on the main page")
    side_id = by_no[num][3]
    _check_when(meta, side_id)
    TRACK_LINKS.clear()
    TRACK_LINKS.update(
        {n: href_to(meta, m) for n, m in site.pages_here.items() if _is_linkable(m, meta)}
    )
    sections, total = _timed_sections(meta, page)
    if meta["ready"] and page.held:
        raise ContentError(
            f"{meta['source'].name}: ready: true but {page.held} HELD: note(s) remain; "
            "held content needs a collaborator's agreement before it is published"
        )
    is_data = meta["register"] == "data"
    title = by_no[num][1] if is_data else meta["title"]  # a Lately page is titled as its panel
    if _has_own_og(meta):
        page.copies.append((meta["assets"] / "og.png", "og.png"))
    doc = TRACK_PAGE.format(
        **_head_fields(meta, page, title),
        **_hero_fields(meta, site, by_no[num]),
        **_player_fields(meta, sections, total),
        nav=_prev_next_nav(meta, site, by_no),
        count_image=count_image(f"/{page_folder(meta)}/{meta['slug']}/"),
    )
    if page.css:
        page.copies.append(("\n".join(page.css) + "\n", "figures.css"))
    return doc, page.copies


def _check_when(meta: dict, side_id: str) -> None:
    """Sides B and C carry their months (when:) under the title on the card and in the kicker."""
    if side_id in ("research", "projects") and not meta.get("when"):
        raise ContentError(
            f"{meta['source'].name}: a side B or C page needs when: (its months, e.g. 'aug 2026 to "
            f"present')"
        )


def _is_linkable(other: dict, meta: dict) -> bool:
    """Links to other track pages follow the previous/next rule: a ready page links only
    ready pages, so it builds the same with or without --drafts; a draft, in a --drafts
    build, links any page built with it."""
    return other["ready"] or not meta["ready"]


def _timed_sections(meta: dict, page: Page) -> tuple[list[dict], float]:
    """(sections with their timed blocks, start and length in seconds; the total seconds).
    The blocks the play control pauses at are marked."""
    is_data = meta["register"] == "data"
    sections, t = [], 0.0
    for s in data_sections(meta) if is_data else meta["sections"]:
        if is_data:
            blocks = s["blocks"]  # slots the browser fills; their reading time is measured there
        elif meta["register"] == "progress" and s["title"] == "log":
            blocks = page.log(s["lines"])
        else:
            is_first = s is meta["sections"][0] and meta["register"] != "progress"
            blocks = page.blocks(s["lines"], first=is_first)
            blocks = built_with_grid(blocks, s["title"], meta["source"].name)
        timed = [_timed_block(b, w, kind) for b, w, kind in blocks]
        secs = sum(x for _, x in timed)
        sections.append(dict(s, blocks=timed, start=t, secs=secs))
        t += secs
    return sections, t


def _timed_block(block_html: str, words: int, kind: str) -> tuple[str, float]:
    secs = words / WPM * 60 + (FIGURE_SECS if kind == "figure" else 0)
    attrs = f' data-secs="{secs:.2f}"' + (" data-pause" if kind == "figure" else "")
    return re.sub(r"^<(\w+)", r"<\g<1>" + attrs, block_html, count=1), secs


def _has_own_og(meta: dict) -> bool:
    """Whether the page has its own preview card, made by the optional tools/og.js."""
    return (meta["assets"] / "og.png").is_file()


def _head_fields(meta: dict, page: Page, title: str) -> dict:
    is_data = meta["register"] == "data"
    url = f"{SITE}{page_folder(meta)}/{meta['slug']}/"
    has_own_og = _has_own_og(meta)
    og_alt = (
        f"{title}: track {meta['track']} on Colin Nguyen's site"
        if has_own_og
        else "Colin Nguyen's site"
    )
    scripts = "".join(f'\n<script src="{esc(s)}" defer></script>' for s in page.scripts)
    scripts += "".join(f'\n<link rel="stylesheet" href="{esc(s)}">' for s in page.styles)
    if page.css:
        scripts += '\n<link rel="stylesheet" href="figures.css">'
    if is_data:
        scripts += (
            '\n<script src="../../js/lately-depth.js" defer></script>\n<script '
            'src="../../js/lately.js" defer></script>'
        )
    return {
        "csp_meta": CSP_META,
        "title": esc(title),
        "description": esc(_description(meta, title)),
        "robots": "" if meta["ready"] else '<meta name="robots" content="noindex, nofollow">\n',
        "url": url,
        "og": f"{url}og.png" if has_own_og else f"{SITE}images/og-image.png",
        "og_alt": esc(og_alt),
        "scripts": scripts,
        "body_class": f"tp-body tp-body--{meta['register']}" + (" ld-body" if is_data else ""),
        "body_attrs": f' data-feed="{meta["feed"]}" data-root="../../"' if is_data else "",
    }


def _description(meta: dict, title: str) -> str:
    if meta["register"] == "progress":
        # one_line: is optional in this register; without it the question's opening paragraph
        # describes the page.
        first = next((line for line in meta["sections"][0]["lines"] if line.strip()), "")
        return (
            meta.get("description")
            or meta.get("one_line")
            or re.sub(r"<[^>]+>", "", html.unescape(inline(first.strip())))
        )
    if meta["register"] == "data":
        return (
            meta.get("one_line")
            or f"{title}: statistics from my {meta['feed']} data, drawn from the same nightly file "
            f"as the Lately section."
        )
    return meta.get("description") or meta["one_line"]


def _hero_fields(meta: dict, site: SiteContext, track: tuple) -> dict:
    num, _, side_label, side_id = track
    is_listed = num in {t[0] for t in site.tracklist[: site.listed]}
    when = (
        f' · <span class="track-when">{esc(meta["when"])}</span>'
        if meta.get("when") and side_id in ("research", "projects")
        else ""
    )
    draft_note = (
        ""
        if meta["ready"]
        else '<p class="tp-draft">draft · not ready to publish · only built with --drafts</p>\n'
    )
    return {
        "home": "../../",
        "side_id": side_id,
        "draft_note": draft_note,
        "side_short": esc(side_label.split(",")[0]),
        "num": num,
        "track_of": f" of {site.listed}" if is_listed else " · not on the tracklist yet",
        "when": when,
        "part": _part_nav(meta),
        "lede": _lede(meta),
    }


def _lede(meta: dict) -> str:
    one_line = (
        f'<p class="tp-lede">{inline(meta["one_line"])}</p>\n' if meta.get("one_line") else ""
    )
    if meta["register"] == "data":
        return one_line + _data_lede(meta)
    if meta["register"] == "progress":
        # A progress page's hero: its one_line (when given), then who it's with, then the link.
        lede = one_line + f'<p class="tp-with">{inline(meta["with"])}</p>'
        if meta.get("link_url"):
            lede += (
                f'\n<p class="tp-link"><a '
                f'href="{esc(meta["link_url"])}"{new_tab(meta["link_url"])}>'
                f"{esc(meta['link_label'])} "
                f"→</a></p>"
            )
        return lede
    return f'<p class="tp-lede">{inline(meta["one_line"])}</p>'


def _data_lede(meta: dict) -> str:
    """After the one-line description, whose numbers these are, then the headline row and
    the notes the script shows when the data is missing."""
    apps = " and ".join(esc(n) for n, _ in meta["sources"])
    numbers_from = esc(meta.get("numbers_from") or "") or (
        f"{apps} {'accounts' if len(meta['sources']) > 1 else 'account'}"
    )
    own = f"These are my own numbers, from my {numbers_from}."
    return (
        f'<p class="ld-own">{own}</p>\n'
        f'<div class="ld-headline" data-feed="{meta["feed"]}" aria-label="Headline '
        f'numbers"></div>\n'
        '<noscript><p class="panel-empty">This page draws its statistics with JavaScript, '
        "which is turned off.</p></noscript>\n"
        '<p class="panel-empty ld-missing" hidden>The statistics are not connected yet.</p>'
    )


def _part_nav(meta: dict) -> str:
    """The Lately pages' own nav, or a two-part story's bar under the title: this page's
    segment filled, the other one a link under the same rule as previous and next."""
    if meta["register"] == "data":
        current = ' aria-current="page"'
        others = " · ".join(
            f'<a href="../{f}/"{current if f == meta["feed"] else ""}>{f}</a>' for f in DATA_FEEDS
        )
        return f'<nav class="tp-part ld-feeds" aria-label="Lately pages">{others}</nav>\n'
    if not meta.get("part_label"):
        return ""
    label = meta["part_label"]
    other_label = "part two" if label == "part one" else "part one"
    href = TRACK_LINKS.get(meta["part_other"])
    mine = f'<span class="tp-part-seg is-current" aria-current="page">{esc(label)} of two</span>'
    theirs = (
        f'<a class="tp-part-seg" href="{href}">{esc(other_label)} of two</a>'
        if href
        else f'<span class="tp-part-seg">{esc(other_label)} of two</span>'
    )
    segs = (mine, theirs) if label == "part one" else (theirs, mine)
    return f'<nav class="tp-part tp-part-bar" aria-label="Two parts">{segs[0]}{segs[1]}</nav>\n'


def _player_fields(meta: dict, sections: list[dict], total: float) -> dict:
    is_stamped = meta["register"] in STAMPED_REGISTERS
    badge = meta.get("badge") or meta.get("status_label")
    clock_html = (
        f'<span class="tp-clock"><span class="tp-clock-now">0:00</span> / '
        f'<span class="tp-clock-total">{clock(total)}</span></span>'
        if is_stamped
        else ""
    )
    return {
        "total": total,
        "live_timing": " data-live-timing" if meta["register"] == "data" else "",
        "clock_html": clock_html,
        "badge": f'<span class="tp-badge">status: {esc(badge)}</span>' if badge else "",
        "segments": "".join(_segment_link(s, meta) for s in sections),
        "sections": "".join(
            _section_html(s, meta, is_first=k == 0) for k, s in enumerate(sections)
        ),
    }


def _segment_link(s: dict, meta: dict) -> str:
    """A section's segment in the reading bar. Data pages: the times are measured in the
    browser once the statistics are drawn."""
    is_data = meta["register"] == "data"
    stamp = (
        f'<span class="tp-seg-time">{"" if is_data else clock(s["start"])}</span>'
        if meta["register"] in STAMPED_REGISTERS
        else ""
    )
    grow = "" if is_data else f' data-grow="{max(1, round(s["secs"] / 20))}"'
    seg_name = s.get("short") or s["title"].lower()
    return (
        f'<a class="tp-seg" href="#{s["id"]}"{grow} data-secs="{s["secs"]:.1f}">'
        f'<span class="tp-seg-fill" aria-hidden="true"></span>{stamp}<span '
        f'class="tp-seg-name">{esc(seg_name)}</span></a>'
    )


def _section_html(s: dict, meta: dict, *, is_first: bool) -> str:
    is_data = meta["register"] == "data"
    cls = f"tp-section{' tp-section--first' if is_first else ''}" + (
        f" ld-section ld-section--{s['group']}" if is_data and s.get("group") else ""
    )
    how = (
        (f' data-how="{esc(s["how"][0])}"' + (" data-how-open" if s["how"][1] else ""))
        if is_data and s.get("how")
        else ""
    )
    return (
        f'<section class="{cls}" id="{s["id"]}"{how} aria-labelledby="{s["id"]}-h">'
        f'<h2 class="tp-section-label" id="{s["id"]}-h">{_section_label(s, meta)}</h2>'
        f"{_section_body(s['blocks'])}</section>"
    )


def _section_label(s: dict, meta: dict) -> str:
    if meta["register"] == "data":
        label = '<span class="tp-label-time"></span>'
    elif meta["register"] in STAMPED_REGISTERS:
        label = f"{clock(s['start'])} · "
    else:
        label = ""
    label += esc(s["title"].lower())
    if meta["register"] == "progress" and s["title"] == "where it stands":
        iso, shown = meta["as_of_date"]
        label += f' <span class="tp-asof">as of <time datetime="{iso}">{shown}</time></span>'
    return label


def _section_body(blocks: list[tuple[str, float]]) -> str:
    """A wide block (the audio grid) takes the section's full width, label column included;
    anything after it continues in a second body."""
    parts, cur = [], []

    def close_body() -> None:
        after = " tp-section-body--after" if parts else ""
        parts.append(f'<div class="tp-section-body{after}">{"".join(cur)}</div>')

    for b, _ in blocks:
        if "tp-figure--wide" not in b[:120]:
            cur.append(b)
            continue
        if cur:
            close_body()
            cur = []
        parts.append(f'<div class="tp-section-wide">{b}</div>')
    if cur or not parts:
        close_body()
    return "".join(parts)


def _prev_next_nav(meta: dict, site: SiteContext, by_no: dict[str, tuple]) -> str:
    """Previous and next among pages in this build. Ready pages only ever link ready pages,
    so they come out the same with or without --drafts."""
    order = [
        t[0]
        for t in site.tracklist
        if t[0] in site.pages_here and _is_linkable(site.pages_here[t[0]], meta)
    ]
    pos = order.index(meta["track"])
    nav = []
    if pos > 0:
        p = by_no[order[pos - 1]]
        nav.append(
            f'<a class="tp-prev" href="{href_to(meta, site.pages_here[p[0]])}"><span '
            f'class="tp-other-label">← previous · {p[0]}</span>'
            f'<span class="tp-other-title">{esc(p[1])}</span></a>'
        )
    if pos < len(order) - 1:  # the last page (26, lifting) has no next
        n = by_no[order[pos + 1]]
        nav.append(
            f'<a class="tp-next" href="{href_to(meta, site.pages_here[n[0]])}" data-stop><span '
            f'class="tp-other-label">next · {n[0]} →</span>'
            f'<span class="tp-other-title">{esc(n[1])}</span></a>'
        )
    return "".join(nav)


def built_with_grid(
    blocks: list[tuple[str, int, str]], title: str, name: str
) -> list[tuple[str, int, str]]:
    """The "built with" section is one grid: a PAPERS: block there becomes the grid's papers row
    (after a papers | text row's text, when both are given), and the section may hold nothing
    else but the grid and a LINKS: list. A PAPERS: block anywhere else stops the build."""
    papers = [b for b in blocks if b[2] == "papers"]
    if title.lower() != "built with":
        if papers:
            raise ContentError(f"{name}: a PAPERS: block belongs in the built with section")
        return blocks
    rest = [b for b in blocks if b[2] != "papers"]
    if len(papers) > 1:
        raise ContentError(f"{name}: built with takes one PAPERS: block")
    grids = [b for b in rest if b[0].startswith('<dl class="tp-built">')]
    if len(grids) > 1 or any(
        not (b[0].startswith('<dl class="tp-built">') or b[0].startswith('<ul class="tp-links">'))
        for b in rest
    ):
        raise ContentError(
            f"{name}: built with holds one BUILT-WITH: block, an optional PAPERS: block and an "
            f"optional LINKS: list, nothing else"
        )
    if not papers:
        return blocks
    html_list, n, _ = papers[0]
    if grids:
        dl, dn, _ = grids[0]
        merged = (_with_papers_row(dl, html_list), dn + n, "text")
        return [merged if b is grids[0] else b for b in rest]
    return [
        (
            f'<dl class="tp-built"><div class="tp-built-row '
            f'tp-built-row--papers"><dt>papers</dt><dd>{html_list}</dd></div></dl>',
            n,
            "text",
        )
    ] + rest


def _with_papers_row(dl: str, html_list: str) -> str:
    """The built-with grid with the papers list as its papers row: before a papers | text
    row's text when there is one, else before attribution and made with, after the rest."""
    m = re.search(
        r'<div class="tp-built-row tp-built-row--papers"><dt>papers</dt><dd>(.*?)</dd></div>',
        dl,
    )
    if m:
        return dl.replace(
            m.group(0),
            f'<div class="tp-built-row '
            f'tp-built-row--papers"><dt>papers</dt><dd>{html_list}'
            f"<p>{m.group(1)}</p></dd></div>",
        )
    row = (
        f'<div class="tp-built-row tp-built-row--papers"><dt>papers</dt><dd>{html_list}</dd></div>'
    )
    at = re.search(r'<div class="tp-built-row tp-built-row--(?:attribution|made-with)">', dl)
    return dl[: at.start()] + row + dl[at.start() :] if at else dl.replace("</dl>", row + "</dl>")


def data_sections(meta: dict) -> list[dict]:
    """A data page's sections as render() takes them: one per ## entry under What's happening
    then Why, each a list of (html, words, kind) blocks the browser fills, then a "built with"
    section (data, attribution, made with, as of) in the track pages' grid."""
    out = []
    for s in meta["sections"]:
        notes = "".join(
            f'<span class="ld-alias" id="{a}" data-to="{s["id"]}"></span>' for a in s["aliases"]
        )
        notes += f'<p class="ld-section-source">{esc(s["source"])}</p>' if s["source"] else ""
        notes += "".join(f'<p class="ld-section-note">{inline(n)}</p>' for n in s["notes"])
        blocks = [(notes, sum(words(n) for n in s["notes"]), "text")] if notes else []
        for kind, arg in s["slots"]:
            blocks.append(
                (
                    f'<div class="ld-stat" data-stat="{esc(" ".join(arg))}"></div>'
                    if kind == "stat"
                    else f'<div class="ld-feed" data-block="{esc(arg)}"></div>',
                    0,
                    "text",
                )
            )
        out.append(dict(s, blocks=blocks))
    out.append(
        {
            "title": "built with",
            "short": "built with",
            "id": "built-with",
            "group": None,
            "how": None,
            "blocks": [(data_built_with(meta), 0, "text")],
        }
    )
    return out


def data_built_with(meta: dict) -> str:
    """The Lately page's "built with" rows: the feed's sources (linked), the licence lines the
    page needs (filled in the browser while the data calls for them), the pipeline, and the
    data's as-of date (from the file, in the browser)."""
    credit = " and ".join(
        f'<a href="{esc(u)}"{new_tab(u)}>{esc(n)}</a>' for n, u in meta["sources"]
    )
    if meta.get("source_note"):
        credit += f' · <span class="ld-source-note">{esc(meta["source_note"])}</span>'
    rows = [f'<div class="tp-built-row tp-built-row--data"><dt>data</dt><dd>{credit}</dd></div>']
    when = ""
    if meta.get("attribution_when"):
        src, text, link = meta["attribution_when"]
        when += (
            f'<p class="ld-attribution" data-when-source="{esc(src)}" hidden><a '
            f'href="{esc(link)}"{new_tab(link)}>{esc(text)}</a></p>'
        )
    if meta.get("attributions_when"):
        when += (
            f'<p class="ld-attributions" '
            f'data-when-stats="{esc(" ".join(meta["attributions_when"]))}" hidden></p>'
        )
    if when:
        rows.append(
            f'<div class="tp-built-row tp-built-row--when" '
            f"hidden><dt>attribution</dt><dd>{when}</dd></div>"
        )
    rows.append(
        '<div class="tp-built-row tp-built-row--made-with"><dt>made with</dt><dd>my own '
        "nightly pipeline (private)</dd></div>"
    )
    rows.append(
        '<div class="tp-built-row tp-built-row--as-of ld-asof"><dt>as of</dt><dd><time '
        'class="ld-asof-date">…</time></dd></div>'
    )
    return f'<dl class="tp-built">{"".join(rows)}</dl>'


def write_pages(out_root: Path, metas: list[dict], site: SiteContext) -> None:
    """Writes each page in metas to out_root/<slug>/, removing earlier output there that
    this build doesn't produce. Only folders build.py made are touched: those with OUT_MARK,
    those inside a site folder it assembled, and those under a root whose .gitignore it wrote
    (a fresh clone has the committed pages but not their marker files)."""
    out_root.mkdir(exist_ok=True)
    owned = (out_root.parent / OUT_MARK).exists() or owns_root(out_root)
    keep = {m["slug"] for m in metas}
    for d in out_root.iterdir():
        if d.is_dir() and (d / OUT_MARK).exists() and d.name not in keep:
            shutil.rmtree(d)
    for m in metas:
        doc, copies = render(m, site)
        out = out_root / m["slug"]
        if out.exists():
            if not owned and not (out / OUT_MARK).exists():
                raise ContentError(
                    f"{out.relative_to(ROOT)} exists but was not made by build.py; not touching it"
                )
            shutil.rmtree(out)
        out.mkdir()
        (out / OUT_MARK).write_text("")
        (out / "index.html").write_text(doc, encoding="utf-8")
        for src, rel in copies:
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(src, str):
                (out / rel).write_text(src, encoding="utf-8")
            else:
                shutil.copy2(src, out / rel)


def owns_root(out_root: Path) -> bool:
    """Whether build.py wrote out_root's .gitignore (it names OUT_MARK), so every page folder
    under it is the build's own even when the marker files are not there."""
    gitignore = out_root / ".gitignore"
    return gitignore.is_file() and OUT_MARK in gitignore.read_text(encoding="utf-8")


def assemble_site(out: Path) -> None:
    """Copies the site's files (SITE_FILES and data/lately.json) into out, replacing an earlier
    copy made by build.py; a folder there that build.py did not make stops the build."""
    if out.exists():
        if not (out / OUT_MARK).exists():
            raise ContentError(f"{out.name}/ exists but was not made by build.py; not touching it")
        shutil.rmtree(out)
    out.mkdir()
    (out / OUT_MARK).write_text("")
    for name in SITE_FILES:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(
                src, out / name, ignore=lambda d, names: [n for n in names if n in NOT_COPIED]
            )
        elif src.is_file():
            shutil.copy2(src, out / name)
    (out / "data").mkdir()
    shutil.copy2(ROOT / LIVE_DATA, out / LIVE_DATA)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--drafts", action="store_true", help="also build drafts, for local preview")
    args = ap.parse_args()

    check_live_data()
    index_path = ROOT / "index.html"
    index_before = index_path.read_text(encoding="utf-8")
    index_html = fill_live(index_before)  # sentences read from results files
    listed_tracks = read_tracklist(index_html)
    if not listed_tracks:
        raise ContentError("no tracks found on the main page")
    metas = _read_track_pages()
    tracklist = _with_draft_tracks(listed_tracks, metas)
    ready = sorted((m for m in metas if m["ready"]), key=lambda m: m["track"])
    schema = json.loads((ROOT / SCHEMA_PATH).read_text(encoding="utf-8"))
    data_pages = read_data_pages(schema, index_html)  # tracks 22 to 26, always ready
    by_track = {m["track"]: m for m in data_pages}

    # The site itself only ever holds ready pages, with or without --drafts.
    site = SiteContext(tracklist, len(listed_tracks), dict(by_track, **_by_track(ready)))
    _write_site_pages(ready, data_pages, site)
    _write_sitemap(ready, data_pages)
    index_html = when_rows(index_html, metas, tracklist)
    new_index = link_rows(index_html, {m["track"]: m["slug"] for m in ready})
    if new_index != index_before:
        index_path.write_text(new_index, encoding="utf-8")
    if (ROOT / "index.drafts.html").exists():  # the old preview file
        (ROOT / "index.drafts.html").unlink()

    # The publishable site, assembled from SITE_FILES in _site/ (git-ignored); the workflow
    # publishes that folder. --drafts: the site again in _site-drafts/ with every page built
    # and linked from its main page. A plain build removes the preview.
    assemble_site(ROOT / SITE_DIR)
    check_pages(ROOT / SITE_DIR)
    _remove_preview()
    if args.drafts:
        preview_site = SiteContext(tracklist, site.listed, dict(by_track, **_by_track(metas)))
        _write_preview(preview_site, metas, data_pages, new_index)
    sys.stdout.write(_build_summary(metas, data_pages, with_preview=args.drafts))


def _read_track_pages() -> list[dict]:
    """Every track page's front matter: ready ones from content/tracks, drafts from
    content/drafts. No two may share a track number or a slug."""
    metas = []
    for folder, is_draft_dir in (("tracks", False), ("drafts", True)):
        for path in sorted((ROOT / "content" / folder).glob("*.md")):
            meta = read_page(path)
            if meta["ready"] and is_draft_dir:
                raise ContentError(
                    f"{path.name}: marked ready but still in content/drafts; move it to "
                    f"content/tracks"
                )
            if not meta["ready"] and not is_draft_dir:
                raise ContentError(
                    f"{path.name}: not ready, so it belongs in content/drafts (git-ignored)"
                )
            metas.append(meta)
    for key in ("track", "slug"):
        seen = [m[key] for m in metas]
        if len(set(seen)) != len(seen):
            raise ContentError(f"two content files share a {key}")
    return metas


def _with_draft_tracks(
    listed_tracks: list[tuple[int, str, str, str]], metas: list[dict]
) -> list[tuple[int, str, str, str]]:
    """The main page's tracklist, then any draft for a track not on it yet, by number. A
    ready page must be on the main page."""
    on_page = {t[0] for t in listed_tracks}
    tracklist = list(listed_tracks)
    for m in sorted(metas, key=lambda m: m["track"]):
        if m["track"] in on_page:
            continue
        if m["ready"]:
            raise ContentError(f"track {m['track']} is ready but not on the main page")
        if not m.get("side"):
            raise ContentError(
                f"{m['source'].name}: track {m['track']} is not on the main page, so it needs side:"
            )
        tracklist.append((m["track"], m["title"], *side_for(listed_tracks, m["side"])))
    return tracklist


def _by_track(metas: list[dict]) -> dict[int, dict]:
    return {m["track"]: m for m in metas}


def _write_site_pages(ready: list[dict], data_pages: list[dict], site: SiteContext) -> None:
    out_root = ROOT / "tracks"
    write_pages(out_root, ready, site)
    (out_root / ".gitignore").write_text(
        "# Written by build.py. Only pages marked ready may be committed; drafts stay "
        "local.\n*\n!.gitignore\n" + "".join(f"!/{m['slug']}/\n" for m in ready) + f"{OUT_MARK}\n",
        encoding="utf-8",
    )
    write_pages(ROOT / "lately", data_pages, site)
    (ROOT / "lately" / ".gitignore").write_text(
        f"# Written by build.py.\n{OUT_MARK}\n", encoding="utf-8"
    )


def _write_sitemap(ready: list[dict], data_pages: list[dict]) -> None:
    urls = (
        [SITE]
        + [f"{SITE}lately/{m['feed']}/" for m in data_pages]
        + [f"{SITE}tracks/{m['slug']}/" for m in ready]
    )
    (ROOT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"<url><loc>{u}</loc></url>\n" for u in urls)
        + "</urlset>\n",
        encoding="utf-8",
    )


def _remove_preview() -> None:
    preview = ROOT / PREVIEW_DIR
    if not preview.exists():
        return
    if not (preview / OUT_MARK).exists():
        raise ContentError(f"{PREVIEW_DIR}/ exists but was not made by build.py; not touching it")
    shutil.rmtree(preview)


def _write_preview(
    site: SiteContext, metas: list[dict], data_pages: list[dict], index_html: str
) -> None:
    """The site again in _site-drafts/, with every track page, drafts included, built and
    linked from its main page."""
    preview = ROOT / PREVIEW_DIR
    assemble_site(preview)
    write_pages(preview / "tracks", metas, site)
    write_pages(preview / "lately", data_pages, site)
    (preview / "index.html").write_text(
        link_rows(index_html, {m["track"]: m["slug"] for m in metas}), encoding="utf-8"
    )


def _build_summary(metas: list[dict], data_pages: list[dict], *, with_preview: bool) -> str:
    ready = sorted((m for m in metas if m["ready"]), key=lambda m: m["track"])
    drafts = [m for m in metas if not m["ready"]]
    summary = (
        f"built {len(data_pages)} lately page(s): "
        + ", ".join(m["feed"] for m in data_pages)
        + "\n"
        + f"built {len(ready)} page(s): "
        + ", ".join(f"{m['track']} {m['slug']}" for m in ready)
        + "\n"
    )
    if with_preview:
        return summary + (
            f"preview with {len(drafts)} draft(s) in {PREVIEW_DIR}/: "
            f"python3 -m http.server -d {PREVIEW_DIR} 8765 --bind 127.0.0.1\n"
        )
    if drafts:
        return summary + f"skipped {len(drafts)} draft(s); run with --drafts to preview them\n"
    return summary


if __name__ == "__main__":
    try:
        main()
    except ContentError as e:
        sys.exit(f"build.py: {e}")
