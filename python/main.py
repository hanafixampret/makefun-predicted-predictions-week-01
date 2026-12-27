"""Sagara Calm Probability — live bot for predicted-predictions-week-01.

Race window 2026-12-26T23:47Z to 2027-01-02T23:47Z, scored by
annualized MPPM at gamma=10 over eight UTC daily splits. Gamma 10
punishes variance roughly five times its square, so this bot does not
hunt lottery contracts: it carries a diversified book of favorites
whose price grinds toward $1 as expiry approaches (theta carry),
sized small enough that one bad jump is survivable.

Two tiers, picked from the live predicted.gg instrument list matched
to Polymarket's public gamma/CLOB data (predicted.gg serves no
prices):

  Tier A, theta favorites: ask 0.978-0.9985, spread <= 0.01,
    1.5-45 days to resolution, 24h volume >= $15k. The
    favorite-longshot bias says the longshot side is systematically
    overpriced, so the model probability is 1 - 0.8*(1-ask); ranked
    by bias-adjusted theta yield per day. Held through resolution
    (that is where the carry is paid) unless the mid collapses
    below 0.90, which means news, not noise.
  Tier B, mid favorites: ask 0.62-0.93, spread <= 0.015, at least
    9 days to resolution (no binary jump inside the race), volume
    >= $20k. Take profit at entry +0.08, cut at entry -0.10.

At most 10 tier-A and 6 tier-B names, at most 2 per theme cluster
(Cuba, Iran, Bitcoin, ...), target weights 1.6% / 1.2% of equity,
so gross exposure stays near or below 23% of the $100k paper book.
Rebalance bands (top up below 70% of target, trim above 160%) keep
turnover, and therefore spread cost, low. No new buys after
2027-01-02T12:00Z; everything is flattened from 22:30Z that day so
the deadline reading sees cash, not marks. A daily guard stops adds
if equity is down 0.8% on the UTC day.

Every race order is tagged client_order_id=mf1.<commit8>.<n>; the
counter, entry marks, cooldowns and the token map persist in
BOT_STATE, written atomically after every order, so a restart never
replays an order id or rebuys a stopped-out name the same day.

Env: CT_API_KEY, RACE_COMMIT8 (required), PREDICTED_API_URL,
     BOT_STATE (default ./bot-state.json), BOT_DRY_RUN=1,
     POLL_INTERVAL_SEC (default 600).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc).timestamp()
NO_BUY_AFTER = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc).timestamp()
FLATTEN_FROM = datetime(2027, 1, 2, 22, 30, tzinfo=timezone.utc).timestamp()
POLL_SEC = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "600")))
UNIVERSE_TTL = 6 * 3600
MAX_A, MAX_B = 10, 6
WEIGHT_A, WEIGHT_B = 0.016, 0.012
CLUSTERS = ["CUBA", "IRAN", "RUSSIA", "UKRAINE", "BITCOIN", "FED",
            "TRUMP", "ISRAEL", "VENEZUELA", "FRENCH", "CHINA", "TAIWAN"]


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, headers: dict | None = None, payload=None,
              attempts: int = 3):
    """JSON over HTTPS with retries.

    predicted.gg truncates large chunked responses to Python's HTTP
    stack (the 92 KB instrument list never arrives whole), while
    curl reads them reliably, so curl is the transport when present
    and urllib is the fallback. Retrying a POST is safe for orders:
    client_order_id is unique and the venue refuses a reused one, so
    a retry cannot double-fill.
    """
    hdrs = {"Accept": "application/json", "User-Agent": UA}
    if headers:
        hdrs.update(headers)
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
    last = None
    for attempt in range(attempts):
        try:
            if shutil.which("curl"):
                return _curl_json(url, hdrs, payload)
            return _urllib_json(url, hdrs, payload)
        except RuntimeError:
            raise
        except (OSError, http.client.HTTPException, ValueError) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{url[:90]} failed after {attempts}: {last}")


def _curl_json(url: str, hdrs: dict, payload):
    cmd = ["curl", "-sS", "-m", "45", "-w", "\n%{http_code}"]
    for name, value in hdrs.items():
        cmd += ["-H", f"{name}: {value}"]
    stdin = None
    if payload is not None:
        cmd += ["--data-binary", "@-"]
        stdin = json.dumps(payload)
    cmd.append(url)
    proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True)
    if proc.returncode != 0:
        raise OSError(f"curl exit {proc.returncode}: {proc.stderr[:200]}")
    body, _, code = proc.stdout.rpartition("\n")
    if int(code) >= 400:
        raise RuntimeError(f"HTTP {code} {url[:90]}: {body[:400]}")
    return json.loads(body)


def _urllib_json(url: str, hdrs: dict, payload):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, headers=hdrs,
                                 method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:400]
        raise RuntimeError(f"HTTP {exc.code} {url[:90]}: {body}") from exc


def contract_symbol(slug: str, side: str, token: str) -> str:
    """predicted.gg symbol for one side of a Polymarket market."""
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()
        name = f"{name[:room - 9].rstrip('_')}_{digest[:8].upper()}"
    return name + suffix


def cluster_of(symbol: str) -> str:
    for word in CLUSTERS:
        if word in symbol:
            return word
    return symbol


class Bot:
    def __init__(self) -> None:
        self.base = os.environ.get(
            "PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        if not re.fullmatch(r"[0-9a-f]{8}", self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars")
        self.dry = os.environ.get("BOT_DRY_RUN") == "1"
        self.state_path = os.environ.get("BOT_STATE", "./bot-state.json")
        self.state = self._load()

    # -- state ------------------------------------------------------
    def _load(self) -> dict:
        try:
            with open(self.state_path) as fh:
                state = json.load(fh)
            state.setdefault("seq", 0)
            return state
        except (OSError, ValueError):
            return {"seq": 0, "entries": {}, "cooldown": {},
                    "tokens": {}, "targets": {}, "universe_at": 0,
                    "day": "", "day_equity": 0.0, "fills_seen": 0}

    def save(self) -> None:
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_path)

    # -- venue ------------------------------------------------------
    def api(self, path: str, payload=None):
        return http_json(self.base + path,
                         {"Authorization": f"Bearer {self.key}"}, payload)

    def account_positions(self):
        account = self.api("/v1/account")
        equity = float(account.get("equity") or 0)
        cash = float(account.get("cash") or 0)
        positions = {}
        for item in self.api("/v1/positions").get("items", []):
            qty = float(item.get("qty") or 0)
            if qty > 0:
                positions[str(item["symbol"])] = {
                    "qty": qty, "qty_text": str(item.get("qty"))}
        return equity, cash, positions

    def order(self, payload: dict, desc: str) -> bool:
        self.state["seq"] += 1
        cid = f"mf1.{self.commit8}.{self.state['seq']}"
        payload["client_order_id"] = cid
        self.save()  # burn the counter before sending: never replay
        if self.dry:
            log(f"DRY {desc} id={cid}")
            return True
        try:
            doc = self.api("/v1/orders", payload)
        except RuntimeError as exc:
            log(f"order refused {desc} id={cid}: {exc}")
            return False
        order = doc.get("order") or {}
        log(f"{desc} id={cid} status={order.get('status')} "
            f"filled_qty={order.get('filled_qty')}")
        return True

    def buy(self, symbol: str, notional: float) -> bool:
        return self.order(
            {"symbol": symbol, "asset_class": "prediction", "side": "buy",
             "type": "market", "notional": f"{notional:.2f}",
             "time_in_force": "gtc"},
            f"buy {symbol} ${notional:.2f}")

    def sell(self, symbol: str, qty_text: str, why: str) -> bool:
        return self.order(
            {"symbol": symbol, "asset_class": "prediction", "side": "sell",
             "type": "market", "qty": qty_text, "time_in_force": "gtc"},
            f"sell {symbol} qty={qty_text} ({why})")

    # -- market data ------------------------------------------------
    def refresh_universe(self) -> None:
        listed, cursor = [], ""
        while True:
            path = ("/v1/instruments?asset_class=prediction"
                    "&resolution_status=open&limit=500")
            if cursor:
                path += f"&cursor={cursor}"
            page = self.api(path)
            listed += [i["symbol"] for i in page["items"]
                       if i.get("tradable") and not i.get("close_only")]
            cursor = page.get("next_cursor") if page.get("has_more") else ""
            if not cursor:
                break
        wanted = set(listed)
        found = {}
        for offset in range(0, 1000, 100):
            markets = http_json(
                "https://gamma-api.polymarket.com/markets?active=true"
                "&closed=false&order=volume24hr&ascending=false"
                f"&limit=100&offset={offset}")
            for m in markets:
                tokens = m.get("positionIds" if m.get("version") == "v2"
                               else "clobTokenIds") or []
                if isinstance(tokens, str):
                    tokens = json.loads(tokens)
                if not m.get("slug") or len(tokens) != 2:
                    continue
                for side, token in zip(("YES", "NO"), tokens):
                    sym = contract_symbol(m["slug"], side, token)
                    if sym in wanted and sym not in found:
                        found[sym] = {
                            "token": token,
                            "vol24": float(m.get("volume24hr") or 0),
                            "liq": float(m.get("liquidityNum") or 0),
                            "end": m.get("endDate") or ""}
            if len(markets) < 100 or len(found) == len(wanted):
                break
        books = self.books([v["token"] for v in found.values()])
        now = time.time()
        tier_a, tier_b = [], []
        for sym, v in found.items():
            book = books.get(v["token"])
            if not book or not v["end"]:
                continue
            bid, ask = book
            spread = ask - bid
            try:
                ends = datetime.fromisoformat(
                    v["end"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            days = (ends - now) / 86400
            if (0.978 <= ask <= 0.9985 and spread <= 0.01
                    and 1.5 <= days <= 45 and v["vol24"] >= 15000
                    and v["liq"] >= 30000):
                # bias-adjusted theta yield per day
                edge = (1 - 0.8 * (1 - ask)) / ask - 1
                tier_a.append((edge / max(days, 1.0), sym, ask, days,
                               v["vol24"]))
            elif (0.62 <= ask <= 0.93 and spread <= 0.015 and days >= 9
                    and v["vol24"] >= 20000 and v["liq"] >= 50000):
                tier_b.append((v["vol24"], sym, ask, days, v["vol24"]))
        targets = {}
        for tier, rows, cap, weight, cluster_cap in (
                ("A", sorted(tier_a, reverse=True), MAX_A, WEIGHT_A, 2),
                ("B", sorted(tier_b, reverse=True), MAX_B, WEIGHT_B, 1)):
            per_cluster: dict[str, int] = {}
            picked = 0
            for _score, sym, ask, days, vol in rows:
                if picked >= cap:
                    break
                cluster = cluster_of(sym)
                if per_cluster.get(cluster, 0) >= cluster_cap:
                    continue
                per_cluster[cluster] = per_cluster.get(cluster, 0) + 1
                targets[sym] = {"tier": tier, "weight": weight}
                picked += 1
                log(f"target {tier} {sym} ask={ask:.3f} days={days:.1f} "
                    f"vol24={vol:.0f}")
        self.state["tokens"] = {s: v["token"] for s, v in found.items()}
        self.state["ends"] = {s: v["end"] for s, v in found.items()}
        self.state["targets"] = targets
        self.state["universe_at"] = now
        self.save()
        log(f"universe: {len(listed)} instruments, {len(found)} matched, "
            f"{len(targets)} targets")

    def books(self, tokens: list[str]) -> dict:
        out = {}
        uniq = list(dict.fromkeys(t for t in tokens if t))
        for i in range(0, len(uniq), 100):
            docs = http_json("https://clob.polymarket.com/books",
                             payload=[{"token_id": t}
                                      for t in uniq[i:i + 100]])
            for doc in docs:
                bids = [float(x["price"]) for x in doc.get("bids") or []]
                asks = [float(x["price"]) for x in doc.get("asks") or []]
                if bids and asks:
                    out[doc["asset_id"]] = (max(bids), min(asks))
        return out

    def prices(self, symbols: list[str]) -> dict:
        tokens = self.state.get("tokens", {})
        books = self.books([tokens[s] for s in symbols if s in tokens])
        return {s: books[tokens[s]] for s in symbols
                if tokens.get(s) in books}

    # -- strategy ---------------------------------------------------
    def cycle(self) -> None:
        now = time.time()
        equity, cash, positions = self.account_positions()
        if equity <= 0:
            raise RuntimeError("equity unavailable")
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self.state.get("day") != day:
            self.state["day"] = day
            self.state["day_equity"] = equity
            self.save()
        day_ret = equity / self.state["day_equity"] - 1 \
            if self.state.get("day_equity") else 0.0
        if now - self.state.get("universe_at", 0) > UNIVERSE_TTL \
                and now < NO_BUY_AFTER:
            self.refresh_universe()
        targets = self.state.get("targets", {})
        symbols = list(dict.fromkeys([*positions, *targets]))
        books = self.prices(symbols)
        gross = sum(positions[s]["qty"] * (books[s][0] + books[s][1]) / 2
                    for s in positions if s in books)
        log(f"equity={equity:.2f} cash={cash:.2f} positions="
            f"{len(positions)} gross={gross:.2f} "
            f"({gross / equity:.1%}) day_ret={day_ret:+.3%} "
            f"seq={self.state['seq']} dry={self.dry}")

        entries = self.state.setdefault("entries", {})
        cooldown = self.state.setdefault("cooldown", {})
        flatten = now >= FLATTEN_FROM

        # exits first: news collapse, stops, take profits, flatten
        for sym, pos in list(positions.items()):
            book = books.get(sym)
            mid = (book[0] + book[1]) / 2 if book else None
            entry = entries.get(sym, {}).get("mid")
            if entry is None and mid is not None:
                entries[sym] = {"mid": mid, "at": now}
                entry = mid
            tier = targets.get(sym, {}).get("tier", "?")
            why = None
            if flatten:
                why = "flatten before deadline"
            elif mid is not None and tier == "A" and mid < 0.90:
                why = f"tier-A collapse mid={mid:.3f}"
            elif mid is not None and entry is not None \
                    and mid <= entry - 0.10:
                why = f"stop mid={mid:.3f} entry={entry:.3f}"
            elif mid is not None and entry is not None \
                    and tier == "B" and mid >= entry + 0.08:
                why = f"take-profit mid={mid:.3f} entry={entry:.3f}"
            elif mid is not None and tier == "A" and mid >= 0.999:
                why = f"certainty reached mid={mid:.3f}"
            if why and self.sell(sym, pos["qty_text"], why):
                entries.pop(sym, None)
                if "stop" in why or "collapse" in why:
                    cooldown[sym] = now + 86400
                positions.pop(sym, None)
                self.save()
        if flatten or now >= NO_BUY_AFTER:
            if now >= RACE_END:
                log("race window over; idling")
            return
        if day_ret < -0.008:
            log("daily guard: down >0.8% today, no adds")
            return

        # entries / top-ups inside rebalance bands
        for sym, tgt in targets.items():
            if cooldown.get(sym, 0) > now:
                continue
            book = books.get(sym)
            if not book:
                continue
            bid, ask = book
            if ask - bid > 0.02 or ask >= 0.999:
                continue
            mid = (bid + ask) / 2
            target_value = equity * tgt["weight"]
            pos = positions.get(sym)
            value = pos["qty"] * mid if pos else 0.0
            if value > target_value * 1.6 and pos:
                excess_qty = (value - target_value) / mid
                qty_text = f"{math.floor(excess_qty * 100) / 100:.2f}"
                if float(qty_text) > 0:
                    self.sell(sym, qty_text, "trim above band")
                continue
            if value >= target_value * 0.7:
                continue
            notional = min(target_value - value, equity * 0.25,
                           max(cash - equity * 0.6, 0.0))
            if notional < 200:
                continue
            if self.buy(sym, notional):
                cash -= notional
                if sym not in entries:
                    entries[sym] = {"mid": ask, "at": now}
                self.save()

    def run(self) -> int:
        log(f"Sagara Calm Probability up: commit8={self.commit8} "
            f"dry={self.dry} poll={POLL_SEC}s state={self.state_path} "
            f"seq={self.state['seq']}")
        once = os.environ.get("ONCE") == "1"
        while True:
            try:
                self.cycle()
            except Exception as exc:  # keep the book alive through blips
                log(f"cycle error: {exc}")
            if once:
                return 0
            time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(Bot().run())
