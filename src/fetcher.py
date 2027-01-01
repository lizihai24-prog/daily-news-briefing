"""Concurrent RSS/Atom news fetcher using only the Python standard library."""

from __future__ import annotations

import email.utils
import gzip
import html
import json
import logging
import re
import ssl
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

BJT = timezone(timedelta(hours=8))

# Self-media / content-farm portals on Google News frequently re-upload old viral
# articles/videos with fresh crawl dates (especially on holidays / New Year).
DEFAULT_BLOCKED_AGGREGATOR_SOURCES = {
    "新浪网",
    "新浪新闻",
    "新浪看点",
    "搜狐",
    "搜狐网",
    "搜狐新闻",
    "网易",
    "网易新闻",
    "网易订阅",
    "百家号",
    "腾讯网",
    "腾讯新闻",
    "一点资讯",
    "今日头条",
    "小红书",
    "抖音",
    "哔哩哔哩",
}

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

URL_YMD_SEP_RE = re.compile(r"(?<!\d)(20[1-3]\d)[/-](0?[1-9]|1[0-2])[/-](0?[1-9]|[12]\d|3[01])(?!\d)")
URL_YMD_WORD_RE = re.compile(
    r"(?<!\d)(20[1-3]\d)/(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/(0?[1-9]|[12]\d|3[01])(?:/|$)",
    re.IGNORECASE,
)
URL_YMD_COMPACT_RE = re.compile(
    r"(?:story|article|news|/a/|/t|[_/-])(20[1-3]\d)(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?=\D|\d{6,}|$)",
    re.IGNORECASE,
)
URL_YM_RE = re.compile(r"/(20[1-3]\d)/(0[1-9]|1[0-2])/")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 DailyNewsBriefing/1.0"
)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
INVALID_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
UNESCAPED_AMP_RE = re.compile(r"&(?!#?\w+;)")


@dataclass
class RawArticle:
    id: str
    category_id: str
    source: str
    lang: str
    title: str
    summary: str
    url: str
    published_at: str  # ISO8601 in BJT
    published_ts: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_feeds_config(config_path: Path) -> dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _clean_text(text: str | None, max_len: int = 380) -> str:
    if not text:
        return ""
    # Unescape HTML entities twice to catch double-encoded feed snippets
    cleaned = html.unescape(html.unescape(text))
    cleaned = TAG_RE.sub(" ", cleaned)
    cleaned = WS_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _parse_datetime(raw_date: str | None) -> datetime | None:
    if not raw_date:
        return None
    raw_date = raw_date.strip()
    # Try RFC 2822 (RSS pubDate)
    try:
        dt = email.utils.parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BJT)
    except Exception:
        pass

    # Try ISO 8601 (Atom published/updated, dc:date)
    iso = raw_date.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BJT)
    except Exception:
        pass

    # Common Chinese / custom formats
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.strptime(raw_date[:19], fmt).replace(tzinfo=BJT)
            return dt
        except Exception:
            continue
    return None


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _child_text(elem: ET.Element, names: tuple[str, ...]) -> str:
    for child in elem:
        local = _strip_ns(child.tag).lower()
        if local in names:
            txt = "".join(child.itertext()).strip()
            if txt:
                return txt
    return ""


def _extract_link(elem: ET.Element) -> str:
    # Atom <link rel="alternate" href="..."/> or RSS <link>...</link>
    fallback = ""
    for child in elem:
        if _strip_ns(child.tag).lower() == "link":
            href = (child.attrib.get("href") or "").strip()
            rel = (child.attrib.get("rel") or "alternate").strip().lower()
            if href:
                if rel == "alternate":
                    return href
                if not fallback:
                    fallback = href
            txt = (child.text or "").strip()
            if txt.startswith("http"):
                return txt
    # Fallback to guid if it's a URL
    guid = _child_text(elem, ("guid",))
    if guid.startswith("http"):
        return guid
    return fallback


def _decode_bytes(raw: bytes, headers: Any) -> str:
    encoding = (headers.get("Content-Encoding") or "").lower()
    if "gzip" in encoding:
        raw = gzip.decompress(raw)
    elif "deflate" in encoding:
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)

    # Detect declared XML encoding if present
    head = raw[:200].decode("ascii", errors="ignore")
    m = re.search(r'encoding=["\']([^"\']+)["\']', head, re.IGNORECASE)
    candidates = []
    if m:
        candidates.append(m.group(1))
    candidates.extend(["utf-8", "utf-8-sig", "gb18030", "gbk", "latin-1"])
    for enc in candidates:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def _parse_xml_resilient(xml_text: str) -> ET.Element:
    cleaned = INVALID_XML_CTRL_RE.sub("", xml_text).lstrip("\ufeff \t\r\n")
    try:
        return ET.fromstring(cleaned)
    except ET.ParseError:
        fixed = UNESCAPED_AMP_RE.sub("&amp;", cleaned)
        return ET.fromstring(fixed)


