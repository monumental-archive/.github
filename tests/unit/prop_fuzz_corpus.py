"""fuzz_corpus.py's build and replay, on crates and tools nobody wrote down.

The properties of `test_fuzz_corpus.py`'s fixed rows (#3664), over drawn
environments, corpora, harness manifests, workspaces and tools' answers:

- Invariance (V): whatever environment the caller has, a build takes
  cargo's own release profile and keeps every other variable; on macOS
  alone the coverage hooks follow the caller's flags.
- Invariance (V): a target's copy is its tracked files, byte for byte,
  and nothing of another target's; a file that cannot be copied is
  refused by name.
- Refusal (R): a harness is refused for the first thing wrong with it,
  in the order the module says, and for nothing else.
- Refusal (R): a workspace that does not resolve is red with cargo's
  words, whatever bytes they are, and called stale only in cargo's own.
- Invariance (V): the lint ends with the first failing step's status;
  else it is red by the name of each target that lacks a seed or fails.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import contextlib
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings, fuzz_corpus, launcher, lazy_tools
from belt import fuzz_corpus as fc
from tests.support import git_index
from tests.support.answering import Answer, Call, answering
from tests.support.prop_cargo_metadata import WORKSPACES, Workspace
from tests.support.prop_log import LINES, log, text
from tests.support.prop_toml import document, written

TASK = {"MISE_TASK_NAME": "lint:fuzz-build", "ORG_FINDINGS": ""}
STATUS = st.one_of(st.just(0), st.just(0), st.integers(1, 255))
VALUE = st.text(st.characters(exclude_characters="\0", exclude_categories=["Cs"]))
# A target as cargo names one, and a corpus file's path below its directory.
# No upper case: a Mac's disk has one file for `A` and `a`.
TARGET = st.from_regex(r"[a-z][a-z0-9_-]{0,5}", fullmatch=True)
SEED = st.tuples(
    st.sampled_from(["", "d/", "d/e/"]), st.text("ab \n*[é.-", max_size=4)
).map(lambda parts: f"{parts[0]}f{parts[1]}")
SEEDS = st.dictionaries(SEED, st.binary(max_size=6), max_size=4)


@given(
    st.sampled_from(["linux", "darwin", "win32"]),
    st.none() | VALUE,
    st.dictionaries(
        st.sampled_from([*fc.RELEASE, "CARGO_PROFILE_DEV_LTO", "HOME", "PATH"]), VALUE
    ),
)
def test_a_build_takes_cargo_s_profile_and_the_caller_s_rest(
    platform: str, flags: str | None, given_: dict[str, str]
) -> None:
    """The belt's keys over the caller's; RUSTFLAGS grows on macOS alone."""
    environ = given_ | ({} if flags is None else {"RUSTFLAGS": flags})
    with (
        pytest.MonkeyPatch.context() as patched,
        answering(lambda _: Answer(), **environ),
    ):
        patched.setattr(sys, "platform", platform)
        got = fc.environment()
    wanted = environ | fc.RELEASE
    if platform == "darwin":
        hooks = [f"-Clink-arg=-Wl,-U,{hook}" for hook in fc.COVERAGE_HOOKS]
        wanted["RUSTFLAGS"] = " ".join([*([flags] if flags else []), *hooks])
    assert got == wanted


@given(
    TARGET,
    st.dictionaries(TARGET, SEEDS, max_size=2),
    SEEDS,
    st.sets(SEED, max_size=1),
    st.booleans(),
)
def test_a_copy_is_the_target_s_tracked_files(
    target: str,
    others: dict[str, dict[str, bytes]],
    seeds: dict[str, bytes],
    gone: set[str],
    git: bool,  # noqa: FBT001
) -> None:
    """Every file at its path; a missing one, or no git, is refused by name."""
    corpora = others | {target: seeds}
    tree = [f"fuzz/corpus/{t}/{seed}" for t in corpora for seed in corpora[t]]

    def answer(call: Call) -> Answer:
        if not git:
            raise FileNotFoundError(call.program)
        return git_index.answer(call, tree)

    missing = [f for f in git_index.listed(tree, [f"fuzz/corpus/{target}/"])]
    missing = [f for f in missing if f.removeprefix(f"fuzz/corpus/{target}/") in gone]
    with (
        tempfile.TemporaryDirectory() as root,
        contextlib.chdir(root),
        answering(answer),
    ):
        for t, files in corpora.items():
            plant(Path("fuzz/corpus") / t, files, without=gone if t == target else ())
        dest = Path("copy")
        if not git or missing:
            with pytest.raises(findings.RefusedError) as refused:
                fuzz_corpus.copy(target, dest)
            assert str(refused.value) == (
                f"could not copy {missing[0]} out of the tree"
                if git
                else f"git could not list the tracked fuzz/corpus/{target}/"
            )
        else:
            assert fuzz_corpus.copy(target, dest) == len(seeds)
            assert held(dest) == seeds
