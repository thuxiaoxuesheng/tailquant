import asyncio
import base64
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from solders.hash import Hash
from solders.instruction import Instruction
from solders.pubkey import Pubkey
from backend.actions import TOKEN_PROGRAM, RAY_PROGRAMS
from solders.keypair import Keypair
from solders.message import MessageV0
from solders.signature import Signature
from solders.system_program import TransferParams, transfer
from solders.transaction import VersionedTransaction

from backend.app import create_app
from backend.config import SOL, USDC
from backend.coingecko_client import MarketClient, DataError
from backend.store import Store
from scripts.alerts import deliver, poll
from backend.cohorts import run_cohort


# Entire module uses controlled HTTP fixtures. Live smoke is a separate command.
class Feed:
    def __init__(self):
        self.calls = []
        self.low_output = False
        self.bad_sim = False
        self.closed = False
        self.binance_status = 200
        self.missing = set()
        self.old = False
        self.signer = Keypair().pubkey()
        msg = MessageV0.try_compile(
            self.signer,
            [Instruction(Pubkey.from_string(sorted(RAY_PROGRAMS)[0]), b"fixture", [])],
            [],
            Hash.default(),
        )
        self.tx = base64.b64encode(
            bytes(VersionedTransaction.populate(msg, [Signature.default()]))
        ).decode()

    def pool(self, address=SOL):
        return dict(
            attributes=dict(
                address=address,
                name="Fixture pair",
                reserve_in_usd="1000000",
                volume_usd={"h24": "50000"},
                base_token_price_usd="101",
                quote_token_price_usd="1",
                pool_fee_percentage=".25",
            ),
            relationships={
                k: {"data": {"id": v}}
                for k, v in [
                    ("base_token", "solana_" + SOL),
                    ("quote_token", "solana_" + USDC),
                    ("dex", "orca"),
                ]
            },
        )

    def __call__(self, req):
        p = req.url.path
        self.calls.append(req)
        if req.url.host == "pro-api.coingecko.com":
            assert req.headers.get("x-cg-pro-api-key") == "fixture-key"
        else:
            assert "x-cg-pro-api-key" not in req.headers
        if p.endswith("trending_pools") or "/tokens/" in p:
            d = {"data": [self.pool()]}
        elif "/ohlcv/" in p:
            if any(a in p for a in self.missing):
                return httpx.Response(404, json={"error": "delisted"})
            step = 3600 if p.endswith("hour") else 86400
            stop = int(req.url.params["before_timestamp"]) + 1
            n = min(7, int(req.url.params["limit"]))
            bars = [[stop - i * step, 1, 1, 1, 1, 100] for i in range(1, n + 1)]
            d = {"data": {"attributes": {"ohlcv_list": bars}}}
        elif "/pools/" in p:
            d = {"data": self.pool()}
        elif p.endswith("derivatives"):
            d = [
                dict(
                    market=v,
                    exchange_id=v,
                    symbol="SOLUSDT",
                    index_id="SOL",
                    price="101",
                    index=100,
                    funding_rate=f,
                    contract_type="perpetual",
                    last_traded_at=int(time.time()),
                    open_interest=500000,
                    spread=0.02,
                )
                for v, f in (("other", 0.02), ("binance_futures", 0.01))
            ]
        elif p.endswith("fundingInfo"):
            d = [dict(symbol="SOLUSDT", fundingIntervalHours=4)]
        elif p.endswith("premiumIndex"):
            if self.binance_status != 200:
                return httpx.Response(self.binance_status, json={})
            d = [
                dict(
                    symbol="SOLUSDT",
                    markPrice="101",
                    indexPrice="100",
                    lastFundingRate=".0003",
                    time=time.time() * 1000,
                )
            ]
        elif p.endswith("/coins/markets"):
            d = [
                dict(
                    id="nvidia-xstock",
                    name="Nvidia xStock",
                    symbol="nvdax",
                    current_price=102,
                    total_volume=1000,
                )
            ]
        elif "/coins/" in p:
            d = dict(platforms=dict(solana=SOL))
        elif p.endswith("price-data"):
            d = dict(quote=None if self.closed else 100)
        elif "/compute/" in p:
            d = dict(
                success=True,
                data=dict(
                    inputMint=SOL,
                    outputMint=USDC,
                    inputAmount="10000000",
                    otherAmountThreshold="500000",
                    slippageBps=50,
                ),
            )
        elif "/transaction/" in p:
            d = dict(success=True, data=[{"transaction": self.tx}])
        elif req.url.host == "rpc.example":
            if json.loads(req.content)["method"] == "getMultipleAccounts":
                d = {
                    "result": {
                        "context": {"slot": 10},
                        "value": [{"lamports": 20000000}, None],
                    }
                }
            else:
                assert json.loads(req.content)["method"] == "simulateTransaction"
                units = 1 if self.low_output else 510000
                raw = (
                    bytes(Pubkey.from_string(USDC))
                    + bytes(self.signer)
                    + units.to_bytes(8, "little")
                    + bytes(93)
                )
                token = dict(
                    lamports=2039280,
                    owner=TOKEN_PROGRAM,
                    data=[base64.b64encode(raw).decode(), "base64"],
                )
                d = {
                    "result": {
                        "value": {
                            "err": "unfunded" if self.bad_sim else None,
                            "accounts": [{"lamports": 7955720}, token],
                        }
                    }
                }
        elif req.url.host == "hooks.example":
            d = {"ok": True}
        else:
            raise AssertionError(p)
        return httpx.Response(200, json=d)


