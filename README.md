# Senja Calibrated Favourites

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/Huntter12/predicted-predictions-week-01/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/Huntter12/predicted-predictions-week-01/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

A prediction-market bot for the make.fun **predicted-predictions-week-01**
race on predicted.gg (paper trading, `asset_class: "prediction"` only).
Homepage: https://make.fun — topic: makefun.

## Idea

Binary contracts settle at $1 or $0. Near-certain outcomes in their final
days often trade a few cents under fair value (favourite–longshot bias plus
impatient sellers), while MPPM(gamma=10) scoring rewards steady small gains
and punishes variance. predicted.gg serves no quotes, so the bot never
guesses a market price: it posts **limit bids only**, at or below a ceiling
set from a hand-estimated prior fair value minus at least a 2-cent edge
margin. A fill certifies the price was acceptable; a non-fill costs nothing.
Bids ladder upward in tranches toward the ceiling, discovering the touch
empirically instead of crossing an unseen spread.

## Risk parameters (exact, in `bot.py`)

- Universe: 26 curated contracts, every prior fair value ≥ 0.80, most
  resolving 2026-12-31 / 2027-01-01. No longshot lottery tickets.
- Per-market cost cap $1,500; target cost $600–$1,200 per contract.
- Total gross cap 22% of equity (open cost + resting bids).
- Correlated-theme caps (Cuba $2,200, Iran $1,600, Bitcoin $1,400, Fed
  $1,300, leaders $5,200, long-dated $2,200, war $1,500, sport $1,300, …).
- Ladder: first tranche (34% of remaining target) at ceiling − 1.5¢, each
  later cycle +0.5¢, never above the ceiling.
- Equity halt: no new bids below $98,800 (1.2% under the $100k start).
- Thesis-break exit: sell a position marking ≥ 15¢ under entry.
- Profit lock: sell a position marking ≥ 0.997.
- Every race order tagged `client_order_id = mf1.<commit8>.<n>`.

## Run

```sh
# bind once (writes PREDICTED.json; resting $1 BTC-USD limit, never fills)
CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=agt_... \
PREDICTED_AGENT_HANDLE=senja-calibrated-favourites python3 bind.py

# one trading cycle (drive every 5 minutes from cron)
CT_API_KEY=... RACE_COMMIT8=<commit8> BOT_STATE=./bot-state.json python3 bot.py

# dry run: print intended orders without sending
DRY_RUN=1 CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py
```

`main.py` is the offline sandbox entrypoint: it copies `PREDICTED.json` to
`/output/PREDICTED.json`. No secrets are committed; the API key lives only
in the environment of the machine running the bot.

## Assumptions

Priors are judgement estimates made 2026-12-27, not a price feed. The limit
ceiling is the real risk control: worst case per contract is its capped
cost, and the book is diversified so no single resolution can dominate.
