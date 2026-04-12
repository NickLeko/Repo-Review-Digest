from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
from typing import Callable, Mapping, Sequence
import urllib.error
import urllib.request

from checks import CheckFinding
from config import AppConfig
from prompts import (
    build_codex_prompt,
    build_reviewer_system_prompt,
    build_reviewer_user_prompt,
)
from repo_scanner import RepoMetadata


ResponseRequestFn = Callable[[dict[str, object], str, AppConfig], dict[str, object]]

ACTION_PRIORITY = {
    "tracked_secret_like_file": 0,
    "uncommitted_changes": 1,
    "code_without_tests": 2,
    "large_diff": 3,
    "missing_gitignore": 4,
    "missing_readme": 5,
    "docs_drift": 6,
}


@dataclass(slots=True)
class RepoReview:
    repo_path: str
    repo_name: str
    risk_level: str
    assessment: str
    top_cleanup_action: str = ""
    optional_improvement: str = ""
    codex_prompt: str = ""
    source: str = "deterministic"


def review_repos(
    repos: Sequence[RepoMetadata],
    findings_by_repo: Mapping[str, list[CheckFinding]],
    config: AppConfig,
    *,
    api_key: str | None = None,
    request_fn: ResponseRequestFn | None = None,
    deterministic_only: bool = False,
) -> tuple[list[RepoReview], str, str]:
    fallback_reviews = [
        _fallback_review(repo, findings_by_repo.get(str(repo.path), [])) for repo in repos
    ]
    if not repos:
        return [], "deterministic", "deterministic only (no repos)"

    fallback_reviews = _attach_codex_prompts(fallback_reviews, findings_by_repo, config)

    if deterministic_only:
        return fallback_reviews, "deterministic", "deterministic only (flag)"

    resolved_api_key = api_key if api_key is not None else os.getenv("OPENAI_API_KEY")
    if not resolved_api_key:
        return fallback_reviews, "deterministic", "deterministic only (no API key)"

    packets = _build_repo_packets(repos, findings_by_repo, config)
    request_fn = request_fn or _responses_request

    try:
        payload = request_fn(
            _build_review_request_body(packets, config=config),
            resolved_api_key,
            config,
        )
    except Exception as error:
        return (
            fallback_reviews,
            "fallback",
            f"fallback to deterministic (LLM error: {_short_error_reason(error)})",
        )

    try:
        raw_reviews = _parse_review_payload(payload)
        merged_reviews = _merge_llm_reviews(
            repos,
            fallback_reviews,
            findings_by_repo,
            raw_reviews,
        )
    except Exception as error:
        return (
            fallback_reviews,
            "fallback",
            f"fallback to deterministic (LLM parse failure: {_short_error_reason(error)})",
        )

    return (
        _attach_codex_prompts(merged_reviews, findings_by_repo, config),
        "llm",
        "LLM review succeeded",
    )


def _build_repo_packets(
    repos: Sequence[RepoMetadata],
    findings_by_repo: Mapping[str, list[CheckFinding]],
    config: AppConfig,
) -> list[dict[str, object]]:
    packets: list[dict[str, object]] = []
    for repo in repos:
        findings = findings_by_repo.get(str(repo.path), [])
        tracked_files = set(repo.tracked_files)
        changed_files = repo.changed_files[: config.max_changed_files]
        packets.append(
            {
                "repo_name": repo.name,
                "repo_path": str(repo.path),
                "branch": repo.branch,
                "recent_commits": repo.recent_commits,
                "changed_files": changed_files,
                "changed_files_truncated": max(
                    0, len(repo.changed_files) - config.max_changed_files
                ),
                "currently_tracked_changed_files": [
                    path for path in changed_files if path in tracked_files
                ],
                "diff_summary": {
                    "files_changed": repo.diff_summary.files_changed,
                    "insertions": repo.diff_summary.insertions,
                    "deletions": repo.diff_summary.deletions,
                },
                "has_uncommitted_changes": repo.has_uncommitted_changes,
                "checks": [
                    {
                        "code": finding.code,
                        "severity": finding.severity,
                        "title": finding.title,
                        "detail": finding.detail,
                        "action_hint": finding.action_hint,
                    }
                    for finding in findings
                ],
            }
        )
    return packets


def _build_review_request_body(
    repo_packets: list[dict[str, object]],
    *,
    config: AppConfig,
) -> dict[str, object]:
    return {
        "model": config.openai_model,
        "input": [
            {
                "role": "developer",
                "content": [
                    {
                        "type": "input_text",
                        "text": build_reviewer_system_prompt(),
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": build_reviewer_user_prompt(repo_packets),
                    }
                ],
            },
        ],
    }


def _parse_review_payload(payload: dict[str, object]) -> list[dict[str, object]]:
    output_text = _extract_output_text(payload)
    response_data = json.loads(_extract_json_blob(output_text))
    repo_reviews = response_data.get("repo_reviews")
    if not isinstance(repo_reviews, list):
        raise ValueError("LLM response did not contain repo_reviews.")
    return repo_reviews


