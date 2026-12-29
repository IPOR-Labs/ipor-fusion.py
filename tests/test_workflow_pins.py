"""Every GitHub action the repository runs is pinned by commit SHA.

A tag can be moved to other code after review; a commit SHA cannot. The test
reads every YAML file under ``.github/``: workflows and local composite actions,
with either extension. Each ``uses:`` there ends in ``@`` plus 40 hex digits.
The comment block directly above it names the tag that SHA was taken from
(``# from tag: v1.2.3``), so a reader and an updater see the version. A
``uses:`` of a file under ``./.github/`` is exempt, since this test reads that
file itself. Any other local path fails, since nothing here reads it. A path
with a ``..`` segment fails too, since it can leave ``.github/``. Any other
spelling of ``uses:`` on a line that is not a comment fails, pinned or not:

- a quoted key;
- a flow mapping or sequence;
- an anchor or a YAML tag before the key;
- a space before the colon;
- a value on the next line.

``uses:`` inside a string or a trailing comment fails too. A key that does not
spell ``uses`` and its colon on one line is not found, such as an escaped key,
an alias or an explicit ``? uses``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

_USES = re.compile(r"^\s*(?:-\s+)?uses:\s*['\"]?(?P<ref>[^'\"\s]+)")
_USES_KEY = re.compile(r"(?<![\w-])uses['\"]?\s*:")
_PINNED = re.compile(r"[^@]+@[0-9a-f]{40}")
_COMMENT = re.compile(r"^\s*#")
_FROM_TAG = re.compile(r"^\s*# from tag: \S")
_UNPINNED = "is not pinned by SHA"
_UNTAGGED = "has no '# from tag:' line"
_NOT_PLAIN = "is not a plain 'uses: <ref>' line"


def github_yaml_files(github: Path) -> list[Path]:
    """Every YAML file under ``github``, both extensions GitHub reads."""
    return sorted(
        path for pattern in ("*.yml", "*.yaml") for path in github.rglob(pattern)
    )


def pin_violations(text: str) -> list[str]:
    """Each ``uses`` in ``text`` that is not plain, SHA-pinned and tagged."""
    lines = text.splitlines()
    violations = []
    for number, line in enumerate(lines):
        match = _USES.match(line)
        if match is None:
            if _COMMENT.match(line) is None and _USES_KEY.search(line):
                violations.append(f"line {number + 1}: {line.strip()} {_NOT_PLAIN}")
            continue
        ref = match["ref"]
        if ref.startswith("./.github/") and ".." not in ref.split("/"):
            continue
        if _PINNED.fullmatch(ref) is None:
            violations.append(f"line {number + 1}: {ref} {_UNPINNED}")
        if not any(
            _FROM_TAG.match(comment) for comment in _comments_above(lines, number)
        ):
            violations.append(f"line {number + 1}: {ref} {_UNTAGGED}")
    return violations


def _comments_above(lines: list[str], number: int) -> list[str]:
    block = []
    for line in reversed(lines[:number]):
        if _COMMENT.match(line) is None:
            break
        block.append(line)
    return block


GITHUB_YAML = github_yaml_files(ROOT / ".github")


def test_the_workflows_are_found():
    assert ROOT / ".github" / "workflows" / "ci.yml" in GITHUB_YAML


def test_discovery_reads_both_extensions_and_composite_actions(tmp_path: Path):
    for relative in ("workflows/a.yml", "workflows/b.yaml", "actions/c/action.yml"):
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_text("")
    (tmp_path / "workflows" / "notes.txt").write_text("")

    assert [
        path.relative_to(tmp_path).as_posix() for path in github_yaml_files(tmp_path)
    ] == [
        "actions/c/action.yml",
        "workflows/a.yml",
        "workflows/b.yaml",
    ]


@pytest.mark.parametrize(
    "path", GITHUB_YAML, ids=lambda path: path.relative_to(ROOT).as_posix()
)
def test_every_action_is_pinned_by_sha_with_its_tag(path: Path):
    assert pin_violations(path.read_text(encoding="utf-8")) == []


_SHA = "0123456789abcdef0123456789abcdef01234567"
_TAG = "      # from tag: v4\n"
_CHECKOUT = f"actions/checkout@{_SHA}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            f"{_TAG}      - uses: actions/upload-artifact@v4\n",
            [f"line 2: actions/upload-artifact@v4 {_UNPINNED}"],
            id="tag",
        ),
        pytest.param(
            f"{_TAG}      - uses: actions/checkout@{_SHA[:12]}\n",
            [f"line 2: actions/checkout@{_SHA[:12]} {_UNPINNED}"],
            id="short-sha",
        ),
        pytest.param(
            f"{_TAG}      - uses: actions/checkout@{_SHA.upper()}\n",
            [f"line 2: actions/checkout@{_SHA.upper()} {_UNPINNED}"],
            id="uppercase-sha",
        ),
        pytest.param(
            f"{_TAG}      - uses: {_CHECKOUT}0\n",
            [f"line 2: {_CHECKOUT}0 {_UNPINNED}"],
            id="long-sha",
        ),
        pytest.param(
            f"{_TAG}    uses: other/repo/.github/workflows/x.yml@main\n",
            [f"line 2: other/repo/.github/workflows/x.yml@main {_UNPINNED}"],
            id="foreign-workflow-branch",
        ),
        pytest.param(
            f"{_TAG}      - uses: ./tools/my-action\n",
            [f"line 2: ./tools/my-action {_UNPINNED}"],
            id="local-action-outside-github",
        ),
        pytest.param(
            f"      - uses: {_CHECKOUT}\n",
            [f"line 1: {_CHECKOUT} {_UNTAGGED}"],
            id="no-tag-comment",
        ),
        pytest.param(
            f"{_TAG}\n      - uses: {_CHECKOUT}\n",
            [f"line 3: {_CHECKOUT} {_UNTAGGED}"],
            id="blank-line-between",
        ),
        pytest.param(
            f"{_TAG}      - name: x\n        uses: {_CHECKOUT}\n",
            [f"line 3: {_CHECKOUT} {_UNTAGGED}"],
            id="step-line-between",
        ),
        pytest.param(
            f"      # from tag: \n      - uses: {_CHECKOUT}\n",
            [f"line 2: {_CHECKOUT} {_UNTAGGED}"],
            id="empty-tag",
        ),
        pytest.param(
            f"      #from tag: v4\n      - uses: {_CHECKOUT}\n",
            [f"line 2: {_CHECKOUT} {_UNTAGGED}"],
            id="no-space-after-hash",
        ),
        pytest.param(
            f"      # From tag: v4\n      - uses: {_CHECKOUT}\n",
            [f"line 2: {_CHECKOUT} {_UNTAGGED}"],
            id="capitalized",
        ),
        pytest.param(
            "      - uses: actions/upload-artifact@v4\n",
            [
                f"line 1: actions/upload-artifact@v4 {_UNPINNED}",
                f"line 1: actions/upload-artifact@v4 {_UNTAGGED}",
            ],
            id="tag-without-comment",
        ),
        pytest.param(
            f"{_TAG}      - uses: ./.github/../tools/a\n",
            [f"line 2: ./.github/../tools/a {_UNPINNED}"],
            id="local-path-leaving-github",
        ),
        pytest.param(
            '      - "uses": evil/a@v1\n',
            [f'line 1: - "uses": evil/a@v1 {_NOT_PLAIN}'],
            id="quoted-key",
        ),
        pytest.param(
            "      - 'uses': evil/a@v1\n",
            [f"line 1: - 'uses': evil/a@v1 {_NOT_PLAIN}"],
            id="single-quoted-key",
        ),
        pytest.param(
            "      - {uses: evil/a@v1}\n",
            [f"line 1: - {{uses: evil/a@v1}} {_NOT_PLAIN}"],
            id="flow-mapping",
        ),
        pytest.param(
            "      - {name: x, uses: evil/a@v1}\n",
            [f"line 1: - {{name: x, uses: evil/a@v1}} {_NOT_PLAIN}"],
            id="flow-mapping-after-a-comma",
        ),
        pytest.param(
            "    steps: [uses: evil/a@v1]\n",
            [f"line 1: steps: [uses: evil/a@v1] {_NOT_PLAIN}"],
            id="flow-sequence",
        ),
        pytest.param(
            "      - &a uses: evil/a@v1\n",
            [f"line 1: - &a uses: evil/a@v1 {_NOT_PLAIN}"],
            id="anchored-key",
        ),
        pytest.param(
            "      - !!str uses: evil/a@v1\n",
            [f"line 1: - !!str uses: evil/a@v1 {_NOT_PLAIN}"],
            id="yaml-tagged-key",
        ),
        pytest.param(
            "      - uses : evil/a@v1\n",
            [f"line 1: - uses : evil/a@v1 {_NOT_PLAIN}"],
            id="space-before-colon",
        ),
        pytest.param(
            "      - uses:\n          evil/a@v1\n",
            [f"line 1: - uses: {_NOT_PLAIN}"],
            id="value-on-next-line",
        ),
    ],
)
def test_a_tag_pin_or_a_missing_tag_comment_fails(text: str, expected: list[str]):
    assert pin_violations(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        f"      # from tag: v4.6.2\n      - uses: {_CHECKOUT}\n",
        f"        # from tag: v1 (why this one)\n        # more on why\n"
        f"        uses: 'pypa/publish@{_SHA}'\n",
        "    uses: ./.github/workflows/python-build.yml\n",
        "      - uses: ./.github/actions/setup\n",
        "    permissions:\n      statuses: read\n",
        "        with:\n          max-uses: 3\n",
        "      # - {uses: evil/a@v1}\n",
    ],
    ids=[
        "pinned",
        "multiline-comment-quoted",
        "local-workflow",
        "local-action",
        "not-a-uses-key",
        "hyphenated-key",
        "commented-out",
    ],
)
def test_a_sha_pin_with_its_tag_passes(text: str):
    assert pin_violations(text) == []
