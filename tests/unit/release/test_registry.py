"""Run `belt/release/registry.py` against a stub `docker` and a fake registry.

#1382 moved four workflows' registry plumbing into `belt/release/registry.py`
(the buildx floor, flags from the facts, push by digest, the index's
assembly and upload, tagging a gated digest). None of the four blocks
had a test. These rows run the helper in-process, as the steps call it,
with a stub `docker` first on PATH and an `http.server` on 127.0.0.1
standing in for ghcr.io (the `origin` the tests pass to `main`; the
production path never reads one from the environment). The fake refuses a route it
does not know (HTTP 418) and a manifest request without the bearer
token its token endpoint issued. Every refusal row asserts the message.

The stub's `buildx imagetools inspect` asks the fake for the reference
and answers the sha256 of the bytes it holds, in the shape buildx
prints, so "the registry answered another digest" is a registry that
stored other bytes, not a canned answer.

CAPTURED, not written (2026-11-17, buildx v0.36.1-desktop.1, reads of
the public `docker.io/library/alpine` only, nothing pushed):

- `testdata/registry-buildx-version.txt`: `docker buildx version`.
- `testdata/registry-index-dry-run.out`: `docker buildx imagetools
  create --dry-run` with two `index:` annotations over alpine 3.20's
  amd64 and arm64 manifests, byte for byte: the index ends in one
  newline.
- `testdata/registry-inspect-manifest.out`: `imagetools inspect
  <ref> --format '{{json .Manifest}}'` on the amd64 manifest. buildx
  printed no final newline; one was added for the tree's
  editorconfig, the only edit.

NOT CAPTURED: the `--metadata-file` a push writes. The daemon was not
running and a push needs a registry; the rows use the one key the
helper reads, `containerimage.digest`.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar, NotRequired, TypedDict, override

import pytest

from belt import decoded, findings, launcher
from belt.release import registry
from tests.support import dropping_host
from tests.support import shared as support

# The docker calls one push makes: the login, then the build.
BUILD_CALLS = 2


@pytest.fixture
def _outside_mise(monkeypatch: pytest.MonkeyPatch) -> None:
    """Name the helper by its command, as a run outside mise does (#1934).

    An in-process call reads argv, whatever task runs this suite; an
    empty ORG_FINDINGS records nothing (unset on a runner records to the
    job's file, #1976).
    """
    monkeypatch.setattr(sys, "argv", ["registry"])
    monkeypatch.delenv("MISE_TASK_NAME", raising=False)
    monkeypatch.setenv("ORG_FINDINGS", "")


pytestmark = pytest.mark.usefixtures("_outside_mise")


def dumps(value: object) -> str:
    """Encode a planted document as JSON.

    Returns:
        The JSON text.

    """
    return json.dumps(value)


TESTDATA = Path(__file__).resolve().parents[2] / "testdata" / "release"
VERSION = TESTDATA / "registry-buildx-version.txt"
DRY_RUN = TESTDATA / "registry-index-dry-run.out"
INSPECT = TESTDATA / "registry-inspect-manifest.out"

OCI_INDEX = "application/vnd.oci.image.index.v1+json"
DOCKER_LIST = "application/vnd.docker.distribution.manifest.list.v2+json"
REGISTRY_CREDENTIAL = "registry-token"
ACTIONS_CREDENTIAL = "actions-token"
ACTOR = "release-bot"
AMD = "sha256:" + "a" * 64
ARM = "sha256:" + "b" * 64
FACTS = dumps({
    "org.opencontainers.image.version": "1.2.3",
    "org.opencontainers.image.revision": "0123456789abcdef",
})

DOCKER_STUB = r'''#!{python} -IS
"""Stub `docker`: logs its argv, answers each subcommand the helper runs."""
import hashlib, json, os, sys, urllib.request
args = sys.argv[1:]
env = os.environ
with open(env["STUB_LOG"], "a") as f:
    stdin = sys.stdin.read() if args[:1] == ["login"] else None
    f.write(json.dumps({{"argv": args, "stdin": stdin}}) + "\n")
if args[:2] == ["buildx", "version"]:
    sys.stdout.write(open(env["STUB_VERSION"]).read())
elif args[:1] == ["login"]:
    sys.exit(int(env.get("STUB_LOGIN_RC", "0")))
elif args[:2] == ["buildx", "build"]:
    sys.stdout.write("stub build log\n")
    meta = args[args.index("--metadata-file") + 1]
    if "STUB_META" in env:
        open(meta, "w").write(env["STUB_META"])
    sys.exit(int(env.get("STUB_BUILD_RC", "0")))
elif args[:4] == ["buildx", "imagetools", "create", "--dry-run"]:
    sys.stdout.buffer.write(open(env["STUB_DRY_RUN"], "rb").read())
elif args[:3] == ["buildx", "imagetools", "inspect"] and "STUB_INSPECT_OUT" in env:
    sys.stdout.write(env["STUB_INSPECT_OUT"])
elif args[:3] == ["buildx", "imagetools", "inspect"]:
    ref = args[3].removeprefix("ghcr.io/")
    name, sep, reference = ref.rpartition("@") if "@" in ref else ref.rpartition(":")
    url = env["STUB_REGISTRY_URL"] + "/v2/" + name + "/manifests/" + reference
    req = urllib.request.Request(url, headers={{"X-Stub": "inspect"}})
    body = urllib.request.urlopen(req).read()
    shape = json.loads(open(env["STUB_INSPECT"]).read())
    shape["digest"] = "sha256:" + hashlib.sha256(body).hexdigest()
    sys.stdout.write(json.dumps(shape, indent=2))
else:
    sys.stderr.write("stub docker: unexpected " + " ".join(args) + "\n")
    sys.exit(97)
'''


class Logged(TypedDict):
    """One request the fake was sent, as it logged it."""

    method: str
    path: str
    headers: dict[str, str]
    body: NotRequired[bytes]


class Call(TypedDict):
    """One docker call, as the stub logged it."""

    argv: list[str]
    stdin: str | None


class Fake(BaseHTTPRequestHandler):
    """ghcr.io's token endpoint and manifest routes, nothing else."""

    manifests: ClassVar[dict[tuple[str, str], tuple[bytes, str]]] = {}
    log: ClassVar[list[Logged]] = []
    token_body: ClassVar[bytes] = dumps({"token": REGISTRY_CREDENTIAL}).encode()
    token_status: ClassVar[int] = 200
    rewrite: ClassVar[bool] = False

    @override
    def log_message(self, *_: object) -> None:
        """Keep the test output clean."""

    def answer(self, code: int, body: bytes = b"", ctype: str = "") -> None:
        """Send one response."""
        self.send_response(code)
        if ctype:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def route(self) -> tuple[str, str] | None:
        """Split a manifest path.

        Returns:
            (name, reference), or None for any other path.

        """
        # Plain splitting, never a pattern: the path is the request's.
        name, sep, reference = self.path.removeprefix("/v2/").rpartition("/manifests/")
        if not self.path.startswith("/v2/") or not sep or not name:
            return None
        if not reference or "/" in reference:
            return None
        return name, reference

    def authorised(self) -> bool:
        """Say whether the request carries the issued bearer token.

        Returns:
            True for the token, or for the stub docker's own read.

        """
        return (
            self.headers.get("Authorization") == f"Bearer {REGISTRY_CREDENTIAL}"
            or self.headers.get("X-Stub") == "inspect"
        )

    def do_GET(self) -> None:
        """Serve a token or a manifest."""
        if self.headers.get("X-Stub") != "inspect":
            Fake.log.append({
                "method": "GET",
                "path": self.path,
                "headers": dict(self.headers.items()),
            })
        if self.path.startswith("/token?"):
            self.answer(Fake.token_status, Fake.token_body, "application/json")
            return
        route = self.route()
        if route is None:
            self.answer(418)
            return
        if not self.authorised():
            self.answer(401)
            return
        if route not in Fake.manifests:
            self.answer(404)
            return
        body, ctype = Fake.manifests[route]
        self.answer(200, body, ctype)

    def do_PUT(self) -> None:
        """Store a manifest under its reference and its own digest."""
        body = self.rfile.read(int(self.headers["Content-Length"]))
        ctype = self.headers.get("Content-Type", "")
        Fake.log.append({
            "method": "PUT",
            "path": self.path,
            "headers": dict(self.headers.items()),
            "body": body,
        })
        route = self.route()
        if route is None:
            self.answer(418)
            return
        if not self.authorised():
            self.answer(401)
            return
        if Fake.rewrite:
            body = body.replace(b'"schemaVersion": 2', b'"schemaVersion":2')
        name, reference = route
        Fake.manifests[name, reference] = (body, ctype)
        Fake.manifests[name, "sha256:" + hashlib.sha256(body).hexdigest()] = (
            body,
            ctype,
        )
        self.answer(201)


class Harness:
    """A fresh fake, a stub docker on PATH, and the step's environment."""

    def __init__(self, request: pytest.FixtureRequest, tmp_path: Path) -> None:
        """Start the fake and lay out the stub."""
        Fake.manifests = {}
        Fake.log = []
        Fake.token_body = dumps({"token": REGISTRY_CREDENTIAL}).encode()
        Fake.token_status = 200
        Fake.rewrite = False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(
            target=lambda: self.server.serve_forever(poll_interval=0.01),
            daemon=True,
        ).start()
        request.addfinalizer(self.server.server_close)
        request.addfinalizer(self.server.shutdown)
        self.tmp = Path(str(tmp_path))
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        stub = bin_dir / "docker"
        stub.write_text(DOCKER_STUB.format(python=sys.executable))
        stub.chmod(0o755)
        self.output = self.tmp / "github-output"
        self.output.write_text("")
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            # The stub docker's own variable: the test writes the stub.
            "STUB_REGISTRY_URL": self.origin,
            "GITHUB_ACTOR": ACTOR,
            "GITHUB_REPOSITORY": "Some-Owner/Some-Image",
            "GITHUB_OUTPUT": str(self.output),
            "GH_TOKEN": ACTIONS_CREDENTIAL,
            "FACTS": FACTS,
            "STUB_LOG": str(self.tmp / "docker.log"),
            "STUB_VERSION": str(VERSION),
            "STUB_DRY_RUN": str(DRY_RUN),
            "STUB_INSPECT": str(INSPECT),
        }

    def docker_calls(self) -> list[Call]:
        """Read the stub's log.

        Returns:
            One {argv, stdin} per docker call, in order.

        """
        log = Path(self.env["STUB_LOG"])
        if not log.exists():
            return []
        calls: list[Call] = []
        for ln in log.read_bytes().splitlines():
            call = decoded.as_object(decoded.load_json(ln), "a docker call")
            argv = decoded.as_array(call["argv"], "argv")
            stdin = call["stdin"]
            calls.append({
                "argv": [decoded.as_str(a, "an argument") for a in argv],
                "stdin": None if stdin is None else decoded.as_str(stdin, "stdin"),
            })
        return calls

    def argvs(self) -> list[list[str]]:
        """Read each docker call's argv from the stub's log.

        Returns:
            One argv per docker call, in order.

        """
        return [c["argv"] for c in self.docker_calls()]

    def version(self, text: str) -> None:
        """Make the stub's `buildx version` print `text`."""
        path = self.tmp / "version.txt"
        path.write_text(text)
        self.env["STUB_VERSION"] = str(path)

    def dry_run(self, data: bytes) -> None:
        """Make the stub's `imagetools create --dry-run` print `data`."""
        path = self.tmp / "dry-run.out"
        path.write_bytes(data)
        self.env["STUB_DRY_RUN"] = str(path)


@pytest.fixture
def harness(request: pytest.FixtureRequest, tmp_path: Path) -> Harness:
    """Give each row its own Harness.

    Returns:
        The row's Harness.

    """
    return Harness(request, tmp_path)


@pytest.mark.usefixtures("harness")
def test_the_captured_version_passes() -> None:
    """Buildx v0.36.1-desktop.1, as captured, is above the floor."""
    try:
        registry.buildx_floor(VERSION.read_text())
    except findings.RefusedError as e:
        pytest.fail(f"refused: {e}")


@pytest.mark.usefixtures("harness")
def test_the_floor_itself_passes() -> None:
    """0.12.0 is the floor, not below it."""
    try:
        registry.buildx_floor("github.com/docker/buildx v0.12.0 abc\n")
    except findings.RefusedError as e:
        pytest.fail(f"refused: {e}")


@pytest.mark.usefixtures("harness")
def test_refusals() -> None:
    """Below the floor, or no version: the old step's exact words."""
    rows = [
        ("github.com/docker/buildx v0.11.2 abc\n", "buildx 0.11"),
        ("github.com/docker/buildx v0.9.1 abc\n", "buildx 0.9"),
        ("github.com/docker/buildx dev abc\n", "buildx unknown"),
        ("", "buildx unknown"),
        # The release is read from the first line alone.
        ("github.com/docker/buildx dev abc\nv0.13.0\n", "buildx unknown"),
    ]
    for text, shown in rows:
        with pytest.raises(findings.RefusedError) as cm:
            registry.buildx_floor(text)
        assert (
            str(cm.value),
            cm.value.subject,
            cm.value.status,
            cm.value.annotate,
        ) == (
            f"{shown} < 0.12: index annotations would be dropped silently",
            "",
            1,
            True,
        )


def test_assemble_refuses_below_the_floor_before_any_push(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """The assemble step asserts the floor first."""
    harness.version("github.com/docker/buildx v0.11.2 abc\n")
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(harness.tmp), "--tag", "1.2.3"],
            harness.env,
            origin=harness.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        "::error::registry: "
        f"{'buildx 0.11 < 0.12: index annotations would be dropped silently'}\n"
    ) in out
    assert harness.argvs() == [["buildx", "version"]]
    assert Fake.log == []


