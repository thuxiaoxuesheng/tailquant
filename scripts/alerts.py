"""Single polling pass. Schedule once per five minutes; outbound delivery is opt-in."""

import argparse
import asyncio
import json
import time
import httpx
from backend.config import settings
from backend.coingecko_client import DataError, MarketClient
from backend.markets import funding_desk, replay, rwa
from backend.store import Store


async def poll(cfg, store, client):
    memo, issues = {}, []
    for rule in store.rules():
        metric, target = rule["metric"], rule["target"]
        key = (metric, target if metric == "clmm_il_pct" else "*")
        if key not in memo:
            try:
                if metric == "funding_basis_bps":
                    data = await funding_desk(client, 5)
                    memo[key] = {
                        r["venue"] + "/" + r["symbol"]: r["basis_bps"]
                        for r in data["rows"]
                    }
                elif metric == "equity_basis_bps":
                    data = await rwa(client)
                    memo[key] = {r["symbol"]: r["basis_bps"] for r in data["rows"]}
                else:
                    data = await replay(
                        client,
                        target,
                        "hour",
                        capital_usd=10000,
                        range_pct=20,
                        fee_bps=0,
                        slippage_bps=0,
                    )
                    memo[key] = (
                        {target: data["clmm_il_pct"]}
                        if data["coverage"] == "through_window_end"
                        else {}
                    )
            except DataError as exc:
                issues.append(str(exc))
                memo[key] = {}
        value = memo[key].get(target)
        if value is not None:
            store.evaluate(rule, value)
    return issues


async def deliver(cfg, store, http):
    # Claim before sending. Ambiguous outcomes are retained for manual reconciliation.
    with store.conn() as db:
        pending = list(
            db.execute(
                "SELECT e.*,a.channel,a.metric,a.target FROM events e JOIN alerts a ON e.alert_id=a.id WHERE status='pending' ORDER BY e.id LIMIT 50"
            )
        )
    for row in pending:
        telegram = row["channel"] == "telegram"
        if (
            telegram
            and not (cfg["bot"] and cfg["chat"])
            or not telegram
            and not cfg["webhook"]
        ):
            continue
        if store.paused("delivery:" + row["channel"])[0] > time.time():
            continue
        with store.conn() as db:
            if not db.execute(
                "UPDATE events SET status='sending' WHERE id=? AND status='pending'",
                (row["id"],),
            ).rowcount:
                continue
        msg = f"TailQuant #{row['id']} · {row['target']} · {row['metric']} = {row['value']:.4f}"
        url = (
            f"https://api.telegram.org/bot{cfg['bot']}/sendMessage"
            if telegram
            else cfg["webhook"]
        )
        body = (
            {"chat_id": cfg["chat"], "text": msg}
            if telegram
            else {"event_id": row["id"], "text": msg}
        )
        try:
            resp = await http.post(url, json=body)
            status = (
                "delivered" if resp.is_success else f"review_http_{resp.status_code}"
            )
            if resp.status_code in (401, 403, 418, 429, 451):
                store.pause("delivery:" + row["channel"], time.time() + 86400, status)
        except httpx.HTTPError:
            status = "review_unknown"
        with store.conn() as db:
            db.execute("UPDATE events SET status=? WHERE id=?", (status, row["id"]))
        if status != "delivered":
            break


async def main(send):
    cfg = settings()
    store, client = Store(cfg["db"]), MarketClient(cfg)
    try:
        issues = await poll(cfg, store, client)
        if send:
            await deliver(cfg, store, client.http)
        print(
            json.dumps(
                {
                    "rules": len(store.rules()),
                    "issues": issues,
                    "delivery_enabled": send,
                }
            )
        )
    finally:
        await client.http.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--deliver", action="store_true")
    asyncio.run(main(parser.parse_args().deliver))
