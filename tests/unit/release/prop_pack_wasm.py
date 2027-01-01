"""pack_wasm.py's pack step, on any package.json, repository, npm and cargo.

The properties of `test_pack_wasm.py`'s fixed rows (#1556), over
generated callers, repository fields and package.json documents, and over
what npm packs and ends with and how many crates cargo names. `npm` is
answered in process (tests/support/answering.py), and cargo's account is
given; `notices.fill` lays the licence files drawn, and the smoke ends as
drawn.

- V: the repository check accepts exactly the URL forms npm provenance
  matches against the caller — `https://github.com/<caller>`, with or
  without a `git+` prefix and a `.git` suffix — given as a string or
  as `repository.url`; every other spelling, a near miss included, is
  refused with the remedy.
- R: on any package.json text, the step packs or refuses by name
  (exit 0, or 1 with one `::error::` line); it never dies with anything
  else.
- P: the step's outputs name a tarball exactly when cargo named one crate,
  npm ended well and packed every licence file the package holds, and the
  smoke file ended well on it or the leg is the rebuild's, which runs
  none; each other case is said, and no output is written.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import cargo_workspace, decoded, findings
from belt.release import notices, wasm_smoke
from belt.release import pack_wasm as pack
from tests.support.answering import Answer, Call, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON
from tests.support.workflow_command import read_back

if TYPE_CHECKING:
    from collections.abc import Sequence

# A GitHub owner and repository name (GitHub drops a `.git` ending
# from a repository's name, so none is drawn).
OWNER = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9-]{0,10}", fullmatch=True)


def a_name(name: str) -> bool:
    """Say whether GitHub would keep the name as drawn.

    Returns:
        True for a name that is not a dot entry and has no `.git` ending.

    """
    return name not in {".", ".."} and not name.endswith(".git")


NAME = st.from_regex(r"[A-Za-z0-9._-]{1,12}", fullmatch=True).filter(a_name)
CALLER = st.builds("{}/{}".format, OWNER, NAME)
VERSION = "1.2.3"
NEAR_MISS = st.sampled_from([
    "http://github.com/{}",
    "https://github.com/{}/",
    "https://www.github.com/{}",
    "git://github.com/{}.git",
    "git+ssh://git@github.com/{}.git",
    "github:{}",
    "{}",
    "git+git+https://github.com/{}",
    "https://github.com/{}.git.git",
    " https://github.com/{}",
])


def dumped(value: object) -> str:
    """Write a value as JSON text.

    Returns:
        The text.

    """
    return json.dumps(value)


SHAPE = st.sampled_from(["string", "table"])


def placed(url: str, shape: str) -> dict[str, object]:
    """Write a repository field the two ways package.json takes it.

    Returns:
        A package.json document carrying it, at the release's version.

    """
    repo: object = {"type": "git", "url": url} if shape == "table" else url
    return {"name": "pkg", "version": VERSION, "repository": repo}


def verdict(manifest: dict[str, object], caller: str) -> str | None:
    """Run the repository and version check.

    Returns:
        None when accepted, else the refusal.

    """
    try:
        read = pack.Manifest(
            name="pkg", version=VERSION, repository=pack.repository(manifest)
        )
        pack.check(read, VERSION, caller)
    except findings.RefusedError as refused:
        return str(refused)
    return None


# V: the four matching forms pass; every near miss is refused.
@given(CALLER, st.sampled_from(["", "git+"]), st.sampled_from(["", ".git"]), SHAPE)
def test_matching_forms_pass(caller: str, prefix: str, suffix: str, shape: str) -> None:
    """`git+` and `.git`, either or both, string or table: accepted."""
    url = f"{prefix}https://github.com/{caller}{suffix}"
    assert verdict(placed(url, shape), caller) is None


@given(CALLER, NEAR_MISS, SHAPE)
@example("o/r", "https://github.com/{}.git.git", "string")
def test_near_misses_are_refused(caller: str, form: str, shape: str) -> None:
    """A spelling npm would not match is refused, naming the remedy."""
    url = form.format(caller)
    refused = verdict(placed(url, shape), caller)
    want = f"https://github.com/{caller}"
    assert refused == (
        f"package.json repository is '{url}', npm provenance requires"
        f" '{want}' — set repository = \"{want}\" in the crate's Cargo.toml"
        " (canon: [workspace.package] repository with repository.workspace ="
        " true)"
    )


@given(CALLER, CALLER, SHAPE)
def test_another_repository_is_refused(caller: str, other: str, shape: str) -> None:
    """Another caller's URL is accepted only where it is the caller's."""
    url = f"https://github.com/{other}"
    refused = verdict(placed(url, shape), caller)
    assert (refused is None) == (other == caller)


class Npm(NamedTuple):
    """What npm does of a pack: its status, and the tarball it writes.

    `leaves_out` are the licence files it packs without, and `writes` how
    it writes the tarball it names.
    """

    status: int
    leaves_out: set[str]
    writes: str


class Smoke(NamedTuple):
    """How the crate's smoke file ends, and whether the leg is the rebuild's."""

    status: int
    repro: bool


class Packed(NamedTuple):
    """What the step did: its end, its output, and the step's outputs."""

    status: int
    said: str
    outputs: str
    tarball: bytes


