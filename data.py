"""Market data adapters for the DEX plugin.

BSC/PancakeSwap is served from GeckoTerminal's public API with an on-chain
reserve fallback.  Base has no third-party indexer entry for this token, so the
Base venue is read directly from the pool contract and its ERC-20 transfers.
"""

import asyncio
import json
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .config import (
    DEFAULT_TIMEFRAME,
    EXCHANGES,
    TIMEFRAMES,
    get_exchange,
    normalize_slug,
    normalize_timeframe,
    public_exchange,
    public_exchanges,
)

USER_AGENT = "YadaCoinDex/1.0 (+https://yadacoin.io)"
GECKO_BASE = "https://api.geckoterminal.com/api/v2"

SELECTOR_GET_RESERVES = "0x0902f1ac"
SELECTOR_TOKEN0 = "0x0dfe1681"
SELECTOR_TOKEN1 = "0xd21220a7"
SELECTOR_TOTAL_SUPPLY = "0x18160ddd"
SELECTOR_BALANCE_OF = "0x70a08231"
POOL_RESERVE_USDC = "0x5eb94d2a"
POOL_RESERVE_WYDA = "0x80cf21ce"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

_CACHE = {}
_CACHE_LOCK = threading.Lock()

_BLOCK_TS = {}
_BLOCK_TS_LOCK = threading.Lock()

_BASE_STATE = {
    "running": False,
    "incremental": False,
    "done": False,
    "error": None,
    "from_block": None,
    "to_block": None,
    "trades": 0,
    "updated_at": None,
    "last_run": 0,
}
_BASE_LOCK = threading.Lock()


def _cache_get(key, ttl):
    now = time.monotonic()
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if not item:
            return None
        value, expires = item
        if now > expires:
            _CACHE.pop(key, None)
            return None
        return value


def _cache_set(key, value, ttl):
    with _CACHE_LOCK:
        _CACHE[key] = (value, time.monotonic() + max(1, int(ttl)))


def _safe_float(value, default=None):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _http_json(url, timeout=12, headers=None):
    request_headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8", "replace")
    return json.loads(body or "{}")


def _rpc_urls(exchange, config=None):
    chain = (exchange.get("chain") or "").lower()
    override = None
    if config is not None:
        if chain == "bsc":
            override = getattr(config, "dex_bsc_rpc", None)
        elif chain == "base":
            override = getattr(config, "dex_base_rpc", None)
    if isinstance(override, str):
        override = [item.strip() for item in override.split(",") if item.strip()]
    if override:
        return list(override)
    return list(exchange.get("rpc") or [])


def _rpc_call(exchange, method, params, config=None, timeout=15):
    urls = _rpc_urls(exchange, config)
    last_error = None
    payload = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    ).encode("utf-8")
    for url in urls:
        try:
            request = urllib.request.Request(
                url,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": USER_AGENT,
                },
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = json.loads(response.read().decode("utf-8", "replace") or "{}")
            if body.get("error"):
                raise RuntimeError(str(body["error"]))
            return body.get("result")
        except Exception as exc:  # try the next public endpoint
            last_error = exc
    raise RuntimeError(str(last_error) if last_error else "rpc unavailable")


def _eth_call(exchange, to, data, config=None):
    return _rpc_call(
        exchange, "eth_call", [{"to": to, "data": data}, "latest"], config=config
    )


def _word_int(value):
    text = str(value or "0x0")
    if text.startswith("0x"):
        text = text[2:]
    if not text:
        return 0
    return int(text, 16)


def _address_arg(address):
    text = str(address or "").lower()
    if text.startswith("0x"):
        text = text[2:]
    return text.rjust(64, "0")


def _topic_address(topic):
    text = str(topic or "")
    if text.startswith("0x"):
        text = text[2:]
    return "0x" + text[-40:].lower()


def _iso_seconds(value):
    text = str(value or "").strip()
    if not text:
        return 0
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return int(datetime.fromisoformat(text).timestamp())
    except Exception:
        return 0


