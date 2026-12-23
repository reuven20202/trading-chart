---
name: chart-analyst
description: One-command deep technical analysis of a stock or coin for Reuven, drawn onto his own chart site (reuven20202.github.io/trading-chart) and explained in Hebrew. Use when he says נתח X, תסתכל על X, analyze X, or asks if a stock or coin will go up or down.
---

# Chart analyst: "נתח X"

Reuven watches live charts on his own site, **https://reuven20202.github.io/trading-chart/** (repo `reuven20202/trading-chart`, GitHub Pages). It shows live candles (Binance for crypto, Twelve Data for stocks with his key stored in his browser) and draws whatever analysis is in `analysis/<KEY>.json`: levels, trendlines, markers, a bias meter, scenarios and Hebrew sections.

When he names a symbol, you gather everything below, write the analysis, publish it to the site, and answer in chat. Reply in Hebrew, thoroughly.

## 0. Requests from the site's button
The site's "🧠 נתח עכשיו" button opens a new chat with a message like "נתח TSLA | סגנון: סווינג | ניתוח מהיר | פרסם את הניתוח לאתר שלי". Style: סווינג = swing (1d + 4h), מסחר יומי = day (1h + 15m), טווח ארוך = long (1wk + 1d). Depth: **ניתוח מהיר** = quick: only analyze.py on both timeframes, look only at the entry timeframe's PNG, plan_backtest.py for each scenario, the earnings rule, no other tools, a compact write-up whose headline starts with "⚡ ניתוח מהיר" (needs `FMP_API_KEY` only for the earnings date; skip it if you don't have the key). **ניתוח מלא** = full: the "Tools by style" table below. Always publish to the site, and keep the chat answer short (the full text is on the site).

## 1. Symbol and timeframes
- Coins: BTC, ETH, SOL… (Hebrew names are mapped too: ביטקוין, אתריום). Stocks: US tickers (TSLA, NVDA). Israeli stocks: `TEVA.TA` (the site can't show those live, but analysis works).
- Default: run **1d** (big picture) and **4h** (entries). Day trade: **1h + 15m**. Use any timeframe he names (15m/1h/4h/1d/1wk).

## 2. Gather (run these in parallel where possible)
`S` = this skill's folder; `K` = the folder of the trading skills (the sibling skill folders, e.g. `crypto-regime-analyzer`, `trader-news`).

**Always**
```
python3 S/scripts/analyze.py <SYM> --tf 1d --out <work>/charts
python3 S/scripts/analyze.py <SYM> --tf 4h --out <work>/charts
```
Each prints a JSON summary (trend, EMAs, RSI, MACD, ADX, ATR, Bollinger squeeze percentile, volume, support/resistance with touch counts, trendlines, Fibonacci, candle patterns, RSI divergences, higher-timeframe trend, historical base rates, and market context) plus a PNG. Look at the PNGs with Read before writing.

`market_context` holds:
- stocks: S&P 500 and Nasdaq trend plus **IBD distribution-day count** (last 25 sessions; ≤3 normal, 4–5 caution, 6+ high), VIX, relative strength vs SPY (1m, 3m)
- crypto: BTC dominance, total market-cap change, Fear & Greed now vs a week ago, BTC trend and relative strength vs BTC for altcoins, and **funding_okx** (perpetual-swap funding now and 7-day average, annualized, open interest; positive and high = crowded longs, a squeeze risk to the downside; negative = crowded shorts)

`analyze.py` also returns:
- `extra_indicators`: Supertrend (direction, recent flip), Ichimoku (price vs cloud, tenkan/kijun), OBV trend and whether it confirms price, Stochastic RSI (pandas-ta equivalents)
- stocks: `sector` (sector ETF, its trend and strength vs SPY, the stock's strength vs its sector) and `earnings` (next report date, days until, estimates, last 4 surprises; needs `FMP_API_KEY` in the environment)

**Earnings rule:** if the next report falls inside the expected holding time (swing: about 3 weeks; day trade: the same day), say so at the top, mark the bull plan as not passing ("דוח בעוד X ימים"), or shorten the plan to exit before the report.

**Crypto, also**
- Market regime: `python3 K/crypto-regime-analyzer/scripts/crypto_regime_analyzer.py --output-dir <work>/reg --cache-dir <work>/cache` (about 3–4 min; start it first, in the background). Read `crypto_regime.json`: composite score, zone, alt breadth, drawdown/volatility, momentum. Binance funding is blocked from this workspace; that component is skipped.
- Optional, for an altcoin: `coingecko-api` skill for market cap rank, volume and supply.

**Stocks, also**
- News: `python3 K/trader-news/news.py --tickers <SYM> --hours 72` (Yahoo headlines; mention what moves the stock, never as fact without the source).
- Earnings: read `data/fundamentals/<SYM>.json` in the repo clone (quarterly revenue, margins, net income, diluted EPS, year-over-year growth, TTM; from SEC EDGAR). A GitHub Actions workflow ("SEC fundamentals") refreshes it Sun–Thu for the watchlist and every analyzed stock, with the SEC User-Agent kept as a GitHub secret. For a stock that has no file yet: `gh api -X POST repos/reuven20202/trading-chart/actions/workflows/fundamentals.yml/dispatches -f ref=main -f inputs[symbols]=<SYM>`, wait about a minute, `git pull`, then read it. ETFs and foreign companies have no SEC file; say so. Never put a personal email in a command or file.
- FMP skills (need `FMP_API_KEY`, from the scheduled task's prompt or the chat; never write the key into the repo, a file you publish, or a message): `market-top-detector` (market top risk 0-100), `ftd-detector` (follow-through day / rally attempt state), `vcp-screener` in single-ticker historical mode for the symbol, and `canslim-screener` for the symbol's growth score. Read each skill's SKILL.md for its command line. Fold their results into the מצב השוק and מגמה sections. Without a key, `analyze.py` still covers distribution days and trend context.

**After you choose each scenario's numbers (always, quick and full):** run
`python3 S/scripts/plan_backtest.py <SYM> --tf <entry_tf> --entry E --stop S --target T1 --op above|below`.
It replays the same plan shape (risk in ATR units, same reward:risk) on every past 20-bar breakout/breakdown of this symbol: signals, win %, stop %, average R, and the break-even win rate. Put it in הסתברות היסטורית. If average R is negative over 15+ signals, say the setup has not paid on this symbol, lower the bias strength, or move the stop/target and test again.

**Full depth, also:**
- Insiders (stocks): `insiders` in `data/fundamentals/<SYM>.json` (open-market buys and sells of the last 90 days from Form 4). Buys by several insiders are a real positive; sales alone mean little (often planned or for taxes).
- `breakout-trade-planner`: when vcp-screener finds a valid VCP for the stock, feed its JSON to this skill (read its SKILL.md for the command) and use its pivot, stop and worst-case risk for the bull scenario.
- `trader-timemachine`: only for STYLE day (intraday plans); run it on the bull plan and report the odds of target before stop by the close.
- `exposure-coach` (once per daily run, not per symbol): feed it the market-top, FTD and regime outputs you already have; use its exposure ceiling and "new entries allowed / cash priority" verdict in מצב השוק.
- `signal-postmortem` (Sunday daily run only, once monitor/journal.json has 10+ closed trades): turn the closed trades into its signal records and summarize what fails most (market state, setup, stop distance) in one line of the summary to Reuven.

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

Holding time for the earnings rule: day = the same session, swing = about 3 weeks, long = the whole plan. For long, set entry_tf "1d" (alerts don't watch weekly candles).

**Discipline:** the break after `max_consecutive_losses` losses in a row or `max_weekly_loss_usd` (rules.json) is decided only by the site's "enter or not" card, from the trades he really took (deleted trades don't count). monitor/journal.json holds every plan, so never state from it that he is in a break; tell him to check the card.

**When he has a concrete trade idea** (entry, stop, target): run `trader-timemachine` for the odds of target vs. stop, and `position-sizer` for the size on his $1,000 demo account with his risk rules.

## 3. Write the analysis (Hebrew)
Build `<work>/<KEY>_text.json` in the format `publish.py` documents:
- `bias` bullish/bearish/neutral, `bias_strength` 0–100, `score` 0–100 (0 very bearish, 50 neutral, 100 very bullish)
- `headline`: one or two sentences, the bottom line
- `scenarios`: bull and bear, each with trigger (a close above/below a level on a stated timeframe), targets (numbers), invalidation, one line of context. **Every scenario must also carry the machine fields** the site and the Telegram alerts use:
  `"entry": <price>, "entry_op": "above"|"below", "entry_tf": "4h"|"1d"|"1h", "stop": <price>, "targets": [<numbers, nearest first>]`
  Bull = long plan: `entry_op` "above", stop below entry, targets above. Bear = exit warning for longs: `entry_op` "below", `stop` = the price that cancels it, targets below. Pick `entry_tf` to match the trigger text (daily close → "1d").
- `sections` (use `items` lists): מגמה (both timeframes), מומנטום, מצב השוק (regime / distribution days / Fear & Greed), חדשות ודוחות (stocks), הסתברות היסטורית (base rates: % up after 5 and 20 bars vs. the all-bars rate, median, 10th–90th percentile; say plainly when it's near 50% = no edge), מה לעקוב (2–3 alert levels)
- `extra_levels` for levels you see that the script missed (e.g. yearly low, a daily EMA acting as resistance); `drop_levels` for ones that are noise
- `markers` (optional) for notable bars: divergence, breakout, pattern

## 4. Publish to the site
1. Attach the repo with push access (`add_repo` owner `reuven20202`, repo `trading-chart`, access `push`) and clone it as that tool says.
2. `python3 S/scripts/publish.py --summary <work>/charts/<SYM>_4h.json --extra-summary <work>/charts/<SYM>_1d.json --text <work>/<KEY>_text.json --repo <clone> --push`
   (use the entry timeframe's summary as `--summary`; its levels are the closest ones.)
3. The site picks it up within about a minute (GitHub Pages build); the page also refreshes analyses every 5 minutes.
4. Alerts: the repo's GitHub Actions workflow `Trade alerts` (monitor/monitor.py, every 15 min) reads every analysis and sends Telegram messages to Reuven: near the trigger, trigger fired on a candle close, targets reached, stop hit, scenario cancelled. Publishing a new analysis for a symbol replaces its old alerts. The site's "תוכנית עסקה" box computes size from his risk settings (default: $1,000 account, 2% risk, stock commission $0.01/share, min $1.50 per order after 10 free orders, minimum 2R).
5. Track record: every triggered scenario is scored automatically (first target before stop = win, stop first = -1R) into monitor/journal.json and shown at https://reuven20202.github.io/trading-chart/scorecard.html. When he asks how accurate the analyses are, read that file and answer from it.
6. Before answering, check whether the bull plan passes his rules (risk incl. commissions ≤ his risk, R:R ≥ 2 to the first or second target) and say so plainly.

## 5. Answer in chat
Send the PNG(s) with SendUserFile, then the analysis in Hebrew: the bottom line, trend, key levels, momentum, market state, scenarios with triggers/targets/invalidation, historical odds, what to watch. End by saying it's on the site: `https://reuven20202.github.io/trading-chart/#<KEY>`.

## Honesty rules
- Never say it **will** go up or down. Give a bias, the conditions that confirm or cancel it, and the historical odds.
- Don't tell him to buy or sell with real money or what size to take; that's personalized investment advice. Scenarios, levels and demo-account practice are fine. If he asks "should I buy", give the analysis and say the decision is his.
- Stock data from Yahoo is ~15 min delayed; say the analysis is as of the last bar's time.
- If a source fails (blocked, rate-limited), say which part is missing rather than guessing.
