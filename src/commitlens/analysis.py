"""Turn a list of commits into hotspot, ownership and bus-factor stats."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from fnmatch import fnmatch
from typing import Iterable, Optional

from commitlens.gitlog import Commit

# Generated or vendored files that drown out real signal.
DEFAULT_EXCLUDES = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "Pipfile.lock",
    "uv.lock",
    "Cargo.lock",
    "go.sum",
    "composer.lock",
    "Gemfile.lock",
    "*.min.js",
    "*.min.css",
    "*.map",
    "vendor/*",
    "node_modules/*",
    "dist/*",
)


@dataclass
class FileStats:
    path: str
    commits: int = 0
    added: int = 0
    deleted: int = 0
    first_change: int = 0
    last_change: int = 0
    churn_by_author: Counter = field(default_factory=Counter)
    commits_by_author: Counter = field(default_factory=Counter)

    @property
    def churn(self) -> int:
        return self.added + self.deleted

    def shares(self) -> dict[str, float]:
        """Each author's share of this file, by lines changed (commits if no lines)."""
        weights = self.churn_by_author if sum(self.churn_by_author.values()) else self.commits_by_author
        total = sum(weights.values())
        if not total:
            return {}
        return {email: n / total for email, n in weights.items()}

    def owner(self) -> tuple[Optional[str], float]:
        shares = self.shares()
        if not shares:
            return None, 0.0
        email = max(shares, key=lambda e: (shares[e], e))
        return email, shares[email]


@dataclass
class AuthorStats:
    email: str
    name: str
    commits: int = 0
    added: int = 0
    deleted: int = 0
    first_commit: int = 0
    last_commit: int = 0
    files_touched: set = field(default_factory=set)
    files_owned: int = 0

    @property
    def churn(self) -> int:
        return self.added + self.deleted


@dataclass
class Analysis:
    total_commits: int
    files: dict[str, FileStats]
    authors: dict[str, AuthorStats]
    hotspots: list[FileStats]
    silos: list[FileStats]
    bus_factor: int
    bus_factor_authors: list[str]
    first_commit: int
    last_commit: int

    def name(self, email: str) -> str:
        author = self.authors.get(email)
        return author.name if author else email


def is_excluded(path: str, patterns: Iterable[str]) -> bool:
    base = path.rsplit("/", 1)[-1]
    for pattern in patterns:
        if fnmatch(path, pattern) or fnmatch(base, pattern):
            return True
        # "vendor/*" should also match "src/vendor/x.js"
        if pattern.endswith("/*") and f"/{pattern[:-1]}" in f"/{path}":
            return True
    return False


def analyze(
    commits: list[Commit],
    *,
    current_files: Optional[set[str]] = None,
    excludes: Iterable[str] = DEFAULT_EXCLUDES,
    limit: int = 10,
    silo_share: float = 0.8,
    silo_min_commits: int = 3,
    knowledge_share: float = 0.2,
) -> Analysis:
    """Aggregate commits (newest first, as git log prints them).

    ``current_files``: if given, only files that still exist are reported.
    ``knowledge_share``: an author "knows" a file once they wrote at least this
    share of it; used for the bus factor.
    """
    excludes = tuple(excludes)
    files: dict[str, FileStats] = {}
    authors: dict[str, AuthorStats] = {}
    aliases: dict[str, str] = {}  # old path -> newest path, built from renames

    def canonical(path: str) -> str:
        seen = set()
        while path in aliases and path not in seen:
            seen.add(path)
            path = aliases[path]
        return path

    for commit in commits:
        author = authors.get(commit.email)
        if author is None:
            # Newest commit comes first, so this is the author's current name.
            author = authors[commit.email] = AuthorStats(
                email=commit.email, name=commit.author, first_commit=commit.timestamp, last_commit=commit.timestamp
            )
        author.commits += 1
        author.first_commit = min(author.first_commit, commit.timestamp)
        author.last_commit = max(author.last_commit, commit.timestamp)

        for change in commit.changes:
            path = canonical(change.path)
            if change.old_path and change.old_path != change.path:
                aliases[change.old_path] = path
            if is_excluded(path, excludes):
                continue

            stats = files.get(path)
            if stats is None:
                stats = files[path] = FileStats(path, first_change=commit.timestamp, last_change=commit.timestamp)
            stats.commits += 1
            stats.added += change.added
            stats.deleted += change.deleted
            stats.first_change = min(stats.first_change, commit.timestamp)
            stats.last_change = max(stats.last_change, commit.timestamp)
            stats.churn_by_author[commit.email] += change.churn
            stats.commits_by_author[commit.email] += 1

            author.added += change.added
            author.deleted += change.deleted
            author.files_touched.add(path)

    if current_files is not None:
        files = {p: s for p, s in files.items() if p in current_files}

    for stats in files.values():
        owner, _ = stats.owner()
        if owner in authors:
            authors[owner].files_owned += 1

    hotspots = sorted(files.values(), key=lambda f: (-f.commits, -f.churn, f.path))[:limit]

    silos = []
    for stats in files.values():
        owner, share = stats.owner()
        if stats.commits >= silo_min_commits and share >= silo_share:
            silos.append(stats)
    silos.sort(key=lambda f: (-f.commits, -f.churn, f.path))
    silos = silos[:limit]

    factor, removed = bus_factor(files.values(), knowledge_share)

    timestamps = [c.timestamp for c in commits]
    return Analysis(
        total_commits=len(commits),
        files=files,
        authors=authors,
        hotspots=hotspots,
        silos=silos,
        bus_factor=factor,
        bus_factor_authors=removed,
        first_commit=min(timestamps, default=0),
        last_commit=max(timestamps, default=0),
    )


def bus_factor(files: Iterable[FileStats], knowledge_share: float = 0.2) -> tuple[int, list[str]]:
    """Smallest set of authors whose departure leaves over half the files with nobody who knows them.

    Greedy approximation (after Avelino et al., "A novel approach for estimating
    truck factors", 2016): keep removing the author who knows the most files
    still covered until more than 50% of files are orphaned.
    """
    knowers: list[set[str]] = []
    for stats in files:
        shares = stats.shares()
        if not shares:
            continue
        owner, _ = stats.owner()
        people = {email for email, share in shares.items() if share >= knowledge_share}
        people.add(owner)
        knowers.append(people)

    if not knowers:
        return 0, []

    remaining = set().union(*knowers)
    removed: list[str] = []
    total = len(knowers)

    def orphaned() -> int:
        return sum(1 for people in knowers if not (people & remaining))

    while remaining and orphaned() * 2 <= total:
        coverage = Counter()
        for people in knowers:
            alive = people & remaining
            for email in alive:
                coverage[email] += 1
        top = max(coverage, key=lambda e: (coverage[e], e))
        remaining.discard(top)
        removed.append(top)

    return len(removed), removed
