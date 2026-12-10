"""台本を Claude などが手で書くときの受け渡し口（DeepSeek は呼ばない）。

  python3 src/handoff.py status             在庫の本数
  python3 src/handoff.py next 3 1           次に書くテーマ（本編3・事例1）と、前提になる情報
  python3 src/handoff.py add a.json b.json  書いた台本を在庫に入れる（検査つき）

台本の JSON： {"kind": "basic|case|news", "topic": "next が出したテーマそのまま",
  "title": "30字以内の問いかけ型", "summary": "100〜150字", "concepts": ["3〜6個"],
  "script": "本文。段落は空行で区切る", "used_news": ["news のときだけ：材料にした見出し"]}

state.json は書き換えない（毎朝の実行と衝突しないように）。進み具合は在庫が使われた時に進む。
"""
import datetime as dt
import json
import sys

import pipeline as p

LABEL = {"basic": "本編", "case": "事例", "news": "ニュース"}


def topics(state, kind):
    if kind == "basic":
        return p.load_yaml_list(p.CFG / "curriculum.md") + state.get("extra_topics", [])
    return p.load_yaml_list(p.CFG / "cases.md")


def upcoming(state, kind, n):
    """在庫に入っている分の先から n 件。"""
    items = topics(state, kind)
    start = state[f"{kind}_index"] + sum(1 for _, d in p.load_queue() if d["kind"] == kind)
    return [items[i % len(items)] for i in range(start, start + n)]


def status():
    q = p.load_queue()
    print("在庫:", len(q), "本", {LABEL[k]: sum(1 for _, d in q if d["kind"] == k) for k in LABEL})


def show_next(n_basic, n_case):
    state = p.load_state()
    q = [d for _, d in p.load_queue()]
    fake = {"episodes": state["episodes"] + q}
    learned = [c["concept"] for c in state.get("learned", [])] + [c for d in q for c in d.get("concepts", [])]
    status()
    print("今のレベル:", json.dumps(p.current_level(fake), ensure_ascii=False))
    print("目標文字数:", p.SETTINGS["target_chars"], "（前後2割まで）")
    for kind, n in (("basic", n_basic), ("case", n_case)):
        for t in upcoming(state, kind, n):
            print(f"テーマ[{kind}] {t['topic']}  （{t['section']}）")
    print("理解済みの概念:", "、".join(learned[-120:]))
    print("最近の回:", " / ".join([e["title"] for e in fake["episodes"][-20:]]))


def add(paths):
    state = p.load_state()
    p.QUEUE.mkdir(exist_ok=True)
    target = p.SETTINGS["target_chars"]
    drafts = [json.loads(open(x, encoding="utf-8").read()) for x in paths]
    count = {}
    for x, d in zip(paths, drafts):  # 全部検査してから入れる
        miss = [k for k in ("kind", "topic", "title", "summary", "concepts", "script") if not d.get(k)]
        if miss or d.get("kind") not in LABEL:
            sys.exit(f"{x}: 項目が足りないか kind が不正です {miss}")
        n = len(d["script"])
        if not target * 0.8 <= n <= target * 1.2:
            sys.exit(f"{x}: 本文が{n}字です。{int(target * 0.8)}〜{int(target * 1.2)}字にしてください")
        if d["kind"] != "news":
            i = count.get(d["kind"], 0)
            want = upcoming(state, d["kind"], i + 1)[i]
            if d["topic"] != want["topic"]:
                sys.exit(f"{x}: 次の順番のテーマは「{want['topic']}」です")
            d["section"] = want["section"]
            count[d["kind"]] = i + 1
        else:
            d["section"] = "今週のニュース"
    now = dt.datetime.now(p.JST)
    for i, d in enumerate(drafts):
        d["created"] = now.isoformat()
        (p.QUEUE / f"{now:%Y%m%d-%H%M%S}-{i:02d}-{d['kind']}.json").write_text(
            json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    status()


if __name__ == "__main__":
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else "status"), sys.argv[2:]
    if cmd == "next":
        show_next(int(args[0]) if args else 3, int(args[1]) if len(args) > 1 else 1)
    elif cmd == "add":
        add(args)
    else:
        status()
