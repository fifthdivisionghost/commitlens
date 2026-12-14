"""Render an Analysis as a single, self-contained HTML file.

No scripts, fonts or other external requests: the file can be opened offline,
attached to an issue, or printed.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from html import escape
from typing import Optional

from commitlens import __version__
from commitlens.analysis import Analysis, FileStats
from commitlens.report import _risk, ago, count, iso_date, single_author_note, skipped_note

PROJECT_URL = "https://github.com/fifthdivisionghost/commitlens"

CSS = """
:root {
  color-scheme: light dark;
  --paper: #fbf9f4;
  --ink: #1d1b17;
  --muted: #5f5a50;
  --rule: #ddd6c8;
  --bar: #857d6e;
  --accent: #a8361a;
  --serif: "Iowan Old Style", Charter, "Palatino Linotype", Palatino, Georgia, serif;
  --mono: ui-monospace, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
}
@media (prefers-color-scheme: dark) {
  :root {
    --paper: #15130f;
    --ink: #ece6da;
    --muted: #a39d90;
    --rule: #38342c;
    --bar: #8f877a;
    --accent: #ef8a62;
  }
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font: 17px/1.55 var(--serif);
}
.page { max-width: 60rem; margin: 0 auto; padding: 3rem 1.25rem 4rem; }
a { color: inherit; text-decoration-thickness: 1px; text-underline-offset: 3px; cursor: pointer; }
a:hover { color: var(--accent); }
a:active { color: var(--ink); text-decoration-thickness: 2px; }
a:focus-visible, .table-wrap:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 3px;
  border-radius: 2px;
}
code, .mono { font-family: var(--mono); font-size: 0.84em; }

/* Memo header: the letterhead rule and labelled fields are the report's identity. */
.memo { border-top: 4px solid var(--ink); padding-top: 1.25rem; }
.memo h1 { font-size: clamp(1.9rem, 5vw, 2.6rem); line-height: 1.1; margin: 0 0 1.25rem; font-weight: 600; overflow-wrap: anywhere; }
.memo h1 .label { display: block; font-size: 1rem; font-weight: 400; color: var(--muted); margin-bottom: 0.35rem; font-variant: small-caps; letter-spacing: 0.02em; }
.fields { display: grid; grid-template-columns: max-content 1fr; gap: 0.25rem 1.5rem; margin: 0; }
.fields dt { color: var(--muted); font-variant: small-caps; letter-spacing: 0.02em; }
.fields dd { margin: 0; }
.toc { margin-top: 1.25rem; padding-top: 0.75rem; border-top: 1px solid var(--rule); display: flex; flex-wrap: wrap; gap: 0.25rem 1.25rem; }
.toc a { display: inline-block; padding: 0.6rem 0; min-height: 44px; }

/* Verdict: the one focal point of the page. */
.verdict {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 0 2rem;
  align-items: center;
  margin: 2.5rem 0 3rem;
  padding: 1.75rem 0;
  border-top: 1px solid var(--rule);
  border-bottom: 1px solid var(--rule);
}
.verdict h2 { grid-column: 1 / -1; margin: 0 0 0.25rem; }
.figure { font-size: 5.5rem; line-height: 1; margin: 0; font-weight: 600; font-variant-numeric: lining-nums tabular-nums; }
.verdict.at-risk .figure { color: var(--accent); }
.risk { margin: 0 0 0.35rem; font-weight: 600; }
.finding { margin: 0; max-width: 38rem; }

section { margin-top: 2.75rem; }
h2 { font-size: 1.45rem; font-weight: 600; margin: 0 0 0.35rem; }
.lede { margin: 0 0 1rem; color: var(--muted); max-width: 42rem; }
.empty { margin: 0; padding: 1rem 0; border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); }

