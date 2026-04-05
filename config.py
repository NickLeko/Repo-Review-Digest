from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import os


@dataclass(slots=True)
class AppConfig:
    projects_root: Path
    lookback_days: float = 1.0
    max_repos: int = 3
    max_changed_files: int = 10
    output_path: Path = Path("output/repo_review_report.md")
    include_repo_names: tuple[str, ...] = ()
    exclude_repo_names: tuple[str, ...] = ()
    max_codex_prompts: int = 2
    recent_commit_limit: int = 5
    large_diff_files_threshold: int = 20
    large_diff_lines_threshold: int = 400
    code_without_tests_threshold: int = 5
    docs_drift_threshold: int = 8
    openai_model: str = "gpt-5-mini"
    openai_timeout_seconds: int = 20


def load_dotenv(dotenv_path: str | Path = ".env") -> None:
    path = Path(dotenv_path).expanduser()
    if not path.is_file():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue

        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        os.environ.setdefault(key, value)


def default_config() -> AppConfig:
    return AppConfig(
        projects_root=Path(
            os.getenv("REPO_REVIEW_PROJECTS_ROOT", "~/projects")
        ).expanduser(),
        lookback_days=float(os.getenv("REPO_REVIEW_LOOKBACK_DAYS", "1")),
        max_repos=int(os.getenv("REPO_REVIEW_MAX_REPOS", "3")),
        max_changed_files=int(os.getenv("REPO_REVIEW_MAX_CHANGED_FILES", "10")),
        output_path=Path(
            os.getenv("REPO_REVIEW_OUTPUT_PATH", "output/repo_review_report.md")
        ).expanduser(),
        include_repo_names=_parse_repo_name_list(
            os.getenv("REPO_REVIEW_INCLUDE_REPOS")
        ),
        exclude_repo_names=_parse_repo_name_list(
            os.getenv("REPO_REVIEW_EXCLUDE_REPOS")
        ),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5-mini"),
        openai_timeout_seconds=int(os.getenv("OPENAI_TIMEOUT_SECONDS", "20")),
    )


def with_overrides(
    config: AppConfig,
    *,
    lookback_days: float | None = None,
    max_repos: int | None = None,
    output_path: str | Path | None = None,
) -> AppConfig:
    overrides: dict[str, object] = {}
    if lookback_days is not None:
        overrides["lookback_days"] = lookback_days
    if max_repos is not None:
        overrides["max_repos"] = max_repos
    if output_path is not None:
        overrides["output_path"] = Path(output_path).expanduser()
    return replace(config, **overrides)


def _parse_repo_name_list(raw_value: str | None) -> tuple[str, ...]:
    if not raw_value:
        return ()

    names: list[str] = []
    seen: set[str] = set()
    for raw_name in raw_value.split(","):
        name = raw_name.strip()
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return tuple(names)
