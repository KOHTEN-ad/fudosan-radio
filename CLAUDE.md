# 不動産ラジオ：Claude が台本を書くときの手順

持ち主から「Claudeで台本を作って」「在庫を作って」と頼まれたら、DeepSeek の代わりに自分で書く。
何本（何日分）か指定がなければ、1日分（本編3・事例1）。

1. `git pull`。実行中の daily-episodes がないか確認する（あれば終わるまで待つ。同じテーマが二重になるため）。
2. `python3 src/handoff.py next <本編の数> <事例の数>` でテーマと前提を確認する。
3. `prompts/style_guide.md` と `prompts/writer.md` を読み、1本ずつ JSON にして書く（形式は `src/handoff.py` の冒頭）。
   サブエージェントは使わず直接書く（トークン節約）。
4. 事実確認は `prompts/fact_checker.md` の観点で自分で行う。数字・固有名詞に自信がなければ検索するか、ぼかす。
5. `python3 src/handoff.py add <files>` → `queue/` だけをコミットして main に push。`state.json` は触らない。
6. これだけで毎朝の実行が在庫を先に使う。すぐ配信したいと言われたら、workflow `daily-episodes` を
   手動実行する（`date` 空欄で、まだ配信していない次の日付になる）。定期実行は1日1回、次の日付を作るので、
   先取りした分はそのまま先行し続ける。

- ニュースの回は、書いてから2日で在庫から捨てられる。頼まれたときだけ、検索した記事を材料に書き、
  `used_news` に見出しを入れる。材料にない事実は足さない。
- `config/settings.json` の `news_slot_from_stock` を true にすると、ニュースの在庫がない日は本編の在庫で代わり、
  在庫がある限り DeepSeek を使わない。
- 本編テーマが残り少なくなったら、`config/curriculum.md` ではなく持ち主に相談する。
