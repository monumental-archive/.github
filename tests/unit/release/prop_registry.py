"""registry.py's readers of image facts and metadata, on any input.

The properties of `test_registry.py`'s fixed rows (#1556):

- T: `parse_images` reads back exactly the (image, tag, digest)
  triples `assemble` renders into its `images` output, in order,
  whatever extra keys ride along.
- T: `index_bytes` takes back exactly the manifest `imagetools
  create --dry-run` printed, its one trailing newline dropped, so the
  digest is a function of the manifest's bytes alone.
- V: `read_arch_digests` answers in the order it is asked, whichever
  order the per-architecture files were written in.
- R: on any text, `parse_images` and `facts_pairs` answer or refuse by
  name (`findings.RefusedError`); on any bytes, so does `index_bytes`. None of
  them dies with anything else — including on JSON nested deeper than
  the parser recurses, the shape an untrusted input can take.
- R: so do `buildx_floor` on any version line, `read_metadata_digest` on
  any metadata file, `resolve` on anything buildx prints, `token` on
  anything the endpoint sends, and `docker` at any status.
- V: `push`, `assemble` and `tag`, run whole against a registry that may
  answer anything at one place, end 0 only where the digest recorded or
  tagged is the one pushed; an index goes up under its own digest and
  never under a tag, and a tag takes the gated bytes and their type.

Run by `test:python-properties` under the belt's Hypothesis profile;
the ordinary suite (`mise run test`) never imports this file.
"""

import hashlib
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from belt import findings
from belt.release import registry
from tests.support import hosting, prop_http
from tests.support.answering import Answer, Call, answering
from tests.support.outcome import outcome
from tests.support.prop_json import JSON

if TYPE_CHECKING:
    import random

IMAGE = st.from_regex(r"ghcr\.io/[a-z0-9._/-]{1,24}", fullmatch=True)
TAG = st.from_regex(r"[A-Za-z0-9._-]{1,16}", fullmatch=True)
DIGEST = st.from_regex(r"sha256:[0-9a-f]{64}", fullmatch=True)


def unnamed(key: str) -> bool:
    """Say whether a key is none of the three an entry is read for.

    Returns:
        True for a key the reader steps over.

    """
    return key not in {"image", "tag", "digest"}


def dumped(value: object) -> str:
    """Write a value as JSON text.

    Returns:
        The text.

    """
    return json.dumps(value)


def dumped_line(value: object) -> bytes:
    """Write a value as a dry run prints it: JSON and a newline.

    Returns:
        The bytes.

    """
    return json.dumps(value).encode() + b"\n"


EXTRA: st.SearchStrategy[dict[str, object]] = st.dictionaries(
    st.text(max_size=8).filter(unnamed),
    JSON,
    max_size=2,
)
NO_DIGIT = st.characters(codec="ascii", exclude_characters="0123456789\n")
# Text near a digest that is not one.
NO_DIGEST = st.sampled_from(["", "sha256:", f"sha256:{'A' * 64}", f"sha512:{'a' * 64}"])
# An entry whose fields are each on its whitelist or near it.
ENTRY: st.SearchStrategy[object] = st.fixed_dictionaries({
    "image": IMAGE | st.sampled_from(["ghcr.io/O/r", "docker.io/o/r", ""]),
    "tag": TAG | st.sampled_from(["", "a b", "a\n"]),
    "digest": DIGEST | NO_DIGEST,
})
# Deeper than the parser recurses: an untrusted input may say this.
DEEP = "[" * 100_000


# T: the images output, read back, is the images written.
@given(st.lists(st.tuples(IMAGE, TAG, DIGEST, EXTRA), min_size=1, max_size=4))
def test_parse_images_reads_back(
    entries: list[tuple[str, str, str, dict[str, object]]],
) -> None:
    """Rendered as assemble renders it, read back whole."""
    docs: list[dict[str, object]] = [
        {**x, "image": i, "tag": t, "digest": d} for i, t, d, x in entries
    ]
    raw = json.dumps(docs, separators=(",", ":"), ensure_ascii=False)
    assert registry.parse_images(raw) == [(i, t, d) for i, t, d, _ in entries]


# T: the manifest bytes are the dry run's, less its newline.
@given(st.dictionaries(st.text(max_size=6), JSON, max_size=3))
def test_index_bytes_takes_the_manifest_back(rest: dict[str, object]) -> None:
    """Body and digest follow the printed bytes, nothing else."""
    doc: dict[str, object] = {**rest, "mediaType": registry.OCI_INDEX}
    manifest = json.dumps(doc).encode()
    body = registry.index_bytes(manifest + b"\n")
    assert body == manifest
    assert hashlib.sha256(body).hexdigest() == hashlib.sha256(manifest).hexdigest()


