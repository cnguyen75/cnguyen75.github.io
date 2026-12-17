"""Tests for build.py's progress register. Run: python3 -m unittest discover tests"""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402 (import follows the sys.path insert of the repo root above)


NEVER_PUBLISHED = {
    "CLAUDE.md",
    "CODING-RULES.md",
    "DESIGN.md",
    "HANDOFF.md",
    "rules_check.py",
    "ruff.toml",
    ".prettierrc",
    ".editorconfig",
    "tests",
    "tools",
    "content",
    "README.md",
}
FRONT = {
    "track": "04",
    "slug": "demo-page",
    "title": "A study",
    "register": "progress",
    "ready": "false",
    "status_label": "manuscript in preparation",
    "with": "With Dr. Someone (Somewhere)",
    "link": "pre-registration | https://osf.io/example",
    "as_of": "2026-10-13",
    "when": "jun 2026 to present",
}
SECTIONS = {
    "question": "What is the question?",
    "approach": "STEPS:\n1. First | Do the first thing.\n2. Second | Do the second.\n\nSTATS:\n3 | "
    "cohorts | one primary",
    "where it stands": "Running.",
    "results": "Something shareable.",
    "what's next": "Finish.",
    "log": "2026-08-17 | First commit.\n2026-05 | A month-only entry.",
    "my role": "All of it.",
    "built with": "BUILT-WITH:\nlanguages and frameworks | Python",
}
TRACKLIST = [("04", "A study", "side b. research", "research")]


def page_text(
    front: dict | None = None,
    sections: dict | None = None,
    order: list[str] | None = None,
    drop: tuple[str, ...] = (),
) -> str:
    f = dict(FRONT, **(front or {}))
    s = dict(SECTIONS, **(sections or {}))
    names = [n for n in (order or build.PROGRESS_SECTIONS) if n not in drop]
    head = "\n".join(f"{k}: {v}" for k, v in f.items() if v is not None)
    return f"---\n{head}\n---\n\n" + "\n\n".join(f"## {n}\n\n{s[n]}" for n in names) + "\n"


