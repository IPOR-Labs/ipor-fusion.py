"""Keeps the suite out of the user's own config and cache directories.

Importing this module points ``HOME``, ``XDG_CONFIG_HOME`` and
``XDG_CACHE_HOME`` at a temporary directory that is removed when the process
exits. `conftest` imports it before anything of ``ipor_fusion``: the CLI
resolves its config path when ``ipor_fusion.cli.config_store`` is imported, so
a test that sets the variables itself is too late, and one that forgets to
redirect the path would read and overwrite the user's real config.
``test_user_dirs.py`` fails when the override, or its place before those
imports, is lost.

Two things still belong to the user's directories and take the variables as
the run was started with (`OUTER`): the RPC response cache, which is the
suite's own and has to outlive a run (`_rpc_cache.cache_root`), and external
tools that keep an installed toolchain or a download cache per user
(`outer_environment`). An xdist worker or a pytest child process inherits the
override, so the outer values travel to it in ``_OUTER_VARIABLE``.
"""

from __future__ import annotations

import atexit
import json
import os
import pwd
import shutil
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

VARIABLES = ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")
_OUTER_VARIABLE = "IPOR_FUSION_TEST_OUTER_USER_DIRS"

#: The account's home in the password database, which no variable changes.
REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)

#: ``ipor_fusion`` modules imported before the override; must stay empty.
IMPORTED_BEFORE = sorted(
    name for name in sys.modules if name.partition(".")[0] == "ipor_fusion"
)


def _outer() -> dict[str, str]:
    if (inherited := os.environ.get(_OUTER_VARIABLE)) is not None:
        return json.loads(inherited)
    return {name: os.environ[name] for name in VARIABLES if name in os.environ}


def _redirect(outer: Mapping[str, str]) -> Path:
    root = Path(tempfile.mkdtemp(prefix="ipor-fusion-tests-")).resolve()
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    os.environ[_OUTER_VARIABLE] = json.dumps(outer)
    os.environ["HOME"] = str(root)
    os.environ["XDG_CONFIG_HOME"] = str(root / ".config")
    os.environ["XDG_CACHE_HOME"] = str(root / ".cache")
    return root


#: `VARIABLES` as the run was started with; one that was unset is absent.
OUTER: Mapping[str, str] = _outer()

#: The temporary home of this process. The XDG directories are where they
#: default to under it, so unsetting them in a test changes nothing.
ROOT = _redirect(OUTER)


def outer_home() -> Path:
    return Path(OUTER.get("HOME", REAL_HOME))


def outer_cache_home() -> Path:
    return Path(OUTER.get("XDG_CACHE_HOME", outer_home() / ".cache"))


def outer_environment(environment: Mapping[str, str]) -> dict[str, str]:
    """``environment`` with `VARIABLES` as the run was started with, for an
    external tool that keeps per-user state."""
    dropped = {*VARIABLES, _OUTER_VARIABLE}
    kept = {name: value for name, value in environment.items() if name not in dropped}
    return {**kept, **OUTER}


def expand_user(path: str | Path) -> Path:
    """`Path.expanduser` with ``~`` as the outer home: a path a setting names
    that way is the user's."""
    path = Path(path)
    if path.parts[:1] == ("~",):
        return outer_home().joinpath(*path.parts[1:])
    return path.expanduser()


def clear_config() -> None:
    """Remove what a test wrote to the default config location, so a test that
    redirects nothing still starts from no config."""
    shutil.rmtree(ROOT / ".config", ignore_errors=True)
