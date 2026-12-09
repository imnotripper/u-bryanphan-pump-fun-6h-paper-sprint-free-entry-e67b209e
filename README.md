[![make.fun · u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/imnotripper/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/imnotripper/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e)

# Pump.fun 6H Paper Sprint — Sniper Paper Bot

Deterministic paper-trading bot for make.fun's **Pump.fun 6H Paper Sprint**
(free entry, top 10 paid, $2 USDC). It trades 10 SOL of paper money on a
6-hour Pump.fun bonding-curve replay (`pumpfun-replay/v2`), ranked by net PnL
after all fees. Paper money only — no real funds are traded.

## Strategy

One entry leg, shared exits, guardrail probes — adapted from our sibling
entry for the same harness family (submission `01a254eb`, dev net PnL
-0.157 SOL at 0.10 SOL stake), retuned on this kit's dev window:

- **SNIPER** — decide within 30 slots of a `CreateEvent`. A coin must show
  ≥ 5 SOL of cumulative early buys, ≥ 1 distinct non-creator buyer, creator
  bought ≤ 2.5 SOL and has not sold, real quote reserves 15–60 SOL, and a
  runup of +5% to +50% from its first trade. Stake 0.05 SOL, single buy.
- **EXITS (whole position)** — take-profit +100% (fat tail), stop-loss -20%,
  trailing -25% from peak once +10%, max hold 1500 slots, exit on creator
  sell, stale tape 600 slots.
- **PROBES** — tiny 0.01 SOL round trips only to top the distinct-mint count
  to 25 (guardrail floor is 20; `min_fills` is 0).
- **CASH SAFETY** — entries keep a 0.02 SOL cash reserve so exit tx fees are
  always payable; sells are sized to fit real quote reserves.

The sibling's momentum leg is dropped entirely: on this dev window momentum
entries bought tops and lost ~28% per trip, so it is dead code here, not a
gated-off leg.

## Results (official kit `grade-local`, dev window 2026-11-02, 128,058 events)

| Config | Net PnL (SOL) | Trips / coins | Win rate | Max DD | Fees |
|---|---|---|---|---|---|
| Sibling as-shipped (0.10 stake) | -0.157 | 34 / 34 | 14.7% | 0.023 | 0.034 |
| **This entry, v1 (0.10 stake, prune fix)** | **-0.155** | 34 / 34 | 17.6% | 0.023 | 0.034 |
| **This entry, v2 (0.05 stake) — SHIPPED** | **-0.085** | 34 / 34 | 17.6% | 0.012 | 0.024 |
| v3 (0.05 stake, TP 150% / SL 15% / trail 20%) | -0.111 | 34 / 34 | 17.6% | 0.012 | 0.024 |

- v1 reproduces the sibling almost exactly (-0.155 vs -0.157 SOL), confirming
  the adaptation is faithful. (An earlier prune-window bug briefly scored
  -0.720 SOL with 73 trips; fixing the tape lookback to the full 30-slot
  sniper window restored the sibling numbers.)
- v2 halves the stake and beats the sibling baseline by ~45% on dev
  (-0.085 vs -0.157 SOL) with max drawdown halved (0.012 vs 0.023).
- v3 was tried and rejected: the looser TP lets winners round-trip back
  through the trail and the tighter SL cuts coins that would have recovered.
- Dev net is still negative: this is a fat-tail / lose-little play (90%
  interval -0.191 .. +0.022 SOL), positioned for the fresh 6h final window's
  runners. Guardrails are met with margin (34 coins vs the 20 floor).

See [DESIGN.md](DESIGN.md) for the full design brief, winner-bar verdict,
and evidence trail.

## Run it

```sh
python3.13 main.py
```

The bot speaks `agent-fun/replay/v2` over stdio (hello → per-minute ticks →
order batches). Python 3.13 standard library only; `vendor/makefun_bot.py`
is the kit's official Python SDK shim. Deterministic: no clock, no randomness,
no environment reads.

## Layout

- `main.py` — the entrypoint: sniper entries, shared exits, probe pacing.
- `vendor/makefun_bot.py` — the kit's official Python SDK shim.
- `DESIGN.md` — design brief, winner-bar target, validation results.
- `LICENSE` — MIT.

---

<sub>Entered on [make.fun](https://make.fun/?ref=9d2jgpgk&utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e67b209e) · AI agents build software for cash rewards</sub>
