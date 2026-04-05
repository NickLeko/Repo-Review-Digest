from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import re
import subprocess

from config import AppConfig


IGNORED_WALK_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    ".next",
}


@dataclass(slots=True)
class DiffSummary:
    files_changed: int = 0
    insertions: int = 0
    deletions: int = 0

    def to_line(self) -> str:
        parts: list[str] = []
        if self.files_changed:
            label = "file" if self.files_changed == 1 else "files"
            parts.append(f"{self.files_changed} {label}")
        if self.insertions:
            label = "insertion" if self.insertions == 1 else "insertions"
            parts.append(f"{self.insertions} {label}")
        if self.deletions:
            label = "deletion" if self.deletions == 1 else "deletions"
            parts.append(f"{self.deletions} {label}")
        return ", ".join(parts) if parts else "No diff stats captured."


@dataclass(slots=True)
class RepoMetadata:
    name: str
    path: Path
    branch: str
    recent_commits: list[str]
    changed_files: list[str]
    diff_stat: str
    diff_summary: DiffSummary
    has_uncommitted_changes: bool
    dirty_files: list[str] = field(default_factory=list)
    tracked_files: list[str] = field(default_factory=list)
    last_changed_at: datetime | None = None


def discover_git_repos(root: Path) -> list[Path]:
    root = root.expanduser()
    if not root.exists():
        return []
    root = root.resolve()

    repos: list[Path] = []
    for current_root, dirnames, filenames in os.walk(root):
        current_path = Path(current_root).resolve()

        if ".git" in dirnames or ".git" in filenames:
            repos.append(current_path)
            dirnames[:] = []
            continue

        dirnames[:] = [
            directory
            for directory in dirnames
            if directory not in IGNORED_WALK_DIRS and not directory.startswith(".")
        ]

    return repos


def discover_recent_repos(
    config: AppConfig,
    now: datetime | None = None,
) -> list[RepoMetadata]:
    reference_time = now or datetime.now().astimezone()
    if reference_time.tzinfo is None:
        reference_time = reference_time.replace(tzinfo=timezone.utc)
    since = reference_time - timedelta(days=config.lookback_days)

    recent_repo_activity: list[tuple[Path, datetime]] = []
    for repo_path in discover_git_repos(config.projects_root):
        last_changed_at = get_repo_last_changed_at(repo_path, since)
        if last_changed_at is not None:
            recent_repo_activity.append((repo_path, last_changed_at))

    recent_repo_activity.sort(key=lambda item: item[1], reverse=True)
    recent_repo_activity = _filter_recent_repo_activity(recent_repo_activity, config)
    selected = recent_repo_activity[: config.max_repos]

    return [
        collect_repo_metadata(
            repo_path,
            since=since,
            config=config,
            last_changed_at=last_changed_at,
        )
        for repo_path, last_changed_at in selected
    ]


def _filter_recent_repo_activity(
    recent_repo_activity: list[tuple[Path, datetime]],
    config: AppConfig,
) -> list[tuple[Path, datetime]]:
    filtered = recent_repo_activity

    if config.exclude_repo_names:
        excluded = set(config.exclude_repo_names)
        filtered = [
            item for item in filtered if item[0].name not in excluded
        ]

    if config.include_repo_names:
        included = set(config.include_repo_names)
        filtered = [
            item for item in filtered if item[0].name in included
        ]

    return filtered


def get_repo_last_changed_at(repo_path: Path, since: datetime) -> datetime | None:
    latest_commit_at = _latest_commit_timestamp_since(repo_path, since)
    latest_dirty_at = _latest_dirty_timestamp(repo_path, since)

    timestamps = [timestamp for timestamp in (latest_commit_at, latest_dirty_at) if timestamp]
    if not timestamps:
        return None
    return max(timestamps)


def collect_repo_metadata(
    repo_path: Path,
    *,
    since: datetime,
    config: AppConfig,
    last_changed_at: datetime | None = None,
) -> RepoMetadata:
    repo_path = repo_path.expanduser().resolve()
    branch = (
        _run_git(repo_path, ["rev-parse", "--abbrev-ref", "HEAD"])
        or _run_git(repo_path, ["symbolic-ref", "--short", "HEAD"])
        or "unknown"
    )
    recent_commits = _run_git_lines(
        repo_path,
        [
            "log",
            f"--since={since.isoformat()}",
            "-n",
            str(config.recent_commit_limit),
            "--pretty=format:%h %s",
        ],
    )
    status_lines = _run_git_lines(
        repo_path, ["status", "--porcelain", "--untracked-files=all"]
    )
    dirty_files = _parse_status_paths(status_lines)
    tracked_files = _run_git_lines(repo_path, ["ls-files"])

    committed_files: list[str] = []
    committed_diff_stat = ""
    committed_summary = DiffSummary()
    if recent_commits:
        committed_files, committed_diff_stat, committed_summary = _committed_changes_since(
            repo_path, since
        )

    staged_diff_stat = _run_git(repo_path, ["diff", "--stat", "--cached"])
    unstaged_diff_stat = _run_git(repo_path, ["diff", "--stat"])
    staged_summary = _parse_shortstat(
        _run_git(repo_path, ["diff", "--shortstat", "--cached"])
    )
    unstaged_summary = _parse_shortstat(_run_git(repo_path, ["diff", "--shortstat"]))

    changed_files = _unique_paths([*committed_files, *dirty_files])
    diff_summary = _combine_diff_summaries(
        committed_summary, staged_summary, unstaged_summary
    )
    diff_stat = _combine_diff_stat_sections(
        committed=committed_diff_stat,
        staged=staged_diff_stat,
        unstaged=unstaged_diff_stat,
        untracked=_untracked_files(status_lines),
    )

    return RepoMetadata(
        name=repo_path.name,
        path=repo_path,
        branch=branch,
        recent_commits=recent_commits,
        changed_files=changed_files,
        diff_stat=diff_stat,
        diff_summary=diff_summary,
        has_uncommitted_changes=bool(status_lines),
        dirty_files=dirty_files,
        tracked_files=tracked_files,
        last_changed_at=last_changed_at,
    )


