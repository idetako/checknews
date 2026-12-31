"""情報源から記事を取得し、共通の Item に変換する。"""

import html
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

USER_AGENT = "ai-news-digest/0.1"
TIMEOUT = 30
MAX_BYTES = 20 * 1024 * 1024


@dataclass
class Item:
    title: str
    url: str
    source: str
    published: datetime  # タイムゾーン付き
    points: int = 0  # Hacker News の得票数

    @property
    def date_only(self) -> bool:
        """時刻が 00:00 ちょうどなら、日付だけの情報とみなす。"""
        p = self.published
        return (p.hour, p.minute, p.second) == (0, 0, 0)


def _gunzip(body: bytes) -> bytes:
    """要求していなくても gzip で返すサーバーがあるため、中身を見て展開する。"""
    if body.startswith(b"\x1f\x8b"):
        body = zlib.decompressobj(wbits=31).decompress(body, MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("応答が大きすぎます")
    return body


def fetch(url: str, attempts: int = 2) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                body = response.read(MAX_BYTES + 1)
            return _gunzip(body)
        except OSError:
            if attempt == attempts:
                raise
            time.sleep(3)
    raise AssertionError("unreachable")


def clean_text(text: str | None) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"</?[a-zA-Z][^<>]*>", "", text)
    return " ".join(text.split())


def parse_date(text: str | None) -> datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        try:
            value = parsedate_to_datetime(text)
        except (ValueError, TypeError):
            return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def is_web_url(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def _local(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def parse_feed(body: bytes, source: str) -> list[Item]:
    """RSS 2.0 / RSS 1.0 / Atom を解析する。"""
    if b"<!ENTITY" in body:
        raise ValueError("ENTITY 宣言を含むXMLは受け付けません")
    items = []
    for entry in ET.fromstring(body).iter():
        if _local(entry) not in ("item", "entry"):
            continue
        fields: dict[str, str] = {}
        link = ""
        for child in entry:
            name = _local(child)
            if name == "link":
                if child.get("href"):
                    if child.get("rel", "alternate") == "alternate":
                        link = link or child.get("href", "")
                else:
                    link = link or (child.text or "").strip()
            elif name not in fields:
                fields[name] = "".join(child.itertext())
        # arXiv は改訂版や他分野からの重複掲載も配信するので、新規だけを使う
        if fields.get("announce_type", "new") != "new":
            continue
        title = clean_text(fields.get("title"))
        published = parse_date(
            fields.get("pubDate") or fields.get("published")
            or fields.get("date") or fields.get("updated")
        )
        if title and published and is_web_url(link):
            items.append(Item(title, link, source, published))
    return items


def parse_hackernews(body: bytes, source: str) -> list[Item]:
    items = []
    for hit in json.loads(body)["hits"]:
        url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit['objectID']}"
        published = parse_date(hit.get("created_at"))
        title = clean_text(hit.get("title"))
        if title and published and is_web_url(url):
            items.append(Item(title, url, source, published, hit.get("points") or 0))
    return items


def collect(source: dict, now: datetime, lookback_hours: int) -> list[Item]:
    """1つの情報源から記事を取得する。失敗時は例外を送出する。"""
    name = source["name"]
    if source.get("type", "feed") == "feed":
        items = parse_feed(fetch(source["url"]), name)
        if not items:
            raise ValueError("記事を1件も読み取れませんでした")
        return items

    since = int((now - timedelta(hours=lookback_hours)).timestamp())
    found: dict[str, Item] = {}
    for query in source["queries"]:
        params = urllib.parse.urlencode({
            "query": query,
            "tags": "story",
            "numericFilters": f"points>={source['min_points']},created_at_i>{since}",
            "hitsPerPage": 100,
        })
        for item in parse_hackernews(fetch(f"{source['url']}?{params}"), name):
            found[item.url] = item
    return list(found.values())
