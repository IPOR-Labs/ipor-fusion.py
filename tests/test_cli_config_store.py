import errno
import json
import os
import stat
from pathlib import Path

import click
import pytest

from ipor_fusion.cli import config_store
from ipor_fusion.cli.config_store import (
    FusionConfig,
    VaultEntry,
    load_config,
    save_config,
)
from ipor_fusion.redaction import mask_provider_url


@pytest.fixture(autouse=True)
def _patch_paths(tmp_path, monkeypatch):
    config_dir = tmp_path / ".fusion"
    monkeypatch.setattr(config_store, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(config_store, "CONFIG_FILE", config_dir / "config.json")


def _write_config(path: Path, mode: int) -> None:
    path.parent.mkdir()
    path.write_text("{}", encoding="utf-8")
    path.chmod(mode)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class TestDataclassDefaults:
    def test_vault_entry_stores_fields(self):
        entry = VaultEntry(address="0xABC", label="main", chain_id=1)
        assert entry.address == "0xABC"
        assert entry.label == "main"
        assert entry.chain_id == 1

    def test_fusion_config_defaults(self):
        cfg = FusionConfig()
        assert not cfg.providers
        assert cfg.etherscan_api_key is None
        assert cfg.vaults == []


class TestLoadConfig:
    def test_returns_empty_when_no_file(self):
        cfg = load_config()
        assert cfg == FusionConfig()

    def test_loads_full_data(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        data = {
            "providers": {"1": "https://rpc.example.com"},
            "etherscan_api_key": "abc123",
            "vaults": [{"address": "0xVAULT", "label": "test", "chain_id": 42161}],
        }
        (config_dir / "config.json").write_text(json.dumps(data), encoding="utf-8")

        cfg = load_config()

        assert cfg.providers == {"1": "https://rpc.example.com"}
        assert cfg.etherscan_api_key == "abc123"
        assert len(cfg.vaults) == 1
        assert cfg.vaults[0] == VaultEntry(
            address="0xVAULT", label="test", chain_id=42161
        )

    def test_loads_partial_data(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(
            json.dumps({"providers": {"1": "http://localhost:8545"}}),
            encoding="utf-8",
        )

        cfg = load_config()

        assert cfg.providers == {"1": "http://localhost:8545"}
        assert cfg.etherscan_api_key is None
        assert cfg.vaults == []


class TestSaveConfig:
    def test_creates_directory_and_writes_json(self, tmp_path):
        cfg = FusionConfig(
            providers={"1": "https://rpc.example.com"},
            etherscan_api_key="key",
            vaults=[VaultEntry(address="0xABC", label="v1", chain_id=1)],
        )
        save_config(cfg)

        config_file = tmp_path / ".fusion" / "config.json"
        assert config_file.exists()
        raw = json.loads(config_file.read_text(encoding="utf-8"))
        assert raw["providers"] == {"1": "https://rpc.example.com"}
        assert raw["etherscan_api_key"] == "key"
        assert raw["vaults"][0]["address"] == "0xABC"

    def test_roundtrip(self):
        original = FusionConfig(
            providers={"42161": "https://arb-rpc.example.com"},
            etherscan_api_key="secret",
            vaults=[
                VaultEntry(address="0xDEF", label="arb-vault", chain_id=42161),
                VaultEntry(address="0x123", label="eth-vault", chain_id=1),
            ],
        )
        save_config(original)
        loaded = load_config()

        assert loaded.providers == original.providers
        assert loaded.etherscan_api_key == original.etherscan_api_key
        assert loaded.vaults == original.vaults

    @pytest.mark.parametrize(
        ("existing_mode", "chmods"),
        [(None, []), (0o600, []), (0o644, [0o600]), (0o664, [0o600])],
    )
    def test_only_the_owner_can_read_the_file(
        self, tmp_path, monkeypatch, existing_mode, chmods
    ):
        config_file = tmp_path / ".fusion" / "config.json"
        if existing_mode is not None:
            _write_config(config_file, existing_mode)
        seen_chmods = []
        modes_at_write = []
        chmod, write_text = Path.chmod, Path.write_text

        def recording_chmod(path, mode):
            seen_chmods.append(mode)
            chmod(path, mode)

        def recording_write_text(path, *args, **kwargs):
            modes_at_write.append(_mode(path))
            return write_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "chmod", recording_chmod)
        monkeypatch.setattr(Path, "write_text", recording_write_text)

        save_config(FusionConfig(etherscan_api_key="secret"))

        # A new file needs no chmod: it is never open to others, even while empty.
        assert seen_chmods == chmods
        assert modes_at_write == [0o600]
        assert _mode(config_file) == 0o600
        assert load_config().etherscan_api_key == "secret"

    def test_a_new_directory_is_open_to_its_owner_only(self, tmp_path):
        save_config(FusionConfig())
        assert _mode(tmp_path / ".fusion") == 0o700

    @pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
    @pytest.mark.parametrize("read_only_mode", [0o400, 0o444])
    def test_a_read_only_file_is_not_overwritten(self, tmp_path, read_only_mode):
        config_file = tmp_path / ".fusion" / "config.json"
        _write_config(config_file, read_only_mode)

        with pytest.raises(click.ClickException, match="Permission denied"):
            save_config(FusionConfig(etherscan_api_key="secret"))

        assert config_file.read_text(encoding="utf-8") == "{}"
        assert _mode(config_file) == 0o400

    def test_a_file_that_cannot_be_protected_is_not_written(
        self, tmp_path, monkeypatch
    ):
        config_file = tmp_path / ".fusion" / "config.json"
        _write_config(config_file, 0o664)

        def refusing_chmod(path, mode):
            raise PermissionError(errno.EPERM, "Operation not permitted", str(path))

        monkeypatch.setattr(Path, "chmod", refusing_chmod)

        with pytest.raises(click.ClickException) as excinfo:
            save_config(FusionConfig(etherscan_api_key="secret"))

        assert excinfo.value.message == (
            f"Cannot save config {config_file}: Operation not permitted"
        )
        assert config_file.read_text(encoding="utf-8") == "{}"

    def test_a_directory_that_cannot_be_created_is_reported(self, tmp_path):
        (tmp_path / ".fusion").write_text("", encoding="utf-8")

        with pytest.raises(click.ClickException) as excinfo:
            save_config(FusionConfig())

        assert excinfo.value.message == (
            f"Cannot save config {tmp_path / '.fusion' / 'config.json'}: File exists"
        )

    def test_a_symlinked_file_stays_a_symlink(self, tmp_path):
        target = tmp_path / "dotfiles" / "fusion.json"
        _write_config(target, 0o644)
        config_file = tmp_path / ".fusion" / "config.json"
        config_file.parent.mkdir()
        config_file.symlink_to(target)

        save_config(FusionConfig(etherscan_api_key="secret"))

        assert config_file.is_symlink()
        assert _mode(target) == 0o600
        saved = json.loads(target.read_text(encoding="utf-8"))
        assert saved["etherscan_api_key"] == "secret"

    def test_a_failed_serialization_leaves_no_file(self, tmp_path, monkeypatch):
        def failing_dump(self, **kwargs):
            raise ValueError("cannot serialize")

        monkeypatch.setattr(FusionConfig, "model_dump_json", failing_dump)

        with pytest.raises(ValueError, match="cannot serialize"):
            save_config(FusionConfig())

        assert not (tmp_path / ".fusion" / "config.json").exists()


class TestLoadConfigValidation:
    def test_rejects_non_dict_top_level(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        (config_dir / "config.json").write_text("[]", encoding="utf-8")
        with pytest.raises(click.ClickException):
            load_config()

    def test_rejects_non_dict_providers(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(
            json.dumps({"providers": "bad"}), encoding="utf-8"
        )
        with pytest.raises(click.ClickException):
            load_config()

    def test_rejects_non_list_vaults(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(
            json.dumps({"vaults": "bad"}), encoding="utf-8"
        )
        with pytest.raises(click.ClickException):
            load_config()

    def test_rejects_vault_entry_missing_keys(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(
            json.dumps({"vaults": [{"address": "0x1"}]}), encoding="utf-8"
        )
        with pytest.raises(click.ClickException):
            load_config()


class TestLegacyMigration:
    def test_drops_legacy_default_vault_field(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        data = {
            "providers": {"1": "http://localhost:8545"},
            "default_vault": "0xLEGACY",
            "vaults": [],
        }
        (config_dir / "config.json").write_text(json.dumps(data), encoding="utf-8")

        cfg = load_config()

        assert not hasattr(cfg, "default_vault")
        assert cfg.providers == {"1": "http://localhost:8545"}

    def test_invalid_json_raises_click_exception(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        (config_dir / "config.json").write_text("{not valid json", encoding="utf-8")
        with pytest.raises(click.ClickException):
            load_config()


class TestConfigVersioning:
    def test_save_config_writes_version(self, tmp_path):
        save_config(FusionConfig())
        config_file = tmp_path / ".fusion" / "config.json"
        raw = json.loads(config_file.read_text(encoding="utf-8"))
        assert raw["version"] == 1

    def test_load_config_migrates_missing_version(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        data = {"providers": {"1": "http://localhost:8545"}}
        (config_dir / "config.json").write_text(json.dumps(data), encoding="utf-8")
        cfg = load_config()
        save_config(cfg)
        raw = json.loads((config_dir / "config.json").read_text(encoding="utf-8"))
        assert raw["version"] == 1

    def test_load_config_handles_version_1(self, tmp_path):
        config_dir = tmp_path / ".fusion"
        config_dir.mkdir()
        data = {"version": 1, "providers": {}, "vaults": []}
        (config_dir / "config.json").write_text(json.dumps(data), encoding="utf-8")
        cfg = load_config()
        assert not cfg.providers
        assert not cfg.vaults


class TestMaskProviderUrl:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            (
                "https://eth-mainnet.g.alchemy.com/v2/SECRETKEY",
                "https://eth-mainnet.g.alchemy.com",
            ),
            ("https://rpc.example.com/?apikey=SECRETKEY", "https://rpc.example.com"),
            ("https://user:SECRETKEY@rpc.example.com/v1", "https://rpc.example.com"),
            ("http://localhost:8545", "http://localhost:8545"),
            ("wss://rpc.example.com:443/ws/SECRETKEY", "wss://rpc.example.com:443"),
            ("http://[::1]:8545/SECRETKEY", "http://[::1]:8545"),
        ],
    )
    def test_keeps_scheme_and_host_only(self, url, expected):
        masked = mask_provider_url(url)
        assert masked == expected
        assert "SECRETKEY" not in masked

    @pytest.mark.parametrize("url", ["", "SECRETKEY", "not a url", "https://"])
    def test_unparsable_value_is_fully_masked(self, url):
        assert mask_provider_url(url) == "***"