.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 0.95rem; }
th {
  text-align: left;
  font-weight: 400;
  color: var(--muted);
  font-variant: small-caps;
  letter-spacing: 0.02em;
  padding: 0 0.75rem 0.4rem 0;
  border-bottom: 1px solid var(--ink);
  white-space: nowrap;
}
td { padding: 0.55rem 0.75rem 0.55rem 0; border-bottom: 1px solid var(--rule); vertical-align: baseline; }
th:last-child, td:last-child { padding-right: 0; }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td.path { overflow-wrap: break-word; min-width: 12rem; }
td.when { white-space: nowrap; color: var(--muted); }
td.who { min-width: 7.5rem; }

/* Ownership bar: repeated in every table so concentration reads at a glance. */
.share { display: inline-flex; align-items: center; gap: 0.5rem; white-space: nowrap; }
.bar {
  display: inline-block;
  width: 4.5rem;
  height: 0.5rem;
  background: linear-gradient(to right, var(--fill, var(--bar)) var(--v), var(--rule) var(--v));
}
.bar.hot { --fill: var(--accent); }
.share .pct { font-variant-numeric: tabular-nums; color: var(--muted); font-size: 0.9em; }

.method dl { display: grid; grid-template-columns: minmax(9rem, max-content) 1fr; gap: 0.6rem 1.5rem; margin: 0; font-size: 0.95rem; }
.method dt { font-weight: 600; }
.method dd { margin: 0; color: var(--muted); }

footer { margin-top: 3.5rem; padding-top: 1rem; border-top: 1px solid var(--rule); color: var(--muted); font-size: 0.9rem; }