# What `notices.fill` lays in the package: each directory's, one nested.
LICENCES = (
    "LICENSES/MIT.txt",
    "THIRD-PARTY-LICENSES/a@1/LICENSE",
    "THIRD-PARTY-LICENSES/_texts/MIT.txt",
)
TARBALL = "pkg-1.2.3.tgz"
FINE = Npm(0, set(), "whole")
PASSES = Smoke(0, repro=False)
SMOKE = st.builds(
    Smoke, status=st.sampled_from([0, 0, 0]) | st.integers(1, 255), repro=st.booleans()
)
NPM = st.builds(
    Npm,
    status=st.sampled_from([0, 0, 0, 0]) | st.integers(1, 255),
    leaves_out=st.just(set[str]()) | st.sets(st.sampled_from(LICENCES)),
    writes=st.sampled_from([
        "whole",
        "whole",
        "empty",
        "nothing",
        "no tarball",
        "no name",
    ]),
)


def tarball(pkg: Path, npm: Npm, licences: list[str]) -> bytes:
    """Write the tarball npm packs: package.json and each licence file kept.

    Returns:
        Its bytes.

    """
    if npm.writes == "empty":
        return b""
    if npm.writes == "no tarball":
        return b"not a tarball"
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name in ["package.json", *licences]:
            if name not in npm.leaves_out:
                tar.add(pkg / name, f"package/{name}")
    return out.getvalue()


def packed(
    package_json: str,
    npm: Npm,
    smoke: Smoke = PASSES,
    *,
    crates: int = 1,
    licences: Sequence[str] = LICENCES,
) -> Packed:
    """Run the step on a package.json, npm and cargo answering so.

    `crates` is how many packages cargo names in the crate directory, and
    `licences` the files the package owes.

    Returns:
        What it did.

    """
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
    ):
        pkg = Path(tmp).resolve() / "crate" / "pkg"
        pkg.mkdir(parents=True)
        package_file = pkg / "package.json"
        package_file.write_text(package_json)

        def answer(call: Call) -> Answer:
            assert call.argv == ["npm", "pack", str(pkg), "--silent"]
            if npm.status:
                return Answer(npm.status)
            declared = decoded.as_object(decoded.json_file(package_file), "it")
            files = decoded.as_array(declared["files"], "files")
            assert all(directory in files for directory in pack.NOTICES)
            if npm.writes != "nothing":
                Path(call.cwd or "", TARBALL).write_bytes(
                    tarball(pkg, npm, [*licences])
                )
            name = b"\xff" if npm.writes == "no name" else TARBALL.encode()
            return Answer(out=name + b"\n")

        def workspace(where: tuple[str, str]) -> dict[str, object]:
            manifest = str(Path(where[1]).resolve())
            names = [f"crate{number}" for number in range(crates)]
            return {"packages": [{"name": n, "manifest_path": manifest} for n in names]}

        def fill(_half: object, shipment: notices.Shipment, stage: Path) -> None:
            assert shipment == notices.Shipment(["crate0"], "wasm32-unknown-unknown")
            for name in licences:
                notices.write(b"a text\n", stage / name)

        def smoked(file: Path, _package: str, crate_dir: str) -> None:
            assert (file, crate_dir) == (Path("dist", TARBALL), "crate")
            assert not smoke.repro
            if smoke.status:
                raise subprocess.CalledProcessError(smoke.status, ["node"])

        patched.setenv("REPRO", "true" if smoke.repro else "false")
        patched.setattr(wasm_smoke, "run", smoked)
        patched.setenv("UNTRUSTED_CRATE_DIR", "crate")
        patched.setenv("UNTRUSTED_VERSION", VERSION)
        patched.setenv("GITHUB_REPOSITORY", "o/r")
        patched.setenv("GITHUB_OUTPUT", str(Path(tmp) / "out"))
        patched.setattr(cargo_workspace, "workspace", workspace)
        patched.setattr(notices, "fill", fill)
        patched.chdir(tmp)
        with answering(answer):
            did = ended("pack-wasm", lambda: pack.main([]))
        outputs, written = Path(tmp, "out"), Path(tmp, "dist", TARBALL)
        return Packed(
            did.status,
            did.out + did.err,
            outputs.read_text() if outputs.exists() else "",
            written.read_bytes() if written.exists() else b"",
        )