@pytest.fixture
def env(tmp_path):
    feed = Feed()
    cfg = dict(
        key="fixture-key",
        db=tmp_path / "state.sqlite",
        admin="p" * 40,
        webhook="https://hooks.example/incoming",
        bot=None,
        chat=None,
        rpc="https://rpc.example",
        url="https://desk.example",
    )
    return cfg, feed


@pytest.fixture
def desk(env):
    cfg, feed = env
    with TestClient(create_app(cfg, httpx.MockTransport(feed))) as api:
        yield api, feed, cfg


def test_trending_caches_and_attributes(desk):
    api, feed, _ = desk
    assert api.get("/api/health").json()["coingecko"] == "pro"
    r = api.get("/api/pools/trending").json()
    assert r["rows"][0]["fee_apr_pct"] == pytest.approx(4.5625)
    assert r["sources"][0]["status"] == "fetched"
    assert api.get("/api/pools/trending").json()["sources"][0]["status"] == "cache"
    assert len(feed.calls) == 1 and "fixture-key" not in str(r)


@pytest.mark.parametrize("timeframe", ["hour", "day"])
def test_replay(desk, timeframe):
    api, feed, _ = desk
    r = api.post("/api/backtest/lp", json=dict(pool_address=SOL, timeframe=timeframe))
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["coverage"] == "through_window_end" and d["candles"] == 7
    assert len(d["sources"]) == 3 and d["pct_time_in_range"] == 100
    assert {
        req.url.params.get("currency")
        for req in feed.calls
        if "/ohlcv/" in req.url.path
    } == {"token", "usd"}


@pytest.mark.parametrize(
    "extra",
    [
        dict(range_pct=101),
        dict(pool_address="bad"),
        dict(timeframe="year"),
        dict(capital_usd=-1),
    ],
)
def test_invalid_replay(desk, extra):
    api, feed, _ = desk
    assert (
        api.post("/api/backtest/lp", json={"pool_address": SOL, **extra}).status_code
        == 422
    )
    assert not feed.calls


def test_comparator(desk):
    api, _, _ = desk
    row = api.get("/api/pools/compare", params={"token": SOL}).json()["rows"][0]
    assert row["dex"] == "orca" and row["il_pct"] == 0


def test_perps_dedupe_and_pair(desk):
    api, _, _ = desk
    d = api.get("/api/funding/basis").json()
    assert len(d["rows"]) == 2
    assert d["rows"][0]["funding_apr_pct"] == pytest.approx(65.7)
    assert d["rows"][0]["open_interest"] == 500000
    p = d["pairs"][0]
    assert p["short"] == "binance_futures" and p["long"] == "other"
    assert p["apr_pct"] == pytest.approx(65.7 - 21.9)


@pytest.mark.parametrize("code", [429, 451])
def test_gate_is_respected(desk, code):
    api, feed, _ = desk
    feed.binance_status = code
    for _ in range(2):
        d = api.get("/api/funding/basis").json()
        assert len(d["rows"]) == 2 and str(code) in d["issues"][0]
    assert len([r for r in feed.calls if r.url.host == "fapi.binance.com"]) == 1


@pytest.mark.parametrize("closed", [True, False])
def test_equity_reference(desk, closed):
    api, feed, _ = desk
    feed.closed = closed
    d = api.get("/api/rwa/liquidity").json()["rows"][0]
    assert d["price"] == 101 and d["market_basis_bps"] == pytest.approx(
        (101 / 102 - 1) * 10000
    )
    assert (d["basis_bps"] is None) if closed else d["basis_bps"] == pytest.approx(100)
    assert d["impacts"]["10000"] == pytest.approx(100 / 51)


RULE = dict(
    metric="funding_basis_bps",
    target="other/SOLUSDT",
    op="gte",
    threshold=90,
    channel="desk",
)
AUTH = {"Authorization": "Bearer " + "a" * 40}


def test_alert_persistence_and_isolation(desk):
    api, _, cfg = desk
    assert api.post("/api/alerts", json=RULE).status_code == 401
    saved = api.post("/api/alerts", json=RULE, headers=AUTH)
    assert saved.status_code == 201
    assert api.get("/api/alerts", headers=AUTH).json()["rows"][0]["threshold"] == 90
    assert not api.get(
        "/api/alerts", headers={"Authorization": "Bearer " + "b" * 40}
    ).json()["rows"]
    store = Store(cfg["db"])
    rule = store.rules()[0]
    for mark in (89, 91, 95, 88, 100):
        store.evaluate(rule, mark)
    assert len(api.get("/api/alerts", headers=AUTH).json()["events"]) == 2