def _responses_request(
    request_body: dict[str, object],
    api_key: str,
    config: AppConfig,
) -> dict[str, object]:
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=config.openai_timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        message = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(message) from error
    except urllib.error.URLError as error:
        raise RuntimeError(str(error)) from error


def _extract_output_text(payload: dict[str, object]) -> str:
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text

    output_items = payload.get("output", [])
    if not isinstance(output_items, list):
        raise ValueError("No usable output found in OpenAI response.")

    chunks: list[str] = []
    for item in output_items:
        if not isinstance(item, dict):
            continue
        content_items = item.get("content", [])
        if not isinstance(content_items, list):
            continue
        for content in content_items:
            if not isinstance(content, dict):
                continue
            if content.get("type") == "output_text" and isinstance(content.get("text"), str):
                chunks.append(content["text"])

    if not chunks:
        raise ValueError("No text output found in OpenAI response.")
    return "\n".join(chunks)


def _extract_json_blob(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = [line for line in stripped.splitlines() if not line.startswith("```")]
        stripped = "\n".join(lines).strip()

    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("No JSON object found in LLM response.")
    return stripped[start : end + 1]


def _merge_llm_reviews(
    repos: Sequence[RepoMetadata],
    fallback_reviews: list[RepoReview],
    findings_by_repo: Mapping[str, list[CheckFinding]],
    raw_reviews: list[dict[str, object]],
) -> list[RepoReview]:
    merged_reviews = {review.repo_path: review for review in fallback_reviews}
    repos_by_path = {str(repo.path): repo for repo in repos}

    for raw_review in raw_reviews:
        if not isinstance(raw_review, dict):
            continue
        repo_path = _clean_text(raw_review.get("repo_path", ""))
        if repo_path not in merged_reviews:
            continue

        fallback = merged_reviews[repo_path]
        merged_review = RepoReview(
            repo_path=repo_path,
            repo_name=fallback.repo_name,
            risk_level=_normalize_risk(raw_review.get("risk_level")) or fallback.risk_level,
            assessment=_clean_text(raw_review.get("assessment")) or fallback.assessment,
            top_cleanup_action=_clean_text(raw_review.get("top_cleanup_action"))
            or fallback.top_cleanup_action,
            optional_improvement=_clean_text(raw_review.get("optional_improvement"))
            or fallback.optional_improvement,
            source="llm",
        )
        merged_review = _de_genericize_review(
            merged_review,
            fallback,
            findings_by_repo.get(repo_path, []),
        )
        repo = repos_by_path.get(repo_path)
        if repo:
            merged_review = _enforce_tracked_file_cleanup_guard(
                merged_review,
                fallback,
                repo,
            )
        merged_reviews[repo_path] = merged_review

    return [merged_reviews[str(repo.path)] for repo in repos]


def _fallback_review(repo: RepoMetadata, findings: list[CheckFinding]) -> RepoReview:
    risk_level = _determine_risk(findings)
    top_cleanup_action = _pick_top_cleanup_action(findings)
    optional_improvement = _pick_optional_improvement(findings, top_cleanup_action)
    assessment = _build_fallback_assessment(repo, findings, risk_level)
    return RepoReview(
        repo_path=str(repo.path),
        repo_name=repo.name,
        risk_level=risk_level,
        assessment=assessment,
        top_cleanup_action=top_cleanup_action,
        optional_improvement=optional_improvement,
        source="deterministic",
    )


def _determine_risk(findings: list[CheckFinding]) -> str:
    severities = {finding.severity for finding in findings}
    if "high" in severities:
        return "high"
    if "medium" in severities or len(findings) >= 4:
        return "medium"
    return "low"


def _pick_top_cleanup_action(findings: list[CheckFinding]) -> str:
    ordered = sorted(
        findings,
        key=lambda finding: (
            _severity_rank(finding.severity),
            ACTION_PRIORITY.get(finding.code, 99),
        ),
    )
    for finding in ordered:
        if finding.action_hint:
            return finding.action_hint
    return ""


def _pick_optional_improvement(
    findings: list[CheckFinding],
    top_cleanup_action: str,
) -> str:
    for finding in findings:
        if finding.action_hint == top_cleanup_action:
            continue
        if finding.code in {"missing_readme", "docs_drift"}:
            return finding.action_hint
    return ""


def _build_fallback_assessment(
    repo: RepoMetadata,
    findings: list[CheckFinding],
    risk_level: str,
) -> str:
    if not findings:
        return (
            f"Recent activity looks contained across {len(repo.changed_files)} touched files with "
            "no obvious hygiene flags."
        )

    signals: list[str] = []
    if any(finding.code == "tracked_secret_like_file" for finding in findings):
        signals.append("tracked secret-like files")
    if any(finding.code == "large_diff" for finding in findings):
        signals.append("a large recent change set")
    if any(finding.code == "code_without_tests" for finding in findings):
        signals.append("code changes without tests")
    if repo.has_uncommitted_changes:
        signals.append("uncommitted work")

    if not signals:
        signals.append("a few lightweight hygiene gaps")

    signal_text = ", ".join(signals[:2])
    if risk_level == "high":
        return f"Recent activity is high risk because it includes {signal_text}."
    if risk_level == "medium":
        return f"Recent activity is manageable but there are practical follow-ups around {signal_text}."
    return f"Recent activity looks low risk with only minor follow-up around {signal_text}."


def _attach_codex_prompts(
    reviews: list[RepoReview],
    findings_by_repo: Mapping[str, list[CheckFinding]],
    config: AppConfig,
) -> list[RepoReview]:
    for review in reviews:
        review.codex_prompt = ""

    ranked_reviews = sorted(reviews, key=lambda review: _risk_rank(review.risk_level), reverse=True)
    prompts_added = 0
    for review in ranked_reviews:
        if prompts_added >= config.max_codex_prompts or not review.top_cleanup_action:
            continue
        findings = findings_by_repo.get(review.repo_path, [])
        if review.risk_level == "low" and not any(
            finding.severity in {"medium", "high"} for finding in findings
        ):
            continue
        review.codex_prompt = build_codex_prompt(
            repo_name=review.repo_name,
            repo_path=review.repo_path,
            cleanup_action=review.top_cleanup_action,
            findings=findings,
        )
        prompts_added += 1

    return reviews


def _de_genericize_review(
    review: RepoReview,
    fallback: RepoReview,
    findings: list[CheckFinding],
) -> RepoReview:
    if _has_finding(findings, "tracked_secret_like_file"):
        return review

    reset_risk = False
    if _looks_like_generic_security_warning(review.assessment):
        review.assessment = fallback.assessment
        reset_risk = True
    if _looks_like_generic_security_warning(review.top_cleanup_action):
        review.top_cleanup_action = fallback.top_cleanup_action
        reset_risk = True
    if _looks_like_generic_security_warning(review.optional_improvement):
        review.optional_improvement = fallback.optional_improvement
    if reset_risk:
        review.risk_level = fallback.risk_level
    return review


def _enforce_tracked_file_cleanup_guard(
    review: RepoReview,
    fallback: RepoReview,
    repo: RepoMetadata,
) -> RepoReview:
    if not _looks_like_stop_tracking_cleanup(review.top_cleanup_action):
        return review
    if _stop_tracking_cleanup_names_tracked_file(review.top_cleanup_action, repo):
        return review

    review.top_cleanup_action = fallback.top_cleanup_action
    review.risk_level = fallback.risk_level
    if _looks_like_stop_tracking_cleanup(review.optional_improvement):
        review.optional_improvement = fallback.optional_improvement
    return review


def _looks_like_stop_tracking_cleanup(text: str) -> bool:
    lowered = text.lower()
    patterns = (
        r"\bstop\s+tracking\b",
        r"\bun-?track(?:\s|$)",
        r"\bgit\s+rm\s+--cached\b",
        r"\bremove(?:\s+\S+){0,12}\s+from\s+git\b",
        r"\bremove(?:\s+\S+){0,12}\s+from\s+version\s+control\b",
        r"\bremove(?:\s+\S+){0,12}\s+from\s+the\s+repo(?:sitory)?\b",
    )
    return any(re.search(pattern, lowered) for pattern in patterns)


def _stop_tracking_cleanup_names_tracked_file(
    cleanup_action: str,
    repo: RepoMetadata,
) -> bool:
    lowered = cleanup_action.lower()
    for tracked_file in repo.tracked_files:
        normalized = tracked_file.strip()
        if not normalized:
            continue
        if normalized.lower() in lowered:
            return True
        file_name = os.path.basename(normalized).lower()
        if file_name and file_name in lowered:
            return True
    return False


def _has_finding(findings: list[CheckFinding], code: str) -> bool:
    return any(finding.code == code for finding in findings)


def _looks_like_generic_security_warning(text: str) -> bool:
    lowered = text.lower()
    patterns = (
        "scan for secrets",
        "secret scan",
        "scan the repo for secrets",
        "hardcoded endpoint",
        "hard-coded endpoint",
        "hardcoded credentials",
        "hard-coded credentials",
        "check for leaked secrets",
        "check for secrets",
        "rotate credentials",
        "rotate keys",
    )
    return any(pattern in lowered for pattern in patterns)


def _clean_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip()


def _normalize_risk(value: object) -> str:
    cleaned = _clean_text(value).lower()
    return cleaned if cleaned in {"low", "medium", "high"} else ""


def _short_error_reason(error: Exception) -> str:
    for line in str(error).splitlines():
        cleaned = " ".join(line.split()).strip()
        if cleaned:
            return _truncate(cleaned, 100)
    return error.__class__.__name__


def _truncate(text: str, max_length: int) -> str:
    if len(text) <= max_length:
        return text
    return text[: max_length - 3].rstrip() + "..."


def _severity_rank(severity: str) -> int:
    ranks = {"high": 0, "medium": 1, "low": 2}
    return ranks.get(severity, 3)


def _risk_rank(risk_level: str) -> int:
    ranks = {"high": 2, "medium": 1, "low": 0}
    return ranks.get(risk_level, 0)