# V: the digests come back in the order asked, not the order written.
@given(
    st.dictionaries(
        st.from_regex(r"[a-z0-9]{1,8}", fullmatch=True),
        DIGEST,
        min_size=1,
        max_size=4,
    ),
    st.randoms(),
)
def test_asked_order(digests: dict[str, str], shuffle: random.Random) -> None:
    """Files written in any order read back in the asked order."""
    written = list(digests)
    shuffle.shuffle(written)
    asked = list(digests)
    shuffle.shuffle(asked)
    with tempfile.TemporaryDirectory() as tmp:
        for arch in written:
            (Path(tmp) / arch).write_text(digests[arch] + "\n")
        got = registry.read_arch_digests(Path(tmp), asked)
    assert got == [digests[a] for a in asked]


# R: the readers answer, or refuse by name, on anything.
@given(st.lists(ENTRY, max_size=2).map(dumped) | JSON.map(dumped) | st.text())
@example(DEEP)
def test_parse_images(raw: str) -> None:
    """Triples on their whitelists, or the step's own refusal."""
    got = outcome(lambda: registry.parse_images(raw))
    if isinstance(got, findings.RefusedError):
        return
    assert got
    for image, tag, digest in got:
        assert registry.IMAGE_REF.fullmatch(image)
        assert registry.TAG.fullmatch(tag)
        assert registry.DIGEST.fullmatch(digest)


@given(JSON.map(dumped) | st.text())
@example(DEEP)
def test_facts_pairs(facts: str) -> None:
    """Pairs, or the step's own refusal."""
    got = outcome(lambda: registry.facts_pairs(facts))
    assert isinstance(got, findings.RefusedError | list)


@given(st.binary() | JSON.map(dumped_line))
@example(DEEP.encode() + b"\n")
def test_index_bytes(dry_run: bytes) -> None:
    """A manifest, or the step's own refusal."""
    got = outcome(lambda: registry.index_bytes(dry_run))
    assert isinstance(got, findings.RefusedError | bytes)


ENV = {"GITHUB_ACTOR": "bot", "GH_TOKEN": "actions-secret"}


def shaped(key: str, values: st.SearchStrategy[object]) -> st.SearchStrategy[bytes]:
    """Draw a document that should hold one of these values under `key`.

    Returns:
        Its bytes, which may be of another shape, or no JSON.

    """
    held: st.SearchStrategy[object] = st.fixed_dictionaries({key: values | JSON})
    return (held | JSON).map(dumped).map(str.encode) | st.binary(max_size=12)


# R: the version line, and the metadata of a push.
@given(
    st.tuples(st.integers(0, 2), st.integers(0, 40), st.integers(0, 9)),
    st.text(NO_DIGIT, max_size=8),
    st.text(max_size=8),
)
def test_the_floor_reads_the_first_line_s_release(
    have: tuple[int, int, int], before: str, after: str
) -> None:
    """Refused exactly below 0.12, whatever follows the first line."""
    release = ".".join(map(str, have))
    line = f"{before} v{release} "
    got = outcome(lambda: registry.buildx_floor(f"{line}\n{after}"))
    if isinstance(got, findings.RefusedError):
        assert have[:2] < registry.BUILDX_FLOOR
        assert str(got).startswith(f"buildx {have[0]}.{have[1]} < 0.12")
        return
    assert have[:2] >= registry.BUILDX_FLOOR


@given(st.text())
def test_any_version_line_is_read_or_refused(text: str) -> None:
    """No release in the first line is below any floor."""
    outcome(lambda: registry.buildx_floor(text))


