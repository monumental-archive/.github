# Maintenance and compatibility surface

Versions of this repository follow semver over the surface consumers
actually pin — the org canon's consumables. A change is **breaking** when
a repository consuming the previous version breaks by taking the new one
with no change of its own.

## The versioned surface

**`surface.snapshot.txt` holds the lists (#3314).** One line for each
input and secret of a shared workflow, each artifact class, belt task,
tool and `ORG_` variable, and each file of `mise/`; and two for each
shared workflow, what it requires and the permissions it needs. It is
derived from the files that define them, never written by hand: `mise
run fix:surface-record` writes it, and `lint:surface-record` is red where
it is not what the tree defines. It is a compatibility record
(`CONTRIBUTING.md`, requirement 8), so a pull request that removes or
changes a line declares a break, and the release that carries it is a
major. This section says what is breaking and why. A breaking change that
is not to a list, such as the Renovate preset's behaviour or what a
delivered config holds, moves no line, and its pull request declares it
by hand.

A shared workflow's `requires` line names every input and secret its
caller must pass, and its `permissions` line the highest level of each
scope its jobs need. A line is compared for being lost, so a change
either way changes it: a workflow that comes to require less, or to need
a lesser grant, is declared and released as a major like one that
requires more.

- **Shared workflows** (`.github/workflows/*.yml` with `workflow_call`):
  their call contracts — inputs, secrets, required caller permissions,
  and the artifact-class names `publish.yml` dispatches on. Removing or
  renaming any of these is breaking; adding an optional input is a minor.
- **The task contract**: the names and classes of belt tasks
  (`ci` collecting `lint:*`; `fix:*`, `audit:*` outside the gate).
  Removing or renaming a task a repo may invoke is breaking; a new
  `lint:*` task is a minor (it tightens every gate, by design).
- **The toolbelt** (`mise/include/*.toml` + `mise/tasks`): the set of
  tools and their pins, the environment, the names of the environments
  (#3460), the paths a repository includes them by (#3459), and the task
  template the belt's cached lints extend, `cached` (#3462), which a
  repository takes in `.config/mise/conf.d/canon.toml`, filled in
  `mise.linux.toml` (#3598); moving or renaming a path or an environment,
  moving a tool from one to another, or renaming the template or asking
  for one more, is breaking: under a new belt and the old file, mise
  refuses every task, the fixer that writes the file among them.
  Tool version bumps are dependency chores and ship with the next
  release rather than forcing one; removing a tool repos invoke directly
  is breaking. A clone and the gate read the belt of the repository's
  own pin, by the includes in its `mise.toml` and `mise.<env>.toml` files,
  and its tools are locked in the lock beside each; the gate runs the
  checks that start only the belt's tools from the canon tree of that pin
  and by its locks (#3550). So a repository runs
  `MISE_LOCKED=0 mise run belt -- lock-follow`, which writes the lock
  of every environment it has, in the change that moves the pin.
  `mise run belt -- <command>` is how a repository's task calls the belt's
  Python: the name, and the commands repositories call (`measured`), are surface.
- **Org hooks** (`lefthook/org-hooks.yml`): the hook set and what it
  enforces. Removing a hook is a minor (loosening); a new blocking hook
  is a minor (tightening is the product); renaming in ways that break
  `extends` consumers is breaking.
- **The Renovate preset** (`default.json`): its observable behaviour —
  automerge classes, age gates, custom managers. Narrowing automerge or
  removing a manager consumers rely on is breaking.

Also part of the surface: the belt's own tool configs — `mise/clippy.toml`,
`mise/rustfmt.toml`, `mise/arbitre.yaml`, `mise/typos.toml`.
These are CONSUMED LIVE at the pinned SHA, not copied, so a change to one
lands in every repo on its next pin bump and is breaking in exactly the
way a workflow change is (#445).

The masters of the files a repository tracks are part of it too:
`workflow-templates/`, and in `scaffold/` the files
`belt/canon_files.py` names. `lint:canon-files` holds each repository's
file to its rendering, so a change to a master is red in every
repository that takes it until `mise run fix` is run there (#3344). In
the canon's own tree it holds the files the canon takes itself, mise's
settings, `.miserc.toml` and `mise.linux.toml` (#3598) and
`.claude/settings.json` (#4022), and what each workflow master passes to
the shared workflow and the canon actions beside it. `audit:actions` holds
the same masters to the release they pin, so an input or a secret
renamed here is red in that audit until the next release is cut, and
clears with it (#3579).

Not part of the surface: the rest of `scaffold/` (copied once, then the
repository's own), `profile/`, community health files, docs, and this
repository's own gate plumbing (`gate.yml`, `self-release.yml`,
`self-publish.yml`).

**A file a repository takes from the canon is generated, never copied
and edited (#3344).** `mise run fix` writes it (`fix:canon-files`) from
the canon's master and the repository's own values, which are one
tracked file, `.github/canon.toml`: the default branch's name, the file
of its contributor agreement where it has one (`agreement`, #3906), and a
table for each workflow the repository runs, named for its master in
`workflow-templates/` and holding the `with:` inputs it passes, with the
repository's comments on them. The canon pin stays where Renovate moves
it, on the gate stub's `uses:` line, and every other workflow, and each
include of the belt in `mise.toml` and the `mise.<env>.toml` files, are
written at that pin (#3860).
What a repository may add to such a file is said in the file: its own
part below the marker in `.editorconfig` and in the mise configs,
everything outside the code-standard section in `CLAUDE.md`. Nobody edits
the rest by hand. `renovate.json` is the repository's own, and the canon
holds one thing in it: that it extends the canon's preset, at the version
Renovate moved it to (#3884). A rule that is true of a kind of repository
still belongs in the preset, by review; the lint judges none.

The canon's part of a mise config is root keys alone, a table's key
written dotted (`task_config.includes`), so nothing a repository writes
below the marker falls into a table of the canon's.

**A stub states what the caller grants, passes and gets back. It makes
no claim about how the callee works (#884).** A sentence in it about
the callee's internals goes stale when the callee changes: "the version
derivation's history read" outlived the API call it described in four
repositories. The callee's own comments are the one home for its
mechanism, because that is where a change to it is made. A grant's
comment is a short label for what the scope covers (`contents: read #
this repository's contents, read-only`), never an account of which
callee step uses it.
The same holds for every file of `scaffold/`. Its comments say what the
file holds and what a repository writes there, and may name what
the canon versions (a task's name, an input, a variable); they never say
how the canon delivers the belt or how anything inside it works.

## What a release means

Every tag `vX.Y.Z` versions all of the above at one SHA — the SHA the
caller's `uses:` pin resolves. `$/.github/actions/canon` names that same
tree to a job (#165), and a repository's `mise.toml` includes the belt at
it (#3459), so workflow and toolbelt are one commit. Consumers reference
it four ways, all of one version: workflow pins (`@<sha> # vX.Y.Z`), the
belt's includes (`?ref=<sha>`, the gate stub's own, the line ending
`# vX.Y.Z`), the lefthook remote (`ref: vX.Y.Z`), and the preset
(`github>monumental-archive/.github#vX.Y.Z`). Renovate fans each tag out
to every consumer (see #133).

**The lock follows the pin (#3461).** A repository locks the belt's tools
in its own `mise.lock`, `mise.<env>.lock` and `.mise/locks/`, and Renovate
does not write those for an include. On a pull request that touches a mise
config or a lock, `repo-dependencies.yml`'s `lock-follow` job writes them
and `propose-lock-follow` adds them to the pull request as one commit of
the propose App's. `default.json` names that App in `gitIgnoredAuthors`,
so Renovate goes on rebasing the branch, and the jobs run again on each
rebase. A canon tool bump gains its lock the same way. A lock an install
would refuse, such as one for a tag with no release, reds `lock-follow`
and `lint:toolbelt-lock` alike (#3548).

**The post-release window (#227, #290, #310).** A commit cannot contain
its own release SHA, so every release `vN` structurally ships its
self-references — and leaves every consumer — at `vN-1` until Renovate's
`chore(canon)` bump lands. That bump is deliberately release-neutral
(the notes convention leaves `chore` unmapped, ending the self-bump
loop) and reaches
the front of Renovate's queue via `prPriority` and the first-party
group in `default.json`, which no concurrency or hourly limit applies
to (#2162), so the window is one bot cycle plus CI.

**One bot cycle is Mend's poll, roughly hourly (#310).** Hosted Renovate
discovers a new tag on its own schedule; no reference anywhere can move
faster than the next poll, and no preset content changes the cadence.
During a release burst a consumer can lawfully read several releases
behind for under an hour — measured live on 2026-08-13, when three
releases in 73 minutes left the signer "three behind" and the grouped
bump PR landed 60 minutes after the last tag. That is why
`audit:org-pins` graces on **staleness duration, not releases-behind**:
the clock starts at the earliest tag newer than the stale reference, and
only past 24 hours is the state red (Renovate paused or dead, the
v0.16.1 failure class). The window never reaches zero and no
configuration can make it — treat a brief stale reading after a release
as the steady state, not drift. `audit:org-pins` watches every org repo
from the canon's own Monday audit, so a genuinely stuck consumer reddens
where someone looks rather than only inside itself.

## A repository starts releasing (#3543)

Its stubs are written as every other is, and every org secret already
reaches it. One thing is made by hand, by an org owner, before its first
release: its trust policy on the `monumental-archive-tag-mint` App, which
has no key. In the App's settings, Credentials, Workload federation, New
policy:

- name `<repository>-release`;
- the repository, workflow file `.github/workflows/release.yml`, branch
  `main`;
- selected events `push` and `workflow_dispatch`.

Without it the `tag` job is red with "Federated credential authentication
failed" on every push to the default branch, and nothing is tagged.
Renaming the workflow file, the repository or the default branch needs the
policy changed first. GitHub allows an App ten policies, and five are in
use.

## Releases that need a hand-made bump (#1180)

Renovate can change a version. It cannot run a `fix:*` task or edit a
file. A canon release that changes a file the consumer renders (the
badge block, `CITATION.cff`) or a master `lint:canon-files` holds a
repository to (a workflow stub, `.editorconfig`, the canon's part of
`mise.toml`) therefore turns
Renovate's pins-only bump red in every repository: the lint at the new
pin compares the old file with the new derivation. Measured on v1.64.3,
which changed the rendered badge block and reddened seven bumps
(iiif-server#188).

Such a release needs a **hand-made bump** in each repository:

- The pin and the consumer change in **one commit**: move the pins and
  their locks with `belt canon-bump`, run the fixer the red lint names
  (every belt lint whose remedy is a `fix:*` task names it in its
  failure message), and commit both together.
- **One pull request per repository**, in any order.
- Renovate's red bump is closed by the hand-made one merging, never by
  hand.

Such a release is breaking, by this document's own definition: a
repository that takes it with no change of its own goes red. The commit
that makes the change carries a `BREAKING CHANGE:` footer saying what a
repository does in the pull request that takes the pin (the fixer to
run, or the line to change), and the release is a major. The footer is
what the release notes print, under Breaking; a line of the pull
request's body is never printed.

## The audit-claims contract (#240, #266, #290, #310)

Every checking task — `audit:*`, `belt repo-baseline check`, and
anything that walks a population — must satisfy three properties, learned
the hard way seven separate times (`claims.sh` #240, `audit:source-vsa`
issue #266, `generate-sbom.sh`, the repository baseline #290 finding 7,
`audit:actions` and the baseline output #310 findings 2–3, and
`audit:drafts` #604):

1. **Fail closed on blindness.** If the task cannot establish that it
   actually looked — token absent, tool degraded to offline, population
   smaller than the known count — it exits non-zero. A check that
   quietly does nothing manufactures the impression of coverage.
2. **State the coverage on success.** A green run prints what it
   examined — `N subjects across M repos` — so a reader of a green
   Monday audit sees the population in the output instead of having to
   reason their way to it. Soundness you have to derive is weaker than
   a line that says it.
3. **Prove the capability, never infer it.** A permission bit, a scope
   list or a documented grant describes what a token was *given*, not
   what the forge will *serve* it. `audit:drafts` asserted
   `.permissions.push` per repository before believing any listing —
   the right instinct — and the assert passed on all four repos while
   GitHub served none of the thirty-two drafts that existed. **No
   permission bit is a proof of visibility.** Where a task's soundness
   rests on being able to see something, it establishes that by seeing
   one: `audit:drafts` now creates an ephemeral draft, asserts it comes
   back in the same listing it is about to believe, and deletes it.
   Property 1 says fail closed on blindness; this says you do not get
   to decide you are sighted by reading your own paperwork.

New audits copy this shape from `audit:source-vsa`. Review any checking
task against both properties before it lands.

## The seam rule (#358, corrected by v1.24.0)

The gate is deterministic by design and therefore structurally blind to
integration seams: caller `permissions:` resolve at startup, attestation
lookups at verdict time, publish-state derivations at whatever moment
they run. #353 closed gate-green carrying four seam defects; every one
was found by running a release and none by a linter.
`lint:caller-permissions`, `lint:audit-scheduled` and
`audit:caller-permissions` guard the seams now enumerated — and the
first of those reaches across the seam rather than stopping at it: a
consumer's gate computes the requirement from the canon tree the
belt came in, so an under-granted stub reddens the
pin-bump PR in the repo being bumped, not a Monday cron or a 1s
`startup_failure`. For the rest,
what counts as "done" **depends on who executes the change first**, and
that is not a choice:

- **Consumer-path changes** (`ci.yml`, the task contract, the toolbelt,
  hooks, the preset) are done when a release-lab release has exercised
  them on a pin carrying them, before any production repo moves.
- **The canon's own release path** (`release.yml`, `publish.yml`,
  `verify-release.yml`, `release/*`) is executed **by the canon first**,
  and no amount of rule-writing changes that: `lint:canon-pins` requires
  every consumer pin to name a released `# vX.Y.Z`, so no repo may pin
  an untagged canon SHA; the publish guard accepts `refs/tags/v*` only;
  and `self-publish.yml` passes no `dry-run`. Cut the release and let it
  run.

That ordering is not a hazard, because **canon tags are cheap** — the
same way lab tags are. `self-publish.yml` ships one class
(`source-archive`): a tarball, an SBOM, checksums and a DOI, in minutes.
A red canon release costs a version number and nothing else; nobody is
pinned to it once the fix-forward ships, exactly as with a burned lab
patch. Spend them freely rather than reasoning about what might break.

What the canon's release does **not** prove is breadth. It exercises one
class, so it is a smoke test of the machinery. `release-lab` publishes
`rust-binary,oci-image,wasm-npm,pgrx-extension` at every Postgres major
`docker/pgrx-base-images.toml` maps, with `dry-run: false` — "the
full-width proof in substance", as its own stub says. **A lab release
is not a gate** (ruled 2026-11-14). It used to be the second step of
every release-path change, before any production repository moved;
that order dates from when a wrong change could drain the org's API
budget. Now the gate, the tests and the canon's
own release are the proof for most changes, and Renovate moves every
repository's pin as soon as the tag exists. Cut a lab release on
purpose only when a change is specific to a class the canon does not
ship — an image, an npm package, a pgrx extension — and nothing in CI
exercises it.

v1.24.0 is the worked example: a verdict-leg check that had never met a
real attestation refused its own valid decision. The commit point held
nothing back — the proofs themselves had passed — so the release
published and its VSA was lost. The fix shipped as v1.24.1 and the cost
was one version number nobody pins.
