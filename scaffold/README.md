# New-repo scaffold

The files a repo needs to join the org, each at the path it takes there,
a trailing `.stub` stripped. With the workflows in
`workflow-templates/` they are the *entire* per-repo footprint of the
governance stack, and they are of two kinds (#3344).

**The canon's, written by `mise run fix`** and held by
`lint:canon-files`: `.claude/settings.json`,
`.config/mise/conf.d/canon.toml`, `.editorconfig`,
`.github/CODEOWNERS`, `.miserc.toml`, `mise.linux.toml`, `lefthook.yml`,
`mise.toml` and each `mise.<env>.toml` the repository tracks, down to
their marker line, `CLAUDE.md`'s code-standard section,
`SECURITY-INSIGHTS.yml` wherever `REUSE.toml` declares a licence, every
workflow the repository runs, and a first `renovate.json`, held after
that only to extend the org preset (#3884).
What a repository tells them is `.github/canon.toml`, copied from here
once and then its own: the default branch's name, the file of its
contributor agreement where it has one (#3906), and a table for each
workflow, named for its file in `workflow-templates/` and holding the
inputs it passes. `docs/runbook.md`, "Wiring in a repository", step 1 is
the order.

**The repository's own, copied once**: every other file here. Fill it
at creation or migration time; nothing compares it afterwards.

What is deliberately NOT here: the config of any tool only the belt runs.
clippy, rustfmt, arbitre, typos, ruff, mypy, biome's RULES, cargo-deny's
policy, yamllint, rumdl and sqlfluff are configured from `mise/` and passed
to the tool by the task that runs it (#445), so a repo
carries nothing to drift and gets the current rules at the canon SHA it
pins. Everything below is here because something OUTSIDE the belt reads
it — an editor, GitHub, a git hook, the release script — or because its
CONTENT is genuinely per-repo. `deny.toml` holds the lists that describe
one tree and nothing else, and the belt composes them with the policy,
`mise/deny-org.toml` (#3861). A second Cargo workspace copies `deny.toml`
beside its own manifest (`lint:deny` and `audit:deny` check each workspace
with the file beside it, #2009; a cargo-fuzz harness is a member of the one
workspace and has none, #2930).
A Go module's `.golangci.yml` holds the bans that are its own, and the belt
composes them with the policy, `mise/golangci-org.yml` (#3864); there is no
stub, because a module with none has no file. The belt can
deliver a config; it cannot invent a repo's identity. A repo may still
keep its own `_typos.toml` for domain jargon: typos merges it with the
org vocabulary the belt supplies.

`.sqlfluffignore` sits on that same `_typos.toml` footing, and it is not
in this directory because no repo needs one by default. Measured on the
belt's pin, sqlfluff 4.3.0, against the delivered `--config`: the file
is honoured **even when the path is given explicitly**, which is the
question worth asking, since `lint:sql` hands sqlfluff the tracked list
rather than letting it walk. A named file drops out of
the run with a `WARNING` naming the ignore, exit 0. That is the escape
for a GENERATED file only — a pgrx schema snapshot or any other
transcript of what a tool emits, where conforming the file to a style
rule is what breaks it, on the standing rule that a file reformatted
away from what its writer emits stops being evidence. It is repo content
with a written reason per entry, never a silent lowering, and never a
home for findings the repo simply has not fixed. It is not a seam:
nothing in the belt reads it, nothing in a repo declares anything to the
belt, and the org ships no escape mechanism of its own (#694).

Suppressing one finding rather than one file has no form (#2415). The
delivered config sets `disable_noqa`, so a `-- noqa` comment is not
honoured, coded or bare, and `lint:sql` passes `--ignore-local-config`,
so a tracked `.sqlfluff` is not read either: the delivered config is the
only one. hadolint is run with `--disable-ignore-pragma`, so a
`# hadolint ignore=` comment is not honoured, and trivy with
`--ignorefile ""`, so a `.trivyignore` is not read. A finding is fixed,
or said in the tool's own form: a `FROM scratch` image states
`HEALTHCHECK NONE`.

A column named for a keyword is a legitimate name that RF04 reads as a
finding, and the names are repo identity. A repository states them once
as `ORG_SQL_KEYWORD_COLUMNS` in `mise.toml` `[env]`, comma-separated
bare words; the belt composes them onto the delivered config as RF04's
`ignore_words`, and a token that is not a word fails the task.

One consequence to know before reaching for it: a belt-delivered config
is the SAME file for every repo, so anything genuinely repo-shaped in it
has nowhere to go. biome's `domains` block was the live example, and
monumental-archive is the repo that fired it (#695): a React app drew
ten `useQwikValidLexicalScope` findings, a Qwik rule judging React.
A `biome.json` stub is therefore back in this directory — but as an
identity declaration, not a config. The org's rules did not travel with
it and never will; see the entry below.

- `biome.json.stub` — copy it to the root as `biome.json`. It carries
  the repository's biome DOMAINS, and nothing else (#695). The `.stub`
  suffix is the `REUSE.toml.stub` reason exactly: biome walks the tree
  regardless of the path it is handed and treats any `biome.json` below
  a root as a nested root config, which hard-fails every invocation,
  including ones that never touch this directory.

  biome sorts its framework and library rules into domains, and under
  the org's `preset: "all"` every one of them runs whatever the tree
  contains. Declaring what you are does not fix that — measured, adding
  `react` changed nothing at all — so the belt writes `"none"` for every
  framework domain a repo did NOT claim, and computes the whole block
  from this file. Name each framework the repo actually uses:

  ```json
  { "linter": { "domains": { "react": "all" } } }
  ```

  Eleven domains are yours to claim — `react`, `reactNative`, `solid`,
  `next`, `qwik`, `svelte`, `vue`, `drizzle`, `tailwind`, `turborepo`,
  `playwright` — with `"all"` the only value you may write. `project`,
  `types` and `test` are the org's level, not your shape, and naming one
  fails the gate; so does a rule, an `overrides` block, or anything else
  in this file. Claiming a framework you do not have is legal and simply
  turns rules on. NOT claiming one you DO have is not: if a
  `package.json` in the repo declares `react`, the gate makes you say
  so, because silence would turn react's rules off. Leave `domains`
  empty when the repo tracks no framework at all.

  Claiming a domain also decides its NURSERY rules (#720). biome's
  `preset: "all"` does not reach nursery, so a nursery rule is on only
  when the org names it — and a named rule beats its own domain being
  off, which meant a React repo drew Vue's and Playwright's nursery
  rules whatever it declared. The belt now switches those off for you: claim `react`
  and you keep react's six, lose the other frameworks', and keep every
  rule that belongs to no framework at all.

  What this file cannot do is scope a rule that has no domain, and it
  does not need to for `noNodejsModules`, the one that bites a Node
  service: the belt reads `compilerOptions.types` from each tracked
  `tsconfig.json`, and a project whose types hold `node` has the rule
  off for the files it lists (#2116, #2490). Declare Node's types in
  the tsconfig and write nothing here. The smoke file of a `wasm-npm`
  crate needs no tsconfig: the belt reads from the publish stub that a
  release starts it with node (#3976).

- `.github/canon.toml` — the repository's values, above

- `renovate.json` — written where there is none, and then the
  repository's own, held only to extend the org preset, at the version
  Renovate moves it to (#3884). A rule that is true of a kind of
  repository goes in the preset, `default.json`

- `lefthook.yml` — written, at the version the repository's own file
  names. It pulls the org git hooks by remote. Once per clone:
  `mise x lefthook -- lefthook install`

- no `committed.toml`: the commit canon is delivered (#576). A repo that
  restricts its commit SCOPES declares them as `ORG_COMMIT_SCOPES` in
  `mise.toml` `[env]` and the belt composes the two — the rules have one
  definition, the scope list stays repo identity. The belt allows `deps`
  and `canon`, the scopes the canon writes, itself, so a list
  need not name them

- no `.sqlfluff`: the sqlfluff config is delivered and the only one
  read (#2415). A repo with columns named for keywords declares them as
  `ORG_SQL_KEYWORD_COLUMNS` in `mise.toml` `[env]`, and the belt
  composes them onto the delivered config as RF04's `ignore_words`

- `CLAUDE.md` — points a repository's sessions at the org's code
  standard, `CONTRIBUTING.md`'s "Code standard" and "Testing standard"
  in this repository, and never copies it (#2486). A session reads its
  own repository's `CLAUDE.md`, not the canon's, so the pointer is how
  it learns the standard. That section is written; the repository's own
  guidance is everything outside it

- `.claude/settings.json` — written. Claude Code's settings for everyone
  who runs it in the repository. It takes away the line Claude Code adds
  at the end of a pull request's description, which becomes the squash
  commit's body (#4022). What one person sets for this repository goes in
  `.claude/settings.local.json`, which is not tracked.

- `.config/mise/conf.d/canon.toml` — written. The settings the canon
  decides for mise, and the template the belt's cached lints extend,
  empty (#3598): mise reads both before it resolves an include, so
  neither can be included. A new repository copies it once by hand,
  since no task of the belt's starts without it, `mise run fix` among
  them; from then on it is generated. mise takes `mise.toml`'s value of
  a setting over this file's and says nothing, so `lint:canon-files` is
  red on a setting made here and in any other mise config the repository
  tracks. One that is not here is the repository's own, in `mise.toml`

- `mise.toml` — written down to its marker line: the belt's two includes
  (#3459), at the gate stub's commit and version (#3860). Below the line
  is the repository's own, for which the stub holds guidance. A new
  repository copies it once by hand, with the gate stub's commit in place
  of each `<sha>`, since `mise run fix` is the belt's. A file that has no
  marker line is refused, and the refusal prints the line to add. After a
  change of commit run `MISE_LOCKED=0 mise run belt -- lock-follow`: the
  belt's tools are locked in the repository's own `mise.lock`, and a
  locked run refuses a tool that is not

- `mise.<env>.toml` — one for each kind of work, `rust`, `go`, `python`,
  `typescript`, `sql`, `release`, `fuzz` and `pgrx` (#3460), and `pypi`,
  the tools that come from the Python package index (#3580). Each is
  written as `mise.toml` is, where the repository tracks it: to add one,
  `git add` an empty file of its name and run `mise run fix:canon-files`,
  which writes this directory's in it. Add
  `mise.pypi.toml`, which `lint:reuse` and `lint:yaml` are red without,
  `mise.typescript.toml` where the repository tracks a `tsconfig.json`,
  and those the repository needs. Each includes the belt's tools for that
  work, at the same commit, and holds the repository's own pins for it, which
  `mise.toml` does not: mise installs an environment only for a task that
  names it, and the root config's tools for every task. The repository's
  own tasks name theirs too, in their file's header
  (`#MISE mise_env="rust"`).
  `MISE_LOCKED=0 mise run belt -- lock-follow` writes each one's `mise.<env>.lock`

- `mise.linux.toml` — written. The template the belt's cached lints
  extend, which mise reads on Linux alone (#3462): there a lint is
  skipped while what it reads stands unchanged, in a sandbox that
  refuses any other read. `.config/mise/conf.d/canon.toml` states the
  same template empty, so on a Mac every lint runs in full; where no
  config states it, mise refuses every task, naming the template. The
  file pins no tool and has no lock

- `.miserc.toml` — the tree's own mise ceiling (#2439): mise loads no
  config from above the tree, so a worktree nested inside its main
  checkout runs only its own tasks and tools, however mise is started.
  Its `auto_env` has mise read `mise.linux.toml` (#3462). mise reads it
  before any config, so the belt cannot deliver it

- `mise-tasks/test` — the repository's `test` task, as a file (#2189):
  task shell lives in files, each opening `#!/usr/bin/env bash` then
  `set -euo pipefail`, and no mise config carries shell in a `run`. A
  description, `depends` or `env` is a `#MISE` line between the two. The
  stub fails on purpose until the repository writes its suite

- **No stub for Go's lint.** `lint:go` runs golangci-lint v2 in each
  module on the org's policy, `mise/golangci-org.yml`: `default: all` with
  per-rule written disables, gofumpt (extra rules) and gci as formatters
  (#392, #3864). A module that bans something of its own says so in a
  `.golangci.yml` beside its `go.mod`, which may hold three things and is
  refused on any other key:

  ```yaml
  linters:
    settings:
      forbidigo:
        forbid: # a call it bans; forbidigo is on where there is one
          - pattern: ^gh\.Client\.ListRepos$
            msg: enumerate through internal/population
      depguard:
        rules: # an import it bans, under a name the policy does not hold
          jsonx:
            files: [$all, "!**/internal/jsonx/**"]
            deny:
              - pkg: encoding/json$
                desc: use internal/jsonx
    exclusions:
      rules: # where its own forbidigo ban does not apply
        - path: internal/population/
          linters: [forbidigo]
  ```

  A `depguard` rule's name is in lower case and holds no dot, because
  golangci-lint reads any other as another name. The belt's Go tools,
  govulncheck among them, are its `go` environment, which `mise.go.toml`
  includes.

  Two further Go checks need **no config and no stub at all**, because
  both are subcommands of the `go` the belt already pins (#445).
  `lint:go-tidy` runs `go mod tidy -diff` per tracked `go.mod` — it
  fails with the diff and writes nothing, and `fix:go-tidy` applies it.
  It catches what golangci-lint structurally cannot: golangci reads
  packages and never the manifest, so an import with no requirement, a
  requirement nothing imports, or a drifted `go.sum` are invisible to
  it.

  And **fuzzing costs a Go repo nothing to switch on**: write a
  `func FuzzXxx(*testing.F)` in any `_test.go` and the belt finds it by
  asking the toolchain, with no list to register it in. From then on
  `lint:go-fuzz-seeds` replays its seed corpus in the gate under the
  race detector, and `audit:go-fuzz` fuzzes it twice in the deep tests —
  plain for throughput, then `-race`, because the two instruments find
  different things and the plain pass is 31× faster (measured). What to
  fuzz is the repo's call: the surfaces worth targeting are the ones
  that parse bytes someone else produced.

  The loop matters more than the run. The `propose` job of
  `repo-deep-tests.yml` opens a pull request with every crashing input
  and every input that raised its target's coverage, each at its path
  under `testdata/fuzz/<Target>/` (#1897). Every run rebuilds it as the
  default branch's head plus one commit, and a commit pushed to its
  branch is lost (#3257). A crash keeps that pull request's gate red: it
  is fixed in a pull request of its own that carries the input, and
  **merging that** is what makes the crash a regression test, which the
  gate replays forever after. No machine merges either.
  Seed corpora belong in `f.Add(...)` or `testdata/fuzz/<Target>/`, and
  should come from real artifacts the system has actually produced
  rather than hand-written examples — an input that was never emitted
  by the real thing proves little about the real thing.

- `tsconfig.json` — the TypeScript canon (#445, corrected by #699). It
  carries **every one of the org's strictness dials**, and that is not
  duplication. This file had the opposite instruction until #699 — carry
  no strictness at all, because `lint:types` passes every dial on the
  command line where a compiler flag beats the same key even under `-p`.
  That is true of `tsc` and false of every other type-aware tool, because
  those tools read this file and never see the belt's command line.
  Measured on monumental-archive, three states, one variable:

  | `tsconfig.json` | `eslint --max-warnings 0` |
  |---|---|
  | its own config, strictness present | 0 errors |
  | stripped, per the instruction this replaces | **935 errors** |
  | raised to the full org level | 0 errors |

  The 935 are typescript-eslint reading a weaker program —
  `dot-notation` 590 once `noPropertyAccessFromIndexSignature` is gone,
  `no-unnecessary-condition` 345 once the null-checking dials move.
  Nothing about the code changed. biome moves the same way: its `types`
  and `project` domains resolve the same TypeScript program. One fact,
  two readers, and this file is the only one both can see — exactly what
  `.editorconfig` already does for caps that belt formatters also
  enforce.

  `lint:tsconfig-dials` holds you to it, deriving the comparison from
  `mise/tsc-flags.txt` and nothing else. A dial stated WEAKER than the
  org's fails; a dial ABSENT fails, because absent is the whole defect.
  Stricter is never inspected — name dials the org does not, freely.
  In a monorepo, state them once in the root config and `extends` it
  from each project: the check reads what `tsc --showConfig` resolves,
  so inheritance counts and you never write them twice.

  The rest of the file is still the only thing the belt cannot invent —
  what the project *is*: which files it contains, server or browser,
  which module system, which type packages. Adjust `include`, `lib` and
  `types` to the repo and leave the dials alone. Two rules ride with it: **no
  `references`** (build mode refuses the org's flags, so a referenced
  project would be checked at whatever level the repo chose) and **no
  `allowJs`** (TypeScript refuses `isolatedDeclarations` alongside it —
  a TypeScript repo is TypeScript). Every tracked `.ts` file must land
  in some project or the gate says so. One thing that bites on first
  contact: under `module: nodenext` the belt's `verbatimModuleSyntax`
  refuses `export` in a package that never declared `"type": "module"`
  in `package.json` (`TS1287`). That is the flag working — it is the
  check that stops a package from silently being CommonJS while its
  source reads as ESM — so declare the type rather than lower the flag.

**Pick the licence — this is a step, not an afterthought (#214).** The
choice is per-repo (Rust repos conventionally dual-license
`MIT OR Apache-2.0`; the canon itself is 0BSD): land `LICENSE` at the
root, the matching text in `LICENSES/<SPDX-ID>.txt`, and fill
`REUSE.toml`'s `SPDX-License-Identifier`. With no licence the default
is all rights reserved — the opposite of publishing anything — and
`lint:licence` in the belt reddens the gate until the choice is made.

**No contributor agreement is here (#3906).** The text of one is the
repository's, as its licence is. A repository that takes contributions
under one follows `docs/runbook.md`, "Taking contributions under an
agreement".

- `.bestpractices.json` — OpenSSF Best Practices pre-fill (#347). The
  badge app reads this file from the repo root and proposes answers, so
  registering a new repo starts from the org-wide answers already made
  rather than a blank form — the *majority* still differ per repo and
  are left as `?`, so treat this as a head start, not a shortcut. Each
  pre-set answer cites its control by URL, and `lint:bestpractices`
  holds it there (#1288). Derived from the canon's
  earned entry ([project 14058](https://www.bestpractices.dev/projects/14058)),
  trimmed to answers that are true **org-wide because the controls are
  inherited**: the org rulesets and security configuration, the DCO, the
  shared gate, and the community health files this repository serves as
  org defaults (SECURITY, CONTRIBUTING, CODE_OF_CONDUCT, GOVERNANCE,
  SUPPORT). Anything a repo could vary is `?`, which the app ignores, so
  a stale placeholder proposes nothing rather than something false.

  **Signed releases, SBOMs and attestations are deliberately `?`, not
  Met.** They are true of the canon and false of a repo on its first
  day, and a stub that asserts them would have every new repo claim a
  release it has never cut. Same for the whole `version_*` and
  `release_notes*` family. Inherited *controls* may be carried; earned
  *outcomes* may not.

  Three traps the derivation avoids, recorded so edits keep avoiding
  them:

  - **Baseline criteria must use the `osps_ac_01_01` key form**, never
    the `OSPS-AC-01.01` form the project download renders. The input
    whitelist is built from the criteria YAML keys, and a miss is
    skipped in silence — an unrenamed file drops all 64 Baseline
    criteria while the metal series fills normally. See
    [`docs/best-practices.md`](../docs/best-practices.md) for the
    source references and the one-line check.
  - `build_*` answers must NOT be copied from the canon (N/A there, Met
    in any repo the repro gate builds), and each `build_*` criterion
    hangs on its *own* escape clause — never write "no build system
    exists".
  - A consuming repo will legitimately **outscore** the conformance
    root — that is the design, not a regression.

Conditional files, wired per the runbook's "Wiring in a repository"
section (`docs/runbook.md`): the `release.yml` and `publish.yml` tables
for versioned repos (there is no `cliff.toml` stub — git-cliff retired in
issue #507, and `stele derive version` carries the conventions),
`CHANGELOG.md` for those same repos (a preamble and nothing else: the
release path writes every section below it, and it reads a version
inside an `h2` as that version's section, so an invented heading naming
one refuses the release — #742, and `lint:release-stub` requires the
file wherever `release.yml` exists), `CITATION.cff` where citable —
rendered by `fix:citation` from `REUSE.toml`, and required by
`lint:citation` where the stub passes `mint-doi: true` (#316) and
refused by it everywhere else (#3886) —
`REUSE.toml` + `README-badges.md` for the badge surface.

`SECURITY-INSIGHTS.yml` is the master of every repository's security
statement, never copied: `fix:canon-files` writes a repository's from it
wherever `REUSE.toml` declares a licence, with the repository's name, its
licence expression and, where it runs `release.yml`, its releases
(#3341). The canon's tests hold the renderings to the OpenSSF Security
Insights v2.2.0 schema, vendored unedited at
[`security/security-insights.cue`](../security/security-insights.cue).

Once per clone:

```bash
mise trust
mise install
mise x lefthook -- lefthook install
```

And per migration: attach the org security configuration (transferred
repos do not inherit the default) and run `belt repo-baseline apply`
from the `.github` checkout. Rulesets need nothing — they are
org-level, scope `~ALL`, and cover a repository the moment it lands.
