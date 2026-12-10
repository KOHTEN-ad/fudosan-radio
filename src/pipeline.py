"""不動産版ラジオ：毎日の音声エピソードを自動生成する。

流れ（1本ごと）
  1. 今日のテーマを決める（基礎カリキュラム／世界・日本の事例／ニュース解説）
  2. DeepSeek が台本を書く（prompts/style_guide.md の型に沿う）
  3. DeepSeek が事実チェックして直す
  4. VOICEVOX で読み上げ
  5. ffmpeg で BGM を重ねて mp3 にする
最後に docs/feed.xml（ポッドキャストRSS）と state.json を更新する。
mp3 本体は GitHub Releases に置く（リポジトリ容量を食わないため）。ワークフロー側で行う。

環境変数
  DEEPSEEK_API_KEY  必須
  DEEPSEEK_MODEL    既定 deepseek-v4-pro
  VOICEVOX_URL      既定 http://127.0.0.1:50021
  FEED_BASE_URL     例 https://<user>.github.io/<repo>
  RELEASE_BASE_URL  例 https://github.com/<user>/<repo>/releases/download
  EPISODES          生成本数（既定は config/settings.json）
  DRY_RUN_SCRIPT    台本だけ作って音声化しない（"1"）
  TARGET_DATE       何日分として作るか YYYY-MM-DD（既定は今日）
"""
import datetime as dt
import email.utils
import html
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "config"
PROMPTS = ROOT / "prompts"
STATE = ROOT / "state.json"
OUT = ROOT / "out"
JST = dt.timezone(dt.timedelta(hours=9))

SETTINGS = json.loads((CFG / "settings.json").read_text(encoding="utf-8"))
DS_URL = "https://api.deepseek.com/chat/completions"
DS_MODEL = os.environ.get("DEEPSEEK_MODEL", SETTINGS.get("deepseek_model", "deepseek-v4-pro"))
VV = os.environ.get("VOICEVOX_URL", "http://127.0.0.1:50021")


def log(*a):
    print(*a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- DeepSeek
USAGE = {"in": 0, "out": 0}


def deepseek(system, user, json_mode=True, max_tokens=8000, temperature=0.8):
    key = os.environ["DEEPSEEK_API_KEY"]
    body = {
        "model": DS_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
        "thinking": {"type": "disabled"},
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    for attempt in range(4):
        try:
            req = urllib.request.Request(
                DS_URL, data=json.dumps(body).encode(),
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as r:
                d = json.load(r)
            u = d.get("usage", {})
            USAGE["in"] += u.get("prompt_tokens", 0)
            USAGE["out"] += u.get("completion_tokens", 0)
            txt = d["choices"][0]["message"]["content"]
            if d["choices"][0].get("finish_reason") == "length":
                log("WARN: 出力が上限で切れました")
            return json.loads(txt) if json_mode else txt
        except Exception as e:  # noqa: BLE001
            log(f"DeepSeek error (try {attempt + 1}):", e)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("DeepSeek に繰り返し失敗しました")


# ---------------------------------------------------------------- テーマ選び
def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"basic_index": 0, "case_index": 0, "episodes": [], "used_news": []}


def load_yaml_list(path):
    """依存を増やさないための簡易YAMLリスト読み（'- ' 行だけを拾う）。"""
    items, section = [], ""
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:]
        elif s.startswith("- "):
            items.append({"section": section, "topic": s[2:]})
    return items


def fetch_news(state, limit=12):
    """Google ニュースRSSなどから不動産・都市開発の記事見出しを集める。"""
    items = []
    for q in SETTINGS["news_queries"]:
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:7d")
               + "&hl=ja&gl=JP&ceid=JP:ja")
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                root = ET.fromstring(r.read())
            for it in root.iter("item"):
                title = it.findtext("title") or ""
                if title in state["used_news"]:
                    continue
                items.append({
                    "title": title,
                    "link": it.findtext("link") or "",
                    "date": it.findtext("pubDate") or "",
                    "source": (it.find("source").text if it.find("source") is not None else ""),
                    "desc": re.sub("<[^>]+>", "", html.unescape(it.findtext("description") or ""))[:300],
                })
        except Exception as e:  # noqa: BLE001
            log("news fetch failed:", q, e)
    seen, uniq = set(), []
    for it in items:
        k = it["title"][:30]
        if k not in seen:
            seen.add(k)
            uniq.append(it)
    return uniq[:limit]


