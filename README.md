# TailQuant

TailQuant is a Solana liquidity research terminal for LPs and hedged trading desks. It answers three concrete questions. Did a concentrated position earn its divergence loss back? How long would a funding spread need to persist to pay for four fills? How much tokenized-equity liquidity can a single pool absorb?

Built in December 2026 for Superteam × CoinGecko Long Tail, Trading & Financial Markets. The pool replay engine, frozen-cohort workflow, carry comparison and equity monitor were built for this entry. CoinGecko market observations drive the application. A separate Raydium Action prepares a small SOL inventory hedge.

![LP simulator with a real Solana pool replay](docs/lp-lab.png)

![Funding desk comparing live contract observations](docs/funding-desk.png)

<details><summary>Mobile impermanent-loss chart</summary>

![Mobile impermanent-loss chart](docs/mobile-il.png)

</details>

## Run locally

Use Python 3.12 and a Vite 8 compatible Node release (tested with Node 26). Run commands from the TailQuant directory.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp -n .env.example .env
(cd frontend && npm ci && npm run build)
uvicorn backend.app:app --host 127.0.0.1 --port 8002
```

Open [the terminal](http://127.0.0.1:8002) or [interactive API documentation](http://127.0.0.1:8002/docs). For frontend development run `npm run dev` inside `frontend` alongside the API. Vite proxies API and Action calls to port 8002. The production build bundles React, icons, CSS and the SVG chart locally.

Set `COINGECKO_API_KEY` in the server environment or project `.env`. With this workstation’s project layout the loader can also read that single key from `../../.env`. Without a key it uses CoinGecko’s public host. Endpoint availability, history and quotas depend on plan. Errors carry the provider, HTTP status and observed endpoint where available. Credentials stay on the server and out of query strings, logs, browser bundles and Git.

## Three-minute walkthrough

1. Open **LP backtester**. The first live trending pool with a reported positive TVL loads automatically. Switch between NAV and IL, hover over the curve or toggle its legend. Change the range, capital or costs and click **Run backtest**. Compare matched-inventory IL with net dollars versus 50/50 HODL.
2. Open **Pool comparator** with the default wrapped SOL mint. Inspect pool turnover, the fee-tier source and seven-day IL. The comparator retains venues with incomplete seven-day coverage and explains their missing mark.
3. Open **Funding & basis**. The three underlying rows rank long/short venue spreads. The contract tape shows the price/index pair, assumed or reported interval, annualization, spread, open interest and fee recovery.
4. In **Equities & alerts**, compare impacts at three trade sizes. Save a desk alert. The wallet Action offers a fixed SOL inventory hedge. A failed preview includes an actionable simulation status.

## How CoinGecko API is used

| Endpoint under `/api/v3` | Use |
| --- | --- |
| `/onchain/networks/solana/trending_pools` | Discover current presets and optionally freeze a forward cohort with membership, timestamp and entry TVL |
| `/onchain/networks/solana/pools/{address}` | Pool identity, quote mint and reference TVL |
| `/onchain/networks/solana/pools/{address}/ohlcv/{hour\|day}` | Paired observations for the LP model. Base in quote units drives inventory; quote in USD provides USD valuation and USD turnover |
| `/onchain/networks/solana/tokens/{mint}/pools` | Pool comparison and xStocks market depth |
| `/derivatives` | BTC, ETH and SOL perpetual mark/last price, index, funding, spread, open interest and venue identity |
| `/coins/markets?category=tokenized-stock&vs_currency=usd` and `/coins/{id}` | Discover xStocks, read aggregate reference prices and resolve Solana mints |

Every market response includes queried URLs, fetch times and cache status. Per-source queues coalesce concurrent reads and pace requests. The bounded cache holds 384 responses, typically for 75 seconds. Issuer quotes, listings and slow-changing metadata have individual TTLs. A transient transport error or HTTP 5xx gets one paced retry. Access denials and rate limits stop calls to that source and record a durable SQLite cooldown. The client honors a longer CoinGecko/Binance/issuer Retry-After. It keeps the original source host and market identity.

Official references include [CoinGecko pool OHLCV](https://docs.coingecko.com/reference/pool-ohlcv-contract-address), [CoinGecko derivatives](https://docs.coingecko.com/reference/derivatives-tickers) and [CoinGecko pool data](https://docs.coingecko.com/reference/pool-address).

## LP mathematics and assumptions

All percentages returned with a `_pct` suffix are percentage points. One basis point equals 0.0001 as a fraction. Pool price P is quote units per base unit. Q is USD per quote unit, measured independently at open and close of each aligned candle. The initial mark P₀ is the **first open**. Each Pₜ is a completed close. A seven-day hourly replay requests up to 168 bars. A daily replay requests up to 90. The output includes actual sample count, first/last timestamps and terminal coverage.

- **Full-range CP.** With r = Pₜ/P₀, position value in initial quote units scales by √r. A matched 50/50 hold scales by (1+r)/2. Fee-free IL = 2√r/(1+r) − 1. USD NAV includes Qₜ/Q₀.
- **Concentrated liquidity.** Set a = P₀(1−w), b = P₀(1+w), where w is range_pct/100. Let s = √clamp(Pₜ,a,b). Per unit of liquidity, x = 1/s − 1/√b and y = s − √a. Position value is V(P) = xP + y. Below range the position consists of base, above range it consists of quote. At P=a=0 the engine uses the continuous limit V(0)=0. [Uniswap concentrated liquidity](https://developers.uniswap.org/docs/get-started/concepts/liquidity-providers/concentrated-liquidity)
- **Two benchmarks.** Concentrated IL = V(Pₜ)/(x₀Pₜ+y₀) − 1. This measures divergence against the exact assets deposited. Net strategy PnL versus 50/50 HODL separately subtracts capital × (1+r)/2 × Qₜ/Q₀ from final USD NAV. An arithmetic ±w price band can start with unequal asset weights.
- **Range activity.** For each candle with a nonzero high-low span, A = length([low,high] ∩ [a,b])/(high−low). A flat positive candle uses its range membership. Estimated time-in-range is the mean A over equal-duration bars. This assumes uniform price occupancy within each candle. OHLCV does not reveal tick-level dwell time or the distribution of trades.
- **Fees.** The marginal full-range APR scenario is 365 × daily USD volume / USD TVL × fee fraction. The concentration factor C = 2√P₀/V(P₀). For a deployable position of marked USD value M, model effective capital E = M × C against reference TVL T. Estimated CL fees per bar are USD volume × fee fraction × A × E/(T+E). The CP calculation uses C=1 and A=1. This bounds the modeled share by the available fee pot. Fees accumulate as USD cash. Fee APR = fees / invested entry capital × 365 / window days. It is an extrapolation of realized-window estimates. A scenario fee includes any protocol share unless the user enters an LP-net rate.
- **Costs and risk.** Entry invests capital × (1−s), with s = slippage_bps/10,000. The final withdrawal also incurs s on the gross exit value including fees. Intermediate curve marks incur no withdrawal. Maximum drawdown uses running USD NAV peaks starting with the original capital. Sharpe-like = mean close-to-close simple return / sample standard deviation × √(365 × 86400 / bar seconds), including entry and exit costs, zero risk-free rate. Zero-variance or insufficient samples return null.
- **Execution limits.** Single-pool replay uses today’s TVL as a declared scenario input because OHLCV supplies no historical tick liquidity. This introduces look-ahead into retrospective fee estimates. Cohort mode freezes TVL before the measurement window. Both modes omit dynamic tick liquidity, tick rounding, LP incentives, network rent/gas and rebalancing. SOL-quoted pools use historical quote/USD candles. LP fee cash stays in USD. Risk and annualization can be unstable for newly launched pools with short histories.

### Survivorship and dead pools

Current trending pools are a discovery convenience. A custom base58 pool address goes directly to historical OHLCV. Observed price collapses, terminal zeros and zero-volume intervals stay in the series. Zero entry prices, mismatched timestamps and missing intervals produce explicit unavailable responses. A missing TVL allows a price-only replay when the fee setting is zero. A withdrawn or untraded pool can have a last reported mark without executable exit liquidity.

Use a frozen cohort for a selection made **before** the outcome. From the project root run the following commands at their indicated times.

```sh
# Capture now. Reusing the same name resumes the existing immutable roster.
python -m scripts.cohort capture discovery-001

