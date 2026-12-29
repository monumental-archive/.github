"""pgrx_env.py's provisioning, on machines and answers nobody wrote.

The properties of `test_pgrx_env.py`'s fixed rows (#1555, #3666). The
tools answer in this process (tests/support/answering.py); installs are
on the disk, since what they hold is what is decided by:

- V: a crate's default major is its one `pgNN` default feature, in any
  order among the others, and nothing when it names none or several.
- R: a command gives what it printed, or is the one refusal: not there,
  not one this machine runs, or ended red. A listing is mise's active,
  installed entries, or that refusal, whatever mise printed.
- V: on macOS every major asked for has its ICU's headers, or one refusal
  names each ICU major that has none, once, in the order asked, with a pin
  to add for each that is not pinned; elsewhere nothing is asked.
- V: the clang driver is the caller's, else the machine's by its real path,
  with the libclang beside it unless the caller named one.
- V: a clone is made once: it is there whole, or it is copied and the
  clones of other versions go, or the refusal leaves none half made.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import errno
import json
import platform
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt import pgrx_env as pe
from tests.support import prop_mise_listing
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_damaged import broken
from tests.support.prop_mise_listing import Entry, listings

KERNEL = st.sampled_from(["Darwin", "Darwin", "Linux"])
VERSION = st.sampled_from(["17.2.0", "18.1.0", "18", "", "²", "x.y"])
MAJORS = st.integers(14, 18).map(str)


# One pgNN in default, or nothing.
@given(
    st.data(),
    st.lists(st.integers(10, 30).map("pg{}".format), unique=True, max_size=3),
    st.lists(st.sampled_from(["cshim", "pg_test", "serde"]), unique=True, max_size=3),
)
def test_the_one_major(
    data: st.DataObject, majors: list[str], others: list[str]
) -> None:
    """The feature when there is exactly one, else empty."""
    default = data.draw(st.permutations(majors + others))
    metadata = {
        "packages": [
            {"name": "other", "features": {"default": ["pg99"]}},
            {"name": "ext", "features": {"default": default}},
        ]
    }
    assert pe.default_major(pe.read_metadata(metadata), "ext") == (
        majors[0] if len(majors) == 1 else ""
    )


# What a command printed, or why there is nothing.
@given(
    st.builds(Answer, st.sampled_from([0, 0, 1, -9]), st.binary(max_size=12))
    | st.sampled_from([errno.ENOENT, errno.ENOEXEC, errno.EACCES])
)
@example(Answer(0, b"\xff"))
def test_a_command_is_what_it_printed_or_refused(ends: Answer | int) -> None:
    """Its bytes; as text, the text they are; else the refusal, never another error."""

    def answer(_: Call) -> Answer:
        if isinstance(ends, int):
            raise OSError(ends, "planted")
        return ends

    with answering(answer):
        if isinstance(ends, int) or ends.status:
            for read in (pe.captured, pe.told):
                with pytest.raises(findings.RefusedError) as refused:
                    read(["tool", "word"], {})
                if isinstance(ends, int):
                    want = 127 if ends == errno.ENOENT else 126
                    assert (refused.value.subject, refused.value.status) == (
                        "tool",
                        want,
                    )
                else:
                    assert str(refused.value) == f"tool word exited {ends.status}"
            return
        assert pe.captured(["tool", "word"], {}) == ends.out
        text = outcome(lambda: pe.told(["tool", "word"], {}))
        if isinstance(text, str):
            assert text.splitlines() == ends.out.decode().splitlines()
        else:
            assert str(text) == "tool word did not print text"
            assert "\ufffd" in ends.out.decode(errors="replace")


@given(listings(VERSION))
def test_the_pins_are_the_active_and_installed(listing: list[Entry]) -> None:
    """In mise's order, each with its version."""
    with answering(lambda _: Answer(out=json.dumps(listing).encode())) as tools:
        got = pe.listing(pe.ICU, {})
    want = prop_mise_listing.pinned(listing)
    assert [entry.version for entry in got] == [entry["version"] for entry in want]
    assert [call.argv for call in tools.calls] == [["mise", "ls", pe.ICU, "--json"]]


@given(
    listings(VERSION).flatmap(broken).map(json.dumps).map(str.encode)
    | st.binary(max_size=12)
)
def test_any_listing_is_read_or_refused(printed: bytes) -> None:
    """Entries, or the refusal naming the package, whatever mise prints."""
    with answering(lambda _: Answer(out=printed)):
        entries = outcome(lambda: pe.listing(pe.ICU, {}))
    if isinstance(entries, list):
        assert all(entry.active and entry.installed for entry in entries)
    else:
        assert str(entries) == f"`mise ls {pe.ICU}` did not give JSON"


