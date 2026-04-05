from __future__ import annotations

from datetime import datetime
from typing import Mapping, Sequence

from checks import CheckFinding
from config import AppConfig
from repo_scanner import RepoMetadata
from reviewer import RepoReview


def build_markdown_report(
    repos: Sequence[RepoMetadata],
    findings_by_repo: Mapping[str, list[CheckFinding]],
    reviews: Sequence[RepoReview],
    *,
    generated_at: datetime,
    config: AppConfig,
    review_mode: str,
    review_status: str,
) -> str:
    lines = [
        "# Repo Review Digest",
        f"Date: {generated_at.date().isoformat()}",
        f"Review mode: {_review_mode_label(review_mode)}",
        f"Review status: {review_status}",
        "",
        _repos_heading(config.lookback_days),
    ]
    repo_filters = _repo_filter_line(config)
    if repo_filters:
        lines.append(repo_filters)
    lines.append("")

    if not repos:
        no_repos_message = "No repos were touched in the configured lookback window."
        if repo_filters:
            no_repos_message = "No touched repos remained after applying repo filters."
        lines.extend(
            [
                no_repos_message,
                "",
                "## Top cleanup actions",
                "",
                "None.",
                "",
                "## Suggested Codex prompts",
                "",
                "None.",
                "",
                "## Ignore for now",
                "",
                "- Nothing active.",
            ]
        )
        return "\n".join(lines).strip() + "\n"

    for repo, review in zip(repos, reviews):
        lines.extend(_format_repo_block(repo, review, config))

    cleanup_actions = [
        f"{review.repo_name}: {review.top_cleanup_action}"
        for review in reviews
        if review.top_cleanup_action
    ]
    codex_prompts = [
        review.codex_prompt for review in reviews if review.codex_prompt
    ][: config.max_codex_prompts]
    ignore_for_now = _build_ignore_for_now(repos, reviews)

    lines.extend(
        [
            "## Top cleanup actions",
            "",
        ]
    )
    if cleanup_actions:
        for index, action in enumerate(cleanup_actions, start=1):
            lines.append(f"{index}. {action}")
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "## Suggested Codex prompts",
            "",
        ]
    )
    if codex_prompts:
        for prompt in codex_prompts:
            lines.append(f"- {prompt}")
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "## Ignore for now",
            "",
        ]
    )
    if ignore_for_now:
        for item in ignore_for_now:
            lines.append(f"- {item}")
    else:
        lines.append("- None.")

    return "\n".join(lines).strip() + "\n"


def _format_repo_block(
    repo: RepoMetadata,
    review: RepoReview,
    config: AppConfig,
) -> list[str]:
    lines = [
        f"### {repo.name}",
        f"Branch: `{repo.branch}`",
        f"Recent commits: {_format_recent_commits(repo.recent_commits)}",
        f"Changed files: {_format_changed_files(repo.changed_files, config.max_changed_files)}",
        f"Change summary: {repo.diff_summary.to_line()}",
        f"Risk: {review.risk_level.title()}",
        f"Assessment: {review.assessment}",
    ]
    if review.top_cleanup_action:
        lines.append(f"Top cleanup action: {review.top_cleanup_action}")
    if review.optional_improvement:
        lines.append(f"Optional improvement: {review.optional_improvement}")
    lines.append("")
    return lines


def _format_recent_commits(commits: list[str]) -> str:
    if not commits:
        return "No recent commits in window."
    visible = commits[:3]
    remainder = len(commits) - len(visible)
    text = "; ".join(visible)
    if remainder > 0:
        text += f"; +{remainder} more"
    return text


def _format_changed_files(paths: list[str], max_changed_files: int) -> str:
    if not paths:
        return "No file list captured."
    visible = paths[:max_changed_files]
    remainder = len(paths) - len(visible)
    text = ", ".join(visible)
    if remainder > 0:
        text += f", +{remainder} more"
    return text


def _build_ignore_for_now(
    repos: Sequence[RepoMetadata],
    reviews: Sequence[RepoReview],
) -> list[str]:
    items: list[str] = []
    for repo, review in zip(repos, reviews):
        if review.risk_level != "low":
            continue
        if review.top_cleanup_action:
            continue
        items.append(f"{repo.name}: low risk and no urgent cleanup stands out.")
    return items


def _review_mode_label(review_mode: str) -> str:
    labels = {
        "llm": "deterministic checks + LLM review",
        "fallback": "deterministic checks (LLM fallback)",
        "deterministic": "deterministic checks only",
    }
    return labels.get(review_mode, review_mode)


def _repos_heading(lookback_days: float) -> str:
    day_label = "day" if lookback_days == 1 else "days"
    return f"## Repos touched in the last {lookback_days:g} {day_label}"


def _repo_filter_line(config: AppConfig) -> str:
    parts: list[str] = []
    if config.exclude_repo_names:
        parts.append(
            "exclude " + ", ".join(f"`{name}`" for name in config.exclude_repo_names)
        )
    if config.include_repo_names:
        parts.append(
            "include only "
            + ", ".join(f"`{name}`" for name in config.include_repo_names)
        )
    if not parts:
        return ""
    return "Repo filters: " + "; ".join(parts) + "."