# After the first complete forward UTC hour has closed
python -m scripts.cohort replay discovery-001 --hours 1
```

The first entry is the UTC hour boundary at or after capture. For a longer forward window use 1–1000 hours after enough time has elapsed. Each original member receives $10,000 of modeled capital and its captured TVL/fee assumptions, a ±20% range and 10 bps slippage per side. No later popularity screen can remove a member. Successful per-member summaries checkpoint in SQLite. Missing data or an untraded terminal mark stays unresolved, and aggregate PnL stays null until every member has a usable outcome. A verified zero close can realize a modeled wipeout. The roster covers the discovery feed’s returned members at that instant. A broader claim about every historical Solana pool would require an independent historical universe. The LP tab lists saved cohorts and offers the one-hour forward replay after its exit time.

## Funding, basis and equity depth

**Perpetuals.** Divide CoinGecko funding percentage points by 100 to obtain the per-interval fraction f. Binance premiumIndex supplies lastFundingRate directly as a fraction, with fundingInfo overrides and the standard eight-hour default. CoinGecko-only rows explicitly assume eight hours. Annualized simple APR in percent = f × (24/hours) × 365 × 100. Positive rates pay a short position. Spot-index basis in bps = (mark/index − 1) × 10,000. Marks from CoinGecko use its ticker price. A last-trade timestamp or Binance observation older than one hour is excluded. [Binance funding interval adjustments](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-Info)

**Carry.** Spot-long/perp-short breakeven days = 4 × taker_bps / 10,000 / (f × 24/hours) for positive carry. The pair desk selects identifiable linear USDT contracts on distinct venues for the same asset. It buys the low-funding venue and shorts the high-funding venue. Daily carry is the difference of the two interval-normalized daily rates. The same four-fill fee budget applies. Binance direct observations replace matching aggregate tickers. Rate persistence, spot borrow, spread crossing, margin transfers, liquidation and collateral yield are outside this funding-only breakeven.

**Tokenized equities.** Scan the first 50 tokenized-stock markets by turnover for up to five xStocks. Resolve each coin’s Solana deployment, inspect its pools and select the highest indexed TVL. Use the matching side’s USD token price. Issuer basis uses xStocks’ indicative USD price per token. Market basis uses the CoinGecko aggregate price of the same token. Each benchmark has its own field. An absent issuer quote yields null, including during market closure. Source observations record fetch times; the issuer endpoint provides no exchange trade timestamp. [xStocks developer documentation](https://docs.xstocks.fi/developers)

**Impact.** For a fee-free, balanced CP pool with USD TVL T, the estimated fraction of ideal output lost on a quote-side buy of D dollars is D/(T/2+D). The monitor evaluates D = $1k, $10k and $50k. This is an AMM approximation for one pool. Concentrated tick depth, order books and routed execution require live quotes.

## How Solana is used

Pool IDs, mints, DEX venues and historical candles originate from the Solana network. The Blink exposes `GET /actions.json`, descriptor/transaction endpoints and OPTIONS preflight. Configure the external HTTPS origin in `PUBLIC_URL` before distributing an Action link.

A POST with a wallet public key requests an exact-input 0.01 SOL → USDC Raydium quote at 50 bps, builds a V0 transaction, checks the sole unsigned fee payer and allowed top-level programs, and uses the canonical USDC associated token account. Mainnet RPC reads wallet balances and simulates without signature verification, with a minimum context slot. The response must show at least the quoted minimum USDC increase and a bounded SOL debit inclusive of network fees and any newly created USDC ATA’s rent. Unsupported routes, unavailable signers, stale preparation and failed simulations return an explanatory error with Action CORS headers. The wallet owns review, signature and broadcast. TailQuant has no private-key, signing or broadcast endpoint. [Raydium Trade API](https://docs.raydium.io/sdk-api/trade-api) · [Solana Actions](https://solana.com/docs/advanced/actions)

## API and alerts

| Method | Route | Output |
| --- | --- | --- |
| GET | `/api/health` | Process health, version and provider mode |
| GET | `/api/pools/trending` | Current Solana pools, turnover, TVL and fee assumptions |
| POST | `/api/backtest/lp` | Both strategy curves, HODL baseline, IL, fee/cost/risk and coverage |
| GET | `/api/cohorts`, `/api/cohorts/{name}?hours=1` | Frozen rosters, eligibility and checkpointed forward replay |
| GET | `/api/pools/compare?token={mint}` | Up to six pools, prioritizing venue diversity |
| GET | `/api/funding/basis?taker_bps=5` | Matched spreads and contract observations |
| GET | `/api/rwa/liquidity` | Solana stock tokens, issuer/market basis and depth estimates |
| GET, POST | `/api/alerts` | Private rules, trigger history and rule creation |
| DELETE | `/api/alerts/{id}` | Remove an owned rule and its events |
| GET, OPTIONS | `/actions.json` | Action discovery |
| GET, POST, OPTIONS | `/api/actions/rebalance` | Blink descriptor, unsigned transaction or simulation status |

Backtest body fields are `pool_address`, `timeframe` (`hour` or `day`), `range_pct` (5–100), `capital_usd`, `fee_bps` and `slippage_bps`. Only the address is required. Source metadata includes exact endpoint and query parameters.

The browser generates a private random workspace bearer token and stores it locally. SQLite stores its hash. Each workspace supports 32 rules, with 512 rules per installation. A configured operator token of 32–256 characters unlocks the Pro webhook/Telegram channels. Delivery destinations and Telegram credentials are server-controlled. A different browser can use the same private token through the workspace selector.

Rules support `funding_basis_bps` (venue/symbol), `equity_basis_bps` (xStock symbol, issuer benchmark), and `clmm_il_pct` (pool address, rolling hourly ±20% scenario). Choose `gte` or `lte`, a numeric threshold, and `desk`, `webhook` or `telegram`. Unknown marks leave rule state intact.

```sh
# Evaluate private rules and record threshold crossings
python -m scripts.alerts

