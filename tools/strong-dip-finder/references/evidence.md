# What was tested, and what it says (23 Dec 2026)

**Data.** Yahoo daily candles, adjusted for splits and dividends. Stocks: the companies that were in the S&P 500 on each day (list: github.com/fja05680/sp500), so today's winners were not picked in hindsight. Prices exist for 57% (2006) to 99% (2026) of the members; the missing ones were mostly bought or went bust, so the early years look a little better than they were.

**Account used in the test.** $1,000, $20 risk a trade, at most 3 open trades and 5 buys a month, no buys and no sells on Fridays, 0.05% slippage a side, no commission.

| Same account, same limits | Trades | Success (money left after costs) | Average a trade |
|---|---|---|---|
| **This rule, 2005-2016** | 107 | 69% | +$3.90 |
| **This rule, 2017-2026** | 126 | 65% | +$3.28 |
| **This rule, all 22 years** | 233 | **67%** (range 60-73%) | **+$3.56** (range $1.8-$5.3) |
| This rule, whole shares only, all 22 years | 196 | 66% | +$3.11 |
| 20-day breakout, target 2x the risk, all 22 years | about 1,020 | 40% | +$1.9 |
| 20-day breakout, target 1x the risk, all 22 years | about 1,090 | 53% | +$0.3 |

The breakout rows pick at random among each day's breakouts (8 runs averaged): a close above the 20-day high, above the 200-day average, S&P 500 in an uptrend, stop 1.5 ATR.

- **It is rare.** About 11 trades a year; half of the months had none. 2021 had 36, 2019 and 2022 had one each.
- **The yearly sum is small:** about $35-41 a year on $1,000. An S&P 500 fund made 7.5% a year in 2005-2016 and 14.3% a year in 2017-2026. The rule raises the success rate; it does not beat holding the index.
- Average win $10.6, average loss $10.8, worst loss $43 (a price gap through the stop). Longest run of losses: 6 (breakouts: 14 with the 2x target, 11 with the 1x target). Losing years: 5 of 21 (2005, 2010, 2017, 2022, 2025).
- **With the $3 commission on every trade** success drops to 52-54% and the average to about $0 (+$0.2 and -$0.2 in the two periods). Use it only while free actions are left.

## The nearby settings (same account, all 22 years)
| Strength above the 200-day average | Limit under the close | Trades | Success | Average |
|---|---|---|---|---|
| 30% | 0.5 ATR | 429 | 64% | +$1.49 |
| 30% | 0.75 ATR | 328 | 65% | +$2.28 |
| **30%** | **1 ATR** | **233** | **67%** | **+$3.56** |
| 25% | 1 ATR | 344 | 66% | +$2.60 |
| 20% | 1 ATR | 506 | 64% | +$1.67 |

Stops of 2 and 3 ATR gave 65% and 67%. Buying the same strong stocks on any day, without a dip: 55% and about $0. So the dip is what helps.

## Coins, same rule (0.1% fee and 0.03% slippage a side, no S&P condition)
14 large coins, 2016-2026: 74 trades, 73% success, +$3.4 a trade. 2022 on: 31 trades, 71%, +$2.9. Few trades, and only coins that are still large today: treat as encouraging, not proven.

## Coins on short candles: why day trades there lose
Breakout above the last 20 candles, target equal to the risk, fees included, Dec 2024 to Dec 2026 (15-minute: last 60 days):

| Candles | BTC success | BTC average | Six coins success | Six coins average |
|---|---|---|---|---|
| 15 minutes | 41% | -$2.6 | 47% | -$2.6 |
| 1 hour | 46% | -$3.1 | 51% | -$2.2 |
| 4 hours | 55% | -$1.2 | 50% | -$2.3 |
| 1 day (2022-2026) | 64% (42 trades) | +$4.2 | 57% | +$1.9 |

On an hourly BTC candle the fee alone is about 0.4 of the risk; on a daily candle about 0.06. The daily rows are not statistically certain.

## Where the idea comes from
- Larry Connors' RSI(2) dip in an uptrend, a published method.
- `mean-reversion-scan` (github.com/mthli/skills, MIT). Its author replayed 57,241 signals over six years: plain dips hit their target before the stop 84% of the time, but earned only what the S&P 500 did on the same days. The one part that did better was stocks far above their 200-day average after a violent drop. This skill keeps that part. The test engine here gave 85% and +0.30% a signal on the same convention, against the published 84% and +0.32%.

## Limits of the evidence
- The settings were chosen after trying a few dozen variants, so expect the future to be weaker than the table.
- 233 trades in 22 years is not a large sample.
- Company reports were not filtered out; a report inside the holding time is a known risk.
- Nothing here predicts the next trade.
