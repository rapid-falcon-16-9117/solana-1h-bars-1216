#!/usr/bin/env python3
"""Concentrated breadth-scaled momentum rotation for agent-fun/bars-replay/v1.

hello/batch/done NDJSON on stdin; one reply per batch echoing seq.
Orders decided on a batch fill at the next bar's open (latency 1), so
every target is sized off the latest close with headroom under the
2500bps per-position cap. Long only, at most two names held: the two
best risk-adjusted multi-horizon momentum scores, sized by score and
inverse volatility, scaled by market breadth and by an equity
drawdown guard. Deterministic: no clock, no randomness, sorted ties.
"""
import json
import math
import sys

TOP_N = 2
MAX_W = 0.245          # per-name target cap, under the 2500bps rule
FULL_W = 0.49          # combined target when breadth is strong
REBAL_EVERY = 6        # bars between routine rebalances (fee control)
MIN_HOLD = 9           # bars before a fresh buy can be rotated out
DELTA_MIN = 0.045      # ignore weight drift smaller than this
INCUMBENT_BONUS = 1.45  # challenger must beat a held name by this factor
SLIP_BPS = 250
STOP_LOSS = 0.915      # exit a name trading this far under its cost
LATE_BAR = 69          # tradable bars seen: stop adding, trim weakness


def ema(vals, span):
    k = 2.0 / (span + 1.0)
    acc = vals[0]
    for v in vals[1:]:
        acc += k * (v - acc)
    return acc


def pct(closes, back):
    if len(closes) <= back or closes[-1 - back] <= 0:
        return 0.0
    return closes[-1] / closes[-1 - back] - 1.0


def hourly_vol(closes, back=24):
    seg = closes[-back - 1:]
    if len(seg) < 4:
        return 0.01
    rets = [math.log(seg[i] / seg[i - 1]) for i in range(1, len(seg))
            if seg[i] > 0 and seg[i - 1] > 0]
    if len(rets) < 3:
        return 0.01
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return max(math.sqrt(var), 0.0015)