def _onchain_reserves(exchange, config=None):
    pool = exchange["pool"]
    base = exchange["base"]
    quote = exchange["quote"]
    mode = exchange.get("reserves")
    if mode == "uniswap_v2":
        token0 = str(_eth_call(exchange, pool, SELECTOR_TOKEN0, config=config) or "")
        token1 = str(_eth_call(exchange, pool, SELECTOR_TOKEN1, config=config) or "")
        raw = str(_eth_call(exchange, pool, SELECTOR_GET_RESERVES, config=config) or "")
        data = raw[2:] if raw.startswith("0x") else raw
        if len(data) < 128:
            raise RuntimeError("invalid reserve response")
        reserve0 = int(data[0:64], 16)
        reserve1 = int(data[64:128], 16)
        token0 = _topic_address(token0)
        token1 = _topic_address(token1)
        if token0 == base["address"].lower():
            base_raw, quote_raw = reserve0, reserve1
        elif token1 == base["address"].lower():
            base_raw, quote_raw = reserve1, reserve0
        else:
            raise RuntimeError("pool tokens do not match market")
    elif mode == "yada_pool":
        quote_raw = _word_int(_eth_call(exchange, pool, POOL_RESERVE_USDC, config=config))
        base_raw = _word_int(_eth_call(exchange, pool, POOL_RESERVE_WYDA, config=config))
    else:
        raise RuntimeError("unsupported reserve adapter")

    base_amount = base_raw / (10 ** int(base["decimals"]))
    quote_amount = quote_raw / (10 ** int(quote["decimals"]))
    return {
        "base_raw": base_raw,
        "quote_raw": quote_raw,
        "base": base_amount,
        "quote": quote_amount,
    }


def _token_total_supply(exchange, config=None):
    key = "supply:%s" % exchange["slug"]
    cached = _cache_get(key, 300)
    if cached is not None:
        return cached
    raw = _word_int(
        _eth_call(
            exchange,
            exchange["base"]["address"],
            SELECTOR_TOTAL_SUPPLY,
            config=config,
        )
    )
    supply = raw / (10 ** int(exchange["base"]["decimals"]))
    _cache_set(key, supply, 300)
    return supply


def _gecko_summary(exchange, config=None):
    gecko = exchange.get("geckoterminal") or {}
    network = gecko.get("network")
    pool = gecko.get("pool")
    if not network or not pool:
        return None
    key = "gecko:pool:%s" % exchange["slug"]
    cached = _cache_get(key, 10)
    if cached is not None:
        return cached
    url = "%s/networks/%s/pools/%s" % (GECKO_BASE, network, pool)
    payload = _http_json(url)
    data = payload.get("data") or {}
    attrs = data.get("attributes") or {}
    if not attrs:
        raise RuntimeError("empty GeckoTerminal pool response")
    _cache_set(key, attrs, 10)
    return attrs


def _summary_from_gecko(exchange, config=None):
    attrs = _gecko_summary(exchange, config=config)
    if not attrs:
        return None

    price = _safe_float(attrs.get("base_token_price_usd"))
    quote_usd = _safe_float(attrs.get("quote_token_price_usd"), 1.0) or 1.0
    liquidity = _safe_float(attrs.get("reserve_in_usd"))
    change = (attrs.get("price_change_percentage") or {}).get("h24")
    volume = (attrs.get("volume_usd") or {}).get("h24")
    txns = (attrs.get("transactions") or {}).get("h24") or {}

    reserves = None
    try:
        reserves = _onchain_reserves(exchange, config=config)
        reserves["quote_usd"] = quote_usd
        reserves["base_usd"] = (reserves["base"] * price) if price else None
        reserves["quote_usd_value"] = reserves["quote"] * quote_usd
    except Exception:
        reserves = None

    return {
        "slug": exchange["slug"],
        "name": exchange["name"],
        "venue": exchange["venue"],
        "network": exchange["network"],
        "chain": exchange["chain"],
        "pair": exchange["pair"],
        "base_symbol": exchange["base"]["symbol"],
        "quote_symbol": exchange["quote"]["symbol"],
        "price": price,
        "change_24h": _safe_float(change),
        "volume_24h": _safe_float(volume),
        "liquidity_usd": liquidity,
        "fdv_usd": _safe_float(attrs.get("fdv_usd")),
        "market_cap_usd": _safe_float(attrs.get("market_cap_usd")),
        "reserves": reserves,
        "txns_24h": {
            "buys": _safe_int(txns.get("buys")),
            "sells": _safe_int(txns.get("sells")),
            "buyers": _safe_int(txns.get("buyers")),
            "sellers": _safe_int(txns.get("sellers")),
        },
        "fee_bps": exchange.get("fee_bps", 30),
        "pool": exchange["pool"],
        "explorer": exchange["explorer"],
        "trade_url": exchange["trade_url"],
        "pool_created_at": attrs.get("pool_created_at"),
        "source": "geckoterminal+onchain",
        "updated_at": int(time.time()),
        "warnings": [],
    }


