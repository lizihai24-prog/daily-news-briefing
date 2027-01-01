"""iPhone-first Apple-editorial HTML generator for the Daily News Briefing."""

from __future__ import annotations

import html
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CATEGORY_ACCENTS: dict[str, tuple[str, str]] = {
    "china": ("#C0392B", "#FDECEC"),
    "world": ("#1D4ED8", "#EAF1FF"),
    "ai": ("#7C3AED", "#F3E8FF"),
    "tech": ("#0284C7", "#E0F2FE"),
    "finance": ("#047857", "#E6F7F0"),
}

FAVICON_SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 128 128'>"
    "<rect width='128' height='128' rx='28' fill='#171717'/>"
    "<text x='64' y='84' text-anchor='middle' font-size='64' fill='#FBF9F5' "
    "font-family='Georgia, serif' font-weight='700'>报</text>"
    "</svg>"
)


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _format_short_time(published_at: str) -> str:
    # Keep full YYYY-MM-DD HH:MM so year rollovers (e.g. 2026-12-31 vs 2027-01-01) stay unambiguous
    if len(published_at) >= 16:
        return published_at[:16]
    return published_at


def _render_briefing_html(
    briefing: dict[str, Any],
    archive_dates: list[dict[str, str]],
    is_archive_page: bool = False,
) -> str:
    prefix = "../" if is_archive_page else ""
    date_str = briefing["date"]
    date_display = briefing["date_display"]
    covered_date = briefing["covered_date"]
    editor_note = briefing.get("editor_note", "")
    highlights = briefing.get("highlights", [])
    categories = briefing.get("categories", [])
    total_selected = briefing.get("total_selected", 0)
    total_candidates = briefing.get("total_candidates", 0)
    generated_at = briefing.get("generated_at", "")
    ai_enabled = briefing.get("ai_enabled", True)

    # Category filter pills
    pill_buttons = [
        f'<button class="pill active" data-cat="all" type="button">'
        f'全部 <span class="pill-count">{total_selected}</span></button>'
    ]
    for cat in categories:
        cid = _esc(cat["id"])
        emoji = _esc(cat.get("emoji", "📰"))
        short_name = _esc(cat.get("short_name", cat["name"]))
        count = len(cat.get("items", []))
        pill_buttons.append(
            f'<button class="pill" data-cat="{cid}" type="button">'
            f'{emoji} {short_name} <span class="pill-count">{count}</span></button>'
        )

    # Highlights card
    highlights_html = ""
    if highlights:
        items_li = "\n".join(
            f'<li><span class="hl-num">{idx}</span><span>{_esc(text)}</span></li>'
            for idx, text in enumerate(highlights, start=1)
        )
        highlights_html = f"""
        <section class="highlights-card" aria-label="今日速览">
          <div class="highlights-head">
            <span class="highlights-kicker">今日核心速览</span>
            <span class="highlights-sub">15 秒看懂重点</span>
          </div>
          <ol class="highlights-list">
            {items_li}
          </ol>
        </section>
        """

    # Category sections & cards
    sections_html_parts: list[str] = []
    for cat in categories:
        cid = _esc(cat["id"])
        cname = _esc(cat["name"])
        emoji = _esc(cat.get("emoji", "📰"))
        cdesc = _esc(cat.get("description", ""))
        accent, soft = CATEGORY_ACCENTS.get(cat["id"], ("#2563EB", "#EEF2FF"))
        items = cat.get("items", [])

        cards: list[str] = []
        for idx, item in enumerate(items, start=1):
            aid = _esc(item.get("id", f"{cid}-{idx}"))
            title = _esc(item.get("title", ""))
            summary = _esc(item.get("summary", ""))
            source = _esc(item.get("source", ""))
            url = _esc(item.get("url", "#"))
            pub = _esc(_format_short_time(item.get("published_at", "")))
            orig_lang = item.get("orig_lang", "zh")

            tags_spans = "".join(
                f'<span class="tag">{_esc(t)}</span>'
                for t in (item.get("tags") or [])
            )
            foreign_badge = (
                '<span class="tag tag-foreign">外媒</span>' if orig_lang == "en" else ""
            )

            cards.append(
                f"""
                <article class="news-card" data-article-id="{aid}" style="--accent:{accent};--accent-soft:{soft};">
                  <div class="card-top">
                    <div class="card-tags">
                      <span class="card-index">{idx:02d}</span>
                      {foreign_badge}
                      {tags_spans}
                    </div>
                    <button class="read-toggle" type="button" title="标记已读" aria-label="标记已读" data-read-btn="{aid}">
                      <span class="check-dot"></span>
                    </button>
                  </div>
                  <h3 class="card-title">
                    <a href="{url}" target="_blank" rel="noopener noreferrer" data-read-link="{aid}">{title}</a>
                  </h3>
                  <p class="card-summary">{summary}</p>
                  <div class="card-meta">
                    <span class="source-name">{source}</span>
                    <span class="meta-dot">·</span>
                    <time class="pub-time">{pub}</time>
                    <a class="read-more" href="{url}" target="_blank" rel="noopener noreferrer" data-read-link="{aid}">原文 ↗</a>
                  </div>
                </article>
                """
            )

        empty_msg = '<p class="empty-cat">该板块过去 24 小时暂无入选新闻。</p>' if not cards else ""
        sections_html_parts.append(
            f"""
            <section class="cat-section" data-cat-section="{cid}" style="--accent:{accent};--accent-soft:{soft};">
              <div class="cat-header">
                <div class="cat-title-row">
                  <span class="cat-emoji">{emoji}</span>
                  <h2 class="cat-title">{cname}</h2>
                  <span class="cat-badge">{len(items)} 条</span>
                </div>
                <p class="cat-desc">{cdesc}</p>
              </div>
              <div class="card-grid">
                {''.join(cards)}
                {empty_msg}
              </div>
            </section>
            """
        )

    # Recent archive strip
    archive_links = []
    for entry in archive_dates[:7]:
        d = entry["date"]
        disp = entry.get("date_display", d)
        href = f"{d}.html" if is_archive_page else f"archive/{d}.html"
        active_cls = " archive-chip-active" if d == date_str else ""
        archive_links.append(
            f'<a class="archive-chip{active_cls}" href="{_esc(href)}">{_esc(disp)}</a>'
        )
    all_archive_href = "index.html" if is_archive_page else "archive/index.html"
    back_latest_btn = (
        f'<a class="top-action" href="{prefix}index.html">返回最新</a>'
        if is_archive_page
        else f'<a class="top-action" href="{all_archive_href}">往期</a>'
    )

    ai_notice = ""
    if not ai_enabled:
        ai_notice = (
            '<div class="preview-banner">'
            '提示：当前为本地无密钥预览版（暂未调用 AI 翻译）。填入免费 Gemini 密钥托管到 GitHub 后，所有外媒新闻将自动 100% 译写为地道简体中文深度摘要。'
            "</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="default" />
  <meta name="apple-mobile-web-app-title" content="每日早报" />
  <meta name="theme-color" content="#FBF9F5" media="(prefers-color-scheme: light)" />
  <meta name="theme-color" content="#0F1115" media="(prefers-color-scheme: dark)" />
  <meta name="briefing-date" content="{_esc(date_str)}" />
  <title>每日早报 · {_esc(date_display)}</title>
  <link rel="manifest" href="{prefix}manifest.json" />
  <link rel="icon" type="image/svg+xml" href="{prefix}icon.svg" />
  <link rel="apple-touch-icon" href="{prefix}icon.svg" />
  <style>
    :root {{
      --bg: #FBF9F5;
      --surface: #FFFFFF;
      --surface-muted: #F3EFE7;
      --text: #171717;
      --text-secondary: #4B5563;
      --text-muted: #78716C;
      --border: #E7E1D6;
      --header-bg: rgba(251, 249, 245, 0.86);
      --pill-bg: #EFEAE0;
      --pill-active-bg: #171717;
      --pill-active-text: #FBF9F5;
      --hl-bg: linear-gradient(145deg, #1A1D24 0%, #272B36 100%);
      --hl-text: #F8F6F1;
      --hl-muted: #B8BFC9;
      --shadow: 0 2px 12px rgba(23, 23, 23, 0.045);
      --font-scale: 1;
    }}
    :root[data-theme="dark"] {{
      --bg: #0F1115;
      --surface: #171A21;
      --surface-muted: #20242E;
      --text: #ECEEF2;
      --text-secondary: #B7C0CE;
      --text-muted: #7E8898;
      --border: #262B36;
      --header-bg: rgba(15, 17, 21, 0.86);
      --pill-bg: #1E222B;
      --pill-active-bg: #ECEEF2;
      --pill-active-text: #0F1115;
      --hl-bg: linear-gradient(145deg, #1D2230 0%, #151923 100%);
      --hl-text: #F3F5F8;
      --hl-muted: #9AA5B8;
      --shadow: 0 4px 16px rgba(0, 0, 0, 0.28);
    }}
    * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
    html {{
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
      scroll-behavior: smooth;
    }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--text);
      padding-bottom: calc(48px + env(safe-area-inset-bottom));
      line-height: 1.65;
    }}
    a {{ color: inherit; text-decoration: none; }}

    .container {{
      max-width: 720px;
      margin: 0 auto;
      padding: 0 16px;
    }}

    /* Top Masthead */
    .masthead {{
      padding: calc(18px + env(safe-area-inset-top)) 0 14px;
      border-bottom: 1px solid var(--border);
    }}
    .masthead-bar {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 10px;
    }}
    .brand-kicker {{
      font-size: 11px;
      letter-spacing: 0.14em;
      font-weight: 700;
      color: var(--text-muted);
      text-transform: uppercase;
    }}
    .toolbar {{
      display: flex;
      align-items: center;
      gap: 6px;
    }}
    .top-action, .icon-btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      height: 30px;
      padding: 0 10px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text-secondary);
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }}
    .masthead-title {{
      margin: 0;
      font-family: "Songti SC", "Noto Serif SC", Georgia, serif;
      font-size: 28px;
      font-weight: 800;
      letter-spacing: -0.02em;
      line-height: 1.25;
    }}
    .masthead-sub {{
      margin: 6px 0 0;
      font-size: 13px;
      color: var(--text-muted);
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
    }}
    .editor-note {{
      margin: 12px 0 0;
      padding: 10px 12px;
      border-radius: 12px;
      background: var(--surface-muted);
      color: var(--text-secondary);
      font-size: calc(14px * var(--font-scale));
      line-height: 1.6;
    }}
    .preview-banner {{
      margin-top: 12px;
      padding: 10px 12px;
      border-radius: 12px;
      background: #FEF3C7;
      color: #92400E;
      font-size: 13px;
      line-height: 1.5;
    }}
    :root[data-theme="dark"] .preview-banner {{
      background: #33270F;
      color: #FCD34D;
    }}

    /* Sticky Category Nav */
    .nav-wrap {{
      position: sticky;
      top: 0;
      z-index: 40;
      background: var(--header-bg);
      backdrop-filter: blur(18px);
      -webkit-backdrop-filter: blur(18px);
      border-bottom: 1px solid var(--border);
      padding: 10px 0;
    }}
    .pills {{
      display: flex;
      gap: 8px;
      overflow-x: auto;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      padding-bottom: 2px;
    }}
    .pills::-webkit-scrollbar {{ display: none; }}
    .pill {{
      flex: 0 0 auto;
      border: none;
      background: var(--pill-bg);
      color: var(--text-secondary);
      border-radius: 999px;
      padding: 7px 13px;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 5px;
      transition: transform 0.12s ease, background 0.15s ease;
    }}
    .pill:active {{ transform: scale(0.96); }}
    .pill.active {{
      background: var(--pill-active-bg);
      color: var(--pill-active-text);
    }}
    .pill-count {{
      font-size: 11px;
      opacity: 0.75;
      font-weight: 500;
    }}

    /* Highlights Card */
    .highlights-card {{
      margin: 18px 0 8px;
      padding: 18px 18px 16px;
      border-radius: 18px;
      background: var(--hl-bg);
      color: var(--hl-text);
      box-shadow: var(--shadow);
    }}
    .highlights-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 12px;
    }}
    .highlights-kicker {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.14em;
      color: #F59E0B;
    }}
    .highlights-sub {{
      font-size: 12px;
      color: var(--hl-muted);
    }}
    .highlights-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .highlights-list li {{
      display: flex;
      align-items: flex-start;
      gap: 10px;
      font-size: calc(14.5px * var(--font-scale));
      line-height: 1.55;
    }}
    .hl-num {{
      flex: 0 0 20px;
      height: 20px;
      border-radius: 6px;
      background: rgba(245, 158, 11, 0.18);
      color: #FBBF24;
      font-size: 12px;
      font-weight: 700;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      margin-top: 2px;
    }}

    /* Category Sections */
    .cat-section {{
      margin-top: 26px;
    }}
    .cat-section.hidden {{
      display: none;
    }}
    .cat-header {{
      margin-bottom: 12px;
      padding-left: 11px;
      border-left: 3.5px solid var(--accent);
    }}
    .cat-title-row {{
      display: flex;
      align-items: center;
      gap: 7px;
    }}
    .cat-emoji {{ font-size: 18px; }}
    .cat-title {{
      margin: 0;
      font-size: 19px;
      font-weight: 800;
      letter-spacing: -0.01em;
    }}
    .cat-badge {{
      margin-left: auto;
      font-size: 12px;
      color: var(--text-muted);
      font-weight: 600;
    }}
    .cat-desc {{
      margin: 3px 0 0;
      font-size: 12.5px;
      color: var(--text-muted);
    }}

    /* News Cards */
    .card-grid {{
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .news-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px 16px 14px;
      box-shadow: var(--shadow);
      transition: opacity 0.2s ease, border-color 0.2s ease;
    }}
    .news-card.is-read {{
      opacity: 0.56;
    }}
    .card-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 8px;
    }}
    .card-tags {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }}
    .card-index {{
      font-size: 11px;
      font-weight: 800;
      color: var(--accent);
      font-variant-numeric: tabular-nums;
      margin-right: 2px;
    }}
    .tag {{
      font-size: 11px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
      background: var(--surface-muted);
      color: var(--text-secondary);
    }}
    .tag-foreign {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    :root[data-theme="dark"] .tag-foreign {{
      background: rgba(255, 255, 255, 0.08);
      color: #93C5FD;
    }}
    .read-toggle {{
      border: none;
      background: transparent;
      padding: 4px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
    }}
    .check-dot {{
      width: 14px;
      height: 14px;
      border-radius: 999px;
      border: 1.8px solid var(--border);
      display: inline-block;
      transition: background 0.15s ease, border-color 0.15s ease;
    }}
    .news-card.is-read .check-dot {{
      background: #10B981;
      border-color: #10B981;
    }}

    .card-title {{
      margin: 0 0 8px;
      font-size: calc(17px * var(--font-scale));
      font-weight: 700;
      line-height: 1.42;
      letter-spacing: -0.01em;
    }}
    .card-title a:hover {{ text-decoration: underline; text-underline-offset: 3px; }}
    .card-summary {{
      margin: 0 0 12px;
      font-size: calc(14.8px * var(--font-scale));
      color: var(--text-secondary);
      line-height: 1.72;
      text-align: justify;
    }}
    .card-meta {{
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      color: var(--text-muted);
      padding-top: 10px;
      border-top: 1px dashed var(--border);
    }}
    .source-name {{
      font-weight: 600;
      color: var(--text-secondary);
    }}
    .read-more {{
      margin-left: auto;
      font-weight: 600;
      color: var(--accent);
      padding: 2px 8px;
      border-radius: 8px;
      background: var(--surface-muted);
    }}
    .empty-cat {{
      font-size: 14px;
      color: var(--text-muted);
      padding: 12px;
      background: var(--surface);
      border-radius: 12px;
      border: 1px dashed var(--border);
    }}

    /* Footer & Archive */
    .footer {{
      margin-top: 34px;
      padding-top: 20px;
      border-top: 1px solid var(--border);
      color: var(--text-muted);
      font-size: 12.5px;
    }}
    .archive-strip-title {{
      font-size: 12px;
      font-weight: 700;
      color: var(--text-secondary);
      margin-bottom: 8px;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .archive-chips {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 18px;
    }}
    .archive-chip {{
      font-size: 12px;
      padding: 5px 10px;
      border-radius: 10px;
      background: var(--surface);
      border: 1px solid var(--border);
      color: var(--text-secondary);
    }}
    .archive-chip-active {{
      background: var(--pill-active-bg);
      color: var(--pill-active-text);
      border-color: var(--pill-active-bg);
    }}
    .footer-meta {{
      display: flex;
      flex-direction: column;
      gap: 4px;
      opacity: 0.85;
    }}
  </style>
</head>
<body>
  <header class="masthead">
    <div class="container">
      <div class="masthead-bar">
        <span class="brand-kicker">每日早报 · 早八点准时送达</span>
        <div class="toolbar">
          <button class="icon-btn" id="fontBtn" type="button" title="切换字号">字号+</button>
          <button class="icon-btn" id="themeBtn" type="button" title="切换深浅色">🌙</button>
          {back_latest_btn}
        </div>
      </div>
      <h1 class="masthead-title">每日新闻早报 · {_esc(date_display)}</h1>
      <div class="masthead-sub">
        <span>覆盖 {_esc(covered_date)} 及隔夜动态</span>
        <span>·</span>
        <span>从 {total_candidates} 篇中精选 {total_selected} 条</span>
        <span id="readProgress"></span>
      </div>
      {f'<p class="editor-note">{_esc(editor_note)}</p>' if editor_note else ''}
      {ai_notice}
    </div>
  </header>

  <nav class="nav-wrap" aria-label="新闻分类">
    <div class="container">
      <div class="pills" id="categoryPills">
        {''.join(pill_buttons)}
      </div>
    </div>
  </nav>

  <main class="container">
    {highlights_html}
    {''.join(sections_html_parts)}

    <footer class="footer">
      <div class="archive-strip-title">
        <span>📅 最近往期早报</span>
        <a href="{_esc(all_archive_href)}" style="color:var(--text-secondary);font-weight:600;">查看全部 →</a>
      </div>
      <div class="archive-chips">
        {''.join(archive_links)}
      </div>
      <div class="footer-meta">
        <span>生成时间：{_esc(generated_at)} · 编译引擎：{'AI 智能全中文编译' if ai_enabled else '本地预览模式'}</span>
        <span>自动抓取国内与全球主流媒体（彭博社 / 金融时报 / 华尔街日报 / 路透社 / 量子位 / 中新网等）并全中文编译整理</span>
      </div>
    </footer>
  </main>

  <script>
    (function () {{
      const root = document.documentElement;
      const ISSUE_KEY = "briefing_read_" + "{_esc(date_str)}";

      // 1. Theme toggle (respects system default)
      const savedTheme = localStorage.getItem("briefing_theme");
      const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      function applyTheme(theme) {{
        root.setAttribute("data-theme", theme);
        const btn = document.getElementById("themeBtn");
        if (btn) btn.textContent = theme === "dark" ? "☀️" : "🌙";
      }}
      applyTheme(savedTheme || (prefersDark ? "dark" : "light"));
      document.getElementById("themeBtn")?.addEventListener("click", () => {{
        const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
        localStorage.setItem("briefing_theme", next);
        applyTheme(next);
      }});

      // 2. Font size toggle (1.0 -> 1.12 -> 1.24 -> 1.0)
      const scales = [1, 1.12, 1.22];
      let scaleIdx = Number(localStorage.getItem("briefing_font_idx") || 0) % scales.length;
      function applyScale() {{
        root.style.setProperty("--font-scale", String(scales[scaleIdx]));
        const btn = document.getElementById("fontBtn");
        if (btn) btn.textContent = scaleIdx === 0 ? "字号+" : (scaleIdx === 1 ? "大字" : "标准");
      }}
      applyScale();
      document.getElementById("fontBtn")?.addEventListener("click", () => {{
        scaleIdx = (scaleIdx + 1) % scales.length;
        localStorage.setItem("briefing_font_idx", String(scaleIdx));
        applyScale();
      }});

      // 3. Category filtering
      const pills = document.querySelectorAll("#categoryPills .pill");
      const sections = document.querySelectorAll("[data-cat-section]");
      const hlCard = document.querySelector(".highlights-card");
      pills.forEach((pill) => {{
        pill.addEventListener("click", () => {{
          const target = pill.getAttribute("data-cat");
          pills.forEach((p) => p.classList.toggle("active", p === pill));
          sections.forEach((sec) => {{
            const match = target === "all" || sec.getAttribute("data-cat-section") === target;
            sec.classList.toggle("hidden", !match);
          }});
          if (hlCard) hlCard.style.display = target === "all" ? "" : "none";
          window.scrollTo({{ top: 0, behavior: "smooth" }});
        }});
      }});

      // 4. Read status tracking
      let readSet = new Set();
      try {{
        readSet = new Set(JSON.parse(localStorage.getItem(ISSUE_KEY) || "[]"));
      }} catch (e) {{}}

      const totalCards = document.querySelectorAll(".news-card").length;
      function syncReadUI() {{
        document.querySelectorAll(".news-card").forEach((card) => {{
          const id = card.getAttribute("data-article-id");
          card.classList.toggle("is-read", readSet.has(id));
        }});
        const prog = document.getElementById("readProgress");
        if (prog && totalCards > 0) {{
          prog.textContent = readSet.size > 0 ? `· 已读 ${{readSet.size}}/${{totalCards}}` : "";
        }}
      }}
      function saveRead() {{
        localStorage.setItem(ISSUE_KEY, JSON.stringify(Array.from(readSet)));
        syncReadUI();
      }}
      document.querySelectorAll("[data-read-link]").forEach((el) => {{
        el.addEventListener("click", () => {{
          readSet.add(el.getAttribute("data-read-link"));
          saveRead();
        }});
      }});
      document.querySelectorAll("[data-read-btn]").forEach((btn) => {{
        btn.addEventListener("click", () => {{
          const id = btn.getAttribute("data-read-btn");
          if (readSet.has(id)) readSet.delete(id);
          else readSet.add(id);
          saveRead();
        }});
      }});
      syncReadUI();
    }})();
  </script>
</body>
</html>
"""


def _render_archive_index_html(archive_entries: list[dict[str, str]]) -> str:
    rows = []
    for item in archive_entries:
        d = _esc(item["date"])
        disp = _esc(item.get("date_display", item["date"]))
        note = _esc(item.get("editor_note", ""))
        cnt = item.get("total_selected", "")
        rows.append(
            f"""
            <a class="item" href="{d}.html">
              <div class="row-top">
                <span class="date">{disp}</span>
                <span class="meta">{d} · {cnt} 条</span>
              </div>
              {f'<p class="note">{note}</p>' if note else ''}
            </a>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <title>往期早报归档 · 每日新闻早报</title>
  <style>
    :root {{ --bg:#FBF9F5; --card:#FFFFFF; --text:#171717; --muted:#6B7280; --border:#E7E1D6; }}
    @media (prefers-color-scheme: dark) {{
      :root {{ --bg:#0F1115; --card:#171A21; --text:#ECEEF2; --muted:#9AA5B8; --border:#262B36; }}
    }}
    body {{
      margin: 0; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif;
      padding: calc(20px + env(safe-area-inset-top)) 16px 48px;
    }}
    .wrap {{ max-width: 680px; margin: 0 auto; }}
    .top {{ display:flex; align-items:center; justify-content:space-between; margin-bottom: 18px; }}
    h1 {{ margin:0; font-size:22px; }}
    .back {{ font-size:13px; padding:6px 12px; border-radius:999px; border:1px solid var(--border); background:var(--card); color:var(--text); text-decoration:none; }}
    .list {{ display:flex; flex-direction:column; gap:10px; }}
    .item {{ display:block; padding:14px 16px; border-radius:14px; background:var(--card); border:1px solid var(--border); text-decoration:none; color:inherit; }}
    .row-top {{ display:flex; justify-content:space-between; align-items:center; gap:8px; }}
    .date {{ font-size:16px; font-weight:700; }}
    .meta {{ font-size:12px; color:var(--muted); }}
    .note {{ margin:6px 0 0; font-size:13.5px; color:var(--muted); line-height:1.5; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="top">
      <h1>📅 往期早报归档</h1>
      <a class="back" href="../index.html">返回今日早报</a>
    </div>
    <div class="list">
      {''.join(rows) or '<p style="color:var(--muted)">暂无归档记录。</p>'}
    </div>
  </div>
</body>
</html>
"""


def render_site(briefing: dict[str, Any], docs_dir: Path, keep_days: int = 90) -> Path:
    """Write docs/index.html, archive page, archive index, briefing.json, and PWA assets."""
    docs_dir.mkdir(parents=True, exist_ok=True)
    archive_dir = docs_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)

    # Update archive manifest (keep newest `keep_days` issues)
    archive_meta_path = archive_dir / "manifest.json"
    archive_entries: list[dict[str, Any]] = []
    if archive_meta_path.exists():
        try:
            archive_entries = json.loads(archive_meta_path.read_text(encoding="utf-8"))
        except Exception:
            archive_entries = []

    current_entry = {
        "date": briefing["date"],
        "date_display": briefing["date_display"],
        "editor_note": briefing.get("editor_note", ""),
        "total_selected": briefing.get("total_selected", 0),
    }
    archive_entries = [e for e in archive_entries if e.get("date") != briefing["date"]]
    archive_entries.insert(0, current_entry)
    archive_entries.sort(key=lambda e: e.get("date", ""), reverse=True)

    # Prune very old HTML files beyond keep_days
    for stale in archive_entries[keep_days:]:
        stale_file = archive_dir / f"{stale['date']}.html"
        if stale_file.exists():
            stale_file.unlink()
    archive_entries = archive_entries[:keep_days]

    archive_meta_path.write_text(
        json.dumps(archive_entries, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Save structured JSON (also read by --notify-only job)
    (docs_dir / "briefing.json").write_text(
        json.dumps(briefing, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Save PWA assets & .nojekyll (so GitHub Pages serves cleanly without Jekyll overhead)
    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")
    (docs_dir / "icon.svg").write_text(FAVICON_SVG, encoding="utf-8")
    (docs_dir / "manifest.json").write_text(
        json.dumps(
            {
                "name": "每日新闻早报",
                "short_name": "每日早报",
                "start_url": "./index.html",
                "display": "standalone",
                "background_color": "#FBF9F5",
                "theme_color": "#171717",
                "icons": [{"src": "icon.svg", "sizes": "any", "type": "image/svg+xml"}],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Render latest page + archive snapshot + archive index
    index_html = _render_briefing_html(briefing, archive_entries, is_archive_page=False)
    archive_html = _render_briefing_html(briefing, archive_entries, is_archive_page=True)
    archive_index_html = _render_archive_index_html(archive_entries)

    index_path = docs_dir / "index.html"
    index_path.write_text(index_html, encoding="utf-8")
    (archive_dir / f"{briefing['date']}.html").write_text(archive_html, encoding="utf-8")
    (archive_dir / "index.html").write_text(archive_index_html, encoding="utf-8")

    logger.info("Rendered site to %s (%d archive issues)", index_path, len(archive_entries))
    return index_path
