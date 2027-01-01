# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working
with code in this repository.

## Purpose

This repo is the org's **conformance root** — see `docs/direction.md`
for the thesis and the SLSA targets (v1.2: Build L3 **met**; Source L3
**met** since 2026-08-12, the org emitting its own VSAs; Dep L2 met by
construction; BuildEnv **formally L0** with L1-verification controls,
gapped on attestations that are not ours to emit — the ceiling is by
choice, the L0 is not).
Never restate a target from memory: `direction.md` is the one table, and
it is the first thing a closing issue updates. Other repos pin this one
and conform to it; it does not adapt to them. The centralisation is the
design, decided in the standup PRs (#5–#26) — question changes against
the targets, never the architecture against priors.

The canon is the org's own plumbing, not a product. Before it, each
repository ran its own tools at its own strictness, and conforming
them found defects; so the canon decides the tools and the strictness,
and no repository invents its own. Its users are the org's
repositories as they are. Do not design it for an adopter outside the
org, and do not add machinery for a repository shape no org repository
has: a new repository the canon does not fit is designed for when it
exists, from its own red gate. What the org publishes is another
matter: a stranger must be able to verify a release
(`docs/direction.md`).

## What this is

`monumental-archive/.github` — the org's governance repository. Everything
shared lives here and nowhere else. Five layers:

1. **GitHub-magic content** that only works from a repo with this name:
   community health files (SECURITY, CONTRIBUTING, CODE_OF_CONDUCT,
   SUPPORT, issue forms, PR template), `profile/README.md`, and
   `workflow-templates/`.
2. **The toolbelt** (`mise/`): `include/base.toml`, the tools every task
   may start and the environment, `include/<env>.toml`, the tools of one
   kind of work (`rust`, `go`, `python`, `typescript`, `sql`, `release`,
   `fuzz`; #3460) and of the Python package index (`pypi`; #3580),
   `tasks/`, its tasks, each naming in its header the environments whose
   tools it starts, and beside them the configs of the tools only the
   belt runs — `clippy.toml`, `deny-org.toml`,
   `deny-std-replacements.toml`, `golangci-org.yml`, `rustfmt.toml`,
   `arbitre.yaml`, `typos.toml`, `ruff.toml`,
   `mypy.ini`, `pytest.toml`, `pytest/` (the test environment's
   `pyproject.toml` and `uv.lock`, a uv project Renovate reads, #2498),
   `biome-org.json` (+ `biome-domains.tsv`,
   `biome-nursery-domains.tsv`), `yamllint.yaml`, `rumdl.toml`,
   `sqlfluff.cfg`, `lychee.toml`, `taplo-org.toml`, `shellcheckrc` —
   plus the shell helpers tasks call, `licence-texts/`, the SPDX
   texts a release's artifacts carry (`belt/release/notices.py`, #3446),
   and `toolchain-notices/`, the notice of a library a toolchain links in
   and does not carry one for (musl's, #3612).
   The belt's Python is one package, `belt/` at the tree root, run one
   way, the tree itself the application (its top-level `__main__.py`,
   #2743): `mise run belt -- <command>` (#3459), and tested in process
   by pytest under `tests/` (#2177). Those configs are DELIVERED, never
   copied: every task runs from the canon's tree and passes the file
   beside it to its tool, so no repo carries a second copy that can
   drift (#445). The test for whether a config lives here is who reads
   it and whose it is: a file GitHub, a git hook or the release script
   reads stays in the repo, and so does one whose CONTENT is per-repo —
   `deny.toml`, the lists that describe the repo's dependency tree, which
   the belt composes with the policy of `deny-org.toml` (#3861), and
   `.golangci.yml`, a Go module's own bans, which it composes with
   `golangci-org.yml` (#3864). The belt delivers a config; it cannot
   invent a repo's identity. The org-wide tool layer
   every repo and every machine consumes — exact pins, per-platform
   checksums, GitHub attestations. mise delivers it, to a clone and to
   the gate alike (#3459): a repository's `mise.toml` names
   `mise/include/base.toml` in its `include` and `mise/tasks` in its
   `[task_config] includes`, both at the commit its gate stub pins
   (`lint:canon-pins`; the gate's plan job compares them again, from the
   canon's own tree). An environment's file is included the same way,
   from the repository's own `mise.<env>.toml`, which also holds its own
   pins for that work; `pgrx` is the repository's alone. mise fetches
   each once, locks the belt's tools in the lock beside the file that
   includes them, and installs an environment when a task that names it
   runs, so a job installs what its task starts. The settings cannot be
   included, nor can the task template a cached lint extends, so both
   are a file of their own in every repository and here,
   `.config/mise/conf.d/canon.toml`, written from its master in
   `scaffold/` by `fix:canon-files` and held equal by its lint, which
   refuses one of those settings in any other mise config (#3598). The
   same task writes the includes, down to a marker line in `mise.toml`
   and in each `mise.<env>.toml` the repository tracks, at the gate
   stub's commit and version; below it is the repository's own (#3860).
   The template is filled in `mise.linux.toml`, which mise reads on Linux
   alone (#3462). The canon includes the belt from its own tree, by
   local path. In the gate a belt task is of one of two kinds, said by
   its own file (#3550). One that starts only tools the belt pins takes
   the belt from the canon tree the run resolved, and its tools from
   that tree's locks, under a config `belt gate-config` writes outside
   the checkout: mise reads nothing the pull request writes as config
   for it, and of the repository's it is given the documented `[env]`
   names, and which environments it tracks a file for (#3589), alone.
   One that runs the repository's toolchain or its code, its installed
   dependencies among it, carries the line `# gate:
   repository-toolchain`, and runs through the repository's config, as
   the repository's own tasks do. A workflow job that runs none of the
   caller's tasks or tools, or holds `id-token`, takes the belt from the
   tree `$/.github/actions/canon` resolved, which installs that tree's
   base whole, and beside it the environments of the job's kind of work,
   the action's `environments` input: `release` and `rust` by default,
   and none in the gate's jobs. No job names a tool, and a tool that
   comes from a package index ends the install, so none is in those
   three (#3580).
3. **The task contract**: the global `ci` task is the sum of three
   legs (#1740): `ci:lint` wildcard-collects `lint:*`, `ci:test` runs
   `test`/`build` optionally with the coverage ratchet and `test:pgrx`,
   and `ci:properties` runs the property tests. The gate runs the legs
   side by side, each on as many runners as the repository splits and
   shards it: a runner per task of its `test`, and the counts in its
   Actions variable `GATE_SHARDS` (#3245), with the belt's adapters
   handing each shard (`ORG_SHARD=k/n`) to the runner (#2160); a
   platform's Rust test tasks that are split, or whose own files carry
   the line `# gate: platform-build`, are built once, by one job, and
   every shard of them runs that build (#3384, #4014). The test
   leg runs whole on each platform its tracked `shards.toml` names
   (#2932), and the canon alone names the image that serves one (#2940);
   lint and properties keep the canon's one, and clippy runs on each
   (#3361). Anything unnamed
   gets the canon's default, `mise/gate-shards.toml`. The two source
   controls the org signs for, `dco` and `capability-boundary`, are
   lints a clone runs, and a job of the gate's own, `gate (source
   controls)`, runs them from the canon's tree, where no task or config
   of the repository's reaches (#3546). Repos never
   define `ci` or a leg, nor any task of a belt task's name, which the
   gate's plan job refuses (`task-names`, #3546); a `[tasks]` table that
   sets `mise_env` alone gives a belt task one more environment;
   adding a `lint:<tool>` task here enforces that tool in every repo
   with no repo change. A lint that reads tracked files alone says so in
   its task file's header, `extends = "cached"` and its `sources`, and
   on Linux mise skips it while they stand (#3462); the default
   branch's pushes save what the lints found, and every gate run
   restores it. `fix:*` are write-mode siblings, never in the gate,
   on one contract (#2496): a fixer writes what the machine can and
   exits 0, non-zero only when it could not run, and what remains is
   its lint's to report. Every `fix:*` task takes
   `#MISE lock="worktree {{config_root}}"`, so one fixer writes a tree at a
   time and none waits on another tree's (#3342); a fixer that reads what
   another writes names it in `depends`; and within a fixer the
   formatter is the last pass. `audit:*`
   are network-bound or noisy checks, structurally outside the gate.
   A belt-defined TEST task is named in a leg explicitly rather than
   collected — there are three, `test:pgrx` (#813),
   `test:python-properties` (#1332) and `test:typescript-properties`
   (#1549). `test:pgrx:major` is a cell of the first, which mise's task
   matrix runs once per Postgres the repository pins (#3463), and no leg
   names it. `test` belongs to the repo, so
   the belt cannot define it without colliding; and naming a test
   `lint:` to reach the wildcard is the accident that put `pg:lint`
   outside the gate for forty releases. Four more,
   `test:rust-mutants`, `test:go-mutants`, `test:python-mutants` (#2698)
   and `test:typescript-mutants` (#2977), are the ones a job runs and no
   leg collects: on every pull-request run, ci.yml's
   `gate (<language> mutants)` jobs mutate what the change touches, none
   starting where it touches nothing of the language (#3059);
   before Rust's one job lists the mutants, so one starts for every
   20 (#3175, #3249), and before Python's (#3829);
   TypeScript's runners share out the tests, one job more gives their
   one verdict (#2996), and where they are several, one before them
   lists the mutants, so none starts for none (#3115); Go's has one
   before them always, which counts the mutants (#3176), and one after
   them, which judges what they ran (#3237). The
   repository's Actions variable `GATE_MUTANTS`, at `off`, skips them
   all. `audit:mutants` stays the
   weekly whole run. Guarded and skip-clean like every belt task, so a
   repo with no pgrx crate, no `prop_*.py` or no mutation adopted pays
   nothing.
4. **Shared workflows**: `ci.yml` (the reusable gate — callers pin one
   SHA, and `$/.github/actions/canon` delivers the toolbelt at that same
   resolution, #165; on a push to the default branch the step after
   each cache save deletes the entry it replaced, #3951, and the job
   `gate (cache prune)` the replaced ones no save of the gate's did,
   #3908),
   `test-platform.yml` (which it calls for each
   platform that has such test tasks, #3384, #4014),
   `gate.yml`
   (this repo self-applies it), the crons, one workflow per
   subject (`slsa.yml`, `org-settings.yml`, `pins-and-belt.yml`,
   `badges.yml`, and the `repo-*.yml` subjects the canon calls on
   itself through `self-*.yml`, its own audit tasks among them;
   #1858, #1884, #3926), `self-release.yml`
   (this repo versions itself with its own release machinery via
   local `uses:` — canon tags are what
   every consumer pin, lefthook ref and preset reference resolve to, and
   what Renovate fans out; see #133, MAINTENANCE.md).
5. **Settings as code**: `docs/rulesets.md` (the org-level branch + tag
   rules — enforced and edited in the GitHub UI, recorded and
   explained in that doc; deliberately no JSON mirror),
   the org's four Apps, one for each kind of work, the tag-mint and
   audit Apps with no key: each trusts named workflow files on `main`
   (#3543, #3559, the same doc),
   `security/` (the enforced org security configuration), `settings/`
   (repo baseline, merge queue and the refs each environment admits +
   check/apply script), `scaffold/` (the files something OUTSIDE the
   belt reads, so a belt-delivered config is deliberately absent from
   it) with `workflow-templates/`: the masters `fix:canon-files` writes
   a repository's copies from, the canon's part of its mise configs
   (#3860) and `.claude/settings.json` (#4022) among them, with the
   values in its tracked `.github/canon.toml` (#3344) and the pin of its
   gate stub, and a `renovate.json` that is the repository's own and held
   only to extend the org preset (#3884), beside the stubs a new
   repository copies once, and `default.json`
   (the org Renovate preset; this repo's own config is `renovate.json`).

## Rules that must not be broken

- **No workflow that runs caller-supplied code may hold `id-token:
  write`** — concretely, no `workflow_call` workflow, here or anywhere in
  the org, without an explicit `capability-boundary:` marker stating why it
  is safe. That split is the SLSA Build L3 boundary: a certificate minted
  in a job that also executes caller-supplied code would bear this repo's
  identity, and nothing would go red. `lint:capability-boundary` enforces
  it. The rule was previously an absolute ban on `id-token` in this repo;
  it was narrowed because the ban also blocked standalone scheduled
  workflows that run no caller code (Scorecard publishing, watching
  Fulcio's certificate log for the signer identity) — and declining to
  monitor the log for forged signer identities in order to protect the
  signer was self-defeating.
- **This repo must stay public.** Private `.github` repos serve no default
  community health files. Everything here is world-readable; write
  accordingly.
- **The gate is deterministic.** Nothing network-dependent (vulnerability
  feeds, link liveness, schema catalogs, arbitre's online rules) belongs in
  `ci` — those are `audit:*` tasks or the scheduled workflow. One
  exception, by name (#2727): a release commit in the merge queue is
  triaged against the advisory feed, because that merge is the
  release's commitment point. Every other commit, and every
  pull-request run, stays deterministic.

## Conventions

- Every `uses:` pinned to a full commit SHA with a trailing version
  comment. Reusable-workflow callers pin this repo by SHA too.
- Belt linters lint **tracked files only**, listed by `files()`
  (`belt/tracked.py`), the tracked files that are in the working tree;
  a check of a named set (the workflows, the locks) takes `tracked()`
  and refuses a file that is gone (#3704). Both are read
  NUL-safely, never by a tool's own directory walker — lefthook caches
  remote configs inside `.git/`, and walkers find them (#1986).
  Whether a repository has a file is asked the same way:
  `has()`, never `[[ -f ]]`,
  and a git that cannot answer ends the task rather than reading as
  absent (#2013). In Python every question the belt asks of the
  repository it runs in goes through `belt/tracked.py`, one git answers
  no to with a status of its own through `asked()`; another module
  starts git only to ask a remote, or on a scratch repository it made
  (#3063). Each function raises the one `GitUnanswerableError`, carrying
  git's status and words; no command catches it, and `belt/launcher.py`
  ends the task with it as one finding (#2453).
- Belt linters guard for applicability and skip clean: a linter that
  cannot skip cannot run in every org repository.
- Idiomatic code is the default: every tool is used the way it is
  designed to be used, never wrapped or re-implemented — pytest's
  fixtures, hooks, `capfd` and `monkeypatch`, not a helper that
  renames or copies them. One way to do each thing, so nothing drifts.
  Idiom is the tool's designed mechanism, not habit: where a canon rule
  measured against it says otherwise (a lint at maximum, a recorded
  trap such as `set -e` in task bodies), the rule wins.
  The whole code standard is CONTRIBUTING.md's "Code standard",
  which every org repository is served: judged as if written today,
  correct by construction, idiomatic, written for its reader (#2478).
  Guard only against drift that happens without a bad decision; a
  check that polices config the org writes itself guards nothing.
- A task is a file (#2189, #3459): an executable bash file named for the
  task (`mise/tasks/<group>/<name>`; a repository's own in
  `mise-tasks/`), opening `#!/usr/bin/env bash`, its metadata in `#MISE`
  lines, then `set -euo pipefail`. No mise config carries shell in a
  `run`. lint:task-shell holds the opening, so lint:shell, which finds
  shell by its shebang, lints task shell as any shell file.
- Commits: conventional, **imperative**, lowercase subjects, 72-column
  ceiling — enforced by `committed` at commit-msg, pre-push, and in CI.
  PRs are squash-merged; the PR title and body become the permanent
  commit.
- Issues: the mechanism template
  (`.github/ISSUE_TEMPLATE/mechanism.yml`) is the org's shape for
  defect and decision issues — Defect, Decided build, Canon
  consequence, Done when, Sequencing. GitHub applies it only in the
  web new-issue flow, so an issue filed through `gh` or the REST API
  arrives blank: write the five sections by hand. A triage session
  and an orchestrator are run from `docs/triage-brief.md` and
  `docs/orchestrator-brief.md`: one line names the brief, and a change
  to either is a pull request here (#3302).
- Spelling registers: en-US in code and identifiers, en-GB in prose
  (typos runs locale `en`, which accepts both).
- New tools enter the belt only after a docs-first standup, at maximum
  defensible enforcement, verified against this repo before any other.
  Prefer aqua-backed tools (checksums, attestations, no install scripts);
  a tool whose release tags carry a prefix is pinned through `github:`
  with `version_prefix`, because Renovate reads the prefix only there
  (#2491).

## The path wart

Reusable workflows must live in `.github/workflows/`, so from here they
are referenced as
`monumental-archive/.github/.github/workflows/ci.yml@<sha>`. The doubled
`.github` is correct and unavoidable.

## Testing

`mise run ci` locally runs exactly what CI runs — same tasks, same
tools, same versions, from the same lockfile. The one difference is
where: CI runs the gate as three legs, `ci:lint`, `ci:test` and
`ci:properties` (#1740), each split and sharded across runners as
the repository's tasks (#2160) and its `GATE_SHARDS` variable (#3245)
say, the test leg, and clippy, on every platform its `shards.toml`
names (#2932, #3361), and a pgrx extension's suite on one machine per
Postgres major (#1148);
locally `ci` runs the three legs together, reading neither, and
`test:pgrx` runs those majors side by side. Two exceptions are the
workflow's, jobs `ci` the task never reaches: the gate's release
triage (#2727), which runs `audit:deny` and `audit:go-vulns` on a
release commit in the merge queue, and the mutation of the Rust, Go,
Python and TypeScript a change touches, `test:<language>-mutants`
(#2977, #2698), on every pull-request run that touches a language the
repository adopts, where its `GATE_MUTANTS` variable is not `off`.
Shared-workflow changes are
exercised by this repo's own `gate.yml` on every PR, and the release
half by the canon releasing itself. That is the proof for most
changes: no repository waits on a lab run to move its pin.

**The canon runs its own release path first, and that is fine** (#367).
A change to `release.yml`, `publish.yml`, `verify-release.yml` or
`release/*` cannot be rehearsed in the lab: `lint:canon-pins` forces
every consumer pin to name a released `# vX.Y.Z`, the publish guard
takes `refs/tags/v*` only, and `self-publish.yml` passes no `dry-run`.
So cut the release and let it run — **canon tags are cheap**, exactly
like lab tags. `self-publish.yml` ships one class (`source-archive`) in
minutes; a red release costs a version number nobody pins once the
fix-forward lands. Do not reason about what might break, and never let
a release-path change sit unreleased to be argued about.

What the canon does **not** prove is breadth: one class is a smoke test.
`release-lab` publishes `rust-binary,oci-image,wasm-npm,pgrx-extension`
at every Postgres major `docker/pgrx-base-images.toml` maps, at
`dry-run: false`. **A lab release is not a gate**
(ruled 2026-11-14): it was the first step of every release-path change
while a wrong one could drain the org's API budget, and it is no
longer. Renovate moves every repository's pin as soon as a canon tag
exists. Cut a lab release on purpose only when a change is specific
to a class the canon's own release does not ship — an image, an npm
package, a pgrx extension — and nothing in CI exercises it. v1.24.0
is the worked example of running the canon first: a verdict-leg check
that had never met a real attestation refused its own valid decision,
the fix shipped as v1.24.1, and the cost was one version number.

## Open items

The release pass (#28) is **complete and closed**: five artifact classes,
both archetypes, App-minted tags, evidence bundles, repro-check, DOI
minting — proven in the lab at full width and stranger-verified. The
final conformance pass (2026-08-12, canon v1.14.x) closed the last
level-bearing issues: the verifier signs its own verdicts (#264, two
roots of trust), the source chain self-heals with computed levels
(#265), the audit enumerates the population (#266), enrichment (#200),
licences + `lint:licence` (#214), and the per-track mapping docs
(#213) — the org is **done at its declared levels**, and importing
repos is mechanical conformance. Remaining, tracked as issues:
transfers (#83 — pure execution, lab rename first), badge stand-up
(#88 — checklist only), sponsorship (#27), and the watch issues
(`docs/tooling-verdicts.md` names them). Deferred decisions and their
reasons live in the standup PRs (#5–#26); the traps live in #28.
