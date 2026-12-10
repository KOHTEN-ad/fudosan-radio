"""今回の実行で何日分を作るかを決めて、GitHub Actions に skip / tag を渡す。

定期実行は1日1回だけ、まだ配信していない次の日付の分を作る。
先取り配信をすると、その後の定期実行もその分だけ先の日付を作り続ける。
"""
import datetime as dt
import json
import os
import pathlib
import re
import sys

JST = dt.timezone(dt.timedelta(hours=9))


def decide(state, event, requested, today):
    """(skip, tag) を返す。today は date。"""
    if event == "schedule" and state.get("last_auto_run") == today.isoformat():
        return True, ""  # 予備の起動枠：今日の自動配信は済んでいる
    if requested:
        return False, dt.date.fromisoformat(requested).isoformat()
    dates = [dt.date.fromisoformat(e["guid"][:10]) for e in state.get("episodes", [])]
    after_latest = max(dates) + dt.timedelta(days=1) if dates else today
    return False, max(today, after_latest).isoformat()


if __name__ == "__main__":
    path = pathlib.Path(__file__).resolve().parent.parent / "state.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    requested = os.environ.get("TARGET_DATE", "").strip()
    if requested and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", requested):
        sys.exit("日付は YYYY-MM-DD で指定してください")
    skip, tag = decide(state, os.environ.get("EVENT_NAME", ""), requested, dt.datetime.now(JST).date())
    print("今日の自動配信は済んでいます" if skip else f"{tag} 分を作ります", file=sys.stderr)
    print(f"skip={'true' if skip else 'false'}\ntag={tag}")
