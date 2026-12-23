"""Table tests for audit:semver's command, belt/semver_audit.py (#1341).

The command runs in this process, ended as the launcher ends it (#2706),
in a planted git tree whose `Cargo.toml` is tracked, with `cargo`,
`cargo-semver-checks` and `curl` as stubs on PATH. `cargo` answers
`metadata` with the workspace the row plants; `curl` answers the sparse
index with the status the row plants per crate; `cargo-semver-checks`
exits 1 for a crate the row names red. Every stub logs its arguments,
and each row asserts the exact calls and the exact verdict lines, so a
row cannot pass by stopping somewhere else.

gate_surface.py is the real one: the command's population
(belt/rust_api.py) is its derivation and nothing here re-states it.
The Postgres provisioning is the one thing replaced — belt/pgrx_env.py's
`provision` only logs — because provisioning is pgrx_env.py's to prove
and needs a Postgres; what is asserted here is that it runs
once, before the first pgrx judgment, and that a failed one reds the
majors without stopping the crates after it.

The skip when no Cargo.toml is tracked, which the task file decided
before, is the command's.

`publish = false` and `publish = []` are one row's planting twice:
cargo reports both as `"publish": []`, which is what the helper reads.

GIT ENVIRONMENT IS SCRUBBED (#857): git exports GIT_DIR to hooks run in
a linked worktree, and a fixture that inherited it would write into the
caller's index when this suite runs from the pre-push hook.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import findings, launcher, pgrx_env, rust_task, semver_audit
from belt.skipped import Skip
from tests.support import shared as support

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# The words a planted refusal carries (#2675).
PLANTED = "planted refusal"

GIT = support.tool("git")
LABEL = "audit:semver"
# The run's own refusal, its last word when any verdict is red. A finding
# already written ends the run 1 without it, so a status alone does not
# show that the verdict was red.
RED = f"{LABEL}: red — every crate above was judged; fix the API or bump the major\n"
INDEX = "https://index.crates.io"

CARGO_STUB = """#!/usr/bin/env bash
printf 'cargo %s\\n' "$*" >> "${PLANT_LOG}"
case "$*" in
  "metadata --no-deps --format-version 1 --locked") cat "${PLANT_METADATA}" ;;
  *) exit 99 ;;
esac
"""
CURL_STUB = """#!/usr/bin/env bash
url="${*: -1}"
printf 'curl %s\\n' "$*" >> "${PLANT_LOG}"
code=200
name="${url##*/}"
[[ ! -f ${PLANT_INDEX}/${name} ]] || code=$(cat "${PLANT_INDEX}/${name}")
printf '%s' "${code}"
[[ ${code} != 000 ]] || exit 7
"""
SEMVER_STUB = """#!/usr/bin/env bash
printf 'cargo-semver-checks %s\\n' "$*" >> "${PLANT_LOG}"
printf '%s|%s|%s\\n' "${6:-}" "${BINDGEN_EXTRA_CLANG_ARGS:-}" "${CFLAGS:-}" \\
  >> "${PLANT_LOG}.icu"
[[ " ${PLANT_RED:-} " != *" $3 "* ]] || exit 1
"""


def log(path: str, line: str) -> None:
    """Append one line to a stub's log."""
    with Path(path).open("a") as out:
        out.write(f"{line}\n")


def provisioned(env: Mapping[str, str]) -> str | None:
    """Stand in for pgrx_env.provision: log, name PLANT_DEFAULT.

    Each stand-in reads the environment it is handed, as the real one
    does.

    Returns:
        The planted default major.

    Raises:
        findings.RefusedError: PLANT_PROVISION is set.

    """
    log(env["PLANT_LOG"], "provision")
    if env.get("PLANT_PROVISION", "0") != "0":
        raise findings.RefusedError(PLANTED)
    return env.get("PLANT_DEFAULT")


def corrected(env: Mapping[str, str]) -> dict[str, str]:
    """Stand in for pgrx_env.sdk: a correction every compile carries.

    Returns:
        CFLAGS as handed in, with the SDK's marker.

    """
    return {"CFLAGS": f"{env.get('CFLAGS', '')} -sdk"}


