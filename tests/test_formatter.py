from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import unittest

from checks import CheckFinding
from config import AppConfig
from formatter import build_markdown_report
from repo_scanner import DiffSummary, RepoMetadata
from reviewer import RepoReview


class FormatterTests(unittest.TestCase):
    def test_markdown_report_contains_expected_sections(self) -> None:
        repo = RepoMetadata(
            name="demo-repo",
            path=Path("/tmp/demo-repo"),
            branch="main",
            recent_commits=["abc123 Add scanner"],
            changed_files=["run_repo_review.py", "repo_scanner.py"],
            diff_stat="2 files changed",
            diff_summary=DiffSummary(files_changed=2, insertions=40, deletions=5),
            has_uncommitted_changes=False,
        )
        findings = [
            CheckFinding(
                code="code_without_tests",
                severity="medium",
                title="Code changes without tests",
                detail="2 code files changed with no tests touched.",
                action_hint="Add one regression test.",
            )
        ]
        review = RepoReview(
            repo_path=str(repo.path),
            repo_name=repo.name,
            risk_level="medium",
            assessment="Recent activity is manageable but needs one focused follow-up.",
            top_cleanup_action="Add one regression test.",
            optional_improvement="Document the main run command in the README.",
            codex_prompt="Add a focused regression test for the changed path.",
            source="deterministic",
        )

        report = build_markdown_report(
            [repo],
            {str(repo.path): findings},
            [review],
            generated_at=datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc),
            config=AppConfig(projects_root=Path("/tmp/projects")),
            review_mode="llm",
            review_status="LLM review succeeded",
        )

        self.assertIn("# Repo Review Digest", report)
        self.assertIn("Review status: LLM review succeeded", report)
        self.assertIn("## Repos touched in the last 1 day", report)
        self.assertIn("### demo-repo", report)
        self.assertIn("## Top cleanup actions", report)
        self.assertIn("## Suggested Codex prompts", report)
        self.assertIn("## Ignore for now", report)

    def test_markdown_report_handles_no_recent_repos(self) -> None:
        report = build_markdown_report(
            [],
            {},
            [],
            generated_at=datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc),
            config=AppConfig(projects_root=Path("/tmp/projects"), lookback_days=30),
            review_mode="deterministic",
            review_status="deterministic only (no repos)",
        )

        self.assertIn("No repos were touched in the configured lookback window.", report)
        self.assertIn("Review status: deterministic only (no repos)", report)
        self.assertIn("## Repos touched in the last 30 days", report)
        self.assertIn("## Top cleanup actions", report)
        self.assertIn("## Suggested Codex prompts", report)

    def test_markdown_report_handles_no_recent_repos_after_filters(self) -> None:
        report = build_markdown_report(
            [],
            {},
            [],
            generated_at=datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc),
            config=AppConfig(
                projects_root=Path("/tmp/projects"),
                exclude_repo_names=("noisy-sandbox",),
            ),
            review_mode="deterministic",
            review_status="deterministic only (no repos)",
        )

        self.assertIn("Repo filters: exclude `noisy-sandbox`.", report)
        self.assertIn("No touched repos remained after applying repo filters.", report)

    def test_markdown_report_keeps_touched_heading_and_readable_filter_summary(self) -> None:
        repo = RepoMetadata(
            name="demo-repo",
            path=Path("/tmp/demo-repo"),
            branch="main",
            recent_commits=["abc123 Add scanner"],
            changed_files=["repo_scanner.py"],
            diff_stat="1 file changed",
            diff_summary=DiffSummary(files_changed=1, insertions=10, deletions=2),
            has_uncommitted_changes=False,
        )
        review = RepoReview(
            repo_path=str(repo.path),
            repo_name=repo.name,
            risk_level="low",
            assessment="Low-risk touch with no urgent follow-up needed.",
            top_cleanup_action="",
            optional_improvement="",
            codex_prompt="",
            source="deterministic",
        )

        report = build_markdown_report(
            [repo],
            {str(repo.path): []},
            [review],
            generated_at=datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc),
            config=AppConfig(
                projects_root=Path("/tmp/projects"),
                include_repo_names=("demo-repo",),
                exclude_repo_names=("noisy-sandbox",),
            ),
            review_mode="deterministic",
            review_status="deterministic only",
        )

        self.assertIn("## Repos touched in the last 1 day", report)
        self.assertIn(
            "Repo filters: exclude `noisy-sandbox`; include only `demo-repo`.",
            report,
        )
        self.assertIn("### demo-repo", report)


if __name__ == "__main__":
    unittest.main()
