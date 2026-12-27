#!/usr/bin/env python3
"""Bind-by-receipt for predicted-predictions-week-01.

Places one resting BTC-USD limit buy at $1 (qty 0.0001, gtc) whose
client_order_id is the deterministic make.fun bind nonce
  mf1: + base32(sha256("makefun predicted bind v1\\n<slug>\\n<account>\\n<agent>"))[:40]
It never fills, so it adds no out-of-class fill. Writes PREDICTED.json
({handle, order, receipt}) at the repo root.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
SLUG = "predicted-predictions-week-01"


def nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    encoded = base64.b32encode(hashlib.sha256(preimage).digest()).decode().rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def main() -> int:
    key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    base = os.environ.get("PREDICTED_API_URL") or "https://api.predicted.gg"
    payload = {
        "client_order_id": nonce(account_id, agent_id),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/orders",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key}", "User-Agent": UA,
                 "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        accepted = json.loads(resp.read().decode())
    out = {"handle": handle, "order": accepted["order"], "receipt": accepted["receipt"]}
    Path(__file__).with_name("PREDICTED.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"bound handle={handle} order={accepted['order']['id']} nonce={payload['client_order_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
