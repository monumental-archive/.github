"""Push, assemble and tag release images on the registry, by digest.

One helper for the registry plumbing four workflows wrote out in bash
(#1382): the buildx floor, labels and index annotations from the image
facts, a push by digest, the index's assembly and upload, and tagging a
gated digest. Each operation is a function here and a subcommand below;
`tests/unit/release/test_registry.py` runs them against a stub `docker` and a
local fake registry.

- `push` (build-oci-image.yml, one leg per architecture; and
  build-pgrx-images.yml, one leg per Postgres major, both platforms in
  one build) builds and pushes untagged, then records the digest.
- `assemble` (assemble-oci-index.yml) folds the per-architecture
  digests into one OCI index and PUTs it under its own digest.
- `tag` (tag-images.yml) puts the gated manifest bytes under each tag.

INPUTS. From the environment, as the steps set them: `GH_TOKEN` (sent
to `docker login` on stdin and to the token endpoint in a Basic
Authorization header, never in a URL, never printed), `GITHUB_ACTOR`,
`GITHUB_REPOSITORY`, `GITHUB_OUTPUT`, `FACTS` (the resolved facts map),
`UNTRUSTED_IMAGES` (tag's input). Image names come from the workflow:
no organisation or repository is named here.

The registry's HTTP origin is never read from the environment: an
earlier step that can write GITHUB_ENV would otherwise send the
`packages: write` token to a host of its choosing. `main` takes it as
a keyword argument, fixed to `ORIGIN` on the production path; only the
tests pass their fake's.

stdlib only (`urllib`, `json`, `hashlib`); `docker buildx` is called as
a subprocess.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from belt import (
    decoded,
    findings,
    inputs,
    typed_std,
    version_order,
    workflow_command,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# The one registry the org publishes images to. A host, not an owner:
# every name under it comes from the calling workflow.
REGISTRY = "ghcr.io"
ORIGIN = f"https://{REGISTRY}"

# imagetools create silently ignored --annotation before buildx 0.12
# (docker/buildx#1965), and so did a build's index: annotations.
BUILDX_FLOOR = ("0", "12")

OCI_INDEX = "application/vnd.oci.image.index.v1+json"
INDEX_ACCEPT = f"{OCI_INDEX}, application/vnd.docker.distribution.manifest.list.v2+json"

DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE_REF = re.compile(r"ghcr\.io/[a-z0-9._/-]+")
TAG = re.compile(r"[A-Za-z0-9._-]+")

# The determinism set (#118), measured in the lab's first full-width gate
# run. --provenance=false and --sbom=false: buildx otherwise embeds a
# per-build attestation manifest carrying wall-clock metadata, so two
# identical builds NEVER share a digest; the org's provenance is its own
# signed evidence, never the embedded blob. rewrite-timestamp=true clamps
# layer mtimes to SOURCE_DATE_EPOCH (inherited from the step's env).
#
# push-by-digest: no tag. A tag would make an unproven image pullable by
# name before the repro gate has compared it (tag-images.yml applies the
# tags afterwards, #1280).
#
# oci-mediatypes=true is load-bearing: the exporter default is false, a
# Docker-mediatype manifest makes imagetools create assemble a Docker
# manifest list, and that format has no annotations field, so buildx
# drops index annotations SILENTLY (docker/buildx#1965). The downstream
# assert proves the published index is OCI because this failure looks
# exactly like success.
DETERMINISM = ["--provenance=false", "--sbom=false"]
OUTPUT = (
    "type=image,name={image},push-by-digest=true,name-canonical=true,"
    "push=true,oci-mediatypes=true,rewrite-timestamp=true"
)


class Args(argparse.Namespace):
    """The flags every subcommand's parser may set, typed as parsed."""

    command: str
    image: str
    file: str
    context: str
    digests: str
    metadata_file: str | None
    arch: str | None
    pg: str | None
    platform: str | None
    tag: str | None
    run: Callable[[Registry, Args], int]


