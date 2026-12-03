"""Tests for the DEX plugin configuration, adapters, and HTTP surface."""

import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import tornado
from tornado import testing
from tornado.web import Application

from yadacoin.core.config import Config

from plugins.dex import data
from plugins.dex.config import (
    TIMEFRAMES,
    get_exchange,
    normalize_slug,
    normalize_timeframe,
    public_exchanges,
)
from plugins.dex.handlers import HANDLERS


class DexConfigTests(unittest.TestCase):
    def test_two_venues_are_public(self):
        venues = public_exchanges()
        self.assertEqual([item["slug"] for item in venues], ["pancakeswap", "uniswap"])
        self.assertEqual(venues[0]["chain"], "BSC")
        self.assertEqual(venues[1]["chain"], "Base")
        self.assertEqual(venues[0]["base"]["symbol"], "WYDA")
        self.assertEqual(venues[0]["quote"]["symbol"], "USDT")
        self.assertEqual(venues[1]["quote"]["symbol"], "USDC")

    def test_aliases_and_timeframes(self):
        self.assertEqual(normalize_slug("base"), "uniswap")
        self.assertEqual(normalize_slug("cake"), "pancakeswap")
        self.assertEqual(normalize_timeframe("1d"), "1D")
        self.assertEqual(normalize_timeframe("weekly"), "1W")
        self.assertIn("5m", TIMEFRAMES)
        self.assertIn("4h", TIMEFRAMES)

    def test_public_exchange_hides_rpc_internals(self):
        exchange = get_exchange("pancakeswap")
        public = public_exchanges()[0]
        self.assertNotIn("rpc", public)
        self.assertNotIn("geckoterminal", public)
        self.assertEqual(public["pool"], exchange["pool"])


class DexDataTests(unittest.TestCase):
    def test_ohlcv_from_trades_buckets_and_pads_current_price(self):
        exchange = get_exchange("uniswap")
        trades = [
            {"timestamp": 1000, "price": 1.0, "volume_usd": 10},
            {"timestamp": 1001, "price": 2.0, "volume_usd": 5},
            {"timestamp": 2000, "price": 1.5, "volume_usd": 7},
        ]
        with patch("plugins.dex.data.time.time", return_value=10000):
            rows = data._ohlcv_from_trades(
                exchange, trades, "1h", summary={"price": 1.4}
            )
        self.assertEqual(rows[0], [0, 1.0, 2.0, 1.0, 1.5, 22.0])
        self.assertEqual(rows[-1][0], 7200)
        self.assertEqual(rows[-1][4], 1.4)

    def test_onchain_summary_uses_reserves(self):
        exchange = get_exchange("uniswap")
        with patch.object(
            data,
            "_onchain_reserves",
            return_value={"base_raw": 100, "quote_raw": 50, "base": 100.0, "quote": 50.0},
        ), patch.object(data, "_token_total_supply", return_value=1000.0):
            summary = data._summary_from_onchain(exchange)
        self.assertAlmostEqual(summary["price"], 0.5)
        self.assertAlmostEqual(summary["liquidity_usd"], 100.0)
        self.assertAlmostEqual(summary["fdv_usd"], 500.0)
        self.assertEqual(summary["source"], "onchain")

    def test_trades_from_logs_reconstructs_a_buy(self):
        exchange = get_exchange("uniswap")
        pool = exchange["pool"].lower()
        base = exchange["base"]["address"].lower()
        quote = exchange["quote"]["address"].lower()
        wallet = "0x" + "11" * 20
        tx = "0x" + "ab" * 32
        logs = [
            {
                "token": quote,
                "from": wallet,
                "to": pool,
                "value": 5_000_000,  # 5 USDC
                "block": 100,
                "tx": tx,
            },
            {
                "token": base,
                "from": pool,
                "to": wallet,
                "value": 10 * 10**18,
                "block": 100,
                "tx": tx,
            },
        ]
        with patch.object(data, "_block_timestamp", return_value=1700000000):
            trades = data._trades_from_logs(exchange, logs)
        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade["side"], "buy")
        self.assertEqual(trade["base_amount"], 10.0)
        self.assertEqual(trade["quote_amount"], 5.0)
        self.assertAlmostEqual(trade["price"], 0.5)
        self.assertEqual(trade["tx"], tx)
        self.assertEqual(trade["wallet"], wallet)

    def test_trades_from_logs_ignores_liquidity_adds(self):
        exchange = get_exchange("uniswap")
        pool = exchange["pool"].lower()
        base = exchange["base"]["address"].lower()
        quote = exchange["quote"]["address"].lower()
        tx = "0x" + "cd" * 32
        logs = [
            {"token": quote, "from": "0x" + "22" * 20, "to": pool, "value": 1, "block": 1, "tx": tx},
            {"token": base, "from": "0x" + "22" * 20, "to": pool, "value": 1, "block": 1, "tx": tx},
        ]
        self.assertEqual(data._trades_from_logs(exchange, logs), [])


