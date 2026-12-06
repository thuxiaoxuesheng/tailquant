import asyncio
import time
from collections import OrderedDict
from contextvars import ContextVar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from .store import Store

evidence = ContextVar("evidence", default=None)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DataError(Exception):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


class MarketClient:
    """One bounded cache and paced request lane per process. No credential in URLs."""

    def __init__(self, cfg, transport=None):
        self.cfg = cfg
        self.http = httpx.AsyncClient(
            timeout=httpx.Timeout(12, connect=5), transport=transport
        )
        self.cache = OrderedDict()
        self.locks = {k: asyncio.Lock() for k in ("CoinGecko", "Binance", "xStocks")}
        self.next_at = {}
        self.store = Store(cfg["db"])
        self.action_lock = asyncio.Lock()
        self.hosts = {
            "CoinGecko": "https://pro-api.coingecko.com/api/v3"
            if cfg["key"]
            else "https://api.coingecko.com/api/v3",
            "Binance": "https://fapi.binance.com",
            "xStocks": "https://api.xstocks.fi/api/v2",
        }

    async def cg(self, path, params=None, ttl=75):
        return await self.get("CoinGecko", path, params, ttl)

    async def get(self, provider, path, params=None, ttl=75):
        url = self.hosts[provider] + path
        endpoint = str(httpx.URL(url, params=params or {}))
        async with self.locks[provider]:
            now = time.monotonic()
            cached = self.cache.get(endpoint)
            if cached and cached[0] > now:
                self.record(provider, endpoint, cached[2], "cache")
                return cached[1]
            until, reason = self.store.paused(self.hosts[provider])
            if until > time.time():
                self.record(provider, endpoint, stamp(), "paused")
                raise DataError(reason)
            gap = 0.42 if self.cfg["key"] or provider != "CoinGecko" else 3
            headers = (
                {"x-cg-pro-api-key": self.cfg["key"]}
                if provider == "CoinGecko" and self.cfg["key"]
                else {}
            )
            for attempt in range(2):
                await asyncio.sleep(
                    max(0, self.next_at.get(provider, 0) - time.monotonic())
                )
                self.next_at[provider] = time.monotonic() + gap
                try:
                    r = await self.http.get(url, params=params, headers=headers)
                    if r.status_code in (401, 403, 418, 429, 451):
                        delay = 86400
                        if r.status_code == 429:
                            wait = r.headers.get("retry-after", "60")
                            try:
                                delay = max(60, float(wait))
                            except ValueError:
                                try:
                                    delay = max(
                                        60,
                                        parsedate_to_datetime(wait).timestamp()
                                        - time.time(),
                                    )
                                except (TypeError, ValueError):
                                    delay = 60
                        reason = f"{provider} HTTP {r.status_code}; source paused."
                        self.store.pause(
                            self.hosts[provider], time.time() + delay, reason
                        )
                        self.record(provider, endpoint, stamp(), str(r.status_code))
                        raise DataError(reason)
                    if r.status_code >= 500 and attempt == 0:
                        await asyncio.sleep(1)
                        continue
                    if r.status_code != 200:
                        self.record(provider, endpoint, stamp(), str(r.status_code))
                        raise DataError(
                            f"{provider} HTTP {r.status_code}",
                            404 if r.status_code == 404 else 502,
                        )
                    data = r.json()
                    if not isinstance(data, (dict, list)):
                        raise ValueError()
                except httpx.TransportError:
                    if attempt == 0:
                        await asyncio.sleep(1)
                        continue
                    self.record(provider, endpoint, stamp(), "transport_error")
                    raise DataError(f"{provider} connection unavailable") from None
                except ValueError:
                    self.record(provider, endpoint, stamp(), "invalid_response")
                    raise DataError(
                        f"{provider} returned invalid market data", 502
                    ) from None
                when = stamp()
                self.cache[endpoint] = (time.monotonic() + ttl, data, when)
                self.cache.move_to_end(endpoint)
                if len(self.cache) > 384:
                    self.cache.popitem(last=False)
                self.record(provider, endpoint, when, "fetched")
                return data

    @staticmethod
    def record(provider, endpoint, when, status):
        log = evidence.get()
        if log is not None:
            log.append(
                dict(
                    provider=provider,
                    endpoint=endpoint,
                    observed_at=when,
                    status=status,
                )
            )
