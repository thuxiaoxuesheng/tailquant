"""Live end-to-end check (no market fixtures, outbound messages or signed orders)."""

import argparse
import asyncio
import json
import sys
from contextlib import AsyncExitStack

import httpx
from backend.app import create_app
from backend.config import SOL


async def smoke(base_url):
    async with AsyncExitStack() as stack:
        if base_url:
            api = await stack.enter_async_context(
                httpx.AsyncClient(base_url=base_url, timeout=120)
            )
        else:
            app = create_app()
            await stack.enter_async_context(app.router.lifespan_context(app))
            api = await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url="http://tailquant.local",
                    transport=httpx.ASGITransport(app=app),
                    timeout=120,
                )
            )

        async def call(path, body=None):
            r = await api.get(path) if body is None else await api.post(path, json=body)
            data = r.json()
            if not r.is_success:
                raise RuntimeError(
                    f"{path}: HTTP {r.status_code} {data.get('message', 'request failed')}"
                )
            return data

        def emit(label, **fields):
            print(label, json.dumps(fields, ensure_ascii=False), flush=True)

        health = await call("/api/health")
        emit("health", **health)
        pools = await call("/api/pools/trending")
        p = next((p for p in pools["rows"] if p["tvl_usd"] and p["tvl_usd"] > 0), None)
        if not p:
            raise RuntimeError("No trending pool with a usable TVL")
        emit(
            "trending",
            pools=len(pools["rows"]),
            selected=p["name"],
            address=p["address"],
            observed=pools["sources"][0]["observed_at"],
        )
        lp = await call("/api/backtest/lp", dict(pool_address=p["address"]))
        if len(lp["curve"]) != lp["candles"] + 1 or lp["candles"] < 1:
            raise RuntimeError("Invalid curve length")
        emit(
            "lp",
            bars=lp["candles"],
            points=len(lp["curve"]),
            end_nav_usd=round(lp["end_nav_usd"], 2),
            net_vs_hodl_usd=round(lp["net_vs_hodl_usd"], 2),
            active_pct=round(lp["pct_time_in_range"], 2),
            coverage=lp["coverage"],
        )
        comp = await call("/api/pools/compare?token=" + SOL)
        marks = sum(r["il_pct"] is not None for r in comp["rows"])
        if not marks:
            raise RuntimeError("No comparator row with a complete IL window")
        emit(
            "compare",
            rows=len(comp["rows"]),
            complete_7d=marks,
            venues=[r["dex"] for r in comp["rows"]],
        )
        funding = await call("/api/funding/basis")
        if not funding["rows"] or not funding["pairs"]:
            raise RuntimeError("No cross-venue funding pair")
        emit(
            "funding",
            contracts=len(funding["rows"]),
            pairs=len(funding["pairs"]),
            direct_binance=sum(r["source"] == "Binance" for r in funding["rows"]),
            issues=funding["issues"],
        )
        rwa = await call("/api/rwa/liquidity")
        depth = sum(r["impacts"].get("1000") is not None for r in rwa["rows"])
        if not depth:
            raise RuntimeError("No priced RWA depth")
        emit(
            "rwa",
            assets=len(rwa["rows"]),
            depth_rows=depth,
            market_basis_rows=sum(r["market_basis_bps"] is not None for r in rwa["rows"]),
            issuer_basis_rows=sum(r["basis_bps"] is not None for r in rwa["rows"]),
            issues=sorted({s for r in rwa["rows"] for s in r["issues"]}),
        )
        meta = await call("/api/actions/rebalance")
        cors = await api.options("/api/actions/rebalance")
        if (
            meta.get("type") != "action"
            or cors.headers.get("access-control-allow-origin") != "*"
        ):
            raise RuntimeError("Blink discovery or preflight failed")
        emit("blink", action=meta["label"], preflight=cors.status_code)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--base-url", help="Check an already-running instance")
    try:
        asyncio.run(smoke(p.parse_args().base_url))
    except (RuntimeError, httpx.HTTPError) as exc:
        print("FAILED", str(exc), file=sys.stderr)
        sys.exit(1)
