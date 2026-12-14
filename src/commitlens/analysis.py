"""Turn a list of commits into hotspot, ownership and bus-factor stats."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from fnmatch import fnmatch
from typing import Iterable, Optional

from commitlens.gitlog import Commit

# Automation accounts that commit without carrying any human knowledge.
KNOWN_BOTS = frozenset(
    {
        "dependabot",
        "dependabot-preview",
        "renovate",
        "renovate-bot",
        "github-actions",
        "mergify",
        "greenkeeper",
        "snyk-bot",
        "pre-commit-ci",
        "allcontributors",
        "imgbot",
        "pyup-bot",
        "semantic-release-bot",
        "codecov-io",
        "weblate",
    }
)
# Matches "release-bot", "ci_bot", "bot-account"; case-insensitive.
_SEPARATED_BOT = re.compile(r"(?:^|[\s._-])bot$|^bot[\s._-]", re.IGNORECASE)
# Matches CamelCase names like "BrewTestBot", but not "Talbot".
_CAMEL_BOT = re.compile(r"[a-z]Bot$")


def is_bot(name: str, email: str) -> bool:
    """Best-effort guess at whether a commit author is an automated account."""
    local = email.split("@", 1)[0]
    # GitHub noreply addresses look like "49699333+dependabot[bot]@users.noreply.github.com".
    local = local.split("+", 1)[-1]
    for candidate in (name.strip(), local):
        lowered = candidate.lower()
        if lowered in KNOWN_BOTS or lowered.removesuffix("[bot]") in KNOWN_BOTS:
            return True
        if "[bot]" in lowered:
            return True
        if _CAMEL_BOT.search(candidate):
            return True
        if _SEPARATED_BOT.search(candidate):
            return True
    return False


def matches_author(name: str, email: str, patterns: Iterable[str]) -> bool:
    """Case-insensitive glob match against an author's name or email."""
    name, email = name.lower(), email.lower()
    return any(fnmatch(name, p.lower()) or fnmatch(email, p.lower()) for p in patterns)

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
    skipped_commits: int = 0
    skipped_authors: list[str] = field(default_factory=list)
    knowledge_share: float = 0.2
    silo_share: float = 0.8
    orphaned_files: int = 0

    @property
    def single_author(self) -> bool:
        """True when every counted commit is by one person, so a bus factor of 1 is a given."""
        return len(self.authors) == 1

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
    skip_bots: bool = True,
    exclude_authors: Iterable[str] = (),
) -> Analysis:
    """Aggregate commits (newest first, as git log prints them).

    ``current_files``: if given, only files that still exist are reported.
    ``knowledge_share``: an author "knows" a file once they wrote at least this
    share of it; used for the bus factor.
    ``skip_bots`` / ``exclude_authors``: drop commits by automated accounts or
    by authors whose name or email matches one of the globs.
    """
    excludes = tuple(excludes)
    exclude_authors = tuple(exclude_authors)
    kept: list[Commit] = []
    skipped = 0
    skipped_names: dict[str, str] = {}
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
        if (skip_bots and is_bot(commit.author, commit.email)) or (
            exclude_authors and matches_author(commit.author, commit.email, exclude_authors)
        ):
            skipped += 1
            skipped_names.setdefault(commit.email, commit.author)
            # Still follow renames made by skipped commits, so history stays joined up.
            for change in commit.changes:
                if change.old_path and change.old_path != change.path:
                    aliases[change.old_path] = canonical(change.path)
            continue
        kept.append(commit)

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
    removed_set = set(removed)
    orphaned = sum(1 for people in _knowers(files.values(), knowledge_share) if people <= removed_set)

    timestamps = [c.timestamp for c in kept]
    return Analysis(
        total_commits=len(kept),
        files=files,
        authors=authors,
        hotspots=hotspots,
        silos=silos,
        bus_factor=factor,
        bus_factor_authors=removed,
        knowledge_share=knowledge_share,
        silo_share=silo_share,
        orphaned_files=orphaned if removed else 0,
        skipped_commits=skipped,
        skipped_authors=sorted(skipped_names.values(), key=str.lower),
        first_commit=min(timestamps, default=0),
        last_commit=max(timestamps, default=0),
    )


def _knowers(files: Iterable[FileStats], knowledge_share: float) -> list[set[str]]:
    """For each file with history, the authors who wrote at least ``knowledge_share`` of it (always incl. the owner)."""
    result = []
    for stats in files:
        shares = stats.shares()
        if not shares:
            continue
        owner, _ = stats.owner()
        people = {email for email, share in shares.items() if share >= knowledge_share}
        people.add(owner)
        result.append(people)
    return result


def bus_factor(files: Iterable[FileStats], knowledge_share: float = 0.2) -> tuple[int, list[str]]:
    """Smallest set of authors whose departure leaves over half the files with nobody who knows them.

    Greedy approximation (after Avelino et al., "A novel approach for estimating
    truck factors", 2016): keep removing the author who knows the most files
    still covered until more than 50% of files are orphaned.
    """
    knowers = _knowers(files, knowledge_share)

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
