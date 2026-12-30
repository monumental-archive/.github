"""pgrx_images.py's names and readers, on any crate, tree and table.

The properties of `test_pgrx_images.py`'s fixed rows (#1556):

- T: `tarball_name` parses back: from the name alone, the crate's
  last path segment (with `-` as `_`), the version, the major and the
  architecture are read back as given, whatever the version's own
  dashes and dots.
- R: on any base-image table — any TOML document, whatever its
  `[build]` holds — `base_image` answers one reference or refuses by
  name (`findings.RefusedError`); `extension_name` names the one control
  file of a tree holding any set of control files and other files, or
  refuses.
- V: `stage` lays each architecture's image out from its tarball: the
  library and the extension of this major, and the notices under the
  control file's name, nothing else. It refuses, by the first
  architecture that is wrong and by what it lacks, a tarball that is
  absent, cut short, with a link for a directory of notices or anywhere
  in one, whatever it points at (#3783), without one of its directories
  or without one control file (#3656).
- V: `prove` refuses, before any docker call, a record with no digest, a
  base that is absent or unpinned and a staged tree without one
  extension; else it builds and runs each recipe the major has, and ends
  with the first status that is not 0.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import re
import tempfile
from pathlib import Path
from typing import NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import decoded, findings
from belt.release import pgrx_images as images
from tests.support import archives
from tests.support import prop_toml as toml
from tests.support.answering import Answer, answering
from tests.support.ended import ended
from tests.support.prop_json import JSON

SEGMENT = st.from_regex(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,10}", fullmatch=True)
VERSION = st.from_regex(
    r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(-[a-z0-9.-]{1,8})?", fullmatch=True
)
MAJOR = st.integers(10, 99).map(str)
WORD = st.from_regex(r"[a-z]{1,6}", fullmatch=True)
# The name back out: the crate's segment holds no `-`, so the first
# dash ends it; the major and architecture are the fixed tail.
PARSE = re.compile(
    r"(?P<name>[^-]*)-(?P<version>.+)-pg(?P<pg>[0-9]+)-linux-(?P<arch>amd64|arm64)\.tar\.gz"
)
# A crate path with a dash in its last segment.
DASHED: list[str] = ["crates", "edtf-pg"]
# A table that is an array, and one whose major is not a string.
AN_ARRAY: list[str] = ["16"]
NOT_A_STRING: dict[str, object] = {"16": 1}


# T: the name says the crate, version, major and arch it was made of.
@given(
    st.lists(SEGMENT, min_size=1, max_size=3),
    VERSION,
    MAJOR,
    st.sampled_from(images.ARCHES),
)
@example(DASHED, "1.3.4-rc.1", "16", "arm64")
def test_parses_back(segments: list[str], version: str, pg: str, arch: str) -> None:
    """Read back from the name alone."""
    name = images.tarball_name("/".join(segments), version, pg, arch)
    found = PARSE.fullmatch(name)
    if found is None:
        pytest.fail(name)
    # Every group is required, so the default is never used.
    assert found.groupdict("") == {
        "name": segments[-1].replace("-", "_"),
        "version": version,
        "pg": pg,
        "arch": arch,
    }


# R: any base-image table is read or refused by name.
@given(
    st.one_of(
        st.dictionaries(MAJOR, toml.VALUE, max_size=3),
        toml.VALUE,
    ),
    MAJOR,
)
@example("x16", "16")
@example(AN_ARRAY, "16")
@example(NOT_A_STRING, "16")
def test_base_image(build: object, pg: str) -> None:
    """A reference, or the step's own refusal."""
    with tempfile.TemporaryDirectory() as tmp:
        table = Path(tmp) / "pgrx-base-images.toml"
        table.write_text(toml.written({"build": build}))
        with contextlib.suppress(findings.RefusedError):
            assert images.base_image(table, pg)


# R: any extension tree is named or refused by name.
@given(
    st.lists(
        st.one_of(
            st.builds("{}.control".format, SEGMENT),
            st.builds("{}.sql".format, SEGMENT),
            SEGMENT,
        ),
        max_size=4,
        unique=True,
    )
)
def test_extension_name(files: list[str]) -> None:
    """The one control file's name, or the step's own refusal."""
    with tempfile.TemporaryDirectory() as tmp:
        for f in files:
            (Path(tmp) / f).write_text("")
        controls = [f.removesuffix(".control") for f in files if f.endswith(".control")]
        if len(controls) == 1:
            assert images.extension_name(Path(tmp)) == controls[0]
        else:
            with pytest.raises(findings.RefusedError):
                images.extension_name(Path(tmp))


PARTS = ("lib", "extension", "LICENSES", "THIRD-PARTY-LICENSES")


def places(pg: str) -> dict[str, str]:
    """Name where a tarball holds each part the image takes.

    Returns:
        Each part's directory.

    """
    return {
        "lib": f"pkgroot/usr/lib/postgresql/{pg}/lib",
        "extension": f"pkgroot/usr/share/postgresql/{pg}/extension",
        "LICENSES": "LICENSES",
        "THIRD-PARTY-LICENSES": "THIRD-PARTY-LICENSES",
    }


