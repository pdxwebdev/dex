"""Static market definitions for the YadaCoin DEX plugin.

Each venue is described once here.  The detailed trading view, API adapters, and
selector page all read from this mapping, so adding a venue is a config change
rather than a template change.
"""

# Token addresses are public contract addresses, not credentials.
EXCHANGES = {
    "pancakeswap": {
        "slug": "pancakeswap",
        "name": "PancakeSwap",
        "venue": "PancakeSwap V2",
        "network": "BNB Smart Chain",
        "chain": "BSC",
        "chain_id": 56,
        "pair": "WYDA / USDT",
        "base": {
            "symbol": "WYDA",
            "name": "Wrapped YadaCoin",
            "address": "0xD84B7E8b295d9Fa9656527AC33Bf4F683aE7d2C4",
            "decimals": 18,
        },
        "quote": {
            "symbol": "USDT",
            "name": "Tether USD",
            "address": "0x55d398326f99059fF775485246999027B3197955",
            "decimals": 18,
        },
        "pool": "0x2e85e2f5842f51c6c2115525eb752ece8912df52",
        "reserves": "uniswap_v2",
        "fee_bps": 25,
        "rpc": [
            "https://bsc-dataseed1.binance.org/",
            "https://bsc-dataseed2.binance.org/",
            "https://bsc-dataseed3.binance.org/",
            "https://bsc-dataseed4.binance.org/",
        ],
        "geckoterminal": {
            "network": "bsc",
            "pool": "0x2e85e2f5842f51c6c2115525eb752ece8912df52",
        },
        "explorer": "https://bscscan.com",
        "trade_url": (
            "https://pancakeswap.finance/swap?chain=bsc"
            "&inputCurrency=0x55d398326f99059fF775485246999027B3197955"
            "&outputCurrency=0xD84B7E8b295d9Fa9656527AC33Bf4F683aE7d2C4"
        ),
        "accent": "#f0b90b",
        "accent_soft": "rgba(240, 185, 11, 0.16)",
        "icon": "P",
        "blurb": (
            "The deepest WYDA market. Trade wrapped YadaCoin against USDT on "
            "BNB Smart Chain with live PancakeSwap pricing and swaps."
        ),
        "note": (
            "PancakeSwap V2 WYDA/USDT pair. Contract reads and GeckoTerminal "
            "market data are combined for price, depth, and history."
        ),
    },
    "uniswap": {
        "slug": "uniswap",
        # Base liquidity now routes through the Uniswap V2 USDC/WYDA pair.
        "name": "Uniswap V2",
        "venue": "Uniswap V2 / Base",
        "network": "Base",
        "chain": "Base",
        "chain_id": 8453,
        "pair": "WYDA / USDC",
        "base": {
            "symbol": "WYDA",
            "name": "Wrapped YadaCoin",
            "address": "0x1E9c172610b6251A1e3Bf916b9Ea47f506072651",
            "decimals": 18,
        },
        "quote": {
            "symbol": "USDC",
            "name": "USD Coin",
            "address": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
            "decimals": 6,
        },
        "pool": "0xcC9EDbc800EF150bd302c2f52Ce689918171760F",
        "reserves": "uniswap_v2",
        "fee_bps": 30,
        "rpc": [
            "https://base.rpc.blxrbdn.com",
            "https://mainnet.base.org",
        ],
        "geckoterminal": {
            "network": "base",
            "pool": "0xcC9EDbc800EF150bd302c2f52Ce689918171760F",
        },
        # Keep trade history exact and independent of indexer lag.
        "onchain_trades": True,
        # The Uniswap V2 pair was seeded at this block. Used only for the
        # incremental swap-history indexer; override with
        # config.dex_base_start_block.
        "start_block": 65444235,
        "explorer": "https://basescan.org",
        "trade_url": (
            "https://app.uniswap.org/swap?chain=base"
            "&inputCurrency=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
            "&outputCurrency=0x1E9c172610b6251A1e3Bf916b9Ea47f506072651"
        ),
        "accent": "#ff007a",
        "accent_soft": "rgba(255, 0, 122, 0.16)",
        "icon": "U",
        "blurb": (
            "Base-native USDC liquidity for wrapped YadaCoin. Follow the "
            "Uniswap V2 pair price, depth, and on-chain swap history from one "
            "view."
        ),
        "note": (
            "Base liquidity is read directly from the Uniswap V2 USDC/WYDA "
            "pair. Swap history is reconstructed from ERC-20 transfers into "
            "and out of that pair."
        ),
    },
}