def checked(majors: str, env: Mapping[str, str]) -> None:
    """Stand in for pgrx_env.icu_check (#1774): log, answer PLANT_ICU_CHECK.

    Raises:
        findings.RefusedError: PLANT_ICU_CHECK is set.

    """
    log(env["PLANT_LOG"] + ".icu", f"icu-check [{majors}]")
    if env.get("PLANT_ICU_CHECK", "0") != "0":
        raise findings.RefusedError(PLANTED)


def marked(major: str, env: Mapping[str, str]) -> dict[str, str]:
    """Stand in for pgrx_env.major_env: each major its own marker.

    A compile that saw another major's would show it.

    Returns:
        Both flags with the major's marker first.

    """
    return {
        name: f"-Iicu-pg{major} {env.get(name, '')}"
        for name in ("BINDGEN_EXTRA_CLANG_ARGS", "CFLAGS")
    }


MAJORS = [14, 15, 16, 17, 18]
# The one major the red-at-one-major row plants red.
RED_MAJOR = 16


def clean_env(*, env: support.Env) -> dict[str, str]:
    """Copy the environment without git's own variables.

    Returns:
        os.environ minus every GIT_* key.

    """
    return env()


def package(
    name: str,
    root: str,
    *,
    publish: list[str] | None = None,
    pgrx: bool = False,
    kinds: tuple[list[str], ...] = (["lib"],),
) -> dict[str, object]:
    """Plant one workspace member as `cargo metadata` reports it.

    `kinds` is one `kind` list per target, as cargo writes them: edtf's
    measured shapes are `["lib"]`, `["cdylib", "rlib"]` (edtf-wasm),
    `["cdylib", "lib"]` (edtf-postgres) and `["bin"]` (edtf-cli).

    Returns:
        The package record.

    """
    features: dict[str, list[str]] = {"default": []}
    deps: list[dict[str, str]] = []
    if pgrx:
        features = {
            "default": ["pg18"],
            "pg_test": [],
            **{f"pg{m}": [f"pgrx/pg{m}"] for m in MAJORS},
        }
        deps = [{"name": "pgrx"}]
    return {
        "id": f"path+file://{root}/{name}#{name}@1.0.0",
        "name": name,
        "version": "1.0.0",
        "publish": publish,
        "dependencies": deps,
        "features": features,
        "targets": [{"kind": kind, "crate_types": kind} for kind in kinds],
        "manifest_path": f"{root}/{name}/Cargo.toml",
    }


def curled(path: str) -> str:
    """Spell one sparse-index lookup the way the curl stub logs it.

    Returns:
        The log line.

    """
    return (
        "curl --silent --output /dev/null --write-out %{http_code} --retry 3"
        f" --max-time 30 {INDEX}/{path}"
    )


def judged(crate: str, *extra: str) -> str:
    """Spell one cargo-semver-checks call the way the stub logs it.

    Returns:
        The log line.

    """
    return " ".join(["cargo-semver-checks check-release -p", crate, *extra])


def at(crate: str, major: int) -> str:
    """Spell a pgrx crate's call at one major.

    Returns:
        The log line.

    """
    return judged(crate, "--only-explicit-features", "--features", f"pg{major}")