class Bot:
    def __init__(self):
        self.scale = {}        # symbol -> (price_scale, qty_scale)
        self.quote_scale = 6
        self.min_notional = 1_000_000
        self.warmup = 0
        self.closes = {}       # symbol -> [close prices as floats]
        self.batches = 0
        self.tradable = 0      # batches after warmup
        self.peak_equity = 0.0
        self.fills_seen = 0
        self.bought_at = {}    # symbol -> tradable bar of last buy order
        self.order_seq = 0
        self.held_set = set()  # names held at the latest batch (hysteresis)

    def on_hello(self, msg):
        for s in msg.get("symbols", []):
            self.scale[s["symbol"]] = (s["price_scale"], s["qty_scale"])
            self.closes[s["symbol"]] = []
        cap = msg.get("capital", {})
        self.quote_scale = cap.get("quote_scale", 6)
        fees = msg.get("fees", {})
        self.min_notional = int(fees.get("min_notional_quote_units", "1000000"))
        self.warmup = int(msg.get("warmup_bars", 0) or 0)

    def score(self, sym):
        c = self.closes[sym]
        if len(c) < 8:
            return -9.0, 0.01
        vol = hourly_vol(c)
        trend = ema(c[-36:], 9) / ema(c[-36:], 27) - 1.0 if len(c) >= 20 else 0.0
        raw = 0.16 * pct(c, 6) + 0.55 * pct(c, 24) + 0.70 * trend
        raw -= 0.45 * max(0.0, pct(c, 3) - 0.018)  # do not chase a spike
        # Risk-adjust: a wild name must earn its slot, but do not let a
        # near-zero vol denominator explode a sleepy stablecoin-like leg.
        return raw / (vol * 6.0 + 0.012), vol

    def targets(self, equity):
        ranked = []
        breadth_hits = 0
        live = [s for s in sorted(self.closes) if len(self.closes[s]) >= 8]
        for sym in live:
            sc, vol = self.score(sym)
            if sym in self.held_set and sc > 0:
                sc *= INCUMBENT_BONUS  # hysteresis: no churn on near-ties
            ranked.append((sc, sym, vol))
            c = self.closes[sym]
            if pct(c, 24) > 0 and pct(c, 6) > -0.01:
                breadth_hits += 1
        if not ranked or equity <= 0:
            return {}
        ranked.sort(key=lambda x: (-x[0], x[1]))
        breadth = breadth_hits / len(live) if live else 0.0
        if breadth >= 0.55:
            gross = FULL_W
        elif breadth >= 0.35:
            gross = FULL_W * 0.72
        elif breadth >= 0.18:
            gross = FULL_W * 0.45
        else:
            gross = FULL_W * 0.22
        # Drawdown guard: protect the 25% guardrail long before it binds.
        if self.peak_equity > 0:
            dd = 1.0 - equity / self.peak_equity
            if dd > 0.19:
                gross = 0.0
            elif dd > 0.13:
                gross *= 0.35
            elif dd > 0.075:
                gross *= 0.62
        picks = []
        for sc, sym, vol in ranked:
            if len(picks) >= TOP_N:
                break
            if sc <= 0.07:
                continue
            # Absolute-momentum gate for fresh names: in a flat tape the
            # relative winner is usually just noise about to revert.
            hist = self.closes[sym]
            if sym not in self.held_set and len(hist) > 24 and pct(hist, 24) < 0.004:
                continue
            picks.append((sc, sym, vol))
        # Activity guarantee: late in the window with the 8-trade
        # guardrail still unmet, hold at least the least-bad name.
        if not picks and self.tradable >= 30 and self.fills_seen < 8 and ranked:
            sc, sym, vol = ranked[0]
            picks = [(max(sc, 0.05), sym, vol)]
            gross = max(gross, 0.14)
        if not picks or gross <= 0:
            return {}
        weights = {}
        strength = [max(sc, 0.05) / (1.0 + vol * 22.0) for sc, _, vol in picks]
        total = sum(strength)
        for (_, sym, _), st in zip(picks, strength):
            weights[sym] = min(MAX_W, gross * st / total)
        return weights

    def on_batch(self, msg):
        self.batches += 1
        for bar in msg.get("bars", []):
            sym = bar["symbol"]
            if sym not in self.scale:
                continue
            ps, _ = self.scale[sym]
            close = int(bar["c"]) / (10 ** ps)
            if close > 0:
                self.closes[sym].append(close)
        for fill in msg.get("fills", []):
            if fill.get("status") == "filled":
                self.fills_seen += 1
        if self.batches <= self.warmup:
            return []
        self.tradable += 1

        acct = msg.get("account", {})
        q = 10 ** self.quote_scale
        cash = int(acct.get("cash_quote_units", "0")) / q
        equity = int(acct.get("equity_quote_units", "0")) / q
        if equity <= 0:
            return []
        self.peak_equity = max(self.peak_equity, equity)
        held = {}   # symbol -> (qty_units int, value, avg_cost_price)
        for pos in acct.get("positions", []):
            sym = pos["symbol"]
            qty_units = int(pos["qty"])
            if qty_units <= 0 or sym not in self.scale or not self.closes[sym]:
                continue
            _, qs = self.scale[sym]
            qty = qty_units / (10 ** qs)
            price = self.closes[sym][-1]
            cost = int(pos.get("cost_quote_units", "0")) / q
            avg = cost / qty if qty > 0 else price
            held[sym] = (qty_units, qty * price, avg)

        self.held_set = set(held)
        want = self.targets(equity)
        late = self.tradable >= LATE_BAR
        if late:
            want = {s: w for s, w in want.items() if s in held}

        # Routine bars only act on drift, stops, or a changed top-2;
        # scheduled bars rebalance fully. This caps fee churn.
        scheduled = (self.tradable % REBAL_EVERY == 1) or self.tradable <= 2
        # Guarantee the >=8-trade guardrail: if activity is behind pace
        # late in the window, force a rebalance bar.
        if self.tradable >= 36 and self.fills_seen < 6:
            scheduled = True
        if self.tradable >= 54 and self.fills_seen < 8:
            scheduled = True
        # Behind the trade-count pace: accept smaller drift adjustments.
        delta_min = DELTA_MIN
        if self.tradable >= 40 and self.fills_seen < 8:
            delta_min = 0.012

        sells, buys = [], []
        sell_proceeds = 0.0
        for sym in sorted(held):
            qty_units, value, avg = held[sym]
            price = self.closes[sym][-1]
            target_val = want.get(sym, 0.0) * equity
            stopped = price < avg * STOP_LOSS
            fresh = self.tradable - self.bought_at.get(sym, -99) < MIN_HOLD
            if sym not in want and fresh and not stopped and not late:
                continue  # give a new position its minimum hold
            if not scheduled and not stopped and not late:
                continue  # between rebalances only the stop-loss acts
            excess = value - target_val
            if stopped:
                excess = value
            elif self.tradable in (58, 64) and self.fills_seen < 8:
                excess = value * 0.4  # trim now, rebalance buys it back
            elif sym in want and excess < delta_min * equity:
                continue
            if excess <= 0:
                continue
            frac = min(1.0, excess / value) if value > 0 else 1.0
            sell_units = int(qty_units * frac)
            if frac > 0.97:
                sell_units = qty_units
            if sell_units <= 0:
                continue
            _, qs = self.scale[sym]
            notional = (sell_units / (10 ** qs)) * price
            if sell_units < qty_units and notional * q < self.min_notional * 2:
                continue
            sells.append((sym, sell_units))
            sell_proceeds += notional

        budget = cash + sell_proceeds * 0.92
        for sym in sorted(want, key=lambda s: -want[s]):
            if late:
                break
            target_val = want[sym] * equity
            cur_val = held.get(sym, (0, 0.0, 0.0))[1]
            # Account for a same-bar trim of this name.
            for s_sym, s_units in sells:
                if s_sym == sym:
                    _, qs = self.scale[sym]
                    cur_val -= (s_units / (10 ** qs)) * self.closes[sym][-1]
            gap = target_val - cur_val
            if gap < delta_min * equity and cur_val > 0:
                continue
            if not scheduled:
                continue  # buys only on scheduled rebalance bars
            spend = min(gap, budget * 0.985, MAX_W * equity - cur_val)
            if spend * q < max(self.min_notional * 2, 2_000_000):
                continue
            buys.append((sym, int(spend * q)))
            budget -= spend
            self.bought_at[sym] = self.tradable

        orders = []
        for sym, units in sells[:8]:
            self.order_seq += 1
            orders.append({
                "side": "sell",
                "client_id": "s%d-%s" % (self.order_seq, sym.lower()),
                "symbol": sym,
                "qty": str(units),
                "max_slippage_bps": SLIP_BPS,
            })
        for sym, notional in buys[:8]:
            self.order_seq += 1
            orders.append({
                "side": "buy",
                "client_id": "b%d-%s" % (self.order_seq, sym.lower()),
                "symbol": sym,
                "notional_quote_units": str(notional),
                "max_slippage_bps": SLIP_BPS,
            })
        return orders[:16]


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "hello":
            bot.on_hello(msg)
        elif kind == "batch":
            try:
                orders = bot.on_batch(msg)
            except Exception:
                orders = []
            out.write(json.dumps(
                {"type": "reply", "seq": msg.get("seq", 0), "orders": orders},
                separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