def _summary_from_onchain(exchange, config=None):
    reserves = _onchain_reserves(exchange, config=config)
    if not reserves or reserves["base"] <= 0 or reserves["quote"] <= 0:
        raise RuntimeError("pool has no reserves")
    quote_usd = 1.0
    price = (reserves["quote"] / reserves["base"]) * quote_usd
    liquidity = reserves["quote"] * quote_usd * 2
    fdv = None
    try:
        fdv = price * _token_total_supply(exchange, config=config)
    except Exception:
        fdv = None
    reserves["quote_usd"] = quote_usd
    reserves["base_usd"] = reserves["base"] * price
    reserves["quote_usd_value"] = reserves["quote"] * quote_usd
    return {
        "slug": exchange["slug"],
        "name": exchange["name"],
        "venue": exchange["venue"],
        "network": exchange["network"],
        "chain": exchange["chain"],
        "pair": exchange["pair"],
        "base_symbol": exchange["base"]["symbol"],
        "quote_symbol": exchange["quote"]["symbol"],
        "price": price,
        "change_24h": None,
        "volume_24h": None,
        "liquidity_usd": liquidity,
        "fdv_usd": fdv,
        "market_cap_usd": None,
        "reserves": reserves,
        "txns_24h": {"buys": 0, "sells": 0, "buyers": 0, "sellers": 0},
        "fee_bps": exchange.get("fee_bps", 30),
        "pool": exchange["pool"],
        "explorer": exchange["explorer"],
        "trade_url": exchange["trade_url"],
        "pool_created_at": None,
        "source": "onchain",
        "updated_at": int(time.time()),
        "warnings": ["No third-party indexer data for this venue."],
    }


def get_summary(exchange, config=None):
    key = "summary:%s" % exchange["slug"]
    cached = _cache_get(key, 10)
    if cached is not None:
        return cached

    warnings = []
    summary = None
    if exchange.get("geckoterminal"):
        try:
            summary = _summary_from_gecko(exchange, config=config)
        except Exception as exc:
            warnings.append("GeckoTerminal unavailable: %s" % exc)
    if summary is None:
        summary = _summary_from_onchain(exchange, config=config)
    summary.setdefault("warnings", [])
    summary["warnings"] = warnings + list(summary.get("warnings") or [])
    _cache_set(key, summary, 10)
    return summary


def _gecko_ohlcv(exchange, timeframe_key, config=None):
    gecko = exchange.get("geckoterminal") or {}
    network = gecko.get("network")
    pool = gecko.get("pool")
    timeframe = TIMEFRAMES[timeframe_key]
    if not network or not pool:
        return []
    key = "gecko:ohlcv:%s:%s" % (exchange["slug"], timeframe_key)
    cached = _cache_get(key, 20)
    if cached is not None:
        return cached
    params = urllib.parse.urlencode(
        {"aggregate": timeframe["aggregate"], "limit": timeframe["limit"]}
    )
    url = "%s/networks/%s/pools/%s/ohlcv/%s?%s" % (
        GECKO_BASE,
        network,
        pool,
        timeframe["kind"],
        params,
    )
    payload = _http_json(url)
    attrs = ((payload.get("data") or {}).get("attributes") or {})
    rows = attrs.get("ohlcv_list") or []
    cleaned = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        ts = _safe_int(row[0])
        values = [_safe_float(item) for item in row[1:6]]
        if not ts or any(value is None for value in values):
            continue
        cleaned.append([ts] + values)
    cleaned.sort(key=lambda item: item[0])
    _cache_set(key, cleaned, 20)
    return cleaned