def current_level(state):
    """これまでに作った本数から今のレベルを決める（config/levels.json）。"""
    levels = json.loads((CFG / "levels.json").read_text(encoding="utf-8"))["levels"]
    n = len(state["episodes"])
    cur = levels[0]
    for lv in levels:
        if n >= lv["from_episode"]:
            cur = lv
    return cur


def extend_curriculum(state, basics):
    """本編を一周しそうになったら、学んだ概念をふまえた一段上のテーマをDeepSeekに足してもらう。"""
    lv = current_level(state)
    done = [e["title"] for e in state["episodes"]]
    user = json.dumps({
        "これまでの回のタイトル": done[-200:],
        "聞き手がすでに理解している概念": [c["concept"] for c in state.get("learned", [])][-300:],
        "次のレベル": lv,
        "依頼": "上の概念を前提に、一段深い応用テーマを30個、やさしい順に並べて出してください。"
                "複数の概念を組み合わせて考える問い、業界の論争点、数字で検証する問い、国内外の比較を混ぜる。"
                "既出のテーマの言い換えは不可。各テーマは「問い：副題」の形で40字前後。",
        "出力形式(json)": {"section": "第N部の名前", "topics": ["..."]},
    }, ensure_ascii=False)
    d = deepseek("あなたは不動産・都市開発の学習番組の編成担当です。", user, max_tokens=4000)
    sec = d.get("section", "応用編")
    new = [{"section": sec, "topic": t} for t in d.get("topics", []) if isinstance(t, str)]
    state.setdefault("extra_topics", []).extend(new)
    log(f"応用テーマを{len(new)}本追加:", sec)


QUEUE = ROOT / "queue"


def load_queue():
    """Claude などが書き溜めた台本（queue/*.json）。ファイル名順＝書いた順。"""
    return [(f, json.loads(f.read_text(encoding="utf-8"))) for f in sorted(QUEUE.glob("*.json"))]


def take_from_queue(slots, now):
    """今日の枠 slots のうち在庫で埋まる分を返す。(使う在庫, まだ埋まらない枠)"""
    queue = load_queue()
    max_age = dt.timedelta(days=SETTINGS.get("queued_news_max_age_days", 2))
    for f, d in list(queue):  # 古くなったニュースは捨てる
        if d["kind"] == "news" and now - dt.datetime.fromisoformat(d["created"]) > max_age:
            log("古いニュース在庫を捨てます:", f.name)
            f.unlink()
            queue.remove((f, d))
    taken, rest = [], []
    for kind in slots:
        hit = next((x for x in queue if x[1]["kind"] == kind), None)
        # 設定次第で、ニュースの在庫がない日は本編の在庫で代える（DeepSeek を使わない）
        if not hit and kind == "news" and SETTINGS.get("news_slot_from_stock"):
            hit = next((x for x in queue if x[1]["kind"] == "basic"), None)
        if hit:
            queue.remove(hit)
            taken.append(hit)
        else:
            rest.append(kind)
    return taken, rest


def plan_today(state, mix):
    basics = load_yaml_list(CFG / "curriculum.md")
    if state["basic_index"] + 3 >= len(basics) + len(state.get("extra_topics", [])):
        try:
            extend_curriculum(state, basics)
        except Exception as e:  # noqa: BLE001
            log("応用テーマの追加に失敗（本編を最初から回します）:", e)
    basics = basics + state.get("extra_topics", [])
    cases = load_yaml_list(CFG / "cases.md")
    bi, ci = state["basic_index"], state["case_index"]
    plan = []
    for _ in range(mix.get("basic", 0)):
        plan.append({"kind": "basic", **basics[bi % len(basics)]})
        bi += 1
    for _ in range(mix.get("case", 0)):
        plan.append({"kind": "case", **cases[ci % len(cases)]})
        ci += 1
    if mix.get("news", 0):
        news = fetch_news(state)
        if news:
            plan.append({"kind": "news", "section": "今週のニュース", "topic": "ニュース解説", "news": news})
        else:  # ニュースが取れない日は基礎を1本足す
            plan.append({"kind": "basic", **basics[bi % len(basics)]})
    # 実際に作る回の分だけ進める（試運転で本数を減らしても飛ばさない）
    state["basic_index"] += sum(1 for p in plan if p["kind"] == "basic")
    state["case_index"] += sum(1 for p in plan if p["kind"] == "case")
    return plan


