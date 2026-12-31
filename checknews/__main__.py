"""使い方: python3 -m checknews [collect|build|all]"""

import argparse
import json
import sys
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import feeds, ranking, render

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def load_history(data_dir: Path, today: date, days: int) -> list[dict]:
    """今日より前の history_days 日間に掲載した記事。今日の分は再実行で作り直すため含めない。"""
    seen = []
    for n in range(1, days + 1):
        path = data_dir / f"{today - timedelta(days=n)}.json"
        if path.exists():
            for category in json.loads(path.read_text(encoding="utf-8"))["categories"]:
                seen.extend(category["items"])
    return seen


def collect(config: dict, data_dir: Path, now: datetime) -> None:
    default_lookback = config["selection"]["lookback_hours"]

    def run(source: dict):
        try:
            return feeds.collect(source, now, source.get("lookback_hours", default_lookback))
        except Exception as error:  # 1つの失敗で全体を止めない
            return error

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, config["sources"]))

    items, failed = [], []
    for source, result in zip(config["sources"], results):
        if isinstance(result, Exception):
            failed.append(source["name"])
            print(f"NG  {source['name']}: {result}", file=sys.stderr)
        else:
            items.extend(result)
            print(f"OK  {source['name']}: {len(result)}件取得")
    if len(failed) == len(results):
        raise SystemExit("すべての情報源の取得に失敗しました。既存のデータは変更していません。")

    today = now.astimezone(render.JST).date()
    history = load_history(data_dir, today, config["selection"]["history_days"])
    selected = ranking.select(items, config, now, history)
    data = {
        "date": today.isoformat(),
        "generated_at": now.isoformat(timespec="seconds"),
        "failed_sources": failed,
        "categories": [
            {
                "id": c["id"],
                "name": c["name"],
                "items": [
                    {
                        "title": i.title,
                        "url": i.url,
                        "source": i.source,
                        "published": i.published.isoformat(),
                        "date_only": i.date_only,
                    }
                    for i in selected[c["id"]]
                ],
            }
            for c in config["categories"]
        ],
    }
    data_dir.mkdir(exist_ok=True)
    path = data_dir / f"{today}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{path.name}: {sum(map(len, selected.values()))}件を掲載")


def main() -> None:
    parser = argparse.ArgumentParser(prog="checknews", description="AIニュースの収集とサイト生成")
    parser.add_argument("command", nargs="?", default="all", choices=["collect", "build", "all"])
    command = parser.parse_args().command
    if command in ("collect", "all"):
        config = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
        collect(config, DATA, datetime.now(timezone.utc))
    if command in ("build", "all"):
        count = render.build(DATA, ROOT / "_site")
        print(f"_site/ を生成しました（{count}日分）")


if __name__ == "__main__":
    main()