@given(st.text(st.characters(exclude_characters="."), max_size=4), st.text(max_size=4))
def test_a_major_is_what_is_before_the_first_dot(major: str, rest: str) -> None:
    """The whole version where it has none."""
    assert pe.major_of(major) == major
    assert pe.major_of(f"{major}.{rest}") == major


@dataclass(frozen=True)
class Postgres:
    """One pinned Postgres: the ICU it names, and where its pg_config is."""

    icu: str
    nested: bool
    executable: bool


@dataclass(frozen=True)
class Icu:
    """One pinned ICU: whether each half of its headers is there."""

    common: bool
    i18n: bool


@dataclass(frozen=True)
class Mac:
    """What a repository pins, planted under a directory."""

    postgres: dict[str, Postgres]
    icu: dict[str, Icu]

    def plant(self, base: Path) -> None:
        """Lay out each install."""
        for major, pinned in self.postgres.items():
            top = base / f"pg{major}" / ("nested" if pinned.nested else "")
            (top / "bin").mkdir(parents=True)
            (top / "bin" / "pg_config").touch(0o755 if pinned.executable else 0o644)
        for icu, held in self.icu.items():
            for part, name in (("common", "utypes.h"), ("i18n", "ucol.h")):
                where = base / f"icu{icu}" / "source" / part / "unicode"
                where.mkdir(parents=True)
                if held.common if part == "common" else held.i18n:
                    (where / name).touch()

    def answer(self, base: Path, call: Call) -> Answer:
        """Answer for mise and for a pg_config.

        Returns:
            A listing, or the flags the Postgres was built with.

        """
        if call.program == "pg_config":
            major = Path(call.argv[0]).relative_to(base).parts[0].removeprefix("pg")
            icu = self.postgres[major].icu
            named = f" -I/opt/homebrew/opt/icu4c@{icu}/include" if icu else ""
            return Answer(out=f"-D_X{named}\n".encode())
        assert call.argv[:2] == ["mise", "ls"]
        kind = "pg" if call.argv[2] == pe.POSTGRES else "icu"
        pins = [*(self.postgres if kind == "pg" else self.icu)]
        listing = [
            Entry(
                version=f"{major}.1",
                active=True,
                installed=True,
                install_path=str(base / f"{kind}{major}"),
            )
            for major in pins
        ]
        return Answer(out=json.dumps(listing).encode())

    def lacking(self, asked: list[str]) -> list[str]:
        """Name the ICU majors these Postgres majors need and have no headers of.

        Returns:
            Each once, in the order asked.

        """
        held = {major: p.icu for major, p in self.postgres.items() if p.executable}
        needed = dict.fromkeys(held.get(major, "") for major in asked)
        whole = {icu for icu, pin in self.icu.items() if pin.common and pin.i18n}
        return [icu for icu in needed if icu and icu not in whole]


ICUS = st.sampled_from(["76", "77", "78"])
MOSTLY = st.sampled_from([True, True, True, False])
MAC = st.builds(
    Mac,
    postgres=st.dictionaries(
        MAJORS, st.builds(Postgres, st.just("") | ICUS, st.booleans(), MOSTLY)
    ),
    icu=st.dictionaries(ICUS, st.builds(Icu, MOSTLY, MOSTLY)),
)


@given(MAC, st.lists(MAJORS, max_size=4), st.sampled_from([",", " "]), KERNEL)
def test_every_major_has_its_icus_headers(
    mac: Mac, asked: list[str], between: str, kernel: str
) -> None:
    """Or one refusal names each ICU major without, and the pins to add."""
    lacking = mac.lacking(asked)
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        base = Path(scratch)
        mac.plant(base)
        patched.setattr(platform, "system", lambda: kernel)
        with answering(lambda call: mac.answer(base, call)) as tools:
            if kernel != "Darwin":
                pe.icu_check(between.join(asked), {})
                assert [pe.icu_env(major, {}) for major in asked] == [{}] * len(asked)
                assert tools.calls == []
                return
            if lacking:
                with pytest.raises(findings.RefusedError) as refused:
                    pe.icu_check(between.join(asked), {})
                said = f"no ICU headers for ICU {', '.join(lacking)}"
                assert str(refused.value) == said
                pins = "\n".join(refused.value.detail)
                for icu in lacking:
                    assert (f'"{icu}.<minor>"' in pins) is (icu not in mac.icu)
            else:
                pe.icu_check(between.join(asked), {})
            for major in asked:
                pinned = mac.postgres.get(major)
                icu = pinned.icu if pinned and pinned.executable else ""
                assert pe.icu_of(major, {}) == icu
                if icu in lacking:
                    with pytest.raises(findings.RefusedError):
                        pe.icu_env(major, {})
                    continue
                source = base / f"icu{icu}" / "source"
                flags = f"-I{source}/common -I{source}/i18n had"
                want = {pe.BINDGEN: flags, pe.CFLAGS: flags} if icu else {}
                had = {pe.BINDGEN: "had", pe.CFLAGS: "had"}
                assert pe.icu_env(major, had) == want