class Registry:
    """The registry's HTTP API and the `docker` that talks to it."""

    def __init__(self, env: Mapping[str, str] | None, origin: str = ORIGIN) -> None:
        """Take the step's env for credentials, None the process's own.

        The origin never comes from it.
        """
        self.env = env
        self.origin = origin

    def need(self, name: str) -> str:
        """Read one variable of the step's env; one not set is refused.

        Returns:
            Its value, which may be empty.

        """
        return inputs.stated(name, env=self.env, annotate=True)

    def run(
        self, *args: str, stdin: bytes | None, stdout: int | None
    ) -> subprocess.CompletedProcess[bytes]:
        """Run `docker` with the step's env; its stderr goes to the step's log.

        Returns:
            The finished command.

        Raises:
            findings.RefusedError: the command exited non-zero, or an
                argument is one no process can be given (a NUL in a fact).

        """
        try:
            done = subprocess.run(
                ["docker", *args], input=stdin, stdout=stdout, env=self.env
            )
        except ValueError as e:
            raise findings.RefusedError(
                f"docker {' '.join(args[:3])} cannot be started: {e}", annotate=True
            ) from None
        if done.returncode != 0:
            raise findings.RefusedError(
                f"docker {' '.join(args[:3])} exited {done.returncode}", annotate=True
            )
        return done

    def docker(self, *args: str, stdin: bytes | None = None) -> bytes:
        """Run `docker` for what it prints.

        Returns:
            What the command printed on stdout.

        """
        return self.run(*args, stdin=stdin, stdout=subprocess.PIPE).stdout

    def build(self, *args: str) -> None:
        """Run `docker buildx build`, its stdout in the step's log too."""
        self.run("buildx", "build", *args, stdin=None, stdout=None)

    def login(self) -> None:
        """Log `docker` in to the registry with the Actions token."""
        self.docker(
            "login",
            REGISTRY,
            "-u",
            self.need("GITHUB_ACTOR"),
            "--password-stdin",
            stdin=self.need("GH_TOKEN").encode(),
        )

    @staticmethod
    def request(
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None = None,
    ) -> tuple[bytes, str]:
        """Make one request; anything but 2xx refuses, as `curl -f` did.

        Returns:
            The body and the response's Content-Type, "" when it names none.

        Raises:
            findings.RefusedError: no answer, one that dropped before its end, one
                that is not 2xx, or one that is not an HTTP response.

        """
        try:
            req = typed_std.request(url, data=body, headers=headers, method=method)
            answer = typed_std.answered(req, timeout=60)
        except typed_std.NotAResponseError as e:
            raise findings.RefusedError(str(e), annotate=True) from None
        except typed_std.NoAnswerError as e:
            raise findings.RefusedError(
                f"{method} {url}: {e.reason}", annotate=True
            ) from None
        if not answer.ok:
            raise findings.RefusedError(
                f"{method} {url} answered {answer.status}", annotate=True
            )
        return answer.body, answer.content_type

    def token(self, name: str) -> str:
        """Exchange the Actions token for a pull+push token on one package.

        ghcr's token endpoint accepts the Actions token as the password
        for a pull+push scope on a package the job may write.

        Returns:
            The bearer token.

        Raises:
            findings.RefusedError: the endpoint answered no token.

        """
        basic = f"{self.need('GITHUB_ACTOR')}:{self.need('GH_TOKEN')}"
        credential = base64.b64encode(basic.encode()).decode()
        body, _ = self.request(
            "GET",
            f"{self.origin}/token?scope=repository:{name}:pull,push&service={REGISTRY}",
            {
                "Authorization": f"Basic {credential}",  # pragma: no mutate -- urllib sends a header's name in title case, whatever case it is given
            },
        )
        try:
            answer = decoded.as_object(decoded.load_json(body), "the answer")
            token = decoded.as_str(answer.get("token"), "its token")
        except decoded.UndecodableError as e:
            raise findings.RefusedError(
                f"the token endpoint answered no token for {name}: {e}", annotate=True
            ) from None
        if not token:
            raise findings.RefusedError(
                f"the token endpoint answered an empty token for {name}", annotate=True
            )
        return token

    def resolve(self, ref: str) -> str:
        """Ask the registry which digest a reference resolves to.

        Returns:
            The digest buildx reads back.

        Raises:
            findings.RefusedError: buildx read back no digest.

        """
        out = self.docker(
            "buildx", "imagetools", "inspect", ref, "--format", "{{json .Manifest}}"
        )
        try:
            manifest = decoded.as_object(decoded.load_json(out), "the manifest")
            digest = decoded.as_str(manifest.get("digest"), "its digest")
        except decoded.UndecodableError as e:
            raise findings.RefusedError(
                f"buildx read no digest for {ref}: {e}", annotate=True
            ) from None
        return digest


