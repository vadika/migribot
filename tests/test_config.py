from pathlib import Path
from migri_watcher.config import Config, load_config


def test_load_config_reads_keyvalue_file(tmp_path):
    cfg_file = tmp_path / "config.local"
    cfg_file.write_text(
        "TELEGRAM_BOT_TOKEN=abc123\n"
        "TELEGRAM_CHAT_ID=42\n"
        "# a comment\n"
        "POLL_INTERVAL_SECONDS=120\n"
    )
    cfg = load_config(path=cfg_file, env={})
    assert cfg.telegram_bot_token == "abc123"
    assert cfg.telegram_chat_id == "42"
    assert cfg.poll_interval_seconds == 120
    assert cfg.office_id == "08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
    assert cfg.window_days == 30


def test_env_overrides_file(tmp_path):
    cfg_file = tmp_path / "config.local"
    cfg_file.write_text("TELEGRAM_BOT_TOKEN=fromfile\nTELEGRAM_CHAT_ID=1\n")
    cfg = load_config(path=cfg_file, env={"TELEGRAM_BOT_TOKEN": "fromenv"})
    assert cfg.telegram_bot_token == "fromenv"


def test_missing_secret_raises(tmp_path):
    cfg_file = tmp_path / "config.local"
    cfg_file.write_text("TELEGRAM_CHAT_ID=1\n")
    try:
        load_config(path=cfg_file, env={})
        assert False, "expected ValueError"
    except ValueError as e:
        assert "TELEGRAM_BOT_TOKEN" in str(e)
