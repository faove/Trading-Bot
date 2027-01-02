from __future__ import annotations

from datetime import datetime, timedelta, timezone

from pumpfun_bot.screening.exits import evaluate_paper_exit
from pumpfun_bot.screening.fees import simulate_paper_buy, simulate_paper_sell
from pumpfun_bot.screening.filters import evaluate_screening_filters
from pumpfun_bot.screening.models import CandidateToken, PaperPosition
from pumpfun_bot.screening.scoring import score_candidate
from pumpfun_bot.screening.settings import (
    PaperExitConfig,
    ScoringConfig,
    ScreeningFeeConfig,
    ScreeningFilterConfig,
)


def make_candidate(**overrides) -> CandidateToken:
    data = dict(
        mint="MintPump11111111111111111111111111111111111",
        name="Happy Cat Coin",
        symbol="HCAT",
        launchpad="pump.fun",
        price_native_sol=0.00001,
        liquidity_usd=150_000.0,
        market_cap_usd=400_000.0,
        volume_1h_usd=40_000.0,
        volume_24h_usd=120_000.0,
        buy_volume_1h_usd=22_000.0,
        organic_buy_volume_1h_usd=8_000.0,
        num_organic_buyers_1h=12,
        price_change_1h_pct=18.0,
        price_change_24h_pct=40.0,
        top_holders_pct=18.0,
        holder_count=500,
        dev_mints=2,
        organic_score=70.0,
        boosts_active=0,
        pair_age_minutes=120.0,
    )
    data.update(overrides)
    return CandidateToken(**data)


def test_screening_filters_pass_healthy_token():
    assert evaluate_screening_filters(make_candidate(), ScreeningFilterConfig()) is None


def test_reject_low_liquidity():
    reason = evaluate_screening_filters(
        make_candidate(liquidity_usd=10_000.0), ScreeningFilterConfig()
    )
    assert reason is not None
    assert "liquidez" in reason


def test_reject_liquidity_mcap_ratio():
    reason = evaluate_screening_filters(
        make_candidate(liquidity_usd=10_000.0, market_cap_usd=1_000_000.0),
        ScreeningFilterConfig(min_liquidity_usd=5_000.0),
    )
    assert reason is not None
    assert "market cap" in reason


def test_reject_volume_spike_vs_liquidity():
    reason = evaluate_screening_filters(
        make_candidate(volume_24h_usd=5_000_000.0, liquidity_usd=50_000.0),
        ScreeningFilterConfig(min_liquidity_usd=40_000.0),
    )
    assert reason is not None
    assert "volumen 24h" in reason


def test_reject_volume_too_low_vs_liquidity():
    reason = evaluate_screening_filters(
        make_candidate(volume_24h_usd=10_000.0, liquidity_usd=150_000.0),
        ScreeningFilterConfig(min_volume_24h_usd=5_000.0),
    )
    assert reason is not None
    assert "volumen 24h" in reason


def test_reject_holder_concentration_and_dev_launches():
    cfg = ScreeningFilterConfig()
    reason = evaluate_screening_filters(make_candidate(top_holders_pct=55.0), cfg)
    assert reason is not None
    assert "top holders" in reason

    reason = evaluate_screening_filters(make_candidate(dev_mints=25), cfg)
    assert reason is not None
    assert "lanzamientos previos" in reason


def test_reject_boosts_organic_holders_mcap_and_parabolic():
    cfg = ScreeningFilterConfig()
    assert "boosts" in (evaluate_screening_filters(make_candidate(boosts_active=2), cfg) or "")
    assert "organic score" in (
        evaluate_screening_filters(make_candidate(organic_score=10.0), cfg) or ""
    )
    assert "holders" in (
        evaluate_screening_filters(make_candidate(holder_count=50), cfg) or ""
    )
    assert "mcap" in (
        evaluate_screening_filters(make_candidate(market_cap_usd=50_000.0), cfg) or ""
    )
    assert "parabólico" in (
        evaluate_screening_filters(make_candidate(price_change_1h_pct=120.0), cfg) or ""
    )


