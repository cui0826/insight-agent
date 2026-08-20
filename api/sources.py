"""联网研究来源的标准化、去重与引用格式化工具。"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional
from urllib.parse import urlparse, urlunparse


MAX_SOURCES_PER_TASK = 30
SOURCE_SECTION_HEADING = "## 本次联网检索来源（系统记录）"


def _short_text(value: Any, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return f"{text[: max(0, limit - 1)].rstrip()}…"


def _safe_http_url(value: Any) -> Optional[str]:
    raw_url = str(value or "").strip()
    if not raw_url:
        return None
    parsed = urlparse(raw_url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return urlunparse(
        (parsed.scheme.lower(), parsed.netloc, parsed.path, parsed.params, parsed.query, "")
    )


def _source_domain(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _normalize_one(raw: Mapping[str, Any], *, default_provider: str, query: str = "") -> Optional[Dict[str, Any]]:
    url = _safe_http_url(raw.get("url") or raw.get("link") or raw.get("source_url"))
    if not url:
        return None

    domain = _source_domain(url)
    title = _short_text(raw.get("title") or raw.get("name") or domain or url, 240)
    summary = _short_text(
        raw.get("summary") or raw.get("content") or raw.get("raw_content") or raw.get("snippet"),
        420,
    )
    provider = _short_text(raw.get("provider") or default_provider, 48) or default_provider
    published_at = _short_text(raw.get("published_at") or raw.get("published_date") or raw.get("date"), 80)

    normalized: Dict[str, Any] = {
        "title": title,
        "url": url,
        "domain": domain,
        "summary": summary,
        "provider": provider,
    }
    if published_at:
        normalized["published_at"] = published_at

    if query:
        normalized["query"] = _short_text(query, 180)
    elif raw.get("query"):
        normalized["query"] = _short_text(raw.get("query"), 180)

    try:
        score = float(raw.get("score"))
    except (TypeError, ValueError):
        score = None
    if score is not None and math.isfinite(score):
        normalized["score"] = max(0.0, min(score, 1.0))

    return normalized


def normalize_tavily_sources(response: Any, query: str = "") -> List[Dict[str, Any]]:
    """从 Tavily 的真实返回值中提取适合前端与报告使用的来源字段。"""
    if not isinstance(response, Mapping):
        return []
    results = response.get("results")
    if not isinstance(results, list):
        return []

    normalized = []
    for item in results:
        if isinstance(item, Mapping):
            source = _normalize_one(item, default_provider="Tavily", query=query)
            if source:
                normalized.append(source)
    return merge_sources([], normalized)


def merge_sources(
    existing: Iterable[Mapping[str, Any]] | None,
    incoming: Iterable[Mapping[str, Any]] | None,
    *,
    limit: int = MAX_SOURCES_PER_TASK,
) -> List[Dict[str, Any]]:
    """按 URL 去重并限制单任务保存量，防止事件/重连造成重复来源。"""
    merged: List[Dict[str, Any]] = []
    seen_urls = set()
    for raw in [*(existing or []), *(incoming or [])]:
        if not isinstance(raw, Mapping):
            continue
        source = _normalize_one(raw, default_provider=str(raw.get("provider") or "Tavily"))
        if not source:
            continue
        key = source["url"].rstrip("/").lower()
        if key in seen_urls:
            continue
        seen_urls.add(key)
        merged.append(source)
        if len(merged) >= limit:
            break
    return merged


def _markdown_title(value: str) -> str:
    return _short_text(value, 240).replace("[", "(").replace("]", ")").replace("\n", " ")


def format_source_references(sources: Iterable[Mapping[str, Any]] | None) -> str:
    """只用工具返回的真实 URL 生成可复核的 Markdown 来源附录。"""
    normalized = merge_sources([], sources)
    if not normalized:
        return ""

    entries = []
    for index, source in enumerate(normalized, start=1):
        url = source["url"].replace("(", "%28").replace(")", "%29")
        title = _markdown_title(source.get("title") or source.get("domain") or url)
        meta = [source.get("domain") or "网页来源"]
        if source.get("published_at"):
            meta.append(f"发布时间：{source['published_at']}")
        entries.append(f"{index}. [{title}]({url})（{' · '.join(meta)}）")
    return "\n\n".join(
        [
            SOURCE_SECTION_HEADING,
            "以下链接由本次联网检索工具返回，用于复核上方结论；未检索到来源时不会生成此区块。",
            "\n".join(entries),
        ]
    )


def append_source_references(content: Any, sources: Iterable[Mapping[str, Any]] | None) -> str:
    """把系统记录的来源附录追加到答案或 Markdown 报告，且保持幂等。"""
    text = str(content or "").rstrip()
    if SOURCE_SECTION_HEADING in text:
        return text
    references = format_source_references(sources)
    if not references:
        return text
    return f"{text}\n\n{references}".strip()
