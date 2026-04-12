from __future__ import annotations

from pathlib import Path
import unittest

from checks import CheckFinding
from config import AppConfig
from repo_scanner import DiffSummary, RepoMetadata
from reviewer import review_repos


class ReviewerTests(unittest.TestCase):
    def test_reviewer_accepts_fenced_json_response(self) -> None:
        repo = RepoMetadata(
            name="demo-repo",
            path=Path("/tmp/demo-repo"),
            branch="main",
            recent_commits=["abc123 Add tests"],
            changed_files=["tests/test_demo.py"],
            diff_stat="1 file changed",
            diff_summary=DiffSummary(files_changed=1, insertions=12, deletions=0),
            has_uncommitted_changes=False,
        )
        findings = {str(repo.path): []}

        def request_with_fenced_json(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            return {
                "output_text": (
                    "```json\n"
                    '{"repo_reviews":[{"repo_path":"/tmp/demo-repo","risk_level":"low",'
                    '"assessment":"Recent changes are small and contained.",'
                    '"top_cleanup_action":"",'
                    '"optional_improvement":"Keep the test fixture focused."}]}\n'
                    "```"
                )
            }

        reviews, review_mode, review_status = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=request_with_fenced_json,
        )

        self.assertEqual(review_mode, "llm")
        self.assertEqual(review_status, "LLM review succeeded")
        self.assertEqual(reviews[0].source, "llm")
        self.assertEqual(reviews[0].risk_level, "low")
        self.assertEqual(reviews[0].assessment, "Recent changes are small and contained.")
        self.assertEqual(reviews[0].optional_improvement, "Keep the test fixture focused.")

    def test_deterministic_only_skips_llm_even_with_api_key(self) -> None:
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

        def should_not_run(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            raise AssertionError("LLM request should not run in deterministic-only mode")

        reviews, review_mode, review_status = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=should_not_run,
            deterministic_only=True,
        )

        self.assertEqual(review_mode, "deterministic")
        self.assertEqual(review_status, "deterministic only (flag)")
        self.assertEqual(reviews[0].source, "deterministic")
        self.assertEqual(reviews[0].risk_level, "medium")
        self.assertTrue(reviews[0].assessment)

    def test_reviewer_fallback_preserves_short_parse_failure_reason(self) -> None:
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

        def invalid_json_response(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            return {"output_text": "not valid json\nsecond line that should be ignored"}

        reviews, review_mode, review_status = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=invalid_json_response,
        )

        self.assertEqual(review_mode, "fallback")
        self.assertTrue(
            review_status.startswith("fallback to deterministic (LLM parse failure: ")
        )
        self.assertIn("No JSON object found in LLM response.", review_status)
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

        reviews, review_mode, review_status = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=request_with_generic_security_advice,
        )

        self.assertEqual(review_mode, "llm")
        self.assertEqual(review_status, "LLM review succeeded")
        self.assertEqual(reviews[0].source, "llm")
        self.assertEqual(reviews[0].risk_level, "low")
        self.assertEqual(
            reviews[0].assessment,
            "Recent activity looks contained across 1 touched files with no obvious hygiene flags.",
        )
        self.assertEqual(reviews[0].top_cleanup_action, "")
        self.assertEqual(reviews[0].optional_improvement, "")

    def test_reviewer_drops_stop_tracking_cleanup_for_untracked_file(self) -> None:
        repo = RepoMetadata(
            name="knowledge-vault",
            path=Path("/tmp/knowledge-vault"),
            branch="main",
            recent_commits=["abc123 Ignore Obsidian graph state"],
            changed_files=[".obsidian/graph.json"],
            diff_stat="1 file changed",
            diff_summary=DiffSummary(files_changed=1, insertions=1, deletions=1),
            has_uncommitted_changes=False,
            tracked_files=["README.md"],
        )
        findings = {str(repo.path): []}

        def request_with_untracked_cleanup(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            repos = request_body["input"][1]["content"][0]["text"]
            self.assertIn("currently_tracked_changed_files", repos)
            return {
                "output_text": (
                    '{"repo_reviews":[{"repo_path":"/tmp/knowledge-vault",'
                    '"risk_level":"medium",'
                    '"assessment":"The Obsidian graph file should not be tracked.",'
                    '"top_cleanup_action":"Stop tracking .obsidian/graph.json.",'
                    '"optional_improvement":""}]}'
                )
            }

        reviews, review_mode, review_status = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=request_with_untracked_cleanup,
        )

        self.assertEqual(review_mode, "llm")
        self.assertEqual(review_status, "LLM review succeeded")
        self.assertEqual(reviews[0].risk_level, "low")
        self.assertEqual(reviews[0].top_cleanup_action, "")

    def test_reviewer_keeps_stop_tracking_cleanup_for_tracked_file(self) -> None:
        repo = RepoMetadata(
            name="knowledge-vault",
            path=Path("/tmp/knowledge-vault"),
            branch="main",
            recent_commits=["abc123 Track Obsidian graph state"],
            changed_files=[".obsidian/graph.json"],
            diff_stat="1 file changed",
            diff_summary=DiffSummary(files_changed=1, insertions=1, deletions=1),
            has_uncommitted_changes=False,
            tracked_files=[".obsidian/graph.json", "README.md"],
        )
        findings = {str(repo.path): []}

        def request_with_tracked_cleanup(
            request_body: dict[str, object],
            api_key: str,
            config: AppConfig,
        ) -> dict[str, object]:
            return {
                "output_text": (
                    '{"repo_reviews":[{"repo_path":"/tmp/knowledge-vault",'
                    '"risk_level":"medium",'
                    '"assessment":"The Obsidian graph file is tracked.",'
                    '"top_cleanup_action":"Stop tracking .obsidian/graph.json.",'
                    '"optional_improvement":""}]}'
                )
            }

        reviews, review_mode, review_status = review_repos(
            [repo],
            findings,
            AppConfig(projects_root=Path("/tmp/projects")),
            api_key="test-key",
            request_fn=request_with_tracked_cleanup,
        )

        self.assertEqual(review_mode, "llm")
        self.assertEqual(review_status, "LLM review succeeded")
        self.assertEqual(reviews[0].risk_level, "medium")
        self.assertEqual(
            reviews[0].top_cleanup_action,
            "Stop tracking .obsidian/graph.json.",
        )


if __name__ == "__main__":
    unittest.main()
