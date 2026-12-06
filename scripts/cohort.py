"""Freeze discovery membership and TVL before a forward replay. UTC epoch seconds."""

import argparse
import asyncio
import json
import time
from backend.coingecko_client import MarketClient
from backend.config import settings, NET
from backend.markets import trending
from backend.cohorts import run_cohort
from backend.store import Store


async def run(args):
    cfg = settings()
    store, client = Store(cfg["db"]), MarketClient(cfg)
    try:
        if args.command == "capture":
            existing = store.cohort(args.name)
            if existing:
                return dict(
                    cohort=args.name,
                    captured=existing["captured"],
                    members=len(existing["members"]),
                )
            members = await trending(client)
            if not members:
                raise SystemExit("No pool membership returned")
            ts = int(time.time())
            store.capture(args.name, ts, members, NET + "/trending_pools")
            return dict(cohort=args.name, captured=ts, members=len(members))
        cohort = store.cohort(args.name)
        if not cohort:
            raise SystemExit("Unknown cohort")
        return await run_cohort(client, cohort, args.hours)
    finally:
        await client.http.aclose()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["capture", "replay"])
    p.add_argument("name")
    p.add_argument("--hours", type=int, default=24)
    print(json.dumps(asyncio.run(run(p.parse_args())), indent=2))