class Repository:
    """One package's manifests on the registry, under a token for it."""

    def __init__(self, reg: Registry, image: str) -> None:
        """Ask the registry for a pull+push token on a fully-qualified image."""
        self.reg = reg
        name = image.removeprefix(f"{REGISTRY}/")
        self.manifests = f"{reg.origin}/v2/{name}/manifests"
        self.authorised = {
            "Authorization": f"Bearer {reg.token(name)}",  # pragma: no mutate -- urllib sends a header's name in title case, whatever case it is given
        }

    def get(self, reference: str) -> tuple[bytes, str]:
        """Fetch a manifest by tag or digest, as an index or a list.

        Returns:
            Its bytes and their Content-Type.

        """
        return self.reg.request(
            "GET",
            f"{self.manifests}/{reference}",
            {
                **self.authorised,
                "Accept": INDEX_ACCEPT,  # pragma: no mutate -- urllib sends a header's name in title case, whatever case it is given
            },
        )

    def put(self, reference: str, body: bytes, ctype: str) -> None:
        """Store manifest bytes under a tag or digest, as their media type."""
        self.reg.request(
            "PUT",
            f"{self.manifests}/{reference}",
            {
                **self.authorised,
                "Content-Type": ctype,  # pragma: no mutate -- urllib sends a header's name in title case, whatever case it is given
            },
            body,
        )


def ordered(release: tuple[str, str]) -> list[tuple[int, str]]:
    """Read a major and a minor as what orders as their numbers.

    Returns:
        Each part, as `version_order.number` reads it.

    """
    return [version_order.number(part) for part in release]


def buildx_floor(version_output: str) -> None:
    """Refuse a buildx that would drop index annotations silently.

    `version_output` is `docker buildx version`, whose first line names
    the release (`github.com/docker/buildx v0.36.0 <commit>`).

    Raises:
        findings.RefusedError: buildx below the floor, or no version to read.

    """
    line = version_output.partition("\n")[0]
    found = re.search(r"([0-9]+)\.([0-9]+)\.[0-9]+", line)
    have = (
        (typed_std.required(found, 1), typed_std.required(found, 2)) if found else None
    )
    if have is None or ordered(have) < ordered(BUILDX_FLOOR):
        shown = ".".join(have) if have else "unknown"
        raise findings.RefusedError(
            f"buildx {shown} < {'.'.join(BUILDX_FLOOR)}: index annotations would be"
            " dropped silently",
            annotate=True,
        )


def facts_pairs(facts: str) -> list[str]:
    """Render the facts map as `key=value` pairs, in the map's order.

    The key set exists once, in the resolver: nothing here names a key.
    A value that is not a string is written as compact JSON, as jq's
    string interpolation wrote it. One map, rendered the same way at
    every surface: a label changes the config digest, so the
    per-architecture images and the index carry the same set.

    Returns:
        One `key=value` per fact.

    Raises:
        findings.RefusedError: the facts are not a JSON object, with the reason.

    """
    try:
        parsed = decoded.as_object(decoded.load_json(facts.encode()), "the map")
    except decoded.UndecodableError as e:
        raise findings.RefusedError(
            f"FACTS could not be read: {e}", annotate=True
        ) from None
    return [
        f"{k}={v if isinstance(v, str) else json.dumps(v, separators=(',', ':'))}"
        for k, v in parsed.items()
    ]


def label_flags(pairs: list[str]) -> list[str]:
    """Turn the facts into a build's config labels.

    Returns:
        `--label k=v` per fact.

    """
    return [arg for kv in pairs for arg in ("--label", kv)]


def annotation_flags(pairs: list[str]) -> list[str]:
    """Turn the facts into an index's annotations.

    Returns:
        `--annotation index:k=v` per fact.

    """
    return [arg for kv in pairs for arg in ("--annotation", f"index:{kv}")]


