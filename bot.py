#!/usr/bin/env python3
"""Northstar Perps Week - live paper bot for predicted-perps-week-01.

Strategy (designed for MPPM gamma=10, which punishes variance hard):
- Universe: BTC/ETH/SOL perpetuals on predicted.gg (symbols
  "<BASE>-PERP.HYPERLIQUID"). Prices from Hyperliquid's public allMids API
  (no key); predicted.gg itself serves no quotes.
- Signal: volatility-scaled momentum over 1-minute samples kept in memory
  (30-minute vs 2-hour trend), so the bot only leans with a real move.
- Sizing: long-or-flat only, no leverage beyond the cash paid in, total
  gross exposure capped near 15% of equity. One liquidation scores the
  entry at the floor, so this bot never shorts and never gears up.
- Risk: exit flat on negative momentum or a 1.5% fall from entry mark;
  exposure halves after a 1.5% peak-to-trough equity drawdown.
- Every race order is tagged client_order_id "mf1.<commit8>.<n>" with a
  persistent counter so restarts never reuse an id.

Env: CT_API_KEY (required), RACE_COMMIT8 (required), PREDICTED_API_URL,
POLL_INTERVAL_SEC (default 180), STATE_FILE, ONCE=1 for a single cycle.
Paper trading only: predicted.gg simulated funds, no real money.
"""
from __future__ import annotations

import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "").lower()
BASES = ["BTC", "ETH", "SOL"]
SYMBOLS = [f"{b}-PERP.HYPERLIQUID" for b in BASES]
ASSET_CLASS = "crypto"
TIME_IN_FORCE = "gtc"
GROSS_CAP = 0.15
PER_NAME_CAP = 0.08
MIN_TRADE_FRAC = 0.004
STOP_LOSS = 0.015
POLL_SEC = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "180")))
STATE_FILE = Path(os.environ.get("STATE_FILE", "bot-state.json"))


def log(*args):
    print(datetime.now(timezone.utc).isoformat(), *args, flush=True)


def http_json(url, payload=None, headers=None, timeout=25):
    # requests/urllib3 survives this machine's proxy on large responses
    # where urllib truncates them (IncompleteRead); fall back to urllib.
    try:
        import requests
    except ImportError:
        requests = None
    if requests is not None:
        last_exc = None
        for attempt in range(4):
            try:
                resp = requests.request(
                    "POST" if payload is not None else "GET", url, json=payload,
                    headers={"Accept": "application/json",
                             "User-Agent": "Mozilla/5.0 northstar-bot/1.0",
                             **(headers or {})}, timeout=timeout)
                if resp.status_code >= 400:
                    raise urllib.error.HTTPError(
                        url, resp.status_code, resp.text[:300], None, None)
                return resp.json()
            except urllib.error.HTTPError:
                raise
            except Exception as exc:
                last_exc = exc
                time.sleep(2 * (attempt + 1))
        raise last_exc
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, method="POST" if payload is not None else "GET",
        headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 northstar-bot/1.0",
                 **(headers or {})})
    if data is not None:
        req.add_header("Content-Type", "application/json")
    last_exc = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode())
        except urllib.error.HTTPError:
            raise
        except Exception as exc:  # predicted.gg sometimes drops a connection
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise last_exc


def api(path, payload=None):
    return http_json(API + path, payload, {"Authorization": f"Bearer {KEY}"})


def fetch_mids():
    """Hyperliquid public mid prices for the traded bases."""
    mids = http_json("https://api.hyperliquid.xyz/info", {"type": "allMids"})
    return {f"{b}-PERP.HYPERLIQUID": float(mids[b]) for b in BASES if b in mids}


def momentum_score(samples):
    """samples: list of (timestamp, price). Vol-scaled 30m/2h trend."""
    if len(samples) < 12:
        return 0.0, 0.0
    now, price = samples[-1]
    def price_ago(seconds):
        target = now - seconds
        older = [p for t, p in samples if t <= target]
        return older[-1] if older else samples[0][1]
    fast = price / price_ago(1800) - 1.0
    slow = price / price_ago(7200) - 1.0
    rets = [math.log(b[1] / a[1]) for a, b in zip(samples[-31:], samples[-30:])
            if a[1] > 0 and b[1] > 0]
    vol = statistics.pstdev(rets) if len(rets) > 2 else 0.0
    trend = 0.6 * fast + 0.4 * slow
    return trend / max(vol * math.sqrt(10), 1e-4), vol


