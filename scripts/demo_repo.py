"""Build a fictional git repo with a year of history, used for the README demo.

    python scripts/demo_repo.py /tmp/acme-api

Every name and file in it is made up. Output is deterministic for a given seed.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

AUTHORS = {
    "priya": ("Priya Nair", "priya@acme.dev"),
    "tom": ("Tom Becker", "tom@acme.dev"),
    "lena": ("Lena Okafor", "lena@acme.dev"),
    "diego": ("Diego Alvarez", "diego@acme.dev"),
    "yuki": ("Yuki Tanaka", "yuki@acme.dev"),
    "sam": ("Sam Whitfield", "sam@acme.dev"),
}

# file -> (how often it changes, {author: share of the work})
FILES = {
    "src/billing/invoice.py": (10, {"priya": 7, "tom": 1, "lena": 1, "diego": 1}),
    "src/api/routes.py": (9, {"tom": 6, "lena": 1, "diego": 1, "yuki": 1}),
    "src/auth/session.py": (6, {"priya": 9, "sam": 1}),
    "src/db/models.py": (6, {"tom": 6, "diego": 1}),
    "src/billing/tax.py": (4, {"priya": 12}),
    "src/api/schemas.py": (5, {"tom": 6, "lena": 1, "yuki": 1}),
    "src/db/migrations.py": (4, {"tom": 9, "diego": 1}),
    "src/auth/tokens.py": (3, {"priya": 8, "sam": 1}),
    "src/notifications/email.py": (3, {"yuki": 6, "lena": 2}),
    "src/utils/dates.py": (2, {"diego": 3, "yuki": 2, "sam": 2}),
    "tests/test_invoice.py": (5, {"priya": 6, "lena": 1}),
    "tests/test_routes.py": (5, {"lena": 5, "tom": 2}),
    "tests/test_session.py": (2, {"priya": 5, "sam": 1}),
    "Dockerfile": (1, {"sam": 5, "tom": 1}),
    "README.md": (1, {"tom": 4, "lena": 1, "sam": 1}),
    "package-lock.json": (2, {"yuki": 1, "lena": 1}),
}

WORDS = "amount total customer invoice session token route schema retry cache user order tax rate due".split()


def run(repo: Path, *args: str, env: dict | None = None) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def build(repo: Path, commits: int = 420, seed: int = 7) -> None:
    rng = random.Random(seed)
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir(parents=True)
    base_env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    run(repo, "init", "-q", "-b", "main", env=base_env)

    contents: dict[str, list[str]] = {path: [] for path in FILES}
    end = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=5)
    start = end - timedelta(days=365)
    times = sorted(start + (end - start) * rng.random() for _ in range(commits))

    paths = list(FILES)
    for n, when in enumerate(times):
        path = rng.choices(paths, weights=[FILES[p][0] for p in paths])[0]
        owners = FILES[path][1]
        author = rng.choices(list(owners), weights=list(owners.values()))[0]
        touched = [path]
        if rng.random() < 0.3:  # sometimes touch a related file too
            others = [p for p in paths if author in FILES[p][1] and p != path]
            if others:
                touched.append(rng.choice(others))

        for p in touched:
            lines = contents[p]
            big = p == "package-lock.json"
            for _ in range(min(len(lines), rng.randint(0, 12))):
                lines.pop(rng.randrange(len(lines)))
            for _ in range(rng.randint(40, 300) if big else rng.randint(2, 30)):
                lines.insert(rng.randint(0, len(lines)), f"{rng.choice(WORDS)}_{n}_{rng.randint(0, 9999)}")
            file = repo / p
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("\n".join(lines) + "\n")

        name, email = AUTHORS[author]
        stamp = f"{int(when.timestamp())} +0000"
        env = {
            **base_env,
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
            "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_DATE": stamp,
        }
        run(repo, "add", "-A", env=env)
        run(repo, "commit", "-q", "-m", f"Update {Path(path).stem}", env=env)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} TARGET_DIR")
    build(Path(sys.argv[1]))
