# Repo Review Digest

Repo Review Digest is a small local manual script that scans repos you touched recently, runs a few deterministic hygiene checks, optionally asks OpenAI for a concise review, and writes one markdown report.

It is intentionally small:

- local only
- manual run
- no daemon
- no database
- no browser UI
- no multi-agent orchestration

## Run

```bash
python run_repo_review.py
```

Optional flags:

```bash
python run_repo_review.py --days 2 --max-repos 5 --deterministic-only --output output/custom_report.md
```

The script prints the digest to the terminal and writes a markdown report to `output/repo_review_report.md` by default.
Use `--deterministic-only` to guarantee that no LLM or network call is attempted.

The default workflow is unchanged: the tool first finds repos touched within the configured lookback window, then reviews only those repos.

## Test

The repo uses only the Python standard library, so there are no third-party dependencies to install for the test suite.

```bash
python -m unittest discover -s tests -v
```

## Inputs And Output

Expected inputs:

- local Git repos under `REPO_REVIEW_PROJECTS_ROOT` or `~/projects`
- optional `.env` or shell environment overrides
- optional `OPENAI_API_KEY` for LLM-assisted review

Expected output:

- terminal output with the full markdown digest
- a markdown report written to `output/repo_review_report.md` by default
- one section per repo touched in the lookback window with branch, commits, changed files, risk, and cleanup guidance

## Config

Defaults live in `config.py`.

Useful environment overrides:

- `REPO_REVIEW_PROJECTS_ROOT`
- `REPO_REVIEW_LOOKBACK_DAYS`
- `REPO_REVIEW_MAX_REPOS`
- `REPO_REVIEW_MAX_CHANGED_FILES`
- `REPO_REVIEW_OUTPUT_PATH`
- `REPO_REVIEW_EXCLUDE_REPOS`
- `REPO_REVIEW_INCLUDE_REPOS`
- `OPENAI_API_KEY`
- `OPENAI_MODEL`
- `OPENAI_TIMEOUT_SECONDS`

`OPENAI_API_KEY` is optional. If it is missing, if you pass `--deterministic-only`, or if the API call fails, the script still produces a report from deterministic scanning and checks.

You can also place these values in a local `.env` file. Existing shell environment variables still take precedence.

Optional exact-name repo filters are applied only after touched repos are discovered:

- `REPO_REVIEW_EXCLUDE_REPOS` removes matching repo names from the touched set
- `REPO_REVIEW_INCLUDE_REPOS` keeps only repos that are both touched and listed
- if both are set, exclude runs first and include runs second

Example `.env` snippet:

```bash
REPO_REVIEW_EXCLUDE_REPOS=noisy-sandbox,throwaway-spike
REPO_REVIEW_INCLUDE_REPOS=Repo-Review-Digest,client-api
```

## What It Reviews

For each repo touched in the lookback window, the MVP gathers:

- repo name and path
- current branch
- recent commit messages in the lookback window
- changed files
- compact diff stats
- uncommitted change status

Deterministic checks include:

- missing `README`
- missing `.gitignore`
- tracked secret-like file heuristics
- large change set
- code changes without tests touched
- docs drift clues
- uncommitted changes
