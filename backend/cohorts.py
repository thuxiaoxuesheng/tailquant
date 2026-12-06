import time
from .coingecko_client import DataError
from .markets import replay


async def run_cohort(client, cohort, hours):
    start = ((cohort["captured"] + 3599) // 3600) * 3600
    end = start + hours * 3600
    if not 1 <= hours <= 1000 or end > time.time():
        raise DataError(
            "Forward window has not closed. First eligible close is shown in UTC.", 409
        )
    rows = []
    for pool in cohort["members"]:
        key = (cohort["id"], hours, pool["address"], "lp-v1")
        saved = client.store.saved_mark(key)
        if saved is not None:
            rows.append(saved)
            continue
        item = dict(address=pool["address"], name=pool["name"], dex=pool["dex"])
        try:
            data = await replay(
                client,
                pool["address"],
                "hour",
                pool=pool,
                start=start,
                end=end,
                capital_usd=10000,
                range_pct=20,
                fee_bps=pool["fee_bps"],
                slippage_bps=10,
            )
            if data["terminal_volume_usd"] == 0 and data["pt"] > 0:
                raise DataError("Terminal interval has no trades; exit mark unresolved")
            item.update(
                status="marked",
                pnl=data["net_pnl_usd"],
                zero_price=data["zero_price_observed"],
                zero_volume_bars=data["zero_volume_bars"],
            )
            client.store.save_mark(key, item)
        except DataError as exc:
            item.update(status="unresolved", reason=str(exc))
        rows.append(item)
    return dict(
        cohort=cohort["id"],
        start=start,
        end=end,
        members=len(rows),
        rows=rows,
        portfolio_pnl_usd=sum(r["pnl"] for r in rows)
        if all(r["status"] == "marked" for r in rows)
        else None,
    )
