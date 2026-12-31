"""Flag impossible / inconsistent historic closed trades without deleting them."""

from __future__ import annotations

import argparse
from pathlib import Path

from pumpfun_bot.config import load_config
from pumpfun_bot.history import TradeHistory, resolve_sqlite_path

# Known mints from the user's report: non-SOL quote curves misread as SOL.
KNOWN_BAD_MINTS = {
    "BybkvksFHXb5C3NFeRNMkgoBvUyCwx27UmRzBmpdbwXE",  # VOID
    "9w4PBnSfND5iyfusiFJ8BTb9L2wPVows6xJcvaZ2wiMt",  # FUNNY
    "5wTym5WNEeLFZrwdG2MqrWLF9p1jHWP1Gps1svCGdzq6",  # REALJOB
    "GQAgjVVs17x3mtauMioWEiSTLh3aa7V92ua5fNVfLBrK",  # desk
    "2p8ot51rvcXSozqT4r6ptijYDPVJY354vmPSYkLBqpju",  # 9figs
}


def classify_outlier(row: dict) -> str | None:
    """Return an invalid_reason when the closed trade looks impossible."""
    mint = str(row.get("mint") or "")
    entry = float(row.get("entry_sol") or 0.0)
    exit_sol = float(row.get("exit_sol") or 0.0)
    pnl_pct = float(row.get("pnl_pct") or 0.0)
    if mint in KNOWN_BAD_MINTS:
        return "outlier conocido: curva con quote_mint no-SOL cotizada como SOL"
    if entry > 0 and exit_sol / entry >= 10.0 and pnl_pct >= 900.0:
        return (
            f"outlier: salida {exit_sol:.6f} SOL desde entrada {entry:.6f} SOL "
            f"({pnl_pct:.1f}%) — patrón de reservas quote mal leídas"
        )
    if abs(exit_sol - 0.30194188) < 1e-6 and abs(entry - 0.01) < 1e-9:
        return "outlier: patrón exacto 0.01→0.30194188 (quote_mint no-SOL)"
    if abs(exit_sol - 2.7049) < 1e-3 and entry > 0 and exit_sol / entry > 100:
        return "outlier: patrón VOID-like 0.01→~2.70 SOL"
    return None


def recompute_history(
    db_path: str | Path,
    *,
    dry_run: bool | None = True,
    apply: bool = True,
) -> dict:
    history = TradeHistory(str(db_path))
    rows = history.iter_closed_trades(dry_run=dry_run, include_invalid=True)
    flagged = []
    already = 0
    for row in rows:
        if int(row.get("invalid") or 0):
            already += 1
            continue
        reason = classify_outlier(row)
        if not reason:
            continue
        flagged.append({"position_id": row["position_id"], "mint": row["mint"], "reason": reason})
        if apply:
            history.flag_trade_invalid(row["position_id"], reason=reason, invalid=True)
    before = history.realized_pnl_sol(dry_run=True if dry_run is None else dry_run, include_invalid=True)
    after = history.realized_pnl_sol(dry_run=True if dry_run is None else dry_run, include_invalid=False)
    # When dry_run filter is None, sum both modes separately for reporting.
    if dry_run is None:
        before = history.realized_pnl_sol(dry_run=True, include_invalid=True) + history.realized_pnl_sol(
            dry_run=False, include_invalid=True
        )
        after = history.realized_pnl_sol(dry_run=True, include_invalid=False) + history.realized_pnl_sol(
            dry_run=False, include_invalid=False
        )
    history.close()
    return {
        "db_path": str(db_path),
        "scanned": len(rows),
        "newly_flagged": len(flagged),
        "already_invalid": already,
        "flagged": flagged,
        "realized_pnl_including_invalid": before,
        "realized_pnl_excluding_invalid": after,
        "applied": apply,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Marca operaciones históricas imposibles como inválidas "
            "(no borra filas). Los totales del bot ignoran invalid=1."
        )
    )
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument(
        "--db",
        help="Ruta SQLite concreta (por defecto resuelve history.sqlite_path + dry_run)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Usar el archivo/modo live en lugar de dry_run",
    )
    parser.add_argument(
        "--dry-run-scan",
        action="store_true",
        help="Solo informar qué se marcaría; no escribe invalid=1",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)
    mode_dry = not args.live
    db_path = args.db or str(resolve_sqlite_path(cfg.history.sqlite_path, mode_dry))
    result = recompute_history(db_path, dry_run=mode_dry, apply=not args.dry_run_scan)
    print(f"DB: {result['db_path']}")
    print(f"Escaneadas: {result['scanned']}")
    print(f"Nuevas marcadas: {result['newly_flagged']} (apply={result['applied']})")
    print(f"Ya inválidas: {result['already_invalid']}")
    print(
        f"P&L realizado con inválidas: {result['realized_pnl_including_invalid']:.6f} SOL"
    )
    print(
        f"P&L realizado sin inválidas: {result['realized_pnl_excluding_invalid']:.6f} SOL"
    )
    for item in result["flagged"][:20]:
        print(f" - {item['position_id'][:12]}… mint={item['mint']}: {item['reason']}")
    if result["newly_flagged"] > 20:
        print(f" … y {result['newly_flagged'] - 20} más")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
