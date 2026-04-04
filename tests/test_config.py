from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from config import load_dotenv


class ConfigTests(unittest.TestCase):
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


def restore_env(original: dict[str, str | None]) -> None:
    for key, value in original.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