def _gecko_trades(exchange, config=None, limit=200):
    gecko = exchange.get("geckoterminal") or {}
    network = gecko.get("network")
    pool = gecko.get("pool")
    if not network or not pool:
        return []
    key = "gecko:trades:%s" % exchange["slug"]
    cached = _cache_get(key, 30)
    if cached is not None:
        return cached[:limit]
    params = urllib.parse.urlencode({"trade_volume_in_usd_greater_than": 0})
    url = "%s/networks/%s/pools/%s/trades?%s" % (GECKO_BASE, network, pool, params)
    payload = _http_json(url)
    rows = payload.get("data") or []
    base_addr = exchange["base"]["address"].lower()
    quote_addr = exchange["quote"]["address"].lower()
    trades = []
    for row in rows:
        attrs = row.get("attributes") or {}
        from_token = str(attrs.get("from_token_address") or "").lower()
        to_token = str(attrs.get("to_token_address") or "").lower()
        from_amount = _safe_float(attrs.get("from_token_amount"))
        to_amount = _safe_float(attrs.get("to_token_amount"))
        kind = str(attrs.get("kind") or "").lower()
        if kind not in ("buy", "sell"):
            if to_token == base_addr and from_token == quote_addr:
                kind = "buy"
            elif from_token == base_addr and to_token == quote_addr:
                kind = "sell"
            else:
                continue
        if kind == "buy":
            base_amount, quote_amount = to_amount, from_amount
        else:
            base_amount, quote_amount = from_amount, to_amount
        if not base_amount or not quote_amount:
            continue
        price = quote_amount / base_amount
        ts = _iso_seconds(attrs.get("block_timestamp"))
        tx = attrs.get("tx_hash") or ""
        if not ts or not tx:
            continue
        trades.append(
            {
                "timestamp": ts,
                "side": kind,
                "price": price,
                "base_amount": base_amount,
                "quote_amount": quote_amount,
                "volume_usd": _safe_float(attrs.get("volume_in_usd")),
                "tx": tx,
                "block": _safe_int(attrs.get("block_number")),
                "wallet": attrs.get("tx_from_address") or "",
                "source": "geckoterminal",
            }
        )
    trades.sort(key=lambda item: item["timestamp"], reverse=True)
    _cache_set(key, trades, 30)
    return trades[:limit]


def _block_timestamp(exchange, block_number, config=None):
    key = (exchange.get("chain_id"), int(block_number))
    with _BLOCK_TS_LOCK:
        if key in _BLOCK_TS:
            return _BLOCK_TS[key]
    payload = _rpc_call(
        exchange,
        "eth_getBlockByNumber",
        [hex(int(block_number)), False],
        config=config,
    ) or {}
    value = _word_int(payload.get("timestamp"))
    with _BLOCK_TS_LOCK:
        _BLOCK_TS[key] = value
    return value


def _fetch_transfer_logs(exchange, from_block, to_block, config=None):
    """Return token Transfer logs involving the pool for one block window."""
    pool = exchange["pool"].lower()
    pool_topic = "0x" + _address_arg(pool)
    tokens = [exchange["base"]["address"], exchange["quote"]["address"]]
    result = []
    for topics in (
        [TRANSFER_TOPIC, None, pool_topic],
        [TRANSFER_TOPIC, pool_topic, None],
    ):
        try:
            rows = _rpc_call(
                exchange,
                "eth_getLogs",
                [
                    {
                        "address": tokens,
                        "fromBlock": hex(from_block),
                        "toBlock": hex(to_block),
                        "topics": topics,
                    }
                ],
                config=config,
                timeout=30,
            )
        except Exception:
            rows = []
        for row in rows or []:
            result.append(
                {
                    "token": str(row.get("address") or "").lower(),
                    "from": _topic_address((row.get("topics") or [None, None])[1]),
                    "to": _topic_address((row.get("topics") or [None, None, None])[2]),
                    "value": _word_int(row.get("data")),
                    "block": _word_int(row.get("blockNumber")),
                    "tx": str(row.get("transactionHash") or ""),
                }
            )
    return result


