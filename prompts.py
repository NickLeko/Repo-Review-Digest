from __future__ import annotations

import json

from checks import CheckFinding


def build_reviewer_system_prompt() -> str:
    return (
        "You are a practical senior maintainer reviewing recently changed repositories for a concise daily digest. "
        "Focus on likely maintenance issues and real repo hygiene, not style nitpicks or generic security theater. "
        "Prefer the most specific, highest-ROI next action over the broadest possible warning. "
        "Only raise secrets, credentials, or hardcoded-endpoint concerns when the repo packet contains concrete evidence or an explicit deterministic check signal. "
        "Large diff size alone does not make a repo high risk. "
        "If nothing serious stands out, say so plainly and use a light cleanup action or `none required right now`. "
        "Prioritize maintainability, docs drift, test gaps, config sprawl, dependency/version sanity, prompt/output quality, public repo hygiene, and architectural creep when supported by the packet. "
        "Keep tone calm, specific, non-repetitive, and decision-oriented. "
        "Return valid JSON only with a top-level object shaped like "
        '{"repo_reviews":[{"repo_path":"","risk_level":"low|medium|high",'
        '"assessment":"","top_cleanup_action":"","optional_improvement":""}]}. '
        "Keep assessment to one short sentence. "
        "Use empty strings when a cleanup action or improvement is not justified. "
        "Provide at most one cleanup action per repo."
    )


def build_reviewer_user_prompt(
    repo_packets: list[dict[str, object]],
) -> str:
    packet_blob = json.dumps({"repos": repo_packets}, indent=2)
    return (
        "Review these compact repo packets for a daily markdown digest.\n"
        "Constraints:\n"
        "- Keep the output high signal and short.\n"
        "- Assign risk_level as low, medium, or high.\n"
        "- Use high risk only when there is a concrete, repo-specific reason.\n"
        "- Suggest one cleanup action per repo at most.\n"
        "- Prefer repo-specific maintainer advice over generic security boilerplate.\n"
        "- Do not recommend secret scanning or hardcoded-endpoint checks without concrete evidence in the packet.\n"
        "- Only recommend stopping tracking or removing a file from git when that file is listed "
        "in currently_tracked_changed_files or a deterministic check explicitly says it is tracked.\n"
        "- If the repo looks healthy, say so and a top_cleanup_action may be `none required right now`.\n"
        "- Suggest an optional improvement only if the ROI is clearly worthwhile.\n"
        "- Avoid style-only feedback.\n\n"
        f"Repo packets:\n{packet_blob}"
    )


def build_codex_prompt(
    *,
    repo_name: str,
    repo_path: str,
    cleanup_action: str,
    findings: list[CheckFinding],
) -> str:
    cleanup_action = cleanup_action.rstrip(".")
    finding_context = "; ".join(
        f"{finding.title}: {finding.detail.rstrip('.')}" for finding in findings[:2]
    )
    context_clause = f" Context: {finding_context}." if finding_context else ""
    return (
        f"In `{repo_path}`, address this repo cleanup task for `{repo_name}`: {cleanup_action}."
        f"{context_clause} Keep the change set minimal, preserve current behavior unless the "
        "risk requires a fix, add focused tests only if they directly reduce the risk, and "
        "summarize what changed plus any remaining risk."
    )
