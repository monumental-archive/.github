# SLSA dependency track

The org's position against the SLSA dependency track: what is enforced,
what is claimable, and what formal standing is — stated honestly, the
`source-track.md` discipline applied to dependencies. Stood up in #106;
the target and the declined doors were decided there and in #121/#122.

## The target: Level 2, by choice

<!-- tracks:dependency:begin -->

| Level | Demands | Standing |
| --- | --- | --- |
| L1 | Inventory: know what you depend on | **Have** — lockfiles committed everywhere, per-release SBOMs on every release |
| L2 | Known vulnerabilities triaged per release | **Met by construction**, and measured on both archetypes — deny in the gate, blast-radius on the cron, and a commit point on BOTH archetypes refuses every publish job while an advisory in its SBOM is undecided (the continuous path gained it in #717, one decision per publish rather than per version) (`stele derive vex` + the `commit-point` barrier, #349); every decision exits through a signed VEX keyed by `package@version`. First exercised on `release-lab@v0.20.0`, which it refused a release — and whose npm and GHCR uploads raced past the then-unwired graph, the defect #349 finding 1 closed — see "Where L2 is met by construction" |
| L3 | Producer-controlled locations | **Declined in writing (#121)** — permanent vendor weight for availability coverage that checksum integrity does not need |
| L4 | Acceptable-risk policy over L3 | **Declined (#122)** — sequential on L3 |

<!-- tracks:dependency:end -->

No level demands vulnerability-free. L2 demands *known, decided, and
written down* — the workflow the org already practised informally, now
mechanised so the decision record is signed and machine-readable.

## The mechanisms

### Ingestion: dependency-review (live before this standup)

GitHub dependency-review on every PR catches advisories and licence
problems at the moment a dependency enters. Already org-wide.

### The gate: `lint:deny` (cargo-deny — bans, licenses, sources)

**The policy is the org's, and the lists are the tree's (#3861).** The
policy is one file, `mise/deny-org.toml`, delivered like the config of
every other tool only the belt runs. A repository's `deny.toml`, beside
each workspace's manifest, holds what describes that tree and nothing
else, each entry a table under a header of its own with its reason:
`[[bans.skip]]`, `[[bans.skip-tree]]`,
`[[bans.build.allow-build-scripts]]`, `[[bans.build.bypass]]` and
`[[licenses.exceptions]]`. A workspace with nothing to list has an empty
file, and any other key is refused by name before cargo-deny starts.
`belt/deny_config.py` composes what cargo-deny reads, outside the tree:
the repository's lists, then the policy, two lines of which it fills: the
targets, and an empty list of build scripts where the repository lists
none, since cargo-deny lets every one run with no list. The lists are
first, so a line cargo-deny names is that line of the repository's file.

**A crate cargo-hakari generates is judged like any other, but for one
rule, and no list names it (#3949).** The tool writes the crate's
manifest, with a version and features of its own for each outside package
the members use, and `[bans.workspace-dependencies]` asks a person to
write each once, in the workspace's table. So where `.config/hakari.toml`
is tracked beside a workspace's manifest, `lint:deny` makes two calls. The
first judges bans, licences and sources over the whole graph, with that
table's `duplicates` at `"allow"`: a package only the generated manifest
names, a stale entry or a line written by hand, is judged by its licence,
its source, its build script and its versions. The second holds that table
alone, as the policy has it, over the graph without the generated crate.
The audits take the whole graph. The crate is the one the config's
`hakari-package` names, and it has to be a member of the workspace whose
manifest holds the tool's section (`### BEGIN HAKARI SECTION`), or the
config is refused by name. It ends when a stable cargo has
`resolver.feature-unification = "workspace"` (rust-lang/cargo#14774): the
repositories then drop the tool, and the canon this rule.

The targets are derived: the one each platform of the repository's
`shards.toml` compiles for (x86-64 Linux where it names none), and each
its `.github/canon.toml` declares for a class it ships. A crate that only
another target compiles is in no build of the repository's, so it needs
no allowance.

Deterministic over each workspace's `Cargo.lock`, those tracked files and
the policy of the canon's commit the gate pins, and offline: cargo-deny
is started with `--offline`, and the gate judges no list that has to be
fetched. The crates the standard library replaces are such a list, so
they are the weekly `audit:std-replacements`' to report (#3279).

**Every warning is red.** cargo-deny exits 0 on an allowance nothing
uses, such as a build script allowed for a crate that is not in the
graph, and it would let the crate through if one of that name came back.
So the gate runs it with `-D warnings`.

Rust-only by nature, universal by guard: no tracked `Cargo.lock` → skip
clean. `Cargo.lock` present but cargo absent → loud failure, never a
vacuous green.

**One run per workspace, one file of lists per dependency graph
(#2009).** The tree's workspace roots come from
belt/rust_workspaces.py (#2004), and each root is checked with
`--manifest-path` and `--config` naming what is composed from the
`deny.toml` beside it; every root runs past a red one. The root's file
cannot serve a second graph: its allowances are sized to the graph it was
written for, and one a graph never encounters is red. The path is passed
rather than found by cargo-deny's upward search, so a workspace that
forgot its file is red by name instead of silently taking the parent's.

**A fuzz harness is in the one graph (#2930).** `lint:fuzz-build` holds
a cargo-fuzz crate to be a member of the repository's workspace, so its
crates are in the root `Cargo.lock` and under the root `deny.toml`. What
only the harness needs is written there scoped to one crate: the
`libfuzzer-sys` build script, and an NCSA `[[licenses.exceptions]]` for
that crate alone. `scaffold/deny.toml` carries both, commented out, for
a repository that has a harness. Being a member does not make it part of
a release: every release class leaves it out by cargo-fuzz's marker,
because it is test tooling and not something the repository ships
(#2960, `docs/release.md`).

The policy, maximally defensible:

- **licenses**: pure allowlist, one for the org (the only shape the
  current config format offers — `unlicensed`/`copyleft`/
  `allow-osi-fsf-free` were removed upstream). Anything not allowed is
  denied by default. A licence a repository needs is one line added to
  `mise/deny-org.toml`; one that a single crate alone may have is a
  `[[licenses.exceptions]]` of that repository's.

- **sources**: crates.io only. `unknown-registry = "deny"`,
  `unknown-git = "deny"` — where dependencies come from is a gated
  invariant, and a git dependency is a decision, not a default.

- **bans**: `wildcards = "deny"`, with `allow-wildcard-paths = true`
  (#2009): a `publish = false` crate's bare path dependency, such as a
  fuzz crate's on the crate it exercises, is not a wildcard, because a
  `version` beside it is a copy the release never bumps and the next
  minor release fails on it; a published crate's path dependency is
  still `error[wildcard]`. `multiple-versions = "deny"`. This read
  `"warn"` until 2026-08-16 — the org's one deliberately non-maximal
  setting, on the reasoning that transitive duplicates are endemic and
  outside any repo's control, and that an expected-red gate teaches
  people to ignore gates. Raised with the clippy standup (#445), which
  brought a second tool stating the same policy and made the
  contradiction visible: an expected-red gate is a gate nobody reads, but
  a *warning* nobody reads is the same failure with no ratchet at all.
  The tree is something a repo resolves — by aligning its own
  constraints, or by waiting on the upstream bump. Where upstream truly
  forces a duplicate, the exit is a written `[[bans.skip]]` entry citing
  the upstream issue: an exception with a name and a reason, in one
  place, the repository whose tree it describes. Since #445 that
  exception also EXPIRES: an entry that has stopped doing anything fails
  the gate by name rather than sitting there forever. cargo-deny warns of
  each itself, but for a `skip-tree` whose root is in the graph and hides
  no duplicate, so `lint:deny` removes each of those in turn and re-runs.

  **`mise/deny-org.toml` is the org's only statement of that policy.**
  `clippy::multiple_crate_versions` (cargo group) asserts the same rule
  and is therefore allowed in the canon's `clippy.toml`, with the reason
  recorded there. It is not a weakening: the two tools differ in *where
  their exception lists live*. A `deny.toml` is per workspace, so a skip
  describes the one tree it belongs to; the canon's `clippy.toml` is a
  single file shared org-wide, so recording a duplicate there would
  silently exempt every other repo from a rule they never broke. One
  policy, one home, and each exception at the layer that can describe a
  single tree.

- **bans.build**: a file a crate's build would run, an executable or a
  script, is denied unless the repository's `[[bans.build.bypass]]` names
  it. A crate with a build script the repository does not list is denied, and
  one that lists none has none allowed.

`cargo fetch --locked` precedes the check: fetching pinned inputs is the
same category as fetching the toolchain — the result is fully determined
by the lock, so gate eligibility holds. cargo-deny then runs offline.

### The cron: `audit:deny` (advisories)

`cargo deny check advisories`, once per workspace with the config
composed for it, the `lint:deny` loop — RustSec feed,
network-bound, structurally outside the gate. stele's `--subject` is
that workspace's lock (`Cargo.lock` at the root): a label, since
the join is on the package version. It runs on the Monday cadence but
NOT in the canon's `org-settings.yml` beside settings drift: it is a per-repo
obligation, so it runs from `repo-dependencies.yml` via each repo's
own `dependencies.yml` stub — which means adoption is per repo and enumerated
nowhere the way `audit:source-vsa` enumerates chains (#349 finding 8
holds that open; an `audit:adoption` over the population is the
recorded follow-up).

**Its exit is the canon's decision, written once (#1926)** — the
`audit:go-vulns` mechanism. cargo-deny's JSON (`--format json`, on
stderr) goes to `stele assert advisories --scanner cargo-deny`, which
joins each finding against [`security/vex/`](../security/vex/) on the
exact (advisory, package, version) triple. cargo-deny's own exit
status is not read: it is 1 for a finding and a failure alike, and a
scan that did not finish is stele's `CANNOT_JUDGE`.

A repository keeps **no advisory `ignore`** in its `deny.toml`:
`[advisories]` is the policy's, so `lint:deny` refuses one in the gate,
as it does any key that is not a list. cargo-deny's `ignore`
is keyed by the advisory alone, so it excused the advisory at every
version, and it was a second copy of a decision the canon holds —
an ignore with no decision stayed green, a decision with no ignore
stayed red.

### The cron: `audit:std-replacements` (crates the standard library replaces)

`cargo deny check bans`, once per workspace, against the upstream list
of crates that std or core now replaces
(<https://github.com/EmbarkStudios/std-replacement-data>). cargo-deny
clones the list while it runs and nothing pins it, so it is an audit's
and never the gate's (#3279). It runs weekly from
`repo-dependencies.yml`, in every repository with a `Cargo.lock`.

**The check is the canon's.** It is the delivered
`mise/deny-std-replacements.toml`, one table at the tool's defaults, after
the config the gate composes, so it judges every feature on the same
targets: a direct dependency of a workspace member that is on the list is
a finding, unless the member declares a `rust-version` older than the
replacement. A `deny.toml` holds lists alone, so none can turn it on, off
or down.

**A list that could not be read is red.** cargo-deny logs that failure
and still exits 0 with `bans ok`, so the exit status is not read. The
verdict is taken from its JSON: a diagnostic with the check's own code is
a finding on the workspace's lock, and an `ERROR` log line, or a scan with
no summary, is a refusal, because nothing was judged.

It is a task apart from `audit:deny`, which is also a release's triage:
a replaceable crate is no security matter and never stops a release.

### The cron: `audit:go-vulns` (Go advisories)

`govulncheck` against <https://vuln.go.dev>, network-bound and therefore
outside the gate for the same reason as `audit:deny`. It is strictly
more precise than dependency matching: call-graph aware, so it reds only
when a vulnerable **function** is reachable from the repo's own code —
an advisory in a module nobody calls is reported and is never the gate.

**Its exit is a written decision, never an override (#615)** — the
`audit:deny` contract, arrived at the same way and for the same reason.
The leg was scan-only while every advisory still had a fix to take. An
advisory with no fixed version is the case that breaks that assumption:
GO-2026-5932 (`golang.org/x/crypto/openpgp`, unmaintained by design,
`Fixed in: N/A`) became reachable in stele through Rekor's `pki`
package, and since the publish re-runs at the tagged checkout with the
tag's pinned belt, no decision taken afterwards could rescue the
release. v0.17.0 was burned and every release after it would have been.

So the leg reads this org's decisions — the OpenVEX documents in
[`security/vex/`](../security/vex/), resolved from the canon like every
other canon-owned input — and joins them against the scan. **The join
is `stele assert advisories` and the rule lives there** (`docs/vex-join.md`
in stele; stele#221, ported here at #640, which deleted the canon's
second implementation of it). Which statuses excuse, which findings
gate, and how a decision at another version is reported are the
mechanism's facts, stated once in stele and not restated here.

What is the org's own is the input and the reach: the decisions this
org has written, and the fact that an advisory with no decision
covering it is a hard red until one exists.

Two properties of the caller are worth stating because they are not
obvious. The verdict is computed from `govulncheck -json`, not from its
exit code — in JSON mode it exits 0 whether or not it found anything
(measured, v1.7.0), and the task checks the scanner's own exit
separately because a scan that failed to *build* also exits nonzero.
And the leg stays universal: an adopter whose canon holds no decisions
gets the scan's own verdict, which is the behaviour every Go repo had
before this.

### The cron: `audit:blast-radius` (`stele assert blast-radius`)

The L2 triage mechanism at scale and the honesty input VEX statements
wait on: *an advisory lands — which published releases, images and majors
ship it?* The mechanism — the SBOM walk with verify-before-trust, the
osv-scanner run, the exact `(advisory, package@version)` VEX join that
is also the version-drift guard, the loud zero-package failure (exit
128), and the canary that proves the scanner can see — is `stele
assert blast-radius`, specified and table-tested in stele
(`docs/policy-schema.md` there; stele#39 for the port record).
The org's conventions are data in `slsa/policy.json`: the
ecosystem classes, the canary pin (RUSTSEC-2021-0127 in
`release-lab@v0.29.0`), and where decisions live (`security/vex/`).

**Red means the release a consumer would install** (#1167). The walk
reads every release from its repository's start, but `SECURITY.md`
supports only the newest of each project, and an old inventory only
ages: held to a per-advisory decision forever, history buried the one
signal that matters under findings whose answer was always "upgrade" (42
undecided triples on 2026-11-14, every one of them on a release already
end-of-life or about to be). So the policy declares
`blastRadius.supported: "latest-release"`, and a finding on an older
release is a *derived* exception — but only where the upgrade is shown
to be the remedy: the newest release (greatest stable semver tag) was
read whole and does not itself carry that advisory in that package
unexcused. Where it does, or could not be read, the old finding gates
as before and the report names the repository under
`supersessionWithheld`. Nobody writes a supersession down, so nobody
can widen one; and it is a statement about which findings need a
judgment, never a claim that an old release is unaffected — no VEX is
derived from it. The rule and its table live in stele
(`docs/policy-schema.md`, "Superseded releases").

What stays org policy here: on the supported release, red always means
*new and undecided* —
a decision is keyed by the dependency, so every release shipping the
decided `package@version` is covered by derivation, with no product
list to extend per release (#187). Two triage classes, decided when
the first image SBOM landed (`release-lab@v0.18.1`): **ecosystem
packages** (cargo, npm — the org's own code surface) always gate; **OS
packages** gate only when a shipped fix exists — the perpetual unfixed
base-layer background's remediation path is the rebuild cadence
(`docs/release.md`: remediation is never per-CVE), so those surface as
derived exceptions, never red. Zero standing infrastructure; network
only for the feed — which is exactly why it is `audit:*` and can never
be gate-eligible. Decisions matching no current finding surface as
stale — retirement candidates, never quietly carried.

Two report-only sections ride the same run (#187's sibling
improvements). For repos with os-package findings, the report names the
pending Renovate digest PR when one exists — the remediation is never
per-CVE, so the pointer saves the hunt. And decisions matching no
current finding are listed as **candidates for retirement**: coverage is
derived, so a withdrawn advisory or a dropped/bumped dependency needs no
document edit anywhere — the decision simply stops matching on every
surface (audit join, `stele derive vex`, `vex-attest.yml` subjects) and
sits inert in `security/vex/` as history. Deleting it is housekeeping,
prompted by this list, never a correctness requirement.

### The exit: VEX, signed, never an override

Every unremediated finding exits through an OpenVEX statement — assembled
with vexctl from the blast-radius query, signed through the org's one
signer (the OpenVEX predicate type was allowlisted there ahead of this
standup). No `not_affected` is ever signed without the blast-radius
query behind it: a signed wrong `not_affected` suppresses consumers'
scanner findings on our word.

Decisions are **keyed by the dependency, never the release**: a
statement's products name the exact `package@version` the judgment was
made against (`pkg:cargo/serde_cbor@0.11.2`), and which releases are
covered is *derived* from published SBOMs wherever it is needed — the
audit joins on it, `vex-attest.yml` resolves signing subjects from it,
and each release derives its own concrete VEX document from it. A
stored per-tag product list would be retyped every release and would
silently extend to a bumped version; the keying removes both failure
modes at once (`security/vex/README.md` states the contract and the
version dialect).

There is no second bookkeeping: the VEX **is** the triage record.
`audit:deny` and `audit:go-vulns` join on it through stele;
blast-radius joins on it; releases derive from it.

Delivery, shaped by immutability: published releases cannot gain assets,
so a post-hoc decision reaches consumers on two surfaces — the signed
claim lands in the attestation store the moment the statement merges
(`vex-attest.yml`, one statement per merge, enforced — a decision is
reviewed like a release, its affected-release subjects derived from
published SBOMs), and every *subsequent* release of each affected
repository ships its own derived document (`stele derive vex`:
product = the release purl, the decided `package@version` as
subcomponent — standard concrete-product OpenVEX for consuming tools,
generated as a pure function of the reviewed decision and the release
SBOM). Roll-forward, like everything else. Recovery asks that same
question as a *state* rather than a range: a `workflow_dispatch` of
`vex-attest.yml` enumerates the decisions, asks the attestation store
which ones it already holds, and signs the rest — so a decision whose
merge did not sign it is healed by running the workflow, and a tree
whose decisions are all signed signs nothing (#596).

## SBOMs are class-shaped, derived from what the class ships

The version-source rule applied to SBOMs: derivation is by detection of
what the artifact actually is, never configuration.

| Artifact class | SBOM source | Why |
| --- | --- | --- |
| rust-crate, rust-binary, pgrx tarballs | trivy over `Cargo.lock` at the tagged commit | Deterministic; every PURL versioned |
| go-binary, where the binaries are the whole release | `stele derive sbom` over the shipped binaries | The module list the toolchain actually linked, read back out of the artifact bytes, with the release version stamped into the binary by the toolchain from the tag — never asserted by the pipeline (stele#46; the mechanism's spec lives in stele's `docs/binary-sbom.md`) |
| go-binary, where the release also ships artifacts no binary embeds | trivy over the tree at the tagged commit | A binary describes itself. When one release also publishes a crate, an npm package, a pgrx extension or its own source tree, this document is the only inventory those artifacts ever get — so the broader derivation wins, and the choice is announced in the job log |
| oci-image, pgrx images, continuous db image | trivy over the **published image by digest**, at the pull-back step | Captures OS packages and (via cargo-auditable) the Rust deps of the artifact a stranger pulls, not a local twin |
| Manifest-less (the canon, source-archive) | GitHub dependency-graph export | Its dependencies are actions, which the graph covers |
| pgrx artifact images | none, deliberately | `FROM scratch`: no OS layer, and their only content is the attested tarballs whose lock-derived SBOM already ships — an image with no surface of its own derives nothing new |

trivy generates the lock- and image-derived shapes; go-binary's
generator is stele, the format authority for that shape.
The GitHub dependency-graph export was replaced for code and image
classes on measurement, not preference: the export from
`release-lab@v0.17.0` carried 2 versionless PURLs out of 236
(`pkg:cargo/mimalloc`, `pkg:cargo/wasm-bindgen`) — versionless means
unmatchable, silently invisible to every scanner. The trivy derivation
of the same lock: 229/229 versioned. The defect is unwritable, not
detected.

**cargo-auditable** closes the image-side half of the same gap, also
measured: trivy over the published lab image found 79 OS packages and
**zero** Rust dependencies — nothing embeds them in the binary. With
`cargo auditable` in the rust build classes the dependency list lives in
a linker section of the shipped binary itself (the pipeline already
disables stripping precisely to preserve that section), and image SBOMs
gain the Rust surface. Binary and SBOM then agree by construction.

## Where L2 is met by construction, not cadence

The requirement is worded against the release, not the pull request:
*"Triage all vulnerable dependencies **before release** … an organization
MUST triage all known vulnerabilities and either remediate the
vulnerability, or not remediate in the given release."*

This is now a property of the release path itself, on two feeds. The
`sbom` job in `publish.yml` runs `stele derive vex` after
generating the SBOM, which scans it with osv-scanner and **fails the
release** if any gate-class advisory in it has no decision for its
exact `package@version` — and the `commit-point` barrier turns that
failure into a `needs` edge every publish job waits on, so nothing
reaches a registry past it. The edge is load-bearing history, not
belt-and-braces: until #349 finding 1 the ordering was only a race the
org kept winning, and `release-lab@v0.20.0`'s npm and GHCR uploads
went out eleven seconds after this very gate went red. The
same job then runs `audit:deny` against the tagged lock (#211): the
identical belt task the Monday cron runs, so cargo-deny reads RustSec
directly (no OSV import lag) and additionally refuses yanked crates,
with the triage record unchanged — stele joins the scan against
`security/vex/`, so the exit is a written decision and only its timing
moves. Neither leg has a warn path: a
warning here converts the control into a log line (the #118 rule). A
Tuesday advisory against a Wednesday release is triaged on Wednesday or
the release does not happen. The same two tasks run first in the merge
queue, on the release commit as it will land (#2727): merging the
Release PR is the commitment point, and a red there removes it from the
queue before a tag exists, where the run after the tag spends a version
number on a red that was already true. The run at the tag stays,
because it is the last word: an advisory published between the merge
and the publish is caught only there. The Monday sweeps over *already-published*
releases — which no release-time gate can cover — remain: `audit:deny`
from `repo-dependencies.yml` via each repo's `dependencies` stub, and
`audit:blast-radius` from the canon's own `slsa.yml`.

### Which publish shapes the commit point covers

Both archetypes, since #717 — stated here because until then the
sentence above was true of the release path and silent about the other
one, which is how a track comes to have an unwritten scope limit.

| Publish shape | Where the commit point sits | What it decides over |
| --- | --- | --- |
| Versioned (`publish.yml`) | between the prove jobs and every publish job, once per release | the release view plus each planned per-artifact inventory (#492), one decision each |
| Continuous (`continuous.yml`) | between the per-architecture digest pushes and the `latest` tag, once per publish | the inventory of each pushed digest, taken from the registry before any tag names it |

The difference is only *which act is irreversible*. A version is spent
the moment a tag exists; a stream is committed the moment `latest`
moves. The per-architecture pushes are untagged digests that name
nothing — the same property the repro gate relies on (#118) — so they
are the last point at which refusing still prevents something, and the
inventory is taken from them rather than from the index the release
path would scan.

Everything else is the same leg, deliberately: the same
`stele derive vex` over decisions keyed by `package@version`, the same
gate-class-versus-rebuild-cadence split, the same `audit:deny` and
`audit:go-vulns` legs guarding their own applicability, and the same
signed `release-decision/v1` claim — minus the `tag` field, which a
stream has none of and which would manufacture the version surface the
archetype's guard exists to refuse. One decision per publish rather
than one per version is the only count that changes.

**Where a continuous publish's evidence is published (#1279).** A
stream has no release to carry assets, so its dependency evidence is
attested over the images themselves, keyed by each per-architecture
digest the index lists, and nothing a judge or a stranger needs is
left in the run artifact, which expires after seven days:

| Document | Subject | Predicate type |
| --- | --- | --- |
| The SPDX inventory of that digest | each per-architecture digest | `https://spdx.dev/Document` |
| The derived OpenVEX decisions | each per-architecture digest | `https://openvex.dev/ns/v0.2.0` |
| The `release-decision/v1` claim | both digests, plus the file hashes | the org's `release-decision/v1` |

All three are signed by the commit point under the canon's own
identity,
`https://github.com/monumental-archive/.github/.github/workflows/continuous.yml@<ref>`,
and not by the org signer: the signer isolates provenance, and the
commit point runs no caller code. The roster therefore names both
workflows in a continuous surface's `identity` pattern
(`slsa/policy.json`), because that pattern only says whose
bundles the level walk reads; who may sign provenance is a separate
field and is not widened by it. Each document is in its standard form
under its standard type, so a stranger reads the decisions with
`gh attestation verify oci://<image>@<digest> --owner
monumental-archive --predicate-type https://openvex.dev/ns/v0.2.0`.
The decisions are attested only when `stele derive vex` wrote a
document: with no decision applying it writes none, and an empty
OpenVEX document would assert nothing.

**A refused continuous publish is loud, and that is load-bearing.** The
scheduled rebuild exists to remediate base layers nothing can pin, so
blocking one preserves more exposure than shipping it
([`release.md`](release.md)). The commit point therefore fails visibly
rather than skipping, and the undecided advisories go to the job
summary, so the refusal reaches whoever can clear it by writing a
decision. It deliberately does not open an issue: that would need
`issues: write` from every caller, and adding a permission to a shared
workflow breaks every repository that calls it until each is edited by
hand (`release.md`, "A shared workflow's permissions are a public
contract") — a real cost against a red scheduled run that GitHub
already notifies on.

The gate-determinism rule is untouched: it keeps network-bound checks
out of the **`ci` gate**, and it is right. The release path is already
network-bound by construction — it publishes to registries and pulls
the bytes back to prove them — so the OSV feed at release time is the
same category as `verify-release`. Both legs are lab-proven, and the
`audit:deny` leg caught a real finding on its first live run:
`release-lab@v0.20.0` was refused — RUSTSEC-2021-0127, `serde_cbor`
unmaintained via pgrx itself, RustSec-direct where the OSV gate-class
filter had not flagged it — and the fix shipped as
`release-lab@v0.20.1` only behind an `ignore` entry citing the
pre-existing
`security/vex/RUSTSEC-2021-0127.openvex.json` decision. The written-
decision exit and the roll-forward behaved as designed; the refusal
did not, in full: the release (attach, VSAs, SBOM asset, DOI) was
blocked, but the npm package and the GHCR index published anyway,
because no publish job then carried a `needs` edge to the gate (#349
finding 1, closed by the `commit-point` barrier). An earlier version
of this page called the blocked run "v0.19.1", a tag that never
existed, and claimed it was "blocked before anything built" — both
corrected here rather than reworded away.

## Recorded verdicts

- **cargo-audit: skipped-subsumed.** Same RustSec DB, strictly a subset
  of `cargo deny check advisories`.
- **GUAC: watch-gated.** A standing service (ingestion + graph store) —
  the first thing in the org that would need to run and stay up —
  evaluated against `audit:blast-radius` (zero standing infrastructure)
  and declined at current scale. Revisit when cross-release queries are
  needed at a volume or complexity a scheduled walk cannot serve.
- **Dependency L3/L4: declined** (#121/#122) — the doors stay findable.
  One correction to how the L4 declination reads: the **level** is
  sequential ("this capability builds on Level 3"), but **cargo-vet is
  not**. It needs no vendoring and could run tomorrow. Its real blocker
  is the one #122's own body names — with one maintainer the uncovered
  tail makes the maintainer the auditor of last resort and queues
  Renovate behind a reading list — and that is a headcount boundary, like
  Source L4, not a sequencing one. Recorded so nobody later reads the
  door as technically barred when it is deliberately unopened. Note also
  that most of L4's letter already runs for its own reasons: the 7-day
  `minimumReleaseAge` is a quarantine period, and OSV's
  malicious-package data rides `audit:blast-radius`.
- **`multiple-versions`**: was the one non-maximal enforcement setting;
  raised to `deny` on 2026-08-16 with the clippy standup (#445). The org
  now has no deliberately non-maximal dependency setting. Reasoned
  above, including why the rule is stated here and not in clippy.
- **Hermetic ingestion** is the build track's business (#119), not this
  track's.

## Measured facts (2026-08-11, the standup verification)

- trivy 0.73.0 `Cargo.lock` → SPDX: 229 packages, 0 versionless PURLs.
- osv-scanner 2.4.0 over that SBOM: all 229 parsed, RUSTSEC-2021-0127
  found (the canary seed).
- trivy over `ghcr.io/monumental-archive/release-lab`: 79 packages
  (78 deb + 1 oci), 0 versionless, 10 with base-layer findings — and 0
  language-specific files, the cargo-auditable gap measured.
  **Superseded by construction, 2026-08-13 (#347/#354):** that image
  was `FROM debian:trixie-slim`. #295 moved the compile out of the
  Dockerfile and the image is now `FROM scratch` over a musl-static
  binary, so the same scan reads **6 packages, 0 deb**. The Debian
  population that motivated the OS-package triage class below left the
  published surface with it — the class still governs correctly, it
  simply has nothing to govern in this repo today. Re-measured at the
  same time: the `lab-pg` extension images are OCI **artifact
  carriers** (`*-artifact` tags), 93 packages, 90 cargo + 1 oci, also
  0 deb; bookworm and trixie are the pgrx build and smoke bases and
  are never published. Every package in the shipped extension image
  appears in the release SBOM, so blast-radius coverage holds by
  containment — a measured fact about today's build, not an invariant
  anything enforces.
- GitHub dependency-graph export of the same repo: 236 packages, 2
  versionless — the replaced mechanism's defect, measured.
- Tool availability: cargo-deny 0.20.2 (aqua), osv-scanner 2.4.0 (aqua;
  registry lags upstream's 2.5.0), vexctl 0.4.4 (aqua), cargo-auditable
  0.7.5 (cargo backend, the cargo-pgrx precedent). syft not needed.