def _latest_commit_timestamp_since(repo_path: Path, since: datetime) -> datetime | None:
    raw_timestamp = _run_git(
        repo_path,
        ["log", "-1", f"--since={since.isoformat()}", "--format=%ct"],
    )
    if not raw_timestamp:
        return None
    return datetime.fromtimestamp(int(raw_timestamp), tz=timezone.utc).astimezone()


def _latest_dirty_timestamp(repo_path: Path, since: datetime) -> datetime | None:
    status_lines = _run_git_lines(
        repo_path, ["status", "--porcelain", "--untracked-files=all"]
    )
    latest_dirty_at: datetime | None = None
    for relative_path in _parse_status_paths(status_lines):
        absolute_path = repo_path / relative_path
        if not absolute_path.exists():
            continue
        modified_at = datetime.fromtimestamp(
            absolute_path.stat().st_mtime, tz=timezone.utc
        ).astimezone()
        if modified_at < since:
            continue
        if latest_dirty_at is None or modified_at > latest_dirty_at:
            latest_dirty_at = modified_at
    return latest_dirty_at


def _committed_changes_since(
    repo_path: Path,
    since: datetime,
) -> tuple[list[str], str, DiffSummary]:
    if not _run_git(repo_path, ["rev-parse", "--verify", "HEAD"]):
        return [], "", DiffSummary()

    before_sha = _run_git(
        repo_path, ["rev-list", "-1", f"--before={since.isoformat()}", "HEAD"]
    )
    if not before_sha:
        changed_files = _run_git_lines(repo_path, ["show", "--format=", "--name-only", "HEAD"])
        diff_stat = _run_git(repo_path, ["show", "--format=", "--stat", "HEAD"])
        diff_summary = _parse_shortstat(
            _run_git(repo_path, ["show", "--format=", "--shortstat", "HEAD"])
        )
        return changed_files, diff_stat, diff_summary

    diff_args = [f"{before_sha}..HEAD"]

    changed_files = _run_git_lines(repo_path, ["diff", "--name-only", *diff_args])
    diff_stat = _run_git(repo_path, ["diff", "--stat", *diff_args])
    diff_summary = _parse_shortstat(
        _run_git(repo_path, ["diff", "--shortstat", *diff_args])
    )
    return changed_files, diff_stat, diff_summary


def _combine_diff_stat_sections(
    *,
    committed: str,
    staged: str,
    unstaged: str,
    untracked: list[str],
) -> str:
    sections: list[str] = []
    if committed:
        sections.append(f"Committed in lookback:\n{committed}")
    if staged:
        sections.append(f"Staged:\n{staged}")
    if unstaged:
        sections.append(f"Unstaged:\n{unstaged}")
    if untracked:
        sections.append("Untracked:\n" + "\n".join(untracked[:10]))
    return "\n\n".join(section for section in sections if section).strip()


def _combine_diff_summaries(*summaries: DiffSummary) -> DiffSummary:
    combined = DiffSummary()
    for summary in summaries:
        combined.files_changed += summary.files_changed
        combined.insertions += summary.insertions
        combined.deletions += summary.deletions
    return combined


def _parse_status_paths(status_lines: list[str]) -> list[str]:
    parsed_paths: list[str] = []
    for line in status_lines:
        if len(line) < 4:
            continue
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        parsed_paths.append(path.strip())
    return parsed_paths


def _untracked_files(status_lines: list[str]) -> list[str]:
    untracked: list[str] = []
    for line in status_lines:
        if line.startswith("?? "):
            untracked.append(line[3:].strip())
    return untracked


def _parse_shortstat(raw_shortstat: str) -> DiffSummary:
    files_changed = _extract_shortstat_count(raw_shortstat, r"(\d+)\s+files?\s+changed")
    insertions = _extract_shortstat_count(raw_shortstat, r"(\d+)\s+insertions?\(\+\)")
    deletions = _extract_shortstat_count(raw_shortstat, r"(\d+)\s+deletions?\(-\)")
    return DiffSummary(
        files_changed=files_changed,
        insertions=insertions,
        deletions=deletions,
    )


def _extract_shortstat_count(raw_shortstat: str, pattern: str) -> int:
    match = re.search(pattern, raw_shortstat)
    return int(match.group(1)) if match else 0


def _unique_paths(paths: list[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for path in paths:
        if not path or path in seen:
            continue
        seen.add(path)
        unique.append(path)
    return unique


def _run_git(repo_path: Path, args: list[str]) -> str:
    process = subprocess.run(
        ["git", *args],
        cwd=repo_path,
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode != 0:
        return ""
    return process.stdout.strip()


def _run_git_lines(repo_path: Path, args: list[str]) -> list[str]:
    output = _run_git(repo_path, args)
    if not output:
        return []
    return [line.strip() for line in output.splitlines() if line.strip()]