def read_metadata_digest(path: Path, refusal: str) -> str:
    """Read the pushed digest from buildx's metadata file.

    Returns:
        The digest.

    Raises:
        findings.RefusedError: no well-formed digest, `refusal` and the reason.

    """
    try:
        meta = decoded.as_object(decoded.json_file(path), "the metadata")
        digest = decoded.as_str(
            meta.get("containerimage.digest"), "containerimage.digest"
        )
    except (OSError, decoded.UndecodableError) as e:
        raise findings.RefusedError(
            f"{refusal}: {e}", subject=str(path), annotate=True
        ) from None
    if not DIGEST.fullmatch(digest):
        raise findings.RefusedError(
            f"{refusal}: {digest} is not sha256:<64 lowercase hex>", annotate=True
        )
    return digest


def push(reg: Registry, args: Args) -> int:
    """Build and push by digest, untagged, then record the digest.

    `--arch`: one native per-architecture image (build-oci-image.yml),
    labels only; the index is assembled downstream. The digest is
    written to `<digests>/<arch>` — a file, not a job output, because
    the outputs of a MATRIX job overwrite one another.

    `--pg`: both platforms in one build (build-pgrx-images.yml): FROM
    scratch runs nothing, so no emulation is involved. The index comes
    from this build, so its annotations enter here and the buildx floor
    is asserted first. The record is `<digests>/pg<N>.json` with the tag
    NAME riding along, applied only post-gate by tag-images.yml.

    Returns:
        0.

    """
    index = args.pg is not None
    if index:
        buildx_floor(decoded.load_text(reg.docker("buildx", "version")))
    reg.login()
    meta = (
        Path(args.metadata_file)
        if args.metadata_file
        else Path(tempfile.mkdtemp(prefix="registry-")) / "meta.json"
    )
    platform = ["--platform", args.platform] if args.platform else []
    pairs = facts_pairs(reg.need("FACTS"))
    # Build as its own statement, then read the metadata: a failed build
    # refuses on its exit status, with its log already in the step's.
    reg.build(
        "--file",
        args.file,
        *platform,
        *label_flags(pairs),
        *(annotation_flags(pairs) if index else []),
        *DETERMINISM,
        "--output",
        OUTPUT.format(image=args.image),
        "--metadata-file",
        str(meta),
        args.context,
    )
    digests = Path(args.digests)
    digests.mkdir(exist_ok=True)
    if index:
        digest = read_metadata_digest(meta, "no index digest from the push")
        record = {"pg": args.pg, "image": args.image, "tag": args.tag, "digest": digest}
        (digests / f"pg{args.pg}.json").write_text(json.dumps(record, indent=2) + "\n")
        workflow_command.notice(f"pg{args.pg} index {digest}")
    elif args.arch is not None:  # the group requires --arch or --pg
        digest = read_metadata_digest(meta, "no digest from the push")
        (digests / args.arch).write_text(digest)
        workflow_command.notice(f"{args.arch} pushed as {digest}")
    return 0


def read_digest(path: Path) -> str | None:
    """Read the digest one build leg recorded in a file of its own.

    Trailing newlines are dropped, as `$(cat f)` dropped them.

    Returns:
        The digest, or None when the file is missing or holds anything else.

    """
    try:
        text = decoded.text_file(path)
    except OSError, decoded.UndecodableError:
        return None
    digest = text.rstrip("\n")
    return digest if DIGEST.fullmatch(digest) else None


def read_arch_digests(digests: Path, arches: list[str]) -> list[str]:
    """Read one digest per architecture, refusing a partial set.

    Returns:
        The digests, in `arches` order.

    Raises:
        findings.RefusedError: a digest is missing or malformed.

    """
    out = []
    for arch in arches:
        digest = read_digest(digests / arch)
        if digest is None:
            raise findings.RefusedError(
                "a per-architecture digest is missing; refusing to tag a partial image",
                annotate=True,
            )
        out.append(digest)
    return out


