from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from checks import find_suspicious_tracked_files, run_checks
from config import AppConfig
from repo_scanner import DiffSummary, RepoMetadata


class CheckTests(unittest.TestCase):
    def test_find_suspicious_tracked_files_ignores_examples_and_public_keys(self) -> None:
        suspicious = find_suspicious_tracked_files(
            [
                ".env.example",
                ".env.sample",
                ".env",
                "config/secrets.json",
                "keys/public.key",
                "keys/private.key",
            ]
        )

        self.assertEqual(
            suspicious,
            [
                ".env",
                "config/secrets.json",
                "keys/private.key",
            ],
        )

    def test_run_checks_flags_practical_hygiene_risks(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            metadata = RepoMetadata(
                name="demo-repo",
                path=repo_path,
                branch="main",
                recent_commits=["abc123 Ship a rough feature"],
                changed_files=[
                    "src/app.py",
                    "src/api.py",
                    "src/util.py",
                    "src/store.py",
                    "src/worker.py",
                ],
                diff_stat="Large diff",
                diff_summary=DiffSummary(files_changed=25, insertions=450, deletions=20),
                has_uncommitted_changes=True,
                dirty_files=["src/app.py"],
                tracked_files=[".env", "src/app.py"],
                last_changed_at=datetime.now(timezone.utc),
            )

            findings = run_checks(metadata, AppConfig(projects_root=repo_path))
            codes = {finding.code for finding in findings}

            self.assertIn("missing_readme", codes)
            self.assertIn("missing_gitignore", codes)
            self.assertIn("tracked_secret_like_file", codes)
            self.assertIn("large_diff", codes)
            self.assertIn("code_without_tests", codes)
            self.assertIn("uncommitted_changes", codes)

    def test_large_diff_alone_is_medium_severity(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_path = Path(tmpdir)
            readme_path = repo_path / "README.md"
            gitignore_path = repo_path / ".gitignore"
            readme_path.write_text("# Demo\n", encoding="utf-8")
            gitignore_path.write_text("__pycache__/\n", encoding="utf-8")

            metadata = RepoMetadata(
                name="demo-repo",
                path=repo_path,
                branch="main",
                recent_commits=["abc123 Big refactor"],
                changed_files=["src/app.py", "src/util.py"],
                diff_stat="Huge diff",
                diff_summary=DiffSummary(files_changed=45, insertions=900, deletions=100),
                has_uncommitted_changes=False,
                tracked_files=["src/app.py"],
            )

            findings = run_checks(metadata, AppConfig(projects_root=repo_path))
            large_diff = next(finding for finding in findings if finding.code == "large_diff")

            self.assertEqual(large_diff.severity, "medium")


if __name__ == "__main__":
    unittest.main()
