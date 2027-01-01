"""Gemini REST API summarizer with automatic model fallback and link verification."""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from .fetcher import RawArticle

logger = logging.getLogger(__name__)

BJT = timezone(timedelta(hours=8))
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"

# Prioritized free-tier friendly Flash models (auto-discovers newer models if deprecated)
DEFAULT_MODEL_CANDIDATES = [
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.8-flash",
]

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "editor_note": {
            "type": "STRING",
            "description": "一句话总览昨天到今晨的全球新闻主线（25-45字，有温度但不浮夸）",
        },
        "highlights": {
            "type": "ARRAY",
            "description": "3-4条今日最核心速览，每条20-38字，适合直接展示在iPhone推送通知中",
            "items": {"type": "STRING"},
        },
        "categories": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "id": {"type": "STRING"},
                    "items": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "article_id": {
                                    "type": "STRING",
                                    "description": "必须严格使用候选列表中的 article_id（如 N001）",
                                },
                                "title": {
                                    "type": "STRING",
                                    "description": "信息密度高、克制专业的中文新闻标题（14-32字）",
                                },
                                "summary": {
                                    "type": "STRING",
                                    "description": "精简但不过度精简的中文摘要（90-160字，2-3句）：说清事件经过、关键数据/主体、以及背景或影响。",
                                },
                                "tags": {
                                    "type": "ARRAY",
                                    "items": {"type": "STRING"},
                                    "description": "1-2个简短中文标签（2-5字），例如：美联储、AI大模型、宏观政策",
                                },
                                "source_label": {
                                    "type": "STRING",
                                    "description": "纯中文媒体来源简称（例如：彭博社、金融时报、华尔街日报、路透社、纽约时报、量子位、中新网，禁止输出纯英文媒体名）",
                                },
                            },
                            "required": ["article_id", "title", "summary", "tags", "source_label"],
                        },
                    },
                },
                "required": ["id", "items"],
            },
        },
    },
    "required": ["editor_note", "highlights", "categories"],
}