def index_bytes(dry_run: bytes) -> bytes:
    """Take the index manifest out of `imagetools create --dry-run`.

    --dry-run prints the exact bytes a tagged create would push,
    annotations included, plus one trailing newline (measured, buildx
    0.36: byte-identical to the manifest a tagged create stored once that
    newline is dropped).

    Returns:
        The manifest bytes, an OCI image index's.

    Raises:
        findings.RefusedError: no trailing newline, or not an OCI image index.

    """
    if not dry_run.endswith(b"\n"):
        raise findings.RefusedError(
            "imagetools --dry-run output does not end in a newline;"
            " refusing to guess the manifest bytes",
            annotate=True,
        )
    body = dry_run[:-1]
    try:
        index = decoded.as_object(decoded.load_json(body), "the index")
        ctype = decoded.as_str(index.get("mediaType"), "its mediaType")
    except decoded.UndecodableError as e:
        raise findings.RefusedError(
            f"the assembled index is not an OCI image index: {e}", annotate=True
        ) from None
    if ctype != OCI_INDEX:
        raise findings.RefusedError(
            f"the assembled index is '{ctype}', not an OCI image index", annotate=True
        )
    return body


def write_outputs(path: str, outputs: dict[str, str]) -> None:
    """Append `key=value` lines to the step's GITHUB_OUTPUT."""
    with Path(path).open("a") as f:
        f.writelines(f"{k}={v}\n" for k, v in outputs.items())


def assemble(reg: Registry, args: Args) -> int:
    """Assemble the per-architecture digests into one index, by digest.

    The index is pushed BY DIGEST, with no tag (#1280): a manifest PUT
    under the content address of its own bytes, and the registry must
    answer that digest. The sources are already in this repository, so
    there is nothing to copy across.

    Returns:
        0.

    Raises:
        findings.RefusedError: the registry answered another digest, or none.

    """
    buildx_floor(decoded.load_text(reg.docker("buildx", "version")))
    image = f"{REGISTRY}/{reg.need('GITHUB_REPOSITORY').lower()}"
    digests = read_arch_digests(Path(args.digests), ["amd64", "arm64"])
    reg.login()
    dry = reg.docker(
        "buildx",
        "imagetools",
        "create",
        "--dry-run",
        *annotation_flags(facts_pairs(reg.need("FACTS"))),
        *(f"{image}@{d}" for d in digests),
    )
    body = index_bytes(dry)
    index = "sha256:" + hashlib.sha256(body).hexdigest()
    Repository(reg, image).put(index, body, OCI_INDEX)
    answered = reg.resolve(f"{image}@{index}")
    if answered != index:
        raise findings.RefusedError(
            f"the registry answered {answered} for the index pushed as {index}",
            annotate=True,
        )
    images = [{"image": image, "tag": args.tag, "digest": index}]
    # registry-subjects: one index, one leg. The class varies nothing
    # above the per-architecture builds folded here, so the target is the
    # publisher's name for the whole of it.
    write_outputs(
        reg.need("GITHUB_OUTPUT"),
        {
            "image": image,
            "digest": index,
            "registry-subjects": f"image {index.removeprefix('sha256:')}  {image}",
            "images": json.dumps(
                images,
                separators=(",", ":"),
                ensure_ascii=False,  # pragma: no mutate -- None is as false
            ),
        },
    )
    workflow_command.notice(f"index {index}")
    return 0


def gated(entry: object) -> tuple[str, str, str]:
    """Read one entry of tag-images.yml's input, each field on its whitelist.

    Extra keys are ignored, so a build's signing-matrix output passes
    through unchanged. An entry that is not an object of three strings
    is the readers' `decoded.UndecodableError`.

    Returns:
        Its image, tag and digest.

    Raises:
        findings.RefusedError: a field that fails its whitelist.

    """
    fields = decoded.as_object(entry, "an entry")
    image = decoded.as_str(fields.get("image"), "its image")
    name_tag = decoded.as_str(fields.get("tag"), "its tag")
    digest = decoded.as_str(fields.get("digest"), "its digest")
    if not IMAGE_REF.fullmatch(image):
        raise findings.RefusedError("not a lowercase ghcr.io reference", annotate=True)
    if not TAG.fullmatch(name_tag):
        raise findings.RefusedError("implausible tag", annotate=True)
    if not DIGEST.fullmatch(digest):
        raise findings.RefusedError(
            "digest is not sha256:<64 lowercase hex>", annotate=True
        )
    return image, name_tag, digest


