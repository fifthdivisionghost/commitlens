# commitlens

**See who knows what in a git repository.**

`commitlens` reads a repo's git history and tells you three things:

- **Hotspots**: the files that change most often. They are where bugs and merge conflicts tend to cluster.
- **Knowledge silos**: busy files that are mostly written by one person.
- **Bus factor**: how many people could leave before over half the codebase has nobody who knows it.

It's a single command with no dependencies beyond Python 3.10+ and git, and it takes about two seconds on a repo with 50k commits.

![commitlens running on a demo repository](docs/demo.gif)

## Install

```bash
pipx install git+https://github.com/fifthdivisionghost/commitlens
```

To update later, run `pipx upgrade commitlens`.

**No `pipx`?** If the shell says `command not found: pipx`, install it first. [pipx](https://pipx.pypa.io) installs Python command-line tools in their own environments, so they don't clash with anything else. Plain `pip install` often won't work here, because Homebrew's Python and many Linux distributions block system-wide installs.

```bash
# macOS
brew install pipx && pipx ensurepath

# Debian / Ubuntu
sudo apt install pipx && pipx ensurepath

# Windows
py -m pip install --user pipx && py -m pipx ensurepath
```

Then open a new terminal so the updated `PATH` applies, and run the install command above.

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
commitlens --exclude-author "ci-*"  # skip more automation accounts
commitlens -o report.html          # standalone HTML report to share or print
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
| `--include-bots` | | Count commits by bots such as `dependabot[bot]` (skipped by default) |
| `--exclude-author GLOB` | | Ignore commits by authors whose name or email matches, e.g. `"*@contractor.io"` (repeatable) |
| `--include-deleted` | | Also report files that no longer exist at `HEAD` |
| `-n`, `--limit` | `10` | Rows per table |
| `--silo-share` | `0.8` | Owner share that makes a file a silo |
| `--silo-min-commits` | `3` | Ignore silos with fewer commits than this |
| `-f`, `--format` | `text` | `text`, `markdown`, `json` or `html` |
| `-o`, `--output FILE` | | Write to a file instead of the terminal. The format follows the extension (`.html`, `.md`, `.json`) unless `--format` is given |
| `--fail-under N` | | Exit 1 when the bus factor is below `N` |
| `--color` | `auto` | `auto`, `always` or `never` (respects `NO_COLOR`) |

## HTML report

`commitlens -o report.html` writes a single self-contained page: the bus factor and who it depends on, then hotspots, knowledge silos, contributors, and a short note on how the numbers are made. It has no scripts, web fonts or external requests, so it opens offline and is safe to attach to an issue or email. It follows your system's light or dark setting, reflows on phones, and prints cleanly.

## How it works

`commitlens` runs a single `git log --no-merges --numstat -M` and aggregates the result.

- **Ownership** is by lines changed: an author's share of a file is the lines they added plus deleted, divided by everyone's. Binary files fall back to commit counts.
- **Renames are followed.** History under `old/path.py` counts toward `new/path.py`.
- **Identities** go through `.mailmap`, so one person committing from two emails can be merged.
- **Bus factor** uses the greedy truck-factor algorithm from [Avelino et al. (2016)](https://arxiv.org/abs/1604.06766). An author "knows" a file once they wrote at least 20% of it. The tool removes whoever knows the most files, again and again, until more than half the files have nobody left who knows them. The number of people removed is the bus factor.
- **Bots are skipped** by default: `dependabot[bot]`, `github-actions[bot]`, Renovate, and names like `release-bot` or `BrewTestBot`. A bot that bumps `requirements.txt` every week would otherwise make it the top hotspot. The report says how many commits it skipped. Use `--include-bots` to count them, or `--exclude-author` to catch any the detection misses.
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

The demo GIF uses a fictional repo, built by a script, so it can be rebuilt (rendering needs Pillow):

```bash
python scripts/demo_repo.py /tmp/acme-api
(cd /tmp/acme-api && commitlens --since "1 year ago" -n 5 --color always) > /tmp/demo.ansi
python scripts/render_gif.py /tmp/demo.ansi 'commitlens --since "1 year ago" -n 5' docs/demo.gif
```

## License

MIT
