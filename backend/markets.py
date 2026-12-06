import time

from .coingecko_client import DataError
from .config import NET
from .quant import basis_bps, backtest, candles, cp_il, funding, impact, number

INTERVAL = {"hour": 3600, "day": 86400}


def rel(row, key):
    return (
        row.get("relationships", {})
        .get(key, {})
        .get("data", {})
        .get("id", "")
        .removeprefix("solana_")
    )


def parse_pool(row):
    a = row["attributes"]
    tvl = number(a.get("reserve_in_usd"))
    volume = number((a.get("volume_usd") or {}).get("h24"))
    fee = number(a.get("pool_fee_percentage"))
    bps = fee * 100 if fee is not None else 30
    return dict(
        address=a["address"],
        name=a.get("name") or a["address"],
        dex=rel(row, "dex"),
        base_mint=rel(row, "base_token"),
        quote_mint=rel(row, "quote_token"),
        tvl_usd=tvl,
        volume_usd=volume,
        base_price_usd=number(a.get("base_token_price_usd")),
        quote_price_usd=number(a.get("quote_token_price_usd")),
        fee_bps=bps,
        fee_source="provider" if fee is not None else "scenario",
        fee_apr_pct=volume / tvl * bps / 100 * 365
        if tvl and volume is not None
        else None,
    )


def pool_rows(response):
    if not isinstance(response.get("data"), list):
        raise DataError("Pool list missing from provider response", 502)
    return [parse_pool(p) for p in response["data"]]


async def trending(client):
    return pool_rows(await client.cg(NET + "/trending_pools"))


async def token_pools(client, mint):
    return pool_rows(await client.cg(f"{NET}/tokens/{mint}/pools"))


def get_bars(response):
    try:
        return response["data"]["attributes"]["ohlcv_list"]
    except (KeyError, TypeError):
        raise DataError("Provider returned no OHLCV list", 502) from None


async def replay(
    client, address, timeframe, *, pool=None, start=None, end=None, **scenario
):
    step = INTERVAL[timeframe]
    cutoff = (end if end is not None else int(time.time())) // step * step
    limit = (
        (cutoff - start) // step
        if start is not None
        else (168 if timeframe == "hour" else 90)
    )
    if not 1 <= limit <= 1000:
        raise DataError("The replay requires 1 to 1000 completed candles", 422)
    params = dict(
        aggregate=1,
        limit=limit,
        before_timestamp=cutoff - 1,
        include_empty_intervals="true",
    )
    path = f"{NET}/pools/{address}/ohlcv/{timeframe}"
    series = []
    for currency, token in [("token", "base"), ("usd", "quote")]:
        data = await client.cg(path, {**params, "currency": currency, "token": token})
        try:
            bars = candles(get_bars(data)).values()
        except (TypeError, ValueError) as exc:
            raise DataError("Malformed OHLCV data", 502) from exc
        series.append(
            [
                b
                for b in bars
                if b[0] + step <= cutoff and (start is None or b[0] >= start)
            ]
        )
    if not series[0] or not series[1]:
        raise DataError(
            "No historical marks for this pool and window; outcome unresolved", 422
        )
    try:
        times = sorted(candles(series[0]))
        if start is not None and (times[0] != start or times[-1] + step != cutoff):
            raise ValueError("Incomplete fixed-cohort window; outcome unresolved")
        if pool is None:
            try:
                pool = parse_pool((await client.cg(f"{NET}/pools/{address}"))["data"])
            except DataError as e:
                if e.status != 404 or scenario["fee_bps"] != 0:
                    raise
                pool = dict(address=address, name=address, tvl_usd=None, dex=None)
        result = backtest(*series, tvl_usd=pool["tvl_usd"], step=step, **scenario)
    except ValueError as exc:
        raise DataError(str(exc), 422) from None
    return {
        **result,
        "pool": pool,
        "scenario": scenario,
        "timeframe": timeframe,
        "window_end": cutoff,
        "last_mark": times[-1] + step,
        "coverage": (
            "stale_terminal"
            if times[-1] + step < cutoff
            else "untraded_terminal"
            if result["terminal_volume_usd"] == 0 and result["pt"] > 0
            else "through_window_end"
        ),
        "tvl_basis": "cohort snapshot"
        if start is not None
        else "current pool snapshot",
        "quote": "base in quote units; NAV marked in USD",
    }


