from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from config import default_config, load_dotenv


class ConfigTests(unittest.TestCase):
    def test_default_config_parses_repo_filters_from_env(self) -> None:
        original = {key: os.environ.get(key) for key in config_keys()}
        try:
            os.environ["REPO_REVIEW_INCLUDE_REPOS"] = "api, web , api"
            os.environ["REPO_REVIEW_EXCLUDE_REPOS"] = "sandbox,,scratch"

            config = default_config()

            self.assertEqual(config.include_repo_names, ("api", "web"))
            self.assertEqual(config.exclude_repo_names, ("sandbox", "scratch"))
        finally:
            restore_env(original)

    def test_load_dotenv_sets_missing_values_without_overriding_existing_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            dotenv_path = Path(tmpdir) / ".env"
            dotenv_path.write_text(
                "OPENAI_API_KEY=from-dotenv\n"
                "export OPENAI_MODEL='gpt-5-mini'\n"
                "OPENAI_TIMEOUT_SECONDS=30\n",
                encoding="utf-8",
            )

            original = {key: os.environ.get(key) for key in dotenv_keys()}
            try:
                os.environ.pop("OPENAI_API_KEY", None)
                os.environ["OPENAI_MODEL"] = "from-shell"

                load_dotenv(dotenv_path)

                self.assertEqual(os.environ["OPENAI_API_KEY"], "from-dotenv")
                self.assertEqual(os.environ["OPENAI_MODEL"], "from-shell")
                self.assertEqual(os.environ["OPENAI_TIMEOUT_SECONDS"], "30")
            finally:
                restore_env(original)


def dotenv_keys() -> tuple[str, ...]:
    return ("OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_TIMEOUT_SECONDS")


def config_keys() -> tuple[str, ...]:
    return (
        "REPO_REVIEW_INCLUDE_REPOS",
        "REPO_REVIEW_EXCLUDE_REPOS",
    )


def restore_env(original: dict[str, str | None]) -> None:
    for key, value in original.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