def _extract_url_date(url: str) -> tuple[date | None, bool]:
    """Extract an embedded publication date from a URL.

    Returns (date_obj, is_month_only). If no valid date is found, returns (None, False).
    """
    for pattern, kind in (
        (URL_YMD_SEP_RE, "ymd"),
        (URL_YMD_WORD_RE, "word"),
        (URL_YMD_COMPACT_RE, "ymd"),
    ):
        m = pattern.search(url)
        if not m:
            continue
        try:
            y = int(m.group(1))
            mo = MONTH_MAP[m.group(2).lower()] if kind == "word" else int(m.group(2))
            da = int(m.group(3))
            return date(y, mo, da), False
        except ValueError:
            continue

    m_ym = URL_YM_RE.search(url)
    if m_ym:
        try:
            return date(int(m_ym.group(1)), int(m_ym.group(2)), 1), True
        except ValueError:
            pass
    return None, False


def _is_stale_url(url: str, now_dt: datetime, max_age_days: int = 5) -> bool:
    """Reject articles whose URL itself embeds a date significantly older than today."""
    url_date, is_month_only = _extract_url_date(url)
    if url_date is None:
        return False
    today = now_dt.date()
    if is_month_only:
        # Reject if URL month is older than the previous calendar month (> ~45 days old)
        first_of_this_month = date(today.year, today.month, 1)
        prev_month_anchor = first_of_this_month - timedelta(days=1)
        first_of_prev_month = date(prev_month_anchor.year, prev_month_anchor.month, 1)
        return url_date < first_of_prev_month
    return url_date < (today - timedelta(days=max_age_days))


def _fetch_single_feed(
    category_id: str,
    feed: dict[str, Any],
    cutoff_dt: datetime,
    now_dt: datetime,
    timeout: int = 12,
) -> list[RawArticle]:
    url = feed["url"]
    source_name = feed["name"]
    lang = feed.get("lang", "en")
    max_items = int(feed.get("max_items", 15))
    is_google_news = "news.google.com" in url
    extra_blocked = {s.strip().lower() for s in (feed.get("exclude_sources") or []) if str(s).strip()}
    blocked_sources = (
        {s.lower() for s in DEFAULT_BLOCKED_AGGREGATOR_SOURCES} | extra_blocked
        if is_google_news
        else extra_blocked
    )

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
            "Accept-Encoding": "gzip, deflate",
        },
    )
    ctx = ssl.create_default_context()

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            raw = resp.read()
            xml_text = _decode_bytes(raw, resp.headers)
    except Exception as exc:
        logger.warning("Feed failed [%s] %s: %s", source_name, url, exc)
        return []

    try:
        root = _parse_xml_resilient(xml_text)
    except Exception as exc:
        logger.warning("XML parse failed [%s]: %s", source_name, exc)
        return []

    entries: list[ET.Element] = []
    for elem in root.iter():
        local = _strip_ns(elem.tag).lower()
        if local in ("item", "entry"):
            entries.append(elem)

    articles: list[RawArticle] = []
    for entry in entries:
        title = _clean_text(_child_text(entry, ("title",)), max_len=200)
        link = _extract_link(entry)
        if not title or not link:
            continue

        # Google News titles often end with " - Publisher"; keep publisher clean
        actual_source = source_name
        raw_publisher = ""
        if is_google_news and " - " in title:
            parts = title.rsplit(" - ", 1)
            if len(parts[1]) <= 30:
                title = parts[0].strip()
                raw_publisher = parts[1].strip()
                # Only adopt publisher suffix for Chinese Google News feeds so labels stay Chinese
                if lang == "zh" and any("\u4e00" <= ch <= "\u9fff" for ch in raw_publisher):
                    actual_source = raw_publisher

        # Drop self-media / content-farm reposts that frequently recycle old news
        if (
            actual_source.lower() in blocked_sources
            or (raw_publisher and raw_publisher.lower() in blocked_sources)
        ):
            logger.debug("Filtered low-trust repost source [%s]: %s", actual_source, title[:40])
            continue

        # Hard-reject articles whose URL embeds an old date (e.g. last year's Jan 1)
        if _is_stale_url(link, now_dt):
            logger.debug("Filtered stale URL date [%s]: %s (%s)", actual_source, title[:40], link)
            continue

        raw_desc = _child_text(entry, ("description", "summary", "content", "encoded"))
        summary = _clean_text(raw_desc, max_len=360)
        # Drop boilerplate Google News description that merely repeats the title
        if summary and summary.lower().startswith(title.lower()[:40]) and len(summary) < len(title) + 35:
            summary = ""

        # Strict timestamp verification: never fabricate current time for undated entries
        date_str = _child_text(entry, ("pubdate", "published", "updated", "date"))
        dt = _parse_datetime(date_str)
        if dt is None:
            logger.debug("Skipped undated entry [%s]: %s", actual_source, title[:40])
            continue
        if dt < cutoff_dt or dt > now_dt + timedelta(hours=2):
            continue

        articles.append(
            RawArticle(
                id="",  # assigned globally after dedup
                category_id=category_id,
                source=actual_source,
                lang=lang,
                title=title,
                summary=summary,
                url=link,
                published_at=dt.strftime("%Y-%m-%d %H:%M"),
                published_ts=dt.timestamp(),
            )
        )
        if len(articles) >= max_items:
            break

    logger.info("Fetched [%s/%s]: %d recent items", category_id, source_name, len(articles))
    return articles


