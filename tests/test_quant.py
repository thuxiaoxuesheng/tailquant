import pytest
from backend.quant import (
    backtest,
    candles,
    cp_il,
    funding,
    impact,
    inventory,
    unit_value,
)


def bars(prices, volume=1000):
    return [
        [i * 3600, a, max(a, b), min(a, b), b, volume]
        for i, (a, b) in enumerate(zip(prices, prices[1:]))
    ]


def sim(prices=(10, 10, 10), quotes=None, **kwargs):
    opts = dict(
        capital_usd=1000,
        range_pct=25,
        fee_bps=0,
        slippage_bps=0,
        tvl_usd=100000,
        step=3600,
    )
    return backtest(
        bars(prices), bars(quotes or [1] * len(prices)), **{**opts, **kwargs}
    )


@pytest.mark.parametrize("r", [0.00001, 0.25, 0.7, 1, 4, 10000])
def test_cp_symmetry(r):
    assert cp_il(r) == pytest.approx(cp_il(1 / r))
    assert -1 <= cp_il(r) <= 0


@pytest.mark.parametrize("price", [0, 0.05, 1, 4, 8, 12, 40, 1000])
def test_bounded_il_is_worse(price):
    r = sim([10, price])
    assert r["clmm_il_pct"] <= r["cp_il_pct"] + 1e-10
    assert r["il_drag_usd"] <= 1e-10


@pytest.mark.parametrize("prices", [[10, 30, 10], [10, 1, 10], [10, 10, 10]])
def test_round_trip(prices):
    r = sim(prices)
    assert r["clmm_il_pct"] == pytest.approx(0)
    assert r["cp_il_pct"] == pytest.approx(0)
    assert r["net_vs_hodl_usd"] == pytest.approx(0)


def test_monotone_tail():
    downside = [sim([10, p])["clmm_il_pct"] for p in (7, 4, 1, 0)]
    upside = [sim([10, p])["clmm_il_pct"] for p in (13, 20, 100)]
    assert upside == sorted(upside, reverse=True) and downside == sorted(
        downside, reverse=True
    )


def test_bounds_and_continuity():
    assert inventory(1, 4, 16) == (0.25, 0)
    assert inventory(90, 4, 16) == (0, 2)
    for p in (4, 16):
        assert unit_value(p - 1e-8, 4, 16) == pytest.approx(unit_value(p + 1e-8, 4, 16))


@pytest.mark.parametrize("band", [5, 100])
def test_wipeout(band):
    r = sim([10, 0, 0], range_pct=band)
    assert r["zero_price_observed"] and r["cp_il_pct"] == -100
    assert r["end_nav_usd"] == 0 and r["max_drawdown_pct"] == -100
    assert r["hodl_usd"] == 500


def test_fee_accounting():
    r = sim(fee_bps=30, slippage_bps=100)
    virtual = 990 * r["concentration_factor"]
    fees = 2 * 1000 * 0.003 * virtual / (100000 + virtual)
    assert r["fee_income_usd"] == pytest.approx(fees)
    assert r["entry_cost_usd"] == 10
    assert r["exit_cost_usd"] == pytest.approx((990 + fees) * 0.01)
    assert r["net_vs_hodl_usd"] == pytest.approx(fees - 10 - r["exit_cost_usd"])
    assert r["fee_apr_pct"] == pytest.approx(fees / 990 * 4380 * 100)
    assert r["pct_time_in_range"] == 100


def test_floating_quote_marked_in_dollars():
    r = sim([10, 10, 10], [50, 80, 100])
    assert r["end_nav_usd"] == r["hodl_usd"] == 2000
    assert r["clmm_il_pct"] == 0


def test_partial_range_and_volume_cap():
    r = sim([10, 20, 30], fee_bps=100, tvl_usd=1)
    assert r["pct_time_in_range"] == pytest.approx(12.5)
    assert 0 < r["fee_income_usd"] < 2.5


def test_zero_volume_not_dropped():
    r = backtest(
        bars([1, 1, 1]),
        bars([1, 1, 1], 0),
        capital_usd=100,
        range_pct=20,
        fee_bps=30,
        slippage_bps=0,
        tvl_usd=10,
        step=3600,
    )
    assert r["zero_volume_bars"] == 2 and r["fee_income_usd"] == 0


def test_missing_tvl():
    with pytest.raises(ValueError, match="TVL"):
        sim(fee_bps=30, tvl_usd=0)
    assert sim(fee_bps=0, tvl_usd=None)["fee_income_usd"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        [1, 1, 0, 1, 1, 1],
        [1, float("nan"), 1, 1, 1, 1],
        [1, 1, 1, 1, 1, -1],
        [0.5, 1, 1, 1, 1, 1],
    ],
)
def test_bad_candles(bad):
    with pytest.raises(ValueError):
        candles([bad])


def test_duplicate_conflict():
    bars0 = bars([1, 1])
    assert len(candles(bars0 * 2)) == 1
    with pytest.raises(ValueError):
        candles([bars0[0], [0, 1, 2, 1, 2, 0]])


def test_missing_interval():
    rows = bars([1, 1, 1, 1])[::2]
    with pytest.raises(ValueError, match="Missing intervals"):
        backtest(
            rows,
            rows,
            step=3600,
            range_pct=10,
            capital_usd=1,
            fee_bps=0,
            slippage_bps=0,
            tvl_usd=0,
        )


def test_risk_and_plot_reconcile():
    r = sim([10, 20, 5, 8], slippage_bps=35)
    assert r["max_drawdown_pct"] < 0 and r["sharpe_like"] is not None
    assert r["end_nav_usd"] == r["curve"][-1]["clmm_usd"]
    assert sim()["sharpe_like"] is None


@pytest.mark.parametrize("hours,apr", [(8, 10.95), (4, 21.9), (1, 87.6)])
def test_funding_units(hours, apr):
    r = funding(101, 100, 0.0001, hours, 5)
    assert r["funding_apr_pct"] == pytest.approx(apr)
    assert r["basis_bps"] == pytest.approx(100)
    assert r["breakeven_days"] == pytest.approx(0.002 / (0.0001 * 24 / hours))


@pytest.mark.parametrize("rate", [0, -0.0001])
def test_no_positive_short_carry(rate):
    assert funding(1, 1, rate)["breakeven_days"] is None


def test_depth():
    assert impact(1000, 20000) == pytest.approx(100 / 11)
    assert impact(50000, 20000) > impact(10000, 20000) > impact(1000, 20000)
    assert impact(1000, 0) is None