class Progress(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def read(self, **kw: object) -> dict:
        path = self.dir / "04-demo-page.md"
        path.write_text(page_text(**kw), encoding="utf-8")
        return build.read_page(path)

    def render(self, **kw: object) -> str:
        meta = self.read(**kw)
        doc, _ = build.render(
            meta, build.SiteContext(list(TRACKLIST), len(TRACKLIST), {"04": meta})
        )
        return doc

    # Sections, in order: question, approach, where it stands, results (optional),
    # what's next, log (optional), built with (optional), my role (optional).
    def test_sections_must_come_in_order(self) -> None:
        self.render()  # the full set, in order, builds
        swapped = list(build.PROGRESS_SECTIONS)
        swapped[2], swapped[3] = swapped[3], swapped[2]
        with self.assertRaisesRegex(build.ContentError, "in order"):
            self.read(order=swapped)
        with self.assertRaisesRegex(build.ContentError, "in order"):
            self.read(drop=("question",))  # a required section is missing
        self.render(drop=("log",))  # log is optional, like results
        self.render(drop=("results", "log", "built with", "my role"))

    # BUILT-WITH: up to four fixed rows in a fixed order, a data row linked when it has a link;
    # an unknown label, a repeated label or a non-https link stops the build.
    def test_built_with(self) -> None:
        block = (
            "BUILT-WITH:\nmade with | the audit, with an AI coding agent working to my brief\ndata | A public set | https://example.org/data\n"
            "languages and frameworks | Python, NumPy\nattribution | Used under CC BY 4.0.\ncode | Code and README | https://github.com/x/y"
        )
        doc = self.render(sections={"built with": block})
        # One grid, rows in the fixed order, each labelled by its class; rows not given are left
        # out.
        self.assertRegex(
            doc,
            r'<dl data-secs="[\d.]+" class="tp-built"><div class="tp-built-row tp-built-row--code"><dt>code</dt><dd><a href="https://github\.com/x/y" target="_blank" rel="noopener">Code and README</a></dd></div>'
            r'<div class="tp-built-row tp-built-row--languages-and-frameworks"><dt>languages and '
            r"frameworks</dt><dd>Python, NumPy</dd></div>"
            r'<div class="tp-built-row tp-built-row--data"><dt>data</dt><dd><a href="https://example\.org/data" target="_blank" rel="noopener">A public set</a></dd></div>'
            r'<div class="tp-built-row tp-built-row--attribution"><dt>attribution</dt><dd>Used '
            r"under CC BY 4\.0\.</dd></div>"
            r'<div class="tp-built-row tp-built-row--made-with"><dt>made with</dt><dd>the audit, '
            r"with an AI coding agent working to my brief</dd></div></dl>",
        )
        self.assertNotIn("tp-built-row--compute", doc)
        for bad in (
            "models | SmolLM2",
            "data | x\ndata | y",
            "data | x | http://example.org",
            "compute |",
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(build.ContentError, "BUILT-WITH"):
                self.render(sections={"built with": "BUILT-WITH:\n" + bad})
        with self.assertRaisesRegex(build.ContentError, "nothing else"):
            self.render(sections={"built with": block + "\n\nA sentence of prose."})

    # "where it stands" carries the as_of stamp next to its heading.
    def test_where_it_stands_shows_as_of(self) -> None:
        doc = self.render()
        label = re.search(
            r'<h2 class="tp-section-label" id="where-it-stands-h">(.*?)</h2>', doc
        ).group(1)
        self.assertIn('as of <time datetime="2026-10-13">13 Oct 2026</time>', label)
        with self.assertRaisesRegex(build.ContentError, "as_of"):
            self.read(front={"as_of": "13 October 2026"})

    # ## results and ## log are optional; when absent there is no empty block, no placeholder
    # and no chapter in the reading bar.
    def test_results_omitted_when_absent(self) -> None:
        for name in ("results", "log"):
            with self.subTest(section=name):
                self.assertIn(f'id="{name}"', self.render())
                doc = self.render(drop=(name,))
                self.assertNotIn(f'id="{name}"', doc)
                self.assertNotIn(f">{name}<", doc)
                self.assertNotIn(name, re.sub(r"<head>.*?</head>", "", doc, flags=re.S).lower())
                chapters = re.findall(r'<span class="tp-seg-name">([^<]+)</span>', doc)
                self.assertEqual(
                    chapters,
                    [t.replace("'", "&#x27;") for t in build.PROGRESS_SECTIONS if t != name],
                )

    # ## log: "YYYY-MM-DD | text" or "YYYY-MM | text", a dated list in file order; nothing else.
    def test_log_lines(self) -> None:
        doc = self.render()
        items = re.findall(
            r'<time class="tp-log-date" datetime="([^"]+)">([^<]+)</time><span '
            r'class="tp-log-text">([^<]+)</span>',
            doc,
        )
        self.assertEqual(
            items,
            [
                ("2026-08-17", "17 Aug 2026", "First commit."),
                ("2026-05", "May 2026", "A month-only entry."),
            ],
        )
        for bad in (
            "17 Aug 2026 | wrong date format",
            "2026-08-17 - no bar",
            "Just a sentence.",
            "2026-13 | no such month",
            "2026-02-30 | no such day",
            "- 2026-08-17 | a list item",
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(build.ContentError, "log"):
                self.render(sections={"log": "2026-08-17 | Fine.\n" + bad})

    # Front matter: with (under the title), link "label | url" (optional), status_label, as_of.
    def test_front_matter(self) -> None:
        doc = self.render()
        hero = re.search(r'<section class="tp-hero".*?</section>', doc, re.S).group(0)
        self.assertRegex(
            hero,
            r'</h1></div>\n<p class="tp-with">With Dr\. Someone \(Somewhere\)</p>\n'
            r'<p class="tp-link"><a href="https://osf\.io/example" target="_blank" rel="noopener">pre-registration →</a></p>',
        )
        self.assertIn('<span class="tp-badge">status: manuscript in preparation</span>', doc)
        self.assertNotIn("tp-link", self.render(front={"link": None}))
        # one_line, when given, is the page description and the hero's first line, above with:.
        doc = self.render(front={"one_line": "A one-line summary."})
        self.assertIn('<meta name="description" content="A one-line summary.">', doc)
        self.assertIn(
            '</h1></div>\n<p class="tp-lede">A one-line summary.</p>\n<p class="tp-with">', doc
        )
        self.assertIn('<meta name="description" content="What is the question?">', self.render())
        with self.assertRaisesRegex(build.ContentError, "link"):
            self.read(front={"link": "https://osf.io/example"})
        for key in ("with", "as_of"):
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(build.ContentError, f"missing {key}"),
            ):
                self.read(front={key: None})
        # when: (the months) ends the kicker on sides B and C, and a page there can't do without it.
        self.assertIn(
            '<p class="tp-kicker">side b. research · track 04 of 1 · <span class="track-when">jun '
            "2026 to present</span></p>",
            doc,
        )
        with self.assertRaisesRegex(build.ContentError, "needs when:"):
            self.render(front={"when": None})
        with self.assertRaisesRegex(build.ContentError, "when: is the months"):
            self.read(front={"when": "Aug 2026 — present"})

    # A line beginning HELD: is a flagged note in drafts and fails the build when ready: true.
    def test_held(self) -> None:
        held = {"where it stands": "Running.\n\nHELD: a number waiting on sign-off."}
        doc = self.render(sections=held)
        self.assertRegex(
            doc,
            r'<p data-secs="[\d.]+" class="tp-held"><span class="tp-held-note"><span '
            r'class="tp-held-flag">held: '
            r"needs a collaborator's agreement</span> a number waiting on sign-off\.</span></p>",
        )
        with self.assertRaisesRegex(build.ContentError, "HELD"):
            self.render(sections=held, front={"ready": "true"})
        self.render(front={"ready": "true"})  # the same page without the note builds as ready
        # Held text that starts mid-paragraph is flagged from HELD: on, and blocks ready too.
        inline_held = {"where it stands": "Shareable part. HELD: the rest waits."}
        self.assertRegex(
            self.render(sections=inline_held),
            r'<p data-secs="[\d.]+">Shareable part\. <span class="tp-held-note"><span '
            r'class="tp-held-flag">',
        )
        with self.assertRaisesRegex(build.ContentError, "HELD"):
            self.render(sections=inline_held, front={"ready": "true"})

    # Everything else works as in the other registers: components, the reading bar,
    # the play control and reading-time stamps.
    def test_shared_features(self) -> None:
        doc = self.render()
        self.assertRegex(doc, r'<div data-secs="[\d.]+" class="tp-steps">')
        self.assertRegex(doc, r'<div data-secs="[\d.]+" class="stats stats--row">')
        self.assertEqual(
            len(re.findall(r'<a class="tp-seg" href="#', doc)), len(build.PROGRESS_SECTIONS)
        )
        self.assertIn(
            '<button type="button" class="tp-play control" aria-describedby="tp-play-help">', doc
        )  # the play control, in the site's one control style
        self.assertIn('<span class="tp-clock">', doc)
        self.assertRegex(
            doc, r'<span class="tp-seg-time">0:00</span><span class="tp-seg-name">question</span>'
        )
        self.assertRegex(doc, r'id="approach-h">\d+:\d\d · approach</h2>')

    # [text](track:NN) links another track's page under the previous/next rule: a draft
    # links any page built with it; a ready page links only ready pages; otherwise text.
    def test_track_links(self) -> None:
        line = "See [the other page](track:15) for more."
        other = {"slug": "other-page", "ready": False}

        def render_with(pages: dict[int, dict], *, ready_self: bool) -> str:
            meta = self.read(
                sections={"what's next": line}, front={"ready": "true" if ready_self else "false"}
            )
            tl = TRACKLIST + [("15", "Other", "side b. research", "research")]
            doc, _ = build.render(meta, build.SiteContext(tl, len(tl), dict(pages, **{"04": meta})))
            return doc

        self.assertIn(
            '<a href="../other-page/">the other page</a>',
            render_with({"15": other}, ready_self=False),
        )
        self.assertIn("See the other page for more.", render_with({"15": other}, ready_self=True))
        self.assertIn(
            '<a href="../other-page/">the other page</a>',
            render_with({"15": dict(other, ready=True)}, ready_self=True),
        )
        self.assertIn(
            "See the other page for more.", render_with({}, ready_self=False)
        )  # not built: text only

    # part: marks one page of a two-part story. Its hero shows the label and links the
    # other part under the same rule as previous and next.
    def test_two_part_story(self) -> None:
        other = {"slug": "other-page", "ready": False, "title": "Other", "part_label": "part two"}

        def render_with(pages: dict[int, dict], *, ready_self: bool) -> re.Match[str] | None:
            meta = self.read(
                front={"part": "part one | 12", "ready": "true" if ready_self else "false"}
            )
            tl = TRACKLIST + [("12", "Other", "side b. research", "research")]
            doc, _ = build.render(meta, build.SiteContext(tl, len(tl), dict(pages, **{"04": meta})))
            return re.search(
                r'<nav class="tp-part tp-part-bar" aria-label="Two parts">(.*?)</nav>', doc
            ).group(1)

        # A two-segment bar: this page's part filled, the other a link only when its page is
        # linkable.
        mine = '<span class="tp-part-seg is-current" aria-current="page">part one of two</span>'
        link = mine + '<a class="tp-part-seg" href="../other-page/">part two of two</a>'
        plain = mine + '<span class="tp-part-seg">part two of two</span>'
        self.assertEqual(render_with({"12": other}, ready_self=False), link)
        self.assertEqual(render_with({"12": other}, ready_self=True), plain)  # other part not ready
        self.assertEqual(render_with({"12": dict(other, ready=True)}, ready_self=True), link)
        self.assertEqual(render_with({}, ready_self=False), plain)
        self.assertNotIn("tp-part", self.render())
        # Part two's bar keeps part one first.
        meta = self.read(front={"part": "part two | 12"})
        doc, _ = build.render(
            meta,
            build.SiteContext(
                TRACKLIST + [("12", "Other", "side b. research", "research")], 2, {"04": meta}
            ),
        )
        self.assertIn(
            '<span class="tp-part-seg">part one of two</span><span class="tp-part-seg is-current" '
            'aria-current="page">part two of two</span>',
            doc,
        )
        for bad in ("part one", "part one | twelve", " | 12"):
            with self.assertRaisesRegex(build.ContentError, "part must be"):
                self.read(front={"part": bad})

    # The two research pages (10, 11) sit together on side B and the two NBA pages (17, 18)
    # on side C, each row labelled with its part; LLM 20 Questions closes side C as 21.
    def test_main_page_parts(self) -> None:
        index = (build.ROOT / "index.html").read_text(encoding="utf-8")
        tracks = build.read_tracklist(index)
        self._assert_research_and_project_titles(tracks)
        self.assertEqual(index.count("side c. projects"), 1)
        self._assert_part_pairs_link_each_other(index)
        # Every side B and C row shows its months (when: in the content file) under the title; side
        # A and the lately cards carry none.
        whens = dict(
            re.findall(
                r'<span class="track-no">(\d\d)</span>\s*<div class="track-body"><h3 '
                r'class="track-title"[^>]*>[^<]+</h3><span class="track-when">([^<]+)</span>',
                index,
            )
        )
        self.assertEqual(sorted(whens), [f"{n:02d}" for n in range(9, 22)])
        self.assertEqual(whens["09"], "jun 2026 to present")
        for f in list(build.ROOT.glob("content/tracks/*.md")) + list(
            build.ROOT.glob("content/drafts/*.md")
        ):
            meta = build.read_page(f)
            if meta["track"] in whens:
                self.assertEqual(whens[meta["track"]], meta["when"], f.name)
        self.assertEqual(build.when_rows(index, [meta], tracks), index)  # idempotent
        self.assertEqual(
            build.when_rows(index, [dict(meta, track="01")], tracks), index
        )  # never on side A
        self.assertEqual(index.count('class="track-part"'), 4)
        self.assertEqual(
            len(re.findall(r'<span class="track-part">part (?:one|two) of two · ', index)), 4
        )  # no dates in the part labels

    def _assert_research_and_project_titles(self, tracks: list) -> None:
        research = {n: t for n, t, _, side in tracks if side == "research"}
        self.assertEqual(list(research), ["09", "10", "11", "12", "13", "14"])
        self.assertEqual(research["10"], "Train it in a quarter of the memory")
        self.assertEqual(research["11"], "Does the guarantee survive more options?")
        self.assertEqual(research["12"], "Sleep validation study")
        projects = {n: t for n, t, _, side in tracks if side == "projects"}
        self.assertEqual(list(projects), ["15", "16", "17", "18", "19", "20", "21"])
        self.assertEqual(projects["17"], "Why did they take that shot?")
        self.assertEqual(projects["18"], "A foot of space is worth eight seconds")
        self.assertEqual(projects["21"], "LLM 20 Questions")

    def _assert_part_pairs_link_each_other(self, index: str) -> None:
        # Each pair is two plain rows, no panel or series header, the part labels linking each
        # other.
        for first, second in (("10", "11"), ("17", "18")):
            self.assertRegex(
                index,
                rf'<span class="track-no">{first}</span>\s*<div class="track-body"><h3 '
                rf'class="track-title">[^<]+</h3>'
                rf'<span class="track-when">[^<]+</span><span class="track-part">part one of two · '
                rf'<(?:a class="track-part-link" href|span class="track-part-link" data-href)='
                rf'"#track-{second}">continues in {second} →</(?:a|span)></span>',
            )
            self.assertRegex(
                index,
                rf'<(?:div|a) class="track track--wrap"[^>]*id="track-{second}">\s*<span '
                rf'class="track-no">{second}</span>\s*<div class="track-body"><h3 '
                rf'class="track-title">[^<]+</h3>'
                rf'<span class="track-when">[^<]+</span><span class="track-part">part two of two · '
                rf'<(?:a class="track-part-link" href|span class="track-part-link" data-href)='
                rf'"#track-{first}">← follows {first}</(?:a|span)></span>',
            )
        self.assertNotIn("series", index)

    # Side A (work) is three employers, newest first, each under a side-intro line "Title,
    # Employer, dates": Athena's six rows 01 to 06, Zeta Global 07 and NationBuilder 08, every
    # one a numbered track (number, title, description) with an anchor and no page, link,
    # status, part or date line of its own.
    def test_main_page_work_rows(self) -> None:
        index = (build.ROOT / "index.html").read_text(encoding="utf-8")
        work = [(n, t) for n, t, _, side in build.read_tracklist(index) if side == "work"]
        self.assertEqual(
            work,
            [
                ("01", "Evaluation platform for LLM agents"),
                ("02", "Making model outputs reliable enough to act on"),
                ("03", "Underwriting and follow-up agents"),
                ("04", "Co-borrower and joint applications"),
                ("05", "Mobile banking apps"),
                ("06", "Disclosure timing and compliance"),
                ("07", "Supervisor agent and multi-vendor assistant platform"),
                ("08", "Election-document extraction and relevance ranking"),
            ],
        )
        section = re.search(r'<section class="side" id="work".*?</section>', index, re.S).group(0)
        self.assertIn('<h2 class="side-label" id="work-label">side a. work</h2>', section)
        intros = re.findall(r'<p class="side-intro">([^<]+)</p>', section)
        self.assertEqual(
            intros,
            [
                "Founding AI Engineer, Athena Money, November 2025 to present",
                "Data Science and Generative AI Intern, Zeta Global, June to August 2025",
                "Capstone, then AI Research Intern, NationBuilder, January to November 2025",
            ],
        )
        athena_block = section[: section.index(intros[1])]
        self.assertEqual(athena_block.count("Athena"), 1)
        # Athena is named once in the visible page (the body, not the meta tags in the head):
        # the employer line, and not the NationBuilder description.
        body = index[index.index("<body") :]
        self.assertEqual(body.count("Athena"), 1)
        self.assertNotIn("<a ", section)
        self.assertNotIn("previously", index)
        for cls in ("track-ext", "track-meta", "track-part", "track-when", "track--dated"):
            self.assertNotIn(cls, section)
        self._assert_work_row_markup(section, work)
        self._assert_work_rows_have_no_pages(work)

    def _assert_work_row_markup(self, section: str, work: list) -> None:
        for n, _ in work:
            self.assertRegex(
                section,
                rf'<div class="track track--wrap" id="track-{n}">\s*<span '
                rf'class="track-no">{n}</span>\s*'
                rf'<div class="track-body"><h3 class="track-title">[^<]+</h3><span '
                rf'class="track-desc">',
            )
        self.assertEqual(section.count('<ul class="track-points">'), 2)
        # The Athena rows are one description each, two or three sentences, with no bullet list.
        for n in ("01", "02", "03", "04", "05", "06"):
            row = re.search(rf'id="track-{n}">.*?</div>\n</div>', section, re.S).group(0)
            self.assertNotIn("track-points", row, n)
            desc = re.search(r'<span class="track-desc">([^<]+)</span>', row).group(1)
            self.assertGreaterEqual(len(re.findall(r"[.!?](\s|$)", desc)), 2, n)

    def _assert_work_rows_have_no_pages(self, work: list) -> None:
        for f in (build.ROOT / "content").glob("*/*.md"):  # side A has no pages or drafts
            self.assertNotRegex(f.read_text(encoding="utf-8").split("\n---\n")[0], r"\nside: a\b")
        for n, _ in work:  # /01 to /08 redirect to the row
            stub = (build.ROOT / n / "index.html").read_text(encoding="utf-8")
            self.assertIn(f'content="0; url=/#track-{n}"', stub)

    # Every page ends with "Views are my own." and the cookie-free counting line: the main page's
    # contact column and the built pages' foot.
    def test_views_note(self) -> None:
        index = (build.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn(
            '</nav>\n<p class="views-note">Views are my own.</p>\n'
            '<p class="views-note">Page views are counted without cookies.</p>',
            index,
        )
        self.assertIn(
            '<footer class="page-foot"><p class="views-note">Views are my own.</p>\n'
            '<p class="views-note">Page views are counted without cookies.</p></footer>',
            self.render(),
        )

    # A row's live sentence is a template filled from the track's results file at build time.
    # {decisions:matched} reads the counted decisions' match flags ("all N", or "N of M"),
    # {decisions:unchecked} adds ", K not yet checked" for null flags, {as_of:asof} is the
    # "as of" clause. No date: the clause is left out. No decisions: the sentence is.
    def test_fill_live(self) -> None:
        template = (
            "twin: {decisions:matched} decisions since its clock started "
            "match{decisions:unchecked}, {as_of:asof}and it failed."
        )
        row = (
            f'<span class="track-live" data-src="paper-trader/demo.json" '
            f'data-template="{template}">old text</span>'
        )
        content = self.dir / "content"

        def fill(data: dict, tpl: str = template) -> re.Match[str] | None:
            (content / "drafts" / "paper-trader").mkdir(parents=True, exist_ok=True)
            (content / "drafts" / "paper-trader" / "demo.json").write_text(
                json.dumps(data), encoding="utf-8"
            )
            return re.search(
                r">([^<]*)</span>", build.fill_live(row.replace(template, tpl), content)
            ).group(1)

        decisions = [
            {"date": "2026-08-27", "voided": True, "match": True},
            {"date": "2026-09-02", "match": True},
            {"date": "2026-09-03", "match": True},
            {"date": "2026-09-04", "match": True},
            {"date": "2026-10-12", "match": True},
        ]
        full = {
            "as_of": "2026-10-12",
            "clock_start": {"first_fill": "2026-09-04", "equity_base_snapshot": "2026-09-03"},
            "decisions": decisions,
        }
        self._assert_clock_start_drops_earlier_decisions(fill, full)
        self._assert_one_unmatched_decision(fill, full, decisions)
        self._assert_unchecked_counts_and_dates(fill, full, decisions)
        self._assert_no_data_fills_nothing(fill, row, content, template)
        self._assert_main_page_live_row()

    def _assert_clock_start_drops_earlier_decisions(self, fill: Callable, full: dict) -> None:
        self.assertEqual(
            fill(full),
            "twin: all 3 decisions since its clock started match, as of 12 October 2026, and it "
            "failed.",
        )
        self.assertEqual(
            fill(dict(full, clock_start={"first_fill": "2026-09-04"})),
            "twin: all 2 decisions since its clock started match, as of 12 October 2026, and it "
            "failed.",
        )
        self.assertEqual(
            fill(dict(full, clock_start=None)),
            "twin: all 4 decisions since its clock started match, as of 12 October 2026, and it "
            "failed.",
        )

    def _assert_one_unmatched_decision(self, fill: Callable, full: dict, decisions: list) -> None:
        one_null = dict(full, decisions=decisions[:4] + [{"date": "2026-10-12", "match": None}])
        self.assertEqual(
            fill(one_null),
            "twin: 2 of 3 decisions since its clock started match, 1 not yet checked, as of 12 "
            "October 2026, and it failed.",
        )
        one_false = dict(full, decisions=decisions[:4] + [{"date": "2026-10-12", "match": False}])
        self.assertEqual(
            fill(one_false),
            "twin: 2 of 3 decisions since its clock started match, as of 12 October 2026, and it "
            "failed.",
        )

    def _assert_unchecked_counts_and_dates(
        self, fill: Callable, full: dict, decisions: list
    ) -> None:
        both = dict(
            full,
            decisions=decisions[:4]
            + [{"date": "2026-10-12", "match": False}, {"date": "2026-10-13", "match": None}],
        )
        self.assertEqual(
            fill(both),
            "twin: 2 of 4 decisions since its clock started match, 1 not yet checked, as of 12 "
            "October 2026, and it failed.",
        )
        self.assertEqual(
            fill(dict(full, as_of=None)),
            "twin: all 3 decisions since its clock started match, and it failed.",
        )
        # The other count kinds: numbers alone, every entry (voided ones included), and the matched
        # of every entry.
        counts = (
            "{decisions:total} sessions, {decisions:voided} voided, "
            "{decisions:matched_count} "
            "matched, {decisions:unchecked_count} unchecked, {decisions:ratio_all} "
            "overall, {as_of:date}"
        )
        self.assertEqual(
            fill(both, counts),
            "6 sessions, 1 voided, 2 matched, 1 unchecked, 4 of 6 overall, 12 October 2026",
        )
        self.assertEqual(
            fill(full, counts),
            "5 sessions, 1 voided, 3 matched, 0 unchecked, 5 of 5 overall, 12 October 2026",
        )
        self.assertEqual(
            fill(dict(full, as_of="12 Oct 2026")),
            "twin: all 3 decisions since its clock started match, and it failed.",
        )

    def _assert_no_data_fills_nothing(
        self, fill: Callable, row: str, content: Path, template: str
    ) -> None:
        self.assertEqual(fill({"as_of": "2026-10-12"}), "")  # no decisions: no sentence
        shutil.rmtree(content)
        self.assertIn(">" + "</span>", build.fill_live(row, content))  # no file: nothing
        self.assertIn(
            f'data-template="{template}"', build.fill_live(row, content)
        )  # the template stays

    def _assert_main_page_live_row(self) -> None:
        index = (build.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertRegex(
            index,
            r'<span class="track-live" data-src="paper-trader/demo.json" data-template="Its '
            r"successor runs "
            r'[^"]*\{decisions:matched\}[^"]*\{decisions:unchecked\}[^"]*\{as_of:asof\}[^"]*">'
            r"(Its successor runs on a paper account against a simulated twin: (all \d+|\d+ of "
            r"\d+) decisions since its clock started match(, \d+ not yet checked)?, (as of \d+ "
            r"[A-Z][a-z]+ \d{4}, )?and it has already failed two of its own criteria\.)?</span>",
        )

    # A page with live: fills the same placeholders from a file in its asset folder; a line
    # whose count cannot be filled is dropped, a missing date leaves its text out.
    def test_live_page(self) -> None:
        assets = self.dir / "demo-page"
        assets.mkdir()
        stats = (
            "STATS:\n{decisions:ratio} | decisions matching the twin{decisions:unchecked} | "
            "{as_of:asofnote}\n3 | other | kept"
        )

        def render_with(data: dict) -> list[str]:
            (assets / "demo.json").write_text(json.dumps(data), encoding="utf-8")
            doc = self.render(front={"live": "demo.json"}, sections={"results": stats})
            return re.findall(r'<div class="stat">(.*?)</div></div>', doc.split('id="results"')[1])

        data = {
            "as_of": "2026-10-12",
            "decisions": [
                {"date": "2026-09-03", "match": True},
                {"date": "2026-09-10", "match": None},
                {"date": "2026-09-11", "voided": True},
            ],
        }
        self.assertEqual(
            render_with(data)[0],
            '<div class="stat-label">decisions matching the twin, 1 not yet checked</div><div '
            'class="stat-value">1 of 2</div><div class="stat-note">as of 12 October 2026',
        )
        self.assertEqual(
            render_with(dict(data, as_of=None))[0],
            '<div class="stat-label">decisions matching the twin, 1 not yet checked</div><div '
            'class="stat-value">1 of 2',
        )  # no note
        rows = render_with({"as_of": "2026-10-12"})
        self.assertEqual(len(rows), 1)  # the live row is dropped, the other kept
        self.assertIn("kept", rows[0])
        with self.assertRaisesRegex(build.ContentError, "rows are"):
            self.render(
                front={"live": "demo.json"},
                sections={"results": "STATS:\n{decisions:ratio} | only row"},
            )  # dropped: an empty block

    # Side D: no sample data and no badge for it; the footer names the pipeline as private,
    # unlinked.
    def test_main_page_lately_text(self) -> None:
        index = (build.ROOT / "index.html").read_text(encoding="utf-8")
        for word in ("sample data", "sample-badge", "lately.sample", "lately-sample"):
            self.assertNotIn(word, index)
        self.assertIn(
            '<footer class="lately-foot"><span class="lately-pipeline">pipeline: private</span>',
            index,
        )
        self.assertNotIn("github.com/cnguyen75/lately", index)
        self.assertIn(
            "With Dr. Roberto Benzo and Dr. Peter Washington. Models that predict when someone "
            "will answer a health prompt are scored with a pooled metric that mostly compares "
            "different people, so it rewards knowing who tends to respond; within-person "
            "discrimination, the part an intervention needs, is much weaker. Backed by a "
            "pre-registered personalisation study; results in the manuscript in preparation.",
            index,
        )
        meta = self.read()
        doc, _ = build.render(meta, build.SiteContext(list(TRACKLIST), 1, {"04": meta}))
        self.assertNotIn("sample-badge", doc)

    # FIGURE: ALT: gives the text alternative for an SVG without a <title>; OVERLAY: inlines
    # the figure and draws a second SVG's contents over it, leaving the figure file as it is.
    def test_svg_rules_scoped_to_the_figure(self) -> None:
        self.assertEqual(
            build.scope_css("#old { display: none; }\n* {fill: red}", "tp-svg-1"),
            "#tp-svg-1 #old {display: none;}\n#tp-svg-1 * {fill: red}",
        )
        svg, rules = build.hoist_style_attributes(
            '<svg><g style="fill: red"><p style="fill: red"/></g></svg>'
        )
        self.assertEqual(svg, '<svg><g data-s="1"><p data-s="1"/></g></svg>')
        self.assertEqual(rules, '.tp-chart-svg [data-s="1"] {fill: red}')

    def test_figure_alt_and_overlay(self) -> None:
        assets = self.dir / "demo-page" / "f"
        assets.mkdir(parents=True)
        (assets / "plot.svg").write_text(
            '<?xml version="1.0"?>\n<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN"\n  "x.dtd">\n'
            '<svg width="10pt" height="5pt" viewBox="0 0 10 5"><g id="old">old label</g></svg>'
        )
        (assets / "fix.svg").write_text(
            '<svg viewBox="0 0 10 5"><style>#old { display: none; }</style><text>new '
            "label</text></svg>"
        )
        fig = "FIGURE: demo-page/f/plot.svg\nALT: A plot.\nCAPTION: fig. 1 · a plot."
        doc = self.render(sections={"results": fig})
        self.assertIn('<img src="f/plot.svg" alt="A plot." width="10" height="5"', doc)
        with self.assertRaisesRegex(build.ContentError, "ALT"):
            self.render(
                sections={"results": "FIGURE: demo-page/f/plot.svg\nCAPTION: fig. 1 · a plot."}
            )
        doc = self.render(
            sections={"results": fig.replace("CAPTION", "OVERLAY: demo-page/f/fix.svg\nCAPTION")}
        )
        self.assertRegex(
            doc,
            r'<svg class="tp-chart-svg" id="tp-svg-1" role="img" aria-label="A plot\." '
            r'focusable="false" viewBox="0 0 10 5">'
            r'<g id="old">old label</g><text>new '
            r"label</text></svg>",
        )
        self.assertIn('<link rel="stylesheet" href="figures.css">', doc)
        results = doc.split('id="results"')[1].split("</section>")[0]
        self.assertNotIn("<img", results)
        self.assertIn(
            "old label", (assets / "plot.svg").read_text()
        )  # the file itself is untouched
        # A ::: figure's description: lines are the diagram as text, visually hidden with no
        # control.
        (assets / "d.svg").write_text('<svg viewBox="0 0 10 5"><title>A diagram</title></svg>')
        doc = self.render(
            sections={
                "results": "::: figure demo-page/f/d.svg\ncaption: a diagram\nalt: A "
                "diagram.\ndescription: Box A feeds box B.\ndescription: Box B feeds "
                "C.\n:::"
            }
        )
        self.assertIn(
            '<div class="tp-text-alt sr-only"><p>The diagram as text</p><ol><li>Box A feeds box '
            "B.</li><li>Box B feeds C.</li></ol></div></figure>",
            doc,
        )
        self.assertNotIn("<details", doc)

    def test_bars_with_a_negative_get_a_zero_line(self) -> None:
        doc = self.render(sections={"results": "::: bars Change by arm\nA | 3\nB | -2\n:::"})
        self.assertIn('<span class="bar-zero" data-left="40.0"></span>', doc)
        self.assertIn('<div class="bar bar--neg"><span class="bar-label">B</span>', doc)
        self.assertIn('<span class="bar-fill" data-left="0.0" data-width="40.0">', doc)
        self.assertIn('<span class="bar-fill" data-left="40.0" data-width="60.0">', doc)
        plain = self.render(sections={"results": "::: bars Counts\nA | 3\nB | 2\n:::"})
        self.assertNotIn("bar-zero", plain)
        self.assertIn('<span class="bar-fill" data-width="66.7">', plain)

    # DEMO: takes one or more data files; the first is data-src, the rest data-more.
    def test_demo_files(self) -> None:
        assets = self.dir / "demo-page"
        assets.mkdir()
        for f in ("a.json", "b.json", "demo.js"):
            (assets / f).write_text("{}")
        doc = self.render(
            sections={
                "results": "DEMO: demo-page/a.json demo-page/b.json\nATTRIBUTION: Data from "
                "somewhere."
            }
        )
        self.assertIn('<div class="tp-demo" data-src="a.json" data-more="b.json"', doc)
        self.assertIn('<p class="tp-attribution">Data from somewhere.</p>', doc)
        self.assertIn(
            'data-src="a.json" aria-live',
            self.render(sections={"results": "DEMO: demo-page/a.json"}),
        )

    # LINKS: rows 'label | https://...' become a short list of links.
    def test_links(self) -> None:
        doc = self.render(
            sections={
                "my role": "All of it.\n\nLINKS:\nCode | https://example.com/code\nThe record | https://example.com/r"
            }
        )
        self.assertRegex(
            doc,
            r'<ul data-secs="[\d.]+" class="tp-links"><li><a href="https://example\.com/code" target="_blank" rel="noopener">Code →</a></li>'
            r'<li><a href="https://example\.com/r" target="_blank" rel="noopener">The record →</a></li></ul>',
        )
        for bad in ("Code | http://example.com", "https://example.com", " | https://example.com"):
            with self.subTest(bad=bad), self.assertRaisesRegex(build.ContentError, "LINKS"):
                self.render(sections={"my role": "LINKS:\n" + bad})

    # PAPERS: a titled list under the results, each entry "Authors (year). Title. arXiv:id" with the
    # id linked to the abstract and an optional note; a bad id, year or short row stops the build.
    def test_papers(self) -> None:
        papers = (
            "PAPERS:\n1706.03762 | A. Author and B. Other | 2017 | A Title\n2110.02861 | C. "
            "Third | 2021 | Another | block size 256 here"
        )
        papers_list = (
            r'<ul class="tp-papers-list">'
            r'<li>A\. Author and B\. Other \(2017\)\. <cite>A Title</cite>\. <a href="https://arxiv\.org/abs/1706\.03762" target="_blank" rel="noopener">arXiv:1706\.03762</a>\.</li>'
            r'<li>C\. Third \(2021\)\. <cite>Another</cite>\. <a href="https://arxiv\.org/abs/2110\.02861" target="_blank" rel="noopener">arXiv:2110\.02861</a>\. <span class="tp-paper-note">block size 256 here</span></li></ul>'
        )
        # The list is the grid's papers row, between compute and attribution.
        doc = self.render(
            sections={
                "built with": "BUILT-WITH:\nlanguages and frameworks | Python\nattribution | CC BY "
                "4.0.\n\n" + papers
            }
        )
        self.assertRegex(
            doc,
            r'<dd>Python</dd></div><div class="tp-built-row '
            r'tp-built-row--papers"><dt>papers</dt><dd>'
            + papers_list
            + r'</dd></div><div class="tp-built-row tp-built-row--attribution">',
        )
        self.assertEqual(doc.count("tp-built"), doc.count("tp-built-row") + 1)  # one grid
        # A papers | text row (references without arXiv ids) follows the list in the same row.
        doc = self.render(
            sections={
                "built with": "BUILT-WITH:\npapers | Skinner (2011) for the form\n\n" + papers
            }
        )
        self.assertRegex(
            doc,
            r"<dt>papers</dt><dd>"
            + papers_list
            + r"<p>Skinner \(2011\) for the form</p></dd></div></dl>",
        )
        self._assert_papers_outside_built_with(papers, papers_list)

    def _assert_papers_outside_built_with(self, papers: str, papers_list: str) -> None:
        # Without a BUILT-WITH: block the list is a grid of its own; outside built with it stops the
        # build.
        self.assertRegex(
            self.render(sections={"built with": papers}),
            r'<dl data-secs="[\d.]+" class="tp-built"><div class="tp-built-row '
            r'tp-built-row--papers"><dt>papers</dt><dd>' + papers_list,
        )
        with self.assertRaisesRegex(build.ContentError, "belongs in the built with section"):
            self.render(sections={"results": "Found.\n\n" + papers})
        for bad in (
            "1706.037 | A | 2017 | T",
            "1706.03762 | A | 17 | T",
            "1706.03762 | A | 2017",
            "1706.03762 | | 2017 | T",
        ):
            with self.subTest(bad=bad), self.assertRaisesRegex(build.ContentError, "PAPERS"):
                self.render(sections={"built with": "PAPERS:\n" + bad})

    # Main-page rows: a row whose page is built is one link (number, title, description,
    # status); others stay plain <div>s with no label. Idempotent; an external-link row
    # can't be linked to a page.
    def test_main_page_rows(self) -> None:
        index = (
            '<div class="track track--wrap">\n<span class="track-no">04</span>\n<div '
            'class="track-body">'
            '<h3 class="track-title">A study</h3><span class="track-desc">About it.</span></div>\n'
            '<span class="track-meta track-meta--status">in progress</span>\n</div>\n'
            '<div class="track track--wrap">\n<span class="track-no">05</span>\n<div '
            'class="track-body">'
            '<h3 class="track-title">Another</h3></div>\n</div>\n'
        )
        linked = build.link_rows(index, {"04": "demo-page"})
        self.assertIn(
            '<a class="track track--wrap" href="tracks/demo-page/" data-page="demo-page">\n<span '
            'class="track-no">04</span>',
            linked,
        )
        self.assertIn(
            '<span class="track-meta track-meta--status">in progress</span>\n</a>', linked
        )
        self.assertEqual(linked.count("<a "), 1)  # one anchor for the whole row; 05 stays plain
        self.assertNotIn("→", linked)
        self.assertEqual(build.link_rows(linked, {"04": "demo-page"}), linked)
        self.assertEqual(build.link_rows(linked, {}), index)
        self._assert_external_link_waits_while_linked(index)
        self._assert_part_link_is_text_while_linked(index)
        self._assert_row_id_survives_linking(index)

    def _assert_external_link_waits_while_linked(self, index: str) -> None:
        # A row's secondary external link shows while it has no page, waits in data
        # attributes while the row is linked, and comes back unchanged.
        ext = '<span class="track-ext"><a href="https://github.com/x/y" target="_blank" rel="noopener">github →</a></span>'
        with_ext = index.replace(
            '<span class="track-desc">About it.</span></div>',
            '<span class="track-desc">About it.</span>' + ext + "</div>",
        )
        linked = build.link_rows(with_ext, {"04": "demo-page"})
        self.assertNotIn("track-ext", linked)
        self.assertIn(
            'data-page="demo-page" data-ext-href="https://github.com/x/y" data-ext-label="github →">',
            linked,
        )
        self.assertEqual(build.link_rows(linked, {}), with_ext)
        with self.assertRaisesRegex(build.ContentError, "track-ext"):
            build.link_rows(
                index.replace(
                    '<div class="track track--wrap">\n<span class="track-no">05',
                    '<div class="track track--wrap" href="https://x.example">\n<span class="track-no">05',
                ),
                {"05": "x"},
            )

    def _assert_part_link_is_text_while_linked(self, index: str) -> None:
        # A two-part row's part link is text (with its target) while the row is linked, a link again
        # when it isn't.
        with_part = index.replace(
            '<span class="track-desc">About it.</span></div>',
            '<span class="track-part">part one of two · <a class="track-part-link" '
            'href="#track-05">continues in 05 →</a></span><span class="track-desc">About '
            "it.</span></div>",
        )
        linked = build.link_rows(with_part, {"04": "demo-page"})
        self.assertIn(
            '<span class="track-part">part one of two · <span class="track-part-link" '
            'data-href="#track-05">continues in 05 →</span></span>',
            linked,
        )
        self.assertEqual(linked.count("<a "), 1)
        self.assertEqual(build.link_rows(linked, {}), with_part)

    def _assert_row_id_survives_linking(self, index: str) -> None:
        # A row's own anchor (id) is the one attribute allowed beside the class; it stays through
        # both passes.
        with_id = index.replace(
            '<div class="track track--wrap">\n<span class="track-no">04',
            '<div class="track track--wrap" id="track-04">\n<span class="track-no">04',
        )
        linked = build.link_rows(with_id, {"04": "demo-page"})
        self.assertIn(
            '<a class="track track--wrap" href="tracks/demo-page/" data-page="demo-page" '
            'id="track-04">',
            linked,
        )
        self.assertEqual(build.link_rows(linked, {}), with_id)


def site_links() -> list[tuple[str, str, str]]:
    """(page, href, attributes) for every link the build writes or the main page holds:
    the committed index.html, a progress page with every kind of link, and a Lately page."""
    out = []
    pages = {"index.html": (build.ROOT / "index.html").read_text(encoding="utf-8")}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "04-demo-page.md"
        path.write_text(
            page_text(
                sections=dict(
                    SECTIONS,
                    **{
                        "results": "See [the code](https://github.com/x/y), [a section](#log), [another page](track:04) and [mail](mailto:a@b.c).",
                        "built with": "BUILT-WITH:\ndata | A public set | https://github.com/x/y\n\nLINKS:\nCode and README | https://github.com/x/y",
                    },
                )
            ),
            encoding="utf-8",
        )
        meta = build.read_page(path)
        pages["track page"] = build.render(
            meta, build.SiteContext(list(TRACKLIST), len(TRACKLIST), {"04": meta})
        )[0]
    data_meta = build.read_data_page(
        build.ROOT / "content/lately/watching.md",
        json.loads((build.ROOT / build.SCHEMA_PATH).read_text()),
    )
    pages["lately page"] = build.render_data_page(data_meta)
    for name, doc in pages.items():
        for m in re.finditer(r"<a\b([^>]*)>", doc):
            href = re.search(r'href="([^"]*)"', m.group(1))
            if href:
                out.append((name, href.group(1), m.group(1)))
    return out


class Links(unittest.TestCase):
    # A link to another site (or a résumé PDF) opens in a new tab, with rel="noopener".
    def test_external_links_open_in_a_new_tab(self) -> None:
        ext = [
            (n, h, a) for n, h, a in site_links() if re.match(r"https?://", h) or h.endswith(".pdf")
        ]
        self.assertGreater(len({n for n, _, _ in ext}), 2)
        for name, href, attrs in ext:
            with self.subTest(page=name, href=href):
                self.assertIn('target="_blank"', attrs)
                self.assertRegex(attrs, r'rel="[^"]*\bnoopener\b')

    # A link within the site (relative, #anchor, mailto:) stays in the same tab.
    def test_internal_links_stay_in_the_same_tab(self) -> None:
        internal = [
            (n, h, a)
            for n, h, a in site_links()
            if not (re.match(r"https?://", h) or h.endswith(".pdf"))
        ]
        self.assertTrue(
            any(h.startswith("#") for _, h, _ in internal)
            and any(h.startswith("../") for _, h, _ in internal)
        )
        for name, href, attrs in internal:
            with self.subTest(page=name, href=href):
                self.assertNotIn("target=", attrs)


class Preview(unittest.TestCase):
    # build.py --drafts writes the whole site to _site-drafts/ with every page built and
    # linked; the site itself (tracks/, index.html) only ever holds ready pages, and a
    # plain build removes the preview. Run on a copy of the site, never the real one.
    # A fresh clone has the committed pages but not the build's marker files; the build must
    # still own them (the publish workflow builds from a clone).
    def test_build_from_a_clean_clone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "clone"
            subprocess.run(
                ["git", "clone", "-q", str(build.ROOT), str(clone)], check=True, timeout=120
            )
            shutil.copy2(build.ROOT / build.LIVE_DATA, clone / build.LIVE_DATA)
            shutil.copy2(build.ROOT / "build.py", clone / "build.py")  # the build as it is now
            r = subprocess.run(
                [sys.executable, str(clone / "build.py")],
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((clone / build.SITE_DIR / "index.html").is_file())
            self.assertTrue((clone / build.SITE_DIR / "lately" / "eating" / "index.html").is_file())

    def test_policy_on_every_page(self) -> None:
        pages = [build.ROOT / "index.html"] + sorted(build.ROOT.glob("0[1-8]/index.html"))
        pages += sorted(build.ROOT.glob("tracks/*/index.html"))
        pages += sorted(build.ROOT.glob("lately/*/index.html"))
        self.assertGreater(len(pages), 20)
        for page in pages:
            text = page.read_text(encoding="utf-8")
            with self.subTest(page=str(page.relative_to(build.ROOT))):
                self.assertEqual(text.count(build.CSP_META), 1)
                self.assertIsNone(build.INLINE_CODE.search(text))

    # Every page a visitor reads ends with one count image carrying its own path; the /01 to /08
    # redirect stubs carry none. The policy allows the image and nothing else from that host.
    def test_count_image_on_every_page(self) -> None:
        self.assertIn(f"img-src 'self' data: {build.COUNT_HOST};", build.CSP)
        paths = {build.ROOT / "index.html": "/"}
        for folder in ("tracks", "lately"):
            for page in sorted(build.ROOT.glob(f"{folder}/*/index.html")):
                paths[page] = f"/{folder}/{page.parent.name}/"
        self.assertGreater(len(paths), 15)
        for page, path in paths.items():
            text = page.read_text(encoding="utf-8")
            with self.subTest(page=str(page.relative_to(build.ROOT))):
                self.assertEqual(text.count(build.COUNT_HOST), 2)  # the policy and the image
                self.assertTrue(text.endswith(build.count_image(path) + "\n</body>\n</html>\n"))
        self.assertEqual(
            build.count_image("/tracks/paper-trader/"),
            '<img src="https://cnguyen75.goatcounter.com/count?p=%2Ftracks%2Fpaper-trader%2F" '
            'alt="" width="1" height="1" loading="eager" decoding="async" '
            'referrerpolicy="no-referrer-when-downgrade">',
        )
        for stub in sorted(build.ROOT.glob("0[1-8]/index.html")):
            self.assertEqual(stub.read_text(encoding="utf-8").count(build.COUNT_HOST), 1)

    def test_private_shapes_in_the_data(self) -> None:
        found = build.private_shapes(
            {
                "a": {"token": "ab" * 16},
                "b": [{"email": "someone@example.org"}],
                "c": {"title": "21 Jump Street"},
                "d": "/Users/someone/file",
                "e": {"note": "1600 Pennsylvania Avenue"},
                "f": {"phone": "(555) 010-0199"},
                "g": {"url": "https://simkl.com/tv/1203662/severance"},
            }
        )
        self.assertEqual(
            sorted(p for p, _ in found),
            ["$.a.token", "$.b[0].email", "$.d", "$.e.note", "$.f.phone"],
        )

    def test_drafts_preview(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site"
            self._copy_site_with_draft(site)
            index_before = (site / "index.html").read_text(encoding="utf-8")
            self._assert_lately_data_missing_or_unreadable(site)

            self._run_site_build(site, "--drafts")
            prev = site / build.PREVIEW_DIR
            self._assert_preview_holds_draft_and_site_files(prev)
            self.assertFalse((site / "tracks" / "demo-page").exists())
            self.assert_only_site_files(site / build.SITE_DIR)
            self.assert_only_site_files(prev)
            self.assertFalse((site / build.SITE_DIR / "tracks" / "demo-page").exists())
            # The copy has no content/drafts, so the sentence read from a results file is left
            # out there; the rest of index.html is untouched.
            self.assertEqual(
                build.LIVE.sub("", (site / "index.html").read_text(encoding="utf-8")),
                build.LIVE.sub("", index_before),
            )
            self.assertFalse((site / "index.drafts.html").exists())
            self._run_site_build(site)
            self.assertFalse(prev.exists())
            self.assert_only_site_files(site / build.SITE_DIR)

    def _copy_site_with_draft(self, site: Path) -> None:
        def ignore(d: str, names: list[str]) -> list[str]:
            skip = {".git", "node_modules", "_site", "_site-drafts", ".DS_Store", ".ruff_cache"}
            skip |= (
                {"tracks"}
                if Path(d) == build.ROOT
                else {"drafts"}
                if Path(d) == build.ROOT / "content"
                else set()
            )
            return [n for n in names if n in skip]

        shutil.copytree(build.ROOT, site, ignore=ignore)
        (site / "tracks").mkdir()
        drafts = site / "content" / "drafts"
        drafts.mkdir(parents=True, exist_ok=True)
        num = build.read_tracklist((site / "index.html").read_text(encoding="utf-8"))[0][0]
        (drafts / "x-demo-page.md").write_text(page_text(front={"track": num}), encoding="utf-8")

    def _run_site_build(self, site: Path, *args: str) -> None:
        r = subprocess.run(
            [sys.executable, str(site / "build.py"), *args],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(r.returncode, 0, r.stderr)

    def _assert_lately_data_missing_or_unreadable(self, site: Path) -> None:
        # The build fails without data/lately.json and only warns when the file is unreadable.
        live = site / build.LIVE_DATA
        live.unlink()
        r = subprocess.run(
            [sys.executable, str(site / "build.py")],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("data/lately.json is missing", r.stderr)
        live.write_text("not json", encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(site / "build.py")],
            capture_output=True,
            text=True,
            timeout=120,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: data/lately.json is unreadable", r.stderr)
        live.write_text(json.dumps({"schema_version": 1, "sources": {}}), encoding="utf-8")

    def _assert_preview_holds_draft_and_site_files(self, prev: Path) -> None:
        self.assertFalse((prev / "data" / "lately.sample.json").exists())
        self.assertTrue((prev / "tracks" / "demo-page" / "index.html").is_file())
        self.assertIn(
            'href="tracks/demo-page/" data-page="demo-page"',
            (prev / "index.html").read_text(encoding="utf-8"),
        )
        for part in (
            "lately/watching/index.html",
            "css/site.css",
            "js/lately.js",
            "sitemap.xml",
        ):
            self.assertTrue((prev / part).is_file(), part)
        for part in ("content", "tests", "tools", "build.py", "README.md"):
            self.assertFalse((prev / part).exists(), part)

    def assert_only_site_files(self, out: Path) -> None:
        allowed = set(build.SITE_FILES) | {"data", build.OUT_MARK}
        self.assertTrue(out.is_dir(), out)
        extra = sorted(p.name for p in out.iterdir() if p.name not in allowed)
        self.assertEqual(extra, [], f"{out.name} holds more than SITE_FILES")
        self.assertEqual([p.name for p in (out / "data").iterdir()], ["lately.json"])
        banned = []
        for p in out.rglob("*"):
            if p.name in NEVER_PUBLISHED or p.suffix == ".py":
                banned.append(str(p.relative_to(out)))
        self.assertEqual(banned, [], f"{out.name} holds files that are not the site's")


if __name__ == "__main__":
    unittest.main()
