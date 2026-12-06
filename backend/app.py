import hashlib
import secrets
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, AfterValidator, model_validator
from solders.pubkey import Pubkey

from . import actions, markets
from .cohorts import run_cohort
from .coingecko_client import DataError, MarketClient, evidence, stamp
from .config import ROOT, settings
from .store import Store


def address(value):
    try:
        return str(Pubkey.from_string(value))
    except ValueError:
        raise ValueError("Expected a 32-byte base58 Solana address") from None


Address = Annotated[str, AfterValidator(address)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Scenario(Input):
    pool_address: Address
    timeframe: Literal["hour", "day"] = "hour"
    range_pct: float = Field(20, ge=5, le=100)
    capital_usd: float = Field(10000, gt=0, le=1e9)
    fee_bps: float = Field(30, ge=0, le=1000)
    slippage_bps: float = Field(10, ge=0, le=1000)


class Rule(Input):
    metric: Literal["funding_basis_bps", "clmm_il_pct", "equity_basis_bps"]
    target: str = Field(min_length=1, max_length=130)
    op: Literal["gte", "lte"]
    threshold: float = Field(ge=-1e7, le=1e7)
    channel: Literal["desk", "webhook", "telegram"] = "desk"

    @model_validator(mode="after")
    def target_matches_metric(self):
        if self.metric == "clmm_il_pct":
            address(self.target)
        if self.metric == "funding_basis_bps" and self.target.count("/") != 1:
            raise ValueError("Funding target must be venue/symbol")
        return self


class Account(Input):
    account: Address


def create_app(cfg=None, transport=None):
    cfg = cfg or settings()

    @asynccontextmanager
    async def life(app):
        app.state.client = MarketClient(cfg, transport)
        app.state.store = Store(cfg["db"])
        try:
            yield
        finally:
            await app.state.client.http.aclose()

    app = FastAPI(title="TailQuant", version="1.0.0", lifespan=life)
    action_paths = {"/actions.json", "/api/actions/rebalance"}

    @app.middleware("http")
    async def context(request, call_next):
        token = evidence.set([])
        try:
            if request.method == "OPTIONS" and request.url.path in action_paths:
                response = Response(status_code=204)
            else:
                response = await call_next(request)
            if request.url.path in action_paths:
                response.headers.update(actions.HEADERS)
            return response
        finally:
            evidence.reset(token)

    def result(**fields):
        return dict(**fields, generated_at=stamp(), sources=evidence.get() or [])

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        detail = [{"loc": list(err["loc"]), "msg": err["msg"]} for err in exc.errors()]
        return JSONResponse(
            {"message": detail[0]["msg"], "detail": detail}, status_code=422
        )

    @app.exception_handler(DataError)
    async def data_error(req, exc):
        return JSONResponse(result(message=str(exc)), status_code=exc.status)

    @app.get("/api/health")
    async def health():
        return dict(
            status="ok",
            version=app.version,
            coingecko="pro" if cfg["key"] else "public",
        )

    @app.get("/api/pools/trending")
    async def trending():
        return result(rows=await markets.trending(app.state.client))

    @app.post("/api/backtest/lp")
    async def replay(request: Scenario):
        fields = request.model_dump(exclude={"pool_address", "timeframe"})
        return result(
            **await markets.replay(
                app.state.client, request.pool_address, request.timeframe, **fields
            )
        )

    @app.get("/api/pools/compare")
    async def compare(token: Address):
        return result(**await markets.compare(app.state.client, token))

    @app.get("/api/funding/basis")
    async def funding(taker_bps: Annotated[float, Query(ge=0, le=100)] = 5):
        return result(**await markets.funding_desk(app.state.client, taker_bps))

    @app.get("/api/rwa/liquidity")
    async def equities():
        return result(**await markets.rwa(app.state.client))

    @app.get("/api/cohorts")
    async def cohorts():
        return dict(rows=app.state.store.cohorts())

    @app.get("/api/cohorts/{name}")
    async def cohort(name: str, hours: Annotated[int, Query(ge=1, le=1000)] = 1):
        frozen = app.state.store.cohort(name)
        if not frozen:
            raise HTTPException(404, "Unknown cohort")
        return result(**await run_cohort(app.state.client, frozen, hours))

    def owner(auth):
        key = (auth or "").removeprefix("Bearer ")
        if not auth or not auth.startswith("Bearer ") or not 32 <= len(key) <= 256:
            raise HTTPException(
                401, "Provide a private workspace bearer token of 32–256 characters"
            )
        return hashlib.sha256(key.encode()).hexdigest()

    @app.post("/api/alerts", status_code=201)
    async def create_rule(
        rule: Rule, authorization: Annotated[str | None, Header()] = None
    ):
        workspace = owner(authorization)
        if rule.channel != "desk":
            if not cfg["admin"] or not secrets.compare_digest(
                authorization.encode(), ("Bearer " + cfg["admin"]).encode()
            ):
                raise HTTPException(
                    403, "Delivery requires the configured Pro workspace"
                )
            if (rule.channel == "telegram" and not (cfg["bot"] and cfg["chat"])) or (
                rule.channel == "webhook" and not cfg["webhook"]
            ):
                raise HTTPException(
                    409, "Configure this delivery destination on the server"
                )
        try:
            return dict(
                id=app.state.store.create(workspace, rule.model_dump()),
                **rule.model_dump(),
            )
        except ValueError as e:
            raise HTTPException(409, str(e)) from None

    @app.delete("/api/alerts/{rule_id}", status_code=204)
    async def remove_rule(
        rule_id: int, authorization: Annotated[str | None, Header()] = None
    ):
        if not app.state.store.remove(owner(authorization), rule_id):
            raise HTTPException(404, "Rule unavailable")
        return Response(status_code=204)

    @app.get("/api/alerts")
    async def rules(authorization: Annotated[str | None, Header()] = None):
        workspace = owner(authorization)
        return dict(
            rows=app.state.store.rules(workspace),
            events=app.state.store.events(workspace),
        )

    @app.get("/actions.json")
    async def manifest():
        return {
            "rules": [
                {
                    "pathPattern": "/api/actions/rebalance",
                    "apiPath": "/api/actions/rebalance",
                }
            ]
        }

    @app.get("/api/actions/rebalance")
    async def descriptor():
        return actions.descriptor(cfg["url"])

    @app.post("/api/actions/rebalance")
    async def hedge(body: Account):
        client = app.state.client
        if client.action_lock.locked():
            raise DataError(
                "Another hedge simulation is in progress. Try again shortly.", 429
            )
        async with client.action_lock:
            return await actions.prepare(client, body.account)

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="terminal")
    return app


app = create_app()
