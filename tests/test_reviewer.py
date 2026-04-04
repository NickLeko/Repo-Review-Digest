from __future__ import annotations

from pathlib import Path
import unittest

from checks import CheckFinding
from config import AppConfig
from repo_scanner import DiffSummary, RepoMetadata
from reviewer import review_repos


class ReviewerTests(unittest.TestCase):
    def test_reviewer_falls_back_when_llm_call_fails(self) -> None:
        repo = RepoMetadata(
            name="demo-repo",
            path=Path("/tmp/demo-repo"),
            branch="main",
            recent_commits=["abc123 Tidy scripts"],
            changed_files=["src/app.py", "src/util.py"],
            diff_stat="2 files changed",
            diff_summary=DiffSummary(files_changed=2, insertions=20, deletions=5),
            has_uncommitted_changes=True,
        )
        findings = {
            str(repo.path): [
                CheckFinding(
                    code="uncommitted_changes",
                    severity="medium",
                    title="Uncommitted changes",
                    detail="The working tree still has uncommitted changes.",
                    action_hint="Commit, stash, or discard the current working tree changes.",
                )
            ]
        }

        def failing_request(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            raise RuntimeError("API unavailable")

        reviews, review_mode = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=failing_request,
        )

        self.assertEqual(review_mode, "fallback")
        self.assertEqual(reviews[0].source, "deterministic")
        self.assertEqual(reviews[0].risk_level, "medium")
        self.assertTrue(reviews[0].assessment)

    def test_reviewer_deprioritizes_generic_secret_warnings_without_signal(self) -> None:
        repo = RepoMetadata(
            name="demo-repo",
            path=Path("/tmp/demo-repo"),
            branch="main",
            recent_commits=["abc123 Update docs"],
            changed_files=["README.md"],
            diff_stat="1 file changed",
            diff_summary=DiffSummary(files_changed=1, insertions=5, deletions=1),
            has_uncommitted_changes=False,
        )
        findings = {str(repo.path): []}

        def request_with_generic_security_advice(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            return {
                "output_text": (
                    '{"repo_reviews":[{"repo_path":"/tmp/demo-repo","risk_level":"medium",'
                    '"assessment":"Check for leaked secrets and hardcoded endpoints.",'
                    '"top_cleanup_action":"Scan for secrets and rotate keys.",'
                    '"optional_improvement":"Add a hardcoded endpoint review."}]}'
                )
            }

        reviews, review_mode = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=request_with_generic_security_advice,
        )

        self.assertEqual(review_mode, "llm")
        self.assertEqual(reviews[0].source, "llm")
        self.assertEqual(reviews[0].risk_level, "low")
        self.assertEqual(
            reviews[0].assessment,
            "Recent activity looks contained across 1 touched files with no obvious hygiene flags.",
        )
        self.assertEqual(reviews[0].top_cleanup_action, "")
        self.assertEqual(reviews[0].optional_improvement, "")


if __name__ == "__main__":
    unittest.main()
