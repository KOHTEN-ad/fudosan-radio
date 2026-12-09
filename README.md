# 街を読み解く 不動産ラジオ（自分用の学習ポッドキャスト）

毎朝5時ごろ、GitHub Actions が自動で5本の音声を作り、ポッドキャストとして配信します。PCは不要です。

| 工程 | 担当 |
|---|---|
| テーマ選び | `config/curriculum.md`（基礎・1日3本）、`config/cases.md`（事例・1日1本）、Googleニュース（ニュース解説・1日1本） |
| 台本 | DeepSeek（`prompts/style_guide.md` と `prompts/writer.md` の型） |
| 事実チェック | DeepSeek（`prompts/fact_checker.md`）。直した箇所は `scripts/*.json` の `fact_notes` に残る |
| 読み上げ | VOICEVOX（青山龍星）。読み間違いは `config/reading_dict.tsv` に足す |
| BGM | `assets/bgm/`。自作ループが入っている。好きな mp3 を置くとそちらを優先 |
| 配信 | mp3 は GitHub Releases、RSS は GitHub Pages（`docs/feed.xml`） |

## 最初の設定（1回だけ）

1. このリポジトリを **Public** で作る（無料プランで Pages と Actions を無制限に使うため。APIキーは公開されない）
2. Settings → Secrets and variables → Actions → New repository secret
   - 名前 `DEEPSEEK_API_KEY`、値に DeepSeek のAPIキー
3. Settings → Pages → Source を「Deploy from a branch」、Branch を `main` / `/docs` にして保存
4. Actions タブ → daily-episodes → Run workflow（本数に `1` を入れて試運転）
5. ポッドキャストアプリに `https://<ユーザー名>.github.io/<リポジトリ名>/feed.xml` を「URLで追加」
   - iPhone：Apple Podcasts → ライブラリ → 右上「…」→ URLで番組をフォロー
   - Android：Pocket Casts や AntennaPod の「URLで追加」

## よく触る設定（`config/settings.json`）

- `daily_mix`：1日の内訳（基礎・事例・ニュース）
- `target_chars`：1本の文字数。6000字 ≒ 約15分
- `voice.speaker_id` / `voice.speed`：声と速さ
- `bgm.under_voice_volume`：声の下のBGMの大きさ

## 注意

- 台本はAIが書いています。事実チェックを挟んでいますが、数字や固有名詞は誤りが残り得ます。面接などで使う前に一次情報で確認してください。
- フィードは検索に出ない設定（`itunes:block`）ですが、URLを知っていれば誰でも聴けます。
- 音声：VOICEVOX:青山龍星
