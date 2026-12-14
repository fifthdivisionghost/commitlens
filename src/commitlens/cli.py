"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

from commitlens import __version__
from commitlens.analysis import DEFAULT_EXCLUDES, analyze
from commitlens.gitlog import GitError, ensure_repo, read_log, tracked_files
from commitlens.html_report import render_html
from commitlens.report import render_json, render_markdown, render_text


def _share(value: str) -> float:
    v = float(value)
    if not 0 < v <= 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return v


FORMATS = ("text", "markdown", "json", "html")
EXTENSIONS = {".html": "html", ".htm": "html", ".md": "markdown", ".markdown": "markdown", ".json": "json"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="commitlens",
        description="Find churn hotspots, knowledge silos and the bus factor of a git repository.",
    )
    p.add_argument("repo", nargs="?", default=".", help="path to a git repository (default: current directory)")
    p.add_argument("--since", help='only commits after this date, e.g. "6 months ago" or 2025-01-01')
    p.add_argument("--until", help="only commits before this date")
    p.add_argument("--path", action="append", default=[], metavar="PATHSPEC", help="limit to a path (repeatable)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="ignore matching files (repeatable)")
    p.add_argument("--no-default-excludes", action="store_true", help="also count lockfiles, minified and vendored files")
    p.add_argument("--include-bots", action="store_true", help="count commits by bots such as dependabot[bot] (skipped by default)")
    p.add_argument("--exclude-author", action="append", default=[], metavar="GLOB", help="ignore commits by authors whose name or email matches (repeatable)")
    p.add_argument("--include-deleted", action="store_true", help="also report files that no longer exist at HEAD")
    p.add_argument("-n", "--limit", type=int, default=10, help="rows per table (default: 10)")
    p.add_argument("--silo-share", type=_share, default=0.8, help="owner share that makes a file a silo (default: 0.8)")
    p.add_argument("--silo-min-commits", type=int, default=3, help="minimum commits for a silo (default: 3)")
    p.add_argument(
        "-f",
        "--format",
        choices=FORMATS,
        help="output format (default: text, or taken from the --output file extension)",
    )
    p.add_argument("-o", "--output", metavar="FILE", help="write the report to FILE instead of standard output")
    p.add_argument("--fail-under", type=int, metavar="N", help="exit with code 1 if the bus factor is below N (for CI)")
    p.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _use_color(mode: str) -> bool:
    if mode == "always":
        return True
    if mode == "never" or os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    repo = Path(args.repo).expanduser().resolve()

    try:
        ensure_repo(repo)
        commits = read_log(repo, since=args.since, until=args.until, paths=args.path)
        current = None if args.include_deleted else tracked_files(repo)
    except GitError as exc:
        print(f"commitlens: {exc}", file=sys.stderr)
        return 2

    excludes = list(args.exclude)
    if not args.no_default_excludes:
        excludes += DEFAULT_EXCLUDES

    result = analyze(
        commits,
        current_files=current,
        excludes=excludes,
        limit=max(1, args.limit),
        silo_share=args.silo_share,
        silo_min_commits=args.silo_min_commits,
        skip_bots=not args.include_bots,
        exclude_authors=args.exclude_author,
    )

    fmt = args.format
    if fmt is None:
        fmt = EXTENSIONS.get(Path(args.output).suffix.lower(), "text") if args.output else "text"

    name = repo.name
    if fmt == "json":
        report = render_json(result, name)
    elif fmt == "markdown":
        report = render_markdown(result, name)
    elif fmt == "html":
        report = render_html(result, name, limit=max(1, args.limit))
    else:
        color = _use_color(args.color) if not args.output else args.color == "always"
        report = render_text(result, name, color=color)

    if args.output:
        out = Path(args.output).expanduser()
        try:
            out.write_text(report, encoding="utf-8")
        except OSError as exc:
            print(f"commitlens: cannot write {out}: {exc.strerror or exc}", file=sys.stderr)
            return 2
        print(f"commitlens: wrote {fmt} report to {out}", file=sys.stderr)
    else:
        sys.stdout.write(report)

    if args.fail_under is not None and result.total_commits and result.bus_factor < args.fail_under:
        print(f"commitlens: bus factor {result.bus_factor} is below {args.fail_under}", file=sys.stderr)
        return 1
    return 0