async def compare(client, mint):
    pools = await token_pools(client, mint)
    # Keep the highest-ranked pool per venue before filling remaining slots.
    seen, chosen = set(), []
    for p in pools:
        if p["dex"] not in seen:
            chosen.append(p)
            seen.add(p["dex"])
    for p in pools:
        if p not in chosen:
            chosen.append(p)
    rows = []
    for p in chosen[:6]:
        item = {**p, "il_pct": None, "start": None, "end": None}
        try:
            cutoff = int(time.time()) // 86400 * 86400
            raw = get_bars(
                await client.cg(
                    f"{NET}/pools/{p['address']}/ohlcv/day",
                    dict(
                        currency="token",
                        token="base",
                        limit=7,
                        before_timestamp=cutoff - 1,
                        include_empty_intervals="true",
                    ),
                )
            )
            bars = sorted(candles(raw).values())
            if (
                len(bars) != 7
                or [b[0] for b in bars]
                != list(range(cutoff - 7 * 86400, cutoff, 86400))
                or bars[0][1] <= 0
            ):
                raise ValueError("Incomplete seven-day window")
            item.update(
                il_pct=cp_il(bars[-1][4] / bars[0][1]) * 100,
                start=bars[0][0],
                end=cutoff,
            )
        except (ValueError, DataError) as exc:
            item["issue"] = str(exc)
        rows.append(item)
    return dict(rows=rows, available_pools=len(pools))


async def funding_desk(client, taker_bps):
    raw = await client.cg(
        "/derivatives",
        {"coin_ids": "bitcoin,ethereum,solana", "contract_type": "perpetual"},
    )
    rows, issues = [], []
    for v in raw:
        symbol, base = v.get("symbol", ""), v.get("index_id")
        mark, index, rate = (
            number(v.get(k)) for k in ("price", "index", "funding_rate")
        )
        traded = number(v.get("last_traded_at"))
        if (
            base not in ("BTC", "ETH", "SOL")
            or v.get("contract_type") != "perpetual"
            or not traded
            or abs(time.time() - traded) > 3600
            or None in (mark, index, rate)
            or min(mark, index) <= 0
        ):
            continue
        venue = v.get("exchange_id") or v["market"]
        rows.append(
            dict(
                venue=venue,
                symbol=symbol,
                asset=base,
                mark=mark,
                index=index,
                observed_at=traded,
                source="CoinGecko",
                hours=8,
                interval_note="8h assumed",
                open_interest=number(v.get("open_interest")),
                spread_pct=number(v.get("spread")),
                **funding(mark, index, rate / 100, 8, taker_bps),
            )
        )
    try:
        premiums = await client.get("Binance", "/fapi/v1/premiumIndex")
        info = await client.get("Binance", "/fapi/v1/fundingInfo", ttl=3600)
        intervals = {i["symbol"]: i["fundingIntervalHours"] for i in info}
        for v in premiums:
            symbol = v["symbol"]
            if symbol not in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
                continue
            ts = float(v["time"]) / 1000
            if abs(time.time() - ts) > 3600:
                continue
            hours = float(intervals.get(symbol, 8))
            mark, index, rate = map(
                float, (v["markPrice"], v["indexPrice"], v["lastFundingRate"])
            )
            old = next(
                (
                    r
                    for r in rows
                    if r["venue"] == "binance_futures" and r["symbol"] == symbol
                ),
                {},
            )
            if old:
                rows.remove(old)
            rows.append(
                dict(
                    venue="binance_futures",
                    symbol=symbol,
                    asset=symbol[:-4],
                    source="Binance",
                    observed_at=ts,
                    hours=hours,
                    interval_note="venue schedule",
                    mark=mark,
                    index=index,
                    open_interest=old.get("open_interest"),
                    spread_pct=old.get("spread_pct"),
                    **funding(mark, index, rate, hours, taker_bps),
                )
            )
    except DataError as exc:
        issues.append(str(exc))
    rows.sort(key=lambda r: -r["funding_apr_pct"])
    pairs = []
    for base in ("BTC", "ETH", "SOL"):
        # Rank only linear USDT contracts identifiable from both symbol and underlying.
        group = [
            r
            for r in rows
            if r["asset"] == base
            and r["symbol"].replace("-", "").replace("_", "")
            in (base + "USDT", base + "USDTPERP", base + "USDTSWAP")
        ]
        matches = [(a, b) for a in group for b in group if a["venue"] != b["venue"]]
        if matches:
            short, long = max(
                matches,
                key=lambda ab: ab[0]["funding_apr_pct"] - ab[1]["funding_apr_pct"],
            )
            diff = short["funding_apr_pct"] - long["funding_apr_pct"]
            pairs.append(
                dict(
                    asset=base,
                    short=short["venue"],
                    long=long["venue"],
                    apr_pct=diff,
                    breakeven_days=4 * taker_bps * 365 / (100 * diff)
                    if diff > 0
                    else None,
                )
            )
    return dict(
        rows=rows,
        pairs=sorted(pairs, key=lambda p: -p["apr_pct"]),
        issues=issues,
        taker_bps=taker_bps,
    )


