from pumpfun_bot.filters import evaluate_filters
from tests.conftest import make_config, make_token


def test_token_passes_default_filters():
    cfg = make_config()
    assert evaluate_filters(make_token(), cfg.filters) is None


def test_rejects_low_market_cap():
    cfg = make_config()
    reason = evaluate_filters(make_token(market_cap_sol=10.0), cfg.filters)
    assert reason is not None
    assert "market cap" in reason


def test_rejects_blocklisted_creator():
    cfg = make_config()
    cfg.filters.creator_blocklist = ["Creator11111111111111111111111111111111111"]
    reason = evaluate_filters(make_token(), cfg.filters)
    assert reason == "creador en la lista de bloqueo"


def test_name_keyword_include_and_exclude():
    cfg = make_config()
    cfg.filters.name_keywords_include = ["cat"]
    assert evaluate_filters(make_token(name="Happy Cat"), cfg.filters) is None
    reason = evaluate_filters(make_token(name="Happy Dog"), cfg.filters)
    assert reason is not None

    cfg.filters.name_keywords_include = []
    cfg.filters.name_keywords_exclude = ["rug"]
    reason = evaluate_filters(make_token(name="Super Rug"), cfg.filters)
    assert reason == "el nombre contiene una palabra clave excluida"


def test_symbol_keyword_filter():
    cfg = make_config()
    cfg.filters.symbol_keywords_exclude = ["scam"]
    reason = evaluate_filters(make_token(symbol="SCAMMY"), cfg.filters)
    assert reason == "el símbolo contiene una palabra clave excluida"


def test_skip_mayhem_mode():
    cfg = make_config()
    cfg.filters.skip_mayhem_mode = True
    reason = evaluate_filters(make_token(is_mayhem_mode=True), cfg.filters)
    assert reason == "token en modo mayhem"


def test_rejects_low_virtual_liquidity():
    cfg = make_config()
    reason = evaluate_filters(make_token(virtual_sol_reserves=12.0), cfg.filters)
    assert reason is not None
    assert "liquidez" in reason
