import os
from pathlib import Path

from pumpfun_bot.config import load_config
from pumpfun_bot.secrets import load_private_key_material, redact_secrets


def test_dry_run_defaults_on_when_config_missing(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.delenv("SOLANA_PRIVATE_KEY", raising=False)
    cfg = load_config(tmp_path / "missing.yaml", env_file=None)
    assert cfg.dry_run is True
    assert cfg.dashboard.host == "127.0.0.1"


def test_dry_run_stays_on_unless_explicitly_disabled(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    path = tmp_path / "config.yaml"
    path.write_text("dry_run: true\n", encoding="utf-8")
    assert load_config(path, env_file=None).dry_run is True

    path.write_text("dry_run: false\n", encoding="utf-8")
    assert load_config(path, env_file=None).dry_run is False


def test_public_config_never_includes_private_key(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SOLANA_PRIVATE_KEY", "super-secret-key-value")
    cfg = load_config(tmp_path / "missing.yaml", env_file=None)
    dumped = str(cfg.public_dict())
    assert "super-secret-key-value" not in dumped
    assert "SOLANA_PRIVATE_KEY" not in dumped


def test_redact_secrets_hides_env_key(monkeypatch):
    monkeypatch.setenv("SOLANA_PRIVATE_KEY", "abc123secret")
    assert load_private_key_material() == "abc123secret"
    assert "abc123secret" not in redact_secrets("leaked abc123secret here")
    assert "[CLAVE_OCULTA]" in redact_secrets("leaked abc123secret here")


def test_repo_config_keeps_dry_run_on():
    cfg = load_config(Path("config.yaml"), env_file=None)
    assert cfg.dry_run is True
    assert cfg.dashboard.host == "127.0.0.1"
    assert cfg.trading.skip_preflight is False
    assert cfg.trading.confirm_commitment == "confirmed"
    assert cfg.trading.reconcile_wallet_on_start is True