class Link(NamedTuple):
    """A link among a tarball's notices: its path there, and its target."""

    path: str
    target: str

    def beside(self) -> dict[str, bytes]:
        """Name the file and the directory it may point at.

        Returns:
            Each file's bytes, by its path in the tarball.

        """
        here = Path(self.path).parent
        return {f"{here / 'beside.txt'}": b"file", f"{here / 'beside/text'}": b"text"}


# What a link points at: a file and a directory beside it, the directory
# that holds it, itself, nothing.
TARGETS = ("beside.txt", "beside", ".", "COPYING", "gone")
LINK = st.builds(
    Link,
    st.sampled_from([
        f"{tree}/{place}"
        for tree in ("LICENSES", "THIRD-PARTY-LICENSES")
        for place in ("COPYING", "half@1.8.3/COPYING")
    ]),
    st.sampled_from([*TARGETS, ".."]),
) | st.sampled_from(["LICENSES", "THIRD-PARTY-LICENSES"]).flatmap(
    # The directory of notices itself. Above it is outside the tarball,
    # which the extraction refuses.
    lambda tree: st.builds(
        Link, st.just(tree), st.sampled_from([*TARGETS, tree, "pkgroot"])
    )
)


class Tarball(NamedTuple):
    """One architecture's tarball, by what is wrong with it."""

    state: str
    link: Link | None
    lacks: set[str]
    controls: list[str]
    library: bytes

    def files(self) -> dict[str, dict[str, bytes]]:
        """Name what each part holds.

        Returns:
            Each part's files, by their path in it.

        """
        controls = {f"{name}.control": b"control" for name in self.controls}
        return {
            "lib": {"demo.so": self.library},
            "extension": {"demo--1.0.0.sql": b"sql", **controls},
            "LICENSES": {"MIT.txt": b"ours"},
            "THIRD-PARTY-LICENSES": {"half@1.8.3/LICENSE": b"theirs"},
        }

    def packed(self, pg: str) -> bytes:
        """Pack it, with a library of another major and one no image takes.

        Returns:
            Its bytes, cut short where that is what is wrong with it.

        """
        members = {
            f"{places(pg)[part]}/{path}": data
            for part, files in self.files().items()
            if part not in self.lacks
            # A directory of notices that is a link holds no file.
            if self.link is None or part != self.link.path
            for path, data in files.items()
        }
        members["pkgroot/usr/lib/postgresql/9/lib/old.so"] = b"old"
        members["image/lib/stray.so"] = b"stray"
        links = (
            {} if "lib" in self.lacks else {f"{places(pg)['lib']}/demo.so.1": "demo.so"}
        )
        if self.link is not None:
            members |= self.link.beside()
            links[self.link.path] = self.link.target
        whole = archives.packed(members, links)
        return whole[: len(whole) // 2] if self.state == "cut" else whole

    def refusal(self, pg: str, shown: str) -> str:
        """Say what `stage` refuses it with.

        Returns:
            Words of its message, "" where it is staged.

        """
        if self.state == "absent":
            return f"missing {shown}"
        if self.state == "cut":
            return "Compressed file ended"
        if self.link is not None:
            return f"{shown}: {self.link.path} is a link;"
        for part in PARTS:
            if part in self.lacks:
                return f"{shown} has no {places(pg)[part]}"
        if len(self.controls) == 1:
            return ""
        return "extension control file"

    def image(self) -> dict[str, bytes]:
        """Name the files of the image staged from it.

        Returns:
            Each file's bytes, by its path under `image/`.

        """
        notices = f"usr/share/licenses/{self.controls[0]}"
        into = {
            "lib": "lib",
            "extension": "share/extension",
            "LICENSES": f"{notices}/LICENSES",
            "THIRD-PARTY-LICENSES": f"{notices}/THIRD-PARTY-LICENSES",
        }
        held = {
            f"{into[part]}/{path}": data
            for part, files in self.files().items()
            for path, data in files.items()
        }
        return {**held, "lib/demo.so.1": self.library}


TARBALL = st.builds(
    Tarball,
    st.sampled_from(["whole", "whole", "whole", "absent", "cut"]),
    st.none() | st.none() | LINK,
    st.sets(st.sampled_from(PARTS), max_size=1) | st.just(set[str]()),
    st.just(["demo"]) | st.lists(WORD, unique=True, max_size=2),
    st.binary(max_size=8),
)


# V: each architecture's image, or the first refusal.
@given(
    st.tuples(TARBALL, TARBALL),
    st.lists(SEGMENT, min_size=1, max_size=2).map("/".join),
    VERSION,
    MAJOR,
    st.sampled_from(["", "tarballs", "built/", "built"]),
)
def test_an_image_is_staged_or_refused(
    tarballs: tuple[Tarball, Tarball], crate: str, version: str, pg: str, named: str
) -> None:
    """Every file of the image, and no other; amd64 is judged first."""
    folder = (named or "tarballs").rstrip("/")
    argv = ["stage", f"--version={version}", f"--crate-dir={crate}", f"--pg={pg}"]
    argv += [f"--tarballs={named}"] if named else []
    refused = ""
    images_wanted: dict[str, dict[str, bytes]] = {}
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.chdir(tmp),
    ):
        Path(folder).mkdir()
        for arch, tarball in zip(images.ARCHES, tarballs, strict=True):
            shown = f"{folder}/{images.tarball_name(crate, version, pg, arch)}"
            if tarball.state != "absent":
                Path(shown).write_bytes(tarball.packed(pg))
            refused = refused or tarball.refusal(pg, shown)
            if not refused:
                images_wanted[arch] = tarball.image()
        if refused:
            with pytest.raises(findings.RefusedError, match=re.escape(refused)):
                images.main(argv)
        else:
            assert images.main(argv) == 0
        for arch, want in images_wanted.items():
            image = Path("staged") / arch / "image"
            held = {
                path.relative_to(image).as_posix(): path.read_bytes()
                for path in image.rglob("*")
                if path.is_file()
            }
            assert held == want


