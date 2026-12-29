"""caller_pins.py, the reader of a caller's build-input pins, on any TOML.

The properties of `test_caller_pins.py`'s fixed rows (#1556), over
generated mise configs:

- T: a pin written under any backend key, in any of the three value
  forms a `[tools]` entry takes (a string, a list whose first entry is
  the one on PATH, an inline table's `version`), is read back by
  `install` as the caller's own `key@version`, and by `env`, asked by
  that key, as the version.
- V: over pins spread among `mise.toml` and the environments' files, an
  `install` names each tool needed, and each optional one that is pinned,
  with the environments whose files pin them. It refuses by name every
  needed tool unpinned or pinned at nothing and every tool pinned twice,
  and with `--plain` every key but the tool's own name and every version
  but an exact X.Y.Z.
- R: on any TOML document, whatever shape its `tools` value takes, the
  reader answers or refuses by name (exit 0 or 1, the refusal on
  stderr as `::error::`); it never dies with a traceback.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import io
import operator
from contextlib import chdir, redirect_stderr, redirect_stdout
from typing import TYPE_CHECKING

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import launcher
from belt.release import caller_pins
from tests.support import prop_toml, trees
from tests.support.ended import ended

if TYPE_CHECKING:
    from pathlib import Path

    from tests.support import shared as support

INPUT_OF = "a generated job"
NAME = st.from_regex(r"[a-z][a-z0-9-]{0,12}", fullmatch=True)
VERSION = st.from_regex(r"[0-9a-z][0-9a-z.+-]{0,15}", fullmatch=True)
OWNER = st.from_regex(r"[a-z][a-z0-9-]{0,8}", fullmatch=True)


def github_key(owner: str, name: str) -> str:
    """Spell a github-backend key.

    Returns:
        The key.

    """
    return f"github:{owner}/{name}"


# A key mise reads as a tool, any backend form, or any text at all.
KEY = st.one_of(
    NAME,
    st.builds("cargo:{}".format, NAME),
    st.builds(github_key, OWNER, NAME),
    st.text(max_size=10),
)
TABLES: st.SearchStrategy[object] = st.dictionaries(KEY, prop_toml.VALUE, max_size=4)
DOCUMENT: st.SearchStrategy[dict[str, object]] = st.builds(
    dict[str, object].__or__,
    prop_toml.document("tools"),
    st.fixed_dictionaries({}, optional={"tools": TABLES}),
)


# A tool written under some backend key, in some value form: the
# tool name, the key written, the version on PATH, and the `[tools]`
# value written for it.
Pin = tuple[str, str, str, object]
# What a pin is drawn from: the name, two owners, the key's backend,
# and the version with its value form and that form's extras.
Drawn = tuple[str, str, str, str, tuple[str, str, list[str], dict[str, str]]]


def assemble(drawn: Drawn) -> Pin:
    """Write one drawn tool's key and `[tools]` value.

    Returns:
        The tool name, the key written, the version on PATH, and the
        `[tools]` value written for it.

    """
    name, owner, other, backend, (version, form, more, extra) = drawn
    key = {
        "plain": name,
        "cargo": f"cargo:{name}",
        "github": f"github:{owner}/{name}",
        "aqua": f"aqua:{other}/{name}[bin={name}]",
    }[backend]
    if form == "list":
        value: object = [version, *more]
    elif form == "table":
        value = {"version": version, **extra}
    else:
        value = version
    return name, key, version, value


# One tool pinned under some backend key, in some value form.
PINNED = st.tuples(
    NAME,
    OWNER,
    OWNER,
    st.sampled_from(["plain", "cargo", "github", "aqua"]),
    st.tuples(
        VERSION,
        st.sampled_from(["string", "list", "table"]),
        st.lists(VERSION, max_size=2),
        st.dictionaries(NAME, VERSION, max_size=2),
    ),
).map(assemble)
# A `[tools]` value of each wrong shape.
TOOLS_STRING: dict[str, object] = {"tools": "rust"}
TOOLS_LIST: dict[str, object] = {"tools": ["rust"]}
TOOLS_INT: dict[str, object] = {"tools": 1}
TOOLS_TABLES: dict[str, object] = {"tools": [{"a": 1}]}
RUST: list[str] = ["rust"]
NONE: list[str] = []


def first(pin: Pin) -> str:
    """Name the tool a pin is for, to keep one pin per tool.

    Returns:
        The tool name.

    """
    return pin[0]


@pytest.fixture(scope="module")
def repository(tmp_path_factory: pytest.TempPathFactory, track: support.Track) -> Path:
    """Track one repository, whose mise.toml each example rewrites.

    Returns:
        Its top.

    """
    root = tmp_path_factory.mktemp("caller")
    (root / "mise.toml").touch()
    track(root)
    return root


# T: a pin written is read back as `key@version`.
@given(st.lists(PINNED, min_size=1, max_size=4, unique_by=first))
def test_install_and_env_read_the_pin(repository: Path, pins: list[Pin]) -> None:
    """Every tool, named in any order, answers with its own pin."""
    tools = {key: value for _, key, _, value in pins}
    config = prop_toml.written({"tools": tools})
    names = [name for name, _, _, _ in pins]
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        chdir(repository),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        (repository / "mise.toml").write_text(config)
        code = launcher.ended(
            lambda: caller_pins.main(["install", "--input-of", INPUT_OF, *names])
        )
    out, err = stdout.getvalue(), stderr.getvalue()
    assert (code, err) == (0, ""), config
    want = " ".join(f"{key}@{version}" for _, key, version, _ in pins)
    assert out == f"install={want}\n"
    pairs = [f"V{i}={key}" for i, (_, key, _, _) in enumerate(pins)]
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        chdir(repository),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        (repository / "mise.toml").write_text(config)
        code = launcher.ended(
            lambda: caller_pins.main(["env", "--input-of", INPUT_OF, *pairs])
        )
    out, err = stdout.getvalue(), stderr.getvalue()
    assert (code, err) == (0, ""), config
    want = "".join(f"V{i}={version}\n" for i, (_, _, version, _) in enumerate(pins))
    assert out == want


# R: any TOML document is answered or refused by name.
@given(DOCUMENT, st.lists(NAME, max_size=3), st.lists(NAME, max_size=2))
@example(TOOLS_STRING, RUST, NONE)
@example(TOOLS_LIST, RUST, NONE)
@example(TOOLS_INT, NONE, RUST)
@example(TOOLS_TABLES, RUST, NONE)
def test_answers_or_refuses(
    repository: Path, doc: dict[str, object], needed: list[str], optional: list[str]
) -> None:
    """Exit 0 with a pin line, or 1 with `::error::` lines; never a raise."""
    config = prop_toml.written(doc)
    argv = ["install", "--input-of", INPUT_OF, *needed]
    for name in optional:
        argv += ["--if-pinned", name]
    if not needed and not optional:
        argv.append("rust")
    stdout, stderr = io.StringIO(), io.StringIO()
    with (
        chdir(repository),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        (repository / "mise.toml").write_text(config)
        code = launcher.ended(lambda: caller_pins.main(argv))
    out, err = stdout.getvalue(), stderr.getvalue()
    if code == 0:
        assert out.startswith("install="), out
        assert not err
    else:
        assert code == 1
        assert not out
        assert err
        for line in err.splitlines():
            assert line.startswith("::error::"), line


# Where a pin is, under which key, and at which version: "" is none.
Placed = tuple[str, str, str]
PLACED = st.tuples(
    st.sampled_from(["", "", "node", "rust"]),
    st.sampled_from(["{}", "{}", "cargo:{}", "github:o/{}", "x\nadded=1:o/{}"]),
    st.sampled_from([
        "1.2.3",
        "1.2.3",
        "10.0.1",
        "1.2",
        "path:x",
        "1.2.3-rc.1",
        "1.2.3\nadded=1",
        "",
    ]),
)
# Whether a tool is needed or optional, and each place it is pinned.
WANTED = st.dictionaries(
    st.sampled_from(["node", "rust", "wasm-pack"]),
    st.tuples(
        st.booleans(), st.lists(PLACED, max_size=2, unique_by=operator.itemgetter(0, 1))
    ),
    min_size=1,
)


Wanted = dict[str, tuple[bool, list[Placed]]]


def configs(wanted: Wanted) -> dict[str, str]:
    """Write each file that pins one of the tools, and the root config.

    Returns:
        Each file's text by its name.

    """
    tools: dict[str, dict[str, object]] = {"mise.toml": {}}
    for name, (_, placed) in wanted.items():
        for environment, form, version in placed:
            config = f"mise.{environment}.toml" if environment else "mise.toml"
            tools.setdefault(config, {})[form.format(name)] = version
    return {name: prop_toml.written({"tools": held}) for name, held in tools.items()}


def refusals(name: str, placed: list[Placed], *, needed: bool) -> list[str]:
    """Say why a tool an install names cannot be read.

    Returns:
        A part of its line of refusal; none for one that is read, or that is
        optional and pinned nowhere.

    """
    if len(placed) > 1:
        return [f"{name} is pinned {len(placed)} times"]
    if any("\n" in form or "\n" in version for _, form, version in placed):
        return [f"{name} is pinned as "]
    pinned = any(version for _, _, version in placed)
    return [f"{name} missing"] if needed and not pinned else []


def unplain(name: str, placed: Placed) -> list[str]:
    """Say why a job that holds an identity does not take a pin.

    Returns:
        A part of each line of refusal.

    """
    _, form, version = placed
    lines = [] if form == "{}" else [f"{name} is pinned as {form.format(name)};"]
    exact = version in {"1.2.3", "10.0.1"}
    return lines if exact else [*lines, f"{name} is pinned at {version!r};"]


# Any text a key's owner, or a version, could be; `[` opens a key's options.
TEXT = st.text(st.characters(codec="utf-8", exclude_characters="["), max_size=6)


# An environment's name, of characters every file system takes in a file's.
ENVIRONMENT = st.text("ab-_. =\n\r\t\x1b\x7f\x85\u2028", min_size=1, max_size=6)


@given(TEXT, TEXT, ENVIRONMENT)
@example("a\x85b", "1", "rust")
@example("a", "1", "rust\ninstall=x")
def test_any_pin_prints_its_own_lines_or_is_refused(
    owner: str, version: str, environment: str
) -> None:
    """In both forms, whatever a key, a version or a config's name holds."""
    key = f"github:{owner}/node"
    config = prop_toml.written({"tools": {key: version}})
    install = ["install", "--input-of", INPUT_OF, "node"]
    env = ["env", "--input-of", INPUT_OF, f"V={key}"]
    with trees.standing({f"mise.{environment}.toml": config}):
        ends = [
            ended("caller-pins", lambda: caller_pins.main(install)),
            ended("caller-pins", lambda: caller_pins.main(env)),
        ]
    if version and (key + version + environment).isprintable():
        assert ends == [
            (0, f"install={key}@{version}\nenvironments={environment}\n", ""),
            (0, f"V={version}\n", ""),
        ]
    for (status, out, _), lines in zip(ends, (2, 1), strict=True):
        assert (status, len(out.splitlines())) in {(0, lines), (1, 0)}


