"""HTTP surface for the YadaCoin DEX plugin."""

import asyncio
import json
import os
import time

from tornado.web import StaticFileHandler

from yadacoin.http.base import BaseHandler

from .config import (
    DEFAULT_TIMEFRAME,
    get_exchange,
    normalize_timeframe,
    public_exchange,
    public_exchanges,
)
from .data import (
    get_market_data_async,
    get_market_list_async,
    get_ohlcv,
    get_summary,
    get_trades,
)

_PLUGIN_DIR = os.path.dirname(__file__)
_STATIC = os.path.join(_PLUGIN_DIR, "static")


def _asset_version():
    latest = 0
    for name in os.listdir(_STATIC):
        if not name.endswith((".css", ".js", ".svg", ".png")):
            continue
        try:
            latest = max(latest, int(os.path.getmtime(os.path.join(_STATIC, name))))
        except OSError:
            continue
    return str(latest or int(time.time()))


def _json_for_script(value):
    return json.dumps(value, separators=(",", ":")).replace("</", "<\\/")


class DexStaticFileHandler(StaticFileHandler):
    def get_cache_time(self, path, modified, mime_type):
        return 0

    def set_extra_headers(self, path):
        self.set_header("Cache-Control", "no-store")
        self.set_header("Pragma", "no-cache")


class DexBaseHandler(BaseHandler):
    def get_template_path(self):
        return os.path.join(_PLUGIN_DIR, "templates")

    async def prepare(self):
        await super().prepare()
        self.set_header("Cache-Control", "no-store")
        self.set_header("Pragma", "no-cache")

    def get_template_namespace(self):
        namespace = super().get_template_namespace()
        namespace.setdefault("asset_v", _asset_version())
        return namespace


class ExchangesHandler(DexBaseHandler):
    """GET /exchanges — choose a venue."""

    async def get(self):
        exchanges = public_exchanges()
        self.render(
            "exchanges.html",
            title="Exchanges - Trade YadaCoin",
            exchanges=exchanges,
            exchanges_json=_json_for_script(exchanges),
            asset_v=_asset_version(),
        )


class ExchangePageHandler(DexBaseHandler):
    """GET /exchanges/<venue> — the shared detailed trading view."""

    async def get(self, slug):
        exchange = get_exchange(slug)
        if exchange is None:
            self.set_status(404)
            self.render(
                "exchange.html",
                title="Exchange not found - YadaCoin",
                exchange=None,
                exchange_json="null",
                asset_v=_asset_version(),
            )
            return
        public = public_exchange(exchange)
        self.render(
            "exchange.html",
            title="%s - Trade YadaCoin" % public["name"],
            exchange=public,
            exchange_json=_json_for_script(public),
            asset_v=_asset_version(),
        )


class DexMarketsHandler(DexBaseHandler):
    """GET /exchanges/api/markets — selector card data."""

    async def get(self):
        try:
            data = await get_market_list_async(self.config)
        except Exception as exc:
            self.set_status(502)
            return self.render_as_json({"error": str(exc)})
        return self.render_as_json(data)


class DexDataHandler(DexBaseHandler):
    """GET /exchanges/api/<venue>/data — one payload for the trading view."""

    async def get(self, slug):
        exchange = get_exchange(slug)
        if exchange is None:
            self.set_status(404)
            return self.render_as_json({"error": "unknown exchange"})
        timeframe = normalize_timeframe(self.get_argument("timeframe", DEFAULT_TIMEFRAME))
        limit = self.get_argument("limit", "100")
        try:
            data = await get_market_data_async(
                exchange, timeframe=timeframe, limit=limit, config=self.config
            )
        except Exception as exc:
            self.set_status(502)
            return self.render_as_json({"error": str(exc)})
        return self.render_as_json(data)


class DexSummaryHandler(DexBaseHandler):
    async def get(self, slug):
        exchange = get_exchange(slug)
        if exchange is None:
            self.set_status(404)
            return self.render_as_json({"error": "unknown exchange"})
        try:
            summary = await asyncio.to_thread(get_summary, exchange, self.config)
        except Exception as exc:
            self.set_status(502)
            return self.render_as_json({"error": str(exc)})
        return self.render_as_json({"exchange": public_exchange(exchange), "summary": summary})


class DexOhlcvHandler(DexBaseHandler):
    async def get(self, slug):
        exchange = get_exchange(slug)
        if exchange is None:
            self.set_status(404)
            return self.render_as_json({"error": "unknown exchange"})
        timeframe = normalize_timeframe(self.get_argument("timeframe", DEFAULT_TIMEFRAME))
        try:
            summary = await asyncio.to_thread(get_summary, exchange, self.config)
            ohlcv = await asyncio.to_thread(
                get_ohlcv, exchange, timeframe, self.config, summary
            )
        except Exception as exc:
            self.set_status(502)
            return self.render_as_json({"error": str(exc)})
        return self.render_as_json({"exchange": public_exchange(exchange), "ohlcv": ohlcv})


class DexTradesHandler(DexBaseHandler):
    async def get(self, slug):
        exchange = get_exchange(slug)
        if exchange is None:
            self.set_status(404)
            return self.render_as_json({"error": "unknown exchange"})
        try:
            limit = max(1, min(int(self.get_argument("limit", "100")), 500))
        except (TypeError, ValueError):
            limit = 100
        try:
            trades = await asyncio.to_thread(
                get_trades, exchange, self.config, limit
            )
        except Exception as exc:
            self.set_status(502)
            return self.render_as_json({"error": str(exc)})
        return self.render_as_json(
            {"exchange": public_exchange(exchange), "trades": trades}
        )


HANDLERS = [
    (
        r"/dexstatic/(.*)",
        DexStaticFileHandler,
        {"path": _STATIC},
    ),
    (r"/exchanges/?", ExchangesHandler),
    (r"/exchanges/api/markets/?", DexMarketsHandler),
    (r"/exchanges/api/([a-zA-Z0-9_-]+)/data/?", DexDataHandler),
    (r"/exchanges/api/([a-zA-Z0-9_-]+)/summary/?", DexSummaryHandler),
    (r"/exchanges/api/([a-zA-Z0-9_-]+)/ohlcv/?", DexOhlcvHandler),
    (r"/exchanges/api/([a-zA-Z0-9_-]+)/trades/?", DexTradesHandler),
    (r"/exchanges/([a-zA-Z0-9_-]+)/?", ExchangePageHandler),
]
