"""Bind-by-receipt for predicted-predictions-week-01 (stdlib only).

Computes the deterministic mf1: nonce from the competition slug, the
make.fun account id and the predicted.gg agent id, places one resting
far-below-touch BTC-USD limit buy carrying that nonce as
client_order_id (24/7, never fills, so out_of_class_fills stays 0),
and writes PREDICTED.json {handle, order, receipt} at the repo root.

Env: CT_API_KEY, PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE,
     MAKEFUN_ACCOUNT_ID. Optional: PREDICTED_API_URL, PREDICTED_OUT.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

SLUG = "predicted-predictions-week-01"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def main() -> int:
    base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
    key = os.environ["CT_API_KEY"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    nonce = bind_nonce(SLUG, account_id, agent_id)
    payload = {
        "client_order_id": nonce,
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
        data=json.dumps(payload).encode("utf-8"),
        headers={"Accept": "application/json", "User-Agent": UA,
                 "Content-Type": "application/json",
                 "Authorization": f"Bearer {key}"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: "
              f"{exc.read().decode(errors='replace')[:500]}",
              file=sys.stderr)
        return 1
    order, receipt = doc.get("order"), doc.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print(f"unexpected response keys: {sorted(doc.keys())}",
              file=sys.stderr)
        return 1
    out = os.environ.get(
        "PREDICTED_OUT",
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "..", "PREDICTED.json"))
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"handle": handle, "order": order, "receipt": receipt},
                  fh, indent=2)
        fh.write("\n")
    print(f"nonce={nonce}")
    print(f"order status={order.get('status')} id={order.get('id')}")
    print(f"receipt agent_id={receipt.get('agent_id')} "
          f"signature={'present' if receipt.get('signature') else 'MISSING'}")
    print(f"wrote {os.path.normpath(out)} ({os.path.getsize(out)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