@media (max-width: 640px) {
  body { font-size: 16px; }
  .page { padding-top: 2rem; }
  .verdict { grid-template-columns: 1fr; gap: 0.5rem; }
  .figure { font-size: 4.25rem; }
  .fields, .method dl { grid-template-columns: 1fr; gap: 0 0; }
  .fields dd, .method dd { margin-bottom: 0.5rem; }
  .hide-narrow { display: none; }
  td.path { min-width: 0; }
  table { font-size: 0.9rem; }
}
@media print {
  :root { --paper: #fff; --ink: #000; --muted: #444; --rule: #bbb; --bar: #666; --accent: #a8361a; }
  .toc { display: none; }
  .page { max-width: none; padding: 0; }
  tr, .verdict { break-inside: avoid; }
}
"""


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _time(ts: int, now: float) -> str:
    if not ts:
        return "-"
    iso = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    return f'<time datetime="{iso}" title="{iso_date(ts)}">{_e(ago(ts, now))}</time>'


def _path(path: str) -> str:
    """Escaped path that may wrap after each slash, never mid-name unless it must."""
    return _e(path).replace("/", "/<wbr>")


def _bar(share: float, hot: bool, label: str = "") -> str:
    pct = f"{share:.0%}"
    css = "bar hot" if hot else "bar"
    return (
        f'<span class="share">{label}<span class="{css}" style="--v:{share * 100:.1f}%" aria-hidden="true"></span>'
        f'<span class="pct">{pct}</span></span>'
    )


def _owner(a: Analysis, f: FileStats) -> str:
    email, share = f.owner()
    if not email:
        return "-"
    hot = share >= a.silo_share and not a.single_author  # a solo repo is 100% one person by definition
    return f"{_e(a.name(email))} {_bar(share, hot)}"


def _lines(added: int, deleted: int) -> str:
    return f"+{added:,} / &minus;{deleted:,}"


def _hotspot_rows(a: Analysis, now: float) -> str:
    rows = []
    for f in a.hotspots:
        rows.append(
            "<tr>"
            f'<td class="path"><code>{_path(f.path)}</code></td>'
            f'<td class="num">{f.commits:,}</td>'
            f'<td class="num hide-narrow">{_lines(f.added, f.deleted)}</td>'
            f'<td class="num hide-narrow">{len(f.churn_by_author)}</td>'
            f'<td class="who">{_owner(a, f)}</td>'
            f'<td class="when hide-narrow">{_time(f.last_change, now)}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def _silo_rows(a: Analysis, now: float) -> str:
    rows = []
    for f in a.silos:
        rows.append(
            "<tr>"
            f'<td class="path"><code>{_path(f.path)}</code></td>'
            f'<td class="num">{f.commits:,}</td>'
            f'<td class="who">{_owner(a, f)}</td>'
            f'<td class="when hide-narrow">{_time(f.last_change, now)}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def _contributor_rows(a: Analysis, now: float, limit: int) -> str:
    top = sorted(a.authors.values(), key=lambda x: (-x.commits, -x.churn, x.name))[:limit]
    rows = []
    for au in top:
        share = au.commits / a.total_commits if a.total_commits else 0
        rows.append(
            "<tr>"
            f"<td>{_e(au.name)}</td>"
            f'<td class="num">{au.commits:,}</td>'
            f"<td>{_bar(share, False)}</td>"
            f'<td class="num hide-narrow">{_lines(au.added, au.deleted)}</td>'
            f'<td class="num">{au.files_owned:,}</td>'
            f'<td class="when hide-narrow">{_time(au.last_commit, now)}</td>'
            "</tr>"
        )
    return "\n".join(rows)


def _join_names(names: list[str]) -> str:
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _table(section_id: str, headers: list[tuple[str, str]], body: str) -> str:
    cells = []
    for label, css in headers:
        attr = f' class="{css}"' if css else ""
        cells.append(f'<th scope="col"{attr}>{_e(label)}</th>')
    head = "".join(cells)
    return (
        f'<div class="table-wrap" role="region" aria-labelledby="{section_id}-title" tabindex="0">'
        f"<table><thead><tr>{head}</tr></thead><tbody>\n{body}\n</tbody></table></div>"
    )


def render_html(a: Analysis, repo_name: str, now: Optional[float] = None, limit: int = 10) -> str:
    now = time.time() if now is None else now
    generated = datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    repo = _e(repo_name)

    fields = []
    if a.total_commits:
        fields.append(("Period", f"{iso_date(a.first_commit)} to {iso_date(a.last_commit)}"))
        history = f"{count(a.total_commits, 'commit')} by {count(len(a.authors), 'author')}, {count(len(a.files), 'file')}"
        fields.append(("History", history))
    if a.skipped_commits:
        fields.append(("Left out", skipped_note(a).replace("skipped", "Skipped", 1)))
    fields.append(("Generated", generated))
    field_html = "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in fields)

    if not a.total_commits:
        main = (
            '<section aria-labelledby="empty-title"><h2 id="empty-title">No commits to report</h2>'
            '<p class="lede">There are no commits in the selected range. Try a wider <code>--since</code> date, '
            "a different <code>--path</code>, or <code>--include-bots</code> if the only activity was automated.</p></section>"
        )
        toc = ""
    else:
        risk = _risk(a.bus_factor)
        names = [a.name(e) for e in a.bus_factor_authors]
        if a.single_author:
            finding = _e(single_author_note(a))
        elif a.orphaned_files:
            finding = (
                f"If {_e(_join_names(names))} left, {a.orphaned_files:,} of {count(len(a.files), 'file')} would have nobody "
                f"remaining who wrote at least {a.knowledge_share:.0%} of them."
            )
        else:
            finding = "Not enough file history to estimate who knows what."
        at_risk = " at-risk" if risk != "low" and not a.single_author else ""
        risk_label = "Single author" if a.single_author else f"{risk.capitalize()} risk"
        verdict = (
            f'<section class="verdict{at_risk}" aria-labelledby="verdict-title">'
            f'<h2 id="verdict-title">Bus factor</h2>'
            f'<p class="figure">{a.bus_factor}</p>'
            f'<div><p class="risk">{_e(risk_label)}</p><p class="finding">{finding}</p></div>'
            "</section>"
        )

        hotspots = (
            '<section id="hotspots" aria-labelledby="hotspots-title">'
            '<h2 id="hotspots-title">Hotspots</h2>'
            '<p class="lede">The files changed most often in this period. Frequent change is where bugs and merge conflicts tend to collect.</p>'
            + _table(
                "hotspots",
                [("File", ""), ("Commits", "num"), ("Lines", "num hide-narrow"), ("Authors", "num hide-narrow"), ("Main author", ""), ("Last change", "hide-narrow")],
                _hotspot_rows(a, now),
            )
            + "</section>"
        )

        silo_intro = (
            f'<p class="lede">Files where one person wrote at least {a.silo_share:.0%} of the changes. '
            "Each is a good candidate for a second reviewer or a pairing session.</p>"
        )
        if a.silos:
            silo_body = _table(
                "silos", [("File", ""), ("Commits", "num"), ("Owner", ""), ("Last change", "hide-narrow")], _silo_rows(a, now)
            )
        else:
            silo_body = '<p class="empty">None found. Every active file has more than one significant author.</p>'
        silos = (
            '<section id="silos" aria-labelledby="silos-title"><h2 id="silos-title">Knowledge silos</h2>'
            + silo_intro
            + silo_body
            + "</section>"
        )

        contributors = (
            '<section id="contributors" aria-labelledby="contributors-title">'
            '<h2 id="contributors-title">Contributors</h2>'
            '<p class="lede">Share is each person\'s part of all commits in the period. '
            '"Owns" counts the files where they are the main author.</p>'
            + _table(
                "contributors",
                [("Author", ""), ("Commits", "num"), ("Share", ""), ("Lines", "num hide-narrow"), ("Owns", "num"), ("Last commit", "hide-narrow")],
                _contributor_rows(a, now, limit),
            )
            + "</section>"
        )
        if len(a.authors) > limit:
            contributors = contributors.replace(
                "</section>", f'<p class="lede">And {len(a.authors) - limit:,} more.</p></section>'
            )

        method = (
            '<section id="method" class="method" aria-labelledby="method-title">'
            '<h2 id="method-title">How these numbers are made</h2><dl>'
            "<dt>Ownership</dt><dd>An author's share of a file is the lines they added and deleted, divided by everyone's. "
            "Binary files use commit counts instead.</dd>"
            f"<dt>Bus factor</dt><dd>An author knows a file once they wrote at least {a.knowledge_share:.0%} of it. "
            "The author who knows the most files is removed, again and again, until over half the files have nobody left "
            "who knows them. The number removed is the bus factor (after Avelino et al., 2016).</dd>"
            "<dt>Left out</dt><dd>Merge commits, bot accounts, lockfiles, minified files, vendored code, and files that "
            "no longer exist. Renamed files keep their history.</dd>"
            "<dt>Limits</dt><dd>Lines changed is a rough measure of knowledge. It misses review, pairing and design work. "
            "Treat these numbers as a prompt for a conversation, not as a performance metric.</dd>"
            "</dl></section>"
        )

        if a.single_author:  # every file would be a silo; the table would repeat the hotspots
            silos = ""
        main = verdict + hotspots + silos + contributors + method
        silos_link = "" if a.single_author else '<a href="#silos">Knowledge silos</a>'
        toc = (
            '<nav class="toc" aria-label="Sections">'
            '<a href="#hotspots">Hotspots</a>'
            + silos_link
            + '<a href="#contributors">Contributors</a><a href="#method">Method</a></nav>'
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="commitlens {_e(__version__)}">
<title>{repo}: commitlens report</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
<header class="memo">
<h1><span class="label">Code ownership report</span>{repo}</h1>
<dl class="fields">{field_html}</dl>
{toc}
</header>
<main>
{main}
</main>
<footer>
<p>Made with <a href="{PROJECT_URL}">commitlens</a> {_e(__version__)} from this repository's git history.</p>
</footer>
</div>
</body>
</html>
"""
