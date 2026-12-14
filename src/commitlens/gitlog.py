"""Read and parse `git log --numstat` output."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

RECORD_SEP = "\x1e"
FIELD_SEP = "\x1f"
# %aN / %aE respect .mailmap, so one person with several emails can be merged.
LOG_FORMAT = f"{RECORD_SEP}%H{FIELD_SEP}%aN{FIELD_SEP}%aE{FIELD_SEP}%at"


class GitError(RuntimeError):
    """Raised when git is missing or a git command fails."""


@dataclass(frozen=True)
class FileChange:
    path: str
    added: int
    deleted: int
    old_path: Optional[str] = None
    binary: bool = False

    @property
    def churn(self) -> int:
        return self.added + self.deleted


@dataclass
class Commit:
    sha: str
    author: str
    email: str
    timestamp: int
    changes: list[FileChange] = field(default_factory=list)


def split_rename(path: str) -> tuple[Optional[str], str]:
    """Turn numstat rename notation into (old_path, new_path).

    git prints renames as either ``old => new`` or ``dir/{old => new}/file``.
    Paths without a rename come back as ``(None, path)``.
    """
    if " => " not in path:
        return None, path

    start = path.find("{")
    end = path.find("}", start + 1)
    if start != -1 and end != -1 and " => " in path[start:end]:
        old_part, new_part = path[start + 1 : end].split(" => ", 1)
        prefix, suffix = path[:start], path[end + 1 :]
        old = _clean(prefix + old_part + suffix)
        new = _clean(prefix + new_part + suffix)
        return old, new

    old, new = path.split(" => ", 1)
    return old, new


def _clean(path: str) -> str:
    while "//" in path:
        path = path.replace("//", "/")
    return path.lstrip("/")


def parse_log(text: str) -> list[Commit]:
    commits: list[Commit] = []
    for chunk in text.split(RECORD_SEP):
        chunk = chunk.strip("\n")
        if not chunk:
            continue
        header, _, body = chunk.partition("\n")
        fields = header.split(FIELD_SEP)
        if len(fields) != 4:
            continue
        sha, author, email, ts = fields
        commit = Commit(sha=sha, author=author, email=email.strip().lower(), timestamp=int(ts))
        for line in body.splitlines():
            parts = line.split("\t", 2)
            if len(parts) != 3:
                continue
            added, deleted, raw_path = parts
            binary = added == "-" or deleted == "-"
            old_path, path = split_rename(raw_path)
            commit.changes.append(
                FileChange(
                    path=path,
                    added=0 if binary else int(added),
                    deleted=0 if binary else int(deleted),
                    old_path=old_path,
                    binary=binary,
                )
            )
        commits.append(commit)
    return commits


def _git(repo: Path, *args: str) -> str:
    cmd = ["git", "-C", str(repo), "-c", "core.quotepath=off", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise GitError("git is not installed or not on PATH") from exc
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {args[0]} failed with exit code {proc.returncode}")
    return proc.stdout


def has_commits(repo: Path) -> bool:
    try:
        _git(repo, "rev-parse", "--verify", "--quiet", "HEAD")
    except GitError:
        return False
    return True


def ensure_repo(repo: Path) -> None:
    if not repo.exists():
        raise GitError(f"{repo} does not exist")
    try:
        _git(repo, "rev-parse", "--git-dir")
    except GitError as exc:
        raise GitError(f"{repo} is not a git repository") from exc


def read_log(
    repo: Path,
    since: Optional[str] = None,
    until: Optional[str] = None,
    paths: Iterable[str] = (),
) -> list[Commit]:
    """Return non-merge commits, newest first, with per-file line counts."""
    if not has_commits(repo):
        return []
    args = ["log", "--no-merges", "--numstat", "-M", f"--format={LOG_FORMAT}"]
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    args.append("--")
    args.extend(paths)
    return parse_log(_git(repo, *args))


def tracked_files(repo: Path) -> set[str]:
    """Files present at HEAD."""
    if not has_commits(repo):
        return set()
    out = _git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    return {p for p in out.split("\0") if p}
