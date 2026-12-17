"""Opt-in Alpaca historical evidence. Offline by default. No broker endpoints."""
from datetime import date, datetime, timezone
from hashlib import sha256
import json
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

import pandas as pd

from .calendar_v085 import ET
from .session_dates_v084 import calendar

SYMBOLS = ("SPY", "QQQ")
ACTIONS = "/v1/corporate-actions"
QUOTES = {s: f"/v2/stocks/{s}/quotes" for s in SYMBOLS}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _pages(path, params, credentials, opener=None):
    if path not in (ACTIONS, *QUOTES.values()):
        raise ValueError("Unsupported data route")
    key, secret = credentials
    open_request = opener or build_opener(_NoRedirect()).open
    tokens = set()
    for _ in range(100):
        url = "https://data.alpaca.markets" + path + "?" + urlencode(params)
        req = Request(url, headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret,
                                    "Accept": "application/json"}, method="GET")
        try:
            with open_request(req, timeout=30) as response:
                payload = json.load(response)
        except (HTTPError, URLError, TimeoutError) as exc:
            raise RuntimeError(f"Historical evidence request failed ({getattr(exc, 'code', 'network')})") from None
        if not isinstance(payload, dict):
            raise ValueError("Invalid historical response")
        yield payload
        token = payload.get("next_page_token")
        if token is None:
            return
        if not isinstance(token, str) or not token or token in tokens:
            raise ValueError("Invalid or repeated pagination token")
        tokens.add(token)
        params = dict(params, page_token=token)
    raise ValueError("Incomplete historical pagination")


def _write(path, data):
    content = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    with path.open("xb") as stream:
        stream.write(content)
    return sha256(content).hexdigest()


