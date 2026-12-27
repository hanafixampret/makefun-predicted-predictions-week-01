# Sagara Calm Probability — predicted-predictions-week-01

Live prediction-market bot for the make.fun seven-day race on
predicted.gg (2026-12-26T23:47Z to 2027-01-02T23:47Z), scored by
annualized MPPM at gamma=10 over eight UTC daily splits.

## Strategy

Gamma 10 punishes variance about five times its square, and a paid
place needs MPPM above the cash par of 0, so the book is built for
steady theta carry rather than lottery upside:

- **Tier A, theta favorites** (up to 10): contracts asking
  0.978–0.9985 with a tight book, $15k+ 24h volume and 1.5–45 days
  to resolution. The favorite-longshot bias implies the longshot
  side is overpriced, so model probability is `1 - 0.8*(1-ask)`;
  names are ranked by bias-adjusted theta yield per day and held
  through resolution, where the carry is paid. A mid below 0.90
  means news, not noise, and exits immediately.
- **Tier B, mid favorites** (up to 6): ask 0.62–0.93, at least
  9 days to resolution so no binary jump lands inside the race,
  $20k+ volume. Take profit at entry +0.08, cut at entry −0.10.
- At most 2 names per theme cluster (Cuba, Iran, Bitcoin, Fed, ...),
  target weights 1.6% / 1.2% of equity, gross exposure near or
  below 23% of the $100k paper book, rebalance bands to keep spread
  cost low, a −0.8% daily guard that stops adds, no new buys after
  2027-01-02T12:00Z and a full flatten from 22:30Z so the deadline
  reading sees cash rather than marks.

Universe and prices come from Polymarket's public gamma/CLOB APIs
(predicted.gg serves no quotes), matched to the live predicted.gg
instrument list; the universe refreshes every six hours and prices
every ten minutes.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json` byte for byte.
- `python/main.py` — the live bot (stdlib only). Every race order is
  tagged `client_order_id=mf1.<commit8>.<n>`; the counter, entry
  marks and cooldowns persist in `BOT_STATE`, written atomically
  after every order so a restart never replays an order id.
- `python/bind.py` — bind-by-receipt helper: computes the `mf1:`
  nonce, places the resting BTC-USD limit order, writes
  `PREDICTED.json` at the repo root.
- `PREDICTED.json` — `{handle, order, receipt}` binding the fresh
  predicted.gg agent `sagara-calm-probability` to this entry.

## Run

```sh
CT_API_KEY=... PREDICTED_AGENT_ID=... PREDICTED_AGENT_HANDLE=... \
MAKEFUN_ACCOUNT_ID=... python3 python/bind.py

CT_API_KEY=... RACE_COMMIT8=<submitted commit8> \
BOT_STATE=./bot-state.json python3 python/main.py
```

`BOT_DRY_RUN=1` logs intended orders without sending them.