def _norm_title(title: str) -> str:
    return re.sub(r"[\W_]+", "", title.lower())


def fetch_all_news(
    config: dict[str, Any],
    hours: int = 28,
    max_per_category: int = 42,
) -> dict[str, list[RawArticle]]:
    """Fetch news from all configured RSS feeds concurrently and deduplicate."""
    now_dt = datetime.now(BJT)
    cutoff_dt = now_dt - timedelta(hours=hours)
    logger.info(
        "Fetching news window: %s -> %s (%dh, UTC+8)",
        cutoff_dt.strftime("%Y-%m-%d %H:%M"),
        now_dt.strftime("%Y-%m-%d %H:%M"),
        hours,
    )

    jobs: list[tuple[str, dict[str, Any]]] = []
    for cat in config["categories"]:
        for feed in cat["feeds"]:
            jobs.append((cat["id"], feed))

    raw_by_cat: dict[str, list[RawArticle]] = {cat["id"]: [] for cat in config["categories"]}

    with ThreadPoolExecutor(max_workers=16) as executor:
        future_map = {
            executor.submit(_fetch_single_feed, cat_id, feed, cutoff_dt, now_dt): (cat_id, feed["name"])
            for cat_id, feed in jobs
        }
        for future in as_completed(future_map):
            cat_id, _ = future_map[future]
            try:
                raw_by_cat[cat_id].extend(future.result())
            except Exception as exc:
                logger.warning("Unexpected feed error: %s", exc)

    # Deduplicate by normalized URL and title, keep balanced mix across sources
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    result: dict[str, list[RawArticle]] = {}
    global_counter = 1

    for cat in config["categories"]:
        cid = cat["id"]
        cat_cap = int(cat.get("max_candidates", max_per_category))

        # Group by source (each sorted newest-first) and round-robin so high-frequency
        # wire feeds never crowd out slower, higher-depth outlets (e.g. AI blogs / FT).
        by_source: dict[str, list[RawArticle]] = {}
        for art in sorted(raw_by_cat[cid], key=lambda x: x.published_ts, reverse=True):
            by_source.setdefault(art.source, []).append(art)

        # Interleave across sources (ordered by freshest article per source)
        source_queues = sorted(
            by_source.values(),
            key=lambda q: q[0].published_ts,
            reverse=True,
        )
        interleaved: list[RawArticle] = []
        idx = 0
        while True:
            added_any = False
            for q in source_queues:
                if idx < len(q):
                    interleaved.append(q[idx])
                    added_any = True
            if not added_any:
                break
            idx += 1

        unique: list[RawArticle] = []
        per_source_count: dict[str, int] = {}

        for art in interleaved:
            norm_url = art.url.split("?", 1)[0].rstrip("/")
            norm_t = _norm_title(art.title)
            if not norm_t or norm_url in seen_urls or norm_t in seen_titles:
                continue
            if per_source_count.get(art.source, 0) >= 10:
                continue
            seen_urls.add(norm_url)
            seen_titles.add(norm_t)
            per_source_count[art.source] = per_source_count.get(art.source, 0) + 1
            art.id = f"N{global_counter:03d}"
            global_counter += 1
            unique.append(art)
            if len(unique) >= cat_cap:
                break

        result[cid] = unique
        logger.info("Category [%s]: %d unique candidate articles", cid, len(unique))

    return result