async def rwa(client):
    assets = await client.cg(
        "/coins/markets",
        dict(
            vs_currency="usd",
            category="tokenized-stock",
            per_page=50,
            page=1,
            order="volume_desc",
        ),
        300,
    )
    # Focus the monitor on issuer-verifiable xStocks, descending reported turnover.
    selected = [
        a for a in assets if "xstock" in a["id"] and a["symbol"].lower().endswith("x")
    ][:5]
    rows = []
    for a in selected:
        row = dict(
            name=a["name"],
            symbol=a["symbol"].upper(),
            coin_id=a["id"],
            mint=None,
            price=None,
            market_volume_usd=a.get("total_volume"),
            market_price=a.get("current_price"),
            market_basis_bps=None,
            volume_usd=None,
            tvl_usd=None,
            reference=None,
            basis_bps=None,
            pool=None,
            impacts={},
            issues=[],
            reference_kind="Issuer indicative USD per token",
        )
        rows.append(row)
        try:
            info = await client.cg(
                "/coins/" + a["id"],
                dict(
                    localization="false",
                    tickers="false",
                    market_data="false",
                    community_data="false",
                    developer_data="false",
                ),
                3600,
            )
            row["mint"] = info.get("platforms", {}).get("solana")
            if not row["mint"]:
                row["issues"].append("No Solana deployment")
                continue
            pools = await token_pools(client, row["mint"])
            if not pools:
                row["issues"].append("No indexed Solana pool")
                continue
            p = max(pools, key=lambda p: p["tvl_usd"] or 0)
            price = (
                p["base_price_usd"]
                if p["base_mint"] == row["mint"]
                else p["quote_price_usd"]
                if p["quote_mint"] == row["mint"]
                else None
            )
            row.update(
                price=price,
                pool=p["address"],
                dex=p["dex"],
                volume_usd=p["volume_usd"],
                tvl_usd=p["tvl_usd"],
                impacts={str(n): impact(n, p["tvl_usd"]) for n in (1000, 10000, 50000)},
            )
            if price is not None and row["market_price"] and row["market_price"] > 0:
                row["market_basis_bps"] = basis_bps(price, row["market_price"])
            sym = a["symbol"][:-1].upper() + "x"
            reference = number(
                (
                    await client.get(
                        "xStocks", f"/public/assets/{sym}/price-data", ttl=90
                    )
                ).get("quote")
            )
            if reference and reference > 0 and price is not None:
                row.update(reference=reference, basis_bps=basis_bps(price, reference))
            else:
                row["issues"].append("Issuer quote unavailable")
        except DataError as exc:
            row["issues"].append(str(exc))
    return dict(
        rows=rows,
        selection="Up to five xStocks from the first 50 by category turnover",
        depth_model="Single-pool balanced constant-product proxy, excluding fees",
    )