def _trades_from_logs(exchange, logs, config=None):
    pool = exchange["pool"].lower()
    base_addr = exchange["base"]["address"].lower()
    quote_addr = exchange["quote"]["address"].lower()
    base_decimals = int(exchange["base"]["decimals"])
    quote_decimals = int(exchange["quote"]["decimals"])

    grouped = {}
    for log in logs:
        if not log["tx"]:
            continue
        grouped.setdefault(log["tx"], []).append(log)

    parsed = []
    for tx, rows in grouped.items():
        base_in = sum(
            row["value"] for row in rows if row["token"] == base_addr and row["to"] == pool
        )
        base_out = sum(
            row["value"] for row in rows if row["token"] == base_addr and row["from"] == pool
        )
        quote_in = sum(
            row["value"]
            for row in rows
            if row["token"] == quote_addr and row["to"] == pool
        )
        quote_out = sum(
            row["value"]
            for row in rows
            if row["token"] == quote_addr and row["from"] == pool
        )
        if base_out > 0 and quote_in > 0 and base_in == 0 and quote_out == 0:
            side = "buy"
            base_raw, quote_raw = base_out, quote_in
            wallet_log = next(
                (
                    row
                    for row in rows
                    if row["token"] == quote_addr and row["to"] == pool
                ),
                None,
            )
        elif base_in > 0 and quote_out > 0 and base_out == 0 and quote_in == 0:
            side = "sell"
            base_raw, quote_raw = base_in, quote_out
            wallet_log = next(
                (
                    row
                    for row in rows
                    if row["token"] == base_addr and row["to"] == pool
                ),
                None,
            )
        else:
            continue
        base_amount = base_raw / (10 ** base_decimals)
        quote_amount = quote_raw / (10 ** quote_decimals)
        if base_amount <= 0 or quote_amount <= 0:
            continue
        first = rows[0]
        parsed.append(
            {
                "timestamp": 0,
                "side": side,
                "price": quote_amount / base_amount,
                "base_amount": base_amount,
                "quote_amount": quote_amount,
                "volume_usd": quote_amount,
                "tx": tx,
                "block": first["block"],
                "wallet": wallet_log["from"] if wallet_log else "",
                "source": "onchain",
            }
        )

    blocks = sorted({item["block"] for item in parsed})

    def stamp(block):
        try:
            return block, _block_timestamp(exchange, block, config=config)
        except Exception:
            return block, 0

    timestamps = {}
    if blocks:
        with ThreadPoolExecutor(max_workers=min(8, len(blocks))) as pool:
            timestamps = dict(pool.map(stamp, blocks))
    for item in parsed:
        item["timestamp"] = timestamps.get(item["block"], 0)
    parsed = [item for item in parsed if item["timestamp"] > 0]
    parsed.sort(key=lambda item: item["timestamp"])
    return parsed


def _base_cache_key(exchange):
    return "base:trades:%s" % exchange["slug"]