def _http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req_headers = dict(headers or {})
    if data is not None:
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(
        url,
        data=data,
        headers=req_headers,
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _discover_flash_models(api_key: str) -> list[str]:
    """Query Gemini API for available Flash models as a future-proof fallback."""
    url = f"{GEMINI_BASE}/models"
    try:
        data = _http_json(url, payload=None, headers={"x-goog-api-key": api_key}, timeout=20)
    except Exception as exc:
        logger.warning("Failed to list Gemini models: %s", exc)
        return []

    found: list[str] = []
    for m in data.get("models", []):
        name = (m.get("name") or "").replace("models/", "")
        methods = m.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        low = name.lower()
        if "flash" in low and "tts" not in low and "image" not in low and "audio" not in low:
            found.append(name)

    # Prefer newer version numbers first
    found.sort(reverse=True)
    return found


def _build_prompt(
    config: dict[str, Any],
    raw_by_cat: dict[str, list[RawArticle]],
    issue_date_str: str,
    covered_date_str: str,
) -> str:
    cat_specs = []
    for cat in config["categories"]:
        cat_specs.append(
            f"- `{cat['id']}` ({cat['name']}): 精选 {cat.get('target_count', 6)} 条。定位：{cat['description']}"
        )

    lines = [
        f"你是一位供职于顶级财经与科技媒体的资深早报主编。今天是北京时间 {issue_date_str} 早上 8:00。",
        f"请从下方过去 24~28 小时（主要覆盖 {covered_date_str} 全天及隔夜欧美动态）的候选新闻中，为读者撰写一份高质量中文《每日早报》。",
        "",
        "【分类与数量要求】",
        *cat_specs,
        "",
        "【内容与写作标准（极其重要）】",
        f"0. 严守时效底线、彻底剔除旧闻与搬运稿（最高优先级）：今天是 **{issue_date_str}**，本早报只报道真正发生在 **{covered_date_str} 至 {issue_date_str}** 期间的新事件、新发布与新表态！",
        "   - 严禁入选自媒体/聚合站翻炒搬运的往年旧闻（例如多月前或一两年前已经发生过的模型发布、历史大事件，如早已开源的 DeepSeek-R1 等），哪怕其抓取时间显示为今天也必须果断舍弃；",
        "   - 严禁入选纯年终盘点、年度回顾、历史科普或无新增事实的旧事复盘文章（如 'How X reshaped...' / '2026年回顾' / '年度十大'）；若深度报道提及旧事，必须以刚刚披露的新进展为前提，绝不能把旧闻写成“刚刚突发”；",
        "   - 优先选择自带完整正文 `简介:` 的一手权威媒体报道，对没有正文简介的短标题聚合条目保持审慎甄别。",
        "1. 100% 全中文规范输出（零英文句子/标题）：所有标题、摘要、标签、核心速览、导语和媒体来源名必须全部使用规范简体中文！外媒英文报道必须完整译写为地道、流畅的中文新闻表达；公司与机构名优先使用中文通用译名（如英伟达、微软、苹果、谷歌、特斯拉、亚马逊、美联储、欧洲央行、高盛、摩根大通、台积电等），外媒来源名必须用中文（如彭博社、金融时报、华尔街日报、路透社、纽约时报、英国广播公司、麻省理工科技评论等），仅保留 AI、OpenAI、DeepSeek、GPU、GDP、CPI、IPO 等中文日常通用简称。",
        "2. 精简但不过度精简：不要只写一句话标题党，也不要写冗长论文。每条摘要控制在 95~160 个汉字（2~3 句），必须包含：①发生了什么核心事实；②关键数字/公司/人物/政策细节；③简明背景或为何重要。",
        "3. AI 前沿板块重点加量（10 条）：`ai` 板块是读者的核心关注点，必须精选 10 条高含金量最新新闻，均衡覆盖大模型发布与升级、AI 智能体（Agent）、多模态/推理技术突破、算力芯片、开源生态、AI 投融资与大厂竞争、以及 AI 监管动态，避免把普通手机数码新闻放进 `ai` 板块（数码和一般科技放 `tech` 板块）。",
        "4. 财经板块坚持外媒视角 & 各板块多源均衡：`finance`（全球财经）优先精选彭博社、金融时报、华尔街日报、美媒财经、市场观察等外媒对全球宏观、央行、美股、大宗商品与跨国巨头的重磅报道并全中文编译；每个板块内尽量兼顾不同权威媒体，避免同一板块全部只选同一家来源（单一媒体在同一板块建议不超过 2~3 条）。",
        "5. 严格全局去重且严禁编造：同一事件被多家媒体报道时，只选信息最全、来源最权威的一条，禁止在 `ai` 与 `tech`、`world` 与 `finance` 等不同板块之间重复报道同一事件；所有事实和数字只能来自候选条目，每条 `article_id` 必须原样复制，不可篡改。",
        "6. `highlights`（今日核心速览）写 5 条纯中文要点（其中 AI 前沿占 2 条，国内、国际、财经外媒各 1 条），每条 20~36 字，读者在 iPhone 锁屏通知里一眼就能看懂昨天最重要的事。",
        "",
        "【候选新闻列表】",
    ]

    for cat in config["categories"]:
        cid = cat["id"]
        lines.append(f"\n### 板块：{cid} ({cat['name']})")
        for art in raw_by_cat.get(cid, []):
            snippet = f" | 简介: {art.summary}" if art.summary else ""
            lines.append(
                f"[{art.id}] ({art.source}, {art.published_at}) {art.title}{snippet}"
            )

    return "\n".join(lines)


def _call_gemini_with_model(api_key: str, model: str, prompt: str) -> dict[str, Any]:
    url = f"{GEMINI_BASE}/models/{model}:generateContent"
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.25,
            "maxOutputTokens": 16000,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }

    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            resp = _http_json(
                url,
                payload=payload,
                headers={"x-goog-api-key": api_key},
                timeout=120,
            )
            candidates = resp.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Empty candidates from {model}: {resp}")
            parts = candidates[0].get("content", {}).get("parts") or []
            text_chunks = [p.get("text", "") for p in parts if "text" in p and not p.get("thought")]
            raw_json = "".join(text_chunks).strip()
            if raw_json.startswith("```"):
                raw_json = raw_json.strip("`").lstrip("json").strip()
            return json.loads(raw_json)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:400]
            logger.warning("Gemini HTTP %s on %s (attempt %d): %s", exc.code, model, attempt, body)
            last_err = RuntimeError(f"HTTP {exc.code} on {model}: {body}")
            # Model not found / unsupported -> break immediately to try next model
            if exc.code in (400, 404):
                raise last_err
            # Rate limit or transient server error -> backoff and retry
            if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(4 * attempt)
                continue
            raise last_err
        except Exception as exc:
            logger.warning("Gemini call error on %s (attempt %d): %s", model, attempt, exc)
            last_err = exc
            if attempt < 3:
                time.sleep(3 * attempt)
                continue
            raise

    assert last_err is not None
    raise last_err