class DexHttpTestCase(testing.AsyncHTTPTestCase):
    def get_new_ioloop(self):
        return tornado.ioloop.IOLoop()

    def tearDown(self):
        super().tearDown()
        asyncio.set_event_loop(None)

    def get_app(self):
        config = Config()
        config.network = "regnet"
        self.config = config
        return Application(
            HANDLERS,
            app_title="YadaCoin Test",
            yadacoin_vars={},
            cookie_secret="test_secret_key_for_testing_only",
        )


class TestDexPages(DexHttpTestCase):
    def test_selector_page(self):
        response = self.fetch("/exchanges")
        self.assertEqual(response.code, 200)
        body = response.body.decode()
        self.assertIn("PancakeSwap", body)
        self.assertIn("Uniswap V2", body)
        self.assertIn("/exchanges/pancakeswap", body)
        self.assertIn("/exchanges/uniswap", body)
        self.assertIn("/dexstatic/selector.js", body)

    def test_detail_page(self):
        response = self.fetch("/exchanges/pancakeswap")
        self.assertEqual(response.code, 200)
        body = response.body.decode()
        self.assertIn("WYDA / USDT", body)
        self.assertIn("price-chart", body)
        self.assertIn("/dexstatic/exchange.js", body)
        self.assertIn("Get YDA", body)

    def test_base_detail_page(self):
        response = self.fetch("/exchanges/uniswap")
        self.assertEqual(response.code, 200)
        body = response.body.decode()
        self.assertIn("WYDA / USDC", body)
        self.assertIn("Uniswap V2", body)
        self.assertIn("0xcC9EDbc800EF150bd302c2f52Ce689918171760F", body)
        self.assertIn("/dexstatic/exchange.js", body)

    def test_aerodrome_alias_renders_base_venue(self):
        response = self.fetch("/exchanges/aerodrome")
        self.assertEqual(response.code, 200)
        self.assertIn("Uniswap V2", response.body.decode())

    def test_unknown_venue_is_404(self):
        response = self.fetch("/exchanges/does-not-exist")
        self.assertEqual(response.code, 404)
        self.assertIn("Exchange not found", response.body.decode())

    def test_static_assets(self):
        response = self.fetch("/dexstatic/dex.css")
        self.assertEqual(response.code, 200)
        self.assertIn(b"--neon", response.body)


class TestDexApi(DexHttpTestCase):
    def test_markets_api(self):
        payload = {
            "markets": [
                {"exchange": {"slug": "pancakeswap"}, "summary": {"price": 1}, "error": None}
            ],
            "updated_at": 1,
        }
        with patch(
            "plugins.dex.handlers.get_market_list_async",
            new=AsyncMock(return_value=payload),
        ):
            response = self.fetch("/exchanges/api/markets")
        self.assertEqual(response.code, 200)
        self.assertEqual(json.loads(response.body)["markets"][0]["exchange"]["slug"], "pancakeswap")

    def test_data_api(self):
        exchange = public_exchanges()[0]
        payload = {
            "exchange": exchange,
            "summary": {"price": 0.002},
            "ohlcv": {"timeframe": "1D", "rows": [[1, 1, 1, 1, 1, 0]], "source": "test"},
            "trades": [],
            "history": {"source": "test", "backfilling": False},
            "errors": {},
            "updated_at": 1,
        }
        with patch(
            "plugins.dex.handlers.get_market_data_async",
            new=AsyncMock(return_value=payload),
        ):
            response = self.fetch("/exchanges/api/pancakeswap/data?timeframe=1D")
        self.assertEqual(response.code, 200)
        body = json.loads(response.body)
        self.assertEqual(body["exchange"]["slug"], "pancakeswap")
        self.assertEqual(body["ohlcv"]["timeframe"], "1D")

    def test_data_api_unknown_venue(self):
        response = self.fetch("/exchanges/api/nope/data")
        self.assertEqual(response.code, 404)


if __name__ == "__main__":
    unittest.main()
