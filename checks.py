from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from config import AppConfig
from repo_scanner import RepoMetadata


CODE_EXTENSIONS = {
    ".py",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".go",
    ".rb",
    ".rs",
    ".java",
    ".kt",
    ".swift",
    ".sh",
    ".bash",
    ".zsh",
}
DOC_EXTENSIONS = {".md", ".rst", ".adoc", ".txt"}


@dataclass(slots=True)
class CheckFinding:
    code: str
    severity: str
    title: str
    detail: str
    action_hint: str = ""


def run_checks(repo: RepoMetadata, config: AppConfig) -> list[CheckFinding]:
    findings: list[CheckFinding] = []
    root_filenames = _root_filenames(repo.path)

    if not _has_readme(root_filenames):
        findings.append(
            CheckFinding(
                code="missing_readme",
                severity="low",
                title="Missing README",
                detail="No root README was found.",
                action_hint="Add a short README with purpose, run command, and current status.",
            )
        )

    if ".gitignore" not in root_filenames:
        findings.append(
            CheckFinding(
                code="missing_gitignore",
                severity="medium",
                title="Missing .gitignore",
                detail="The repo root does not contain a .gitignore file.",
                action_hint="Add a focused .gitignore before more local artifacts get tracked.",
            )
        )

    suspicious_files = find_suspicious_tracked_files(repo.tracked_files)
    if suspicious_files:
        findings.append(
            CheckFinding(
                code="tracked_secret_like_file",
                severity="high",
                title="Tracked secret-like file",
                detail=f"Tracked files look sensitive: {', '.join(suspicious_files[:3])}.",
                action_hint="Remove or replace sensitive tracked files and rotate any real secrets.",
            )
        )

    files_touched = max(repo.diff_summary.files_changed, len(repo.changed_files))
    lines_touched = repo.diff_summary.insertions + repo.diff_summary.deletions
    if (
        files_touched >= config.large_diff_files_threshold
        or lines_touched >= config.large_diff_lines_threshold
    ):
        findings.append(
            CheckFinding(
                code="large_diff",
                severity="medium",
                title="Large change set",
                detail=f"The recent change set is sizable: {repo.diff_summary.to_line()}.",
                action_hint="Split follow-up cleanup into the highest-risk area before context fades.",
            )
        )

    file_counts = classify_touched_files(repo.changed_files)
    if (
        file_counts["code"] >= config.code_without_tests_threshold
        and file_counts["tests"] == 0
    ):
        findings.append(
            CheckFinding(
                code="code_without_tests",
                severity="medium",
                title="Code changes without tests",
                detail=(
                    f"{file_counts['code']} code files changed with no obvious test files touched."
                ),
                action_hint="Add or update at least one focused regression test around the changed path.",
            )
        )

    if file_counts["code"] >= config.docs_drift_threshold and file_counts["docs"] == 0:
        findings.append(
            CheckFinding(
                code="docs_drift",
                severity="low",
                title="Docs drift clue",
                detail="A fair amount of code changed without docs or README updates.",
                action_hint="If behavior changed, add a brief README or docs note while context is fresh.",
            )
        )

    if repo.has_uncommitted_changes:
        findings.append(
            CheckFinding(
                code="uncommitted_changes",
                severity="medium",
                title="Uncommitted changes",
                detail="The working tree still has uncommitted changes.",
                action_hint="Commit, stash, or discard the current working tree changes.",
            )
        )

    return findings


def find_suspicious_tracked_files(tracked_files: list[str]) -> list[str]:
    suspicious: list[str] = []
    for file_path in tracked_files:
        lower = file_path.lower()
        name = Path(lower).name

        if name.startswith(".env") and not _is_example_env_file(name):
            suspicious.append(file_path)
            continue

        if name in {"id_rsa", "id_dsa", "credentials.json", "secrets.json"}:
            suspicious.append(file_path)
            continue

        if lower.endswith((".pem", ".p12", ".pfx")):
            suspicious.append(file_path)
            continue

        if lower.endswith(".key") and "public" not in name:
            suspicious.append(file_path)
            continue

    return suspicious


def classify_touched_files(paths: list[str]) -> dict[str, int]:
    counts = {"code": 0, "tests": 0, "docs": 0}
    for raw_path in paths:
        lower = raw_path.lower()
        if _is_test_file(lower):
            counts["tests"] += 1
        elif _is_doc_file(lower):
            counts["docs"] += 1
        elif _is_code_file(lower):
            counts["code"] += 1
    return counts


def _root_filenames(repo_path: Path) -> set[str]:
    try:
        return {child.name.lower() for child in repo_path.iterdir()}
    except FileNotFoundError:
        return set()


def _has_readme(root_filenames: set[str]) -> bool:
    return any(name.startswith("readme") for name in root_filenames)


def _is_example_env_file(name: str) -> bool:
    return name.endswith((".example", ".sample", ".template", ".dist"))


def _is_test_file(path: str) -> bool:
    file_name = Path(path).name
    return (
        "/tests/" in f"/{path}"
        or path.startswith("tests/")
        or file_name.startswith("test_")
        or file_name.endswith("_test.py")
        or ".test." in file_name
        or ".spec." in file_name
    )


def _is_doc_file(path: str) -> bool:
    if path.startswith("docs/") or "/docs/" in path or Path(path).name.startswith("readme"):
        return True
    return Path(path).suffix in DOC_EXTENSIONS


def _is_code_file(path: str) -> bool:
    return Path(path).suffix in CODE_EXTENSIONS
