from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from config import AppConfig
from repo_scanner import discover_recent_repos


class RepoScannerTests(unittest.TestCase):
    def test_discover_recent_repos_default_behavior_is_unchanged_without_filters(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)

            self._init_repo(root / "alpha-repo", now - timedelta(hours=5), "alpha change")
            self._init_repo(root / "beta-repo", now - timedelta(hours=2), "beta change")
            self._init_repo(root / "gamma-repo", now - timedelta(hours=1), "gamma change")

            config = AppConfig(projects_root=root, lookback_days=1, max_repos=2)
            repos = discover_recent_repos(config, now=now)

            self.assertEqual([repo.name for repo in repos], ["gamma-repo", "beta-repo"])

    def test_discover_recent_repos_filters_by_lookback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)

            recent_repo = root / "recent-repo"
            old_repo = root / "old-repo"
            self._init_repo(recent_repo, now - timedelta(hours=4), "recent change")
            self._init_repo(old_repo, now - timedelta(days=3), "older change")

            config = AppConfig(projects_root=root, lookback_days=1, max_repos=3)
            repos = discover_recent_repos(config, now=now)

            self.assertEqual([repo.name for repo in repos], ["recent-repo"])
            self.assertIn("recent change", repos[0].recent_commits[0])

    def test_uncommitted_recent_changes_are_included(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)
            repo_path = root / "dirty-repo"
            self._init_repo(repo_path, now - timedelta(days=3), "base commit")

            changed_file = repo_path / "app.py"
            changed_file.write_text("print('hello')\n", encoding="utf-8")
            os.utime(changed_file, (now.timestamp(), now.timestamp()))

            config = AppConfig(projects_root=root, lookback_days=1, max_repos=3)
            repos = discover_recent_repos(config, now=now)

            self.assertEqual([repo.name for repo in repos], ["dirty-repo"])
            self.assertTrue(repos[0].has_uncommitted_changes)
            self.assertIn("app.py", repos[0].changed_files)

    def test_initial_commit_in_window_captures_changed_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)
            repo_path = root / "new-repo"
            self._init_repo(repo_path, now - timedelta(hours=2), "initial commit")

            config = AppConfig(projects_root=root, lookback_days=1, max_repos=3)
            repos = discover_recent_repos(config, now=now)

            self.assertEqual([repo.name for repo in repos], ["new-repo"])
            self.assertIn("README.md", repos[0].changed_files)
            self.assertGreater(repos[0].diff_summary.files_changed, 0)

    def test_scanning_relative_dot_path_uses_non_blank_repo_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)
            repo_path = root / "relative-repo"
            self._init_repo(repo_path, now - timedelta(hours=2), "initial commit")

            original_cwd = Path.cwd()
            try:
                os.chdir(repo_path)
                config = AppConfig(projects_root=Path("."), lookback_days=1, max_repos=3)
                repos = discover_recent_repos(config, now=now)
            finally:
                os.chdir(original_cwd)

            self.assertEqual([repo.name for repo in repos], ["relative-repo"])
            self.assertTrue(repos[0].path.is_absolute())

    def test_exclude_filter_is_applied_after_touched_repos_are_identified(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)

            self._init_repo(root / "alpha-repo", now - timedelta(hours=1), "alpha change")
            self._init_repo(root / "beta-repo", now - timedelta(hours=2), "beta change")
            self._init_repo(root / "gamma-repo", now - timedelta(hours=3), "gamma change")

            config = AppConfig(
                projects_root=root,
                lookback_days=1,
                max_repos=2,
                exclude_repo_names=("alpha-repo",),
            )
            repos = discover_recent_repos(config, now=now)

            self.assertEqual([repo.name for repo in repos], ["beta-repo", "gamma-repo"])

    def test_include_filter_keeps_only_touched_repos_in_include_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            now = datetime(2026, 4, 3, 20, 0, tzinfo=timezone.utc)

            self._init_repo(root / "alpha-repo", now - timedelta(hours=1), "alpha change")
            self._init_repo(root / "beta-repo", now - timedelta(hours=2), "beta change")
            self._init_repo(root / "old-repo", now - timedelta(days=3), "old change")

            config = AppConfig(
                projects_root=root,
                lookback_days=1,
                max_repos=3,
                include_repo_names=("beta-repo", "old-repo"),
            )
            repos = discover_recent_repos(config, now=now)

            self.assertEqual([repo.name for repo in repos], ["beta-repo"])

    def _init_repo(self, path: Path, commit_time: datetime, message: str) -> None:
        path.mkdir(parents=True, exist_ok=True)
        self._run(["git", "init"], cwd=path)
        self._run(["git", "config", "user.email", "repo-review@test.local"], cwd=path)
        self._run(["git", "config", "user.name", "Repo Review"], cwd=path)

        readme_path = path / "README.md"
        readme_path.write_text(f"# {path.name}\n", encoding="utf-8")
        self._run(["git", "add", "README.md"], cwd=path)

        env = os.environ.copy()
        commit_stamp = commit_time.isoformat()
        env["GIT_AUTHOR_DATE"] = commit_stamp
        env["GIT_COMMITTER_DATE"] = commit_stamp
        self._run(["git", "commit", "-m", message], cwd=path, env=env)

    def _run(
        self,
        command: list[str],
        *,
        cwd: Path,
        env: dict[str, str] | None = None,
    ) -> None:
        subprocess.run(
            command,
            cwd=cwd,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )


if __name__ == "__main__":
    unittest.main()