def _hydrate_briefing(
    ai_result: dict[str, Any],
    config: dict[str, Any],
    article_index: dict[str, RawArticle],
    issue_dt: datetime,
    model_used: str,
    total_candidates: int,
) -> dict[str, Any]:
    """Attach verified original URLs and timestamps from fetched articles."""
    ai_cats = {c["id"]: c.get("items", []) for c in ai_result.get("categories", [])}
    hydrated_categories: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for cat in config["categories"]:
        cid = cat["id"]
        hydrated_items: list[dict[str, Any]] = []
        for item in ai_cats.get(cid, []):
            aid = (item.get("article_id") or "").strip()
            orig = article_index.get(aid)
            if orig is None or aid in seen_ids:
                continue
            seen_ids.add(aid)
            tags = [str(t).strip()[:10] for t in (item.get("tags") or []) if str(t).strip()][:3]
            hydrated_items.append(
                {
                    "id": aid,
                    "title": str(item.get("title") or orig.title).strip(),
                    "summary": str(item.get("summary") or orig.summary).strip(),
                    "tags": tags,
                    "source": str(item.get("source_label") or orig.source).strip(),
                    "url": orig.url,
                    "published_at": orig.published_at,
                    "orig_lang": orig.lang,
                }
            )

        hydrated_categories.append(
            {
                "id": cid,
                "name": cat["name"],
                "short_name": cat.get("short_name", cat["name"]),
                "emoji": cat.get("emoji", "📰"),
                "description": cat.get("description", ""),
                "items": hydrated_items,
            }
        )

    yesterday_dt = issue_dt - timedelta(days=1)
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    highlights = [str(h).strip() for h in (ai_result.get("highlights") or []) if str(h).strip()][:5]

    return {
        "date": issue_dt.strftime("%Y-%m-%d"),
        "date_display": f"{issue_dt.month}月{issue_dt.day}日 {weekdays[issue_dt.weekday()]}",
        "covered_date": f"{yesterday_dt.month}月{yesterday_dt.day}日",
        "generated_at": issue_dt.strftime("%Y-%m-%d %H:%M 北京时间"),
        "model": model_used,
        "ai_enabled": model_used != "fallback-no-ai",
        "total_candidates": total_candidates,
        "total_selected": sum(len(c["items"]) for c in hydrated_categories),
        "editor_note": str(ai_result.get("editor_note") or "").strip(),
        "highlights": highlights,
        "categories": hydrated_categories,
    }