class Bot:
    def __init__(self):
        self.state = {"n": 0, "entry": {}, "peak_equity": 0.0}
        if STATE_FILE.exists():
            try:
                self.state.update(json.loads(STATE_FILE.read_text()))
            except Exception as exc:
                log("state load failed, starting fresh:", exc)
        self.history = {s: deque(maxlen=240) for s in SYMBOLS}
        log("start perps", SYMBOLS, "commit8", COMMIT8, "counter", self.state["n"])

    def save(self):
        STATE_FILE.write_text(json.dumps(self.state, indent=2))

    def order(self, symbol, side, notional=None, qty=None):
        self.state["n"] += 1
        body = {"client_order_id": f"mf1.{COMMIT8}.{self.state['n']}",
                "symbol": symbol, "asset_class": ASSET_CLASS, "side": side,
                "type": "market", "time_in_force": TIME_IN_FORCE}
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        if qty is not None:
            body["qty"] = f"{qty:.8f}"
        self.save()
        resp = api("/v1/orders", body)
        order = resp.get("order", {})
        log("order", body["client_order_id"], side, symbol,
            notional or qty, "status", order.get("status"),
            "filled", order.get("filled_qty"))
        return resp

    def cycle(self):
        prices = fetch_mids()
        now = time.time()
        for symbol, price in prices.items():
            self.history[symbol].append((now, price))
        account = api("/v1/account")
        equity = float(account.get("equity") or 0.0)
        if equity <= 0:
            raise RuntimeError("equity unavailable")
        self.state["peak_equity"] = max(self.state["peak_equity"], equity)
        dd = 1.0 - equity / self.state["peak_equity"] if self.state["peak_equity"] else 0.0
        gross_cap = GROSS_CAP * (0.5 if dd > 0.015 else 1.0)

        positions = {}
        for item in api("/v1/positions").get("items", []):
            positions[str(item["symbol"])] = (
                float(item.get("qty") or 0.0),
                float(item["mark_price"]) if item.get("mark_price") else None)

        scored = {}
        for symbol in SYMBOLS:
            if symbol not in prices:
                continue
            score, vol = momentum_score(list(self.history[symbol]))
            scored[symbol] = (score, vol, prices[symbol])

        winners = sorted((s for s in scored if scored[s][0] > 0.4),
                         key=lambda s: scored[s][0], reverse=True)[:2]
        weights = {s: 1.0 / max(scored[s][1], 0.0008) for s in winners}
        total_w = sum(weights.values()) or 1.0
        targets = {s: min(PER_NAME_CAP, gross_cap * weights[s] / total_w)
                   for s in winners}

        for symbol, (score, vol, price) in scored.items():
            qty, mark = positions.get(symbol, (0.0, None))
            held_value = qty * (mark or price)
            entry = self.state["entry"].get(symbol)
            target_value = equity * targets.get(symbol, 0.0)
            if qty > 0 and entry and price < entry * (1.0 - STOP_LOSS):
                target_value = 0.0
                log("stop-loss", symbol, "entry", entry, "price", price)
            delta = target_value - held_value
            if abs(delta) < equity * MIN_TRADE_FRAC:
                continue
            try:
                if delta > 0:
                    self.order(symbol, "buy", notional=delta)
                    if qty <= 0:
                        self.state["entry"][symbol] = price
                elif qty > 0:
                    sell_qty = min(qty, abs(delta) / price)
                    self.order(symbol, "sell", qty=sell_qty)
                    if target_value == 0.0:
                        self.state["entry"].pop(symbol, None)
            except urllib.error.HTTPError as exc:
                log("order rejected", symbol, exc.code,
                    exc.read().decode(errors="replace")[:300])
            except Exception as exc:
                log("order failed", symbol, exc)
        self.save()
        log("cycle done equity", round(equity, 2), "scores",
            {s: round(v[0], 2) for s, v in scored.items()},
            "targets", {s: round(v, 3) for s, v in targets.items()})

    def run(self):
        while True:
            try:
                self.cycle()
            except Exception as exc:
                log("cycle error:", exc)
            if os.environ.get("ONCE") == "1":
                return 0
            time.sleep(POLL_SEC)


def main():
    if not KEY or len(COMMIT8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 2
    return Bot().run()


if __name__ == "__main__":
    raise SystemExit(main())