def _base_backfill_worker(exchange, config=None, incremental=False):
    global _BASE_STATE
    try:
        latest = _word_int(_rpc_call(exchange, "eth_blockNumber", [], config=config))
        cache_key = _base_cache_key(exchange)
        cached = _cache_get(cache_key, 86400) or []
        if incremental and _BASE_STATE.get("to_block"):
            start = int(_BASE_STATE["to_block"]) + 1
            cached = list(cached)
        else:
            start = int(
                getattr(config, "dex_base_start_block", 0)
                or exchange.get("start_block")
                or 0
            )
            if start <= 0:
                start = max(1, latest - 900000)
            cached = []

        if start > latest:
            with _BASE_LOCK:
                _BASE_STATE.update(
                    {
                        "running": False,
                        "done": True,
                        "error": None,
                        "trades": len(cached),
                        "updated_at": int(time.time()),
                        "last_run": time.time(),
                    }
                )
            return

        windows = []
        cursor = start
        while cursor <= latest:
            end = min(latest, cursor + 100000 - 1)
            windows.append((cursor, end))
            cursor = end + 1

        logs = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [
                pool.submit(_fetch_transfer_logs, exchange, start_block, end_block, config)
                for start_block, end_block in windows
            ]
            for future in futures:
                try:
                    logs.extend(future.result())
                except Exception:
                    continue

        fresh = _trades_from_logs(exchange, logs, config=config)
        by_tx = {trade["tx"]: trade for trade in cached if trade.get("tx")}
        for trade in fresh:
            by_tx[trade["tx"]] = trade
        trades = sorted(by_tx.values(), key=lambda item: item.get("timestamp") or 0)
        _cache_set(cache_key, trades, 86400)
        with _BASE_LOCK:
            _BASE_STATE.update(
                {
                    "running": False,
                    "done": True,
                    "error": None,
                    "from_block": _BASE_STATE.get("from_block") or start,
                    "to_block": latest,
                    "trades": len(trades),
                    "updated_at": int(time.time()),
                    "last_run": time.time(),
                }
            )
    except Exception as exc:
        with _BASE_LOCK:
            _BASE_STATE.update(
                {
                    "running": False,
                    "done": True,
                    "error": str(exc),
                    "updated_at": int(time.time()),
                    "last_run": time.time(),
                }
            )


def _ensure_base_backfill(exchange, config=None, incremental=False):
    with _BASE_LOCK:
        if _BASE_STATE["running"]:
            return
        if incremental and _BASE_STATE["done"]:
            interval = int(getattr(config, "dex_base_refresh_seconds", 15) or 15)
            if time.time() - float(_BASE_STATE.get("last_run") or 0) < interval:
                return
        if not incremental and _BASE_STATE["done"] and _BASE_STATE.get("to_block"):
            # A completed full scan is enough; later calls use incremental scans.
            return
        _BASE_STATE["running"] = True
        _BASE_STATE["incremental"] = incremental
        if not incremental:
            _BASE_STATE["done"] = False
    if getattr(config, "dex_base_backfill", True) is False:
        with _BASE_LOCK:
            _BASE_STATE["running"] = False
            _BASE_STATE["done"] = True
            _BASE_STATE["error"] = "disabled"
        return
    thread = threading.Thread(
        target=_base_backfill_worker,
        args=(exchange, config, incremental),
        name="dex-base-backfill",
        daemon=True,
    )
    thread.start()


def _base_trades(exchange, config=None, limit=200):
    key = _base_cache_key(exchange)
    cached = _cache_get(key, 86400)
    if cached is None:
        _ensure_base_backfill(exchange, config=config, incremental=False)
        return []
    _ensure_base_backfill(exchange, config=config, incremental=True)
    return cached[:limit]


def get_trades(exchange, config=None, limit=200):
    if not exchange.get("onchain_trades") and exchange.get("geckoterminal"):
        try:
            return _gecko_trades(exchange, config=config, limit=limit)
        except Exception:
            return []
    key = "trades:%s" % exchange["slug"]
    cached = _cache_get(key, 30)
    if cached is not None:
        return cached[:limit]
    trades = _base_trades(exchange, config=config, limit=limit)
    status = get_history_status(exchange)
    ttl = 5 if status.get("backfilling") else 15
    if not trades and status.get("done"):
        ttl = 5
    _cache_set(key, trades, ttl)
    return trades[:limit]


def get_history_status(exchange):
    if exchange.get("onchain_trades") or not exchange.get("geckoterminal"):
        with _BASE_LOCK:
            state = dict(_BASE_STATE)
        return {
            "source": "onchain",
            "backfilling": bool(state["running"] and not state.get("incremental")),
            "done": state["done"],
            "error": state["error"],
            "from_block": state["from_block"],
            "to_block": state["to_block"],
            "trades": state["trades"],
            "updated_at": state["updated_at"],
        }
    return {
        "source": "geckoterminal",
        "backfilling": False,
        "done": True,
        "error": None,
        "trades": None,
        "updated_at": int(time.time()),
    }