@given(wanted=WANTED, plain=st.booleans())
def test_an_install_takes_each_tool_from_the_file_that_pins_it(
    *, wanted: Wanted, plain: bool
) -> None:
    """A second pin is refused, wherever it is; a job with an identity takes less."""
    needed = [name for name, (need, _) in wanted.items() if need]
    optional = [name for name in wanted if name not in needed]
    argv = ["install", "--input-of", INPUT_OF, *(["--plain"] * plain), *needed]
    argv += [f"--if-pinned={name}" for name in optional]
    with trees.standing(configs(wanted)):
        status, out, err = ended("caller-pins", lambda: caller_pins.main(argv))
    places = {name: wanted[name][1] for name in [*needed, *optional]}
    chosen = {name: at[0] for name, at in places.items() if at and at[0][2]}
    wrong = [
        line
        for name, at in places.items()
        for line in refusals(name, at, needed=name in needed)
    ] or [line for name, at in chosen.items() if plain for line in unplain(name, at)]
    if wrong:
        said = err.splitlines()
        assert (status, out, len(said)) == (1, "", len(wrong))
        for line, part in zip(said, wrong, strict=True):
            assert line.startswith("::error::")
            assert part in line
        return
    pins = [f"{form.format(name)}@{at}" for name, (_, form, at) in chosen.items()]
    named = sorted({environment for environment, _, _ in chosen.values()} - {""})
    lines = [f"install={' '.join(pins)}\n"]
    lines += [f"environments={','.join(named)}\n"] if named else []
    assert (status, out, err) == (0, "".join(lines), "")