# ---------------------------------------------------------------- 台本
def write_script(ep, state):
    """2段階で書く：①設計図（構成・論点・数字）→ ②パートごとに本文。長さと深さを安定させるため。"""
    style = (PROMPTS / "style_guide.md").read_text(encoding="utf-8")
    writer = (PROMPTS / "writer.md").read_text(encoding="utf-8")
    system = style + "\n\n" + writer
    recent = [e["title"] for e in state["episodes"][-30:]]
    learned = [c["concept"] for c in state.get("learned", [])][-200:]
    lv = current_level(state)
    target = SETTINGS["target_chars"]
    brief = {
        "今のレベル（この水準で書く）": lv,
        "聞き手がこれまでの回で理解済みの概念（説明し直さない。使うときは『前に話した〜』と一言で触れて、その先へ進む。今日のテーマとつながる概念は積極的に組み合わせる）": learned,
        "回の種類": {"basic": "本編", "case": "事例研究", "news": "ニュース解説"}[ep["kind"]],
        "シリーズ": ep["section"],
        "テーマ": ep["topic"],
        "目標文字数": target,
        "最近の回のタイトル（重複を避ける）": recent,
        "今日の日付": dt.datetime.now(JST).strftime("%Y年%m月%d日"),
    }
    if ep["kind"] == "news":
        brief["材料記事（見出しと要約。ここにない数字や事実は作らない）"] = ep["news"]
    plan_req = ("次の回の『設計図』だけを作ってください（本文はまだ書かない）。\n"
                + json.dumps(brief, ensure_ascii=False, indent=1)
                + "\n\n出力(json)：{\"title\":\"30字以内の問いかけ型\",\"summary\":\"説明欄用100〜150字\","
                  "\"core_phrase\":\"今日の核になる短い言い回し\",\"concepts\":[\"新しく理解させる概念3〜6個\"],"
                  "\"sections\":[{\"name\":\"パート名\",\"role\":\"つかみ/目次/本題1/本題2/本題3/見立てと反対の見方/まとめと締め\","
                  "\"points\":[\"このパートで言う具体的な中身。仕組み・数字のモデル計算・実例・たとえ話を具体的に\"],"
                  f"\"chars\":このパートの文字数}}]}}  sectionsの文字数の合計は{target}字にする。本題は各900字前後。")
    plan = deepseek(system, plan_req, max_tokens=4000)
    sections = plan.get("sections", [])
    parts = []
    for sec in sections:
        tail = "\n\n".join(parts)[-800:]
        req = {
            "回のタイトル": plan.get("title"),
            "今日の核の言い回し": plan.get("core_phrase"),
            "全体の設計図": [{"name": x.get("name"), "role": x.get("role")} for x in sections],
            "今書くパート": sec,
            "直前までの本文の末尾（ここから自然につなぐ。繰り返さない）": tail or "（最初のパート）",
            "今のレベル": lv,
            "理解済みの概念": learned[-80:],
        }
        if ep["kind"] == "news":
            req["材料記事"] = ep["news"]
        d = deepseek(system, "台本のうち、指定のパートの本文だけを書いてください。"
                     f"文字数は{sec.get('chars', 800)}字前後。番組名や挨拶はつかみのパート以外で繰り返さない。"
                     "出力(json)：{\"text\":\"本文\"}\n" + json.dumps(req, ensure_ascii=False), max_tokens=4000)
        t = d.get("text", "")
        if isinstance(t, list):
            t = "\n\n".join(t)
        parts.append(t.strip())
    script = "\n\n".join(p for p in parts if p)
    log(f"台本: {len(script)}字（{len(sections)}パート）")
    concepts = [c for c in plan.get("concepts", []) if isinstance(c, str)][:8]
    return {"title": plan.get("title", ep["topic"]), "summary": plan.get("summary", ""), "script": script,
            "concepts": concepts}


def fact_check(ep, draft):
    checker = (PROMPTS / "fact_checker.md").read_text(encoding="utf-8")
    user = json.dumps({"テーマ": ep["topic"], "材料記事": ep.get("news", []),
                       "台本": draft["script"]}, ensure_ascii=False)
    d = deepseek(checker, user, max_tokens=12000, temperature=0.2)
    fixed = d.get("revised_script") or draft["script"]
    if isinstance(fixed, list):
        fixed = "\n\n".join(fixed)
    # 直した結果が極端に短いときは失敗とみなして元を使う
    if len(fixed) < len(draft["script"]) * 0.6:
        log("WARN: 事実チェック後の台本が短すぎるため元の台本を使います")
        fixed = draft["script"]
    log(f"事実チェック: {len(draft['script'])}字 → {len(fixed)}字")
    draft["script"] = fixed
    draft["fact_notes"] = d.get("issues", [])
    return draft


# ---------------------------------------------------------------- 読み上げ
def vv_post(path, params=None, body=None, raw=False):
    url = VV + path + ("?" + urllib.parse.urlencode(params) if params else "")
    data = json.dumps(body).encode() if body is not None else b""
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read() if raw else json.load(r)


