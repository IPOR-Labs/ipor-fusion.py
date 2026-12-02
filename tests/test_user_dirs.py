"""The suite never reads or writes the user's own config or cache directory.

`_user_dirs` points ``HOME`` and the XDG variables at a temporary root before
``ipor_fusion`` is imported. These tests compare paths only: when the override
is missing they fail without touching the directories they protect.
"""

from __future__ import annotations

import os
from pathlib import Path

import _user_dirs
import pytest

from ipor_fusion.cache import default_cache_path
from ipor_fusion.cli import config_store

ROOT = _user_dirs.ROOT


def _user_directories() -> list[Path]:
    """Where the user's config and cache live: under the account's home, and
    wherever the variables pointed when the run was started."""
    outer = _user_dirs.OUTER
    homes = {_user_dirs.REAL_HOME, _user_dirs.outer_home()}
    directories = {home / name for home in homes for name in (".config", ".cache")}
    directories |= {
        Path(outer[name])
        for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME")
        if name in outer
    }
    return sorted(directories)


def _sdk_paths() -> dict[str, Path]:
    return {
        "config directory": config_store.CONFIG_DIR,
        "config file": config_store.CONFIG_FILE,
        "config home": config_store._xdg_config_home(),
        "contract cache": default_cache_path(),
        "home": Path.home(),
    }


def _assert_isolated(paths: dict[str, Path]) -> None:
    outside = {
        name: path for name, path in paths.items() if not path.is_relative_to(ROOT)
    }
    assert outside == {}, f"resolved outside the temporary root {ROOT}"
    in_user_directory = {
        name: path
        for name, path in paths.items()
        if any(path.is_relative_to(directory) for directory in _user_directories())
    }
    assert in_user_directory == {}


def test_the_override_ran_before_ipor_fusion_was_imported():
    # A path resolved at import keeps the user's directory whatever is set later.
    assert _user_dirs.IMPORTED_BEFORE == []


def test_the_temporary_root_is_not_a_user_directory():
    assert ROOT.is_dir()
    assert not any(ROOT.is_relative_to(directory) for directory in _user_directories())


@pytest.mark.parametrize("variable", _user_dirs.VARIABLES)
def test_the_variables_point_into_the_temporary_root(variable):
    assert Path(os.environ[variable]).is_relative_to(ROOT)


def test_the_sdk_resolves_its_paths_inside_the_temporary_root():
    _assert_isolated(_sdk_paths())


def test_unset_xdg_variables_fall_back_inside_the_temporary_root(monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.delenv("XDG_CACHE_HOME")

    _assert_isolated(_sdk_paths())


def test_a_test_can_write_the_default_config():
    _assert_isolated(_sdk_paths())  # never write where the check above fails

    config_store.save_config(config_store.FusionConfig(etherscan_api_key="key"))

    assert config_store.load_config().etherscan_api_key == "key"


def test_the_config_of_the_test_before_is_gone():
    _assert_isolated(_sdk_paths())

    assert not config_store.CONFIG_DIR.exists()
    assert config_store.load_config() == config_store.FusionConfig()


def test_outer_environment_restores_the_variables_the_run_started_with(monkeypatch):
    monkeypatch.setattr(_user_dirs, "OUTER", {"HOME": "/outer"})
    inside = {
        "HOME": str(ROOT),
        "XDG_CONFIG_HOME": str(ROOT / ".config"),
        "XDG_CACHE_HOME": str(ROOT / ".cache"),
        _user_dirs._OUTER_VARIABLE: "{}",
        "PATH": "/bin",
    }

    assert _user_dirs.outer_environment(inside) == {"HOME": "/outer", "PATH": "/bin"}
    assert _user_dirs.outer_cache_home() == Path("/outer/.cache")


def test_the_outer_values_reach_a_child_process():
    # An xdist worker starts with the override in place and reads them from here.
    assert _user_dirs._outer() == _user_dirs.OUTER


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("~", "/outer"),
        ("~/checkout", "/outer/checkout"),
        ("/absolute/~/checkout", "/absolute/~/checkout"),
        ("relative", "relative"),
    ],
)
def test_expand_user_reads_the_outer_home(monkeypatch, path, expected):
    monkeypatch.setattr(_user_dirs, "OUTER", {"HOME": "/outer"})

    assert _user_dirs.expand_user(path) == Path(expected)
