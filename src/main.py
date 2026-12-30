"""Main CLI entrypoint for Daily News Briefing."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from .fetcher import fetch_all_news, load_feeds_config
from .notifier import send_bark_notification
from .renderer import render_site
from .summarizer import summarize_news

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT_DIR / "config" / "feeds.json"
DEFAULT_DOCS = ROOT_DIR / "docs"


def _load_dotenv(env_path: Path) -> None:
    """Minimal stdlib .env loader for local testing (never overrides existing env vars)."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("main")

    _load_dotenv(ROOT_DIR / ".env")

    parser = argparse.ArgumentParser(description="Daily News Briefing Generator & iPhone Bark Pusher")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to feeds.json")
    parser.add_argument("--docs-dir", type=Path, default=DEFAULT_DOCS, help="Output directory for GitHub Pages")
    parser.add_argument("--hours", type=int, default=28, help="Lookback window in hours (default: 28)")
    parser.add_argument("--skip-push", action="store_true", help="Generate website without sending Bark push")
    parser.add_argument("--notify-only", action="store_true", help="Only send Bark push using existing docs/briefing.json")
    parser.add_argument("--no-ai", action="store_true", help="Force fallback preview without calling Gemini API")
    args = parser.parse_args(argv)

    if args.notify_only:
        briefing_path = args.docs_dir / "briefing.json"
        if not briefing_path.exists():
            logger.error("Cannot run --notify-only: %s not found.", briefing_path)
            return 1
        briefing = json.loads(briefing_path.read_text(encoding="utf-8"))
        sent = send_bark_notification(briefing)
        if not sent:
            logger.warning("Push skipped (BARK_URL not set).")
        return 0

    config = load_feeds_config(args.config)
    raw_by_cat = fetch_all_news(config, hours=args.hours)
    total_fetched = sum(len(v) for v in raw_by_cat.values())
    if total_fetched == 0:
        logger.error("Zero articles fetched from all feeds! Aborting to avoid overwriting good page.")
        return 1

    api_key = None if args.no_ai else (os.environ.get("GEMINI_API_KEY") or "").strip() or None
    preferred_model = (os.environ.get("GEMINI_MODEL") or "").strip() or None

    briefing = summarize_news(
        config=config,
        raw_by_cat=raw_by_cat,
        api_key=api_key,
        preferred_model=preferred_model,
    )

    index_path = render_site(briefing, docs_dir=args.docs_dir)
    logger.info("Done! Generated briefing page: %s", index_path)

    if not args.skip_push:
        send_bark_notification(briefing)

    return 0


if __name__ == "__main__":
    sys.exit(main())