def _ohlcv_from_trades(exchange, trades, timeframe_key, summary=None):
    timeframe = TIMEFRAMES[timeframe_key]
    seconds = int(timeframe["seconds"])
    buckets = {}
    for trade in trades:
        ts = _safe_int(trade.get("timestamp"))
        price = _safe_float(trade.get("price"))
        if not ts or not price:
            continue
        bucket = ts - (ts % seconds)
        row = buckets.get(bucket)
        if row is None:
            buckets[bucket] = {
                "time": bucket,
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": _safe_float(trade.get("volume_usd"), 0) or 0,
            }
            continue
        row["high"] = max(row["high"], price)
        row["low"] = min(row["low"], price)
        row["close"] = price
        row["volume"] += _safe_float(trade.get("volume_usd"), 0) or 0

    rows = [
        [row["time"], row["open"], row["high"], row["low"], row["close"], row["volume"]]
        for row in sorted(buckets.values(), key=lambda item: item["time"])
    ]
    current = _safe_float((summary or {}).get("price"))
    now = int(time.time())
    bucket = now - (now % seconds)
    if not rows and current:
        rows = [[bucket, current, current, current, current, 0]]
    elif rows and rows[-1][0] < bucket and current:
        rows.append([bucket, current, current, current, current, 0])
    return rows


def get_ohlcv(exchange, timeframe="1D", config=None, summary=None):
    timeframe_key = normalize_timeframe(timeframe)
    if exchange.get("geckoterminal"):
        try:
            rows = _gecko_ohlcv(exchange, timeframe_key, config=config)
            if rows:
                return {
                    "timeframe": timeframe_key,
                    "rows": rows,
                    "source": "geckoterminal",
                }
        except Exception:
            pass
    try:
        summary = summary or get_summary(exchange, config=config)
    except Exception:
        summary = None
    trades = get_trades(exchange, config=config, limit=1000)
    rows = _ohlcv_from_trades(exchange, trades, timeframe_key, summary=summary)
    return {
        "timeframe": timeframe_key,
        "rows": rows,
        "source": "onchain",
    }


def get_market_list(config=None):
    def one(exchange):
        try:
            return {
                "exchange": public_exchange(exchange),
                "summary": get_summary(exchange, config=config),
                "error": None,
            }
        except Exception as exc:
            return {
                "exchange": public_exchange(exchange),
                "summary": None,
                "error": str(exc),
            }

    exchanges = list(EXCHANGES.values())
    with ThreadPoolExecutor(max_workers=max(1, len(exchanges))) as pool:
        markets = list(pool.map(one, exchanges))
    return {"markets": markets, "updated_at": int(time.time())}


def get_market_data(exchange, timeframe="1D", limit=100, config=None):
    timeframe_key = normalize_timeframe(timeframe)
    limit = max(1, min(_safe_int(limit, 100), 500))
    errors = {}
    summary = None
    try:
        summary = get_summary(exchange, config=config)
    except Exception as exc:
        errors["summary"] = str(exc)
    ohlcv = {"timeframe": timeframe_key, "rows": [], "source": None}
    try:
        ohlcv = get_ohlcv(
            exchange, timeframe=timeframe_key, config=config, summary=summary
        )
    except Exception as exc:
        errors["ohlcv"] = str(exc)
    trades = []
    try:
        trades = get_trades(exchange, config=config, limit=limit)
    except Exception as exc:
        errors["trades"] = str(exc)
    return {
        "exchange": public_exchange(exchange),
        "summary": summary,
        "ohlcv": ohlcv,
        "trades": trades,
        "history": get_history_status(exchange),
        "errors": errors,
        "updated_at": int(time.time()),
    }


def market_config(slug):
    return get_exchange(slug)


def all_public_exchanges():
    return public_exchanges()


def default_timeframe():
    return DEFAULT_TIMEFRAME


async def get_market_data_async(exchange, timeframe="1D", limit=100, config=None):
    return await asyncio.to_thread(
        get_market_data, exchange, timeframe, limit, config
    )


async def get_market_list_async(config=None):
    return await asyncio.to_thread(get_market_list, config)