def test_reject_young_pair_and_imitation():
    cfg = ScreeningFilterConfig()
    reason = evaluate_screening_filters(make_candidate(pair_age_minutes=5.0), cfg)
    assert reason is not None
    assert "edad del par" in reason

    reason = evaluate_screening_filters(make_candidate(symbol="BTC"), cfg)
    assert reason is not None
    assert "ticker imita" in reason

    reason = evaluate_screening_filters(
        make_candidate(name="Official Solana Reserve", symbol="OSR"), cfg
    )
    assert reason is not None
    assert "nombre imita" in reason


def test_scoring_rewards_organic_activity_and_penalizes_boosts():
    healthy = make_candidate()
    boosted = make_candidate(
        boosts_active=5, organic_buy_volume_1h_usd=100.0, num_organic_buyers_1h=0
    )
    cfg = ScoringConfig()
    score_healthy = score_candidate(healthy, cfg)
    score_boosted = score_candidate(boosted, cfg)
    assert score_healthy > score_boosted
    assert healthy.score_breakdown["boost_penalty"] == 0
    assert boosted.score_breakdown["boost_penalty"] < 0


def test_paper_exit_partial_tp_then_breakeven_and_trail():
    opened = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    position = PaperPosition(
        position_id="paper-1",
        mint="MintPump11111111111111111111111111111111111",
        name="Happy Cat Coin",
        symbol="HCAT",
        entry_sol=0.05,
        remaining_sol_basis=0.05,
        token_amount=5000.0,
        remaining_token_amount=5000.0,
        entry_price_sol=0.00001,
        high_water_price_sol=0.00001,
        opened_at=opened.isoformat(),
        score=60.0,
    )
    cfg = PaperExitConfig(
        take_profit_pct=25.0,
        take_profit_sell_fraction=0.5,
        stop_loss_pct=12.0,
        trailing_stop_pct=22.0,
        min_hold_seconds=10.0,
        max_hold_hours=24.0,
    )
    now = opened + timedelta(seconds=60)

    tp = evaluate_paper_exit(position, 0.000013, now, cfg)
    assert tp.should_exit
    assert tp.reason == "take_profit_partial"
    assert tp.sell_fraction == 0.5
    assert tp.close_position is False

    sl = evaluate_paper_exit(position, 0.000008, now, cfg)
    assert sl.should_exit
    assert sl.reason == "stop_loss"

    # Trail only after partial TP.
    position.take_profit_taken = True
    position.stop_price_sol = position.entry_price_sol
    position.high_water_price_sol = 0.00002
    trail = evaluate_paper_exit(position, 0.000015, now, cfg)
    assert trail.should_exit
    assert trail.reason == "trailing_stop"

    be = evaluate_paper_exit(position, 0.0000095, now, cfg)
    assert be.should_exit
    assert be.reason == "breakeven_stop"


def test_paper_fees_reduce_tokens_and_exit_proceeds():
    fees = ScreeningFeeConfig(
        amm_fee_bps=25,
        platform_fee_bps=50,
        priority_fee_sol=0.00005,
        network_fee_sol=0.000005,
        extra_slippage_pct=1.0,
    )
    tokens, exec_price, buy_fees, spent = simulate_paper_buy(
        size_sol=0.05,
        mid_price_sol=0.00001,
        liquidity_sol=500.0,
        fees=fees,
    )
    ideal = 0.05 / 0.00001
    assert tokens < ideal
    assert buy_fees.total_sol > 0
    assert spent > 0.05
    assert exec_price > 0.00001

    net, sell_fees = simulate_paper_sell(
        token_amount=tokens,
        mid_price_sol=0.00001,
        liquidity_sol=500.0,
        fees=fees,
    )
    assert net < tokens * 0.00001
    assert sell_fees.total_sol > 0