class Planted:
    """A planted tree, stub PATH and belt; the rows are in the classes below."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        env: support.Env,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
    ) -> None:
        """Plant a git tree and a stub PATH."""
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.make_env = env
        self.tmp = tmp_path
        self.tree = self.tmp / "tree"
        self.tree.mkdir()
        bins = self.tmp / "bin"
        bins.mkdir()
        for name, body in {
            "cargo": CARGO_STUB,
            "curl": CURL_STUB,
            "cargo-semver-checks": SEMVER_STUB,
        }.items():
            stub = bins / name
            stub.write_text(body)
            stub.chmod(0o755)
        self.index = self.tmp / "index"
        self.index.mkdir()
        self.log = self.tmp / "log"
        self.log.touch()
        self.metadata = self.tmp / "metadata.json"
        self.env = clean_env(env=self.make_env) | {
            "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}",
            "PLANT_LOG": str(self.log),
            "PLANT_METADATA": str(self.metadata),
            "PLANT_INDEX": str(self.index),
            "MISE_TASK_NAME": LABEL,
            "ORG_FINDINGS": "",
        }
        self.git("init", "-q")

    def git(self, *args: str) -> None:
        """Run git in the planted tree, scrubbed of the caller's git state."""
        subprocess.run(
            ["git", *args], cwd=self.tree, env=clean_env(env=self.make_env), check=True
        )

    def plant(
        self, *packages: dict[str, object], index: dict[str, str] | None = None
    ) -> None:
        """Track a Cargo.toml, plant the metadata and the index answers."""
        (self.tree / "Cargo.toml").write_text("[workspace]\n")
        self.git("add", "Cargo.toml")
        root = str(self.tree)
        metadata: dict[str, object] = {
            "packages": list(packages),
            "workspace_members": [p["id"] for p in packages],
            "workspace_root": root,
        }
        self.metadata.write_text(json.dumps(metadata))
        answers: dict[str, str] = index or {}
        for name, code in answers.items():
            (self.index / name).write_text(code)

    def enter(self, **env: str) -> None:
        """Stand in the planted tree, provisioning stood in for."""
        self.monkeypatch.chdir(self.tree)
        for name in list(os.environ):
            self.monkeypatch.delenv(name)
        for name, value in (self.env | env).items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.setattr(pgrx_env, "provision", provisioned)
        self.monkeypatch.setattr(pgrx_env, "sdk", corrected)
        self.monkeypatch.setattr(pgrx_env, "icu_check", checked)
        self.monkeypatch.setattr(pgrx_env, "major_env", marked)
        self.capfd.readouterr()

    def run_helper(
        self, **env: str
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """Run the command in the planted tree, as the task does.

        Returns:
            Its status and output, and the stubs' call log.

        """
        self.enter(**env)
        status = launcher.ended(lambda: semver_audit.main([]))
        out, err = self.capfd.readouterr()
        done = subprocess.CompletedProcess([], status, out, err)
        return done, self.log.read_text().splitlines()


@pytest.fixture
def planted(
    tmp_path: Path,
    env: support.Env,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> Planted:
    """Give each row its own Planted.

    Returns:
        The row's Planted.

    """
    return Planted(tmp_path, env=env, monkeypatch=monkeypatch, capfd=capfd)


def semver_calls(log: list[str]) -> list[str]:
    """Keep only the judgments from a call log.

    Returns:
        The cargo-semver-checks lines, in order.

    """
    return [line for line in log if line.startswith("cargo-semver-checks ")]


def verdicts(done: subprocess.CompletedProcess[str]) -> list[str]:
    """Keep only the closing verdict lines from stdout.

    Returns:
        Every stdout line but the per-judgment progress lines.

    """
    return [
        line
        for line in done.stdout.splitlines()
        if not line.startswith(f"{LABEL}: judging ")
    ]


def test_ordinary_published_crate(planted: Planted) -> None:
    """One call, no feature flags, judged clean."""
    planted.plant(package("alpha", str(planted.tree)))
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = [
        "cargo metadata --no-deps --format-version 1 --locked",
        curled("al/ph/alpha"),
        judged("alpha"),
    ]
    assert log == want
    want = [f"{LABEL}: alpha: judged clean"]
    assert verdicts(done) == want
    icu = Path(f"{planted.log}.icu").read_text().splitlines()
    assert icu == ["||"], "no extension: no ICU check, no major's headers"


def test_no_baseline_is_named_not_judged(planted: Planted) -> None:
    """A definite 404 names the crate, judges nothing and exits 0."""
    planted.plant(package("lab-core", str(planted.tree)), index={"lab-core": "404"})
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    assert semver_calls(log) == []
    assert curled("la/b-/lab-core") in log
    want = [f"{LABEL}: lab-core: no published baseline on crates.io, not judged"]
    assert verdicts(done) == want


def test_index_error_is_red_by_name(planted: Planted) -> None:
    """A 500 is red and names the crate; it is never read as no baseline."""
    planted.plant(package("alpha", str(planted.tree)), index={"alpha": "500"})
    done, log = planted.run_helper()
    assert done.returncode == 1
    assert semver_calls(log) == []
    want = [f"{LABEL}: alpha: could not read the crates.io index (HTTP 500)"]
    assert verdicts(done) == want
    assert done.stderr == RED


def test_a_curl_that_writes_no_status_is_red(planted: Planted) -> None:
    """Nothing written at all reads as curl's own no-answer, 000."""
    planted.plant(package("alpha", str(planted.tree)), index={"alpha": ""})
    done, _ = planted.run_helper()
    assert done.returncode == 1
    want = [f"{LABEL}: alpha: could not read the crates.io index (HTTP 000)"]
    assert verdicts(done) == want


def test_no_answer_is_red(planted: Planted) -> None:
    """A lookup that got no answer at all is red, not a skip."""
    planted.plant(package("alpha", str(planted.tree)), index={"alpha": "000"})
    done, _ = planted.run_helper()
    assert done.returncode == 1
    want = [f"{LABEL}: alpha: could not read the crates.io index (HTTP 000)"]
    assert verdicts(done) == want


def test_throttle_is_red(planted: Planted) -> None:
    """A 429 is a throttle, not a fact about the crate."""
    planted.plant(package("alpha", str(planted.tree)), index={"alpha": "429"})
    done, _ = planted.run_helper()
    assert done.returncode == 1
    want = [f"{LABEL}: alpha: could not read the crates.io index (HTTP 429)"]
    assert verdicts(done) == want


def test_pgrx_crate_judged_per_major(planted: Planted) -> None:
    """Five majors, five calls, each with only its own pgNN."""
    planted.plant(
        package(
            "edtf-postgres",
            str(planted.tree),
            pgrx=True,
            kinds=(["cdylib", "lib"],),
        )
    )
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = [
        "cargo metadata --no-deps --format-version 1 --locked",
        "provision",
        curled("ed/tf/edtf-postgres"),
        *[at("edtf-postgres", m) for m in MAJORS],
    ]
    assert log == want
    judged = [f"{LABEL}: edtf-postgres at pg{m}: judged clean" for m in MAJORS]
    assert verdicts(done) == judged


def test_each_major_compiles_with_its_own_icu_only(planted: Planted) -> None:
    """No major's ICU include path reaches the next major's compile (#1774).

    Each judgment runs in a subshell with its own major's headers,
    and the parent's flags are what every subshell started from.
    """
    planted.plant(package("ext", str(planted.tree), pgrx=True))
    done, _ = planted.run_helper(BINDGEN_EXTRA_CLANG_ARGS="parent-b", CFLAGS="parent-c")
    assert done.returncode == 0, done.stderr
    icu = Path(f"{planted.log}.icu").read_text().splitlines()
    want = [
        f"icu-check [{','.join(map(str, MAJORS))}]",
        *[f"pg{m}|-Iicu-pg{m} parent-b|-Iicu-pg{m} parent-c -sdk" for m in MAJORS],
    ]
    assert icu == want


def test_missing_icu_headers_red_the_majors_and_go_on(planted: Planted) -> None:
    """A failed ICU check reds that crate by name; nothing is compiled."""
    planted.plant(package("ext", str(planted.tree), pgrx=True))
    done, log = planted.run_helper(PLANT_ICU_CHECK="1")
    assert done.returncode == 1, done.stderr
    assert semver_calls(log) == []
    judged = [
        f"{LABEL}: ext at pg{m}: no ICU headers pinned for every major (above), red"
        for m in MAJORS
    ]
    assert verdicts(done) == judged
    assert done.stderr == f"{LABEL}: {PLANTED}\n{RED}"


def test_pgrx_major_red_is_its_own_verdict(planted: Planted) -> None:
    """A red at one major does not stop the others."""
    planted.plant(package("ext", str(planted.tree), pgrx=True))
    bins = Path(planted.env["PATH"].split(os.pathsep)[0])
    (bins / "cargo-semver-checks").write_text(
        SEMVER_STUB.replace(
            '[[ " ${PLANT_RED:-} " != *" $3 "* ]] || exit 1',
            f'[[ "$*" != *"--features pg{RED_MAJOR}" ]] || exit 1',
        ),
    )
    done, log = planted.run_helper()
    assert done.returncode == 1
    calls = [at("ext", m) for m in MAJORS]
    assert semver_calls(log) == calls
    judged = [
        f"{LABEL}: ext at pg{m}: judged {'red' if m == RED_MAJOR else 'clean'}"
        for m in MAJORS
    ]
    assert verdicts(done) == judged


def test_failed_provisioning_reds_majors_and_goes_on(planted: Planted) -> None:
    """No Postgres reds every major; the next crate is still judged."""
    planted.plant(
        package("ext", str(planted.tree), pgrx=True),
        package("zeta", str(planted.tree)),
    )
    done, log = planted.run_helper(PLANT_PROVISION="1")
    assert done.returncode == 1
    want = [judged("zeta")]
    assert semver_calls(log) == want
    want = [
        *[
            f"{LABEL}: ext at pg{m}: no Postgres could be provisioned, red"
            for m in MAJORS
        ],
        f"{LABEL}: zeta: judged clean",
    ]
    assert verdicts(done) == want
    assert done.stderr == f"{LABEL}: {PLANTED}\n{RED}"


def test_publish_false_and_empty_are_skipped(planted: Planted) -> None:
    """Both spellings arrive as `[]`: no lookup, no judgment."""
    planted.plant(
        package("closed", str(planted.tree), publish=[]),
        package("shut", str(planted.tree), publish=[]),
    )
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = ["cargo metadata --no-deps --format-version 1 --locked"]
    assert log == want
    want = [
        f"{LABEL}: closed: publish = false, skipped",
        f"{LABEL}: shut: publish = false, skipped",
    ]
    assert verdicts(done) == want


def test_other_registry_named_not_judged(planted: Planted) -> None:
    """A crate published elsewhere only is named, with the registry."""
    planted.plant(
        package("inner", str(planted.tree), publish=["corp"]),
        package("both", str(planted.tree), publish=["corp", "crates-io"]),
    )
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = [judged("both")]
    assert semver_calls(log) == want
    want = [
        f"{LABEL}: inner: published to corp, not crates.io, not judged",
        f"{LABEL}: both: judged clean",
    ]
    assert verdicts(done) == want


def test_one_red_among_three(planted: Planted) -> None:
    """All three are judged before the exit, which is 1."""
    root = str(planted.tree)
    planted.plant(package("aaa", root), package("bb", root), package("c", root))
    done, log = planted.run_helper(PLANT_RED="bb")
    assert done.returncode == 1
    want = [
        "cargo metadata --no-deps --format-version 1 --locked",
        curled("3/a/aaa"),
        judged("aaa"),
        curled("2/bb"),
        judged("bb"),
        curled("1/c"),
        judged("c"),
    ]
    assert log == want
    want = [
        f"{LABEL}: aaa: judged clean",
        f"{LABEL}: bb: judged red",
        f"{LABEL}: c: judged clean",
    ]
    assert verdicts(done) == want
    assert done.stderr == RED


def test_bin_only_crate_is_named_not_judged(planted: Planted) -> None:
    """No library target: no lookup, no judgment, exit 0."""
    planted.plant(package("cli", str(planted.tree), kinds=(["bin"], ["test"])))
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = ["cargo metadata --no-deps --format-version 1 --locked"]
    assert log == want
    want = [f"{LABEL}: cli: no library target, no API to judge, not judged"]
    assert verdicts(done) == want


def test_proc_macro_crate_is_named_not_judged(planted: Planted) -> None:
    """The tool does not count proc-macro as a library target; nor does this."""
    planted.plant(package("derive", str(planted.tree), kinds=(["proc-macro"],)))
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = ["cargo metadata --no-deps --format-version 1 --locked"]
    assert log == want
    want = [f"{LABEL}: derive: no library target, no API to judge, not judged"]
    assert verdicts(done) == want


def test_lib_and_bin_crate_is_judged(planted: Planted) -> None:
    """A library beside a binary is judged, once."""
    planted.plant(package("both", str(planted.tree), kinds=(["lib"], ["bin"])))
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = [judged("both")]
    assert semver_calls(log) == want
    want = [f"{LABEL}: both: judged clean"]
    assert verdicts(done) == want


def test_every_library_kind_is_judged(planted: Planted) -> None:
    """rlib, dylib, cdylib and staticlib count, as the tool counts them."""
    root = str(planted.tree)
    planted.plant(
        package("wasm", root, kinds=(["cdylib", "rlib"],)),
        package("dyn", root, kinds=(["dylib"],)),
        package("static", root, kinds=(["staticlib"],)),
    )
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = [judged("wasm"), judged("dyn"), judged("static")]
    assert semver_calls(log) == want


def test_bin_only_among_judged_crates(planted: Planted) -> None:
    """The crates around a bin-only one are still judged."""
    root = str(planted.tree)
    planted.plant(
        package("core", root),
        package("cli", root, kinds=(["bin"],)),
        package("wasm", root, kinds=(["cdylib", "rlib"],)),
    )
    done, log = planted.run_helper()
    assert done.returncode == 0, done.stderr
    want = [judged("core"), judged("wasm")]
    assert semver_calls(log) == want
    assert curled("3/c/cli") not in log
    want = [
        f"{LABEL}: core: judged clean",
        f"{LABEL}: cli: no library target, no API to judge, not judged",
        f"{LABEL}: wasm: judged clean",
    ]
    assert verdicts(done) == want


def test_index_path_lowercases(planted: Planted) -> None:
    """The sparse index is keyed on the lowercased name."""
    planted.plant(package("Mixed_Case", str(planted.tree)))
    _, log = planted.run_helper()
    assert curled("mi/xe/mixed_case") in log


def test_no_cargo_toml_is_the_task_s_skip(planted: Planted) -> None:
    """No tracked Cargo.toml: the task's skip line, green, and nothing asked.

    The selection is the belt's (`cargo-manifests`, #2295); a vendored
    Cargo.toml is not the repository's.
    """
    vendored = planted.tree / "vendor" / "up" / "Cargo.toml"
    vendored.parent.mkdir(parents=True)
    vendored.write_text("[package]\n")
    planted.git("add", "vendor")
    done, log = planted.run_helper()
    assert (done.returncode, done.stdout, done.stderr) == (
        0,
        f"{LABEL}: no Cargo.toml tracked, skipped\n",
        "",
    )
    assert log == []


def test_no_cargo_is_red_by_name(planted: Planted) -> None:
    """A tracked Cargo.toml and no cargo on PATH: the pin to add."""
    planted.plant(package("alpha", str(planted.tree)))
    bins = Path(planted.env["PATH"].split(os.pathsep)[0])
    (bins / "cargo").unlink()
    planted.env["PATH"] = f"{bins}{os.pathsep}{Path(GIT).parent}"
    planted.enter()
    with pytest.raises(findings.RefusedError) as raised:
        semver_audit.main([])
    assert (str(raised.value), raised.value.subject, raised.value.status) == (
        rust_task.NO_CARGO,
        "",
        1,
    )
    done, log = planted.run_helper()
    assert done.returncode == 1
    assert log == []
    assert done.stderr == (
        f"{LABEL}: Cargo.toml present but cargo missing — pin rust in mise.toml\n"
    )


def test_unread_metadata_ends_with_cargos_status(planted: Planted) -> None:
    """Cargo's own refusal is the status: never a workspace with no crate."""
    planted.plant(package("alpha", str(planted.tree)))
    planted.metadata.unlink()
    planted.enter()
    with pytest.raises(findings.RefusedError) as failed:
        semver_audit.main([])
    assert (str(failed.value), failed.value.status) == (
        f"{support.METADATA} exited 1",
        1,
    )
    log = planted.log.read_text().splitlines()
    assert log == [support.METADATA]
    assert not planted.capfd.readouterr().out


def test_no_member_skips_clean(
    planted: Planted, flushed: Callable[[], support.Flushed]
) -> None:
    """A workspace with no member: the skip line, exit 0."""
    planted.plant()
    said = flushed()
    done, _ = planted.run_helper()
    assert done.returncode == 0, done.stderr
    assert not done.stdout
    assert (
        said.at
        == [said.getvalue()]
        == [f"{LABEL}: no crate in the workspace, skipped\n"]
    )


def test_default_major_without_icu_reds_ordinary_crates(planted: Planted) -> None:
    """The default major's headers missing: an ordinary crate is red by name."""
    root = str(planted.tree)
    planted.plant(package("ext", root, pgrx=True), package("zeta", root))
    done, log = planted.run_helper(PLANT_DEFAULT="18", PLANT_ICU_CHECK="1")
    assert done.returncode == 1
    assert semver_calls(log) == []
    want = [
        *[
            f"{LABEL}: ext at pg{m}: no ICU headers pinned for every major (above), red"
            for m in MAJORS
        ],
        (
            f"{LABEL}: zeta: no ICU headers pinned for pg18, the workspace's"
            " default major (above), red"
        ),
    ]
    assert verdicts(done) == want
    icu = Path(f"{planted.log}.icu").read_text().splitlines()
    assert icu == ["icu-check [18]", f"icu-check [{','.join(map(str, MAJORS))}]"]


def test_an_ordinary_crate_is_judged_at_the_default_major(planted: Planted) -> None:
    """Beside an extension, the default major's headers reach its judgment."""
    root = str(planted.tree)
    planted.plant(package("zeta", root), package("ext", root, pgrx=True))
    done, log = planted.run_helper(PLANT_DEFAULT="18")
    assert done.returncode == 0, done.stderr
    assert semver_calls(log)[0] == judged("zeta")
    icu = Path(f"{planted.log}.icu").read_text().splitlines()
    assert icu[1] == "|-Iicu-pg18 |-Iicu-pg18  -sdk"


def test_an_ordinary_crate_alone_red_for_icu_reds_the_run(planted: Planted) -> None:
    """No ICU headers at the default major: that crate's red is the exit's."""
    root = str(planted.tree)
    planted.plant(package("ext", root, publish=[], pgrx=True), package("zeta", root))
    done, log = planted.run_helper(PLANT_DEFAULT="18", PLANT_ICU_CHECK="1")
    assert done.returncode == 1
    assert semver_calls(log) == []
    want = [
        f"{LABEL}: ext: publish = false, skipped",
        (
            f"{LABEL}: zeta: no ICU headers pinned for pg18, the workspace's"
            " default major (above), red"
        ),
    ]
    assert verdicts(done) == want
    assert done.stderr == f"{LABEL}: {PLANTED}\n{RED}"


def test_each_line_is_out_before_a_command_speaks(
    flushed: Callable[[], support.Flushed],
) -> None:
    """A verdict line is flushed as it is said, so a tool's output follows it."""
    out = flushed()
    semver_audit.say("judging alpha")
    assert out.at == [f"{LABEL}: judging alpha\n"]


def test_help_names_the_command_and_what_it_does(
    capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--help is read from the arguments given, never the process's."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    monkeypatch.setattr(sys, "argv", ["belt"])
    with pytest.raises(SystemExit) as ended:
        semver_audit.main(["--help"])
    out, err = capfd.readouterr()
    assert (ended.value.code, err) == (0, "")
    assert out.splitlines()[:3] == [
        "usage: belt semver-audit [-h]",
        "",
        "Judge each published crate's API against crates.io",
    ]


def test_the_tracked_manifests_or_the_skip(
    tmp_path: Path, track: support.Track, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first step (#2885): what the command works on, or its skip."""
    monkeypatch.chdir(tmp_path)
    track(tmp_path)
    assert semver_audit.manifests() == Skip("no Cargo.toml tracked")
    planted = tmp_path / "Cargo.toml"
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("")
    track(tmp_path)
    assert semver_audit.manifests() == ["Cargo.toml"]