def test_a_pgrx_push_refuses_below_the_floor(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """The pgrx index carries annotations, so its push asserts the floor."""
    harness.version("github.com/docker/buildx v0.11.2 abc\n")
    code = launcher.ended(
        lambda: registry.main(
            [*pgrx_push(harness.tmp)], harness.env, origin=harness.origin
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        "::error::registry: "
        f"{'buildx 0.11 < 0.12: index annotations would be dropped silently'}\n"
    ) in out
    assert harness.argvs() == [["buildx", "version"]]


@pytest.mark.usefixtures("harness")
def test_pairs_keep_the_map_order() -> None:
    """Labels and annotations follow the map, one flag per fact."""
    pairs = registry.facts_pairs(FACTS)
    assert [*registry.label_flags(pairs), *registry.annotation_flags(pairs)] == [
        "--label",
        "org.opencontainers.image.version=1.2.3",
        "--label",
        "org.opencontainers.image.revision=0123456789abcdef",
        "--annotation",
        "index:org.opencontainers.image.version=1.2.3",
        "--annotation",
        "index:org.opencontainers.image.revision=0123456789abcdef",
    ]


@pytest.mark.usefixtures("harness")
def test_non_string_values_render_as_compact_json() -> None:
    r"""A number or an object reads as jq's `\(.value)` wrote it."""
    assert registry.facts_pairs('{"a": 1, "b": {"c": [1, "x"]}, "d": "e f"}') == [
        "a=1",
        'b={"c":[1,"x"]}',
        "d=e f",
    ]


@pytest.mark.usefixtures("harness")
@pytest.mark.parametrize(
    ("facts", "why"),
    [
        ("[]", "the map is not an object"),
        ('"x"', "the map is not an object"),
        ("not json", "Expecting value: line 1 column 1 (char 0)"),
        ("[" * 100_000, "nested deeper than 512 levels"),
    ],
)
def test_facts_that_are_not_an_object_refuse(facts: str, why: str) -> None:
    """Jq died on these; the helper names what it was given, and why."""
    with pytest.raises(findings.RefusedError) as cm:
        registry.facts_pairs(facts)
    assert (
        str(cm.value),
        cm.value.subject,
        cm.value.status,
        cm.value.annotate,
    ) == (f"FACTS could not be read: {why}", "", 1, True)


def oci_push(tmp: Path) -> list[str]:
    """Argv of build-oci-image.yml's push step.

    Returns:
        The helper's arguments.

    """
    return [
        "push",
        "--image",
        "ghcr.io/some-owner/some-image",
        "--file",
        "ctx/Dockerfile",
        "--context",
        "ctx",
        "--digests",
        str(tmp / "digests"),
        "--metadata-file",
        str(tmp / "meta.json"),
        "--arch",
        "amd64",
    ]


def pgrx_push(tmp: Path) -> list[str]:
    """Argv of build-pgrx-images.yml's push step.

    Returns:
        The helper's arguments.

    """
    return [
        "push",
        "--image",
        "ghcr.io/some-owner/lab_pg",
        "--file",
        ".org-canon/docker/pgrx-artifact.Dockerfile",
        "--context",
        ".",
        "--digests",
        str(tmp / "digests"),
        "--metadata-file",
        str(tmp / "meta.json"),
        "--pg",
        "17",
        "--platform",
        "linux/amd64,linux/arm64",
        "--tag",
        "1.2.3-pg17-artifact",
    ]


OUTSPEC = (
    "type=image,name={},push-by-digest=true,name-canonical=true,"
    "push=true,oci-mediatypes=true,rewrite-timestamp=true"
)


def test_a_per_architecture_push(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """Labels only, no floor, the raw digest in <digests>/<arch>."""
    harness.env["STUB_META"] = dumps({"containerimage.digest": AMD})
    code = launcher.ended(
        lambda: registry.main(
            [*oci_push(harness.tmp)], harness.env, origin=harness.origin
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    calls = harness.docker_calls()
    assert calls[0] == {
        "argv": ["login", "ghcr.io", "-u", ACTOR, "--password-stdin"],
        "stdin": ACTIONS_CREDENTIAL,
    }
    assert calls[1]["argv"] == [
        "buildx",
        "build",
        "--file",
        "ctx/Dockerfile",
        "--label",
        "org.opencontainers.image.version=1.2.3",
        "--label",
        "org.opencontainers.image.revision=0123456789abcdef",
        "--provenance=false",
        "--sbom=false",
        "--output",
        OUTSPEC.format("ghcr.io/some-owner/some-image"),
        "--metadata-file",
        str(harness.tmp / "meta.json"),
        "ctx",
    ]
    assert len(calls) == BUILD_CALLS
    assert (harness.tmp / "digests" / "amd64").read_text() == AMD
    # The build's own stdout is the step's log, ahead of the notice.
    assert out == f"stub build log\n::notice::amd64 pushed as {AMD}\n"


def test_no_metadata_file_is_a_private_one_of_the_run(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """The workflows name none: buildx writes into a directory made for the run."""
    harness.env["STUB_META"] = dumps({"containerimage.digest": AMD})
    argv = oci_push(harness.tmp)
    at = argv.index("--metadata-file")
    del argv[at : at + 2]
    code = launcher.ended(
        lambda: registry.main(argv, harness.env, origin=harness.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    build = harness.docker_calls()[1]["argv"]
    meta = Path(build[build.index("--metadata-file") + 1])
    assert (meta.name, meta.parent.name[: len("registry-")]) == (
        "meta.json",
        "registry-",
    )
    assert meta.parent.parent == Path(tempfile.gettempdir())
    assert (harness.tmp / "digests" / "amd64").read_text() == AMD


def test_a_pgrx_index_push(harness: Harness, capfd: pytest.CaptureFixture[str]) -> None:
    """Both platforms, labels and index annotations, a JSON record."""
    harness.env["STUB_META"] = dumps({"containerimage.digest": AMD})
    code = launcher.ended(
        lambda: registry.main(
            [*pgrx_push(harness.tmp)], harness.env, origin=harness.origin
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    argv = harness.argvs()
    assert argv[0] == ["buildx", "version"]
    assert argv[1][0] == "login"
    assert argv[2] == [
        "buildx",
        "build",
        "--file",
        ".org-canon/docker/pgrx-artifact.Dockerfile",
        "--platform",
        "linux/amd64,linux/arm64",
        "--label",
        "org.opencontainers.image.version=1.2.3",
        "--label",
        "org.opencontainers.image.revision=0123456789abcdef",
        "--annotation",
        "index:org.opencontainers.image.version=1.2.3",
        "--annotation",
        "index:org.opencontainers.image.revision=0123456789abcdef",
        "--provenance=false",
        "--sbom=false",
        "--output",
        OUTSPEC.format("ghcr.io/some-owner/lab_pg"),
        "--metadata-file",
        str(harness.tmp / "meta.json"),
        ".",
    ]
    written = (harness.tmp / "digests" / "pg17.json").read_text()
    assert written == (
        "{\n"
        '  "pg": "17",\n'
        '  "image": "ghcr.io/some-owner/lab_pg",\n'
        '  "tag": "1.2.3-pg17-artifact",\n'
        f'  "digest": "{AMD}"\n'
        "}\n"
    )
    assert out == f"stub build log\n::notice::pg17 index {AMD}\n"


def test_a_pgrx_push_names_its_tag(
    harness: Harness,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """The record carries the tag, so `--pg` without `--tag` is a usage error."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    argv = pgrx_push(harness.tmp)[:-2]
    with pytest.raises(SystemExit) as stopped:
        launcher.ended(lambda: registry.main(argv, harness.env, origin=harness.origin))
    assert stopped.value.code == support.USAGE
    assert capfd.readouterr().err == (
        "usage: belt registry [-h] {push,assemble,tag} ...\n"
        "belt registry: error: push --pg needs --tag\n"
    )
    assert harness.argvs() == []


def test_no_digest_from_the_push(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """Absent, malformed or missing metadata: each message and why, no record."""
    meta_file = harness.tmp / "meta.json"
    rows = [
        (
            dumps({"containerimage.digest": "sha256:abc"}),
            "sha256:abc is not sha256:<64 lowercase hex>",
        ),
        (
            dumps({"containerimage.digest": AMD.upper()}),
            f"{AMD.upper()} is not sha256:<64 lowercase hex>",
        ),
        (dumps({"image.name": "x"}), "containerimage.digest is not a string"),
        (dumps([AMD]), "the metadata is not an object"),
        ("not json", "Expecting value: line 1 column 1 (char 0)"),
        (None, f"[Errno 2] No such file or directory: '{meta_file}'"),
    ]
    for meta, why in rows:
        for argv, message in [
            (oci_push(harness.tmp), "no digest from the push"),
            (pgrx_push(harness.tmp), "no index digest from the push"),
        ]:
            meta_file.unlink(missing_ok=True)
            harness.env.pop("STUB_META", None)
            if meta is not None:
                harness.env["STUB_META"] = meta
            code = launcher.ended(
                functools.partial(
                    registry.main, [*argv], harness.env, origin=harness.origin
                )
            )
            out = "".join(capfd.readouterr())
            assert code == 1, out
            assert f"::error::registry: {message}: {why}\n" in out
            assert not (harness.tmp / "digests" / "amd64").exists()
            assert not (harness.tmp / "digests" / "pg17.json").exists()


def test_a_failed_build_refuses_on_its_status(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """The build's exit status is not masked by the metadata read."""
    harness.env["STUB_META"] = dumps({"containerimage.digest": AMD})
    harness.env["STUB_BUILD_RC"] = "1"
    code = launcher.ended(
        lambda: registry.main(
            [*oci_push(harness.tmp)], harness.env, origin=harness.origin
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert f"::error::registry: {'docker buildx build --file exited 1'}\n" in out
    assert not (harness.tmp / "digests" / "amd64").exists()


class Assemble(Harness):
    """assemble-oci-index.yml: the index, by digest, proven by the registry."""

    def __init__(self, request: pytest.FixtureRequest, tmp_path: Path) -> None:
        """Lay out both per-architecture digests, as the download leaves them."""
        super().__init__(request, tmp_path)
        self.digests = self.tmp / "digests"
        self.digests.mkdir()
        (self.digests / "amd64").write_text(AMD)
        (self.digests / "arm64").write_text(ARM)


@pytest.fixture
def assemble_state(request: pytest.FixtureRequest, tmp_path: Path) -> Assemble:
    """Give each row its own Assemble.

    Returns:
        The row's Assemble.

    """
    return Assemble(request, tmp_path)


def test_the_captured_index_goes_up_under_its_own_digest(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """The exact dry-run bytes less the newline, PUT by digest."""
    body = DRY_RUN.read_bytes()[:-1]
    index = "sha256:" + hashlib.sha256(body).hexdigest()
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    argv = assemble_state.argvs()
    assert argv[0] == ["buildx", "version"]
    assert argv[1][0] == "login"
    assert argv[2] == [
        "buildx",
        "imagetools",
        "create",
        "--dry-run",
        "--annotation",
        "index:org.opencontainers.image.version=1.2.3",
        "--annotation",
        "index:org.opencontainers.image.revision=0123456789abcdef",
        f"ghcr.io/some-owner/some-image@{AMD}",
        f"ghcr.io/some-owner/some-image@{ARM}",
    ]
    assert argv[3:] == [
        [
            "buildx",
            "imagetools",
            "inspect",
            f"ghcr.io/some-owner/some-image@{index}",
            "--format",
            "{{json .Manifest}}",
        ]
    ]
    token, put = Fake.log
    assert (
        token["path"]
        == "/token?scope=repository:some-owner/some-image:pull,push&service=ghcr.io"
    )
    basic = base64.b64encode(f"{ACTOR}:{ACTIONS_CREDENTIAL}".encode()).decode()
    assert token["headers"]["Authorization"] == f"Basic {basic}"
    assert put["path"] == f"/v2/some-owner/some-image/manifests/{index}"
    assert put["body"] == body
    assert put["headers"]["Content-Type"] == OCI_INDEX
    image = "ghcr.io/some-owner/some-image"
    images = [{"image": image, "tag": "1.2.3", "digest": index}]
    assert assemble_state.output.read_text() == (
        f"image={image}\n"
        f"digest={index}\n"
        f"registry-subjects=image {index.removeprefix('sha256:')}  {image}\n"
        f"images={json.dumps(images, separators=(',', ':'))}\n"
    )
    assert out == f"::notice::index {index}\n"


def test_the_images_output_keeps_a_tag_as_written(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """The `images` output is UTF-8 JSON, a tag's text unescaped, as jq wrote it."""
    code = launcher.ended(
        lambda: registry.main(
            [
                "assemble",
                "--digests",
                str(assemble_state.digests),
                "--tag",
                "1.2.3-größe",
            ],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    images = assemble_state.output.read_text().splitlines()[-1]
    assert '"tag":"1.2.3-größe"' in images


def test_a_missing_per_architecture_digest(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """Absent or malformed: refused before login, nothing pushed."""
    message = "a per-architecture digest is missing; refusing to tag a partial image"
    rows = [
        ("arm64", None),
        ("amd64", None),
        ("arm64", b""),
        ("arm64", b"sha256:" + b"b" * 63),
        ("arm64", b"sha256:" + b"B" * 64),
        ("arm64", ARM.encode() + b"\nextra"),
        # Only newlines are dropped, as `$(cat f)` dropped them.
        ("arm64", ARM.encode() + b" "),
        ("arm64", ARM.encode() + b"X"),
        # Not UTF-8, so no digest either.
        ("arm64", ARM.encode() + b"\xff"),
    ]
    for arch, content in rows:
        (assemble_state.digests / "amd64").write_text(AMD)
        (assemble_state.digests / "arm64").write_text(ARM)
        if content is None:
            (assemble_state.digests / arch).unlink()
        else:
            (assemble_state.digests / arch).write_bytes(content)
        Path(assemble_state.env["STUB_LOG"]).unlink(missing_ok=True)
        code = launcher.ended(
            lambda: registry.main(
                ["assemble", "--digests", str(assemble_state.digests), "--tag", "1"],
                assemble_state.env,
                origin=assemble_state.origin,
            )
        )
        out = "".join(capfd.readouterr())
        assert code == 1, out
        assert f"::error::registry: {message}\n" in out
        assert assemble_state.argvs() == [["buildx", "version"]]
        assert Fake.log == []


def test_a_trailing_newline_on_the_digest_file_is_read_as_cat_read_it(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """`$(cat f)` dropped trailing newlines; so does the helper."""
    (assemble_state.digests / "arm64").write_text(ARM + "\n")
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out


@pytest.mark.parametrize(
    "end",
    [pytest.param(-1, id="less its newline"), pytest.param(0, id="empty")],
)
def test_a_dry_run_not_ending_in_a_newline(
    assemble_state: Assemble, end: int, capfd: pytest.CaptureFixture[str]
) -> None:
    """No guessing at the manifest bytes; nothing PUT.

    A row cuts the captured dry run at `end`: its newline, or all of it.
    """
    assemble_state.dry_run(DRY_RUN.read_bytes()[:end])
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        "::error::registry: imagetools --dry-run output does not end"
        " in a newline;"
        " refusing to guess the manifest bytes\n"
    ) in out
    assert Fake.log == []


def test_a_media_type_that_is_not_an_oci_index(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """A Docker list has no annotations field: refused, nothing PUT."""
    captured = DRY_RUN.read_bytes()
    not_oci = "the assembled index is not an OCI image index"
    rows = [
        (
            captured.replace(OCI_INDEX.encode(), DOCKER_LIST.encode()),
            f"the assembled index is '{DOCKER_LIST}', not an OCI image index",
        ),
        (b'{"schemaVersion": 2}\n', f"{not_oci}: its mediaType is not a string"),
        (b"[]\n", f"{not_oci}: the index is not an object"),
        (b"not json\n", f"{not_oci}: Expecting value: line 1 column 1 (char 0)"),
    ]
    for data, message in rows:
        assemble_state.dry_run(data)
        code = launcher.ended(
            lambda: registry.main(
                [
                    "assemble",
                    "--digests",
                    str(assemble_state.digests),
                    "--tag",
                    "1.2.3",
                ],
                assemble_state.env,
                origin=assemble_state.origin,
            )
        )
        out = "".join(capfd.readouterr())
        assert code == 1, out
        assert f"::error::registry: {message}\n" in out
        assert Fake.log == []


def test_a_registry_answering_another_digest_for_the_index(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """The registry stored other bytes: refused, no outputs written."""
    Fake.rewrite = True
    body = DRY_RUN.read_bytes()[:-1]
    index = "sha256:" + hashlib.sha256(body).hexdigest()
    stored = body.replace(b'"schemaVersion": 2', b'"schemaVersion":2')
    answered = "sha256:" + hashlib.sha256(stored).hexdigest()
    assert answered != index
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        f"::error::registry: the registry answered {answered}"
        f" for the index pushed as {index}\n"
    ) in out
    assert not assemble_state.output.read_text()


@pytest.mark.parametrize(
    ("inspected", "why"),
    [
        ('{"mediaType": "x"}', "its digest is not a string"),
        ('{"digest": 1}', "its digest is not a string"),
        ("[]", "the manifest is not an object"),
        ("", "Expecting value: line 1 column 1 (char 0)"),
    ],
)
def test_a_registry_answering_no_digest(
    assemble_state: Assemble,
    inspected: str,
    why: str,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """An inspect that names no digest is refused with the reason."""
    assemble_state.env["STUB_INSPECT_OUT"] = inspected
    index = "sha256:" + hashlib.sha256(DRY_RUN.read_bytes()[:-1]).hexdigest()
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        "::error::registry: buildx read no digest for"
        f" ghcr.io/some-owner/some-image@{index}: {why}\n"
    ) in out
    assert not assemble_state.output.read_text()


def test_a_failed_put_names_the_request(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """No token issued: the PUT answers 401, refused with the URL."""
    Fake.token_body = b'{"token": "wrong"}'
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert re.search(
        r"::error::registry: PUT http://127\.0\.0\.1:\d+/v2/some-owner/some-image"
        r"/manifests/sha256:[0-9a-f]{64} answered 401\n",
        out,
    )


@pytest.mark.parametrize(
    ("body", "why"),
    [
        (b"{}", ": its token is not a string"),
        (b'{"token": 1}', ": its token is not a string"),
        (b"[]", ": the answer is not an object"),
        (b"html", ": Expecting value: line 1 column 1 (char 0)"),
    ],
)
def test_no_token_from_the_endpoint(
    assemble_state: Assemble, body: bytes, why: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """A token endpoint answering no token refuses before the PUT, with why."""
    Fake.token_body = body
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        "::error::registry: the token endpoint answered no token"
        f" for some-owner/some-image{why}\n"
    ) in out
    methods = [e["method"] for e in Fake.log]
    assert methods == ["GET"]


def test_an_empty_token_from_the_endpoint(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """An empty token is no credential: refused before the PUT."""
    Fake.token_body = b'{"token": ""}'
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        "::error::registry: the token endpoint answered an empty token"
        " for some-owner/some-image\n"
    ) in out
    methods = [e["method"] for e in Fake.log]
    assert methods == ["GET"]


def test_a_token_endpoint_that_refuses_names_the_request(
    assemble_state: Assemble, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 401 from the token endpoint is refused with its GET and URL."""
    Fake.token_status = 401
    code = launcher.ended(
        lambda: registry.main(
            ["assemble", "--digests", str(assemble_state.digests), "--tag", "1.2.3"],
            assemble_state.env,
            origin=assemble_state.origin,
        )
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        f"::error::registry: GET {assemble_state.origin}/token"
        "?scope=repository:some-owner/some-image:pull,push&service=ghcr.io"
        " answered 401\n"
    ) in out


def gated(tag: str = "1.2.3", digest: str | None = None, ctype: str = OCI_INDEX) -> str:
    """Put one manifest in the fake and name it the way attach hands it on.

    Returns:
        tag-images.yml's `images` input for it.

    """
    body = DRY_RUN.read_bytes()[:-1]
    real = "sha256:" + hashlib.sha256(body).hexdigest()
    Fake.manifests["some-owner/some-image", real] = (body, ctype)
    return dumps([
        {
            "image": "ghcr.io/some-owner/some-image",
            "tag": tag,
            "digest": digest or real,
            "extra": "ignored",
        }
    ])


def gated_entry(images: str) -> dict[str, object]:
    """Read the first entry of an `images` input.

    Returns:
        Its object, as tag-images.yml's input carries it.

    """
    entries = decoded.as_array(decoded.load_json(images.encode()), "images")
    return decoded.as_object(entries[0], "an image")


class Tag(Harness):
    """tag-images.yml: the gated bytes under each tag, proven by a read."""


@pytest.fixture
def tag_state(request: pytest.FixtureRequest, tmp_path: Path) -> Tag:
    """Give each row its own Tag.

    Returns:
        The row's Tag.

    """
    return Tag(request, tmp_path)


def test_the_gated_bytes_go_up_under_the_tag(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """GET by digest, PUT the same bytes and type to the tag."""
    images = gated()
    digest = decoded.as_str(gated_entry(images)["digest"], "digest")
    tag_state.env["UNTRUSTED_IMAGES"] = images
    code = launcher.ended(
        lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    token, get, put = Fake.log
    assert token["path"].startswith("/token?")
    assert get["path"] == f"/v2/some-owner/some-image/manifests/{digest}"
    assert get["headers"]["Accept"] == f"{OCI_INDEX}, {DOCKER_LIST}"
    assert put["path"] == "/v2/some-owner/some-image/manifests/1.2.3"
    assert put["body"] == DRY_RUN.read_bytes()[:-1]
    assert put["headers"]["Content-Type"] == OCI_INDEX
    assert out == f"::notice::ghcr.io/some-owner/some-image:1.2.3 -> {digest}\n"


def test_a_manifest_served_with_no_type_goes_up_with_none(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """The type round-trips as it came: absent on the GET, empty on the PUT."""
    tag_state.env["UNTRUSTED_IMAGES"] = gated(ctype="")
    code = launcher.ended(
        lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 0, out
    _token, get, put = Fake.log
    assert "Content-Type" not in get["headers"]
    assert not put["headers"]["Content-Type"]


def test_input_that_is_not_an_array_of_triples(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """The whole input is refused before any request, with the reason."""
    entry = {"image": "ghcr.io/a/b", "tag": "1", "digest": AMD}
    rows = [
        ("not json", "Expecting value: line 1 column 1 (char 0)"),
        ("{}", "the input is not a list"),
        (dumps(entry), "the input is not a list"),
        (dumps([entry, 1]), "an entry is not an object"),
        (dumps([{**entry, "image": 1}]), "its image is not a string"),
        (dumps([{**entry, "digest": None}]), "its digest is not a string"),
        (dumps([{"image": "ghcr.io/a/b", "tag": "1"}]), "its digest is not a string"),
        (dumps([{**entry, "tag": 1}]), "its tag is not a string"),
        # #1556: nested past the parser's depth, a RecursionError before.
        ("[" * 100_000, "nested deeper than 512 levels"),
    ]
    for images, why in rows:
        tag_state.env["UNTRUSTED_IMAGES"] = images
        code = launcher.ended(
            lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
        )
        out = "".join(capfd.readouterr())
        assert code == 1, out
        assert f"::error::registry: UNTRUSTED_IMAGES could not be read: {why}\n" in out
        assert Fake.log == []


def test_input_that_names_no_image(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """An empty array tags nothing, and is refused for it."""
    tag_state.env["UNTRUSTED_IMAGES"] = "[]"
    code = launcher.ended(
        lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert "::error::registry: UNTRUSTED_IMAGES names no image\n" in out
    assert Fake.log == []


def test_field_whitelists(tag_state: Tag, capfd: pytest.CaptureFixture[str]) -> None:
    """Each field's whitelist, each message; nothing is requested."""
    ok = {"image": "ghcr.io/a/b", "tag": "1.2.3", "digest": AMD}
    rows = [
        ({"image": "docker.io/a/b"}, "not a lowercase ghcr.io reference"),
        ({"image": "ghcr.io/A/b"}, "not a lowercase ghcr.io reference"),
        ({"image": "ghcr.io/"}, "not a lowercase ghcr.io reference"),
        ({"image": "ghcr.io/a/b:1"}, "not a lowercase ghcr.io reference"),
        ({"image": "ghcr.io/a/b\n"}, "not a lowercase ghcr.io reference"),
        ({"tag": ""}, "implausible tag"),
        ({"tag": "1 2"}, "implausible tag"),
        ({"tag": "a/b"}, "implausible tag"),
        ({"tag": "a:b"}, "implausible tag"),
        (
            {"digest": "sha256:" + "A" * 64},
            "digest is not sha256:<64 lowercase hex>",
        ),
        (
            {"digest": "sha512:" + "a" * 64},
            "digest is not sha256:<64 lowercase hex>",
        ),
        ({"digest": AMD + "a"}, "digest is not sha256:<64 lowercase hex>"),
    ]
    for change, message in rows:
        tag_state.env["UNTRUSTED_IMAGES"] = dumps([{**ok, **change}])
        code = launcher.ended(
            lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
        )
        out = "".join(capfd.readouterr())
        assert code == 1, out
        assert f"::error::registry: {message}\n" in out
        assert Fake.log == []


def test_a_bad_later_entry_refuses_before_the_first_is_tagged(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """Validation is whole-input: no tag lands from a refused input."""
    first = gated_entry(gated())
    bad = {**first, "tag": "1 2"}
    tag_state.env["UNTRUSTED_IMAGES"] = dumps([first, bad])
    code = launcher.ended(
        lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert f"::error::registry: {'implausible tag'}\n" in out
    assert Fake.log == []


def test_a_tag_that_resolves_to_another_digest(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """The registry stored other bytes under the tag: refused."""
    images = gated()
    digest = decoded.as_str(gated_entry(images)["digest"], "digest")
    Fake.rewrite = True
    stored = DRY_RUN.read_bytes()[:-1].replace(
        b'"schemaVersion": 2', b'"schemaVersion":2'
    )
    resolved = "sha256:" + hashlib.sha256(stored).hexdigest()
    tag_state.env["UNTRUSTED_IMAGES"] = images
    code = launcher.ended(
        lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert (
        f"::error::registry: ghcr.io/some-owner/some-image:1.2.3 resolves to"
        f" {resolved},"
        f" gated {digest}\n"
    ) in out
    assert "::notice::" not in out


def test_a_digest_the_registry_does_not_hold(
    tag_state: Tag, capfd: pytest.CaptureFixture[str]
) -> None:
    """A 404 on the GET refuses with the request, nothing PUT."""
    tag_state.env["UNTRUSTED_IMAGES"] = gated(digest=ARM)
    code = launcher.ended(
        lambda: registry.main(["tag"], tag_state.env, origin=tag_state.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert re.search(
        rf"::error::registry: GET http://\S+/manifests/{ARM} answered 404\n", out
    )
    methods = [e["method"] for e in Fake.log]
    assert methods == ["GET", "GET"]


def test_registry_url_in_the_environment_changes_nothing(
    harness: Harness, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """A GITHUB_ENV write cannot send the token elsewhere (#1382 review).

    The production entry (no `origin`, no `env`: the process's own) is
    run with `REGISTRY_URL` set to another host; `urlopen` is replaced,
    so nothing leaves the machine, and the one request it is asked for
    goes to ghcr.io, waiting at most a minute for its answer.
    """
    for name, value in harness.env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("REGISTRY_URL", "https://attacker.example")
    monkeypatch.setenv(
        "UNTRUSTED_IMAGES",
        dumps([{"image": "ghcr.io/a/b", "tag": "1.2.3", "digest": AMD}]),
    )
    opened: list[tuple[str, float]] = []

    def refuse(
        opener: urllib.request.OpenerDirector,
        req: urllib.request.Request,
        *,
        timeout: float,
    ) -> None:
        del opener
        opened.append((req.full_url, timeout))
        reason = "no network in this row"
        raise urllib.error.URLError(reason)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", refuse)
    code = launcher.ended(lambda: registry.main(["tag"]))
    out = "".join(capfd.readouterr())
    assert code == 1, out
    url = "https://ghcr.io/token?scope=repository:a/b:pull,push&service=ghcr.io"
    assert opened == [(url, 60)]
    assert out == f"::error::registry: GET {url}: no network in this row\n"


@pytest.mark.usefixtures("harness")
def test_an_answer_that_is_not_a_response_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What answered is not an HTTP response: refused by name (#1682)."""
    url = "https://ghcr.io/v2/a/b/manifests/1"
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", support.answers_none)
    with pytest.raises(findings.RefusedError) as caught:
        registry.Registry.request("GET", url, {})
    assert (
        str(caught.value),
        caught.value.subject,
        caught.value.status,
        caught.value.annotate,
    ) == (f"{url} answered NoneType, not an HTTP response", "", 1, True)


@pytest.mark.parametrize(
    ("path", "why"),
    [
        ("hangup", "Remote end closed connection without response"),
        ("cut", "IncompleteRead(2 bytes read, 1 more expected)"),
    ],
)
def test_a_connection_that_drops_names_the_request(path: str, why: str) -> None:
    """Closed unanswered, or partway through the body: refused by name (#2803)."""
    with dropping_host.serving() as origin:
        url = f"{origin}/{path}"
        with pytest.raises(findings.RefusedError) as caught:
            registry.Registry.request("GET", url, {})
    assert (
        str(caught.value),
        caught.value.subject,
        caught.value.status,
        caught.value.annotate,
    ) == (f"GET {url}: {why}", "", 1, True)


def test_an_unset_input_is_named(
    harness: Harness, capfd: pytest.CaptureFixture[str]
) -> None:
    """No UNTRUSTED_IMAGES: the variable is named, exit 1."""
    code = launcher.ended(
        lambda: registry.main(["tag"], harness.env, origin=harness.origin)
    )
    out = "".join(capfd.readouterr())
    assert code == 1, out
    assert out == "::error::registry: UNTRUSTED_IMAGES must be set\n"


def test_an_input_stated_blank_is_blank() -> None:
    """A name the step states empty is its value, not a refusal (#2909)."""
    assert not registry.Registry({"FACTS": ""}).need("FACTS")


HELP = {
    "": (
        "usage: belt registry [-h] {push,assemble,tag} ...\n"
        "\n"
        "Push, assemble and tag release images on the registry, by digest.\n"
        "\n"
        "positional arguments:\n"
        "  {push,assemble,tag}\n"
        "    push               build and push by digest, untagged\n"
        "    assemble           assemble and push the index by digest\n"
        "    tag                tag each gated digest (UNTRUSTED_IMAGES)\n"
        "\n"
        "options:\n"
        "  -h, --help           show this help message and exit\n"
    ),
    "push": (
        "usage: belt registry push [-h] --image IMAGE --file FILE"
        " --context CONTEXT --digests DIGESTS"
        " [--metadata-file METADATA_FILE] (--arch ARCH | --pg PG)"
        " [--platform PLATFORM] [--tag TAG]\n"
        "\n"
        "options:\n"
        "  -h, --help            show this help message and exit\n"
        "  --image IMAGE         fully-qualified, lowercase\n"
        "  --file FILE           the Dockerfile\n"
        "  --context CONTEXT     the build context\n"
        "  --digests DIGESTS     directory for the record\n"
        "  --metadata-file METADATA_FILE\n"
        "                        where buildx writes its metadata; by default"
        " a private temporary directory's, made for the run\n"
        "  --arch ARCH           one native per-architecture image\n"
        "  --pg PG               a pgrx artifact index for this major\n"
        "  --platform PLATFORM   buildx platforms (with --pg)\n"
        "  --tag TAG             the tag name the record carries (with --pg)\n"
    ),
    "assemble": (
        "usage: belt registry assemble [-h] --digests DIGESTS --tag TAG\n"
        "\n"
        "options:\n"
        "  -h, --help         show this help message and exit\n"
        "  --digests DIGESTS  per-architecture digests\n"
        "  --tag TAG          the version the index is for\n"
    ),
    "tag": (
        "usage: belt registry tag [-h]\n"
        "\n"
        "options:\n"
        "  -h, --help  show this help message and exit\n"
    ),
}


@pytest.mark.parametrize("command", list(HELP))
def test_the_help_names_each_operation_and_its_flags(
    command: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`--help` says what each operation does and which flags it needs."""
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as stopped:
        registry.main([command, "--help"] if command else ["--help"], {})
    assert stopped.value.code == 0
    assert capsys.readouterr().out == HELP[command]


def test_an_operation_is_required(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No operation named: a usage error, nothing run."""
    monkeypatch.setenv("PYTHON_COLORS", "0")
    with pytest.raises(SystemExit) as stopped:
        launcher.ended(lambda: registry.main([], {}))
    assert stopped.value.code == support.USAGE
    assert capsys.readouterr().err == (
        "usage: belt registry [-h] {push,assemble,tag} ...\n"
        "belt registry: error: the following arguments are required: command\n"
    )


def test_the_record_directory_is_made_in_a_parent_that_exists(
    harness: Harness,
) -> None:
    """Both callers name `/tmp/digests`: one level, in a parent that exists.

    A missing parent is no caller's shape, so mkdir's own refusal stands
    and no digest is recorded.
    """
    harness.env["STUB_META"] = dumps({"containerimage.digest": AMD})
    argv = oci_push(harness.tmp)
    at = argv.index("--digests")
    argv[at + 1] = str(harness.tmp / "absent" / "digests")
    with pytest.raises(FileNotFoundError):
        launcher.ended(lambda: registry.main(argv, harness.env, origin=harness.origin))
    assert not (harness.tmp / "absent").exists()