# Operator opt-in after configuring and authorizing real destinations
python -m scripts.alerts --deliver
```

Run one worker pass every five minutes with a timer or cron. Start each pass in the project directory using the venv interpreter. The API records rules independently of the worker. A crossing triggers once until the condition clears. Outbound claims are atomic. If a delivery outcome is ambiguous, the event remains in a review state (or `sending` after a crash). Reconcile the event ID at the destination before any manual retry. Back up SQLite using its online backup mechanism when WAL is active. Protect the state directory and server configuration with service-user permissions.

## VPS

Copy the source to an isolated service directory. Install requirements, build the frontend, configure `.env` locally on the VPS, and point `TAILQUANT_DB` to persistent writable storage. Use one Uvicorn worker behind an HTTPS reverse proxy so requests share the provider cache and pacing queue. Set the public origin to the HTTPS host. The following is an example service command, with the working directory set to the project root.

```sh
.venv/bin/uvicorn backend.app:app --host 127.0.0.1 --port 8002 --workers 1
```

The root serves `frontend/dist`. API routes and `/docs` take precedence. Configure process supervision, request limits at the proxy and a separate alert worker timer for a hosted installation. This delivery runs locally.

## Verification

```sh
source .venv/bin/activate
(cd frontend && npm run build)
pytest -q
python3 -m scripts.smoke
# Optional verification through an existing HTTP listener
python3 -m scripts.smoke --base-url http://127.0.0.1:8002
```

Pytest uses synthetic fixtures only inside the test suite. It checks fee/IL accounting, floating quote currencies, range extremes and wipeouts, coherent candles, basis units, rate-limit handling, frozen membership, private alert persistence/delivery and unsigned Blink validation. Smoke makes live provider calls through the actual FastAPI routes. It reports coverage per provider and exits nonzero on missing core data. It does not create rules or send transactions.

### Local acceptance record

CoinGecko Pro smoke observed the trending feed at **2026-12-06 18:39:31 UTC**. Build and tests ran on the local workstation.

| Check | Observed |
| --- | --- |
| Vite production bundle / Python suite | Built successfully; 69 passed, 0 failed |
| Discovery / replay | 20 pools. Blep / SOL, 26 completed hourly candles, 27 curve points |
| Simulated $10,000 concentrated position | $11,873.46 terminal NAV, $5,540.07 below the 50/50 hold, 1.27% estimated active time |
| Comparator | 6 pools; 3 with complete seven-day marks |
| Perpetuals | 96 contracts, 3 same-underlying cross-venue comparisons, 3 direct Binance marks |
| Equity monitor | 5 depth estimates and 5 market-basis observations. The issuer returned no quote for all 5 |
| Blink | HTTP 204 preflight. An unfunded public key returned HTTP 422 with a funding explanation. The positive transaction-return branch used mocked RPC in tests |
| Browser | All four desks loaded. The two-series IL chart rendered at 354 × 200 in a 390 px viewport with no document overflow. The test desk rule was saved and removed |
| Frozen cohort | 20 members captured at 18:28:43 UTC. The first complete forward hour ends at 20:00 UTC. Reported simulation PnL above belongs to the individual historical replay |

A candidate Yahoo Finance feed returned HTTP 429 during initial research. Access stopped there; the application uses the documented xStocks source for issuer quotes. The Ego Lite CLI reported an available optional update during local browser QA.

This was a local engineering delivery. Potential subscribers are Solana LP operators and carry desks. Pricing, purchase intent and settlement remain unverified. The verification run involved read-only market access, local rule storage and unsigned transaction preparation. Prize settlement, subscription revenue and paper PnL are separate.

## Project layout

```text
backend/     app.py, quant.py, markets.py, coingecko_client.py, config.py,
             actions.py, cohorts.py, store.py
frontend/    Vite configuration, package lock, public/icon.svg, src/
scripts/     smoke.py, cohort.py, alerts.py
tests/       test_quant.py, test_api.py
docs/        live desktop captures
.env.example, .gitignore, pytest.ini, requirements*.txt, README.md
```

