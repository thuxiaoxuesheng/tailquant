"""Deterministic valuation; all public *_pct fields are percentage points."""

from math import isfinite, sqrt
from statistics import mean, stdev


def number(value):
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return value if isfinite(value) else None


def cp_il(r):
    if number(r) is None or r < 0:
        raise ValueError("Price ratio must be finite and nonnegative")
    return 2 * sqrt(r) / (1 + r) - 1


def inventory(price, lower, upper):
    """Amounts per unit of L; bounds in quote per base."""
    if not 0 <= lower < upper or price < 0:
        raise ValueError("Invalid price or bounds")
    p = sqrt(max(lower, min(price, upper)))
    if p == 0:
        raise ValueError("Zero-price, zero-lower-bound inventory is singular")
    return 1 / p - 1 / sqrt(upper), p - sqrt(lower)


def unit_value(price, lower, upper):
    if price == lower == 0:
        return 0.0  # limit of x*P + y
    x, y = inventory(price, lower, upper)
    return x * price + y


def basis_bps(price, reference):
    if reference <= 0 or price < 0:
        raise ValueError("Invalid reference or market price")
    return (price / reference - 1) * 10000


def funding(mark, index, fraction, interval_hours=8, taker_bps=5):
    if min(mark, index, interval_hours) <= 0 or taker_bps < 0:
        raise ValueError("Invalid price, interval, or fee")
    daily = fraction * 24 / interval_hours
    return {
        "basis_bps": basis_bps(mark, index),
        "funding_apr_pct": daily * 365 * 100,
        "funding_rate_pct": fraction * 100,
        "breakeven_days": 4 * taker_bps / 10000 / daily if daily > 0 else None,
    }


def impact(order_usd, tvl):
    """Fraction of ideal output lost on fee-free, balanced CP pool."""
    if order_usd <= 0:
        raise ValueError("Order must be positive")
    return 100 * order_usd / (tvl / 2 + order_usd) if tvl and tvl > 0 else None


def candles(rows):
    result = {}
    for row in rows:
        if len(row) != 6 or any(number(v) is None for v in row):
            raise ValueError("Malformed OHLCV bar")
        ts, o, h, low, c, vol = map(float, row)
        if (
            ts != int(ts)
            or ts < 0
            or min(low, vol) < 0
            or not low <= min(o, c) <= max(o, c) <= h
        ):
            raise ValueError("Inconsistent OHLCV bar")
        bar = [int(ts), o, h, low, c, vol]
        if ts in result and result[ts] != bar:
            raise ValueError("Conflicting duplicate timestamp")
        result[int(ts)] = bar
    return result


