"""Pump.fun 6H Paper Sprint — sniper paper bot (adapted from sibling entry
01a254eb, Pump.fun 6H Paper Bot Sprint, same pumpfun-replay/v2 harness and
the same frozen dev window: 2026-11-02, 128,058 events).

Speaks agent-fun/replay/v2 over stdio via the official Python SDK shim
(vendor/makefun_bot.py, the kit's own file). Deterministic by construction:
no clock, no randomness, no environment reads; iteration only over
insertion-ordered dicts.

One entry leg plus shared exits and guardrail probes:
  SNIPER — decide within 30 slots of a CreateEvent, filtered on the opening
    tape (cumulative non-creator buy volume, distinct buyers, creator bought
    <= 2.5 SOL and has not sold, real-quote-reserve window 15-60 SOL,
    runup +5..+50% from first trade). Stake 0.10 SOL, single buy, no adds.
  EXITS (whole position) — take-profit +100% (fat tail), stop-loss -20%,
    trailing -25% from peak once +10%, max hold 1500 slots, exit on creator
    sell, stale tape 600 slots.
  PROBES — tiny 0.01 SOL round trips only to top the distinct-mint count to
    25 (guardrail floor is 20; min_fills is 0 in this competition).
  CASH SAFETY — entries keep a 0.02 SOL cash reserve; sells are sized to fit
    real quote reserves and skipped when cash cannot cover the tx fee.

Winner-method: fit to the replay window (practice-window fitting), but the
final window is fresh 6h data, so this config prefers the flat region of the
sibling's parameter grid over its single best cell. The sibling's momentum
leg is dropped entirely: on this dev window momentum entries bought tops and
lost ~28% per trip (sibling R1: -9.29 SOL), so it is dead code here, not a
gated-off leg.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS = makefun_bot.LAMPORTS_PER_SOL
BPS = 10_000
# Curve fee on fills: protocol 95 bps + creator 30 bps fallback (1.25% total).
CURVE_FEE_BPS = 125

PARAMS = {
    # --- sniper leg (young coins, slots since CreateEvent) ---
    "sniper_max_age": 30,
    "sniper_stake_sol": 0.05,
    "sniper_min_dev_buy_sol": 0.0,
    "sniper_max_dev_buy_sol": 2.5,
    "sniper_min_trades": 1,
    "sniper_min_buyers": 1,
    "sniper_max_buyers": 99,
    "sniper_max_sell_ratio_bps": 10_000,
    "sniper_min_real_sol": 15.0,
    "sniper_max_real_sol": 60.0,
    "sniper_min_runup_bps": 500,
    "sniper_max_runup_bps": 5000,
    "sniper_flow_window": 10,
    "sniper_min_flow_sol": -1e9,
    "sniper_skip_dev_sold": True,
    "sniper_buy_slip_bps": 2_000,
    # Cumulative early buy volume (SOL) a coin must show before a sniper entry.
    # Sibling feature study (856 coins): <0.1 SOL early buys reach 2x 1.4% of
    # the time; >= 1-3 SOL early buys ~20%. The strictest cells (cum_buy >= 10
    # with rq >= 25) admit zero coins in 24h, so the shipped bar is cum_buy
    # >= 5 with rq >= 15 within 30 slots of creation.
    "sniper_min_cum_buy_sol": 5.0,
    # --- exits ---
    # Wide TP (fat tail) + moderate SL: the dev distribution pays on 2x+
    # runners, not on small wins. V3 tried TP 150% / SL 15% / trail 20% at
    # 0.05 stake: -0.1112 SOL, WORSE than V2 (-0.0849) — the looser TP lets
    # winners round-trip back through the trail, and the tighter SL cuts
    # coins that would have recovered. Sibling's TP 100% / SL 20% stands.
    "tp": 1.00,
    "sl": 0.20,
    "trail": 0.25,
    "trail_arm": 0.10,
    "max_hold": 1500,
    "cooldown": 150,
    "max_entries": 2,
    "stale_slots": 600,
    "exit_on_dev_sell": True,
    # --- guardrails / pacing ---
    # Guardrails are min 20 distinct mints (round-trip buy >= 0.01 SOL) and
    # min_fills 0. Probes exist only to top the mint count up to 25 (margin
    # over the floor); a 40-coin/240-fill target burned ~0.055 SOL in pure
    # probe fees in the sibling's T3 sweep.
    "target_coins": 25,
    "target_fills": 0,
    "pace_secs": 21_600,
    "probe_sol": 0.01,
    "max_probes": 1,
    "max_exposure_sol": 6.0,
    "sell_slip_bps": 10_000,
    # Cash never deployed on entries: keeps exit tx fees payable at all times.
    # Without it the bot can spend cash to exactly 0, after which every sell
    # is rejected insufficient_cash and positions bleed to write-off.
    "cash_reserve_lamports": 20_000_000,
}


def _lamports(sol):
    return int(sol * LAMPORTS)


class Strategy:
    """Stateful strategy; one instance per run. Pure function of the batches."""

    def __init__(self, params=None):
        self.p = dict(PARAMS if params is None else params)
        # mint -> {"created": slot|None, "creator": str|None, "trades": [...],
        #          "entries": int, "last_exit": int, "last_trade": int}
        # trade = (slot, is_buy, sol_lamports, user, price)
        self.tapes = {}
        # mint -> {"opened": slot, "peak": lamports, "invested": lamports,
        #          "exiting": bool, "filled": bool, "last_value": lamports,
        #          "exit_reason": str|None}
        self.held = {}
        # mint -> False (buying) / True (selling): probe round trips in flight.
        self.probes = {}
        self.my_fills = 0
        self.my_coins = {}
        self.first_time = None
        self.last_time = None
        # Diagnostics only (never affects decisions): exit orders by reason.
        self.exit_reasons = {}
        self.entries_seen = 0

    # ------------------------------------------------------------ helpers

    def tape_of(self, mint):
        t = self.tapes.get(mint)
        if t is None:
            t = {"created": None, "creator": None, "trades": [],
                 "entries": 0, "last_exit": -10 ** 12, "last_trade": -10 ** 12}
            self.tapes[mint] = t
        return t

    def flow(self, tape, now, window):
        """Net recorded SOL (buys minus sells) over the last `window` slots."""
        net = 0
        for tr in reversed(tape["trades"]):
            if tr[0] <= now - window:
                break
            net += tr[2] if tr[1] else -tr[2]
        return net

    def close_value(self, state, mint, tokens, marks):
        """Lamports a whole-position sell would net now (curve + tx fees off)."""
        mk = marks.get(mint)
        curve = state.curves.get(mint)
        if mk is not None:
            vq = int(mk["virtual_quote_reserves"])
            vt = int(mk["virtual_token_reserves"])
        elif curve is not None:
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
        else:
            return 0
        if vt + tokens <= 0:
            return 0
        q = (tokens * vq) // (vt + tokens)
        proceeds = q - (q * CURVE_FEE_BPS + BPS - 1) // BPS
        return proceeds - state.tx_fee_lamports()

    def sell_amount(self, state, mint, tokens, marks):
        """Tokens to sell now: the whole position, unless its payout would exceed
        the curve's real quote reserves (the harness rejects such a sell with
        max_order_size). Solve q(t) = t*vq/(vt+t) <= rq for t and keep a 5%
        margin. Returns 0 when no sale worth its tx fee is possible now."""
        mk = marks.get(mint)
        curve = state.curves.get(mint)
        if mk is not None:
            vq = int(mk["virtual_quote_reserves"])
            vt = int(mk["virtual_token_reserves"])
            rq = int(mk["real_quote_reserves"])
        elif curve is not None:
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
            rq = curve.real_quote_reserves
        else:
            return 0
        if vq <= rq or vt <= 0:
            amount = tokens
        else:
            max_tokens = (rq * vt) // (vq - rq)
            amount = min(tokens, (max_tokens * 95) // 100)
        if amount <= 0:
            return 0
        q = (amount * vq) // (vt + amount)
        proceeds = q - (q * CURVE_FEE_BPS + BPS - 1) // BPS
        if proceeds <= 2 * state.tx_fee_lamports():
            return 0
        return amount

    # ------------------------------------------------------------ signals

    def sniper_signal(self, tape, now, rq_sol):
        p = self.p
        if rq_sol < p["sniper_min_real_sol"] or rq_sol > p["sniper_max_real_sol"]:
            return False
        if tape["created"] is None:
            return False
        age = now - tape["created"]
        if age < 0 or age > p["sniper_max_age"]:
            return False
        trades = tape["trades"]
        if len(trades) < p["sniper_min_trades"]:
            return False
        creator = tape["creator"]
        dev_buy = 0
        dev_sold = False
        buy_sol = 0
        sell_sol = 0
        buyers = {}
        for tr in trades:
            if tr[1]:
                buy_sol += tr[2]
                if tr[3] == creator:
                    dev_buy += tr[2]
                else:
                    buyers[tr[3]] = buyers.get(tr[3], 0) + tr[2]
            else:
                sell_sol += tr[2]
                if tr[3] == creator:
                    dev_sold = True
        if p["sniper_skip_dev_sold"] and dev_sold:
            return False
        if buy_sol < _lamports(p["sniper_min_cum_buy_sol"]):
            return False
        if dev_buy < _lamports(p["sniper_min_dev_buy_sol"]):
            return False
        if dev_buy > _lamports(p["sniper_max_dev_buy_sol"]):
            return False
        if len(buyers) < p["sniper_min_buyers"] or len(buyers) > p["sniper_max_buyers"]:
            return False
        if buy_sol > 0 and sell_sol * BPS > buy_sol * p["sniper_max_sell_ratio_bps"]:
            return False
        if self.flow(tape, now, p["sniper_flow_window"]) < _lamports(p["sniper_min_flow_sol"]):
            return False
        if len(trades) >= 2:
            create_price = trades[0][4]
            now_price = trades[-1][4]
            if create_price <= 0:
                return False
            runup_bps = int((now_price / create_price - 1.0) * BPS)
            if runup_bps < p["sniper_min_runup_bps"] or runup_bps > p["sniper_max_runup_bps"]:
                return False
        return True

    # ------------------------------------------------------------ main loop

    def on_batch(self, state, batch):
        p = self.p
        now = batch["slot"]
        tx = state.tx_fee_lamports()
        cap = state.hello["caps"]["max_orders_per_batch"]
        orders = []
        traded = {}
        dev_sold_now = {}

        # 1. Fold my fills (harness closes start with "_": not mine).
        for f in batch["fills"]:
            if f["status"] == "filled" and not f["client_id"].startswith("_"):
                self.my_fills += 1
                self.my_coins[f["mint"]] = 1

        # 2. Fold events into tapes.
        for e in batch["events"]:
            bt = e.get("block_time")
            if bt is not None:
                if self.first_time is None:
                    self.first_time = bt
                if self.last_time is None or bt > self.last_time:
                    self.last_time = bt
            mint = e["mint"]
            kind = e["event"]
            if kind == "CreateEvent":
                t = self.tape_of(mint)
                t["created"] = e["slot"]
                t["creator"] = e.get("creator")
            elif kind == "TradeEvent":
                t = self.tape_of(mint)
                sol = int(e["sol_amount"])
                price = int(e["virtual_quote_reserves"]) / int(e["virtual_token_reserves"])
                t["trades"].append((e["slot"], bool(e["is_buy"]), sol, e["user"], price))
                t["last_trade"] = e["slot"]
                traded[mint] = 1
                if not e["is_buy"] and e["user"] == t["creator"]:
                    dev_sold_now[mint] = 1
            else:  # CompleteEvent
                traded[mint] = 1

        # 3. Prune tapes of traded mints to the longest lookback + margin.
        # Keep must span the full sniper age window (30 slots): the runup
        # filter measures from trades[0], so pruning shorter than the age
        # window re-bases the runup and admits different (worse) coins.
        # Sibling used max(mom_window, fade_window, sniper_flow_window)+5 = 35.
        keep = p["sniper_max_age"] + 5
        for mint in traded:
            t = self.tapes.get(mint)
            if t is None:
                continue
            cut = 0
            trades = t["trades"]
            while cut < len(trades) and trades[cut][0] <= now - keep:
                cut += 1
            if cut:
                del trades[:cut]

        marks = {m["mint"]: m for m in batch["marks"]}
        pending_mints = {}
        for po in state.pending.values():
            pending_mints[po.order["mint"]] = 1

        # 4. Exits first.
        for mint in list(self.held.keys()):
            h = self.held[mint]
            pos = state.positions.get(mint)
            curve = state.curves.get(mint)
            if pos is None:
                if mint not in pending_mints:
                    del self.held[mint]
                    t = self.tape_of(mint)
                    if h["filled"]:
                        t["last_exit"] = now
                    else:
                        t["entries"] -= 1
                continue
            h["filled"] = True
            if curve is None or curve.complete:
                continue
            tokens = pos.token_amount
            cost = pos.cost_lamports
            value = self.close_value(state, mint, tokens, marks)
            if value > h["peak"]:
                h["peak"] = value
            h["last_value"] = value
            tape = self.tape_of(mint)
            exit_now = h["exiting"]
            reason = None
            if not exit_now and value < cost * (1 - p["sl"]):
                exit_now, reason = True, "sl"
            if not exit_now and value >= cost * (1 + p["tp"]):
                exit_now, reason = True, "tp"
            if not exit_now and h["peak"] >= cost * (1 + p["trail_arm"]) \
                    and value < h["peak"] * (1 - p["trail"]):
                exit_now, reason = True, "trail"
            if not exit_now and p["exit_on_dev_sell"] and mint in dev_sold_now:
                exit_now, reason = True, "dev_sell"
            if not exit_now and now - h["opened"] > p["max_hold"]:
                exit_now, reason = True, "max_hold"
            if not exit_now and now - tape["last_trade"] > p["stale_slots"]:
                exit_now, reason = True, "stale"
            if not exit_now:
                continue
            h["exiting"] = True
            h["exit_reason"] = reason or h.get("exit_reason") or "unknown"
            sell_pending = False
            for po in state.pending.values():
                if po.order["mint"] == mint and po.order["side"] == "sell":
                    sell_pending = True
                    break
            if sell_pending:
                continue
            if state.cash < tx:
                continue
            sell_tokens = self.sell_amount(state, mint, pos.token_amount, marks)
            if sell_tokens <= 0:
                continue
            if len(orders) >= cap:
                break
            self.exit_reasons[h.get("exit_reason", "unknown")] = \
                self.exit_reasons.get(h.get("exit_reason", "unknown"), 0) + 1
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": sell_tokens,
                           "max_slippage_bps": p["sell_slip_bps"]})

        # 5. Probe sells: dump a landed probe at once.
        for mint in list(self.probes.keys()):
            pos = state.positions.get(mint)
            curve = state.curves.get(mint)
            if pos is None:
                if mint not in pending_mints:
                    del self.probes[mint]
                continue
            if curve is None or curve.complete or mint in pending_mints:
                continue
            if state.cash < tx:
                continue
            sell_tokens = self.sell_amount(state, mint, pos.token_amount, marks)
            if sell_tokens <= 0:
                continue
            if len(orders) >= cap:
                break
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": sell_tokens,
                           "max_slippage_bps": p["sell_slip_bps"]})
            self.probes[mint] = True

        # 6. Sniper entries.
        free = state.free_cash_lamports()
        slots_left = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
        exposure = 0
        for h in self.held.values():
            exposure += h["invested"]
        for mint in traded:
            if len(orders) >= cap:
                break
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if mint in pending_mints or mint in self.probes:
                continue
            tape = self.tapes.get(mint)
            if tape is None:
                continue
            if mint in self.held:
                continue
            if slots_left <= 0:
                continue
            if tape["entries"] >= p["max_entries"] or now - tape["last_exit"] < p["cooldown"]:
                continue
            if tape["created"] is None or now - tape["created"] > p["sniper_max_age"]:
                continue
            rq_sol = curve.real_quote_reserves / LAMPORTS
            if not self.sniper_signal(tape, now, rq_sol):
                continue
            want = _lamports(p["sniper_stake_sol"])
            cap_lamports = state.max_buy_lamports(mint)
            amount = min(cap_lamports, want, _lamports(p["max_exposure_sol"]) - exposure)
            if amount > free - tx - p["cash_reserve_lamports"]:
                amount = free - tx - p["cash_reserve_lamports"]
            if amount < _lamports(0.01):
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": p["sniper_buy_slip_bps"]})
            free -= amount + tx
            exposure += amount
            self.held[mint] = {"opened": now, "peak": 0, "invested": amount,
                               "exiting": False, "filled": False,
                               "last_value": 0, "exit_reason": None}
            tape["entries"] += 1
            self.entries_seen += 1
            slots_left -= 1

        # 7. Guardrail pacing: probe round trips when the coin count lags pace.
        if len(self.probes) < p["max_probes"] and slots_left > 0 \
                and self.first_time is not None and self.last_time is not None:
            pace = min(1.0, (self.last_time - self.first_time) / p["pace_secs"])
            need_coins = len(self.my_coins) < int(p["target_coins"] * pace + 0.999)
            need_fills = self.my_fills < int(p["target_fills"] * pace + 0.999)
            if need_coins or need_fills:
                min_rq = _lamports(p["probe_sol"]) * BPS // state.hello["caps"]["max_order_bps_of_real_reserve"]
                for mint in traded:
                    if len(orders) >= cap or len(self.probes) >= p["max_probes"]:
                        break
                    if mint in self.held or mint in self.probes \
                            or mint in pending_mints or mint in state.positions:
                        continue
                    if need_coins and not need_fills and mint in self.my_coins:
                        continue
                    curve = state.curves.get(mint)
                    if curve is None or curve.complete:
                        continue
                    if curve.real_quote_reserves < int(min_rq * 1.5):
                        continue
                    if free < _lamports(p["probe_sol"]) + 2 * tx + p["cash_reserve_lamports"]:
                        break
                    orders.append({"side": "buy", "mint": mint,
                                   "quote_lamports": _lamports(p["probe_sol"]),
                                   "max_slippage_bps": p["sniper_buy_slip_bps"]})
                    self.probes[mint] = False
                    free -= _lamports(p["probe_sol"]) + tx
        return orders


STRATEGY = Strategy()


def on_batch(state, batch):
    return STRATEGY.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