ALIASES = {
    "pancake": "pancakeswap",
    "cake": "pancakeswap",
    "bsc": "pancakeswap",
    "base": "uniswap",
    "aero": "uniswap",
    "aerodrome": "uniswap",
    "uni": "uniswap",
    "v2": "uniswap",
}

TIMEFRAMES = {
    "5m": {
        "label": "5M",
        "kind": "minute",
        "aggregate": 5,
        "limit": 288,
        "seconds": 5 * 60,
    },
    "15m": {
        "label": "15M",
        "kind": "minute",
        "aggregate": 15,
        "limit": 192,
        "seconds": 15 * 60,
    },
    "1h": {
        "label": "1H",
        "kind": "hour",
        "aggregate": 1,
        "limit": 168,
        "seconds": 60 * 60,
    },
    "4h": {
        "label": "4H",
        "kind": "hour",
        "aggregate": 4,
        "limit": 180,
        "seconds": 4 * 60 * 60,
    },
    "1D": {
        "label": "1D",
        "kind": "day",
        "aggregate": 1,
        "limit": 365,
        "seconds": 24 * 60 * 60,
    },
    "1W": {
        "label": "1W",
        "kind": "day",
        "aggregate": 7,
        "limit": 260,
        "seconds": 7 * 24 * 60 * 60,
    },
}

DEFAULT_TIMEFRAME = "1D"


def normalize_slug(value):
    slug = (value or "").strip().lower()
    return ALIASES.get(slug, slug)


def get_exchange(slug):
    return EXCHANGES.get(normalize_slug(slug))


def normalize_timeframe(value):
    key = (value or "").strip()
    if key in TIMEFRAMES:
        return key
    lower = key.lower()
    aliases = {
        "5": "5m",
        "5min": "5m",
        "15": "15m",
        "15min": "15m",
        "60": "1h",
        "60m": "1h",
        "hour": "1h",
        "4": "4h",
        "240": "4h",
        "240m": "4h",
        "d": "1D",
        "1d": "1D",
        "day": "1D",
        "daily": "1D",
        "w": "1W",
        "1w": "1W",
        "week": "1W",
        "weekly": "1W",
    }
    return aliases.get(lower, DEFAULT_TIMEFRAME)


def public_exchange(exchange):
    """Return browser-safe market metadata (no provider internals)."""
    return {
        "slug": exchange["slug"],
        "name": exchange["name"],
        "venue": exchange["venue"],
        "network": exchange["network"],
        "chain": exchange["chain"],
        "chain_id": exchange["chain_id"],
        "pair": exchange["pair"],
        "base": dict(exchange["base"]),
        "quote": dict(exchange["quote"]),
        "pool": exchange["pool"],
        "fee_bps": exchange.get("fee_bps", 30),
        "explorer": exchange["explorer"],
        "trade_url": exchange["trade_url"],
        "accent": exchange.get("accent", "#58a6ff"),
        "accent_soft": exchange.get("accent_soft", "rgba(88, 166, 255, 0.16)"),
        "icon": exchange.get("icon", "Y"),
        "blurb": exchange.get("blurb", ""),
        "note": exchange.get("note", ""),
        "timeframes": [
            {"key": key, "label": value["label"]} for key, value in TIMEFRAMES.items()
        ],
        "default_timeframe": DEFAULT_TIMEFRAME,
    }


def public_exchanges():
    return [public_exchange(EXCHANGES[key]) for key in EXCHANGES]