def backtest(
    pair_rows,
    usd_quote_rows,
    *,
    capital_usd,
    range_pct,
    fee_bps,
    slippage_bps,
    tvl_usd,
    step,
):
    pair, dollars = candles(pair_rows), candles(usd_quote_rows)
    if pair.keys() != dollars.keys() or not pair:
        raise ValueError("Aligned pair-price and quote-USD candles required")
    stamps = sorted(pair)
    if any(b - a != step for a, b in zip(stamps, stamps[1:])):
        raise ValueError("Missing intervals; valuation coverage is incomplete")
    p0, q0 = pair[stamps[0]][1], dollars[stamps[0]][1]
    if min(p0, q0, capital_usd, step) <= 0 or not 0 < range_pct <= 100:
        raise ValueError(
            "Positive entry marks, capital, interval and valid range required"
        )
    if not (0 <= slippage_bps < 10000 and 0 <= fee_bps <= 10000):
        raise ValueError("Invalid costs")
    if tvl_usd is None or tvl_usd <= 0:
        if fee_bps:
            raise ValueError(
                "Positive TVL required for fee estimation; use zero fees for price-only replay"
            )
    band = range_pct / 100
    lower, upper = p0 * (1 - band), p0 * (1 + band)
    x0, y0 = inventory(p0, lower, upper)
    unit0 = x0 * p0 + y0
    factor = 2 * sqrt(p0) / unit0
    slip = slippage_bps / 10000
    invested = capital_usd * (1 - slip)
    fees = cp_fees = active_sum = 0.0
    curve = [
        dict(
            ts=stamps[0],
            clmm_usd=invested,
            cp_usd=invested,
            hodl_usd=capital_usd,
            clmm_il_pct=0,
            cp_il_pct=0,
        )
    ]
    for ts in stamps:
        _, _, high, low, pt, _ = pair[ts]
        _, _, _, _, qt, volume_usd = dollars[ts]
        # Uniform occupancy across the observed high-low span is a candle proxy.
        active = (
            max(0, min(upper, high) - max(lower, low)) / (high - low)
            if high > low
            else float(lower <= pt < upper and pt > 0)
        )
        active_sum += active
        ratio = pt / p0
        fx = qt / q0
        matched = (x0 * pt + y0) / unit0
        value = unit_value(pt, lower, upper) / unit0
        hodl_ratio = (1 + ratio) / 2
        clmm = invested * value * fx
        cp = invested * sqrt(ratio) * fx
        pool_fees = volume_usd * fee_bps / 10000
        # Model adding the position to a pool with known/reference TVL.
        if tvl_usd and tvl_usd > 0:
            virtual_cap = clmm * factor
            fees += pool_fees * active * virtual_cap / (tvl_usd + virtual_cap)
            cp_fees += pool_fees * cp / (tvl_usd + cp)
        curve.append(
            dict(
                ts=ts + step,
                clmm_usd=clmm + fees,
                cp_usd=cp + cp_fees,
                hodl_usd=capital_usd * hodl_ratio * fx,
                clmm_il_pct=100 * (value / matched - 1) if matched else 0,
                cp_il_pct=100 * cp_il(ratio),
            )
        )
    end = curve[-1]
    exit_cost = end["clmm_usd"] * slip
    end["clmm_usd"] -= exit_cost
    end["cp_usd"] *= 1 - slip
    peak, drawdown = capital_usd, 0.0
    navs = [capital_usd] + [v["clmm_usd"] for v in curve[1:]]
    for nav in [invested] + navs[1:]:
        peak = max(peak, nav)
        drawdown = min(drawdown, nav / peak - 1)
    returns = [b / a - 1 for a, b in zip(navs, navs[1:]) if a > 0]
    sd = stdev(returns) if len(returns) > 1 else 0
    return dict(
        p0=p0,
        pt=pt,
        price_ratio=ratio,
        lower=lower,
        upper=upper,
        candles=len(stamps),
        curve=curve,
        concentration_factor=factor,
        pct_time_in_range=100 * active_sum / len(stamps),
        fee_income_usd=fees,
        cp_fee_income_usd=cp_fees,
        fee_apr_pct=100 * fees / invested * 365 * 86400 / (step * len(stamps)),
        clmm_il_pct=end["clmm_il_pct"],
        cp_il_pct=end["cp_il_pct"],
        il_drag_usd=invested * (value - matched) * fx,
        entry_cost_usd=capital_usd - invested,
        exit_cost_usd=exit_cost,
        end_nav_usd=end["clmm_usd"],
        hodl_usd=end["hodl_usd"],
        cp_nav_usd=end["cp_usd"],
        net_pnl_usd=end["clmm_usd"] - capital_usd,
        net_vs_hodl_usd=end["clmm_usd"] - end["hodl_usd"],
        max_drawdown_pct=100 * drawdown,
        sharpe_like=mean(returns) / sd * sqrt(365 * 86400 / step)
        if sd > 1e-15
        else None,
        terminal_volume_usd=dollars[stamps[-1]][5],
        zero_price_observed=any(pair[t][4] == 0 for t in stamps),
        zero_volume_bars=sum(dollars[t][5] == 0 for t in stamps),
    )