def install_user_dict():
    path = CFG / "reading_dict.tsv"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        word, yomi = line.split("\t")[:2]
        try:
            vv_post("/user_dict_word", {"surface": word, "pronunciation": yomi, "accent_type": 1})
        except Exception as e:  # noqa: BLE001
            log("dict add failed:", word, e)


def clean_for_tts(text):
    text = re.sub(r"[#*_`>\[\]]", "", text)
    text = text.replace("（", "、").replace("）", "、").replace("(", "、").replace(")", "、")
    return text


def split_chunks(text, max_len=120):
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    for p in paras:
        sents = re.split(r"(?<=[。！？!?])", p)
        buf = ""
        for s in sents:
            if len(buf) + len(s) > max_len and buf:
                yield buf, False
                buf = ""
            buf += s
        if buf:
            yield buf, True  # 段落の終わり


def synthesize(script, wav_path):
    v = SETTINGS["voice"]
    tmp = wav_path.parent / (wav_path.stem + "_parts")
    tmp.mkdir(exist_ok=True)
    parts = []
    for i, (chunk, para_end) in enumerate(split_chunks(clean_for_tts(script))):
        q = vv_post("/audio_query", {"text": chunk, "speaker": v["speaker_id"]})
        q["speedScale"] = v["speed"]
        q["pitchScale"] = v.get("pitch", 0.0)
        q["intonationScale"] = v.get("intonation", 1.0)
        q["postPhonemeLength"] = 0.6 if para_end else 0.25
        q["outputSamplingRate"] = 24000
        wav = vv_post("/synthesis", {"speaker": v["speaker_id"]}, body=q, raw=True)
        p = tmp / f"{i:04d}.wav"
        p.write_bytes(wav)
        parts.append(p)
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(wav_path)], check=True)
    for p in parts:
        p.unlink()
    lst.unlink()
    tmp.rmdir()


def pick_bgm(seed):
    files = sorted([*ROOT.glob("assets/bgm/*.mp3"), *ROOT.glob("assets/bgm/*.wav")])
    user = [f for f in files if not f.name.startswith("loop_")]
    pool = user or files
    return random.Random(seed).choice(pool)


def mix(voice_wav, bgm, out_mp3, title):
    b = SETTINGS["bgm"]
    intro = b["intro_sec"]
    dur = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(voice_wav)]).decode())
    total = dur + intro + b["outro_sec"]
    # BGM：冒頭は大きめ→声が始まる前に下げる→最後に少し上げてフェードアウト
    vol = (f"volume='if(lt(t,{intro - 1}),{b['intro_volume']},"
           f"if(lt(t,{intro}),{b['intro_volume']}-({b['intro_volume']}-{b['under_voice_volume']})*(t-{intro - 1}),"
           f"if(lt(t,{intro + dur}),{b['under_voice_volume']},{b['intro_volume']})))':eval=frame")
    fc = (f"[1:a]aloop=loop=-1:size=2e9,atrim=0:{total:.2f},{vol},"
          f"afade=t=out:st={total - 4:.2f}:d=4[bg];"
          f"[0:a]adelay={int(intro * 1000)}|{int(intro * 1000)},apad=whole_dur={total:.2f}[vo];"
          f"[vo][bg]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[out]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(voice_wav), "-i", str(bgm),
                    "-filter_complex", fc, "-map", "[out]", "-ac", "1", "-ar", "44100",
                    "-b:a", SETTINGS["mp3_bitrate"], "-id3v2_version", "3",
                    "-metadata", f"title={title}", "-metadata", f"artist={SETTINGS['show_title']}",
                    str(out_mp3)], check=True)
    return total


