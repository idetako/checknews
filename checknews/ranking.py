"""記事の分類・採点・重複除去・選別（LLMは使わない）。"""

import math
import re
import unicodedata
import urllib.parse
from datetime import datetime, timedelta

from .feeds import Item

SIMILARITY_THRESHOLD = 0.7


def count_matches(text: str, keywords: list[str]) -> int:
    """英数字のキーワードは単語単位、日本語は部分一致で数える。"""
    count = 0
    for keyword in keywords:
        pattern = re.escape(keyword)
        if keyword.isascii():
            pattern = rf"(?<![A-Za-z0-9]){pattern}(?![A-Za-z0-9])"
            # 短い略語（AI, EU など）は大文字小文字を区別して誤検出を防ぐ
            flags = 0 if keyword.isupper() and len(keyword) <= 3 else re.IGNORECASE
        else:
            flags = 0
        count += bool(re.search(pattern, text, flags))
    return count


def normalize_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    query = [
        (k, v) for k, v in urllib.parse.parse_qsl(parts.query)
        if not k.startswith("utm_") and k not in ("ref", "source", "fbclid", "gclid")
    ]
    host = parts.netloc.lower().removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}?{urllib.parse.urlencode(query)}".rstrip("?")


def _bigrams(title: str) -> set[str]:
    text = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", title).lower())
    return {text[i:i + 2] for i in range(len(text) - 1)} or {text}


def similar_titles(a: str, b: str) -> bool:
    x, y = _bigrams(a), _bigrams(b)
    return len(x & y) / len(x | y) >= SIMILARITY_THRESHOLD


def classify(item: Item, source: dict, categories: list[dict]) -> str:
    default = source["category"]
    if source.get("fixed_category"):
        return default
    counts = {c["id"]: count_matches(item.title, c["keywords"]) for c in categories}
    best = max(counts.values())
    if best == 0 or counts[default] == best:
        return default
    return next(cid for cid, n in counts.items() if n == best)


def score(item: Item, source: dict, config: dict, now: datetime) -> float:
    age_hours = max(0.0, (now - item.published).total_seconds() / 3600)
    freshness = 2 * math.exp(-age_hours / 24)
    keywords = min(3, count_matches(item.title, config["scoring"]["keywords"]))
    popularity = math.log2(item.points / 50) if item.points > 50 else 0
    return source["weight"] + freshness + keywords + popularity


def is_candidate(item: Item, source: dict, config: dict, now: datetime) -> bool:
    lookback = source.get("lookback_hours", config["selection"]["lookback_hours"])
    if not now - timedelta(hours=lookback) <= item.published <= now + timedelta(hours=1):
        return False
    host = (urllib.parse.urlsplit(item.url).hostname or "").removeprefix("www.")
    if any(host == d or host.endswith("." + d) for d in source.get("exclude_domains", [])):
        return False
    return not source.get("ai_only") or (
        count_matches(item.title, config["relevance"]["keywords"]) > 0
    )


def select(
    items: list[Item], config: dict, now: datetime, seen: list[dict]
) -> dict[str, list[Item]]:
    """分野ごとの掲載記事を点数の高い順に返す。seen は過去に掲載した記事。"""
    sources = {s["name"]: s for s in config["sources"]}
    limits = config["selection"]
    ranked = sorted(
        (i for i in items if is_candidate(i, sources[i.source], config, now)),
        key=lambda i: score(i, sources[i.source], config, now),
        reverse=True,
    )

    used_urls = {normalize_url(s["url"]) for s in seen}
    used_titles = [s["title"] for s in seen]
    selected: dict[str, list[Item]] = {c["id"]: [] for c in config["categories"]}
    for item in ranked:
        source = sources[item.source]
        chosen = selected[classify(item, source, config["categories"])]
        if len(chosen) >= limits["per_category"]:
            continue
        per_source = source.get("per_source", limits["per_source"])
        if sum(c.source == item.source for c in chosen) >= per_source:
            continue
        url = normalize_url(item.url)
        if url in used_urls or any(similar_titles(item.title, t) for t in used_titles):
            continue
        used_urls.add(url)
        used_titles.append(item.title)
        chosen.append(item)
    return selected
