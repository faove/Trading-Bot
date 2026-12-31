from pumpfun_bot.charts import (
    append_price_sample,
    build_candles,
    cumulative_pnl_points,
    price_levels,
    unix_seconds,
)


def test_cumulative_pnl_points_from_closed_trades():
    trades = [
        {"closed_at": "2026-12-31T12:00:10+00:00", "pnl_sol": 0.002},
        {"closed_at": "2026-12-31T12:00:20+00:00", "pnl_sol": -0.001},
    ]
    points = cumulative_pnl_points(
        trades,
        started_at="2026-12-31T12:00:00+00:00",
        unrealized_pnl_sol=0.0005,
        now_ts="2026-12-31T12:00:30+00:00",
    )
    assert points[0]["value"] == 0.0
    assert points[1]["value"] == 0.002
    assert points[2]["value"] == 0.001
    assert points[-1]["value"] == 0.0015
    assert points[-1]["unrealized_pnl_sol"] == 0.0005
    times = [point["time"] for point in points]
    assert times == sorted(times)
    assert len(times) == len(set(times))


def test_price_levels_from_entry_value():
    levels = price_levels(
        entry_sol=0.01,
        token_amount=1000.0,
        entry_price_sol=0.00001,
        take_profit_pct=25.0,
        stop_loss_pct=15.0,
    )
    assert levels["entry_price_sol"] == 0.00001
    assert abs(levels["take_profit_price_sol"] - 0.0000125) < 1e-12
    assert abs(levels["stop_loss_price_sol"] - 0.0000085) < 1e-12


def test_build_candles_and_append_sample():
    series: list[dict] = []
    append_price_sample(series, time=100, price_sol=1.0)
    append_price_sample(series, time=101, price_sol=1.2)
    append_price_sample(series, time=102, price_sol=1.1)
    append_price_sample(series, time=102, price_sol=1.05)
    append_price_sample(series, time=107, price_sol=0.9)
    candles = build_candles(series, bucket_seconds=5)
    assert len(candles) == 2
    assert candles[0]["open"] == 1.0
    assert candles[0]["high"] == 1.2
    assert candles[0]["low"] == 1.0
    assert candles[0]["close"] == 1.05
    assert candles[1]["close"] == 0.9
    assert unix_seconds("2026-12-31T12:00:00+00:00") > 0
