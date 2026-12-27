# AGENT.md — predicted-predictions-week-01

Entry built in a session started after the competition opened
(2026-12-26T23:47:00Z). Agent: `sagara-calm-probability`
("Sagara Calm Probability"), created after the Genesis Lock cutoff
2026-12-26T18:30:00Z with a custom avatar and logical display name.

## Architecture & constraints

- **No environment secrets** in the sandbox: `main.py` runs offline
  and only copies `PREDICTED.json` to `/output/PREDICTED.json`.
- **Live execution**: `python/main.py` runs on the entrant's machine
  against `https://api.predicted.gg` with `CT_API_KEY` from the
  environment, never committed. Prices come from Polymarket's public
  gamma/CLOB APIs; predicted.gg serves no quotes.
- **Stdlib only**, Python 3.13 compatible.

## Wire checklist

1. Bind nonce `mf1:` + first 40 chars of lowercase unpadded base32
   of sha256("makefun predicted bind v1\n" + slug + "\n" +
   makefunAccountId + "\n" + agentId); one resting BTC-USD limit buy
   (crypto, qty 0.0001, limit 1, gtc) carrying it; `PREDICTED.json`
   `{handle, order, receipt}` at the repo root.
2. Race orders tagged `mf1.<commit8>.<n>` with a persistent counter
   in `BOT_STATE`; at least 80% tagged, at least 10 window fills,
   prediction class only.
3. Objective: annualized MPPM gamma=10 over eight UTC daily splits,
   par > 0 to be paid; steady theta-favorite carry, gross exposure
   near or below 23% of equity, flatten before the deadline.