def build_fallback_briefing(
    config: dict[str, Any],
    raw_by_cat: dict[str, list[RawArticle]],
    issue_dt: datetime,
) -> dict[str, Any]:
    """Generate a clean structured briefing without AI (used for local preview without API key)."""
    categories_out: list[dict[str, Any]] = []
    highlights: list[str] = []
    total_candidates = sum(len(v) for v in raw_by_cat.values())

    for cat in config["categories"]:
        cid = cat["id"]
        target = int(cat.get("target_count", 6))
        pool = raw_by_cat.get(cid, [])
        # In local no-AI preview mode, prioritize Chinese sources first so preview reads in Chinese
        zh_first = [a for a in pool if a.lang == "zh"] + [a for a in pool if a.lang != "zh"]
        picked = zh_first[:target]
        if picked:
            highlights.append(f"{cat['short_name']}：{picked[0].title[:34]}")
        categories_out.append(
            {
                "id": cid,
                "name": cat["name"],
                "short_name": cat.get("short_name", cat["name"]),
                "emoji": cat.get("emoji", "📰"),
                "description": cat.get("description", ""),
                "items": [
                    {
                        "id": a.id,
                        "title": a.title if a.lang == "zh" else f"【待AI译写】{a.title}",
                        "summary": (
                            a.summary or "点击右下角「原文」查看完整报道。"
                        )
                        if a.lang == "zh"
                        else "（本条为英文外媒原稿，当前为本地无 Key 预览模式；配置免费 Gemini Key 并运行后，将自动完整译写为 100% 简体中文深度摘要。）",
                        "tags": [a.source[:8]],
                        "source": a.source,
                        "url": a.url,
                        "published_at": a.published_at,
                        "orig_lang": a.lang,
                    }
                    for a in picked
                ],
            }
        )

    yesterday_dt = issue_dt - timedelta(days=1)
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return {
        "date": issue_dt.strftime("%Y-%m-%d"),
        "date_display": f"{issue_dt.month}月{issue_dt.day}日 {weekdays[issue_dt.weekday()]}",
        "covered_date": f"{yesterday_dt.month}月{yesterday_dt.day}日",
        "generated_at": issue_dt.strftime("%Y-%m-%d %H:%M 北京时间"),
        "model": "本地预览（未启用 AI）",
        "ai_enabled": False,
        "total_candidates": total_candidates,
        "total_selected": sum(len(c["items"]) for c in categories_out),
        "editor_note": "当前为本地无 Key 预览模式：已优先展示中文源；配置免费 Gemini API Key 后，所有外媒新闻都会自动完整译写为 100% 简体中文早报。",
        "highlights": highlights[:5],
        "categories": categories_out,
    }


def summarize_news(
    config: dict[str, Any],
    raw_by_cat: dict[str, list[RawArticle]],
    api_key: str | None = None,
    preferred_model: str | None = None,
) -> dict[str, Any]:
    """Curate, translate, and summarize fetched articles into a structured Chinese briefing."""
    issue_dt = datetime.now(BJT)
    yesterday_dt = issue_dt - timedelta(days=1)
    total_candidates = sum(len(v) for v in raw_by_cat.values())

    if not api_key:
        logger.warning("GEMINI_API_KEY not provided; generating non-AI fallback preview.")
        return build_fallback_briefing(config, raw_by_cat, issue_dt)

    article_index: dict[str, RawArticle] = {}
    for arts in raw_by_cat.values():
        for a in arts:
            article_index[a.id] = a

    prompt = _build_prompt(
        config=config,
        raw_by_cat=raw_by_cat,
        issue_date_str=issue_dt.strftime("%Y年%m月%d日"),
        covered_date_str=yesterday_dt.strftime("%Y年%m月%d日"),
    )
    logger.info("Prompt built: %d chars across %d candidates", len(prompt), total_candidates)

    models_to_try: list[str] = []
    if preferred_model:
        models_to_try.append(preferred_model.strip())
    for m in DEFAULT_MODEL_CANDIDATES:
        if m not in models_to_try:
            models_to_try.append(m)

    errors: list[str] = []
    ai_result: dict[str, Any] | None = None
    used_model = ""

    for model in models_to_try:
        try:
            logger.info("Calling Gemini model: %s", model)
            ai_result = _call_gemini_with_model(api_key, model, prompt)
            used_model = model
            break
        except Exception as exc:
            errors.append(f"{model}: {exc}")

    # Dynamic discovery fallback if all static model IDs failed
    if ai_result is None:
        logger.info("Static model candidates failed; discovering active Flash models from API...")
        for model in _discover_flash_models(api_key):
            if model in models_to_try:
                continue
            try:
                logger.info("Trying discovered model: %s", model)
                ai_result = _call_gemini_with_model(api_key, model, prompt)
                used_model = model
                break
            except Exception as exc:
                errors.append(f"{model}: {exc}")

    if ai_result is None:
        raise RuntimeError("All Gemini models failed:\n" + "\n".join(errors))

    logger.info("Gemini summarization succeeded via %s", used_model)
    return _hydrate_briefing(
        ai_result=ai_result,
        config=config,
        article_index=article_index,
        issue_dt=issue_dt,
        model_used=used_model,
        total_candidates=total_candidates,
    )
