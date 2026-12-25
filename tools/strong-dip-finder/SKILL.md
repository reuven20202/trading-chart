---
name: strong-dip-finder
description: "Finds the setup with the highest tested success rate for Reuven: a sharp short dip in a strong uptrend (S&P 500 stocks and coins, daily candles), with limit price, stop, size and when to sell. Use when he asks what to trade today, wants a higher success rate, says סריקת ירידות or יש עסקה היום, or asks whether to sell such a trade."
---

# Strong dip finder

One rule, tested on 22 years of prices: success about 67%, against 40% (target twice the risk) to 53% (target equal to the risk) for the breakouts his chart site plans, with a higher average a trade. It fires rarely, about once a month. Most days the right answer is "אין עסקה היום". Reply in Hebrew, in plain words, step by step.

## Run
`S` = this skill's folder. Python 3 only, no packages, no key. It takes about 15 seconds.
```
python3 S/scripts/dip.py scan --free-left N      # N = commission-free actions he has left this month (default 10)
python3 S/scripts/dip.py check NVDA              # one symbol: which conditions pass, and the rule's own past on it
python3 S/scripts/dip.py exit NVDA --bought 2026-12-14 --entry 132.4 --stop 118.2
```
`scan` takes `--only stocks|coins`, `--symbols A,B`, `--account`, `--risk`, `--json`. Give `--account` and `--risk` if he told you his amounts in this chat (they are private, so they are not in the repository). Without them it uses $1,000 and $20, the numbers of the test; the site and Telegram work out his real quantity.

**When:** any time after the US close and before the next open (usually 23:05 to 16:30 Israel time). The script drops today's unfinished candle and rebuilds a candle that Yahoo publishes late; if it prints WARNING about a missing candle, say the result is a day old.

## The site does this too
His site runs this scan every day and shows it as "עסקת היום", and Telegram tells him when to buy and when to sell. The last result and the open trades are in `monitor/dip.json` of the repo reuven20202/trading-chart (public: https://raw.githubusercontent.com/reuven20202/trading-chart/main/monitor/dip.json). Read it first, so your answer matches what he sees there. It buys whole shares only; tested that way: 66% success, +$3.11 a trade, 196 trades.

## The rule (don't change it for one symbol)
1. Stocks only: the S&P 500 is above its 200-day average, and that average is rising.
2. The stock or coin closed more than 30% above its own rising 200-day average.
3. RSI(2) closed under 10: two or three hard down days.
4. Buy only in the next session, with a limit order 1 ATR under that close. Not filled that day: cancel, no chasing.
5. Stop: 2.5 ATR under the buy price, entered as a standing order right after the buy.
6. Sell at the first open after a daily close above the 5-day average, or after 10 sessions. No fixed target.

Limits that were part of the test: at most 3 open trades, 5 buys a month, no stock buys or sells on a Friday (the script marks this), $20 risk a trade.

## How to answer
**No setup:** say so in the first line, with the one reason (usually "S&P 500 מתחת לממוצע 200" or "אין ירידה חדה במניה חזקה"). Name up to 3 from "strong but no dip yet" as ones to watch. Don't offer a weaker trade instead.

**A setup:** before showing it,
1. look up why it fell (trader-news or a web search) and when its next report is. A report within 10 sessions, a takeover, fraud or a trading halt: say so first. The test did not filter these.
2. give one trade at a time, as numbered steps: symbol, limit price, the one day it is valid, stop, amount in dollars and units, loss at the stop, when to sell. If his app does not take fractions, use the whole-shares figure; 0 means the stock is too expensive for this risk, so skip it.
3. ask him to tell you if it was filled, at what price, and remind him to enter the stop.

**An open trade:** run `exit` and answer with one word first: להחזיק or למכור, then why.

**No free actions left** (`--free-left` under 2): it depends on his risk. The average is about 0.16 of the risk, and the $3 commission comes off it: at $20 a trade nothing is left, so it is better to wait for next month; from about $33 a trade it stays worth it (at $40: 63% success and about +$3 a trade in the test). The site and Telegram already decide this by his settings.

## What to say about the success rate
- A random S&P 500 stock bought on the same days with the same orders also succeeded 66% of the time, but earned less than half (+$1.7 against +$3.7). So the percentage comes from the kind of orders, and the advantage of the rule is in the average. Say so if he compares percentages.
- "בבדיקה על 22 שנה, 67% מהעסקאות הסתיימו ברווח" together with the average (+$3.6 at $20 risk) and how rare it is. Never the percentage alone, never as a promise.
- It does not beat holding an index fund. If he asks about total profit, say it plainly (see references/evidence.md).
- `check` shows the rule's past on one symbol. Under 30 trades means nothing by itself; don't pick symbols by it.
- Track his own results from the first trade. Judge after 20 to 30, and until then treat it as practice on the demo account.

## If he wants to day trade a coin
First tell him the tested numbers: breakouts on hourly BTC candles succeeded 46% of the time and lost $3.1 a trade after fees; on 15 minutes, 41%. The fee is the reason: on short candles it eats about 40% of the risk. Daily candles lost less, but were not better than a random coin. Then help with what he decides.

## Don't
- Don't publish this as a regular bull scenario with chart-analyst: the site finds and follows these trades by itself.
- Don't loosen a condition to get a signal. A new idea goes through backtest-expert first.
- Never place an order, never promise a result, never say how much of his own money to invest. This is a tested rule for practice, not investment advice.

Numbers, periods, and weak points: `references/evidence.md`.