DIGEST = f"sha256:{'a' * 64}"
RECORD = st.one_of(
    st.just({"digest": DIGEST}),
    st.just({"digest": DIGEST}),
    st.sampled_from(["", "latest", DIGEST.removeprefix("sha256:")]).map(
        lambda digest: {"digest": digest}
    ),
    JSON,
)
BASE = f"postgres@{DIGEST}"
# Majors on both sides of the second recipe's floor.
NEAR = st.integers(15, 20).map(str)
# The major proved, and the mapping's rows: mostly with a pinned one for it.
BASES = NEAR.flatmap(
    lambda pg: st.tuples(
        st.just(pg),
        st.just({pg: BASE})
        | st.dictionaries(
            st.just(pg) | MAJOR, st.sampled_from([BASE, "postgres:18"]), max_size=2
        ),
    )
)


# V: every refusal comes before docker, and docker's first failure ends it.
@given(
    RECORD,
    BASES,
    st.just(["demo"]) | st.lists(WORD, unique=True, max_size=2),
    st.lists(st.sampled_from([0, 0, 0, 1, 125]), min_size=4, max_size=4),
)
@example({"digest": DIGEST}, ("17", {"17": BASE}), ["demo"], [0, 0, 0, 0])
@example({"digest": DIGEST}, ("18", {"18": BASE}), ["demo"], [0, 0, 0, 7])
def test_an_image_is_proved_or_refused(
    record: object,
    base: tuple[str, dict[str, str]],
    controls: list[str],
    statuses: list[int],
) -> None:
    """A build and a run for each recipe, up to the first that fails."""
    pg, table = base
    digest = record.get("digest") if decoded.is_object(record) else None
    pinned = isinstance(digest, str) and digest.startswith("sha256:")
    ready = pinned and "@sha256:" in table.get(pg, "") and len(controls) == 1
    # Below 18 there is no second recipe, so two calls and not four.
    due = statuses if int(pg) >= 18 else statuses[:2]
    # The calls up to the first that fails, which gives the proof's status.
    made = next((due[: at + 1] for at, status in enumerate(due) if status), due)
    answers = iter(due)
    argv = ["prove", "--image=ghcr.io/acme/demo", "--record=pg.json", f"--pg={pg}"]
    argv += ["--canon=canon", "--staged=staged"]
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.chdir(tmp),
        answering(lambda _: Answer(next(answers))) as tools,
    ):
        for folder in ("canon/docker", "staged"):
            Path(folder).mkdir(parents=True)
        mapping = Path("canon/docker/pgrx-base-images.toml")
        mapping.write_text(toml.written({"build": table}))
        Path("pg.json").write_text(json.dumps(record))
        for name in controls:
            Path(f"staged/{name}.control").write_text("")
        said = ended("pgrx-images", lambda: images.main(argv))
    calls = [call.argv[1] for call in tools.calls]
    if ready:
        assert (said.status, said.err) == (made[-1], "")
        assert calls == (["buildx", "run"] * 2)[: len(made)]
    else:
        assert (said.status, calls) == (1, [])
        assert said.err.startswith("::error::pgrx-images: ")
    # The line that says why the second recipe is not run, where it is so.
    skipped = ready and made[-1] == 0 and int(pg) < 18
    assert said.out.startswith(f"pg{pg}: below 18") == skipped


# T: the digest recorded is the digest read; what is no string is none.
@given(JSON)
def test_a_digest_is_read_back(digest: object) -> None:
    """Empty where the record holds no text, so the reference is refused."""
    with tempfile.TemporaryDirectory() as tmp:
        record = Path(tmp) / "pg.json"
        record.write_text(json.dumps({"digest": digest}))
        read = images.record_digest(record)
    assert read == (digest if isinstance(digest, str) else "")