def test_alert_delivery(env):
    cfg, feed = env

    async def check():
        c = MarketClient(cfg, httpx.MockTransport(feed))
        store = Store(cfg["db"])
        store.create("owner", {**RULE, "channel": "webhook"})
        await poll(cfg, store, c)
        for _ in range(2):
            await deliver(cfg, store, c.http)
        assert store.events("owner")[0]["status"] == "delivered"
        assert sum(r.url.host == "hooks.example" for r in feed.calls) == 1
        await c.http.aclose()

    asyncio.run(check())


def test_pro_channel_gate(desk):
    api, _, cfg = desk
    rule = {**RULE, "channel": "webhook"}
    assert api.post("/api/alerts", headers=AUTH, json=rule).status_code == 403
    assert (
        api.post(
            "/api/alerts",
            headers={"Authorization": "Bearer " + cfg["admin"]},
            json=rule,
        ).status_code
        == 201
    )


@pytest.mark.parametrize("path", ["/actions.json", "/api/actions/rebalance"])
def test_action_preflight(desk, path):
    api, _, _ = desk
    for r in (api.options(path), api.get(path)):
        assert r.status_code in (200, 204)
        assert r.headers["access-control-allow-origin"] == "*"
        assert "X-Accept-Action-Version" in r.headers["access-control-allow-headers"]
        assert r.headers["x-blockchain-ids"].startswith("solana:")


@pytest.mark.parametrize(
    "mode",
    [
        "success",
        "wrong_payer",
        "failed_sim",
        "invalid_bytes",
        "low_output",
        "unrelated_program",
    ],
)
def test_blink_only_returns_simulated_unsigned(desk, mode):
    api, feed, _ = desk
    feed.bad_sim = mode == "failed_sim"
    feed.low_output = mode == "low_output"
    if mode == "unrelated_program":
        ix = transfer(
            TransferParams(
                from_pubkey=feed.signer, to_pubkey=Keypair().pubkey(), lamports=1
            )
        )
        msg = MessageV0.try_compile(feed.signer, [ix], [], Hash.default())
        feed.tx = base64.b64encode(
            bytes(VersionedTransaction.populate(msg, [Signature.default()]))
        ).decode()
    if mode == "invalid_bytes":
        feed.tx = "bad"
    account = SOL if mode == "wrong_payer" else str(feed.signer)
    r = api.post("/api/actions/rebalance", json={"account": account})
    assert r.headers["access-control-allow-origin"] == "*"
    assert r.status_code == (200 if mode == "success" else 422)
    assert ("transaction" in r.json()) == (mode == "success")


def test_fixed_cohort_retains_delisted_member(env):
    cfg, feed = env

    async def check():
        c = MarketClient(cfg, httpx.MockTransport(feed))
        store = Store(cfg["db"])
        members = [
            dict(name="Original", address=a, dex="orca", fee_bps=30, tvl_usd=100000)
            for a in (SOL, USDC)
        ]
        store.capture("frozen", int(time.time()) - 90000, members, "fixture")
        feed.missing.add(USDC)
        report = await run_cohort(c, store.cohort("frozen"), 1)
        assert report["members"] == 2 and [r["status"] for r in report["rows"]] == [
            "marked",
            "unresolved",
        ]
        assert report["portfolio_pnl_usd"] is None
        assert not any(r.url.path.endswith("trending_pools") for r in feed.calls)
        await c.http.aclose()

    asyncio.run(check())


def test_open_cohort_waits(desk):
    api, feed, cfg = desk
    Store(cfg["db"]).capture("recent", int(time.time()), [dict(address=SOL)], "fixture")
    assert api.get("/api/cohorts").json()["rows"][0]["count"] == 1
    assert api.get("/api/cohorts/recent").status_code == 409 and not feed.calls


def test_rule_delete_scoped(desk):
    api, _, _ = desk
    rule = api.post("/api/alerts", headers=AUTH, json=RULE).json()["id"]
    path = f"/api/alerts/{rule}"
    assert (
        api.delete(path, headers={"Authorization": "Bearer " + "z" * 40}).status_code
        == 404
    )
    assert api.delete(path, headers=AUTH).status_code == 204
    assert api.get("/api/alerts", headers=AUTH).json()["rows"] == []


def test_nonfinite_rejected(desk):
    api, feed, _ = desk
    body = '{"pool_address":"' + SOL + '","capital_usd":NaN}'
    assert (
        api.post(
            "/api/backtest/lp",
            content=body,
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    assert not feed.calls


def test_fresh_client_obeys_persisted_pause(env):
    cfg, feed = env
    feed.binance_status = 429

    async def check():
        for _ in range(2):
            c = MarketClient(cfg, httpx.MockTransport(feed))
            with pytest.raises(DataError, match="429"):
                await c.get("Binance", "/fapi/v1/premiumIndex")
            await c.http.aclose()
        assert len(feed.calls) == 1

    asyncio.run(check())


def test_public_api_with_no_key(env):
    cfg, feed = env
    with TestClient(create_app({**cfg, "key": ""}, httpx.MockTransport(feed))) as api:
        assert api.get("/api/pools/trending").status_code == 200
        assert feed.calls[0].url.host == "api.coingecko.com"
        assert "x-cg-pro-api-key" not in feed.calls[0].headers
