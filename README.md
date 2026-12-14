# commitlens

**See who knows what in a git repository.**

`commitlens` reads a repo's git history and tells you three things:

- **Hotspots**: the files that change most often. They are where bugs and merge conflicts tend to cluster.
- **Knowledge silos**: busy files that are mostly written by one person.
- **Bus factor**: how many people could leave before over half the codebase has nobody who knows it.

It's a single command with no dependencies beyond Python 3.10+ and git, and it takes about two seconds on a repo with 50k commits.

```
$ commitlens --since "1 year ago"
commitlens · acme-api
1284 commits · 14 authors · 612 files · 2025-12-02 → 2026-12-11

Bus factor: 2  (medium risk)
  If Priya Nair, Tom Becker left, over half the files would have nobody who knows them.

Hotspots  most frequently changed files
  file                         commits       lines  authors  main author         last change
  ───────────────────────────  ───────  ──────────  ───────  ──────────────────  ───────────
  src/billing/invoice.py            94  +2210/-1385       7  Priya Nair (61%)    2d ago
  src/api/routes.py                 81   +1630/-902       9  Tom Becker (38%)    5h ago
  src/auth/session.py               57    +840/-511       3  Priya Nair (88%)    9d ago

Knowledge silos  active files mostly written by one person
  file                         commits  owner               last change
  ───────────────────────────  ───────  ──────────────────  ───────────
  src/auth/session.py               57  Priya Nair (88%)    9d ago
  src/billing/tax.py                33  Priya Nair (93%)    1mo ago
```

## Install

```bash
pipx install git+https://github.com/fifthdivisionghost/commitlens
```

Or from a clone:

```bash
pip install .
```

## Usage

```bash
commitlens                         # current repo, all history
commitlens ~/code/project          # another repo
commitlens --since "6 months ago"  # recent activity only
commitlens --path src/ --path lib/ # part of the repo
commitlens --format markdown       # paste into a PR, wiki or issue
commitlens --format json | jq .    # feed into other tools
commitlens --fail-under 2          # exit 1 if bus factor < 2 (CI gate)
```

| Option | Default | Description |
| --- | --- | --- |
| `--since`, `--until` | | Date range, anything git understands (`2025-01-01`, `"3 weeks ago"`) |
| `--path PATHSPEC` | | Limit to paths (repeatable) |
| `--exclude GLOB` | | Ignore matching files (repeatable) |
| `--no-default-excludes` | | Also count lockfiles, minified bundles, `vendor/`, `dist/` |
| `--include-deleted` | | Also report files that no longer exist at `HEAD` |
| `-n`, `--limit` | `10` | Rows per table |
| `--silo-share` | `0.8` | Owner share that makes a file a silo |
| `--silo-min-commits` | `3` | Ignore silos with fewer commits than this |
| `-f`, `--format` | `text` | `text`, `markdown` or `json` |
| `--fail-under N` | | Exit 1 when the bus factor is below `N` |
| `--color` | `auto` | `auto`, `always` or `never` (respects `NO_COLOR`) |

## How it works

`commitlens` runs a single `git log --no-merges --numstat -M` and aggregates the result.

- **Ownership** is by lines changed: an author's share of a file is the lines they added plus deleted, divided by everyone's. Binary files fall back to commit counts.
- **Renames are followed.** History under `old/path.py` counts toward `new/path.py`.
- **Identities** go through `.mailmap`, so one person committing from two emails can be merged.
- **Bus factor** uses the greedy truck-factor algorithm from [Avelino et al. (2016)](https://arxiv.org/abs/1604.06766). An author "knows" a file once they wrote at least 20% of it. The tool removes whoever knows the most files, again and again, until more than half the files have nobody left who knows them. The number of people removed is the bus factor.
- Lockfiles, minified assets and vendored code are skipped by default, because they inflate churn without carrying knowledge.

These are heuristics. Lines changed is a rough measure of knowledge: it misses code review, pairing and design work. Treat the numbers as prompts for a conversation, not as performance metrics.

## Use in CI

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0          # full history is required
- run: pipx install git+https://github.com/fifthdivisionghost/commitlens
- run: commitlens --since "1 year ago" --format markdown >> "$GITHUB_STEP_SUMMARY"
- run: commitlens --since "1 year ago" --fail-under 2
```

## Development

```bash
python -m unittest discover -s tests -v
```

The tests build throwaway git repos, so they need `git` on your `PATH`.

## License

MIT