@given(st.none() | shaped("containerimage.digest", DIGEST | NO_DIGEST))
def test_the_pushed_digest_is_one_or_refused(metadata: bytes | None) -> None:
    """A digest whole, or the refusal that says what the step lost."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "meta.json"
        if metadata is not None:
            path.write_bytes(metadata)
        digest = outcome(lambda: registry.read_metadata_digest(path, "no digest"))
        if isinstance(digest, findings.RefusedError):
            assert str(digest).startswith("no digest: ")
            return
    assert registry.DIGEST.fullmatch(digest)
    assert digest.encode() in (metadata or b"")


# R: the registry's two answers, and docker's.
@given(prop_http.answers(shaped("token", st.sampled_from(["t", "", "a\nb", "\u0100"]))))
def test_a_token_or_a_refusal(said: bytes) -> None:
    """The Actions token goes to the endpoint, and into no message."""
    reg = registry.Registry(ENV)
    with hosting.hosting(lambda _asked: said) as asked:
        token = outcome(lambda: reg.token("o/r"))
        if isinstance(token, findings.RefusedError):
            assert ENV["GH_TOKEN"] not in str(token)
        else:
            assert token
    assert asked[0].origin == "https://ghcr.io:443"
    assert asked[0].target == "/token?scope=repository:o/r:pull,push&service=ghcr.io"


@given(st.sampled_from([0, 0, 0, 1]), shaped("digest", DIGEST))
def test_a_reference_resolves_or_is_refused(status: int, said: bytes) -> None:
    """Buildx's own status, or its answer's digest."""
    reg = registry.Registry(ENV)
    with answering(lambda _call: Answer(status, said)):
        digest = outcome(lambda: reg.resolve("ghcr.io/o/r:1"))
        if isinstance(digest, findings.RefusedError):
            assert digest.annotate
            if status:
                assert (
                    str(digest) == f"docker buildx imagetools inspect exited {status}"
                )
            return
    assert not status
    assert isinstance(digest, str)


@given(
    st.dictionaries(
        st.from_regex(r"[a-z-]{1,8}", fullmatch=True),
        st.text(st.characters(codec="utf-8", exclude_characters="\n"), max_size=8),
        max_size=4,
    )
)
def test_outputs_are_appended_a_line_each(outputs: dict[str, str]) -> None:
    """After what an earlier step wrote, in the order given."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "output"
        path.write_text("before=1\n")
        registry.write_outputs(str(path), outputs)
        got = path.read_bytes().decode().split("\n")
    assert got == ["before=1", *(f"{k}={v}" for k, v in outputs.items()), ""]


# The places one run asks something of the registry or of docker.
PLACES = ("version", "login", "build", "create", "inspect", "token", "get", "put")
MANIFEST = dumped({"schemaVersion": 2, "mediaType": registry.OCI_INDEX}).encode()
PUSHED = f"sha256:{hashlib.sha256(MANIFEST).hexdigest()}"


class Wrong(NamedTuple):
    """The one place that answers something else, and what it says."""

    place: str
    status: int
    out: bytes
    wire: bytes


WRONG = st.none() | st.builds(
    Wrong,
    st.sampled_from(PLACES),
    st.sampled_from([0, 0, 1, 125]),
    shaped("digest", DIGEST) | shaped("containerimage.digest", DIGEST),
    prop_http.answers(shaped("token", st.sampled_from(["t", "a\nb", "\u0100"]))),
)


class Site:
    """A registry and the docker that talks to it, one place of them wrong."""

    def __init__(self, wrong: Wrong | None) -> None:
        """Hold the gated manifest, by its digest."""
        self.wrong = wrong
        self.stored = {PUSHED: (MANIFEST, registry.OCI_INDEX)}

    def docker(self, call: Call) -> Answer:
        """Answer one docker command.

        Returns:
            How it ends; a build leaves its metadata.

        """
        place = next((p for p in PLACES if p in call.argv[1:4]), "create")
        ref = call.argv[4].removeprefix("ghcr.io/o/r")[1:] if place == "inspect" else ""
        body, _ = self.stored.get(ref, (b"", ""))
        digest = f"sha256:{hashlib.sha256(body).hexdigest()}"
        said = {
            "version": b"github.com/docker/buildx v0.36.0 abc\n",
            "login": b"",
            "create": MANIFEST + b"\n",
            "inspect": dumped({"digest": digest}).encode(),
            "build": dumped({"containerimage.digest": PUSHED}).encode(),
        }
        status, out = 0, said[place]
        if self.wrong is not None and self.wrong.place == place:
            status, out = self.wrong.status, self.wrong.out
        if place == "build":
            Path(call.after("--metadata-file")).write_bytes(out)
        return Answer(status, out)

    def host(self, asked: hosting.Asked) -> bytes:
        """Answer one request of the registry's.

        Returns:
            The bytes sent.

        """
        token = asked.target.startswith("/token?")
        place = "token" if token else asked.method.lower()
        if self.wrong is not None and self.wrong.place == place:
            return self.wrong.wire
        if token:
            return hosting.respond(200, b'{"token": "t"}')
        reference = asked.target.rpartition("/")[2]
        if place == "put":
            kind = asked.headers.get("content-type", "")
            self.stored[reference] = (asked.body, kind)
            return hosting.respond(201)
        if reference not in self.stored:
            return hosting.respond(404)
        body, kind = self.stored[reference]
        return hosting.respond(200, body, {"Content-Type": kind})