# A package.json shaped like one, with any value where a field goes.
THE_VERSION: st.SearchStrategy[object] = st.just(VERSION)
THE_CALLER: st.SearchStrategy[object] = st.just("https://github.com/o/r")
THE_FILES: st.SearchStrategy[object] = st.lists(st.text(), max_size=3).map(list)
PACKAGE_JSON: st.SearchStrategy[dict[str, object]] = st.fixed_dictionaries(
    {},
    optional={
        "name": JSON,
        "version": THE_VERSION | JSON,
        "repository": THE_CALLER | JSON,
        "files": THE_FILES | JSON,
    },
)


# R: any package.json is packed or refused by name.
@given(PACKAGE_JSON.map(dumped) | JSON.map(dumped) | st.text())
@example("[]")
@example("{")
@example('{"name": NaN}')
@example('{"name": Infinity}')
@example('{"repository": "\\n"}')
def test_packs_or_refuses(package_json: str) -> None:
    """Exit 0, or 1 with one error; never a traceback."""
    did = packed(package_json, FINE)
    if did.status != 0:
        assert did.status == 1
        assert did.said.startswith("::error::pack-wasm: "), did.said
        assert did.said.count("::error::") == 1, did.said


# P: what ships is a tarball that holds every licence file, and that ran.
@given(
    NPM,
    SMOKE,
    st.sampled_from([1, 1, 1, 0, 2]),
    st.lists(st.sampled_from(LICENCES), unique=True),
)
@example(Npm(0, {LICENCES[1]}, "whole"), PASSES, 1, [*LICENCES])
@example(FINE, Smoke(1, repro=False), 1, [*LICENCES])
@example(FINE, Smoke(1, repro=True), 1, [*LICENCES])
def test_a_tarball_ships_exactly_when_it_is_whole_and_ran(
    npm: Npm, smoke: Smoke, crates: int, licences: list[str]
) -> None:
    """The outputs are its digest; or the first thing wrong is said, and none is."""
    did = packed(
        dumped({**placed("https://github.com/o/r", "string"), "files": ["a.wasm"]}),
        npm,
        smoke,
        crates=crates,
        licences=licences,
    )
    lacking = sorted(npm.leaves_out & set(licences))
    refused = "::error::pack-wasm: "
    want: tuple[int, str]
    if crates != 1:
        want = 1, f"pack-wasm: crate-dir resolves to {crates} packages\n"
    elif npm.status:
        want = npm.status, ""
    elif npm.writes == "no name":
        want = 1, "pack-wasm: not UTF-8: byte 0 cannot be decoded\n"
    elif npm.writes in {"nothing", "empty"}:
        want = 1, f"{refused}npm pack produced nothing\n"
    elif npm.writes == "no tarball":
        said = "Not a gzipped file (b'no')"
        want = 1, f"pack-wasm: dist/{TARBALL}: {said}\n"
    elif lacking:
        head = f"{refused}{TARBALL} lacks licence files of the package:\n"
        want = 1, head + "".join(f"  {name}\n" for name in lacking)
    elif smoke.status and not smoke.repro:
        want = smoke.status, ""
    else:
        line = f"{hashlib.sha256(did.tarball).hexdigest()}  {TARBALL}"
        want = 0, f"{line}\n"
        assert read_back(did.outputs) == [
            ("subjects", line),
            ("package", f"pkg@{VERSION}"),
            ("registry-subjects", f"package {line}"),
        ]
    assert (did.status, did.said) == want
    if want[0]:
        assert did.outputs == ""
