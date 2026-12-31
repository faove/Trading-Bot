from pumpfun_bot.execution.tx_amounts import parse_confirmed_trade


WALLET = "Wallet1111111111111111111111111111111111111"
MINT = "Mint111111111111111111111111111111111111111"


def _tx(*, sol_pre: int, sol_post: int, token_pre: float, token_post: float, fee: int = 5000):
    return {
        "transaction": {
            "message": {
                "accountKeys": [
                    {"pubkey": WALLET, "signer": True, "writable": True},
                    {"pubkey": "Other2222222222222222222222222222222222222"},
                ]
            }
        },
        "meta": {
            "err": None,
            "fee": fee,
            "preBalances": [sol_pre, 1_000_000],
            "postBalances": [sol_post, 1_000_000],
            "preTokenBalances": [
                {
                    "accountIndex": 1,
                    "mint": MINT,
                    "owner": WALLET,
                    "uiTokenAmount": {"uiAmount": token_pre, "uiAmountString": str(token_pre)},
                }
            ]
            if token_pre
            else [],
            "postTokenBalances": [
                {
                    "accountIndex": 1,
                    "mint": MINT,
                    "owner": WALLET,
                    "uiTokenAmount": {"uiAmount": token_post, "uiAmountString": str(token_post)},
                }
            ]
            if token_post
            else [],
        },
    }


def test_parse_buy_uses_wallet_and_token_deltas():
    # Spend 0.01005 SOL (includes fees); receive 1000 tokens.
    tx = _tx(
        sol_pre=2_000_000_000,
        sol_post=1_989_950_000,
        token_pre=0.0,
        token_post=1000.0,
        fee=5000,
    )
    # Clear pre token rows for a fresh buy.
    tx["meta"]["preTokenBalances"] = []
    parsed = parse_confirmed_trade(
        tx,
        wallet=WALLET,
        mint=MINT,
        side="buy",
        fallback_sol=0.01,
        fallback_tokens=900.0,
    )
    assert parsed.estimated is False
    assert abs(parsed.amount_sol - 0.01005) < 1e-12
    assert parsed.token_amount == 1000.0
    assert abs(parsed.fee_sol - 0.000005) < 1e-12
    assert parsed.platform_fee_sol > 0


def test_parse_sell_uses_positive_sol_delta():
    tx = _tx(
        sol_pre=1_000_000_000,
        sol_post=1_012_000_000,
        token_pre=1000.0,
        token_post=0.0,
        fee=5000,
    )
    parsed = parse_confirmed_trade(
        tx,
        wallet=WALLET,
        mint=MINT,
        side="sell",
        fallback_sol=0.009,
        fallback_tokens=1000.0,
    )
    assert parsed.estimated is False
    assert abs(parsed.amount_sol - 0.012) < 1e-12
    assert parsed.token_amount == 1000.0


def test_parse_falls_back_and_marks_estimated_when_meta_missing():
    parsed = parse_confirmed_trade(
        None,
        wallet=WALLET,
        mint=MINT,
        side="buy",
        fallback_sol=0.01,
        fallback_tokens=123.0,
    )
    assert parsed.estimated is True
    assert parsed.amount_sol == 0.01
    assert parsed.token_amount == 123.0
