"""Render an Analysis as terminal text, Markdown or JSON."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Optional, Sequence

from commitlens.analysis import Analysis, FileStats


def ago(ts: int, now: Optional[float] = None) -> str:
    if not ts:
        return "-"
    seconds = max(0, int((now if now is not None else time.time()) - ts))
    for unit, size in (("y", 365 * 86400), ("mo", 30 * 86400), ("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit} ago"
    return "just now"


def iso_date(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d") if ts else "-"


def shorten(path: str, width: int = 48) -> str:
    if len(path) <= width:
        return path
    keep = width - 1
    head = keep // 3
    return path[:head] + "…" + path[-(keep - head) :]


def _owner_cell(a: Analysis, f: FileStats) -> str:
    email, share = f.owner()
    return f"{a.name(email)} ({share:.0%})" if email else "-"


def count(n: int, word: str) -> str:
    """'1 file', '2 files'."""
    return f"{n:,} {word}" + ("" if n == 1 else "s")


def summary(a: Analysis) -> str:
    return f"{count(a.total_commits, 'commit')} · {count(len(a.authors), 'author')} · {count(len(a.files), 'file')}"


def single_author_note(a: Analysis) -> str:
    name = next(iter(a.authors.values())).name
    return f"All counted commits are by {name}, so a bus factor of 1 is expected. It starts to matter once others contribute."


def skipped_note(a: Analysis, max_names: int = 3) -> str:
    if not a.skipped_commits:
        return ""
    names = a.skipped_authors[:max_names]
    more = len(a.skipped_authors) - len(names)
    who = ", ".join(names) + (f" and {more} more" if more else "")
    plural = "s" if a.skipped_commits != 1 else ""
    return f"skipped {a.skipped_commits} commit{plural} by {who}"


def _risk(factor: int) -> str:
    if factor <= 1:
        return "high"
    if factor == 2:
        return "medium"
    return "low"


# --------------------------------------------------------------------- text


class _Style:
    def __init__(self, color: bool):
        self.color = color

    def _wrap(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def bold(self, t: str) -> str:
        return self._wrap("1", t)

    def dim(self, t: str) -> str:
        return self._wrap("2", t)

    def risk(self, factor: int, t: str) -> str:
        code = {"high": "1;31", "medium": "1;33", "low": "1;32"}[_risk(factor)]
        return self._wrap(code, t)


def _table(headers: Sequence[str], rows: list[Sequence[str]], align: str) -> list[str]:
    widths = [len(h) for h in headers]
    for row in rows:
        widths = [max(w, len(c)) for w, c in zip(widths, row)]

    def fmt(cells: Sequence[str]) -> str:
        out = []
        for cell, width, a in zip(cells, widths, align):
            out.append(cell.rjust(width) if a == "r" else cell.ljust(width))
        return "  ".join(out).rstrip()

    lines = [fmt(headers), fmt(["─" * w for w in widths])]
    lines += [fmt(r) for r in rows]
    return ["  " + line for line in lines]


def render_text(a: Analysis, repo_name: str, color: bool = False, now: Optional[float] = None) -> str:
    s = _Style(color)
    out: list[str] = []

    if not a.total_commits:
        note = f" ({skipped_note(a)})" if a.skipped_commits else ""
        return f"commitlens: {repo_name} has no commits in the selected range{note}.\n"

    span = f"{iso_date(a.first_commit)} → {iso_date(a.last_commit)}"
    out.append(s.bold(f"commitlens · {repo_name}"))
    out.append(
        s.dim(f"{summary(a)} · {span}")
    )
    if a.skipped_commits:
        out.append(s.dim(skipped_note(a)))
    out.append("")

    if a.single_author:
        out.append(s.bold(f"Bus factor: {a.bus_factor}  (single author)"))
        out.append(f"  {single_author_note(a)}")
    else:
        factor_text = f"Bus factor: {a.bus_factor}  ({_risk(a.bus_factor)} risk)"
        out.append(s.risk(a.bus_factor, factor_text))
    if a.bus_factor_authors and not a.single_author:
        names = ", ".join(a.name(e) for e in a.bus_factor_authors)
        out.append(f"  If {names} left, over half the files would have nobody who knows them.")
    out.append("")

    out.append(s.bold("Hotspots") + s.dim("  most frequently changed files"))
    rows = [
        [shorten(f.path), str(f.commits), f"+{f.added}/-{f.deleted}", str(len(f.churn_by_author)), _owner_cell(a, f), ago(f.last_change, now)]
        for f in a.hotspots
    ]
    out += _table(["file", "commits", "lines", "authors", "main author", "last change"], rows, "lrrrll") if rows else ["  none"]
    out.append("")

    if not a.single_author:  # with one author every file is a silo; the table would repeat the hotspots
        out.append(s.bold("Knowledge silos") + s.dim("  active files mostly written by one person"))
        rows = [[shorten(f.path), str(f.commits), _owner_cell(a, f), ago(f.last_change, now)] for f in a.silos]
        out += _table(["file", "commits", "owner", "last change"], rows, "lrll") if rows else ["  none found"]
        out.append("")

    out.append(s.bold("Contributors"))
    top = sorted(a.authors.values(), key=lambda x: (-x.commits, -x.churn, x.name))[:10]
    rows = [
        [au.name, str(au.commits), f"+{au.added}/-{au.deleted}", str(len(au.files_touched)), str(au.files_owned), ago(au.last_commit, now)]
        for au in top
    ]
    out += _table(["author", "commits", "lines", "files", "owns", "last commit"], rows, "lrrrrl")
    if len(a.authors) > len(top):
        out.append(s.dim(f"  … and {len(a.authors) - len(top)} more"))
    out.append("")
    return "\n".join(out)


# ----------------------------------------------------------------- markdown


def _md_table(headers: Sequence[str], rows: list[Sequence[str]], align: str) -> list[str]:
    def esc(c: str) -> str:
        return c.replace("|", "\\|")

    sep = ["---:" if x == "r" else "---" for x in align]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(sep) + " |"]
    lines += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return lines


def render_markdown(a: Analysis, repo_name: str, now: Optional[float] = None) -> str:
    if not a.total_commits:
        return f"## commitlens · {repo_name}\n\nNo commits in the selected range.\n"
    out = [f"## commitlens · `{repo_name}`", ""]
    out.append(
        f"{summary(a)} · "
        f"{iso_date(a.first_commit)} → {iso_date(a.last_commit)}"
    )
    if a.skipped_commits:
        out[-1] += f" ({skipped_note(a)})"
    out.append("")
    if a.single_author:
        out.append(f"**Bus factor: {a.bus_factor}** (single author). {single_author_note(a)}")
    else:
        out.append(f"**Bus factor: {a.bus_factor}** ({_risk(a.bus_factor)} risk)")
    if a.bus_factor_authors and not a.single_author:
        out.append(f"Key people: {', '.join(a.name(e) for e in a.bus_factor_authors)}")
    out += ["", "### Hotspots", ""]
    out += _md_table(
        ["File", "Commits", "Lines", "Authors", "Main author", "Last change"],
        [[f"`{f.path}`", str(f.commits), f"+{f.added}/-{f.deleted}", str(len(f.churn_by_author)), _owner_cell(a, f), ago(f.last_change, now)] for f in a.hotspots],
        "lrrrll",
    )
    if not a.single_author:
        out += ["", "### Knowledge silos", ""]
        if a.silos:
            out += _md_table(
                ["File", "Commits", "Owner", "Last change"],
                [[f"`{f.path}`", str(f.commits), _owner_cell(a, f), ago(f.last_change, now)] for f in a.silos],
                "lrll",
            )
        else:
            out.append("None found.")
    out += ["", "### Contributors", ""]
    top = sorted(a.authors.values(), key=lambda x: (-x.commits, -x.churn, x.name))[:10]
    out += _md_table(
        ["Author", "Commits", "Lines", "Files", "Owns"],
        [[au.name, str(au.commits), f"+{au.added}/-{au.deleted}", str(len(au.files_touched)), str(au.files_owned)] for au in top],
        "lrrrr",
    )
    out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------- json


def _file_json(a: Analysis, f: FileStats) -> dict:
    email, share = f.owner()
    return {
        "path": f.path,
        "commits": f.commits,
        "added": f.added,
        "deleted": f.deleted,
        "authors": len(f.churn_by_author),
        "owner": {"name": a.name(email), "email": email, "share": round(share, 4)} if email else None,
        "last_change": f.last_change,
    }


def render_json(a: Analysis, repo_name: str) -> str:
    data = {
        "repo": repo_name,
        "commits": a.total_commits,
        "first_commit": a.first_commit,
        "last_commit": a.last_commit,
        "files": len(a.files),
        "skipped": {"commits": a.skipped_commits, "authors": a.skipped_authors},
        "bus_factor": {
            "value": a.bus_factor,
            "risk": _risk(a.bus_factor) if a.total_commits else None,
            "key_people": [{"name": a.name(e), "email": e} for e in a.bus_factor_authors],
            # Files nobody would know if the key people left; "knowing" a file
            # means having written at least knowledge_share of it.
            "orphaned_files": a.orphaned_files,
            "single_author": a.single_author,
            "knowledge_share": a.knowledge_share,
        },
        "hotspots": [_file_json(a, f) for f in a.hotspots],
        "silos": [_file_json(a, f) for f in a.silos],
        "contributors": [
            {
                "name": au.name,
                "email": au.email,
                "commits": au.commits,
                "added": au.added,
                "deleted": au.deleted,
                "files_touched": len(au.files_touched),
                "files_owned": au.files_owned,
                "last_commit": au.last_commit,
            }
            for au in sorted(a.authors.values(), key=lambda x: (-x.commits, -x.churn, x.name))
        ],
    }
    return json.dumps(data, indent=2) + "\n"
