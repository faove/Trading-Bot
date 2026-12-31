import struct

from solders.pubkey import Pubkey

from pumpfun_bot.curve import (
    CREATE_EVENT_DISCRIMINATOR,
    bonding_curve_pda,
    decode_curve_account,
    parse_create_event,
    simulate_buy_tokens,
    simulate_sell_sol,
)


def _encode_str(text: str) -> bytes:
    raw = text.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def test_bonding_curve_pda_matches_known_launch():
    mint = "8JxoTQ4iEau8WJsSVgKN5U68L9bUZ5ooav4ZBdispump"
    assert bonding_curve_pda(mint) == "EqMn2y58jA2P1X32KipvnNtdpiZuzGV5TdEW6r9Tu3Dt"


def test_decode_curve_account_price():
    data = bytearray(49)
    virtual_token = 1_072_964_676_107_292
    virtual_sol = 30_000_987_653
    real_token = 793_064_676_107_292
    real_sol = 987_653
    supply = 1_000_000_000_000_000
    struct.pack_into("<QQQQQ", data, 8, virtual_token, virtual_sol, real_token, real_sol, supply)
    data[48] = 0
    quote = decode_curve_account(bytes(data), "mint")
    assert quote.complete is False
    assert abs(quote.market_cap_sol - 27.960834425456916) < 1e-9
    assert quote.price_sol > 0


def test_buy_then_sell_loses_fees_on_flat_curve():
    tokens, price = simulate_buy_tokens(30.0, 1_073_000_000.0, 0.01)
    assert tokens > 0
    assert price > 0
    # After our own buy the curve moves; selling immediately should return less than 0.01
    # because of the 1% fee on each side. Use post-buy reserves approximately by
    # selling back into the original curve is not exact, so just check a sell returns SOL.
    sold = simulate_sell_sol(30.01, 1_073_000_000.0 - tokens, tokens)
    assert sold > 0
    assert sold < 0.01


def test_parse_create_event_roundtrip():
    mint = Pubkey.from_string("8JxoTQ4iEau8WJsSVgKN5U68L9bUZ5ooav4ZBdispump")
    curve = Pubkey.from_string("EqMn2y58jA2P1X32KipvnNtdpiZuzGV5TdEW6r9Tu3Dt")
    user = Pubkey.from_string("4j6P8DEXZEQCf1c5DoLJbsEJLBSd5KZcyw5nmYN2VnUj")
    payload = b"".join(
        [
            CREATE_EVENT_DISCRIMINATOR,
            _encode_str("Skibidi Toilet"),
            _encode_str("SBID"),
            _encode_str("https://example.invalid/meta.json"),
            bytes(mint),
            bytes(curve),
            bytes(user),
            bytes(user),
            struct.pack("<q", 1798729000),
            struct.pack(
                "<QQQQ",
                1_073_000_000_000_000,
                30_000_000_000,
                793_100_000_000_000,
                1_000_000_000_000_000,
            ),
        ]
    )
    parsed = parse_create_event(payload)
    assert parsed is not None
    assert parsed["name"] == "Skibidi Toilet"
    assert parsed["symbol"] == "SBID"
    assert parsed["mint"] == str(mint)
    assert parsed["bonding_curve"] == str(curve)
    assert parsed["creator"] == str(user)
    assert parsed["market_cap_sol"] > 27


def test_parse_create_event_rejects_wrong_discriminator():
    assert parse_create_event(b"\x00" * 32) is None
