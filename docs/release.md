# Release engineering, org canon

How every repository in this organisation releases. This document is
authoritative: repositories conform to it, not the other way round. It was
designed greenfield in issue #28 from the three existing pipelines — most of
the invariants below were proved (or paid for) in edtf and iiif-server before
being promoted to canon here.

## The two archetypes

Every repository releases in exactly one of two ways. Archetype-shaped
decisions are made once, here.

**Versioned** (edtf, iiif-server, the future map normaliser): a release PR
carries the version decision; merging it is the commitment point. The
pipeline mints an umbrella `v*` tag, and a tag-triggered publish workflow
builds, proves, signs and publishes. Consumers get semver, a changelog, a
citable DOI and signed release assets.

**Continuous** (monumental-archive-db): digest publish on merge plus a weekly
rebuild, no tags, no version surface — the artifact's "version" is its pin
set, and scheduled republishing is the remediation path for unpinnable base
layers. The machinery is
[`continuous.yml`](../.github/workflows/continuous.yml): the oci-image class
build reused wholesale (which carries no cache, so every scheduled run is a
full rebuild by construction), a guard that refuses *tags* — the inverse of
the versioned guard — and the same signing identity over the index digest.
The caller stub is
[`workflow-templates/continuous.yml`](../workflow-templates/continuous.yml).
Continuous repositories share the toolbelt, the gate, the signer and the
**dependency commit point** (#717) — the last of those because a track
whose mechanism runs on only one archetype is a claim with a scope limit
nobody wrote down, and this org refuses those everywhere else. Nothing
else in this document applies to them.

A repository whose release needs fit neither archetype is a design question
for this repo, not a licence to improvise.

## Phase 1: the release PR (stele derive)

The version is derived from conventional commits by **stele derive
version** — never typed by a human. The notes convention (groups, order,
URLs) lives once, in
[`belt/release/notes.py`](../belt/release/notes.py): a type prints only
if it can cause a release, and `docs`, and a `fix` whose scope is one of
the canon's (`CANON` in
[`belt/commit_scopes.py`](../belt/commit_scopes.py)) is listed as a
dependency, not as a bug fixed. The load-bearing bump rules
(pre-1.0 breaking changes bump the minor, housekeeping commits produce
no release) are stele derive's own defaults, specified in its docs and
tests, and are not repo-tunable.

