"""Bark iOS push notification client."""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


def resolve_site_url(explicit_url: str | None = None, date_str: str = "") -> str:
    """Resolve the live GitHub Pages URL from env or GITHUB_REPOSITORY."""
    base = (explicit_url or os.environ.get("BRIEFING_BASE_URL") or "").strip().rstrip("/")
    if not base:
        repo = (os.environ.get("GITHUB_REPOSITORY") or "").strip()
        if "/" in repo:
            owner, name = repo.split("/", 1)
            if name.lower() == f"{owner.lower()}.github.io":
                base = f"https://{owner}.github.io"
            else:
                base = f"https://{owner}.github.io/{name}"
    if not base:
        return ""
    if date_str:
        return f"{base}/?d={urllib.parse.quote(date_str)}"
    return f"{base}/"


def _normalize_bark_endpoint(bark_url_or_key: str) -> tuple[str, str]:
    """Accept full URL, curl snippet, or bare key; return (push_endpoint, device_key)."""
    raw = bark_url_or_key.strip()
    # If user pasted an entire curl command from Bark app, extract the URL cleanly
    url_match = re.search(r"https?://[^\s'\"`]+", raw)
    if url_match:
        raw = url_match.group(0).rstrip("/")
    else:
        raw = raw.rstrip("/")

    if not raw.startswith("http://") and not raw.startswith("https://"):
        device_key = raw
        endpoint = "https://api.day.app/push"
    else:
        parsed = urllib.parse.urlparse(raw)
        path_parts = [p for p in parsed.path.split("/") if p]
        if not path_parts:
            raise ValueError("BARK_URL 缺少设备 Key，格式应类似 https://api.day.app/你的Key/")
        device_key = path_parts[0]
        endpoint = f"{parsed.scheme}://{parsed.netloc}/push"

    if device_key.upper() in ("YOUR_KEY", "YOUR_DEVICE_KEY", "KEY"):
        raise ValueError(
            "BARK_URL 中仍然是占位符 YOUR_KEY！请先在 iPhone 的 Bark App 中允许通知并点击「注册设备」，再复制生成后的真实链接。"
        )
    return endpoint, device_key


def send_bark_notification(
    briefing: dict[str, Any],
    bark_url_or_key: str | None = None,
    page_url: str | None = None,
) -> bool:
    """Send a rich morning briefing push to iPhone via Bark JSON POST API."""
    target = (bark_url_or_key or os.environ.get("BARK_URL") or "").strip()
    if not target:
        logger.warning("BARK_URL is not configured; skipping Bark push notification.")
        return False

    endpoint, device_key = _normalize_bark_endpoint(target)
    date_str = briefing.get("date", "")
    date_display = briefing.get("date_display", date_str)
    covered_date = briefing.get("covered_date", "昨日")
    total_selected = briefing.get("total_selected", 0)
    highlights = briefing.get("highlights") or []
    editor_note = (briefing.get("editor_note") or "").strip()

    live_url = resolve_site_url(page_url, date_str=date_str)

    title = f"☀️ 每日早报 · {date_display}"
    subtitle = f"覆盖{covered_date}及隔夜 · 精选 {total_selected} 条（含 AI 前沿加量版）"
    if editor_note and len(editor_note) <= 44:
        subtitle = editor_note

    body_lines = [f"• {h}" for h in highlights[:5]]
    if live_url:
        body_lines.append("👆 点开查看 5 大板块全中文完整早报")
    body = "\n".join(body_lines) if body_lines else f"今日早报已送达，共 {total_selected} 条精选新闻。"

    payload: dict[str, Any] = {
        "device_key": device_key,
        "title": title,
        "subtitle": subtitle,
        "body": body,
        "group": "每日早报",
        "isArchive": "1",
        "level": "active",
    }
    if live_url:
        payload["url"] = live_url

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(
                endpoint,
                data=data,
                headers={"Content-Type": "application/json; charset=utf-8"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                resp_body = resp.read().decode("utf-8", errors="replace")
                logger.info("Bark push succeeded (HTTP %s): %s", resp.status, resp_body[:200])
                return True
        except Exception as exc:
            logger.warning("Bark push attempt %d failed: %s", attempt, exc)
            if attempt < 3:
                time.sleep(3 * attempt)
            else:
                raise

    return False
