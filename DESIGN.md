# DESIGN.md — Pump.fun 6H Paper Sprint

## Competition
Metric, free entry, top 10 paid ($0.62/$0.36/$0.24/$0.18/$0.14/$0.12/$0.10/
$0.09/$0.08/$0.07 = $2.00 USDC). Score = net_pnl (lamports), must be > 0 SOL
after all fees to qualify for a prize. Capital 10 SOL. Caps: max 5 open
positions, max buy 100 bps of real reserve per mint per reply, max 16
orders/batch, no shorts/leverage. Latency 2 slots. Fees: protocol 95 bps +
creator 30 bps fallback, tx 105,000 lamports/order, ~2% of orders fail
(seeded, unpredictable on final). Guardrails: >= 20 distinct mints with
round-trip buy >= 0.01 SOL, max drawdown <= 0.5. Up to 5 submits allowed.
Deadline 2026-12-10T00:50:00Z (07:50 WIB 10 Des 2026). Final window is fresh
6h data collected after the deadline.

## Winner-bar target
net_pnl > 0 SOL after fees on the dev window AND on robustness copies;
>= 40 distinct mints (2x the guardrail); max drawdown <= 0.25.
Winner-method: fit to the replay window like BTC Ledger, BUT the final
window is fresh 6h data, so prefer flat regions of the parameter grid over
the single best cell (robustness over dev-window peak).

## Winner-method evidence (from kit pilots + dev data analysis)
- Dev window (24h, 2026-11-02): 1,222 universe mints, 1,123 with trades.
  54% of coins run up >20% from first trade at some point, 36% >50% — but
  only 4.5% finish >+10% and median final move is -26%: coins pump then
  dump. => Early entry + fast take-profit is the winning shape; holding to
  the end loses.
- Kit pilots encode the same: sniper (launch filter: creator buy size,
  distinct buyers, creator-not-sold, fast TP/SL) and momentum (mature coins,
  accelerating net inflow, pyramid into strength, trailing stop). All three
  kit pilots LOSE on this dev window (momentum -9.39, sniper -0.43,
  reversion -4.02 SOL) — their "profitable region" claims were tuned on a
  different dataset, not this kit.
- Sibling entry (01a254eb, same harness, same dev window): sniper-only at
  0.10 SOL stake scored -0.157 SOL dev, 34 trips, win rate 14.7%, max
  drawdown 0.023; stress median -0.06 SOL. Its momentum leg lost ~28% per
  trip and was disabled. This entry adapts that sniper leg and drops the
  momentum code entirely.

## Strategy (shipped — v2)
- SNIPER leg (only real entries): decide within 30 slots of CreateEvent.
  Filters: cumulative non-creator buys >= 5 SOL, real quote reserves 15–60
  SOL, runup +5..+50%, >= 1 distinct non-creator buyer, creator bought
  <= 2.5 SOL and has not sold, no-sell-ratio cap. Stake 0.05 SOL, single
  buy, no adds.
- EXITS: TP +100% (fat tail), SL -20%, trailing -25% from peak once +10%,
  max hold 1500 slots, exit on creator sell, stale 600 slots.
- GUARDRAILS: exposure cap 6 SOL; probe round trips (0.01 SOL buy + instant
  sell) only to top the distinct-mint count to 25 (floor is 20; min_fills
  is 0). A 40-coin/240-fill probe target burned ~0.055 SOL in pure probe
  fees in the sibling's T3 sweep.
- CASH SAFETY: entries keep a 0.02 SOL cash reserve (without it, sells
  reject insufficient_cash after cash hits 0 and positions bleed to
  write-off); sells are sized to fit real quote reserves and skipped when
  cash < tx fee.
- FEES: round trip on 0.05 SOL costs ~2.9% (1.25% curve each way + tx);
  TP +100% nets ~+97%, SL -20% nets ~-23%.

## Hard gates (RULES.txt)
- Entrypoint main.py at repo root (python3.13, stdlib only, vendor SDK shim
  from the kit). Grader image is bare python:3.13-slim.
- Deterministic: no clock/random/env; insertion-ordered dicts only, never
  iterate sets of strings; PYTHONHASHSEED=0 in grading. Two executions must
  match byte for byte. stdout carries replies only; diagnostics to stderr.
- Reply <= 16 orders, client_ids never start with `_`, amounts are u64
  strings, max_slippage_bps 0..10000. Buys per mint per reply <= 1% of
  decision-time real quote reserves; sells <= tokens held; never exceed 5
  open positions or cash.
