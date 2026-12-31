"""data/*.json から静的サイトを生成する。"""

import json
import shutil
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path

JST = timezone(timedelta(hours=9))
WEEKDAYS = "月火水木金土日"
ASSETS = Path(__file__).parent / "assets"


def format_day(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.year}年{d.month}月{d.day}日（{WEEKDAYS[d.weekday()]}）"


def format_published(item: dict) -> str:
    published = datetime.fromisoformat(item["published"])
    if item["date_only"]:
        return f"{published.month}月{published.day}日"
    p = published.astimezone(JST)
    return f"{p.month}月{p.day}日 {p:%H:%M}"


def page(title: str, body: str, root: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="color-scheme" content="light dark">
<title>{escape(title)}</title>
<link rel="stylesheet" href="{root}style.css">
<script src="{root}filter.js" defer></script>
</head>
<body>
<header class="site"><a class="brand" href="{root}index.html">AIニュース</a>
<a href="{root}archive.html">過去の記事</a></header>
<main>
{body}
</main>
</body>
</html>
"""


def render_item(item: dict) -> str:
    return (
        f'<li><a href="{escape(item["url"])}" rel="noopener noreferrer">{escape(item["title"])}</a>'
        f'<p><span>{escape(item["source"])}</span> '
        f'<time datetime="{escape(item["published"])}">{format_published(item)}</time></p></li>'
    )


def render_day(data: dict, older: str | None, newer: str | None, root: str) -> str:
    buttons = ['<button type="button" data-category="all" aria-pressed="true">すべて</button>']
    sections = []
    for category in data["categories"]:
        cid, name, items = escape(category["id"]), escape(category["name"]), category["items"]
        buttons.append(
            f'<button type="button" data-category="{cid}" aria-pressed="false">{name}</button>'
        )
        content = (
            "<ul>" + "\n".join(map(render_item, items)) + "</ul>"
            if items else '<p class="empty">この日の新しい記事はありません。</p>'
        )
        sections.append(f'<section data-category="{cid}"><h2>{name}</h2>\n{content}</section>')

    links = []
    if older:
        links.append(f'<a href="{root}days/{older}.html">← {format_day(older)}</a>')
    if newer:
        links.append(f'<a class="newer" href="{root}days/{newer}.html">{format_day(newer)} →</a>')
    failed = ""
    if data["failed_sources"]:
        names = "、".join(escape(n) for n in data["failed_sources"])
        failed = f"<p>取得できなかった情報源: {names}</p>"
    updated = datetime.fromisoformat(data["generated_at"]).astimezone(JST)
    return f"""<h1>{format_day(data["date"])}</h1>
<div class="filters" role="group" aria-label="分野で絞り込む" hidden>{"".join(buttons)}</div>
{"".join(sections)}
<nav class="days" aria-label="前後の日">{"".join(links)}</nav>
<footer><p>{updated:%H:%M} 更新（日本時間）</p>{failed}</footer>"""


def render_archive(days: list[dict]) -> str:
    rows = "\n".join(
        f'<li><a href="days/{d["date"]}.html">{format_day(d["date"])}</a>'
        f'<span>{sum(len(c["items"]) for c in d["categories"])}件</span></li>'
        for d in days
    )
    return f'<h1>過去の記事</h1>\n<ul class="archive">{rows}</ul>'


def build(data_dir: Path, out: Path) -> int:
    """サイト全体を作り直し、日数を返す。"""
    days = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(data_dir.glob("????-??-??.json"), reverse=True)
    ]
    if not days:
        raise SystemExit("data/ に記事データがありません。先に collect を実行してください。")
    (out / "days").mkdir(parents=True, exist_ok=True)
    for asset in ("style.css", "filter.js"):
        shutil.copy(ASSETS / asset, out / asset)

    for i, data in enumerate(days):
        older = days[i + 1]["date"] if i + 1 < len(days) else None
        newer = days[i - 1]["date"] if i > 0 else None
        title = f"AIニュース {format_day(data['date'])}"
        body = render_day(data, older, newer, "../")
        (out / "days" / f"{data['date']}.html").write_text(
            page(title, body, "../"), encoding="utf-8")
        if i == 0:
            body = render_day(data, older, None, "")
            (out / "index.html").write_text(page(title, body, ""), encoding="utf-8")
    (out / "archive.html").write_text(
        page("過去の記事 - AIニュース", render_archive(days), ""), encoding="utf-8")
    return len(days)
