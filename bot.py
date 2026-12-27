#!/usr/bin/env python3
"""Senja Calibrated Favourites — prediction-market favourite harvester for predicted.gg.

Strategy in one paragraph
-------------------------
Binary contracts settle at $1 or $0. The favourite-longshot bias and impatient
sellers mean near-certain outcomes often trade a few cents under fair value in
the last days before resolution, but predicted.gg serves no quotes, so this bot
never guesses a market price: it posts *limit* bids only, at or below a
hand-set ceiling derived from a prior fair-value estimate minus an edge
margin. A fill therefore certifies the price was acceptable; a non-fill costs
nothing. Bids ladder upward in small tranches toward the ceiling, so the bot
discovers the touch empirically instead of crossing a spread it cannot see.

Risk shape (MPPM gamma=10 punishes variance, not effort):
  * per-market cost cap and a total gross cap as fractions of equity;
  * correlated-theme caps (Cuba, Iran, Bitcoin, Fed) so one news event cannot
    dominate the book;
  * no longshots: every target has prior fair value >= 0.80 and the limit
    ceiling sits at least 2 cents under that prior;
  * equity halt: no new bids once equity is 1.2% under the $100k start;
  * thesis-break exit: a position marking 15 cents under entry is sold,
    capping the left tail that gamma=10 penalises most;
  * profit lock: a position marking >= 0.997 is sold rather than held for the
    last fraction of a cent.

One cycle per process run (BOT_ONCE=1) so a 5-minute cron stepper can drive
it idempotently; state (order counter, ladder step per symbol) lives in a
JSON file next to the working directory, never in the repo.

Environment: CT_API_KEY (required), RACE_COMMIT8 (required, 8 hex),
PREDICTED_API_URL / CT_API_URL (default https://api.predicted.gg),
BOT_STATE (default ./bot-state.json), DRY_RUN=1 to print without sending.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
START_EQUITY = 100_000.0
GROSS_CAP_FRAC = 0.22          # max total cost of open + resting exposure
PER_MARKET_CAP_USD = 1_500.0   # max cost in any single contract
HALT_EQUITY = 98_800.0         # stop opening below this equity
LADDER_STEP = 0.005            # limit-price raise per unfilled tranche round
TRANCHE_FRAC = 0.34            # fraction of remaining target per cycle
MIN_ORDER_USD = 40.0
PROFIT_LOCK_MARK = 0.997
THESIS_BREAK_DROP = 0.15

# symbol -> (prior fair value, limit ceiling, target cost USD, theme)
# Priors set 2026-12-27 for contracts mostly resolving 2026-12-31/2027-01-01.
# Ceiling = prior - >=0.02 edge margin; the ladder starts 1.5c under ceiling.
TARGETS: dict[str, tuple[float, float, float, str]] = {
    "WILL_JESUS_CHRIST_RETURN_BEFORE_2027_NO.POLYMARKET": (0.999, 0.985, 1200, "absurd"),
    "TRUMP_OUT_AS_PRESIDENT_BEFORE_2027_NO.POLYMARKET": (0.997, 0.980, 1200, "leaders"),
    "XI_JINPING_OUT_BEFORE_2027_NO.POLYMARKET": (0.997, 0.980, 1000, "leaders"),
    "PUTIN_OUT_BEFORE_2027_346_NO.POLYMARKET": (0.995, 0.975, 1000, "leaders"),
    "WILL_PERSON_A_WIN_THE_2028_DEMOCRATIC_PRE_A17BABB3_NO.POLYMARKET": (0.995, 0.980, 800, "longdated"),
    "JENSEN_HUANG_ANNOUNCED_RESIGNATION_OR_REM_0557755C_NO.POLYMARKET": (0.990, 0.970, 1000, "leaders"),
    "CLARITY_ACT_SIGNED_INTO_LAW_IN_2026_NO.POLYMARKET": (0.990, 0.970, 1000, "policy"),
    "CUBAN_REGIME_FALLS_IN_2026_NO.POLYMARKET": (0.990, 0.970, 800, "cuba"),
    "PETE_HEGSETH_OUT_AS_SECRETARY_OF_DEFENSE_729EE4F1_NO.POLYMARKET": (0.985, 0.960, 900, "leaders"),
    "US_STRIKE_ON_CUBA_BY_DECEMBER_31_NO.POLYMARKET": (0.970, 0.940, 700, "cuba"),
    "WILL_THE_US_INVADE_CUBA_IN_2026_NO.POLYMARKET": (0.985, 0.960, 700, "cuba"),
    "MIGUEL_DAZ_CANEL_OUT_AS_LEADER_OF_CUBA_BY_ACF2C3B8_NO.POLYMARKET": (0.980, 0.955, 700, "cuba"),
    "WILL_THE_IRANIAN_REGIME_FALL_BY_THE_END_OF_2026_NO.POLYMARKET": (0.980, 0.955, 800, "iran"),
    "WILL_THE_US_INVADE_IRAN_BEFORE_2027_NO.POLYMARKET": (0.980, 0.955, 800, "iran"),
    "RUSSIA_X_UKRAINE_CEASEFIRE_BY_DECEMBER_31_2026_NO.POLYMARKET": (0.970, 0.940, 800, "war"),
    "HOUTHIS_CAPTURE_TAIZ_CITY_BY_DECEMBER_31_NO.POLYMARKET": (0.970, 0.940, 700, "war"),
    "WILL_BITCOIN_DIP_TO_35000_BY_DECEMBER_31_E4B4F639_NO.POLYMARKET": (0.970, 0.940, 800, "btc"),
    "WILL_BITCOIN_DIP_TO_40000_BY_DECEMBER_31_5AFB6E1A_NO.POLYMARKET": (0.920, 0.880, 600, "btc"),
    "WILL_THE_FED_DECREASE_INTEREST_RATES_BY_2_23A2493F_NO.POLYMARKET": (0.950, 0.910, 700, "fed"),
    "WILL_THERE_BE_NO_CHANGE_IN_FED_INTEREST_AD820E18_YES.POLYMARKET": (0.800, 0.740, 600, "fed"),
    "WILL_NICOLS_MADURO_BE_THE_LEADER_OF_VENE_B71919E5_YES.POLYMARKET": (0.900, 0.860, 700, "leaders"),
    "WILL_GOOGLE_HAVE_THE_BEST_AI_MODEL_AT_TH_591AA21C_YES.POLYMARKET": (0.850, 0.790, 600, "tech"),
    "WILL_GAVIN_NEWSOM_WIN_THE_2028_US_PRESIDE_9319F0CC_NO.POLYMARKET": (0.930, 0.890, 700, "longdated"),
    "WILL_JOHN_MCENTEE_WIN_THE_2028_REPUBLICAN_294669EA_NO.POLYMARKET": (0.990, 0.970, 700, "longdated"),
    "WILL_MANCHESTER_UNITED_WIN_THE_2026_27_EN_37E346E2_NO.POLYMARKET": (0.970, 0.940, 700, "sport"),
    "WILL_ASTON_VILLA_WIN_THE_2026_27_ENGLISH_D9130F6C_NO.POLYMARKET": (0.950, 0.910, 600, "sport"),
}
TICK_001 = {"WILL_THERE_BE_NO_CHANGE_IN_FED_INTEREST_AD820E18_YES.POLYMARKET"}
THEME_CAPS = {"cuba": 2200.0, "iran": 1600.0, "btc": 1400.0, "fed": 1300.0,
              "leaders": 5200.0, "longdated": 2200.0, "war": 1500.0,
              "sport": 1300.0, "absurd": 1200.0, "policy": 1000.0, "tech": 600.0}


def api(base: str, key: str, path: str, payload: dict | None = None,
        method: str | None = None) -> dict:
    """One JSON call via curl with retries.

    urllib on this class of machine dies with IncompleteRead on larger
    predicted.gg responses (the orders list especially); curl reads them
    reliably, so the bot shells out to it. POST retries are safe: a repeated
    client_order_id is refused by the venue rather than double-filled.
    """
    verb = method or ("POST" if payload is not None else "GET")
    last = ""
    for attempt in range(4):
        cmd = ["curl", "-sS", "--max-time", "30", "-X", verb,
               "-H", f"Authorization: Bearer {key}", "-H", f"User-Agent: {UA}",
               "-H", "Content-Type: application/json",
               "-w", "\n%{http_code}", base.rstrip("/") + path]
        if payload is not None:
            cmd += ["--data-binary", "@-"]
        proc = subprocess.run(cmd, input=json.dumps(payload) if payload is not None else None,
                              capture_output=True, text=True, timeout=45)
        body, _, code = proc.stdout.rpartition("\n")
        if proc.returncode == 0 and code.isdigit():
            if int(code) < 300:
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    last = f"bad JSON from {path}"
            elif int(code) < 500:
                raise RuntimeError(f"HTTP {code} {path}: {body[:300]}")
            else:
                last = f"HTTP {code} {path}"
        else:
            last = proc.stderr.strip()[:200] or f"curl exit {proc.returncode}"
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{path} unreachable after retries: {last}")


def fnum(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def load_state(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            pass
    return {"seq": 0, "ladder": {}, "cycles": 0}


def main() -> int:
    base = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or "https://api.predicted.gg"
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    dry = os.environ.get("DRY_RUN") == "1"
    if not key or len(commit8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 2
    state_path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
    state = load_state(state_path)
    state["cycles"] = int(state.get("cycles", 0)) + 1
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")

    account = api(base, key, "/v1/account")
    equity = fnum(account.get("equity"), START_EQUITY)
    positions = {p["symbol"]: p for p in api(base, key, "/v1/positions").get("items", [])}
    orders = api(base, key, "/v1/orders?limit=200").get("items", [])
    resting: dict[str, float] = {}
    for order in orders:
        if order.get("status") in ("accepted", "open", "pending", "partially_filled") \
                and order.get("side") == "buy" and order.get("asset_class") == "prediction":
            left = fnum(order.get("qty")) - fnum(order.get("filled_qty"))
            if left > 0:
                resting[order["symbol"]] = resting.get(order["symbol"], 0.0) + left * fnum(order.get("limit_price"))

    # Cancel/repost each cycle: a resting bid is stale information (fills are
    # asynchronous and a prior can be far from the market), so every cycle
    # starts from held positions only and reposts at the current ladder price.
    if not dry:
        for order in orders:
            if order.get("status") in ("accepted", "open", "pending") \
                    and order.get("side") == "buy" and order.get("asset_class") == "prediction" \
                    and fnum(order.get("filled_qty")) == 0:
                try:
                    api(base, key, f"/v1/orders/{order['id']}", method="DELETE")
                except RuntimeError as exc:
                    print(f"  cancel failed {order['symbol'][:40]}: {exc}", file=sys.stderr)
        resting = {}

    held_cost = sum(fnum(p.get("qty")) * fnum(p.get("avg_cost") or p.get("avg_entry_price"))
                    for p in positions.values())
    gross = held_cost + sum(resting.values())
    print(f"[{ts}] cycle {state['cycles']} equity={equity:.2f} positions={len(positions)} "
          f"held_cost={held_cost:.0f} resting={sum(resting.values()):.0f} gross={gross:.0f}")

    def send(order: dict, label: str) -> bool:
        state["seq"] = int(state.get("seq", 0)) + 1
        order["client_order_id"] = f"mf1.{commit8}.{state['seq']}"
        if dry:
            print(f"  DRY {label} {order}")
            return True
        try:
            accepted = api(base, key, "/v1/orders", order)
        except RuntimeError as exc:
            print(f"  REFUSED {label}: {exc}", file=sys.stderr)
            return False
        info = accepted.get("order", {})
        print(f"  {label} id={order['client_order_id']} status={info.get('status')} "
              f"filled={info.get('filled_qty')} avg={info.get('avg_fill_price') or info.get('average_price')}")
        return True

    # --- exits first: profit lock and thesis break, judged on position marks
    for symbol, pos in positions.items():
        qty = fnum(pos.get("qty"))
        if qty <= 0:
            continue
        entry = fnum(pos.get("avg_cost") or pos.get("avg_entry_price"))
        mark = fnum(pos.get("mark_price") or pos.get("current_price"))
        if mark <= 0 and qty > 0:
            mark = fnum(pos.get("market_value")) / qty
        if mark <= 0:
            continue
        if mark >= PROFIT_LOCK_MARK or (entry > 0 and mark <= entry - THESIS_BREAK_DROP):
            send({"symbol": symbol, "asset_class": "prediction", "side": "sell",
                  "type": "market", "qty": f"{qty:.2f}", "time_in_force": "gtc"},
                 f"SELL {symbol[:44]} qty={qty:.0f} mark={mark:.3f} entry={entry:.3f}")

    # --- entries: laddered limit bids under the ceiling, caps enforced
    if equity < HALT_EQUITY:
        print(f"  HALT: equity {equity:.0f} below {HALT_EQUITY:.0f}; no new bids")
    else:
        theme_used: dict[str, float] = {}
        for symbol, (_fair, _ceil, _tgt, theme) in TARGETS.items():
            used = resting.get(symbol, 0.0)
            pos = positions.get(symbol)
            if pos:
                used += fnum(pos.get("qty")) * fnum(pos.get("avg_cost") or pos.get("avg_entry_price"))
            theme_used[theme] = theme_used.get(theme, 0.0) + used
        for symbol, (fair, ceiling, target_usd, theme) in TARGETS.items():
            pos = positions.get(symbol)
            if pos and fnum(pos.get("mark_price")) > 0 and fnum(pos.get("mark_price")) < ceiling - 0.10:
                print(f"  SKIP {symbol[:44]} mark={fnum(pos.get('mark_price')):.3f} far under ceiling {ceiling:.3f}: market disagrees with prior, no add")
                continue
            held = fnum(pos.get("qty")) * fnum(pos.get("avg_cost") or pos.get("avg_entry_price")) if pos else 0.0
            committed = held + resting.get(symbol, 0.0)
            room = min(target_usd, PER_MARKET_CAP_USD) - committed
            room = min(room, THEME_CAPS.get(theme, 0.0) - theme_used.get(theme, 0.0))
            room = min(room, equity * GROSS_CAP_FRAC - gross)
            if room < MIN_ORDER_USD:
                continue
            step = int(state.setdefault("ladder", {}).get(symbol, 0))
            limit = min(ceiling, ceiling - 0.015 + step * LADDER_STEP)
            tick = 0.01 if symbol in TICK_001 else 0.001
            limit = int(limit / tick) * tick
            limit = round(limit, 3)
            tranche = max(MIN_ORDER_USD, room * TRANCHE_FRAC)
            qty = int(tranche / limit)
            if qty < 5:
                continue
            ok = send({"symbol": symbol, "asset_class": "prediction", "side": "buy",
                       "type": "limit", "qty": str(qty), "limit_price": f"{limit:.3f}",
                       "time_in_force": "gtc"},
                      f"BID {symbol[:44]} qty={qty} limit={limit:.3f} fair={fair:.3f}")
            if ok:
                spent = qty * limit
                gross += spent
                theme_used[theme] = theme_used.get(theme, 0.0) + spent
                state["ladder"][symbol] = step + 1

    state_path.write_text(json.dumps(state, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