@given(
    named=st.none() | st.just("") | st.just("/caller/clang"),
    library=st.none() | st.just("/caller/lib"),
    driver=st.sampled_from([None, "real", "link"]),
    held=st.sampled_from([
        None,
        "libclang.so",
        "libclang.so.18",
        "libclang-18.so.1",
        "libclang.dylib",
        "libLLVM.so",
        "libclang-cpp.a",
    ]),
    kernel=KERNEL,
)
def test_the_driver_is_the_callers_or_the_machines(
    named: str | None,
    library: str | None,
    driver: str | None,
    held: str | None,
    kernel: str,
) -> None:
    """By its real path, and the libclang of its own install beside it."""
    env = {"CLANG_PATH": named, "LIBCLANG_PATH": library}
    environ = {name: value for name, value in env.items() if value is not None}
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        base = Path(scratch).resolve()
        real = base / "llvm" / "bin" / "clang"
        for where in (real.parent, base / "llvm" / "lib", base / "bin"):
            where.mkdir(parents=True)
        real.touch(0o755)
        (base / "bin" / "xcrun").touch(0o755)
        if held:
            (base / "llvm" / "lib" / held).touch()
        found = {"real": real, "link": base / "link" / "clang"}.get(driver or "")
        if driver == "link":
            (base / "link").mkdir()
            (base / "link" / "clang").symlink_to(real)
        path = f"{base}/bin" + (f":{found.parent}" if found else "")
        patched.setattr(platform, "system", lambda: kernel)

        def answer(call: Call) -> Answer:
            assert call.argv == ["xcrun", "--find", "clang"]
            return Answer(out=f"{found}\n".encode()) if found else Answer(1)

        with answering(answer, PATH=path):
            if not named and not found:
                with pytest.raises(findings.RefusedError, match=r"^no clang on PATH"):
                    pe.clang(environ)
                return
            got = pe.clang(environ)
    beside = held in {
        "libclang.so",
        "libclang.so.18",
        "libclang-18.so.1",
        "libclang.dylib",
    }
    want = {} if named else {"CLANG_PATH": str(real)}
    if not named and not library and beside:
        want["LIBCLANG_PATH"] = str(base / "llvm" / "lib")
    assert got == want


NAME = "postgresql-18.1.0-aarch64"


@given(
    source=MOSTLY,
    there=st.sampled_from(["", "", "whole", "empty", "broken"]),
    others=st.sets(
        st.sampled_from(["postgresql-18.0.0-aarch64", f"{NAME}.x1", ".keep", "file"])
    ),
    copied=st.sampled_from([0, 0, 0, 1]),
    kernel=KERNEL,
)
def test_a_clone_is_whole_or_refused(
    *, source: bool, there: str, others: set[str], copied: int, kernel: str
) -> None:
    """Made once, the clones of other versions gone; a refusal leaves none half made."""
    with (
        tempfile.TemporaryDirectory() as scratch,
        pytest.MonkeyPatch.context() as patched,
    ):
        install = Path(scratch, NAME)
        (install / "bin").mkdir(parents=True)
        (install / "lib").touch()
        if source:
            (install / "bin" / "pg_config").touch(0o755)
        holder = Path(scratch, "clones", "pg18")
        dest = holder / NAME
        if there:
            dest.mkdir(parents=True)
        if there == "whole":
            shutil.copytree(install / "bin", dest / "bin")
            (dest / "bin" / "pg_config").touch(0o755)
        if there == "broken":
            (dest / "bin").mkdir()
        for name in others:
            holder.mkdir(parents=True, exist_ok=True)
            if name == "file":
                (holder / name).touch()
            else:
                (holder / name / "bin").mkdir(parents=True)
        patched.setattr(platform, "system", lambda: kernel)

        def answer(call: Call) -> Answer:
            assert call.argv[0] == "cp"
            assert call.argv[-2] == f"{install}/."
            assert ("-cRp" in call.argv) is (kernel == "Darwin")
            if copied == 0:
                shutil.copytree(install, call.argv[-1], dirs_exist_ok=True)
            return Answer(copied)

        made = there == "whole" or (source and not copied and there != "broken")
        with answering(answer) as tools:
            if made:
                assert pe.make_clone(str(install), holder) == dest
                assert (dest / "bin" / "pg_config").is_file()
            else:
                with pytest.raises(findings.RefusedError):
                    pe.make_clone(str(install), holder)
        assert tools.programs() == ([] if there == "whole" else ["cp"])
        published = there not in {"whole", "broken"} and not copied
        gone = {"postgresql-18.0.0-aarch64", "file"} if published else set[str]()
        want = (others - gone) | ({NAME} if there or published else set())
        assert {entry.name for entry in holder.iterdir()} == want