def collect_actions(folder, start, end, hashes, credentials, opener=None):
    """Store historical records separately from the decision-time actions.json."""
    params = dict(symbols=",".join(SYMBOLS), start=start, end=end, limit=1000,
                  sort="asc", data_quality="all")
    groups = {}
    for payload in _pages(ACTIONS, params, credentials, opener):
        page = payload.get("corporate_actions")
        if not isinstance(page, dict):
            raise ValueError("Expected corporate action groups")
        for kind, rows in page.items():
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError("Malformed corporate action group")
            groups.setdefault(kind, []).extend(rows)
    evidence = {"schema": "quantdesk.provider_actions.v1", "request": params,
                "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                "daily_sha256": hashes, "records": groups}
    return _write(folder / "provider_actions.json", evidence)


def review_actions(folder, snapshot):
    """Keep late historical records available for reconciliation without inventing first receipt."""
    raw = (folder / "provider_actions.json").read_bytes()
    if sha256(raw).hexdigest() != snapshot.get("provider_actions_sha256"):
        raise ValueError("Unpinned or changed action evidence")
    evidence = json.loads(raw)
    if (evidence["schema"] != "quantdesk.provider_actions.v1" or evidence["daily_sha256"] != snapshot["hashes"]
            or any(evidence["request"][k] != snapshot[k] for k in ("start", "end"))):
        raise ValueError("Action evidence belongs to another snapshot")
    found, seen, issues = {}, set(), []
    for kind, records in evidence["records"].items():
        for row in records:
            if kind != "cash_dividends":
                issues.append("review_" + kind)
                continue
            symbol, identifier = row["symbol"], row["id"]
            ex, pay = date.fromisoformat(row["ex_date"]), date.fromisoformat(row["payable_date"])
            rate = float(row["rate"])
            if (symbol not in SYMBOLS or not identifier or identifier in seen
                    or (symbol, ex.isoformat()) in found or row.get("currency") != "USD"
                    or not math.isfinite(rate) or rate <= 0 or pay < ex
                    or not snapshot["start"] <= ex.isoformat() <= snapshot["end"]
                    or len(calendar().sessions_in_range(ex, ex)) != 1):
                raise ValueError("Ambiguous or incomplete cash distribution")
            seen.add(identifier)
            found[symbol, ex.isoformat()] = {"id": identifier, "rate": rate, "pay_date": pay.isoformat()}
    for s in SYMBOLS:
        if not any(k[0] == s for k in found):
            issues.append("missing_distributions_" + s)
    return {"sha256": snapshot["provider_actions_sha256"], "retrieved_at_utc": evidence["retrieved_at_utc"],
            "cash_dividends": [{"symbol": s, "ex_date": d, **found[s, d]} for s, d in sorted(found)],
            "review": sorted(set(issues)), "verified_first_receipt": False}


def _clock(day, hhmmss):
    return pd.Timestamp(f"{day} {hhmmss}", tz=ET).tz_convert("UTC")


def _quote_window(rows, start, stop, eligible_after):
    """Defer ties and invalid markets. Never use an official close as a quote."""
    rejected = 0
    first = previous = candidate = None
    for row in rows:
        t = pd.Timestamp(row["t"])
        if t.tzinfo is None or t < start or t > stop or (previous is not None and t < previous):
            raise ValueError("Off-window or unordered quote")
        if t == previous:
            if candidate is not None:
                candidate = None
                rejected += 1
            rejected += 1
            continue
        if first is None and candidate is not None:
            first = candidate
        previous, candidate = t, None
        bid, ask, bs, size = (float(row[key]) for key in ("bp", "ap", "bs", "as"))
        if (not all(math.isfinite(x) and x > 0 for x in (bid, ask, bs, size))
                or ask <= bid or t <= eligible_after or t >= stop):
            rejected += 1
            continue
        candidate = {"timestamp": t.tz_convert("UTC").isoformat(), "bid": bid, "ask": ask}
    return {"rows": len(rows), "excluded": rejected, "first": first or candidate}


def effective_price(quote, side, extra_bp=1.0):
    if side not in ("buy", "sell") or not math.isfinite(extra_bp) or not 0 <= extra_bp <= 100:
        raise ValueError("Invalid side or extra cost")
    bid, ask = quote["bid"], quote["ask"]
    if not 0 < bid < ask or not math.isfinite(ask):
        raise ValueError("Invalid spread")
    extra = (bid + ask) / 2 * extra_bp / 10000
    return ask + extra if side == "buy" else bid - extra


def quote_review(day, windows):
    entry = _clock(day, "15:30:00")
    last = _clock(day, "15:59:30")
    # Explicitly modeled 200 ms receipt delay plus 50 ms decision latency.
    a = _quote_window(windows["entry"], entry, entry + pd.Timedelta(5, unit="s"),
                      entry + pd.Timedelta(250, unit="ms"))
    b = _quote_window(windows["exit"], last, _clock(day, "16:00:00"), last)
    return {"entry": a, "exit": b, "modeled_delay_ms": 250, "extra_bp_per_side": 1,
            "buy_proxy": effective_price(a["first"], "buy") if a["first"] else None,
            "sell_proxy": effective_price(b["first"], "sell") if b["first"] else None,
            "status": "no_entry" if not a["first"] else "missed_exit" if not b["first"] else "paired"}


def collect_quotes(folder, day, credentials, opener=None):
    d = date.fromisoformat(day)
    if d >= datetime.now(ET).date() or calendar().session_close(day) != _clock(day, "16:00:00"):
        raise ValueError("Quote review requires a completed full XNYS session")
    folder.mkdir(parents=True, exist_ok=False)
    manifest = {"schema": "quantdesk.quote_sample.v1", "day": day, "feed": "sip", "symbols": {},
                "scope": "Two quote windows only. Conditions and actual fills are unverified."}
    for symbol in SYMBOLS:
        windows = {}
        for name, lo, hi in (("entry", "15:30:00", "15:30:05"), ("exit", "15:59:30", "16:00:00")):
            params = dict(start=_clock(day, lo).isoformat(), end=_clock(day, hi).isoformat(),
                          feed="sip", limit=10000, sort="asc")
            rows = windows[name] = []
            for page in _pages(QUOTES[symbol], params, credentials, opener):
                if page.get("symbol", symbol) != symbol or "quotes" not in page:
                    raise ValueError("Wrong quote response")
                values = page["quotes"]
                if values is None and page.get("next_page_token") is None:
                    values = []
                if not isinstance(values, list):
                    raise ValueError("Malformed quotes")
                rows.extend(values)
        summary = quote_review(day, windows)
        summary["sha256"] = _write(folder / f"{symbol}.quotes.json", windows)
        manifest["symbols"][symbol] = summary
    manifest["retrieved_at_utc"] = datetime.now(timezone.utc).isoformat()
    _write(folder / "quotes.json", manifest)
    return manifest


def verify_quotes(folder):
    manifest = json.loads((folder / "quotes.json").read_bytes())
    day = manifest["day"]
    if (manifest["schema"] != "quantdesk.quote_sample.v1" or manifest["feed"] != "sip"
            or set(manifest["symbols"]) != set(SYMBOLS) or calendar().session_close(day) != _clock(day, "16:00:00")):
        raise ValueError("Invalid SIP quote manifest")
    for symbol in SYMBOLS:
        raw = (folder / f"{symbol}.quotes.json").read_bytes()
        expected = quote_review(day, json.loads(raw))
        expected["sha256"] = sha256(raw).hexdigest()
        if expected != manifest["symbols"][symbol]:
            raise ValueError("Quote evidence or summary changed")
    return manifest
