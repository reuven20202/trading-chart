---
name: chart-analyst
description: One-command deep technical analysis of a stock or coin for Reuven, drawn onto his own chart site (reuven20202.github.io/trading-chart) and explained in Hebrew. Use when he says נתח X, תסתכל על X, analyze X, or asks if a stock or coin will go up or down.
---

# Chart analyst: "נתח X"

This file and the scripts next to it are the current version. The installed chart-analyst skill only points here, so a change is made once, in this repo.

Reuven watches live charts on his own site, **https://reuven20202.github.io/trading-chart/** (repo `reuven20202/trading-chart`, GitHub Pages). It shows live candles (Binance for crypto, Twelve Data for stocks with his key stored in his browser) and draws whatever analysis is in `analysis/<KEY>.json`: levels, trendlines, markers, a bias meter, scenarios and Hebrew sections.

When he names a symbol, you gather everything below, write the analysis, publish it to the site, and answer in chat. Reply in Hebrew, thoroughly.

## What gets approved (read this before choosing a plan)
`rules.json` has two tables: `tested`, what each kind of trade did in the past after costs, and `random`, what a random stock or coin bought on the same days with the same orders did. With `only_tested_winners` on, the site's answer card and Telegram say "enter" only for a kind that made money **and** did better than the random one, whatever the chart looks like. Since 25 Dec 2026 that leaves one kind:
- **A sharp dip in a strong uptrend** (tools/strong-dip-finder): 66% success in stocks, and twice the average of a random stock. `monitor/dips.py` looks for it every day and shows it on the site as "עסקת היום". Don't write it as a scenario.
- **Breakouts, on every candle size, are never approved.** On 15m, 1h and 4h they lost money. On daily candles they were not better than a random stock: 39% against 40% in the S&P 500, 37% against 38% in other stocks (where they also lost), 36% against 37% in coins.
- **So every plan you write is for learning.** Levels, trend, scenarios and exit warnings stay as they are, but the site shows "ללימוד בלבד" for the bull plan and Telegram never says "enter" for it. Say this in one short sentence, and never write that the site approves the plan or that this kind made money.
- **Company reports:** before every "enter", the alerts and the site look at the next report date and the latest headlines (`monitor/events.py`, `monitor/events.json`). Swing: no entry when the next report is within 14 days (`report_days_swing` in rules.json). Day: no entry on the day of the report. Long: only a warning, because there is always a report ahead. (This part decides something only if breakouts are approved again.) A dip trade ("עסקת היום"): only a warning, because in the test those trades did not do worse. Once a report is out, a plan from before it needs a new analysis. A swing trade that is still open is sold on the last trading day before the report day: Telegram says 🔔 and the trade is scored at that price. So a swing plan never stays in through a report, say this when a report falls inside its holding time. In a long-term or a dip trade Telegram only sends a 📅 reminder.

So:
- **swing and long:** the bull scenario's `entry_tf` is `"1d"`: a daily close above the level. 4h is for reading the chart, not for the entry.
- **day:** publish the levels, the exit warning and a 15m or 1h plan if he asked for one, and say in the first lines that this kind lost money in the test, with the number from the table.
- Never call a plan good because its shape looks good. If he asks what has the best chance today, use the strong-dip-finder skill, or read `monitor/dip.json`.

## 0. Requests from the site's button
The site's "נתח עכשיו" button opens a new chat with a message like "נתח TSLA | סגנון: סווינג | ניתוח מהיר | פרסם את הניתוח לאתר שלי". Style: סווינג = swing (1d + 4h), מסחר יומי = day (1h + 15m), טווח ארוך = long (1wk + 1d). Depth: **ניתוח מהיר** = quick: only analyze.py on both timeframes, look only at the entry timeframe's PNG, plan_backtest.py for each scenario, the earnings rule, no other tools, a compact write-up whose headline starts with "⚡ ניתוח מהיר" (no `FMP_API_KEY`? take the report date from `monitor/events.py`, see the earnings rule). **ניתוח מלא** = full: the "Tools by style" table below. Always publish to the site, and keep the chat answer short (the full text is on the site).