- Repo: MIT LICENSE (SPDX), README with the 3 live badges + bounty link,
  GitHub About website + `makefun` topic (submit session). .makefun/
  owner.json NOT included: repo owner will be the linked GitHub login
  @imnotripper, which the RULES.txt claim-file section exempts.
- Kit entry_source REJECTS any binary file in the repo — no png/chart
  binaries; numbers live in docs/*.json + README tables only.

## Build steps (ordered)
1. Fresh kit download; RULES.txt + requirements + competition.yaml read;
   dataset confirmed identical to sibling's dev window (slots
   464338663–464741876, 128,058 events).
2. main.py v1: fresh write of the sniper leg + shared exits + probes
   (sibling params, momentum dropped), SDK shim copied from the kit.
3. grade-local --driver process: v1 reproduced sibling (-0.155 vs -0.157)
   after fixing a tape-prune bug (lookback 15 slots re-based the runup
   filter; 30+5 slots restored sibling numbers; the buggy run scored
   -0.720 with 73 trips).
4. Variants: v2 stake 0.05 -> -0.0849 (shipped); v3 TP 150%/SL 15%/
   trail 20% -> -0.1112 (rejected, reverted).
5. grade-local --stress (8 copies) on shipped config; README + DESIGN.md;
   kit check -> bundle -> submit -> server-side stage verify.

## Validation results (official kit grade-local, 2026-12-09)
- **v1 (0.10 stake): net PnL -0.155373993 SOL** (return -1.55%, 90%
  interval -0.364 .. +0.057 SOL). 68 fills over 34 coins, 34 round trips,
  win rate 17.6%, max drawdown 0.023, 0 rejected, 2 failed. Fees: 0.0269
  SOL curve + 0.0074 SOL tx. At 2x fees: -0.187 SOL. Top 3 coins made 97%
  of the gains; without them net is -0.25 SOL. Guardrails met (34 coins).
  Deterministic: L1 regrade reproduced byte for byte.
- **v2 SHIPPED (0.05 stake): net PnL -0.084851295 SOL** (return -0.85%,
  90% interval -0.191 .. +0.022 SOL). 68 fills over 34 coins, 34 round
  trips, win rate 17.6%, max drawdown 0.012, 0 rejected, 2 failed. Fees:
  0.0165 SOL curve + 0.0074 SOL tx. At 2x fees: -0.108 SOL. Top 3 coins
  made 95% of the gains; without them net is -0.14 SOL. Guardrails met.
- **v3 (0.05 stake, TP 150%/SL 15%/trail 20%): net PnL -0.111179207 SOL**,
  34 trips, win rate 17.6%, max drawdown 0.012. REJECTED — worse than v2.
- **Stress (8 block surrogates, shipped v2): median -0.05, p10 -0.07, p90
  0.00 SOL; 7 of 8 lost money; dev score above 0 of 8.** Copies: -0.05,
  -0.02, -0.06, -0.05, 0.00, -0.04, -0.07 (plus one more in the -0.05..-0.07
  band). Warning: half or more of the rebuilt copies lost money — the dev
  score leans on this window's own coins and is not a forecast.
- **Winner-bar verdict: NOT met.** Dev net is negative in every config
  tested, so no config clears > 0 SOL on dev + robustness copies. The entry
  is a fat-tail / lose-little play: max drawdown 0.012, 90% interval crosses
  zero, positioned for the fresh 6h final window's runners. It beats the
  sibling baseline on grade-local by ~45% (-0.085 vs -0.157 SOL) and clears
  the guardrails with margin (34 coins vs 20 floor). Live board at discovery
  (16:00 WIB 9 Des): top 0.1217 SOL, 2nd 0.0067 — the top-10 bar is low and
  any net_pnl > 0 on the fresh window plausibly pays.

## Evidence trail (why this config, and what else was tried)
- Entry-price finding (sibling): bot fills land ~+20% above first-trade
  price at median (intra-slot burst + 2-slot latency); exits are not the
  main problem, entries are.
- Feature study (856 coins): early buy volume is the strongest signal —
  <0.1 SOL early buys reach 2x 1.4% of the time; >= 1-3 SOL early buys ~20%.
- Stake halving (v2) is the one change that helped: same 34 trips, same win
  rate, losses scale down faster than the fat-tail wins because the fixed
  tx fee is small relative to either stake.
- TP/SL/trail reshaping (v3) hurt: looser TP lets winners round-trip back
  through the trail; tighter SL cuts coins that would have recovered.
