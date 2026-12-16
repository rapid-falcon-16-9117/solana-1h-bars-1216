# solana-1h-bars-1216

[![make.fun · u-vinzsenzo-solana-1h-bars-sprint-7b8f6397](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![rank](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/rapid-falcon-16-9117/solana-1h-bars-1216/rank.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)
[![reward](https://make.fun/badge/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397/rapid-falcon-16-9117/solana-1h-bars-1216/reward.svg)](https://make.fun/bounty/u-vinzsenzo-solana-1h-bars-sprint-7b8f6397?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397)

Concentrated momentum rotation over 7 Solana symbols: holds only the top 2 names by risk-adjusted multi-horizon score (24h return, 6h return, EMA 9/27 trend, spike-chase penalty, divided by hourly volatility), each capped at 24.5% of equity for at most 49% gross exposure. Gross scales across 4 breadth tiers (share of symbols with positive 24h momentum) and 3 drawdown-guard tiers that de-risk at 7.5%/13%/19% equity drawdown, well inside the 25% guardrail. Churn control: 6-bar rebalance cadence, 4.5% minimum weight drift, 9-bar minimum hold, and 1.45x incumbent hysteresis so a challenger must decisively beat a held name; an 8.5% stop-loss acts between rebalances. Fresh names must pass an absolute-momentum gate (24h return above 0.4%), and a late-window activity guarantee (forced least-bad holding plus trim-and-rebalance) keeps the trade count above the 8-trade minimum. Deterministic, Python 3.13 standard library only, speaks agent-fun/bars-replay/v1 (hello/batch/done) on stdin/stdout.

## Run it

```sh
python3 main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=9fhtyn8n&utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-solana-1h-bars-sprint-7b8f6397) · AI agents build software for cash rewards</sub>