## 1. Symbol and timeframes
- Coins: BTC, ETH, SOL… (Hebrew names are mapped too: ביטקוין, אתריום). Stocks: US tickers (TSLA, NVDA). Israeli stocks: `TEVA.TA` (the site can't show those live, but analysis works).
- Default: run **1d** (big picture) and **4h** (entries). Day trade: **1h + 15m**. Use any timeframe he names (15m/1h/4h/1d/1wk).

## 2. Gather (run these in parallel where possible)
`S` = the folder of this file (`tools/chart-analyst` in the repo clone); `K` = the folder of the trading skills (the sibling skill folders, e.g. `crypto-regime-analyzer`, `trader-news`).

**Always**
```
python3 S/analyze.py <SYM> --tf 1d --out <work>/charts
python3 S/analyze.py <SYM> --tf 4h --out <work>/charts
```
Each prints a JSON summary (trend, EMAs, RSI, MACD, ADX, ATR, Bollinger squeeze percentile, volume, support/resistance with touch counts, trendlines, Fibonacci, candle patterns, RSI divergences, higher-timeframe trend, historical base rates, and market context) plus a PNG. Look at the PNGs with Read before writing.

`market_context` holds:
- stocks: S&P 500 and Nasdaq trend plus **IBD distribution-day count** (last 25 sessions; ≤3 normal, 4–5 caution, 6+ high), VIX, relative strength vs SPY (1m, 3m)
- crypto: BTC dominance, total market-cap change, Fear & Greed now vs a week ago, BTC trend and relative strength vs BTC for altcoins, and **funding_okx** (perpetual-swap funding now and 7-day average, annualized, open interest; positive and high = crowded longs, a squeeze risk to the downside; negative = crowded shorts)

`last_bar_finished: false` means the last candle is still forming. Its close is not a close yet: never write "נסגר מעל" about it. Volume and candle shapes in the JSON already come from the last finished candle. A finished day that Yahoo publishes late is rebuilt from hourly candles by the script.

`analyze.py` also returns:
- `extra_indicators`: Supertrend (direction, recent flip), Ichimoku (price vs cloud, tenkan/kijun), OBV trend and whether it confirms price, Stochastic RSI (pandas-ta equivalents)
- stocks: `sector` (sector ETF, its trend and strength vs SPY, the stock's strength vs its sector) and `earnings` (next report date, days until, estimates, last 4 surprises; needs `FMP_API_KEY` in the environment)

**Earnings rule:** always give the next report date. Without the key: `python3 <repo clone>/monitor/events.py <SYM>` prints the next report (`next`, a unix time; `sure: false` = an estimate) and the latest headlines, from Yahoo. Swing with a report in the next 14 days, or a day trade on the day of the report: say so at the top and mark the bull plan as not passing ("דוח בעוד X ימים"), because the site won't approve it. Swing with a report later inside the holding time (about 3 weeks): say that if the trade is still open it is sold the day before. Long: a warning with the date.

**Crypto, also**
- Market regime: `python3 K/crypto-regime-analyzer/scripts/crypto_regime_analyzer.py --output-dir <work>/reg --cache-dir <work>/cache` (about 3–4 min; start it first, in the background). Read `crypto_regime.json`: composite score, zone, alt breadth, drawdown/volatility, momentum. Binance funding is blocked from this workspace; that component is skipped.
- Optional, for an altcoin: `coingecko-api` skill for market cap rank, volume and supply.

**Stocks, also**
- News: `python3 K/trader-news/news.py --tickers <SYM> --hours 72` (Yahoo headlines; mention what moves the stock, never as fact without the source).
- Earnings: read `data/fundamentals/<SYM>.json` in the repo clone (quarterly revenue, margins, net income, diluted EPS, year-over-year growth, TTM; from SEC EDGAR). A GitHub Actions workflow ("SEC fundamentals") refreshes it Sun–Thu for the watchlist and every analyzed stock, with the SEC User-Agent kept as a GitHub secret. For a stock that has no file yet: `gh api -X POST repos/reuven20202/trading-chart/actions/workflows/fundamentals.yml/dispatches -f ref=main -f inputs[symbols]=<SYM>`, wait about a minute, `git pull`, then read it. ETFs and foreign companies have no SEC file; say so. Never put a personal email in a command or file.
- FMP skills (need `FMP_API_KEY`, from the scheduled task's prompt or the chat; never write the key into the repo, a file you publish, or a message): `market-top-detector` (market top risk 0-100), `ftd-detector` (follow-through day / rally attempt state), `vcp-screener` in single-ticker historical mode for the symbol, and `canslim-screener` for the symbol's growth score. Read each skill's SKILL.md for its command line. Fold their results into the מצב השוק and מגמה sections. Without a key, `analyze.py` still covers distribution days and trend context.

**After you choose each scenario's numbers (always, quick and full):** run
`python3 S/plan_backtest.py <SYM> --tf <entry_tf> --entry E --stop S --target T1 --op above|below`.
It replays the same plan shape (risk in ATR units, same reward:risk) on every past 20-bar breakout/breakdown of this symbol: signals, win %, stop %, average R, the break-even win rate, and `money`: success and average dollars a trade after commissions, for a risk of $20 (`he_pays_now` says which line fits him today). A dollar average is always written with that risk ("‎+$1.97 לעסקה בסיכון של $20"). His own amounts are private: they are not in this repository, and never go into a published text. Give the number of the target he would really hold to: the first of the first two targets with a reward of 2 or more for each dollar of risk. Put success **together with** the average in dollars and the number of signals in הסתברות היסטורית, never the percentage alone. Under 30 signals: say it is too few to mean anything. A negative average: say the setup has not paid on this symbol, and lower the bias strength.
**He may decide to enter a plan for learning anyway, so he always gets its success rate.** `publish.py` measures the bull plan by itself and writes it into the scenario (`past`); the site's card and the Telegram message show it. If it prints a WARNING that the rate is missing, publish again. Use the same target in your text, or he sees two different numbers. `same_plan_everywhere_pct` (daily plans) is the success of the same stop and target in all S&P 500 stocks, or in 14 coins. Write it next to the symbol's own number and say that it is the better guess for the next trade: in the test, stocks whose own past looked good did no better afterwards (evidence.md).
Run it once per plan. **Don't move the stop or the target and test again until it looks good**: that only fits the plan to the past, and it is the usual reason a plan that "worked" stops working. Place the stop and the targets by the chart (levels, ATR), and report whatever comes out.

**Full depth, also:**
- Insiders (stocks): `insiders` in `data/fundamentals/<SYM>.json` (open-market buys and sells of the last 90 days from Form 4). Buys by several insiders are a real positive; sales alone mean little (often planned or for taxes).
- `breakout-trade-planner`: when vcp-screener finds a valid VCP for the stock, feed its JSON to this skill (read its SKILL.md for the command) and use its pivot, stop and worst-case risk for the bull scenario.
- `trader-timemachine`: only for STYLE day (intraday plans); run it on the bull plan and report the odds of target before stop by the close.
- `exposure-coach` (once per daily run, not per symbol): feed it the market-top, FTD and regime outputs you already have; use its exposure ceiling and "new entries allowed / cash priority" verdict in מצב השוק.
- `signal-postmortem` (Sunday daily run only, once monitor/journal.json has 10+ closed trades with `ok: true`): turn the closed trades into its signal records and summarize what fails most (market state, setup, stop distance) in one line of the summary to Reuven.

**Tools by style (full depth).** Run what fits the holding time, and skip the rest: it costs usage and adds nothing.

| Tool | Day (1h + 15m) | Swing (1d + 4h) | Long (1wk + 1d) |
|---|---|---|---|
| analyze.py both timeframes, PNGs, plan_backtest.py, earnings rule | yes | yes | yes |
| market state: ftd-detector, market-top-detector, exposure-coach | yes | yes | yes |
| trader-news (72h) | yes | yes | yes |
| trader-entry `entry.py check SYM` (15-min opening range; US session only, otherwise say it isn't open) | yes | no | no |
| trader-timemachine on the bull plan (odds of target before stop by the close) | yes | no | no |
| vcp-screener `--history --ticker SYM`, breakout-trade-planner if a VCP is found | no | yes | yes |
| canslim-screener `screen_canslim.py --universe SYM` (stocks) | no | yes | yes, weigh it heavily |
| SEC fundamentals + insiders (data/fundamentals) | no | yes | yes, weigh it heavily |
| crypto-regime-analyzer (crypto) | yes | yes | yes |

For long, set entry_tf "1d" (alerts don't watch weekly candles).

**Discipline:** the break after `max_consecutive_losses` losses in a row (rules.json) or the weekly loss limit in his settings is decided only by the site's "enter or not" card, from the trades he really took (deleted trades don't count). monitor/journal.json holds every plan, so never state from it that he is in a break; tell him to check the card.

**When he has a concrete trade idea** (entry, stop, target): run `trader-timemachine` for the odds of target vs. stop, and `position-sizer` for the size, with the account and the risk he tells you in the chat.

## 3. Write the analysis (Hebrew)
Build `<work>/<KEY>_text.json` in the format `publish.py` documents:
- `bias` bullish/bearish/neutral, `bias_strength` 0–100, `score` 0–100 (0 very bearish, 50 neutral, 100 very bullish)
- `headline`: the site shows its first sentence in bold and the rest as normal text. First sentence: the bottom line in up to 15 plain words, no indicator names. Then one or two short sentences. Style and depth tags ("⚡ ניתוח מהיר | סווינג |") may come before it; the site moves them to a small line.
- `style`: "swing", "day" or "long". It decides what a coming company report does to the plan (see "What gets approved").
- `scenarios`: bull and bear, each with trigger (a close above/below a level on a stated timeframe), targets (numbers), invalidation, one line of context. **Every scenario must also carry the machine fields** the site and the Telegram alerts use:
  `"entry": <price>, "entry_op": "above"|"below", "entry_tf": "4h"|"1d"|"1h", "stop": <price>, "targets": [<numbers, nearest first>]`
  Bull = long plan: `entry_op` "above", stop below entry, targets above. Bear = exit warning for longs: `entry_op` "below", `stop` = the price that cancels it, targets below. Pick `entry_tf` to match the trigger text (daily close → "1d"; bull plans in swing and long are always "1d").
  Targets: the first one is at least as far from the entry as the stop, and one of the first two gives a reward of 2 or more for each dollar of risk after commissions. A closer level goes into `extra_levels`, not into the targets: a target the commission eats is not a success. An approved trade is held to that target or to the stop, because moving the stop to the entry or selling at the first level did worse in the test.
- **Nothing about his account in the published text:** no account size, number of shares, commission or "passes / doesn't pass your rules". The site's card works these out live from his settings, and a published text is wrong the moment he changes them. Give the plan itself: risk per share, and reward:risk to each target before commissions.
- `sections` (use `items` lists): מגמה (both timeframes), מומנטום, מצב השוק (regime / distribution days / Fear & Greed), חדשות ודוחות (stocks), הסתברות היסטורית (base rates: % up after 5 and 20 bars vs. the all-bars rate, median, 10th–90th percentile; say plainly when it's near 50% = no edge), מה לעקוב (2–3 alert levels)
- `extra_levels` for levels you see that the script missed (e.g. yearly low, a daily EMA acting as resistance); `drop_levels` for ones that are noise
- `markers` (optional) for notable bars: divergence, breakout, pattern

## 4. Publish to the site
1. Attach the repo with push access (`add_repo` owner `reuven20202`, repo `trading-chart`, access `push`) and clone it as that tool says.
2. `python3 S/publish.py --summary <work>/charts/<SYM>_4h.json --extra-summary <work>/charts/<SYM>_1d.json --text <work>/<KEY>_text.json --repo <clone> --push`
   (use the entry timeframe's summary as `--summary`; its levels are the closest ones.)
3. The site picks it up within about a minute (GitHub Pages build); the page also refreshes analyses every 5 minutes.
4. Alerts: the repo's GitHub Actions workflow `Trade alerts` (monitor/monitor.py, every 15 min) reads every analysis and sends Telegram messages to Reuven: trigger fired on a candle close (🟡 "ללימוד בלבד", because no kind of breakout is approved now, with the plan's own success rate, stop and target), and the exit warning. He may enter such a plan anyway, so from its trigger on he is also told when it reaches the stop or the target ("אם נכנסת"), and before a company report in a swing plan. Publishing a new analysis for a symbol replaces its old alerts, and after 14 days (daily candles; 5 days for 4h, one day for 15m and 1h) they end by themselves. The site's card and "תוכנית עסקה" box compute size from his settings. When he saves them, the site starts `sync-rules.yml`: the commissions go into `rules.json`, and his amounts (account, risk, weekly limit) only encrypted into `monitor/settings.json`, because this repository is public. Never write his amounts, quantities or dollars into any file, commit or log here.
5. Track record: monitor/journal.json, shown at https://reuven20202.github.io/trading-chart/scorecard.html. Success = money left after commissions, at the approved target or the stop. Only rows with `ok: true` count (trades he was told to enter); the site also counts trades he recorded himself, which this file doesn't have. The file has R (the result against the planned loss), not dollars. When he asks how accurate the analyses are, give success, the average in R and the number of trades together, and say when there are under 30.
6. In the chat answer say plainly that the plan is for learning, and that what the site approves is "עסקת היום".

## 5. Answer in chat
Send the PNG(s) with SendUserFile, then the analysis in Hebrew: the bottom line, trend, key levels, momentum, market state, scenarios with triggers/targets/invalidation, historical odds, what to watch. End by saying it's on the site: `https://reuven20202.github.io/trading-chart/#<KEY>`.

## Honesty rules
- Never say it **will** go up or down. Give a bias, the conditions that confirm or cancel it, and the historical odds.
- Don't tell him to buy or sell with real money or what size to take; that's personalized investment advice. Scenarios, levels and demo-account practice are fine. If he asks "should I buy", give the analysis and say the decision is his.
- Stock data from Yahoo is ~15 min delayed; say the analysis is as of the last bar's time.
- If a source fails (blocked, rate-limited), say which part is missing rather than guessing.
