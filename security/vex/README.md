# VEX decisions — the org's dependency triage record

One OpenVEX document per decision, `*.openvex.json`. This directory is
the record the whole dependency track keys on: `audit:blast-radius`
joins against it, `audit:go-vulns` reads it to excuse a reachable Go
advisory (#615), `stele derive vex` (publish.yml) derives each release's own VEX
from it, and a finding with no decision here is *undecided* — it fails
the Monday audit **and** fails any release whose SBOM ships it, until a
decision is written.

**What needs a decision is what the supported release ships.** Only the
newest release of each project is supported (`SECURITY.md`), so the
Monday audit asks for a decision where that release carries an
advisory. A finding on an older release is answered by the upgrade and
needs nothing written here — provided the newest release was read whole
and is not itself red on that advisory in that package
(`docs/dependency-track.md`, the cron section). A decision is still
keyed by the dependency and still covers every release shipping that
`package@version`, old ones included.

Every one of those readers resolves this directory from the canon, so a
decision written here reaches every repo in the org at its next pin
bump. None of them is a place to record an exception: they all join on
the same triple, and a statement that names no live `package@version`
excuses nothing anywhere.

## The keying rule — dependency, never release

A triage judgment is a fact about a dependency: *this advisory, against
this exact `package@version`*. It is never a fact about a release tag.
So a statement's `products` name the component:

- `pkg:cargo/serde_cbor@0.11.2`
- `pkg:deb/debian/util-linux@2.41-5`

**Version dialect**: write the version exactly as osv-scanner reports it
— no Debian epoch, no purl percent-encoding, no `?arch=` qualifiers.
Every join in the machinery is exact string equality on
`(advisory, name, version)`.

Coverage is **derived, not stored**: every release whose SBOM ships the
decided `package@version` is covered, past and future, with nothing to
retype (#187). A release that bumps the version is deliberately *not*
covered — no decision matches, the finding is undecided, and a human
makes a fresh judgment. Drift is structural, not guarded. Never
enumerate release tags in `products`; a hand-kept coverage list is the
toil and the drift hazard this keying removes.

## The two surfaces a decision reaches

1. **The attestation store, immediately** — on merge, `vex-attest.yml`
   derives the affected-release set from published SBOMs and signs the
   document through the org's one signer over those releases' digests.
   The consumer recipe — what to type, and the subject rule — lives in
   the runbook ([`docs/runbook.md`](../../docs/runbook.md), "Verifying,
   as a consumer would"), nowhere else.
   A `workflow_dispatch` of the same workflow is the recovery path: it
   signs every decision here the store does not already hold, so a
   decision that missed its merge (#596) is healed by running it, with
   no filename to choose and nothing to re-sign on a healthy tree.
2. **The document surface, at each release** — `stele derive vex` emits the
   release's own OpenVEX asset (product = the release purl, the decided
   `package@version` as subcomponent), shipped under GitHub's release
   attestation like the SBOM it derives from.

## The contract (docs/dependency-track.md)

- **No `not_affected` without the blast-radius query behind it** — a
  signed wrong `not_affected` suppresses consumers' scanner findings on
  our word.
- A decision here is the only exit for an advisory: `audit:deny` and
  `audit:go-vulns` have stele join each scan against these documents,
  and `lint:deny` refuses an advisory `ignore` in a `deny.toml`
  (#1926), as it does every key there that is not a list of the tree's
  (#3861).
- One decision per document, one document per merge: enforced before
  the merge by `lint:vex-one-per-merge` in the gate, and on the push to
  main by `vex-attest.yml` as the backstop. Both print one sentence,
  from `belt/vex_one_per_merge.py`.

Authoring a statement:

```bash
vexctl create --product "pkg:cargo/<name>@<version>" \
  --vuln "RUSTSEC-XXXX-XXXX" --status not_affected \
  --justification vulnerable_code_not_in_execute_path \
  --file security/vex/RUSTSEC-XXXX-XXXX.openvex.json
```

Statuses: `not_affected` (with a justification), `affected` (with an
action statement — what a consumer should do), `fixed`, or
`under_investigation` (a real status: it makes "we know, we are looking"
a signed public fact rather than silence).
