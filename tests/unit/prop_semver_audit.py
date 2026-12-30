"""semver_audit.py, on workspaces and answers nobody wrote (#3668).

The workspace is a repository's, as cargo prints it. The index's status,
each judgment's and whether a Postgres could be had are other parties'.
All are drawn.

- V: every member has the verdict its publishing, its targets, the index
  and the judgments decide, one a major for an extension; only what has a
  baseline is judged, each with its own flags; and the run is red exactly
  when a verdict is, or a refusal was written on the way.
- V: the index's status is what curl wrote, `000` for nothing, and bytes
  that are not UTF-8 are the one refusal.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import json
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from belt import decoded, findings, launcher, pgrx_env, rust_api, semver_audit
from tests.support import answering, git_lists, prop_cargo_metadata

if TYPE_CHECKING:
    from collections.abc import Mapping

LABEL = "audit:semver"
RED = f"{LABEL}: red — every crate above was judged; fix the API or bump the major\n"
CODE = st.sampled_from(["200", "200", "200", "404", "429", "500", "000", ""])


@dataclass
class World:
    """What answers the audit, and the verdicts and judgments it then owes."""

    codes: dict[str, str]
    # The judgments that fail, by crate and major; the empty major is none.
    failing: set[tuple[str, str]]
    default: str | None
    provisioned: bool
    # The majors with no ICU headers pinned.
    lacking: set[str]
    manifest: bool = True
    printed: bytes = b""
    verdicts: list[tuple[str, bool]] = field(default_factory=list[tuple[str, bool]])
    judged: list[list[str]] = field(default_factory=list[list[str]])

    def __call__(self, call: answering.Call) -> answering.Answer:
        """Answer one command.

        Returns:
            What git, cargo, curl or cargo-semver-checks would give.

        """
        match call.program:
            case "git":
                return git_lists.listed(call, ["Cargo.toml"] if self.manifest else [])
            case "cargo":
                return answering.Answer(out=self.printed)
            case "curl":
                crate = call.argv[-1].rpartition("/")[2]
                return answering.Answer(out=self.codes[crate].encode())
            case _:
                major = call.argv[-1].removeprefix("pg") if len(call.argv) > 4 else ""
                asked = (call.argv[3], major)
                return answering.Answer(status=int(asked in self.failing))

    def provision(self, _env: Mapping[str, str]) -> str | None:
        """Stand in for `pgrx_env.provision`, which needs a Postgres.

        Returns:
            The default major.

        Raises:
            findings.RefusedError: none could be provisioned.

        """
        if not self.provisioned:
            raise findings.RefusedError("no Postgres")
        return self.default

    def icu_check(self, majors: str, _env: Mapping[str, str]) -> None:
        """Stand in for `pgrx_env.icu_check`, which reads the machine.

        Raises:
            findings.RefusedError: one of the majors has no headers pinned.

        """
        if self.lacking & {*majors.split(",")}:
            raise findings.RefusedError("no ICU")

    def owe(self, line: str, *, red: bool = False) -> None:
        """Add a verdict that needs no judgment."""
        self.verdicts.append((line, red))

    def judge(self, at: str, crate: str, major: str, *flags: str) -> None:
        """Add a judgment, and the verdict it ends in."""
        self.judged.append([crate, *flags])
        red = (crate, major) in self.failing
        self.owe(f"{at}: judged {'red' if red else 'clean'}", red=red)

    def member(self, one: prop_cargo_metadata.Package, *, extensions: bool) -> None:
        """Say what one member's verdicts are."""
        name = one.name
        if one.publish is not None and "crates-io" not in one.publish:
            where = ",".join(one.publish)
            self.owe(
                f"{name}: published to {where}, not crates.io, not judged"
                if where
                else f"{name}: publish = false, skipped"
            )
        elif not any(rust_api.LIBRARY & {*kinds} for _, kinds in one.targets):
            self.owe(f"{name}: no library target, no API to judge, not judged")
        elif self.codes[name] == "404":
            self.owe(f"{name}: no published baseline on crates.io, not judged")
        elif self.codes[name] != "200":
            code = self.codes[name] or "000"
            self.owe(
                f"{name}: could not read the crates.io index (HTTP {code})", red=True
            )
        elif one.majors:
            self.extension(name, [str(major) for major in one.majors])
        else:
            self.ordinary(name, extensions=extensions)

    def extension(self, name: str, majors: list[str]) -> None:
        """Say an extension's verdicts, one a major."""
        for major in majors:
            at = f"{name} at pg{major}"
            if not self.provisioned:
                self.owe(f"{at}: no Postgres could be provisioned, red", red=True)
            elif self.lacking & {*majors}:
                said = "no ICU headers pinned for every major (above), red"
                self.owe(f"{at}: {said}", red=True)
            else:
                only = ("--only-explicit-features", "--features", f"pg{major}")
                self.judge(at, name, major, *only)

    def ordinary(self, name: str, *, extensions: bool) -> None:
        """Say an ordinary crate's verdict, at the default major if there is one."""
        if extensions and self.provisioned and self.default in self.lacking:
            said = f"no ICU headers pinned for pg{self.default}, the workspace's"
            self.owe(f"{name}: {said} default major (above), red", red=True)
        else:
            self.judge(name, name, "")