def ran(
    argv: list[str], wrong: Wrong | None, **env: str
) -> tuple[int | None, list[hosting.Asked], dict[str, bytes]]:
    """Run one operation in a directory of its own.

    Returns:
        Its status, None where it was refused; what the registry was
        asked; and each file it left.

    """
    site = Site(wrong)
    with (
        tempfile.TemporaryDirectory() as tmp,
        pytest.MonkeyPatch.context() as patched,
        hosting.hosting(site.host) as asked,
        answering(site.docker, **ENV, **env, GITHUB_OUTPUT=f"{tmp}/output"),
    ):
        patched.chdir(tmp)
        for arch in ("amd64", "arm64"):
            (Path(tmp) / arch).write_text(PUSHED)
        got = outcome(lambda: registry.main(argv))
        held = {p.name: p.read_bytes() for p in Path(tmp).rglob("*") if p.is_file()}
    return None if isinstance(got, findings.RefusedError) else got, asked, held


FACTS = st.dictionaries(st.sampled_from(["a", "b"]), st.text(max_size=4), max_size=2)


@given(st.sampled_from([[], ["--tag", ""]]), st.from_regex(r"[0-9]{2}", fullmatch=True))
def test_a_pgrx_push_needs_its_tag(tag: list[str], major: str) -> None:
    """A usage error, before docker or the registry is asked."""
    argv = ["push", "--image", "i", "--file", "f", "--context", "."]
    argv += ["--digests", "d", "--pg", major, *tag]
    with (
        answering(lambda _call: Answer()) as tools,
        pytest.raises(SystemExit, match=r"^2$"),
    ):
        registry.main(argv)
    assert not tools.calls


# V: what one run pushes is what it says it pushed.
@given(FACTS.map(dumped), WRONG, st.sampled_from(["--arch", "--pg"]))
@example(dumped({"a": "x\0"}), None, "--arch")
def test_a_push_records_the_digest_pushed(
    facts: str, wrong: Wrong | None, mode: str
) -> None:
    """No record where the build or its metadata is not one."""
    argv = ["push", "--image", "ghcr.io/o/r", "--file", "f", "--context", "."]
    argv += ["--digests", "d", "--tag", "1", mode, "17"]
    status, _, held = ran(argv, wrong, FACTS=facts)
    record = held.get("17" if mode == "--arch" else "pg17.json")
    assert (record is None) == (status is None)
    if wrong is None:
        assert (status is None) == ("\\u0000" in facts)
    if record is not None:
        digest = registry.DIGEST.search(record.decode())
        assert digest is not None
        if wrong is None or wrong.place != "build":
            assert digest[0] == PUSHED


@given(FACTS.map(dumped), WRONG)
def test_an_index_goes_up_under_its_own_digest(facts: str, wrong: Wrong | None) -> None:
    """Every PUT names the digest of its bytes, and never a tag."""
    argv = ["assemble", "--digests", ".", "--tag", "1.0.0"]
    status, asked, held = ran(argv, wrong, FACTS=facts, GITHUB_REPOSITORY="O/R")
    for one in asked:
        if one.method == "PUT":
            digest = hashlib.sha256(one.body).hexdigest()
            assert one.target == f"/v2/o/r/manifests/sha256:{digest}"
            assert one.headers["content-type"] == registry.OCI_INDEX
    assert ("output" in held) == (status == 0)
    if wrong is None:
        assert (status is None) == ("\\u0000" in facts)
    if status == 0:
        assert f"digest={PUSHED}\n" in held["output"].decode()


@given(st.lists(TAG, min_size=1, max_size=2, unique=True), WRONG)
def test_a_tag_takes_the_gated_bytes(tags: list[str], wrong: Wrong | None) -> None:
    """Each tag holds the manifest, or the run is refused."""
    images = dumped([
        {"image": "ghcr.io/o/r", "tag": t, "digest": PUSHED} for t in tags
    ])
    status, asked, _ = ran(["tag"], wrong, UNTRUSTED_IMAGES=images)
    puts = {one.target.rpartition("/")[2]: one for one in asked if one.method == "PUT"}
    if wrong is None:
        assert status == 0
    if status == 0:
        assert list(puts) == tags
        if wrong is None or wrong.place not in {"get", "put"}:
            assert {one.body for one in puts.values()} == {MANIFEST}
            kinds = {one.headers["content-type"] for one in puts.values()}
            assert kinds == {registry.OCI_INDEX}