A derivation step rather than a release tool, org-wide: release-plz
cannot drive workspaces whose interdependent crates are unpublished
(release-plz#2595, verified open and unfixed in 0.3.160),
release-please has no model for `[workspace.package]` inheritance at
all, and dist must own the binary build, which collides with hardened
runners and with publishing binaries extracted from the container
image. Meanwhile the tags-only job a release tool would do — bump,
changelog, release PR, tag, draft release — is exactly what the three
small belt commands do around `stele derive` (the flow git-cliff carried
from iiif-server until stele's derive port replaced it, .github#505).
One flow, no structural bugs, no tool that wants to own the pipeline.

The machinery is shared: callers pin
[`release.yml`](../.github/workflows/release.yml) by SHA (the usual doubled
`.github` path), which runs the canonical scripts in
[`release/`](../release/) at that same SHA. The caller stub is
[`workflow-templates/release.yml`](../workflow-templates/release.yml).

**The canon itself is a versioned repository** and releases with this same
machinery, called locally
([`self-release.yml`](../.github/workflows/self-release.yml), the gate.yml
pattern): a repository cannot SHA-pin itself without being permanently one
commit behind, and under a local `uses:` the canon tree arrives via
`$/.github/actions/canon` at the released commit itself — so the atomic
pin holds by construction. (For remote callers the same `$/` resolution
delivers the tree at the caller's pinned ref; the two earlier carriers —
the `github.job_workflow_sha` context, which evaluated empty and silently
cloned main, and a release-time stamp the tag-mint App could not commit —
are #158 and #165.) Canon tags
are what consumers pin (`@<sha> # vX.Y.Z` — the comment is what Renovate's
`github-actions` manager reads and rewrites together with the SHA), what
the lefthook remote refs (`ref: vX.Y.Z`), and what the shared preset
reference carries (`github>monumental-archive/.github#vX.Y.Z`). One
release moves all three surfaces; Renovate fans it out (#133). The canon's
phase 2 is the **source-archive class**
([`self-publish.yml`](../.github/workflows/self-publish.yml)): its
artifact is the tagged tree, archived deterministically, signed through
the one signer, and published with its evidence bundle like every other
class. Its semver surface is named in
[`MAINTENANCE.md`](../MAINTENANCE.md).

### The version source

Phase 1 asks one question of a repository — *where does the current
version live?* — and answers it by detection, never configuration:

- **Cargo workspace** (`Cargo.toml` present): `[workspace.package].version`
  is the source; the release commit bumps it, the internal dependency
  constraints, the lockfile and `CITATION.cff`, and proves the tree still
  resolves.
- **No manifest** (the canon, and any docs/config/image-only repository):
  the `v*` tags are the source. Nothing mirrors the version into files, so
  the release commit carries only `CHANGELOG.md` (plus `CITATION.cff`
  and `.burned-tags` where present), and the tag step reads the version
  from the release commit's subject — which the tag guard already
  authenticates.
- **Anything else** (package.json, single-crate Cargo, pyproject): an
  unbuilt branch of this contract. It is added in
  [`release/`](../release/) — at the version read, the version write and
  the release-commit file list, the only three points that vary — when a
  real repository needs it, and never speculatively. Identifying which
  branch a repository hits is a migration-playbook step; hitting an
  unbuilt one is a named prerequisite, not a release-day surprise.

Phase-1 rules, all proven in iiif-server:

- An ordinary push to `main` only refreshes the release PR. **Merging the
  release PR is the only commitment point.**
- **There is exactly one release branch, `release/next`, and one open
  release PR.** The branch is deliberately not keyed on the version:
  a version-keyed branch opens a second pull request whenever new commits
  change the bump, abandoning the first at a version that will never ship.
  The version belongs in the title, body and commit, not the ref.
- **A run acts only for the commit `main` is at** (#1260). Both
  Release-PR writers read the default branch's head before their first
  write and write nothing if it has moved since the run planned. When
  `main` holds nothing to release, an open Release PR is closed with a
  comment saying so; the branch is left for the next release.
- **A release lands where it was planned, or not at all** (#1472). A
  merge queue squashes a Release PR on top of whatever is queued ahead
  of it, with release notes written before those commits landed; canon
  v1.69.3 shipped four pull requests its changelog never names. The
  Release PR body ends in `Planned-At: <sha>`, the commit the plan was
  made from, and the squash carries it into the release commit.
  `lint:release-planned` reds a commit whose trailer is not its parent,
  so the queue removes a stale Release PR before it merges, and the
  next push regenerates it.
- **A release commit is triaged before it lands** (#2727). The
  release's dependency triage, `audit:deny` and `audit:go-vulns`, ran
  only in `publish.yml`'s `sbom` job, after the tag, so an advisory or
  a yank already true when the Release PR merged burned a version:
  edtf v2.0.2's lock pinned a yanked serde, and the publish refused it
  after `v2.0.2` was minted. The gate's `release-triage` job runs the
  same two tasks on a merge group whose head is a release commit (the
  `Planned-At:` trailer, read by `belt release-planned planned`), and
  nowhere else. Red, the queue removes the Release PR: no release
  commit lands and no tag is minted. The fix lands as its own pull
  request and the next push regenerates the Release PR; a feed that
  cannot be reached is red the same way, and the Release PR is queued
  again. The publish-time triage stays the last word: an advisory in
  the minutes between the merge and the publish still burns.
- **A queued Release PR is regenerated, not left stale** (#1504). The
  forge refuses to move the branch of a queued pull request (HTTP 422),
  so on that refusal `belt release-pr open` takes the pull request out of
  the queue (`dequeuePullRequest`), moves the branch as for any other,
  and comments: "taken out of the merge queue: N commits landed after
  this release was planned; regenerated at <sha>; queue it again". It
  never queues it again; merging a release stays a person's act. A
  dequeue the forge refuses the App exits 0, saying the next push to
  the default branch regenerates it; any other failure stays a failure.
- The release PR's commit is created through the GitHub API
  (`createCommitOnBranch`), so it is signed by GitHub and satisfies
  `required_signatures`; the script asserts the commit is `verified` rather
  than trusting that it is.
- The version bump script updates every place the version lives —
  `[workspace.package].version`, `[workspace.dependencies]` constraints,
  `CITATION.cff` — and fails loudly if any substitution misses.
- Workspaces inherit their version via `[workspace.package]`. That is the
  canonical shape; hand-coupled per-member versions are a conformance gap.

### The coverage floor is derived here too

`.coverage-floor` is derived state, like the version and the changelog
beside it (#652).
[`belt derive-coverage-floor`](../belt/release/derive_coverage_floor.py)
measures the tree being released — through
[`belt coverage-measure`](../belt/coverage_measure.py), the same
measurement `coverage:check` enforces, so the gate and the derivation
can never come from different flags — and writes, for each leg,
`floor = min(90, measured - band)`, band 2 points. The file rides the
release commit as an `EXTRA_FILES` addition, exactly like the derived
pgrx upgrade scripts.

**Every leg is held to a floor of its own** (#2143): a `<leg> <floor>`
line and a `<leg> measured:` record each, cut from that leg's own
figure. The file once held one floor, cut from the weakest leg, and so
held every stronger leg below its own figure — a language measuring
well above the weakest could lose coverage down to it with nothing
red. A file still in that shape (a bare floor line) is refused by name,
with the command that rewrites it: `mise run coverage:adopt`. Each
consumer rewrites its file in the same commit as the canon pin bump
that brings the reader (the format-change rule, #652).

The law is a ratchet: **no floor falls.** A release measuring a leg
below its floor FAILS here, in the Release PR, before a version number
is spent, naming the leg; the resolution is tests, or a human
consciously re-setting that leg's floor with a recorded reason
(`<leg> reset: <why>` in place of its `<leg> measured` record). A leg
measuring within the band keeps its floor and its record as they
stand; one measuring higher raises it.

The release holds the line the gate holds — the floor itself — and not
`floor + band` (#1786). The canon releases on every push to main, so a
release line above the gate's let a pull request pass its gate and then
red main: three pushes running at 94.2 against a demanded 94.3, the
same defect as #1659. What merges green now releases green.

**The cap is 90** (#1786, ruled 2026-11-20), for every leg, the
PL/pgSQL legs included (#2143): no floor is derived above it, so a leg
measured at 100 is held at 90. Above 90 coverage moves freely, and the
floor stops chasing the ceiling towards 100. The two legs the deep
tests read rather than the gate (`rust-branches`, `go-branches`) live
under the same cap and the same law; the release path, which measures
neither, carries their lines through unchanged.

It was a hand-typed number until the org measured what that costs:
stele's ceiling fell 6.5 points in two days with four features landed,
nothing red and nothing noticed, because the floor sat far enough below
the ceiling that the headroom became a landing zone. A hand edit that
disagrees with the file's own record is therefore refused by
`coverage:check` as drift and never repaired — a floor found wrong is
evidence the machinery was bypassed.

Opt-in is unchanged and explicit: a repository with no `.coverage-floor`
skips this step clean and owes nothing. A repository adopts by measuring
itself, `mise run coverage:adopt`, never by typing a number.

### A fixed main becomes a release

Phase 1 ends at a Release PR, and merging it is a maintainer's click.
That is right for a release someone chose to make, and it was the one
manual step on a path that is otherwise unattended — which is how a
fix can be on `main` and unreleased. Measured on 2026-11-14
([#1167](https://github.com/monumental-archive/.github/issues/1167)):
stele's and iiif-server's current releases carried 26 and 11
undecided advisories, Renovate had landed every fix, and stele's
Release PR had sat green for twelve weeks.

A repository that adopts the stub
[`workflow-templates/security-release.yml`](../workflow-templates/security-release.yml)
closes that gap for one case only. Once a day `security-release.yml`
asks five questions, in order, and merges the Release PR only on five
yeses (`belt security-release`, which decides and holds no write
token; a step before it reads with the App token which tags burned, and
a second job holds that token and does nothing but merge):

1. **Is a release pending that a machine may cut?** A range asking for
   a breaking bump is not one: a break is the release that needs a
   coordinated change somewhere else, and it waits for a maintainer.
2. **Is the Release PR the one `main` now describes, unheld and
   mergeable?** The `hold` label is the veto.
3. **Is the supported release affected?** Asked of what was
   *published* — the release's attested SBOMs, scanned and joined
   against the canon's decisions by `stele assert blast-radius --repo`
   — and read from the fact stele states. Only the newest release is
   supported (`SECURITY.md`), so nothing is cut for an advisory on a
   release nobody is asked to install.
4. **Would the release remedy any of it?** At least one affected
   `package@version` must no longer resolve on the tree being
   released. Without this the job is a loop: a finding `main` does not
   fix is still red after the release, and every later commit would
   cut another.
5. **Would it survive its own publish?** `audit:deny` and
   `audit:go-vulns` — the two tasks the publish path runs at the tag —
   run here first, on the prepared tree. Failing here is free; failing
   after the tag burns a version number.

Every "no" is a sentence in the run summary naming the question that
failed. Questions 4 and 5 failing is the one outcome that needs a
person — the supported release is affected and `main` does not fix
it — so it opens an issue in the repository, once, labelled
`red-check`. A run that would release, or that finds the supported
release unaffected, closes it (#3563). A run that stops at question 1 or
2 while the issue is open asks question 3 for the issue alone, so a
release a person merged by hand closes it too; the run still releases
nothing. A scan that cannot judge closes nothing.

**What this takes out of a maintainer's hands, stated plainly.** For
the releases it cuts, nobody reads the Release PR before it merges.
Ordinary updates wait out Renovate's seven-day release age before they
reach `main`; advisory fixes skip it by design
(`default.json`, `vulnerabilityAlerts`), so an upstream package
published as a fix can reach a signed release with no human having
looked. That was already true of `main`; it is now true of the
release. The trade is against the measured alternative — a
known-affected release staying current for a quarter — and it is
bounded by the three things that never release unattended: a breaking
change, a held PR, and a `main` that does not remedy the finding.

**What rides along.** The release is whatever `main` holds: a security
release ships every non-breaking change merged since the last tag, not
the fix alone. There is no way to ship only the fix without a
backport, and the support policy has no backports.

It is opt-in per repository, and the canon does not adopt it: a canon
release fans out to every consumer's pin, and it ships no dependency
for an advisory to land on. It needs the belt's stele to decode
`blastRadius.supported` and to state `supportedReleasesAffected`; a
policy that declares no support window makes every run a "no" that
says so.

### Nothing workflow-changing merges behind a Release PR

GitHub judges an App creating a ref by comparing that ref's workflow
files with the **default branch's tip**, and the tag-mint App holds no
`workflows` permission, by decision (#165: an App that can write
workflows can rewrite the release path it runs in). So once a commit
that changes `.github/workflows/` lands after the Release PR's merge,
the push of the release tag is refused:

```text
remote: - refusing to allow a GitHub App to create or update
  workflow `.github/workflows/audit.yml` without `workflows`
  permission
```

The release commit is on the default branch, the version is not
tagged, nothing publishes, and no run can tag it until the default
branch's workflow files equal the release commit's again; the first run
of the release workflow after that does (#3008). Every
repository auto-merges canon bumps, and a canon bump changes every
workflow pin, so this is the ordinary way to meet it: edtf v1.3.5 was
stranded by its canon bump (edtf#260) merging from the same queue
batch as its Release PR (edtf#259), three minutes later (#1322).

Two things narrow the window, and neither closes it:

- **The tag is minted first.** The tag job installs only the belt
  tools `belt tag-release` runs (`stele`, `gitsign`, `gh`), not the belt
  and the caller's `mise.toml`, so the push comes seconds after the
  job starts rather than minutes (edtf's install was 48 tools in 236
  seconds, for a push that took four). A test holds the install list
  to the command's calls.
- **Do not queue a workflow-changing merge behind a Release PR.** Let
  the tag land first. Nothing enforces this; two queue entries merging
  seconds apart can still beat the push.

When it fires, `belt tag-release` names it in one `::error` instead of
passing git's output through: nothing was minted, the version is not
spent, and the recovery is the runbook's ("Tag push refused: the
default branch's workflows moved"). The worked example is edtf#261.

## The tag

**Umbrella `v*` only.** One tag per release, workspace-wide. Per-crate tags
are redundant under lockstep versioning and multiply the ruleset surface.

Tags are minted exclusively by the org's **tag-minting GitHub App** — humans
never push release tags. The mint is its own tiny job holding a
`contents: write` token scoped by `actions/create-github-app-token`; the
Release PR's job is another App's, which holds no tag-push power.

**The App has no key (#3543).** It trusts workflows instead. A workload
federation policy on the App names one repository, one workflow file, one
branch and the events, and the `tag` job exchanges its own OIDC identity
for the App's token. The file is the one that started the run: the
repository's `release.yml`, on `main`, for a push or a dispatch, and
`self-release.yml` in the canon. Another file, another branch or another
repository gets no token, so a bespoke workflow cannot mint a release tag,
and there is no key to steal or to rotate.
[`rulesets.md`](rulesets.md) lists the four Apps and what each may do;
[`MAINTENANCE.md`](../MAINTENANCE.md) says how a repository that starts
releasing gets its policy.

A policy names a branch and never a tag, so no release run starts on one.
A publish that finishes refreshes the open Release PR by dispatching the
release workflow on the default branch (`publish.yml`'s `refresh` job),
never by a `release: published` trigger, whose run is on the tag.

The App is installed on all organisation repositories, as every
installation is. `audit:baseline-drift` is red when one reports anything
but all-repositories (#751): under a per-repository selection, a
transferred repository's first release died on an uninformative 404
(#757).

The default `GITHUB_TOKEN` is never used to push a tag: tags it pushes
trigger no workflows, and a release that silently triggers nothing looks
exactly like a success.

**The ruleset lock**: `v*` tag creation is restricted org-wide with the App
as sole bypass actor (see [`rulesets.md`](rulesets.md)).
The lock and the pipeline land together — either alone is a lockout or a
hole. Break-glass for a dead App: an org admin disables the ruleset, in a
change that is itself recorded here.

Phase 1 and the lock are **proven end to end** in the release lab
(2026-08-09): two consecutive clean release cycles, a human tag push
rejected with `GH013`, and the App minting through its bypass under
`enforcement: "active"`. Proving it caught four defects first — three in the
shared machinery, one in the App's grant — none of which any local linter
could have found. The general lesson, recorded because it will recur: **a
shared workflow whose only exerciser lives in its own repository is
untested for the cross-repository case**, which is precisely the case every
consumer runs.

### A draft explains itself

`belt tag-release` cuts the release as a **draft**, then pushes the tag,
and phase 2 publishes the draft. A run that stops before the push has spent
nothing: the next run brings the same draft up to date and tags it (#3043).
Anything that stops after it leaves the draft behind: the tag is already
minted and immutable, so the version number is spent and the release is
correctly *burned* — but the draft is outside that taxonomy, and until
[#597](https://github.com/monumental-archive/.github/issues/597) nothing
cleaned it up or counted it.

**The invisibility invariant.** A draft release is invisible to every
judgment this org makes. Two readers decide it in code; three still rely
on what their enumeration happens to return:

- the evidence walk, the tag walk and `stele derive vex-subjects` all
  enumerate **non-draft** releases, because that is what their listing
  returns;
- the mint guard (`belt tag-release`) and the pgrx upgrade derivation
  find "the previous release" through
  [`belt/release/pgrx/previous_release.py`](../belt/release/pgrx/previous_release.py),
  whose listing drops drafts by an explicit filter,
  `.[] | select(.draft | not)`
  ([#1592](https://github.com/monumental-archive/.github/issues/1592)).

Nothing states this anywhere else, so it is stated here: **any future walk
that enumerates releases must decide about drafts explicitly**, the way
`previous_release.py`'s filter does. Inheriting the silence is how a draft
becomes load-bearing by accident.

What a draft *does* reach is a human reading the releases page — and there
the silence costs something real. At thirty-two accumulated drafts,
"is this a burn or a release in flight?" could not be answered by looking.

**So the draft becomes the record.** Both paths that leave one write a
`<!-- draft-record: -->` marker at the moment their reason is known, through
one writer, `belt record-draft`
([`belt/release/record_draft.py`](../belt/release/record_draft.py)):

| Path | Written by | Says |
| --- | --- | --- |
| the publish failed | `publish.yml`'s `burn-record` job | burned version, the run that burned it, what became public |
| `dry-run: true` | `attach-release.yml` (`belt attach-publish`) | rehearsal, deliberately unpublished |

**A burn record says what got out** (#1280). The registry uploads run
side by side after the commit point and none can be taken back, so a
run that burns at one may already have shipped another. `burn-record`
hands the writer the result of every job that publishes to a registry
— the crates.io and npm uploads and the two image-tag jobs — and the
sentence follows them:

- none ran, or all were skipped: the run "failed before anything
  became public", as before;
- otherwise it "failed after these became public, and they remain:",
  one line per registry whose job succeeded, and one line "may be
  partly published" per registry whose job failed or was cancelled.

The tag jobs follow `attach`, so in a burn they are always skipped: a
burn can leave crates and npm packages, never a named image.

Deleting the draft was the previous instruction and is **rejected**: it
destroys the only artifact of the failed attempt other than run logs, which
expire at 90 days, and this org derives burns from run history
(`security/attestation-debt.txt`).

The burn record's `Fixed forward in:` line is written pending, because the
fix has not been cut when the burn is recorded. The first release published
after the burn completes it: `publish.yml`'s `fix-forward-record` job runs
`belt burn-records fix-forward`
([`belt/release/burn_records.py`](../belt/release/burn_records.py)), which
names the lowest version published above each pending burn (#1948).

**The tree records which tags burned**, in `.burned-tags` at the
repository's root: one tag a line, each tagged and never published. The
burn drafts are on the forge, and the gate reads no network, so the fact
every version is derived from has to be in the tree. `belt
prepare-release` writes the file from the burn drafts, the release commit
after a burn carries it, and every command that derives a version hands it
to the engine (`stele derive`, `--unpublished`, through
[`belt/stele_derive.py`](../belt/stele_derive.py)), which always releases
after a tag that never published. A repository has no such file until its
first Release PR after a burn, and nobody edits it by hand.

One deliberate limit: `audit:drafts` does not require that line, which is
pending, correctly, until a release publishes. What the audit does require
is the marker, on every draft older than the org's standard 24-hour
staleness grace.

`audit:drafts` walks the org each Monday, and it proves it can see before
it reports anything. GitHub serves draft releases only to entitled
identities: a token without that entitlement gets a 200 and a list with
every draft silently removed, which is indistinguishable from a clean org.

The first version of that guard asserted `.permissions.push` per repository
before believing any listing, and it was measured wrong on its very first
dispatch — the assert passed on all four repos while GitHub served none of
the thirty-two drafts that existed ([#604](https://github.com/monumental-archive/.github/issues/604)).
**No permission bit is a proof of visibility. The only honest measurement of
"can this token see drafts" is seeing a draft.** So the audit makes one: an
ephemeral draft in the repository it runs from, asserted to come back in the
same listing the walk is about to believe, then deleted. Probe failure and
probe-cleanup failure are both loud, and the probe draft carries a
`<!-- draft-record: audit-probe -->` marker from the moment it exists, so
the audit's own residue explains itself like every other draft here. The
token it spends on the probe is the token it spends on the listing —
probing with a stronger one would prove a capability nobody uses.

## Phase 2: publish, prove, sign

Triggered by the `v*` tag, so `github.ref` *is* the tag and provenance names
immutable bytes — a workflow on `main` can only attest a moving pointer
(edtf's v1.0.0 attestations are permanently wrong this way; Sigstore is
append-only).

The step order is not rearrangeable:

> build → smoke test → push → pull the published bytes back and prove them →
> attest → verify the attestation as a stranger would → publish the release

**That order is owned by this repository, not by the repositories that
release.** A caller's entire phase-2 obligation is one file holding one
`uses:` line and no `run:` step:

```yaml
# .github/workflows/publish.yml, in every versioned repository
jobs:
  publish:
    uses: monumental-archive/.github/.github/workflows/publish.yml@<sha> # vX.Y.Z
    with:
      class: rust-crate
```

An order written into each caller is an order each caller can rearrange,
and a repository that signed before it verified would go green while
asserting something false. Reusable workflows nest ten levels deep, so the
shared orchestrator calls the per-class build, the verifier, the signer and
the publisher itself, and the order exists in exactly one place.

### What stays in the calling repository

Three things, and only three:

- **The entry workflow file.** GitHub runs workflows from the repository
  they trigger in; nothing moves that. Its **filename is canon** —
  `publish.yml`, exactly, everywhere — because both registries pin the
  *caller's* entry filename rather than the reusable's
  ([`slsa-reference.md`](slsa-reference.md)). Renaming it breaks trusted
  publishing in a way no local check catches.
- **The `publish` environment.** Environments are repository objects.
- **Build inputs**: `Cargo.toml`, `Dockerfile`.

Every step, every ordering constraint and every permission lives here or in
`signer`.

### A shared workflow's permissions are a public contract

Changing what a shared workflow requires is a **breaking change for every
repository that calls it**, and it breaks in the least debuggable way
GitHub offers: `startup_failure`, no jobs, no annotation, no log.

The mechanism is the one recorded above — a `uses:` job with no
`permissions:` block takes the *workflow-level* default of the file it is
written in, never the caller's grant. So the moment a shared workflow asks
for one scope more than a silent caller's default provides, the callee is
requesting an elevation and the run dies before anything starts.

This is the exact inverse of the toolbelt property, and the contrast is
worth holding onto. Adding a `lint:*` task to the belt enforces a tool in
every repository with **no repository change at all**. Adding a
*permission* to a shared workflow requires a change in **every**
repository, and breaks all of them until each one's stub is written
again, by `mise run fix` in the pull request that takes the pin. Same
architecture, opposite blast radius — and it cannot be fixed centrally,
because a shared workflow cannot grant itself anything.

Observed: adding `contents: read` to `release.yml`, so that the derivation
could authenticate its GitHub API calls, took the release lab down within
a minute of merging.

So:

- **Decide a shared workflow's permission set once, deliberately.** Treat
  an addition as a breaking change, not a fix.
- **Prefer a design that needs no caller grant** where the cost is
  acceptable. Every grant is a coupling.
- **Every `uses:` job states its own permissions**, in callers as well as
  in reusable workflows, so the contract is visible in a diff rather than
  discovered in an unlogged failure. `lint:nested-permissions` enforces
  it.

### An input's forwarding class is declared where it is born

Two archetypes reuse each class build wholesale, and GitHub gives a
caller no way to say "forward everything" — every `with:` block is a
hand-copied list, and omitting an optional input is legal YAML that
`arbitre` validates. That is the #299 failure class: a `prepare` input
added to the oci-image build was forwarded by `publish.yml`'s two legs
and missed by `continuous.yml`, and the divergence surfaced as a red run
on a board, found by a human — the detection method this org keeps trying
to retire (#305).

The contract is therefore declared **once, at the declaration**, not at
the call sites that consume it. Every input and secret of a
locally-called `workflow_call` workflow carries a forwarding class:

- `# forwarding: universal` — every local caller must set the key. Any
  value counts, literals included: the repro leg's `repro: true` and
  repro-check's `smoke-test: ""` both satisfy it, and both *say* what
  they mean instead of leaning on a default.
- `# forwarding: discretionary — <reason>` — omission is legal; the
  default is the contract. Orchestrator-owned knobs (`repro`, `dry-run`,
  `ref`) live here.

An **unmarked input fails the gate**, so the classification #299
silently skipped is structurally unskippable at authoring time.
Consumer-surface workflows whose defaults *are* the API (`publish.yml`,
`verify-release.yml`) declare `# forwarding-default: discretionary`
once, file-level; a file-level default is never allowed to be universal.
The marker is a comment because GitHub's `workflow_call` schema rejects
extension fields — the platform ceiling, not a preference; the same
trade the `capability-boundary:` marker already makes.

`lint:input-forwarding` enforces both halves in `ci` — deterministic,
tracked files only — and names each missing key by caller, job, kind
and name. The interlock that closes the chain may not be "simplified"
away: the lint forces the forwarding line while **arbitre**, ahead
of it in the same gate, forces the caller-surface declaration any
forwarded `${{ inputs.* }}` refers to. Scope is local
`uses: $/` call sites only — cross-repo consumers pin the archetype
entry points and never reach the class builds directly.

### The capability split

The boundary is between **jobs that run caller-supplied code and jobs that
do not**, and it falls inside this repository rather than between
repositories:

| Job | Caller code | Holds |
| --- | --- | --- |
| `build-*`, per artifact class | yes | `contents: read` |
| verify, publish, attach | no | `contents: write`, `packages: write` |
| `sign.yml` in `signer` | no | `id-token` + attestation writes |

Keeping `contents: write` out of a build job is not about token scope: that
token is the caller's own, over the caller's own repository, which the
caller could grant itself regardless. It is about **ordering**. "Attestation
happens last, and only on proof" is enforceable only while the job that
publishes cannot be reached from caller code — the SLSA L3 *unforgeable*
requirement doing real work rather than ceremony.

- Every phase-2 job refuses non-tag refs and refuses a tag whose version
  disagrees with the manifest (tag must point at the release-PR merge
  commit).
- Releases stay **drafts** until phase 2 finishes; immutability applies at
  publish, and a dead run leaves nothing public.
- **Attestation happens last, and only on proof.** A signature made before
  the published bytes are verified asserts something false, permanently.
- Registries use trusted publishing (OIDC) only; token publishing is
  disabled per crate/package once flows are proven. A crate's first publish
  is manual (crates.io limitation).
- Signing goes through **`signer`** — named for what it does, not for
  SLSA's `builder.id` field, which means "whoever generated the
  provenance" and has misled this project more than once. The shared build
  workflow hashes what it produced, the orchestrator passes the subject
  manifest on, and the caller-code-free workflow in `signer` signs it —
  never the artifacts themselves, and never a checkout of anyone.
  One certificate identity for every org artifact; `id-token: write` lives
  there and never here.
- The version DOI is minted by [`mint-doi.yml`](../.github/workflows/mint-doi.yml)
  through Zenodo's REST deposition API — after the release is published,
  after proof, like everything else. (The webhook flip-switch integration
  is deliberately not used: webhooks are Scorecard's one Critical-risk
  check, and the REST job is token-auth and in the pipeline where its
  failure is visible.) `ZENODO_TOKEN` is an organisation secret readable
  by all organisation repositories — one production token, no per-repo
  grant, and a citable repo declares `mint-doi: true` and nothing else.
  There is no sandbox lever (#316): the lab's rehearsal releases mint
  real version DOIs under its one concept record — that pile-up is the
  design, because a rehearsal against a mirrored sandbox API never
  proves the path the permanent record takes.

There is one shared build workflow per **artifact class** — `rust-crate`,
`rust-binary`, `go-binary`, `oci-image`, `wasm-npm`, `pgrx-extension`,
`source-archive` — and callers
declare inputs, not steps. An earlier draft of this document kept
publish workflows per-repo,
on the grounds that pgrx matrices and musl statics were legitimate quirks.
They are class-shaped, not repo-shaped: a matrix belongs to the class that
needs one, and a repository that wants a different one is a design question
for this document. Keeping them per-repo also forfeited Build L3, since the
route to it is precisely that the signing identity sits behind a workflow
no caller controls.

Hardening is therefore a property of the shared workflows rather than a
skeleton every repository copies and drifts from: `permissions: {}` with
job-scoped grants, every `uses:` SHA-pinned under the organisation's
`sha_pinning_required` policy, tool caches disabled in any job whose
output is signed, and the evidence bundle — one checksum filename, one SBOM
format, Sigstore bundles — attached to the release in the shape Scorecard's
Signed-Releases check recognises.

### The cold-build rule

Caches are unattested, writable-from-any-branch inputs injected straight
into the build — cache poisoning is the classic attack provenance does
not capture. The rule (#117): **caches are permitted only where nothing
is signed or published**: in the gate, where a human is waiting, and in
a scheduled run that signs and publishes nothing, such as the mutation
run and the nightly fuzz searches (#3158, #3530). Every path that signs
or publishes builds cold; the runner image is a named pin (`[shards.images]` in
`mise/gate-shards.toml`, rolled by Renovate as a visible diff); the
toolchain — components included — is
fully installed before any task runs, which is also what retired the
rustup-race serialization (`wait_for`) from the belt. `lint:cold-attested`
enforces the rule mechanically: every cache declaration carries its own
`unattested-path:` marker saying why its path signs nothing, or it fails
the gate. The marker is a comment line whose first token is the marker,
first in its block, sitting directly above the step it authorises — and
it authorises that step alone (#676), so prose about the convention
cannot read as an exemption and one marker cannot carry a file. An
action holds no cache, under any marker: it has no path of its own
(#3124). Base
images are digest-pinned (`lint:from-digests`) and approved before use,
by the mechanism that fits whose bytes they are (tabulated in
[`build-track.md`](build-track.md)), and the verifier is stele
throughout (#1377): `stele verify base`, judging under
`slsa/policy.json`'s `evidence.baseImages`. `base-attest.yml`
runs it over the canon's own pgrx build environment, each pinned
postgres base's upstream provenance, and signs that verification, which
the pgrx build legs verify fail-closed. For a caller's `FROM`, the
oci-image class's `bases` job runs it over every reference the
Dockerfile pins, once and before any leg builds (#715): a base under
the org's ghcr prefix must carry the org signer's provenance at the ref
its tag implies, and an official image the policy's `upstream` list
declares must carry upstream provenance naming its source. And
`audit:attestations` proves weekly that nothing published lacks its
evidence set — the difference between "we attest" and "nothing ships
unattested".

### The repro gate

Every irreversible step — the crates.io upload (yank-only), the npm
upload (72-hour unpublish window), every ghcr tag, every append-only
Sigstore entry, the release itself — sits downstream of a full-width
bit-for-bit proof (#118): each class builds twice, independently, in
the same run, and the `repro-gate` job compares them with one
`stele verify repro` call in its pre-release form (#1376): sha256
subject manifests for the file classes and per-arch (oci) /
per-major-index (pgrx) digests for the image classes, each class's
shape declared by its `subjects` in the policy. A mismatch is a
typed finding per artifact and fails the release
outright; there is no warn-and-ship path, because a warn path converts
the control into a log line. Skew-proofing is free by construction:
both builds resolve at the caller's pinned SHA in one orchestrator
run, so a mismatch can only mean *nondeterminism*.

The rewiring this required: the registry publishes were extracted from
their build workflows (`publish-rust-crate.yml`, `publish-wasm-npm.yml`
— trusted publishing survives because both registries pin the CALLER's
entry filename, `workflow_ref`, never `job_workflow_ref`); image
builds stop after untagged digest pushes, with the oci index assembled
exactly once post-gate and pushed by digest, untagged
(`assemble-oci-index.yml`), and every tag — the oci index's and the
pgrx per-major ones — applied by manifest PUT (`tag-images.yml`),
digest preserved by construction. Rebuild legs
skip smoke tests — the gate proves bytes; the first build already
proved behaviour — and upload nothing matching the `release-*` glob
that attach fans in on. The scheduled `repro-check` stays apart: it
rebuilds the latest release from cold, at the release's own tag, which
the release-time gate does not cover. And nothing here ever claims
`SLSA_BUILD_REPRODUCED` — a same-platform rebuild can never earn it,
by design ([`tooling-verdicts.md`](tooling-verdicts.md)).

**Where the tags sit: last** (#1280). Downstream of the gate is not
enough, because everything downstream of the commit point runs side
by side: the crates.io and npm uploads, the image index push, and —
until #1280 — the image tags. When one upload failed, the others had
already gone out, and edtf's v1.3.2 and v1.3.3 burned at crates.io
leaving `1.3.2-pg*` and `1.3.3-pg*` images anyone could pull: a
database built from one is on an extension version with no
`ALTER EXTENSION UPDATE` path, because upgrade scripts start only from
released versions. A registry tag is a name for bytes already
uploaded, gated and signed, and nothing before `attach` reads one —
every pre-attach reader (smoke, facts, scan, SBOM, the signers) uses
the digest — so both tag jobs need `attach` and run only once the
release is out. `lint:release-phases` holds that edge. The verdict
jobs that prove the tag binding wait for the tag job in turn.

What a burn can therefore leave on a registry: crates and an npm
package (both irreversible, and published before `attach` because the
verifier must fetch the published bytes to prove them), and **untagged**
image digests — no name, not listed, and the registry's to collect. If
a tag job fails *after* `attach`, the release is published and its
tags are missing: a red run with an idempotent re-run, never a burn,
because `burn-record` keys on `attach`.

### The verdict beside the evidence

Every claim the org signs beyond build provenance travels through the
same one file in `signer`, varying only a predicate type drawn from the
allowlist inside it — that case statement is the org's entire signing
surface, enumerable by reading it. The first such claim is the **artifact
VSA** (`slsa.dev/verification_summary/v1`), and one workflow performs
every check it rests on:
[`verify-release.yml`](../.github/workflows/verify-release.yml), a job
that runs no caller code, invoked twice per release. In **bytes** mode
(before the signer, registry classes only) it pulls the published bytes
back from the registry and proves them against the built digests — its
output manifest is what the signer attests. In **verdict** mode (after
the release publishes — see below) it re-proves
the subjects, then opens the evidence it is about to summarise: it
fetches
the attestation bundles for every verified digest from the same API a
stranger would use, verifies each cryptographically against the org
signer identity derived from the canon tree's own `sign.yml@<sha>`
`uses:` pins — the tree's single statement of the trusted signer, the
same derivation the `verify-signed` action performs (#314). There is
deliberately no second copy: the former `security/signer.pin` file
needed its own Renovate regex manager, whose URL package name the
first-party group could not match, so every signer bump split into two
branches — `uses:`-only and pin-only — neither able to pass
`lint:signer-pin` alone (#316 finding 2; before that, the manager's
in-file marker destroyed itself on its first bump, #279). The lint now
enforces that every `uses:` line agrees on one digest and refuses the
pin file's reintroduction, so the split state is unrepresentable. It
then checks `builder.id`
names the signer, asserts `buildType`
and `externalParameters` against the policy, the build's ref among
`build.refs` (#210 — all four of `verifying-artifacts`' comparisons),
holds the source revision to the commit the tag points at, and checks
the provenance subjects equal the verified manifest exactly. Only then
does it assemble the predicate — `verificationResult: PASSED` is
unreachable unless both loops passed, `inputAttestations` is appended
inside the loop that verifies each bundle (complete by construction),
`policy` carries both the canon URI and the `gitCommit` digest of the
tree that rendered the verdict, and `slsaVersion` says 1.2 (#208). The verdict is
not asserted beside the verification; it is the verification's return
value. The signer then signs it over the same verified digests.

The provenance bundle is the *evidence*; the VSA is the *verdict*. A
stranger who trusts the org's policy gates on the verdict's one-liner
(see the runbook); a stranger who does not still has the evidence to
re-derive from — which is why the VSA never replaces the per-class
bundles. Dry-runs skip it, and verdict mode refuses a
dry-run on its own: a rehearsal must never sign "PASSED".

**A release tag carries a source verdict of its own** (#1350,
stele#468). The release verdict speaks for the artifacts; nothing in
it names a source level. So `verify-release.yml` has a third mode,
**source**, which `publish.yml` calls once per release, after the
signers and before `attach`, never on a dry-run. `stele emit
source-vsa` runs there:

- it proves the tag under the policy's `tags` section;
- it finds the chain link at the tag's own commit in a fetched
  history;
- it copies that link's level into a VSA whose subject is the commit,
  with the tag in `sourceRefs`;
- it signs the VSA under this workflow's identity and proves it as a
  stranger would.

It reads no release, which is what lets it run while the release can
still take an asset. `attach` ships the envelope as the asset the
policy names (`evidence.sourceVerdictBundle`). Each verdict
leg then reads that published asset back, and `stele emit vsa`
refuses unless it binds the commit the release's own provenance
names. A release before its repository's start (`releasesFrom` in
`slsa/policy.json`) is not judged, and `audit:attestations` holds
every release from the start on to the asset. A stranger reads it
with `stele verify source-vsa` ([runbook](runbook.md), the verdict
recipe).

**Every class gets a verdict, and every verdict runs after publish**
(#209). Three proof shapes feed one manifest: registry artifacts are
pulled back by stable URL (crates.io, npm); release assets are pulled
back from the published release's download URL — publishing is what
makes that URL exist *and* what makes the release immutable, so the
proved bytes are exactly and permanently what a stranger fetches;
images are proven by **tag→digest binding** — content addressing
already proves an image's bytes, and re-hashing a fetched blob would
prove nothing, so the verdict asserts the one mutable claim instead:
that the tag the release advertises resolves in the registry to the
attested index digest, with the provenance then opened `oci://` at
that digest. The policy claims exactly what was checked, per shape,
nothing more.

Because verdicts follow publish and publishing seals the release,
**VSAs live in the attestation store alone** — the store the verdict
job itself reads evidence from, and the store the runbook's consumer
recipe queries. `audit:attestations` closes the loop weekly: every
subject covered by a release's own provenance bundles must carry a
store-resident VSA, from its repository's start on (`releasesFrom`).

OpenVEX travels the same surface and **is** emitted: `vex-attest.yml`
signs one statement per merge (subjects derived from published SBOMs)
and `stele derive vex` derives each release's own concrete VEX
from the dependency-keyed decisions in `security/vex/` — the
blast-radius query (#106, closed) is what makes an honest `not_affected`
possible at org scale. Source provenance deliberately does not route
through `sign.yml` at all — the source track's git-notes convention needs
`contents: write`, the one grant the signer must never hold — and gets
its own org-owned standalone workflow, per-repo and live since
2026-08-12 (`source-track.md`).

### Images build on native hardware

Every architecture is built on a runner of that architecture. No QEMU, and
therefore no single `platforms: linux/amd64,linux/arm64` build: emulation
tests the image on the wrong machine, and an image that passes under
emulation has not been shown to work where it will run.

**Build and push are separate steps**, for a reason that is easy to miss:
a combined build-and-push has no moment at which a testable image exists
un-published. The image is built and loaded, proved to boot and to do the
one thing it exists to do, and only then pushed. The manifest list is
assembled from the per-architecture images afterwards, and the published
bytes are pulled back **by digest** and proved again before anything is
signed — a signature must assert something demonstrated of the artifact a
stranger will pull, never of a local twin.

Both rules were arrived at independently in three repositories before
being promoted here.

**The smoke test runs with the caller's pinned Rust, where one is
pinned** (#2970). One `smoke-test` executable runs in both jobs, on the
loaded image and on the published bytes, and both run it through one
composite action, `.github/actions/image-smoke`. The action reads the
`rust` pin from the caller's mise config (the first entry of a list),
installs it, refuses a file that is not executable, and runs it with the
image reference as `$1`. No other tool is promised, and a repository
that pins no Rust gets none installed.

**The compile lives outside the Dockerfile** (#295). The repro gate
measured the containerised cargo build nondeterministic — while the
rust-binary class built the identical crates bit-for-bit under the
belt's pinned toolchain in the same runs. The distinction was never
the code; it was the second, tag-pinned toolchain inside BuildKit.
So the binary is built natively per architecture in the caller's
mise-pinned toolchain, under the same reproducibility flags as the
rust-binary class, and the Dockerfile is pure assembly — a
digest-pinned or `scratch` base plus a COPY of bytes the job just
built. Nothing nondeterministic remains inside the image build, the
repro leg builds the same way, and one toolchain serves both classes.
A Dockerfile that compiles is the failure mode, not a style choice.

**The caller declares the crate, it does not write the recipe**
(#775). `binary-crate: crates/<name>` names the crate whose binary the
image ships, and the class builds it through `belt rust-build` —
the same definition `build-rust-binary.yml` runs, so the pinned
toolchain, `SOURCE_DATE_EPOCH`, `CARGO_INCREMENTAL=0`, the path remap,
the preserved `cargo-auditable` section, `CARGO_PROFILE_RELEASE_LTO=fat`
and the inventory plan (#537) are one statement rather than a recipe
every consumer rewrites. The
binaries land at `<context>/dist/<name>`, mode 0755, named as cargo
names them. The measurement that decided it: the org's two image
consumers had written the same twenty-five-line prepare script with
one binary name changed, and *neither emitted an inventory plan* —
which is why a repository releasing through the oci-image class alone
could not publish at all (#773). The plan the class now emits names
the document `sbom-image-<package>` and the artifact
`<package>-image`: the prefix says what the artifact IS (an image),
the params say what it is MADE OF (a cargo closure), and the distinct
names are what let one crate ship as a binary and inside an image
without two documents claiming one artifact.

**An image holds the licence texts it owes** (#3449), as every artifact
does ([below](#an-artifact-carries-the-licences-of-what-is-in-it)).
Every image keeps the repository's own texts at
`/usr/share/licenses/<repository>/LICENSES/`. An image whose caller
declares `binary-crate` also keeps the notices of what is compiled into
that binary, beside them in `THIRD-PARTY-LICENSES/`. `belt rust-build`
puts both directories beside the binary, and the Dockerfile copies them
in:

```dockerfile
COPY dist/LICENSES/ /usr/share/licenses/<repository>/LICENSES/
COPY dist/THIRD-PARTY-LICENSES/ /usr/share/licenses/<repository>/THIRD-PARTY-LICENSES/
```

An image that compiles nothing copies the tracked directory:
`COPY LICENSES/ /usr/share/licenses/<repository>/LICENSES/`.

The Dockerfile is the caller's, so the class holds the result and not
the means. Once the image is built, `belt image-notices` reads what it
owes out of it, and an image where a directory is missing or holds no
file is refused by path, before anything is smoked or pushed.

The class cannot know what a Dockerfile copies, so two rules are
review's. A Dockerfile that copies an org artifact's files copies its
`/usr/share/licenses/<name>/` with them, under the same name, so two
artifacts' texts never overwrite each other. And a base image and the
distribution's packages carry their own texts (Debian's are at
`/usr/share/doc/<package>/copyright`), which the image owes nothing
more for and a Dockerfile must not delete.

`prepare` remains for materialisation a declaration cannot express,
and the two are refused together — a caller with two answers to "what
goes in the context" gets an error in seconds rather than an image
built from whichever ran last. What a declaration cannot carry is a
repository's own compile-time environment: a `prepare` script that
exported, say, a build-revision variable for `option_env!` has no
declarative equivalent, and the replacement is the runner's own
`GITHUB_SHA`, which every build step already carries and which is
identical on both repro legs. Nothing new is invented for it.

**Two shapes are two classes** (#843). A crate-built image owes an
`sbom-image-*` document and a Dockerfile-only image owes nothing, and
an obligation cannot be declared conditionally: `assetPrefixes` names
what a class owes, and takes no predicate. So `slsa/policy.json`
declares two: `oci-image`, which owes only its attestation bundle, and
`oci-image-crate`, which owes the same bundle plus the planned
`sbom-image-` prefix. The class is the unit of obligation, and teaching
the schema to carry a predicate would have re-implemented class
membership inside an obligation — a second vocabulary for a fact the
class name already carries.

The caller declares neither. It declares `oci-image` and it declares
its `binary-crate`, and `publish.yml`'s guard job derives which class
that IS — once, from the same fact that decides whether the image leg
emits a plan at all. That one derived list is what the pre-publish
plans judgment reads and what the evidence manifest declares, so a
release cannot pass one and red the other, and there is no second
caller declaration to drift against the first. Existing crate-built
image repositories convert at their next publish; their published
manifests keep saying what was true when they were written.

The pgrx extension images are the same ruling one class over (#1168).
A pgrx release ships tarballs and per-major images, built by different
legs and judged by separate verdicts, and they owe different things:
the tarball leg consumes the pinned base images and claims them, while
the image leg is `FROM scratch` plus a `COPY` and claims none. So the
guard declares `pgrx-extension-image` beside `pgrx-extension` whenever
an extension is requested, and the evidence manifest attributes each
per-major index to it. Under one class name the audit would demand the
base-image claims of an artifact whose verdict correctly makes none.

**What a registry holds is stated, not recovered** (#1168). An image
index, a per-major extension image and an npm tarball have no file
among the release's assets, so `checksums.txt` cannot pin them and an
evidence manifest listing only assets left an image-only release
naming no artifact at all. Each leg that publishes to a registry emits
a `registry-subjects` output — the digest and the name its signer
attests — and `attach-release.yml` hands them to `stele emit manifest`,
which writes one `registry-subject` entry each (manifest schema 5). The
Monday audit reads its subjects from there. A rehearsal publishes to no
registry and claims nothing.

What this ends is a silence. Before it, the crate-built plan was
shape-, conflict- and drift-judged but never obligation-judged, so a
repository that stopped publishing its `sbom-image-*` document reded
nothing at all.

### A declared obligation needs a declared producer

**The source crate names itself apart from the binary** (#833). The
`rust-crate` class declared the planned `sbom-cargo-` prefix from
machinery `1.42.0` and no build leg ever emitted an inventory plan for
it, so any release declaring the class refused pre-publish — correctly
— in `stele assert plans`. Forty canon releases rode past the
inconsistency before edtf v1.3.1 met it.

`build-rust-crate.yml` now emits the plan, over the very tarballs
`cargo package` wrote and `cargo publish` will upload: the set is
exactly the members crates.io will receive, a pgrx extension
included (below), and the subject manifest is hashed from the same
listing, so the planned set and the signed set cannot differ.

**What a Rust release leaves out is derived, and publishing is Cargo's
`publish` key** (#1273, #2966). A pgrx extension builds only inside its
Postgres container, so no runner-side job can compile it. Which member
that is, cargo's own account of the workspace says: one that depends on
`pgrx` and declares `pgNN` features, by the definition the gate uses
(`belt/gate_surface.py`). No caller names it, so a renamed crate leaves
no stale name behind. The `rust-binary` class builds cargo's default
members, what a bare `cargo build` builds, less any extension among them
(#3330). In the `rust-crate` class an extension is left out of
`cargo test` and of the verified `cargo package`, and a second `cargo
package --workspace --no-verify`, run only when the workspace has such a
member, writes its `.crate` without compiling it; that run rewrites
every verified crate too, and the step fails unless each comes out
byte-identical. Its compile check is the class that owns it.
`publish-rust-crate.yml` takes no input: it publishes every workspace
member whose `publish` key names crates.io, which is what `cargo publish
--workspace` does by itself. A member that must not publish says
`publish = false` in its own manifest, as any Rust project would: that
a job cannot compile a member says nothing about whether it ships. A
publish stub that still states the removed `exclude` input is red in
`lint:gate-surface`, because GitHub would refuse it only at the next
release tag.

**The subjects are what crates.io receives, from one definition**
(#1310). `cargo package` does not read the `publish` key: it writes a
`.crate` for a `publish = false` member too, and the class once hashed,
planned and uploaded that crate as a release subject, which the
verifier then fetches from `static.crates.io` and cannot find, after
the release's other crates are public.
`belt/release/crates_io_members.py` is now the one answer to "which
crates does this release ship": the workspace members whose `publish`
key names crates.io (unset means any registry). The Package step
removes every packaged crate it does not name, one log line each,
before anything hashes it, and fails by name on one it names that
cargo did not write; the publisher uploads the
same set. A member that does not publish is still tested and still
verified by `cargo package`; only its `.crate` leaves the subject set.
The verifier is not taught to skip a crate crates.io does not serve:
a crate that failed to publish would read the same.

**A fuzz harness is outside every release class** (#2960). A cargo-fuzz
harness is a member of the repository's one workspace (#2930), and a
default member unless the workspace says otherwise, and the
`rust-binary` class builds the default members while the `rust-crate`
class tests and packages the whole workspace. Without a rule a release
builds, tests and ships it: release-lab's fuzz target as a signed binary
with an SBOM of its own, while edtf's release fails, its harness
compiling only under the `fuzzing` cfg cargo-fuzz sets. It is test
tooling for whoever clones the repository, so no class ships it.
`belt/release/exclude_flags.py` is the one answer to "which members does
a release leave out": each pgrx extension, and each member carrying
cargo-fuzz's own marker. `belt rust-build` leaves them out of the
default members it builds, so a harness is not built, staged or planned;
`belt package-crates` takes the verified `cargo package`'s scope from it;
and `belt exclude-flags` sets the same members as the `EXCLUDE_FLAGS`
that the `rust-crate` class's `cargo test` reads.
`belt manifest-version`, which refuses a tag that is not the workspace's
version, does not ask a harness for its own (#3385).
The second, unverified `cargo package` run, which packages the pgrx
extensions, leaves each harness out too, and a harness alone does not
start it: a harness may depend on its crate by a bare path
(`docs/dependency-track.md`), which `cargo package` refuses. A
`publish = false` member that is neither is not left out by that key: a
binary that ships as a release asset need not publish to a registry. A
workspace whose test tooling has binaries keeps them out of its release
with `default-members` in its root `Cargo.toml` (#3330).

The document is `sbom-cargo-<package>-crate` and the artifact
`<package>-crate`. The suffix is not decoration. `sbom-cargo-` is also
`rust-binary`'s owed prefix — both classes ship a cargo closure — so a
repository releasing both would plan one package twice under one
document name. Measured against stele v0.19.1, both halves: two entries
on `sbom-cargo-edtf-cli` refuse pre-publish with `plan-conflict:
document "sbom-cargo-edtf-cli" is claimed by two different plans`, and
two inventories describing the artifact `edtf-cli` refuse again at the
union with `two documents describe edtf-cli — one artifact, one
inventory`. So the class names its document the way the pgrx cells name
theirs `<crate>-pg<major>` inside one prefix: the prefix says what the
artifact is MADE OF, the suffix says which artifact it IS.

**And the join is linted** (`lint:plan-producers`). The obligation table
and the emitting legs are two committed files; nothing compared them,
which is the whole reason a class could owe a document nothing produced
for forty releases. The task now reads both and refuses three ways: a
planned obligation no leg produces, a leg emitting under a prefix its
class never declared, and a prefix renamed on one side only. Each
producer declares itself in a marker beside the place its class name is
written — `# plan-producer: <class> <prefix>` — and the marker is held to
the two files around it: the class must declare that prefix as planned,
and the set of prefixes markers claim must equal the set the legs
actually emit, so a marker cannot outlive its producer and a producer
cannot arrive without one. The class is declared rather than derived
because one producer deliberately does not state its class at all: the
image leg is GIVEN `oci-image-crate` by `publish.yml`'s guard (#843), so
its marker lives there, beside the one place that name is written.

The lesson is the one worth keeping. This defect was called
unforeseeable and it was not: a two-file set difference had one
inconsistent row in it the whole time. Before reaching for "only a real
release could have found this", ask what static check would have caught
it — declaration ↔ producer agreement is always lintable.

### Image metadata: one map, resolved once

Every image the org publishes carries the `org.opencontainers.image.*`
facts as config labels on each per-architecture image and as annotations
on the index. The rule that makes them trustworthy: **every fact is
resolved once, before anything builds, and builds consume the map without
deriving anything** (`stele derive facts`, run by the `facts`
job in `publish.yml` and `continuous.yml`; the mechanism spec lives in
stele). A per-build derivation is a
drift surface, and a late derivation is a late failure — the predecessor
of this design stamped every extension image's `created` with a canon
commit's timestamp, because the deriving job's only checkout was canon.
Under this design that bug is unwritable.

Facts derive from exactly three sources — the guard-proven ref, in-tree
metadata at that commit, and the GitHub API's view of the repository —
and split into two kinds:

- **Provenance** — never caller inputs, validated, fail-closed:
  - `revision`: the full 40-hex SHA the tag points at.

  - `version`: the guard's own output; the continuous archetype's map
    simply never contains it.

  - `source`: `server_url/repository`, verbatim case, no trailing slash,
    no `.git` — one canonical rendering.

  - `created`: the released commit's committer time, RFC 3339 UTC — the
    same instant is exported as `SOURCE_DATE_EPOCH`, which BuildKit
    propagates into the config and index `created` fields, so every
    timestamp surface is a function of one resolved value and none is
    wall clock.

  - `licenses`: **precedence chooses which declaration speaks; SPDX
    validation makes speaking safe.** `[workspace.package].license`,
    else `[package].license`, read with taplo, never grep; a repository
    with no manifest falls to `GET /repos/{o}/{r}/license?ref=<sha>` —
    Licensee reading the actual LICENSE file. The tiers are deliberately
    *not* cross-checked against each other: the manifest field is the
    author's declaration and the API is a lossy heuristic that flattens
    `MIT OR Apache-2.0` to a single id, so they are not independent
    statements of one fact. Every expression must satisfy the SPDX
    grammar and id lists via an adopted SPDX library (stele's
    facts resolver — the vendored id list and its freshness alarm are
    retired with it). `LicenseRef-*` (dangles outside an SPDX
    document), `NOASSERTION`, `NONE` and non-canonical spellings are
    refused.
    Ecosystems beyond Cargo are unbuilt branches of this contract, added
    at the manifest-read only, when a real repository needs one — the
    version-source rule applied to licences.

    Measured, so the fallback tier's behaviour is not a surprise on
    release day: the API **does** honour a commit SHA (`cli/cli` answers
    `MIT` at branch and at SHA alike). A `NOASSERTION` answer means
    genuine ambiguity in the tree, not a broken ref — a two-file
    `LICENSE-MIT` + `LICENSE-APACHE` layout returns it, while
    `?ref=<default branch>` returns the repository's *cached, flattened*
    licence field, which is the one value this contract must never
    adopt. Refusing is therefore correct, not an obstacle to route
    around. **A manifest-less repository that ships images must carry a
    single unambiguous licence file, or declare its licence in-tree**;
    `monumental-archive-db` is that shape and wants checking before its
    first canonical release rather than at it.
- **Editorial** — `title` and `description`: caller inputs
  (`image-title`/`image-description`), defaulting to the repository's
  name and description, **omitted when absent** rather than emitted
  empty. Registry UI garnish; machinery to prevent a wrong one buys
  nothing.

Where a manifest declares `repository`, it must **equal** `source` —
those two *are* independent statements of one fact, npm trusted
publishing already dies on their mismatch at publish time (after images
are pushed), and a transferred repository's stale field is exactly what
this converts into a five-second failure with the remedy named.

An empty value is a failure, never a fact: a present-but-empty
annotation reads as set, which is worse than absent. That is
deliberately stricter than the OCI spec, which permits empty values.

Two properties belong to the remote object and stay checks rather than
construction. The per-arch push exporter sets `oci-mediatypes=true`: the
exporter default is `false`, and a Docker-mediatype manifest makes
`imagetools create` assemble a Docker manifest list, which has no
annotations field — buildx then drops index annotations **silently**
(docker/buildx#1965; the flag also predicates a buildx ≥ 0.12 floor,
asserted rather than assumed). Measured honestly: the images published
*before* this change already carried an OCI index, so on this path the
annotations were absent because nothing ever passed `--annotation`,
not because a manifest list swallowed them. The flag makes the media
type a guarantee rather than a property we happened to get, which is
what the assertion below is entitled to rely on. So
`stele assert image-facts` runs at the existing pull-back points and
asserts, of the published bytes by digest: the index media type is
OCI, the index annotations **equal** the map, and every per-arch
config's labels equal it too. Equality, not presence — presence lets a
wrong `revision` through, which is worse than a missing one. The
mechanism and its tests live in stele (stele#39 for the port record);
the env contract (`IMAGE`, `DIGEST`, `FACTS`) is unchanged from the
bash it replaced.

The artifact Dockerfile carries no `LABEL`s, deliberately: a `LABEL`
would be a second mechanism for the same facts, and whether a `--label`
overrides a same-key Dockerfile `LABEL` is unspecified CLI behaviour.
One map, generated identically at every surface; adding a key is a line
in the resolver, not an edit in three workflows.

### The source archive is an artifact class like any other

`source-archive` is for repositories whose deliverable is their own
content — the canon itself above all. The build is `git archive` of the
release tag, which is deterministic by construction (tree-object bytes,
commit-date mtimes); the build job proves it anyway, building twice and
refusing a digest mismatch. Like binaries there is no registry to pull
back from: the archive becomes a release asset, GitHub's release
attestation binds tag, commit and asset digests at publish, and the
signed subjects are the same bytes the attach job uploads. This is an
*artifact* claim — "this tarball is the tree of this tag, built by this
workflow" — not a SLSA Source-track claim about review and history;
those live in git notes, are contemporaneous with pushes, and remain the
standup tracked in #120.

### An artifact carries the licences of what is in it

A licence asks for its text and its copyright notice to travel with the
work, and a Rust or Go program has its dependencies compiled in. So an
artifact that holds compiled code holds two directories beside it
(#3416), which `belt/release/notices.py` writes for every class, handed
the half of the language it ships (#3446):

- `LICENSES/`: the repository's own tracked `LICENSES/`, whole.
- `THIRD-PARTY-LICENSES/<name>@<version>/`: one directory for each
  package of another project compiled in, holding that package's own
  licence and notice files, unedited. A crate that is not from crates.io
  has where it is from after that, `<name>@<version>@<source>/`: cargo's
  own word for a git repository or another registry, percent-encoded, or
  `path`. Two crates of one name and version from two sources build into
  one program, and each keeps its texts.
- `THIRD-PARTY-LICENSES/_toolchain/`: the notices of the language's
  standard library, from the toolchain that built the artifact.
- `THIRD-PARTY-LICENSES/_texts/<id>.txt`: the full text of each licence
  the packages declare, from the canon's `mise/licence-texts/`.

`belt rust-build` fills its stage this way before it compiles, so every
class that builds a Rust binary through it has both. A pgrx extension is
compiled inside a container that is promised no Python, so `belt
cell-notices` fills its stage on the runner, at the caller's same Rust
pin, for the cell's one major and architecture (#3448). PostgreSQL's
header code is compiled in too, and it is no crate: the container copies
its notice from the `postgresql-server-dev-<major>` package it built
against, to `THIRD-PARTY-LICENSES/postgresql@<package version>/copyright`
(`release/pgrx/server-notice.sh`), and refuses the build where the
package left none. What is compiled
in is cargo's own answer (`belt/release/notices_rust.py`):
`cargo tree --locked` for the leg's target and the build's features, over
normal dependencies from the packages shipped. A crate only a build script
or a test needs is not in the binary. What each crate is comes from
`cargo metadata`, and the graph that prints decides nothing: it is the one
cargo locks, which keeps an optional dependency that is off where a feature
names it weakly (`dep?/feature`), and no artifact holds that crate (#3974).
Two crates of one name and version are carried where both are built, and
where only some of them are the release is refused, since cargo does not
tell which. The standard library's notices are the
toolchain's `COPYRIGHT-library.html`. A `*-linux-musl` binary links musl
in, from the toolchain's own `libc.a`, and no file of the toolchain holds
musl's notice (#3612). So the canon holds it, one file a version, as
musl's release has it: `mise/toolchain-notices/musl/<version>/COPYRIGHT`.
The release reads the version that `libc.a` states and carries the file
for it to `THIRD-PARTY-LICENSES/musl@<version>/COPYRIGHT`, with MIT's
full text among `_texts/`. A version the canon holds no file for refuses
the release, naming the path to add, and so does a library that states no
version or more than one.

**A package's own files** are those anywhere in its source whose name
starts, in any case, with `licence`, `license`, `copying`, `notice`,
`copyright`, `unlicense` or `patents`, every file under a directory of
such a name, and the one a crate's manifest names as its
`license-file`. Each is carried at its own path, since a package holds
other projects' code below its root with that code's own notice. A
`license-file` outside the crate, as a workspace's own is to its members,
is carried at the crate's root under its own name, where `cargo package`
puts it. A file of that name already there stands, as cargo has it, with
a warning where the two are not one text. Nothing
reads them to say which licence they are, or whether their code is
compiled, so a fixture's licence is carried too.

**A package has a licence file of its own** where one of those is at the
root of its source, or under a directory of such a name there, or is the
`license-file`. One deeper down is for the code beside it, and a file of
source code (`licenses.rs`) is none: both are carried and do not count.

**A package with none of its own** refuses the release, by name and
version, until the repository being released tracks its text. It is
learned on the pull request that brings the package in, before any
release: `lint:notices` asks the builds' own functions for each target of
each class `.github/canon.toml` declares, and names every package that has
none (#3853). The remedy:

1. Copy the licence file from the package's own repository, at the
   version the lock resolves, to
   `THIRD-PARTY-LICENSES/<name>@<version>/` at the repository's root, or
   the directory the refusal names for a crate from another source.
2. Keep each file's name as its source has it, since the name decides
   what `REUSE.toml` says of it (CONTRIBUTING.md, "A copied fixture
   keeps its source's licence"):
   - `LICENSE`, `LICENCE` or `COPYING`, in capitals, alone or with a `-`
     or a `.` directly after it (`LICENSE-MIT`, `COPYING.LESSER`): reuse
     does not cover the file, so it takes no annotation and adds no text
     to `LICENSES/`.
   - Any other name (`NOTICE`, `COPYRIGHT`, `UNLICENSE`, `PATENTS`,
     `LICENSE_APACHE`, a lower-case `license`): annotate the file in
     `REUSE.toml` with `precedence = "override"`, quoting the package's
     own copyright line and licence, and add that licence's text under
     `LICENSES/`.

A version bump of that package refuses the release again, naming the
version that is tracked, until the directory follows it. A licence the
canon holds no text for refuses it too: its SPDX text is added to
`mise/licence-texts/` here, from
[spdx/license-list-data](https://github.com/spdx/license-list-data).
`lint:notices` names that too. The standard library's notices, and musl's,
are the build's alone to ask for: they are read from the toolchain that
builds the target, which a clone does not hold.

### Binaries build on native hardware too

`rust-binary` ships statically linked musl binaries for Linux and native
binaries for macOS and Windows, each built and smoke-tested on a runner
of its own platform. The caller's smoke test runs the binary that ships,
so the musl legs prove the statically linked binaries actually execute, which is
the property the shipped artifact claims. The class runs no test suite
(#3330): the suite is the gate's, run before the merge as the
repository's own `test` task, with the repository's tools, on the
platforms the repository names. The target list is validated
against canon by a plan job that *emits* the build matrix: a typo in a
target name fails the release rather than silently building three
platforms instead of four, and the collect job refuses a partial set.

**Windows is the fifth target, and a release names it** (#3332). The
default of `binary-targets` is the Linux and macOS four;
`x86_64-pc-windows-msvc` beside them adds
`<repo>-<version>-x86_64-pc-windows-msvc.tar.gz`, holding the `.exe`
and the two licence directories.
The five are longer than a line of a workflow may be, so a caller folds
them (#3431):

```yaml
binary-targets: >-
  x86_64-unknown-linux-musl,aarch64-unknown-linux-musl,x86_64-apple-darwin,aarch64-apple-darwin,x86_64-pc-windows-msvc
```

The program is reproducible by the linker's `/Brepro`: on one
`windows-2025` image, four cold builds gave four different files without
it and one with it. The `.pdb` differs in every build and is not
shipped. The linker and the libraries it links are the image's, as the
SDK is on macOS, and nothing pins them. The scheduled rebuild
(`repro-check.yml`) is what judges a later image, for a caller that
names the target. It runs at the release's own tag, which
`repro-latest.yml` starts on the caller's schedule and waits for, so the
workflow that rebuilds a release is the one that built it and a newer
canon never reads as a difference (#3855).

**Two programs of one name are refused**, as `go-binary` refuses them:
two default members may each have a `bin` of the same name, and cargo
builds the second over the first with a warning.

**Why a C toolchain, and why apt.** Rust's `*-musl` targets bundle their
own musl libc, so a pure-Rust binary self-links with no external
toolchain. The moment any dependency compiles C through `build.rs` — and
`ring` and `mimalloc` in iiif-server's lock both do — a musl-targeting C
compiler must exist. `musl-tools` is installed unconditionally on the
Linux legs: identical environments beat conditional ones, the packages are
distro-signed through Ubuntu's own mirrors, and Scorecard's
Pinned-Dependencies check does not examine apt (read from
`checks/raw/shell_download_validate.go`, not from the docs). It is the one
unpinned install in the pipeline, accepted deliberately; the pinnable
upgrade path, should it ever matter, is zig/cargo-zigbuild.

**Reproducible by construction** (Best Practices Silver
`build_repeatable`): `SOURCE_DATE_EPOCH` from the released commit's own
timestamp, `CARGO_INCREMENTAL=0`, `--remap-path-prefix`, stripping
disabled, `CARGO_PROFILE_RELEASE_LTO=fat`, `-Wl,-S` to Apple's linker,
`/Brepro` to the MSVC linker, and normalised archives — sorted members,
zeroed ownership, clamped mtimes, `gzip -n`.

**Why LTO is one of them** (#778). Cargo's release default is
`lto = false`, which is not "no LTO": it performs thin *local* LTO
across the profile's sixteen codegen units, and that path does not
reproduce. Measured on x86_64, four independently allocated runners per
candidate, cold, through the release compile itself: the default
produced four distinct binaries out of four legs, and so did
`codegen-units = 1` and `lto = "off"` — while `lto = "fat"` produced
one digest across all four. The obvious remedy was the falsified one:
`codegen-units = 1` removes every `.llvm.<hash>` symbol (rustc disables
the local LTO entirely at one codegen unit) and leaves `.text` itself
varying between legs, which is the part iiif-server v0.2.0's failure —
where only `.strtab` differed — looked too narrow to show. The cost is
+30% wall time and −23% size on that graph; `codegen-units = 1` is
deliberately not set beside it, being insufficient alone and
unnecessary with fat. Fat LTO's peak memory scales with the whole
dependency graph, which is the limit to watch on a large workspace.

**Why Apple's linker is told `-Wl,-S`** (#3394). It writes a debug map
into the binary, which names each object file that holds debug
information. A C library compiled with it reaches the linker from a
folder rustc names afresh in every build, so two builds of a macOS
binary differed in those names alone. The objects do not exist once the
build ends, so nothing is lost with the map: the program, its symbols
and its dependency list are as they were.

**A Linux binary ships no debug sections** (#3404). The musl targets take
the same `-Wl,-S`, in an image as in an archive, for size and not to
reproduce. The release profile makes no debug information; Rust's
standard library and the C a dependency compiles bring their own, and it
was a sixth of iiif-server's x86_64 binary: 27.1 MB with it, 22.6 MB
without. The code, the symbols and the dependency list are as they were.
What a backtrace loses is the file and line of the standard library's own
frames. It keeps every function's name and the place a panic is reported
from.

Binaries have no registry, so there is no pre-sign pull-back leg: they
ship as release assets, GitHub's own release attestation binds tag,
commit and asset digests at publish, and the subjects `signer` attests
are the same archives the attach job uploads. Their pull-back — and
their verdict — comes after publish, from the released download URL,
which by then is public and immutable ("The verdict beside the
evidence" above).

### go-binary: the same doctrine with the toolchain matrix gone

`go-binary` (stele#7) ships static Linux binaries and native macOS
binaries with the same shape as `rust-binary` — four native legs, plan
job refusing non-canon targets, collect job refusing a partial set,
release assets with no registry, repro-gated from its first release.
What Go's toolchain removes is the toolchain *matrix*, never the testing
obligation: GOOS/GOARCH could cross-compile every target from one
runner, and deliberately does not — each leg still builds **and tests**
on the hardware the binary ships for, running the suite that the Rust
class leaves to the gate (#3330). With `CGO_ENABLED=0` there is one
compiler and a static output on every leg: no musl-tools, no target
installs, no apt at all, which retires rust-binary's one accepted
unpinned install for this class.

Hermeticity is stated by the class workflow, never inherited from the
caller's mise `[env]`: `CGO_ENABLED=0`, `GOTOOLCHAIN=local` (the
caller's mise pin is the only toolchain; a disagreeing `go` directive
fails loudly instead of auto-downloading), `-trimpath`, and go.sum
refusing any module byte drift through the checksummed proxy — the one
accepted network dependency, the un-vendoring decision recorded in
stele's CLAUDE.md.

The binary carries its own inventory: Go embeds the module list and the
VCS facts in every build, and `go version -m` reads them back out of the
shipped bytes — the property cargo-auditable is bolted onto rust-binary
to provide. The build *asserts* the stamp: `vcs.revision` must equal the
released commit, `vcs.modified` must be false, and the module list must
be present. There is no manifest-version check because Go has no
manifest version to check; the stamp assertion is the stronger
replacement — it binds the bytes to the commit, not a declaration to a
tag name.

The archive holds the two licence directories beside the binaries
("An artifact carries the licences of what is in it" above, #3447),
which `belt build-go-commands` fills once every command is built. What is
compiled in is `go list -deps`'s answer for the commands shipped and the
leg's target, by module, the main module left out. A module go names no
directory for, as it does for each one of a `vendor/`, is refused by
name: its files cannot be read. The standard
library's notices are the `LICENSE` and `PATENTS` at the root of the Go
that built it. A module declares no licence, so `_texts/` holds every
text the canon has.

Release-time advisory triage gets a Go leg in the same sbom
job: `audit:go-vulns` (govulncheck, call-graph aware) at the tagged
checkout, red blocking the release with no warn path, exactly the
`audit:deny` contract — including its exit. A reachable advisory passes
only where a `not_affected` statement in `security/vex/` names its
`module@version`, printed with the citation; anything undecided still
refuses (#615). That exit is what makes the leg survivable: the publish
re-runs at the tagged checkout with the tag's pinned belt, so an
advisory with no fixed version was previously a red no decision could
clear, and the tag was unrescuable (stele v0.17.0, GO-2026-5932).

### pgrx extensions build inside the Postgres consumers run

The fifth class, `pgrx-extension`, was designed from edtf's proven
pipeline — mined for lessons, never for shape (the legacy build was
correctness-by-patching; this is the same knowledge by design):

- **Built and tested inside `postgres:<major>-bookworm`**, digest-pinned
  from [`docker/pgrx-base-images.toml`](../docker/pgrx-base-images.toml)
  (one Renovate-managed mapping org-wide). The consumer's `pg_config` is
  structural — pgrx's own downloaded Postgres builds green and fails at
  `CREATE EXTENSION` for exactly the person the artifact serves — and the
  test suite runs per cell against the same build, not a lookalike.

- **The glibc floor is verified, not assumed**: bookworm sets 2.36, and
  readelf proves no symbol exceeds it, so a dependency dragging in a
  newer symbol fails the release instead of failing at dlopen on
  someone's Debian 12. Smoke runs on bookworm AND trixie: forward
  compatibility demonstrated, never presumed.

- **Upgrade path derived, proven AND executed**: upgrade SQL is a build
  product, never authored (#132 — a hand-maintained stub is derived
  state written by humans, and forgetting it burned immutable version
  numbers; PostGIS and TimescaleDB both generate theirs from the
  canonical schema for the same reason). On every Release-PR refresh,
  `belt generate-pgrx-upgrade` takes the previous release's
  generated schema — out of its own signed tarball — and the
  candidate's, and derives `<ext>--<prev>--<new>.sql`:
  `CREATE OR REPLACE` for changed and new functions, `DROP` for removed
  members, a comment-only no-op when only the library changed, and a
  loud refusal for anything not soundly derivable (in-place type or
  table changes need a human decision). It is then PROVEN before it is
  committed: a live Postgres installs the previous release's real
  tarball, `CREATE EXTENSION` at the old version, overlays the
  candidate package plus the derived script, `ALTER EXTENSION UPDATE`,
  and the upgraded catalog must match a fresh install of the candidate
  exactly, by PostgreSQL's whole account of each database (#3809): the
  extension's own record in `pg_extension`, its configuration tables
  among it; its members by name; and `pg_dump --schema-only`. `pg_dump`
  passes over an extension's members and the privileges its scripts set,
  so in both databases, which are thrown away, the rows that mark them
  are deleted first and it writes them all, comments included. The read
  is itself checked: an SQL error stops the proof with psql's own
  message, a database with no member is refused by name (an extension
  has at least one), and the success line says how many members it
  compared. An underivable or unsound change therefore fails the Release
  PR, pre-tag and free, never the publish. Data migrations — the one
  thing no schema mechanism can derive — go in an optional version-free
  `sql/next-data.sql`, folded into the derived script (and consumed by
  the release commit) under the same proof. At
  publish the guard still refuses a tag whose upgrade file is missing
  (the backstop), and each cell installs the previous release's real
  tarball into a live Postgres and crosses the gap with
  `ALTER EXTENSION UPDATE` — the path executes, not merely exists.
  Majors the previous release did not ship skip execution: only
  installations that can exist can be stranded.

- **The floor block is packaging, not schema** (#1274): a previous
  release's shipped `<ext>--<prev>.sql` begins with the floor block
  (below), and the candidate, a package build, never carries it. The
  derivation drops it from the previous schema, whatever that release's
  block asked, before the diff, and only as the one leading statement:
  its dollar-quote tag is reserved, so anywhere else, in either schema,
  it is a refusal.

- **The installable set is recorded, not re-inferred** (#825): the same
  forge walk that picks the predecessor also answers, for every version
  the upgrade graph names, whether a non-draft release still carries its
  tarballs — and writes the answer to a tracked `.pgrx-installable`,
  derived state carrying its own date and version exactly as
  `.coverage-floor` does, riding the release commit as an `EXTRA_FILES`
  addition. `lint:pg-upgrade-path` reads it rather than asking the
  forge, because the gate is deterministic. Without it that check cannot
  distinguish a version that burned — its Release PR committed an
  upgrade script and its publish then failed — from one that published
  and simply was not derived from, whose every installation is
  stranded; it called both "burned", which is green and untrue for the
  second. The record may only ever accuse: a `from` half still owes a
  path whatever the record says, and a tree with no record yet says the
  question is open instead of closing it.

- **Reproducible tarballs**, same flags and normalisation as rust-binary,
  two per cell, both subjects (checksummed, signed, in the manifest):
  `<ext>-<version>-pg<major>-linux-<arch>.tar.gz` holds the Debian
  tree once, under `pkgroot/`, and
  `<ext>-<version>-pg<major>-linux-<arch>-debug.tar.gz` holds its debug
  info, under `debugroot/` (#1274). Beside that tree each holds the two
  licence directories (above, "An artifact carries the licences of what
  is in it"; #3448), which the install below leaves out. The build does
  not strip; the cell then splits each library the Debian `-dbgsym` way
  — `objcopy --only-keep-debug`, `strip --strip-unneeded`, `objcopy
  --add-gnu-debuglink`, GNU binutils, never `llvm-strip` — and asserts
  the result: `.dep-v0` (cargo-auditable's section) and
  `.gnu_debuglink` present, no `.debug_info`, no `.symtab`, and the same
  dynamic function count as before the split. Installing, and the debug
  info beside it (gdb then finds it through the debuglink):

  ```sh
  tar -xzf <ext>-<version>-pg<major>-linux-<arch>.tar.gz -C / --strip-components=1 pkgroot
  tar -xzf <ext>-<version>-pg<major>-linux-<arch>-debug.tar.gz -C / --strip-components=1 debugroot
  ```

- **An extension needs a UTF-8 database, and its scripts refuse any
  other** (#3959). pgrx hands a function its text argument as a Rust
  `&str`, and raises an error on the first text that is not ASCII where
  the database's encoding is not `UTF8`; the text a function returns is
  written as UTF-8 whatever the encoding. So every script that installs
  or updates to the release, `<ext>--<version>.sql` and each
  `<ext>--*--<version>.sql`, begins with a `DO` block
  (`release/pgrx/floor.sql.in`, which the build fills) that reads
  `server_encoding` and raises an ERROR where it is not `UTF8`,
  `SQL_ASCII` included: it names the extension, its version, the
  encoding required and the one found. `CREATE EXTENSION` and `ALTER
  EXTENSION UPDATE` then fail and change nothing. The rule is pgrx's,
  so every extension takes it and none declares it.

- **The PostgreSQL floor is stated where the failure happens.** A cell
  builds against the server its pinned image carries, its newest minor,
  and a library built against a newer minor can need a server symbol
  an older one lacks (18.7 added `heap_datum_check`; edtf 1.3.4's pg18
  library fails on 18.6 with `undefined symbol`). So the same `DO`
  block raises a WARNING when the server is older than the one the
  build used: it names the build's `X.Y`, this server's version, and
  says to update PostgreSQL to `X.Y` or newer if loading fails below.
  The rule: the floor is the minor the build image carried, read in the
  packaged script's first lines, and in the build log's `::notice::`. A
  warning, never a refusal — most minors do not move the floor, so a
  library usually loads on an older one. Older minors are not tested,
  and we do not claim them.

- **One artifact image per PG major**, `FROM scratch`, both
  architectures assembled in one build (nothing executes, so nothing is
  emulated), built in-run from the same verified tarballs the release
  attests — one byte path, no post-release download. The runnable
  convenience image deliberately does not exist in canon: its CVE
  posture would be its base's, refreshable only by a release.

- **The image holds one layout, the same on every major** (#1298):
  `/lib` (the shared library), `/share/extension` (the control file
  and the SQL scripts), `/usr/share/licenses/<ext>` (the tarball's
  `LICENSES/` and `THIRD-PARTY-LICENSES/`, #3448), and nothing else.
  No distribution's path is baked in — the destination is the
  consumer's, and theirs to name.
  `COPY --from` reads any path in the source image, so one layout
  serves both consumers. Copying it into a server's own directories,
  on any major (Debian's paths shown):

  ```dockerfile
  FROM ghcr.io/<owner>/<ext>@sha256:<digest> AS ext
  FROM postgres:<major>-trixie
  COPY --from=ext /lib/ /usr/lib/postgresql/<major>/lib/
  COPY --from=ext /share/extension/ /usr/share/postgresql/<major>/extension/
  COPY --from=ext /usr/share/licenses/ /usr/share/licenses/
  ```

  The last line takes the notices along: an image that passes the
  library on owes them as this one does.

  Loading it where it is mounted — CloudNativePG's extension
  ImageVolume, or any directory — needs PostgreSQL 18 or above, which
  added `extension_control_path`. With the image at `/extensions/ext`:

  ```ini
  extension_control_path = '/extensions/ext/share:$system'
  dynamic_library_path = '/extensions/ext/lib:$libdir'
  ```

  Write them into `postgresql.conf` (or `ALTER SYSTEM`), not through
  `pg_ctl -o`: a shell eats `$system` and `$libdir`. Below 18 there is
  no `extension_control_path`, so the copy is the only recipe. Each
  index is signed under the org identity and proved the way a consumer
  uses it, pulled by digest: the copy into a stock postgres and
  `CREATE EXTENSION` on every major; on 18 and above also the mount at
  `/extensions/ext` through those two settings, with no file of the
  extension under the system directories. That second proof is our
  half of CloudNativePG's contract, and all we claim of it.

### wasm-npm and the second provenance

The wasm package is built by **wasm-pack** and packed once — `npm pack` in
the build job produces the tarball that is run, hashed, signed, verified
and then published as those exact bytes, with no re-pack to drift. wasm-pack,
node (with its npm), wasm-bindgen and binaryen are **caller build inputs**,
pinned in the releasing repo's own mise config exactly like its rust
toolchain — not belt tools, because the belt is the universal layer and this
class is not universal. The last two are programs wasm-pack starts,
`wasm-bindgen` and binaryen's `wasm-opt`, and by default it fetches the one
it does not find. So the build runs `wasm-pack build --release --mode
no-install` (#3963), in which it fetches nothing and refuses a `wasm-bindgen`
at another version than the crate `Cargo.lock` holds. In that mode it skips
an absent `wasm-opt` without a word, so the job holds every program on `PATH`
before the build and fails with the remedy. Nothing is installed
unpinned, and an npm too old for trusted publishing (< 11.5.1) is a
failed release with a message saying "bump the pin", never a runner
mutation.

npm trusted publishing needs no manual token exchange, and it mints
**npm's own** provenance and publish attestations, naming the caller's
workflow — so a wasm-npm release carries two independent evidence paths:
`npm audit signatures` checks npm's, `gh attestation verify` checks the
org's ([`slsa-reference.md`](slsa-reference.md): the two are documented,
not unified). The verifier pulls the published tarball back from
`registry.npmjs.org` by the declared package name — declared, because a
scoped package's tarball filename mangles the scope and cannot be trusted
to reconstruct the registry path.

The package holds the two directories of licence texts ("An artifact
carries the licences of what is in it", above): the pack step fills
wasm-pack's `pkg/` with them, for the crate and the
`wasm32-unknown-unknown` target. npm packs only what `package.json`'s
`files` names, and wasm-pack names neither, so the step adds both. It then
reads the tarball, since that is what ships: a licence file the tarball
lacks refuses the release, by its path.

**The package is run before it is signed** (#3962). What a JavaScript
caller imports is wasm-bindgen's output, the exported names and the glue,
which the crate's Rust tests never load. So the crate holds a smoke file,
`tests/smoke.mjs` under `crate-dir`. It takes the package's entry as its
one argument, an absolute path, imports it, and exits non-zero on the
first thing wrong. It may import Node's own modules, and no tsconfig has to
say so: `lint:biome` reads from the publish stub that it runs in Node
(#3976). The file is the repository's own, and has two callers:
the repository's gate runs it against the package it builds from source,
and the release against the bytes that will publish. The pack step
installs the tarball in an empty directory, with no registry and no
lifecycle script, and runs the file with the pinned node. A non-zero exit
ends the job before the subjects are written, so nothing is signed or
published. A crate that does not track the file is refused by its path
before the build. The repro leg does neither: it proves bytes, and the
first build has proved what they do.

First publish of a new package is manual, then trusted publishing is
configured against `publish.yml` and the `publish` environment and token
access disabled — the same sequence as crates.io.

### Scanning never blocks a publish, and never writes to nowhere

The CVE gate lives on pull requests, where it blocks. The scan in the
publish path is **report-only**, deliberately: a publish — above all a
scheduled remediation rebuild whose entire purpose is refreshing a layer
that nothing can pin — must not die because a scanner had a bad day.
Blocking a rebuild leaves the older, at-least-as-vulnerable image live,
so it preserves *more* exposure, not less.

That split is what makes the rule safe. Content changes are gated, because
they introduce something new; remediation is never gated, because it only
removes. The residual case — a rebuild introducing a regression the live
image lacked — is real, and the answer to it is still not to block, since
that trades a rare regression for a guaranteed weekly failure to
remediate.

**A scanner's report and a triage decision are different things, and only
one of them blocks.** The rule above governs the SCANNER: what a feed says
today about bytes that already shipped never stops a publish, on either
archetype. The commit point governs the DECISION, and it does refuse — on
both archetypes since #717 — because what it refuses is not a
vulnerability but the *absence of a judgment about one*, which is
remediable in minutes by writing the judgment down. That distinction is
the whole of Dependency L2: "known, decided, and written down", never
vulnerability-free ([`dependency-track.md`](dependency-track.md)).

The scheduled rebuild is where the two meet, and it is the case that
decides the shape rather than an exception to it. A blocked rebuild
preserves more exposure than one that ships, so a refusal there costs
something real — which is why the refusal is **loud**: the commit point
fails visibly rather than skipping, the run goes red, and the undecided
advisories are written into the job summary so the person who can clear
them does not have to open a log to find out what to decide. What is
never acceptable is the third option, a rebuild that publishes past an
advisory nobody has looked at while a green cron reports success.

**But a report-only scan must go somewhere a human or a machine will see
it.** A scan whose output lands in the log of a scheduled job that
succeeded is write-only: green cron runs are invisible, and a check nobody
reads is worse than no check because it manufactures the impression of
coverage. So report-only carries an obligation:

- findings into the job summary, and SARIF into code scanning, so a new
  critical raises an alert on its own without touching the publish
- and, properly, **attested against the digest** — `actions/attest` takes
  an arbitrary `predicate-type`, so the vulnerability state becomes part
  of the evidence bundle travelling with the artifact rather than
  something only the maintainer can look up. That is also what OSPS
  VM-04.02 asks for, in OpenVEX.

A scan that does neither comes out. Half a control is not half as good;
it is worse than none.

### No runner-hardening agent

Earlier drafts of this document and of issue #28 prescribed harden-runner
with audit-derived egress allowlists. That is retracted, deliberately.

It is required by nothing this organisation targets. SLSA Build L1–L3 does
not ask for it — the "Isolated" requirement explicitly "does not prohibit a
build from calling out to a remote execution service", and it is a
requirement on the build *platform* rather than on us. Neither the Source,
Dependency nor Build Environment track asks for it; the Dependency track's
nearest control is the opposite one, curated ingestion through a
producer-controlled mirror. None of Scorecard's twenty checks credits it,
and Pinned-Dependencies penalises it if ever left unpinned. No OpenSSF Best
Practices criterion through Gold requires it. No OSPS Baseline control
requires it — BR-01.03, the closest, is credential isolation and is already
met by arbitre's `artipacked` plus `cache: false`. Hermeticity remains a
future-directions candidate that "may or may not" become a level.

Against nothing, the costs are real and measured. Wrong egress allowlists
broke releases in this organisation's earlier pipelines, in a flow where
crates.io is yank-only and a pulled digest exists forever; adding
fragility to an irreversible pipeline to answer an unscored threat is the
wrong trade. Admitting the agent would also mean widening an Actions
allowlist that deliberately sets `verified_allowed: false` — weakening a
control that works to add one that scores nothing. And the attack class it
detects best, a backdoored third-party action, is one this organisation
already prevents structurally, since such an action cannot run here at all.

**Revisit only if SLSA promotes hermeticity into an actual level.** If that
happens the allowlist is derived from audit-mode data across real releases
and never written by construction, which is the mistake that burned the
previous attempt. The recovered list from the pre-strip signer is preserved
in that repository's history for that day.

## Version policy

- Versions follow semver **over each repository's named compatibility
  surface** (its `MAINTENANCE.md` or equivalent). Internal Rust APIs are
  covered only where crates are published.
- Pre-1.0, breaking changes bump the minor. **1.0.0 is never reached by
  automation** — it is set by hand, once, as a deliberate commitment.
- An MSRV bump is a minor version, never a patch.
- chore/ci/docs/style/test commits alone never produce a release, but
  after a burned tag, whose content is still owed: then they release a
  patch ("A draft explains itself").
- Published crates and compatibility records gate on `break:check` in
  CI (#1906): each pull request is measured against its own base
  (`cargo-semver-checks`, a pgrx crate's features, each record), and a
  break its title and body do not declare is red on the pull request.
  Whether they declare one is the release engine's answer: the task
  hands the title and body to `stele derive commit`.
- **A tracked file whose name contains `.snapshot.` is a compatibility
  record, one promise a line** (#3218). A pull request that changes or
  removes a line of one declares a break, and a release that lost a line
  since the last one is a major, whatever its commits were typed
  (`stele derive`, `--compat-record`, which every deriving command is
  handed by [`belt/stele_derive.py`](../belt/stele_derive.py)). Adding a
  line asks nothing.

## When something goes wrong

- **crates.io is yank-only**; npm unpublish has a 72-hour window; a GHCR
  digest anyone has pulled exists forever; published releases are immutable.
  There is no rollback, only roll-forward.
- Publish scripts are resumable: every step skips work that is already
  verifiably published, so a half-completed release is re-run, not repaired
  by hand.
- A release that fails before `publish` leaves a draft and unpublished
  artifacts. Re-tag never (tags are immutable); the fix ships as the next
  version. **Do not delete the draft** — the `burn-record` job annotates it
  as the record of the burn, and that record is the point (see "A draft
  explains itself"). The first release published after it completes its
  `Fixed forward in:` line.

## Conformance

Per-repository migration state is **not recorded here**. One import issue
owns each repository in full — the transfer, the gaps, the order, and the
evidence that each one closed: issues #669 (edtf), #670
(monumental-archive-db), #671 (iiif-server), #672 (monumental-archive)
and #673 (monumental-archive-ledger). A table here could only be a second copy of
that state, and was: it still named `cliff.toml` as something to adopt
— a file that git-cliff's retirement (issue #507) makes a thing an
import DELETES.

What this document owns is the target the imports conform *to*: the
release path above, the archetypes, and the belt that delivers every
tool config. A repository carries no copy of a delivered config.

Release-machinery changes are run by the canon first, and cheaply.
A change to this
machinery cannot be rehearsed elsewhere (a consumer may not pin an
untagged canon SHA, publish accepts only `v*` tags, and
`self-publish.yml` requests no `dry-run`), so it is released and
watched: one class, minutes, a version number nobody pins if it reddens.
The **release lab** (`release-lab`) publishes four classes at every
Postgres major `docker/pgrx-base-images.toml` maps, and is where a
change specific to one of those classes is tried; it is not a gate,
and no repository waits on it to move its pin (ruled 2026-11-14).
See MAINTENANCE.md, "The seam rule".
