from __future__ import annotations

import argparse
from datetime import datetime

from checks import run_checks
from config import default_config, load_dotenv, with_overrides
from formatter import build_markdown_report
from repo_scanner import discover_recent_repos
from reviewer import review_repos


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate a concise repo review digest.")
    parser.add_argument(
        "--days",
        type=float,
        help="Look back this many days. Defaults to the value in config.py.",
    )
    parser.add_argument(
        "--max-repos",
        type=int,
        help="Maximum number of repos to review. Defaults to the value in config.py.",
    )
    parser.add_argument(
        "--output",
        type=str,
        help="Markdown output path. Defaults to the value in config.py.",
    )
    parser.add_argument(
        "--deterministic-only",
        action="store_true",
        help="Skip LLM review and use deterministic checks only.",
    )
    return parser.parse_args()


def main() -> int:
    load_dotenv()
    args = parse_args()
    config = with_overrides(
        default_config(),
        lookback_days=args.days,
        max_repos=args.max_repos,
        output_path=args.output,
    )

    repos = discover_recent_repos(config)
    findings_by_repo = {
        str(repo.path): run_checks(repo, config)
        for repo in repos
    }
    reviews, review_mode, review_status = review_repos(
        repos,
        findings_by_repo,
        config,
        deterministic_only=args.deterministic_only,
    )

    report = build_markdown_report(
        repos,
        findings_by_repo,
        reviews,
        generated_at=datetime.now().astimezone(),
        config=config,
        review_mode=review_mode,
        review_status=review_status,
    )

    config.output_path.parent.mkdir(parents=True, exist_ok=True)
    config.output_path.write_text(report, encoding="utf-8")

    print(report)
    print(f"Report written to {config.output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
