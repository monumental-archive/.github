"""gate_config.py, on any config a pull request writes (#3681).

- Carried (C): of the repository's root config, the documented names of
  `[env]` that hold a plain string are carried as written, a name that
  holds anything else refuses the config by its file, and no other name or
  table has a say.
- Environments (E): a config is written for each environment the
  repository tracks a file for and the canon includes one, and for no other.
- Written (W): what yq prints is the file, and a yq that fails is refused
  in its own words with nothing written.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings, gate_config, mise_config
from belt.tree import MISE
from tests.support import git_lists
from tests.support.answering import Answer, Call, answering
from tests.support.prop_toml import VALUE, document, written

if TYPE_CHECKING:
    from collections.abc import Generator

PLAIN = st.text(max_size=12)
NAMES = st.sampled_from([*gate_config.DOCUMENTED, "BASH_ENV", "GIT_DIR"])
ENV: st.SearchStrategy[object] = st.dictionaries(NAMES, PLAIN | VALUE, max_size=4)
CONFIG = st.builds(
    lambda table, env: table | {"env": env}, document("tasks", "settings"), ENV | VALUE
) | document("tasks", "settings")


@contextlib.contextmanager
def holding(config: bytes, *, tracks: bool = True) -> Generator[None]:
    """Stand in a repository with this root config, which git tracks or not.

    Yields:
        Nothing.

    """
    with (
        tempfile.TemporaryDirectory() as made,
        contextlib.chdir(made),
        answering(lambda call: git_lists.holds(call, tracked=tracks)),
    ):
        Path("mise.toml").write_bytes(config)
        yield


def is_plain(value: object) -> bool:
    """Say whether a value is text that mise renders no template in.

    Returns:
        True for a string with no brace that opens.

    """
    return isinstance(value, str) and "{" not in value


@given(CONFIG)
@example({"env": {"FUZZ_TOOLCHAIN": {"value": "nightly"}}})
@example({"env": {"ORG_COMMIT_SCOPES": "{{ exec(command='x') }}"}})
def test_a_documented_plain_string_alone_is_carried(table: dict[str, object]) -> None:
    """C."""
    env = table.get("env", {})
    with holding(written(table).encode()):
        if not decoded.is_object(env):
            with pytest.raises(decoded.UndecodableError) as refused:
                gate_config.documented()
            assert refused.value.subject == "mise.toml"
            return
        named = {name: env[name] for name in gate_config.DOCUMENTED if name in env}
        if all(map(is_plain, named.values())):
            assert gate_config.documented() == named
            return
        with pytest.raises(findings.RefusedError) as refused_by:
            gate_config.documented()
    assert refused_by.value.subject == "mise.toml"


@given(held=st.binary(max_size=40), tracks=st.booleans())
@example(held=b"env = \xff", tracks=True)
@example(held=b"env = \xff", tracks=False)
def test_a_config_of_any_bytes_is_read_or_refused(held: bytes, *, tracks: bool) -> None:
    """C, where the file is no TOML; one git does not track is not read."""
    with holding(held, tracks=tracks):
        refused = ""
        try:
            assert gate_config.documented() == {}
        except decoded.UndecodableError as err:
            refused = err.subject
    assert refused in ({"", "mise.toml"} if tracks else {""})


# An environment the canon has a file for, one it has none for, and any other.
ENVIRONMENT = st.sampled_from([
    "base",
    "fuzz",
    "go",
    "linux",
    "pgrx",
    "pypi",
    "rust",
]) | st.from_regex(r"[a-z][a-z.]{0,5}", fullmatch=True)


@given(st.sets(ENVIRONMENT, max_size=4))
def test_an_environment_both_have_is_written(held: set[str]) -> None:
    """E."""

    def answer(call: Call) -> Answer:
        names = held if call.argv[-1] == mise_config.ENVIRONMENT_CONFIGS else ()
        return git_lists.listed(call, [f"mise.{name}.toml" for name in names])

    with answering(answer):
        configs = gate_config.configs({"a": "b"})
    canon = {file.stem for file in (MISE / "include").glob("*.toml")} - {"base"}
    assert configs.keys() == {
        "mise.toml",
        *(f"mise.{name}.toml" for name in held & canon),
    }
    assert configs.pop("mise.toml")["env"] == {"a": "b"}
    for name, config in configs.items():
        stem = name.removeprefix("mise.")
        assert config == {"include": [(MISE / "include" / stem).as_posix()]}


@given(
    document("env"),
    st.integers(-64, 255),
    st.binary(max_size=20),
    st.binary(max_size=20),
)
@example({}, 1, b"", b"\xff no")
def test_what_yq_prints_is_the_file_or_yq_is_refused(
    table: dict[str, object], status: int, out: bytes, err: bytes
) -> None:
    """W."""
    env: dict[str, object] = {
        "env": {name: value for name, value in table.items() if is_plain(value)}
    }
    with tempfile.TemporaryDirectory() as made:
        path = Path(made) / "mise.toml"
        with answering(lambda _: Answer(status, out, err)) as tools:
            if status:
                with pytest.raises(findings.RefusedError) as refused:
                    gate_config.write(path, env)
                assert refused.value.subject == str(path)
                assert not path.exists()
            else:
                gate_config.write(path, env)
                assert path.read_bytes() == out
        [call] = tools.calls
    assert isinstance(call.stdin, bytes)
    assert decoded.load_json(call.stdin) == env