def parse_images(raw: str) -> list[tuple[str, str, str]]:
    """Validate tag-images.yml's input whole, before anything is tagged.

    Returns:
        (image, tag, digest) per entry.

    Raises:
        findings.RefusedError: not an array of entries, none, or an entry that
            `gated` refuses, with the reason.

    """
    try:
        entries = decoded.as_array(decoded.load_json(raw.encode()), "the input")
        triples = [gated(e) for e in entries]
    except decoded.UndecodableError as e:
        raise findings.RefusedError(
            f"UNTRUSTED_IMAGES could not be read: {e}", annotate=True
        ) from None
    if not triples:
        raise findings.RefusedError("UNTRUSTED_IMAGES names no image", annotate=True)
    return triples


def tag(reg: Registry, _args: Args) -> int:
    """Put each gated digest's exact manifest bytes under its tag (#118).

    Fetch the manifest by digest, PUT the same bytes to the tag name, and
    require the tag to resolve to the digest. No re-assembly, so the
    digest cannot change under the tag: the crane-tag pattern. The
    Content-Type must round-trip or the registry would compute a
    different digest.

    Returns:
        0.

    Raises:
        findings.RefusedError: a tag that resolves to another digest.

    """
    for image, name_tag, digest in parse_images(reg.need("UNTRUSTED_IMAGES")):
        repository = Repository(reg, image)
        body, ctype = repository.get(digest)
        repository.put(name_tag, body, ctype)
        # The proof: the tag resolves to the gated digest, byte for byte
        # the index the repro gate compared.
        resolved = reg.resolve(f"{image}:{name_tag}")
        if resolved != digest:
            raise findings.RefusedError(
                f"{image}:{name_tag} resolves to {resolved}, gated {digest}",
                annotate=True,
            )
        workflow_command.notice(f"{image}:{name_tag} -> {digest}")
    return 0


def parser() -> argparse.ArgumentParser:
    """Build the command line.

    Returns:
        The parser, one subcommand per operation.

    """
    p = argparse.ArgumentParser(
        prog="belt registry", description=__doc__.splitlines()[0]
    )
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("push", help="build and push by digest, untagged")
    s.add_argument("--image", required=True, help="fully-qualified, lowercase")
    s.add_argument("--file", required=True, help="the Dockerfile")
    s.add_argument("--context", required=True, help="the build context")
    s.add_argument("--digests", required=True, help="directory for the record")
    s.add_argument(
        "--metadata-file",
        help="where buildx writes its metadata; by default a private"
        " temporary directory's, made for the run",
    )
    mode = s.add_mutually_exclusive_group(required=True)
    mode.add_argument("--arch", help="one native per-architecture image")
    mode.add_argument("--pg", help="a pgrx artifact index for this major")
    s.add_argument("--platform", help="buildx platforms (with --pg)")
    s.add_argument("--tag", help="the tag name the record carries (with --pg)")
    s.set_defaults(run=push)

    a = sub.add_parser("assemble", help="assemble and push the index by digest")
    a.add_argument("--digests", required=True, help="per-architecture digests")
    a.add_argument("--tag", required=True, help="the version the index is for")
    a.set_defaults(run=assemble)

    t = sub.add_parser("tag", help="tag each gated digest (UNTRUSTED_IMAGES)")
    t.set_defaults(run=tag)
    return p


def main(
    argv: list[str],
    env: Mapping[str, str] | None = None,
    *,
    origin: str = ORIGIN,
) -> int:
    """Run one operation from the step's environment.

    `origin` is the registry's HTTP origin: fixed on the production path,
    passed only by the tests.

    Returns:
        The exit status: 0 done. A refusal is an annotated
        `findings.RefusedError`, raised where it is found, which the
        launcher writes and ends 1.

    """
    p = parser()
    args = p.parse_args(
        argv,
        namespace=Args(),  # pragma: no mutate -- argparse sets the attributes on any namespace; Args only types them
    )
    if args.command == "push" and args.pg is not None and not args.tag:
        p.error("push --pg needs --tag")
    reg = Registry(env, origin)
    return args.run(reg, args)