# ---------------------------------------------------------------- RSS
def build_feed(state):
    base = os.environ.get("FEED_BASE_URL", SETTINGS.get("feed_base_url", "")).rstrip("/").lower()
    s = SETTINGS
    items = []
    for e in reversed(state["episodes"][-300:]):
        notes = html.escape(e["summary"] + "\n\n" + s["credit"])
        items.append(f"""
  <item>
    <title>{html.escape(e['title'])}</title>
    <description>{notes}</description>
    <enclosure url="{html.escape(e['url'])}" length="{e['bytes']}" type="audio/mpeg"/>
    <guid isPermaLink="false">{e['guid']}</guid>
    <pubDate>{e['pubdate']}</pubDate>
    <itunes:duration>{int(e['duration'])}</itunes:duration>
  </item>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel>
  <title>{html.escape(s['show_title'])}</title>
  <link>{base}/</link>
  <language>ja</language>
  <description>{html.escape(s['show_description'] + ' ' + s['credit'])}</description>
  <itunes:author>{html.escape(s['show_title'])}</itunes:author>
  <itunes:image href="{base}/cover.png"/>
  <itunes:explicit>false</itunes:explicit>
  <itunes:block>Yes</itunes:block>{''.join(items)}
</channel>
</rss>
"""
    (ROOT / "docs" / "feed.xml").write_text(feed, encoding="utf-8")


# ---------------------------------------------------------------- main
def main():
    OUT.mkdir(exist_ok=True)
    state = load_state()
    today = dt.datetime.now(JST)
    tag = os.environ.get("TARGET_DATE") or today.strftime("%Y-%m-%d")  # 前倒し作成用（配信時刻は今のまま）
    mix_conf = SETTINGS["daily_mix"]  # 例 {"basic": 3, "case": 1, "news": 1}
    slots = [k for k in ("basic", "case", "news") for _ in range(mix_conf.get(k, 0))]
    slots = slots[:int(os.environ.get("EPISODES", len(slots)))]
    taken, rest = take_from_queue(slots, today)
    plan = []
    for f, d in taken:
        plan.append({"kind": d["kind"], "section": d.get("section", ""), "topic": d["topic"],
                     "news": [{"title": t} for t in d.get("used_news", [])], "queued": (f, d)})
        key = {"basic": "basic_index", "case": "case_index"}.get(d["kind"])
        if key:
            state[key] += 1
    if rest:
        plan += plan_today(state, {k: rest.count(k) for k in set(rest)})
    log("今日の計画:", [(p["kind"], p["topic"], "在庫" if "queued" in p else "DeepSeek") for p in plan])
    if os.environ.get("DRY_RUN_SCRIPT") != "1":
        install_user_dict()
    rel = os.environ.get("RELEASE_BASE_URL", "").rstrip("/")
    made = []
    # 同じ日に2回目の実行があっても、ファイル名・IDが重ならないよう続き番号にする
    start = sum(1 for e in state["episodes"] if e["guid"].startswith(tag + "-"))
    for i, ep in enumerate(plan, 1):
        log(f"--- {i}/{len(plan)} {ep['topic']}")
        queued = ep.pop("queued", None)
        if queued:  # 書き手が事実確認まで済ませた台本はそのまま使う
            draft = {k: queued[1].get(k, "") for k in ("title", "summary", "script")}
            draft["concepts"] = queued[1].get("concepts", [])
        else:
            draft = fact_check(ep, write_script(ep, state))
        stem = f"{tag}-{start + i}"
        (OUT / f"{stem}.json").write_text(json.dumps({**draft, "plan": ep}, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
        if os.environ.get("DRY_RUN_SCRIPT") == "1":
            continue
        wav = OUT / f"{stem}.wav"
        synthesize(draft["script"], wav)
        mp3 = OUT / f"{stem}.mp3"
        total = mix(wav, pick_bgm(stem), mp3, draft["title"])
        wav.unlink()
        if queued:
            queued[0].unlink()
        if ep["kind"] == "news":
            state["used_news"] = (state["used_news"] + [n["title"] for n in ep["news"]])[-300:]
        state.setdefault("learned", []).extend({"concept": c, "ep": stem} for c in draft.get("concepts", []))
        state["learned"] = state["learned"][-600:]
        label = {"basic": "本編", "case": "事例", "news": "ニュース"}[ep["kind"]]
        made.append({
            "title": f"【{label}】{draft['title']}",
            "summary": draft["summary"],
            "url": f"{rel}/{tag}/{stem}.mp3",
            "bytes": mp3.stat().st_size,
            "guid": stem,
            "pubdate": email.utils.format_datetime(today + dt.timedelta(minutes=start + i)),
            "duration": total,
        })
    state["episodes"] += made
    if made and os.environ.get("AUTO_RUN") == "1":
        state["last_auto_run"] = today.strftime("%Y-%m-%d")  # 定期実行は1日1回まで
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    if made:
        build_feed(state)
    usd = USAGE["in"] / 1e6 * SETTINGS["price_in_per_m"] + USAGE["out"] / 1e6 * SETTINGS["price_out_per_m"]
    log(json.dumps({"episodes": len(made), "in_tokens": USAGE["in"], "out_tokens": USAGE["out"],
                    "usd_estimate": round(usd, 3)}, ensure_ascii=False))
    # ワークフローがリリースに使う
    (OUT / "TAG").write_text(tag)


if __name__ == "__main__":
    main()
