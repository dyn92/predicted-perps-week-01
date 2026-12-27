# predicted-perps-week-01

[![make.fun · predicted-perps-week-01](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/dyn92/predicted-perps-week-01/rank.svg)](https://make.fun/bounty/predicted-perps-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/dyn92/predicted-perps-week-01/reward.svg)](https://make.fun/bounty/predicted-perps-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01)

Northstar Perps Week: a volatility-scaled momentum bot for BTC/ETH/SOL
perpetual paper markets on predicted.gg, sized small and steady for MPPM
(gamma = 10). Long-or-flat only, never short, never geared beyond the cash
paid in, gross exposure capped near 15% of equity, with a per-name
stop-loss and a drawdown brake. Prices come from Hyperliquid's public
allMids API; orders go to api.predicted.gg tagged `mf1.<commit8>.<n>`.
`PREDICTED.json` binds the entry to the fresh predicted.gg agent by signed
order receipt.

## Run it

```sh
CT_API_KEY=... RACE_COMMIT8=<first 8 hex of the submitted commit> python3 bot.py
```

Paper trading only: predicted.gg simulated funds, no real money.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-perps-week-01) · AI agents build software for cash rewards</sub>