@st.composite
def worlds(draw: st.DrawFn) -> World:
    """Draw a workspace and what answers for it.

    Returns:
        The world, its verdicts and judgments said.

    """
    drawn = draw(prop_cargo_metadata.WORKSPACES)
    # Most workspaces hold no crate anything is judged of: publish some.
    published = draw(st.booleans())
    packages = tuple(
        replace(one, publish=None, targets=(("x", ("lib",)),)) if published else one
        for one in drawn.packages
    )
    workspace = replace(drawn, packages=packages)
    members = workspace.members
    asked = [
        (one.name, major)
        for one in members
        for major in (map(str, one.majors) if one.majors else [""])
    ]
    majors = sorted({str(major) for one in members for major in one.majors})
    default = draw(st.none() | st.sampled_from(majors)) if majors else None
    at_default = set[str]() if default is None else {default}
    lacks = st.just(at_default) | st.sets(st.sampled_from(majors), max_size=1)
    world = World(
        codes={one.name: draw(CODE) for one in members},
        failing=draw(st.just({*asked}) | st.sets(st.sampled_from(asked)))
        if asked
        else set(),
        default=default,
        provisioned=draw(st.sampled_from([True, True, False])),
        lacking=draw(lacks) if majors else set(),
        manifest=draw(st.sampled_from([True, True, True, False])),
        printed=json.dumps(workspace.document()).encode(),
    )
    for one in members:
        world.member(one, extensions=bool(majors))
    return world


@given(worlds())
def test_every_member_has_its_verdict(world: World) -> None:
    """The closing lines, the judgments made and the status."""
    with (
        answering.answering(world, MISE_TASK_NAME=LABEL, ORG_FINDINGS="") as tools,
        pytest.MonkeyPatch.context() as patched,
    ):
        patched.setattr(pgrx_env, "provision", world.provision)
        patched.setattr(pgrx_env, "sdk", lambda _env: dict[str, str]())
        patched.setattr(pgrx_env, "icu_check", world.icu_check)
        patched.setattr(pgrx_env, "major_env", lambda _major, _env: dict[str, str]())
        status = launcher.ended(lambda: semver_audit.main([]))
    if not world.manifest:
        assert (status, tools.err) == (0, "")
        assert tools.out == f"{LABEL}: no Cargo.toml tracked, skipped\n"
        return
    lines = decoded.lines(tools.out)
    judging = [line for line in lines if line.startswith(f"{LABEL}: judging ")]
    calls = [
        call.argv[3:] for call in tools.calls if call.program == semver_audit.JUDGE[0]
    ]
    assert calls == world.judged
    assert len(judging) == len(calls)
    said = [line for line in lines if line not in judging]
    want = [f"{LABEL}: {line}" for line, _ in world.verdicts]
    assert said == (want or [f"{LABEL}: no crate in the workspace, skipped"])
    assert tools.err.endswith(RED) == any(red for _, red in world.verdicts)
    assert status == int(bool(tools.err))


@given(st.binary(max_size=5), st.integers(0, 30))
def test_the_status_is_what_curl_wrote(printed: bytes, status: int) -> None:
    """Whatever curl's own exit; nothing written is no answer."""
    answer = answering.Answer(status, printed)
    with answering.answering(lambda _: answer):
        try:
            code = semver_audit.index_status("serde")
        except decoded.UndecodableError:
            return
    assert code == (decoded.load_text(printed) or "000")
