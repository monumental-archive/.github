# Contributing

Thank you for your interest. These projects are maintained with limited
review bandwidth, so the process below keeps contributions useful for
everyone.

## Process

- **Bugs and ideas**: open an issue. Bug reports and comments are accepted
  in English.
- **Pull requests**: welcome for small, self-contained fixes. For anything
  larger, **please open an issue first** so the approach can be agreed
  before you invest time — unsolicited large changes may be declined
  regardless of quality.
- **GitHub holds three facts itself.** An issue that repeats another is
  closed as a duplicate of it. A list of separate pieces of work is a
  parent issue and its sub-issues, in whatever repositories they live:
  no issue body lists work as checkboxes.
  A block is a blocked-by link, across repositories as within one
  (#3302). None of the three is a line of prose alone.

## Requirements for acceptable contributions

Every change arrives by pull request — nothing lands on `main` directly —
and must pass the organisation's CI gate, which is the coding standard in
executable form:

1. Copy nothing, configure nothing: a clone needs mise and git, and
   nothing else on the machine. Once per clone:

   ```bash
   mise trust
   mise install
   mise x lefthook -- lefthook install
   ```

   The repository's `mise.toml` includes the org's toolbelt, its tools
   and its tasks, at the commit the repository's gate pins (#3459), so
   the second line fetches it and installs what every task may start,
   pinned by the repository's own `mise.lock`. Nothing is copied into the
   clone, and the belt the gate runs is the belt the clone runs. mise
   reads the tasks once from the network and keeps them; after that a
   clone works offline.

   `mise run fix` writes those includes (#3860), in `mise.toml` and in
   each environment's file, below, at the commit and the version the gate
   stub pins. They stand above a marker line; what is below it is the
   repository's own. `renovate.json` is the repository's own file, held
   only to extend the org's preset at a version (#3884); a rule that is
   true of a kind of repository goes in the preset.

   The settings mise runs under are the canon's, in a generated file,
   `.config/mise/conf.d/canon.toml` (#3598): `mise run fix` writes it, and
   `lint:canon-files` holds it to the canon's master. mise takes any other
   config's value over that file's, so the lint also refuses a setting
   the canon decides in the repository's `mise.toml` or another of its
   mise configs. A setting the canon does not decide is the repository's
   own, in its `mise.toml`.

   The belt runs in a clone on Linux and macOS. On Windows the gate
   runs a repository's tests (#3303), and the belt in a clone there is
   not supported.

   The tools of one kind of work are an environment (#3460): `rust`, `go`,
   `python`, `typescript`, `sql`, `release`, `fuzz`, `pgrx` or `pypi`,
   each a `mise.<env>.toml` beside `mise.toml`, with a lock of its own.
   Every repository has `pypi`, the tools that come from the Python
   package index, which `lint:reuse` and `lint:yaml` start (#3580). A task
   names the environments it needs in its header (`#MISE mise_env="rust"`),
   and mise installs them the first time it runs, so nothing else has to
   be installed for it. To install one by hand, run
   `MISE_ENV=<name> mise install`, and to run a tool of one,
   `MISE_ENV=<name> mise x -- <command>`.

   To move a pin, edit its version in the file that holds it and run
   `MISE_LOCKED=0 mise run belt -- lock-follow`, then `mise install`,
   under `MISE_ENV=<name>` where the file is an environment's. The first
   writes every lock of the repository, its environments' among them,
   solved for one fixed machine, so the lock is the same whoever writes it
   (#3932); a `mise lock` by hand solves your own platform for your own
   machine. `MISE_LOCKED=0` lets mise start the task while the
   moved pin has no lock. The canon commit is a pin too: it moves in every
   include and the gate stub together, with the same command after it,
   since the belt's tools are in those locks. To try a version that is not
   locked, for one command, run
   `MISE_LOCKED=0 mise x <tool>@<version> -- <command>`, which writes no
   lock.

2. `mise run ci` locally is **exactly** the check CI runs. If it passes
   on your machine, it passes in CI. Two exceptions are jobs of the
   workflow's that `ci` the task never reaches. On a pull request's
   run, the Rust, Go, Python and TypeScript it touches is mutated
   (#2977, #2698): in a clone, `mise run test:rust-mutants`, `mise run
   test:go-mutants` and `mise run test:python-mutants` run the first
   three, and TypeScript's runs on a runner only. On a release commit in
   the merge queue the gate also triages the lock against the advisory
   feed (#2727). The sign-offs and the capability boundary, which the
   org signs for, `ci` runs as lints, and the gate runs once more in a
   job of its own, `gate (source controls)`, from the canon's tree
   (#3546).

   A repository's own tasks are the files of its `mise-tasks`, and none
   takes a belt task's name, `ci` and its legs among them: mise would run
   it in the belt's place, so the gate's plan job refuses it, and any
   other entry of `[task_config] includes` (#3546). A `[tasks."<name>"]`
   table that sets `mise_env` alone gives a belt task one more
   environment, where the task runs the repository's toolchain.

   Which belt tasks do is said by the task's own file, in the line
   `# gate: repository-toolchain` (#3550). In the gate such a task runs
   through the repository's mise config, with its pins, its `[env]` and its
   hooks, as the repository's own `test` and lints do. Every other belt
   task starts only tools the belt pins, and runs there first, from the
   canon's tree and by the canon's locks: of the repository's config it is
   given `ORG_COMMIT_SCOPES`, `ORG_SQL_KEYWORD_COLUMNS` and
   `FUZZ_TOOLCHAIN` from `[env]`, each a plain string, and the names of the
   environments it has a file for, and nothing else. In a clone both kinds
   read the repository's config. So a tool whose `mise.<env>.toml` the
   repository does not track is missing in both, and the refusal names the
   file (#3589).

   A repository's own test task, a file of its `mise-tasks`, says in the same
   way that it runs from its platform's build, in the line
   `# gate: platform-build` (#4014). In the gate, the tasks that say so are
   built once on each platform, and each runs that build and compiles
   nothing. Such a task runs `measured cargo nextest run`. All of them name
   the same cargo options, in the same order, and set the same values on the
   command (`measured env NAME=value …`), and each chooses its tests in
   nextest's own words (`-E 'binary(=conformance_jxl)'`), never in cargo's
   (`--test conformance_jxl`): a task that names another build is red, and the
   refusal shows both. Any value can decide a build, so a task whose command
   sets one the others do not carries no such line, and keeps a build of its
   own. Doc tests are no part of a nextest build, so
   `test:doc` carries no such line. Where the whole test leg is one job, the
   line changes nothing.

   biome runs once in each kind. `lint:biome` runs before a repository's
   dependencies are installed, so where a `package.json` is tracked it
   leaves out the rules that read them, biome's `project` and `types`
   domains. `lint:biome-types` runs after the install and judges those,
   every other rule again, and whether each `biome-ignore` is still
   used. Where no `package.json` is tracked, `lint:biome` judges
   everything (#3610).

3. **A change that adds or changes behaviour adds the check that holds
   it.** In repositories with a test suite that means a test that fails
   without your change; in configuration and policy repositories it may
   be a lint, an audit task or an assertion in a workflow — whatever
   makes the property you are relying on go red when someone later
   breaks it. As a matter of policy the gate's checks are the
   specification: functionality nothing enforces is functionality the
   next change may silently remove. A bug fix should add the case that
   reproduced the bug.

4. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org)
   with imperative, lowercase subjects (`feat: add the widget`). The
   `commit-msg` hook tells you immediately.

5. Pull requests are squash-merged: the **PR title becomes the commit
   subject and the PR body becomes the commit body**. Write them as the
   permanent history they will be. Where a user sees the change, the
   body also carries the entry they read in the changelog, a
   `Release-Note:` footer ([code standard](#code-standard), "A change a
   user sees says so in their words"). A footer the changelog prints
   (`BREAKING CHANGE`, `Release-Note`) ends at a blank line. A line that
   starts `word:` and a space, or `word #`, directly under one
   (`Closes #17` is such a line) is read as a new footer, by the commit
   format itself, and cuts the entry there; the gate refuses it on the
   pull request.

6. **A citation of an org release in `docs/` names its repository beside
   the version**: `` `.github@v1.24.1` ``,
   `` `monumental-archive/stele@v0.2.2` ``, `stele v0.16.0`, or a link to
   the release itself. `audit:citations` walks exactly that form on the
   Monday cron and resolves each against *that repository's* tags, so a
   fabricated or mistyped version is a red audit rather than a reading
   exercise. A bare `vX.Y.Z` is prose about the world and is not walked
   — golangci-lint's version in a tooling note is not a claim about this
   org's record and needs no anchor — which is exactly why the anchor is
   required of the claims that are. Prefer the `repo@version` form: the
   walk is line-based and a line wrap cannot split it.

7. **Workflow shell**: `lint:workflow-shell` holds every `run:` block
   in a workflow, a composite action or a workflow template to **15**
   non-blank, non-comment lines, heredoc bodies included. A step is the
   least reusable and least testable place logic can live. A block that
   has to stay over the ceiling is listed in
   `security/workflow-shell-debt.txt` by file, step name and exact line
   count, with an issue. The lint is red when the block and its number
   differ, whichever way the block moved, and when the block is gone or
   fits; the number is changed by hand, to the one the lint names. A
   repository with no block over the ceiling carries no debt file and
   passes. There is no per-block ignore.

   **Task files** are held to the same ceiling by `lint:task-shell`:
   task shell lives in files (#2189), and a mise task's file holds at
   most **15** lines counted the same way, its opening
   `set -euo pipefail` aside; no mise config carries shell in a `run`.
   A task file's first line is `#!/usr/bin/env bash`, and its first
   line after that, comments and blank lines aside, is
   `set -euo pipefail` (#3114). A description, `depends`, `env` or a
   `lock` is a `#MISE` line between the two. mise takes any line that
   opens `# MISE` or `# USAGE` for a directive, whatever follows, so a
   comment that wraps in front of a name like `MISE_TASK_DIR` is red too
   (#3969): wrap it elsewhere, or quote the name. A directive has its
   word directly after the `#`.
   No list excuses a task file over it. Where the logic goes, for a
   block or a body:
   - a block that **judges or emits SLSA evidence** moves to stele,
     one stele issue per capability;
   - **anything else** moves to a helper under the repository's own
     tests (the canon's, for the canon's workflows);
   - the block that replaces it is one call, and the old block and its
     debt entry are deleted in the change that replaces them.

   **A helper's language**: logic (parsing, deciding, comparing,
   talking to an API) is Python, stdlib only, so it comes under the
   coverage and mutation legs. Shell is for a sequence of commands, and
   for code that must run where Python is not guaranteed (inside a
   build container, or before any tool is installed). Shell stays in
   three places only: inside a container image the canon does not
   build, before the belt's Python is installed, and in the shell
   libraries those callers source. Shell has no
   coverage figure and no mutation tool in the belt, so logic written
   in it can be tested but never measured.

8. **A file named `*.snapshot.*` is a promise.** A tracked file whose
   name contains `.snapshot.` is a compatibility record, one promise a
   line. A pull request that changes or removes a line of one declares a
   break in its title or body (`break:check`), and a release that lost a
   line since the last one is a major, whatever its commits were typed
   (`stele derive`, `--compat-record`). Adding a line asks nothing. A
   file that is not such a record is not given the name.

## Code standard

The gate holds what a machine can check. This section is what review
holds, in every repository, for every change.

- **Judged as if written today.** The form of a change is the one
  that would be chosen with nothing already there. That the code was
  written that way before, or that a tool once asked for it, is no
  reason to keep a form. Nor is an earlier fix that hides a defect a
  reason against the design that removes it: nothing is played down
  because a patch masks it. Behaviour is the opposite: a change of
  form keeps it, and a change of behaviour is decided in an issue,
  never in passing.
- **Correct by construction.** Where a type or a structure can make a
  wrong state impossible, that is the fix, before a guard, a lint or
  a test that catches the wrong state afterwards: a loader that takes
  bytes alone, so that no caller can decode a document before it is
  checked ([#2478]).
- **A failure carries its finding.** The code that finds a failure
  raises an error holding its words, and the file it concerns where
  there is one. One place writes it. Nothing relies on a finding
  having been written before a raise. A check's verdict on the tree is
  a finding, written by the check (`docs/findings.md`); this rule is
  for code that cannot go on.
- **Idiomatic.** Every tool is used the way it is designed to be
  used, never wrapped or re-implemented, and there is one way to do
  each thing, so nothing drifts. Idiom is the tool's designed
  mechanism, not habit: where a rule of the canon measured against it
  says otherwise, the rule wins. A helper that two changes need is
  made once, by the first change that needs it, and every later
  change replaces its own copy with it.
- **A cached task is sandboxed.** A task that mise caches extends the
  template `cached`, which sets `cache.sandbox`, and lists what it
  reads in its `sources`, so a read it did not list fails, and never
  ends in a result mise gives again for a tree it does not describe
  (#3462). A task that cannot be sandboxed is not cached, such as one
  that starts a package manager or reads the network; nor is one whose
  verdict depends on a name outside the tracked files (a tag, a branch,
  an untracked file), since the sandbox refuses reading a file and not
  listing its name. mise sandboxes on Linux alone, so the template is
  filled in `mise.linux.toml` and a clone on a Mac caches nothing.
- **Written for its reader.** Code is the form a reviewer would
  choose with no tool in the room. A shape made only to quiet a
  mutator, a linter or a formatter is refused at review: a spelling
  that changes nothing is removed, and a rule that demands one is
  turned off with its reason in `docs/tooling-verdicts.md`.
- **A change a user sees says so in their words.** A `feat`, `fix` or
  `perf` commit to a part the repository ships carries a
  `Release-Note:` footer: what a user of that part now observes, with
  the input and the output before and after where an output changed. It
  becomes the changelog entry in place of the subject, as a
  `BREAKING CHANGE` footer already does. The subject stays written for
  whoever reads the history. Review holds it; nothing counts it.
- **A finding is a question about the code.** A lint finding, a type
  error, a surviving mutant or a reviewer's note points at a line,
  and it is read first as a question: could the code be written so
  that the finding does not exist ([#2478])? Making the tool quiet is
  the smaller half of the work. The larger is what the finding says
  about the code: a value nothing reads, a branch nothing reaches, a
  check that cannot fail, a type that forces dead code at every
  caller. A better form that keeps behaviour and stays in the files
  the change holds is the fix, a function or a module restructured
  and not only a line rewritten, so that a change leaves its files
  better code and not only clean.
- **A rule is turned off on evidence.** Before a rule is turned off,
  or a finding is called a false positive, it is checked against the
  compiler and the tool's own documentation, and the org's own config
  is the first suspect. A rule is on with its group, an unstable group
  included (ruff's preview, clippy's nursery): a rule a bump adds
  arrives on, is read on the bump's pull request, and is turned off
  only by name, on evidence. Biome's nursery is named rule by rule,
  because biome has no group switch that takes exceptions, and
  `audit:biome-rules` is red on a nursery rule the config does not
  name. When two rules refuse each other's fix, the one whose remedy
  is the other's finding is turned off. A suppression that moves with
  the code it covers, at the same or a narrower scope and with its
  reason, is not a new one. A suppression stands on the one item it is
  for, never on a file, a module or a crate.
- **The class, not the instance.** Every defect has a cause that
  produced it: a shape, a missing invariant, a tool used two ways, a
  tool that does not fit. A fix removes that cause, so that the whole
  class cannot recur and the reported instance falls out of it. A
  patch to the instance alone stands only when the cause is named and
  shown to be already gone, or outside the repository's code. When
  one failure has already needed a fix, the next step is not a second
  fix: name the cause, and replace or remove the mechanism that
  allows it. Removing the possibility always beats managing it.
- **One of several, all of several.** Where several siblings do
  one job (the mutation legs, the repositories of one kind), a fix
  or a gain found in one is decided for every one of them, in the
  same issue. A sibling takes it, or the issue gives the run that
  shows it cannot. A gain measured in one repository goes to every
  repository of its kind without a measurement of its own.
- **A module is cut where its parts have different users.** The unit is
  the language's own: a Python or TypeScript module, a Go package, a
  Rust module or crate. A part becomes one of its own when another needs
  it, or when it is a command of its own. Length is not a reason, either
  way, and no check counts it.
- **The shape before a guard.** A class is removed by changing the
  shape that produces it. A rule or a test that detects instances is
  a guard: it manages the class, and is named as one. A change that
  keeps the existing shape and adds a guard, switch, skip or
  exception to it names the shape and says why it has to stay; "it
  is what is there" is not a reason. A check whose subject is another
  check (that a guard is still wired in, that a name has not drifted)
  is never the fix: it means the first mechanism can fail silently,
  so that mechanism is reshaped until it cannot. A guard's own tests
  are not a guard on a guard.
- **No guard on what the org writes itself.** A check is for drift
  that happens without a bad decision. One that polices code or
  config the org writes itself guards nothing, and a shape a type
  removes needs no lint.
- **No known gap.** A design never carries "not handled", "recorded
  limit", "no consumer today" or "reopen when". A case the mechanism
  cannot cover means the mechanism is wrong.
- **Written for who uses it.** A product repository (`edtf`,
  `iiif-server` and the like) is a tool other people use: nothing in
  it may assume this org's names, paths or repositories, and a design
  that satisfies only this org's current shape is a defect. The canon
  and the belt are the org's own plumbing: they are held to the org's
  repositories as they are, and machinery for a repository shape none
  of them has is a defect.
- **The files a change holds are left in their best form.** An
  issue's list names the sites that were measured, not the edge of
  the work. A sibling of a listed site, in the files the pull request
  holds, is fixed with it. A site is left only when it is already the
  code a reviewer would choose, and the pull request body names each
  one left and why. A declaration the change alters is updated at
  every importer, on its import and call lines and nothing else in
  those files. A flaw that reaches other files, or changes
  behaviour, is its own issue, and that issue fixes the class.
- **A change says what it found.** The body of its pull request has
  a **Flaws found** section: what the findings showed about the
  code, what the change fixed beyond the sites it was given, each
  site it left and why, and what it sent on to become an issue.
  "Nothing" is an answer, and it is written. A bot's pull request
  (a dependency update, a release) has none.

[#2478]: https://github.com/monumental-archive/.github/issues/2478

## Testing standard

Coverage measures execution, not verification: a line counts as
covered when a test runs it, whether or not any test would fail if
the line were wrong. A repository can reach 100% and still ship bugs
its suite cannot see. A good suite has seven properties, and each is
held by a mechanism with an issue of its own. The issue closes on its
own work and adds the task that runs it to its row.

| # | Property | What breaks without it | Mechanism | Issue |
|---|---|---|---|---|
| 1 | Fails when any behaviour changes | covered lines nothing checks | mutation testing, weekly; on what a change touches, in the gate too | Python: `audit:mutants` weekly and `test:python-mutants` in the gate (mutmut, in process; adopt with a root `setup.cfg` `[mutmut]` naming the unit suite as its test selection) [#1354] [#2177] [#2706] [#2698], Rust: `audit:mutants` weekly and `test:rust-mutants` in the gate (cargo-mutants; adopt with `.cargo/mutants.toml`) [#1355] [#2977], Go: `audit:mutants` weekly and `test:go-mutants` in the gate (gomu; adopt with an empty root `.gomuignore`) [#1356] [#2977], TypeScript: `audit:mutants` weekly and `test:typescript-mutants` in the gate (StrykerJS; adopt with a root `stryker.config.json`) [#1358] [#2977] |
| 2 | Takes every decision both ways | the untaken `else` | branch coverage | Python [#1331], Rust [#1359], TypeScript [#1357], PL/pgSQL (`plpgsql-branches`, plpgsql_check in the repository's test stack; adopt with one teardown call per test database, every database's report merged, statements and branches alike [#2163] [#2169]; its static check of every function body, every check on, rides the same report [#1605]) [#1547], Go: `audit:coverage-go-branches` (gobco's condition coverage, the `go-branches` floor; [tooling verdict][go-branches]) [#1546] |
| 3 | Varies its inputs | the input nobody wrote down | property and fuzz testing | Rust, Go and Python exist (`lint:fuzz-build`, `audit:fuzz`, `audit:go-fuzz`; Rust proptest in the repository's own `test` task and in a pgrx extension's suite, `test:pgrx`, at the belt's seed in the gate, `lint:rust-properties`, and both at a drawn seed in `audit:rust-properties`, [#1930] [#3958]; Hypothesis in `prop_*.py` files, `test:python-properties` and `audit:python-properties`, and `audit:python-fuzz`, which searches them by coverage from what the last search found, [#1332] [#3671] [#3808]); TypeScript in `*.prop.test.*` files (fast-check, the repository's own; `test:typescript-properties` and `audit:typescript-properties`, [#1549]); what a random test owes is a written rule, below |
| 4 | Asserts the exact outcome | tests green for the wrong reason | a written rule; property 1's mechanism catches a breach | this section |
| 5 | Runs on real artifacts, on both platforms | the fixture's imagined world | a written rule: a recorded real artifact outranks a hand-written fixture; the gate runs the suite on every platform the repository's `shards.toml` names, x86-64 Linux where it names none (#2932), and the fuzz search and the repository's own audits on each Linux one of them (#3910) | this section |
| 6 | Reproduces each bug before the fix | the same bug, twice | the regression line in every defect's Done-when; a weekly report; a backfill per repository | [#1335], the canon [#1360], [signer#86], [iiif-server#212] |
| 7 | Is not slower than its last release | a slowdown nobody chose | `audit:speed`, nightly in the deep tests: the last release and the tree, each built with its own pins on one machine and timed on the repository's cases, red past 1.25 times as long; and a case that is a command is counted, red past 1.05 times as many instructions (adopt with a root `speed.toml`) | [#3296] [#3313] |

[#1331]: https://github.com/monumental-archive/.github/issues/1331
[#1332]: https://github.com/monumental-archive/.github/issues/1332
[#1335]: https://github.com/monumental-archive/.github/issues/1335
[#1354]: https://github.com/monumental-archive/.github/issues/1354
[#1355]: https://github.com/monumental-archive/.github/issues/1355
[#1356]: https://github.com/monumental-archive/.github/issues/1356
[#1357]: https://github.com/monumental-archive/.github/issues/1357
[#1358]: https://github.com/monumental-archive/.github/issues/1358
[#1359]: https://github.com/monumental-archive/.github/issues/1359
[#1360]: https://github.com/monumental-archive/.github/issues/1360
[#1546]: https://github.com/monumental-archive/.github/issues/1546
[#1547]: https://github.com/monumental-archive/.github/issues/1547
[#1549]: https://github.com/monumental-archive/.github/issues/1549
[#1605]: https://github.com/monumental-archive/.github/issues/1605
[#2177]: https://github.com/monumental-archive/.github/issues/2177
[#1930]: https://github.com/monumental-archive/.github/issues/1930
[#2977]: https://github.com/monumental-archive/.github/issues/2977
[#3296]: https://github.com/monumental-archive/.github/issues/3296
[#3313]: https://github.com/monumental-archive/.github/issues/3313
[#2163]: https://github.com/monumental-archive/.github/issues/2163
[#2169]: https://github.com/monumental-archive/.github/issues/2169
[go-branches]: docs/tooling-verdicts.md
[signer#86]: https://github.com/monumental-archive/signer/issues/86
[iiif-server#212]: https://github.com/monumental-archive/iiif-server/issues/212

### A helper's logic is tested in-process

Belt Python is tested in the process that runs the tests, and only
there ([#2177]): a test imports the module and calls its functions,
or its `main(argv)` with pytest's `capsys` and `monkeypatch` where the
command line is the unit. A test starts a process to test what is
not belt Python: git, stele, a shell task body, a tool.

The gate runs two suites of a repository's tests, by what a row is
about ([#2706]). A **unit row**'s subject is the package: it imports a
module and calls it, may start a process that is not the package (git
on a tree the row made, a tool), and reads the files delivered beside
the package through the package. A **repository row**'s subject is
the repository as a tree: a task file run as mise runs it, a planted
tree, a tool run on the package's source, a law read from a tracked
file's text, and every row that starts the package's Python as a
child, such as the one that runs the launcher itself, for what only a
real process shows: dispatch, `-I` and the exit status. The one test
for a row: it is a repository row if and only if it needs something
only the repository suite provides. A behaviour of the package is
pinned by unit rows, and a repository row is never the only row that
reaches a function ([#2803]). In the canon the two are
`tests/unit/` and `tests/repo/`: a directory, unlike a marker, scopes
the fixtures, so a unit row cannot reach the tree. mutmut's selection
is the unit suite, named in the repository's `[mutmut]`: mutmut runs
its tests in a copy of the package, and links a row to a mutant only
through calls in the row's own process.

The canon has a third directory, `tests/fuzzer/`, which the gate does
not run ([#3926]). A row belongs there if and only if its outcome waits
on a tool's own clock, as what the real fuzzer has saved when its search
is ended does. The canon's `audit:real-fuzzer` runs it every night, and
the gate holds the same readings by unit rows over input they write.

Coverage and mutation see only what runs in the test's process:
mutmut's map is one whole run's, over the unit suite, and a
function that only a child process or only a repository row reaches
is a `no tests` mutant, which the mutation leg holds red. An in-process
row also skips an interpreter start, 0.06 s on the runner ([#1766]),
and its failure names the function.

A test module's import does no work that can fail ([#2807],
[#2809]): it calls no function of the package, reads no file and
starts no process. Module level holds imports, plain constants,
functions and fixtures; a value is built in a fixture or in the
test, and a `parametrize` row carries the plain inputs the test or
its fixture builds from. An import that raises is a collection
error: the gate's shard listing (`pytest --collect-only`) refuses
on it, so no row of the suite runs in any shard; and in the unit
suite a mutant that breaks an import-time call breaks the import
of the test file, pytest ends with status 4, and mutmut reports
the mutant `suspicious`, which the mutation leg holds red.

**A test that needs a container image fetches it through the belt.**
The fetch is `belt fetch-images`, called from the place the test
framework runs once for the tests that need it (a module- or
session-scoped fixture, a project's global setup), and the container is
then started without pulling. A test never pulls an image by starting
it: a registry that fails once is then a named refusal after its
retries, not a failed test.

[#1766]: https://github.com/monumental-archive/.github/issues/1766
[#2698]: https://github.com/monumental-archive/.github/issues/2698
[#2706]: https://github.com/monumental-archive/.github/issues/2706
[#2803]: https://github.com/monumental-archive/.github/issues/2803
[#2807]: https://github.com/monumental-archive/.github/issues/2807
[#2809]: https://github.com/monumental-archive/.github/issues/2809
[#3089]: https://github.com/monumental-archive/.github/issues/3089

### A test's git names its repository

A git call in a test, or in code a test runs, names its repository's
directory (`git -C <dir>`, or the call's working directory) and is given
an environment without git's repository-local variables, the list
`git rev-parse --local-env-vars` prints. git obeys those over the
directory a command names, and exports `GIT_DIR` to a hook it runs in a
linked worktree, so a call that inherits them writes into the clone the
suite was started from ([#3943]).

The belt runs every repository's tests with `GIT_DIR` and
`GIT_INDEX_FILE` naming no repository (`belt/no_repository.py`), so a
call that inherits them is red wherever the suite runs: git ends with
status 128 and names that path.

[#3943]: https://github.com/monumental-archive/.github/issues/3943

### A test's time is the test's

A test that dates input the belt reads stops the belt's clock, and dates
everything from the moment it stopped it at ([#4016]). The belt reads the
time of day in one place, `clock.now()`, so the test replaces that one
function with pytest's own
`monkeypatch.setattr(clock, "now", lambda: NOW)`, in a
`pytest.MonkeyPatch.context()` inside a property. Two reads of a running
clock are two moments, and a second, or a midnight, that ends between them
turns a right answer red. With one moment a limit's exact second is a row,
and no test leaves a gap around it.

A row reads the real clock in two cases alone: to bracket a read that is
its subject, by a read before it and a read after, and to date input for a
program outside the belt, which has a clock of its own.

[#4016]: https://github.com/monumental-archive/.github/issues/4016

### A copied fixture keeps its source's licence

Property 5 means fixtures captured from elsewhere, and the line that
decides their licence is authorship, not origin. A fixture that holds
another work's source code or prose (a published crate, a bundle of
commits, a vendored file, documentation text) is that work's, so the
pull request that adds it also adds a `REUSE.toml` annotation for its
path, `precedence = "override"`, quoting the source's own copyright
line and licence expression, and the text of each licence it names
under `LICENSES/`. A licence text named `LICENSE`, `LICENCE` or
`COPYING`, in capitals, alone or with a `-` or a `.` directly after it
(`LICENSE-MIT`, `COPYING.LESSER`), is a file reuse does not cover and
takes no annotation; every other copied file of another work does, a
notice and a `LICENSE_APACHE` among them. A capture of facts about
another party (a tool's listing of a package, a registry's index record,
a log's checkpoints, an API's status answer) holds no authored work and
stays under this repository's own annotation. Nothing in a file's bytes
says which kind it is, so review holds the annotation; `lint:licence`
holds the texts, red on any identifier a `REUSE.toml` names without its
`LICENSES/<id>.txt` ([#1589]).

[#1589]: https://github.com/monumental-archive/.github/issues/1589
[#1981]: https://github.com/monumental-archive/.github/issues/1981
[#1987]: https://github.com/monumental-archive/.github/issues/1987
[#3130]: https://github.com/monumental-archive/.github/issues/3130
[#3134]: https://github.com/monumental-archive/.github/issues/3134
[#3154]: https://github.com/monumental-archive/.github/issues/3154
[#3155]: https://github.com/monumental-archive/.github/issues/3155
[#3176]: https://github.com/monumental-archive/.github/issues/3176
[#3177]: https://github.com/monumental-archive/.github/issues/3177
[#3217]: https://github.com/monumental-archive/.github/issues/3217
[#3237]: https://github.com/monumental-archive/.github/issues/3237
[#3310]: https://github.com/monumental-archive/.github/issues/3310
[#3360]: https://github.com/monumental-archive/.github/issues/3360
[#3370]: https://github.com/monumental-archive/.github/issues/3370
[#3671]: https://github.com/monumental-archive/.github/issues/3671
[#3808]: https://github.com/monumental-archive/.github/issues/3808
[#3829]: https://github.com/monumental-archive/.github/issues/3829
[#3926]: https://github.com/monumental-archive/.github/issues/3926
[#3907]: https://github.com/monumental-archive/.github/issues/3907
[#3908]: https://github.com/monumental-archive/.github/issues/3908
[#3910]: https://github.com/monumental-archive/.github/issues/3910
[#3934]: https://github.com/monumental-archive/.github/issues/3934
[#3951]: https://github.com/monumental-archive/.github/issues/3951
[#3958]: https://github.com/monumental-archive/.github/issues/3958

### A random test varies everything its boundary takes

A fuzz target or a property test takes from its generator every input
the code under test takes from outside. A fixed value in the test, where
the product decides anything by that input, is a finding: the code only
other values reach is never run by any search. A value the code only
carries into a message is not one.

Code that takes input from outside the repository's control (a request,
a header, a file, an argument, a document another party wrote) is
reached by a random test. A change that adds such code adds the test, or
shows the one that already reaches it.

Review holds both.

### No number can be bought

- The mutation measure is "no unexplained surviving mutant", never a
  score. A survivor is a reviewer pointing at a line, and it is read
  first as a question about the code: could the line be written so
  this mutant does not exist ([#2478])? A survivor has three outcomes,
  taken in this order ([#1981]):
  1. **The code is redundant or roundabout: delete it, or write the
     better form.** Another path already decides the result, or the
     line holds a value nothing reads, a condition, argument or step
     that changes nothing, or a longer form of a simpler one
     (`reasons.get(job, "").startswith(...)` for
     `job in reasons and reasons[job].startswith(...)`). The deletion
     or the better form is the fix, and nothing is recorded. It keeps
     behaviour, so every test of behaviour passes unchanged, and the
     new form's own mutants are cleared like any other.
  2. **A test can tell: write the assertion.**
  3. **The code must stay, and no input can tell or no test can run
     the line at all: record it**, with a reason, at its site in the
     repository. A mutant no input can tell from the code is recorded
     as equivalent, in a comment that moves with the code (Rust:
     `// mutants:equivalent <mutation>: <reason>`, [#1987]; Go:
     `//mutants:equivalent <type> <column> <original> <written> <reason>`,
     [#3130]; Python:
     `# pragma: no mutate -- <reason>` on the mutant's line, [#2177];
     TypeScript: `// Stryker disable next-line <Mutator>: <reason>`,
     [#1358]), never a line and column in a separate file. A Go record
     names the one mutant it explains, as the leg prints it with the
     arrow left out, and leaves every other on its line a survivor, a
     guard's record below aside; records for several mutants of one
     line stack above it, one for each, two of one name included.
     A line no test can run is an error return after a call that cannot
     fail for the inputs it is given. In Go its mutants are recorded as
     unreachable, in the same form ([#3134]):
     `//mutants:unreachable <type> <column> <original> <written> <reason>`,
     the reason saying which call cannot fail and why. An error guard
     after a call that cannot fail is recorded once, on the guard
     ([#3155]): an `unreachable` record above the `if` names the
     `empty_block` of its emptied body, and explains every other mutant
     in the body that no test runs. Where the emptied body does not
     compile, the record names the `branch_condition` written `false`
     instead ([#3237]). A guard that a seam, a failing writer or a
     bad input can provoke takes a test. A record is the last resort,
     for a site already in its best form, and an equivalent one's reason
     says why no input can tell the two apart. A mutant that only makes
     a loop never end is killed in every leg, as a timeout, so it takes
     no pragma. A pragma that hides no mutant is red in the weekly run
     ([#3177]). There are no org-level exclusions. Where a formatter
     would rewrap a Python statement and move the pragma off the
     mutant's line, the mutated argument goes on its own line with a
     trailing comma; no `# fmt: skip` and no other hand layout.
- A rewrite meets the [code standard](#code-standard): it is the
  code a reviewer would choose with no tool in the room. Moving a
  value into a constant, adding an indirection or rewriting an
  operator into a form the tool does not mutate, only to hide it from
  the mutator, hides the question and is refused at review.
- A survivor that only a change of behaviour can clear is a bug the
  survivor found. Where code or a document the repository answers to
  already settles the right behaviour, the fix matches that source,
  with a test that fails before it. Where nothing settles it, the
  survivor is filed for triage, never decided in the pull request.
- A test that no longer checks behaviour a caller sees (it pins a
  value or step a rewrite removed, or repeats what another test
  asserts) is deleted, and the pull request body names each one and
  why. The mutation run is the guard: a test that was needed leaves
  its mutants alive when it goes. What a test of behaviour asserts is
  never weakened to make a change pass.
- No `#[coverage(off)]`, `# pragma: no cover` or equivalent. Go's
  `//mutants:unreachable` is not one: it takes no line out of a figure.
  The coverage leg still counts the line as not run, against the
  repository's floor, and the mutation leg alone reads the mark. Nor
  can it outlive its claim, as a `no cover` pragma can: a test that
  reaches the line turns the mark red.
- No deleting fail-closed guards to shrink the denominator.
- No test that calls code without asserting on its result.
- A regression test counts only if it fails with its fix reverted, and
  that failure is shown.

### Coverage comes from the one test run

The suite runs once per gate, and coverage is measured in that run
(#1667). A repository's `test` task (its file, `mise-tasks/test`) runs
its test command through the belt's `measured`, which `mise run belt`
starts (#3459):

```bash
mise run belt -- measured pytest
```

With a `.coverage-floor` in the tree, `measured` adds the measurement
to the command's own environment, merging and never replacing, and
`coverage:check` reads what the run measured after it ends. Python is
measured in a pytest run (`pytest …`, its one spelling), which
`measured` runs under coverage from the belt's pytest venv (#2177);
any other Python command measures no Python. Rust is measured in a
nextest run (`cargo nextest run …`); any other cargo command measures no
Rust, a doc-test run included: stable Rust keeps no doc-test binary for
a report to read, so a line only a doc test runs counts as not run.
Without a floor nothing is measured. In a gate whose test leg runs on
several platforms, the run that measures is the one on Linux x64, and the
other platforms run the suite plain (#3952): they run the same tests on the
same source. A line only another platform builds is in no figure, and is
held by the tests of its platform's row. A suite that does not run through
`measured` measures nothing, and a floor whose record names that leg is
red by name.

A Go suite runs the same way, with the repository's own flags:

```bash
mise run belt -- measured go test -race ./...
```

Every `go test` the command starts is measured (#1651), so the
command names no
`-cover`, `-coverprofile`, `-coverpkg`, `-covermode` or `-exec` of its
own; `measured` refuses one by name.

A value for the test command goes on the command, by `env` (#3609):

```bash
mise run belt -- measured env CGO_ENABLED=1 go test -race ./...
```

`measured` reads the command behind `env NAME=value`, whichever runner it
is: it sets the values in its own environment and runs the command alone
(#3620). So a `GOFLAGS` there is merged with the measurement's, and a name
that would replace the measurement is refused. An `env` with an option
(`-i`, `-u`) is refused too. The task's own `env`
(`#MISE env`), an `export` or an assignment in front of `mise run` does not
reach the command where `[env]` sets the same name: `mise run belt` is a
mise of its own, which prepares the task `belt` and gives it the
repository's `[env]` afresh. `lint:task-shell` is red on a task that sets a
name the `[env]` of a tracked mise config also sets, its own or that of a
file it includes such as the belt's, and then starts `mise run`.

### What a pull request pays

The gate stays fast and deterministic. The gate runs as three
legs side by side (#1740): the lints (`ci:lint`), the tests with the
coverage ratchet (`ci:test`) and the property tests
(`ci:properties`), so a pull request waits on its slowest leg, not on
the sum, and a task added to one leg does not slow the others. Each
leg runs on as many runners as the repository splits it into: a
runner per task of its `test`, and the shard counts in its Actions
variable `GATE_SHARDS` (#2160, #3245). The test leg runs whole on each
platform its tracked `shards.toml` names (#2932), side by side; the
lints and the properties read the source, the same on every platform,
and keep one; clippy reads what the compiler builds, and runs on each
platform the repository names (#3361).
A lint whose task file caches it is skipped where nothing it reads has
changed since the default branch's last push that ran it (#3462).
The Rust test tasks that are split, or whose files say
`# gate: platform-build`, are built once on each platform, by one row before
their shards, which run that build and compile nothing (#3384, #4014).
The canon names the image that serves each platform (#2940), and
supplies the means and the defaults (`mise/gate-shards.toml`), never
the split.

`GATE_SHARDS` is TOML, set on a repository or on the organisation, a
repository's own value replacing the organisation's whole, and a change
to it holds from the next run that starts, with no commit:

```toml
lint = 4
[test]
"test:unit" = 4
[properties]
"test:python-properties" = 2
[mutants]
python = 2
[deep-tests]
python = 8
```

A task or a language it does not name gets the canon's default, one
runner for a task. A name that is no task of the repository's is red on
every run, so a task's count is added after the task has merged, and
taken out before the task is removed or renamed.

The gate's Rust builds carry no debugging information (#3399), so a
failing test's backtrace names its functions and not their lines. The
panic's own file and line stay.

Mutation testing repeats the suite once per mutant, so the whole
population runs weekly, on its own mutation workflow, apart from the
audit. What a pull request pays is the code it touches ([#2977]): you
touch it, you kill it. In a repository that adopts a language's
mutation, a job of the gate's own mutates what the change touches, on
the runners its `[mutants]` count names, and a survivor there is red
whether the change made it or it was already there. Each tool selects
in its own way: cargo-mutants, StrykerJS and gomu ([#3237]) by line, and
mutmut by function ([#3089]), so every mutant of a Python function the
change touches is judged ([#2698]). A Python function is
touched when its text, from its first decorator to its last line,
differs from the base's; a change to a module's constants, imports or
docstring touches none. The verdict and the explanations at the site are the
weekly run's. Each mutant's timeout is fixed for Rust, so the verdict
does not depend on how fast the runner is; for Go it is gomu's own, ten
times what the tests that reach the mutant took unmutated, and a mutant
that loops is ended by a count ([#3237]); for Python they are mutmut's
own, from what the mutant's tests took unmutated: thirty times that in CPU
time and fifteen times it by the clock for all of them, and fifteen times
its own time by the clock for each, a second added to each time first; for
TypeScript it is StrykerJS's own, scaled from the time that mutant's
tests took and by how many mutants run at once ([#3154]), because under a
fixed one a mutant whose tests take longer reads as killed. Each test
of Rust's run is held to CPU time too ([#3217]), ten times what it took
unmutated and 30 seconds, so a mutant that loops ends in seconds and the
fixed timeout is left to one that waits. A doc test learns no time of its
own, and is held to the tool's timeout. A Rust mutant's tests start
slowest last, in an order the leg takes from the unmutated run (#3249), and
a quicker test that has caught a mutant starts first for every mutant after
it (#3898).

A Rust mutant is judged by what the gate's test job runs ([#3217]): nextest
with every feature on, then, for a mutant nextest leaves, the doc tests. A
pgrx extension's is judged by `cargo test` under its one Postgres major. So a
plain package has to build with all its features on at once.

A mutation run records no failing case of a random test (#3374): under
mutation one fails on purpose, and a case kept from one mutant would judge the
next. proptest has one switch for recording and replaying, so a Rust run
replays no committed case either, and a case that has to hold is a test of its
own. Go's committed fuzz inputs (`testdata/fuzz/<target>/`) are test inputs
that `go test` runs as ordinary cases and never writes, so a Go run replays
them.

A Rust mutant in a file the leg's platform does not build is not judged
([#3360]): the leg names it `not built here`, by what the compiler says it
read of every target of every crate, and keeps no list. Such code is held
by the tests of its platform's row in `shards.toml`. An item of another
platform inside a file that is built stays a survivor, and red. So code
only one platform builds is a module in a file of its own, behind one
`#[cfg(...)] mod`, and holds only what that platform's API forces there;
what decides anything is in code every platform builds, where the leg
judges it. The weekly run alone says whether a test runs a Rust survivor's
line, and names it `not covered` where none does ([#3907]).

Rust's mutants are listed before any runner starts (#3175). One job,
`gate (rust mutants listing)`, counts those on the change's lines and
starts one runner for every 20, as Go's does, up to the `[mutants]`
count, and none for none. It holds the site records itself, so a change
with no mutant cannot leave one stale.

Go's runners share out the mutants, and none of them judges: gomu can deal
a recorded mutant to one and what its record explains to another
([#3237]). A job before them, `gate (go mutants listing)`, counts the
mutants on the change's lines and starts one runner for every 20, up to the
`[mutants]` count, and none for none, when it names a stale record on those
lines itself ([#3176]). One job after them, `gate (go mutants)`, has gomu
join their reports and gives the one verdict. In the gate a Go record is
held stale only on a line the change adds; the weekly run holds them all,
and there gomu gives some of its verdicts twice, by both of its engines, and
a mutant the two judge differently is red.

Python's mutants are listed before any runner starts too ([#3829]). One
job, `gate (python mutants listing)`, has mutmut generate those of the
functions the change touches, running no test, and starts one runner for
every 20, up to the `[mutants]` count, and none for none. Each runner takes
every n-th of them by name, so no two differ by more than one mutant, and
one function's are shared between them.

A gain in one mutation leg is decided for all four (the
[code standard](#code-standard), "One of several").

TypeScript's runners share out the tests, not the code (#2996).
StrykerJS first runs every test that imports a mutated file, so shares
of the code would each repeat most of the suite. Every runner mutates
the same lines under its own share of the test files, and none of them
judges: one job, `gate (typescript mutants)`, reads every runner's
result and gives the one verdict, and it is red where a runner left
none. A change to any file of a kind StrykerJS can parse, a test file
among them, takes the runners its `[mutants]` count names: which files the
`mutate` list holds is StrykerJS's to say, and it is not installed where
the runners are planned (#3724). Where the count is more than one, a job
before them lists the mutants the change's lines hold, and none of the
runners starts where there are none (#3115).

A `// Stryker disable` comment that hides no mutant is red by its file and
line ([#3154]): weekly, and in the gate in each file the change adds a
line to or takes one from. A deletion beside such a comment starts the
job, since it is the ordinary way to strand one.

The gate judges the first 1,000 lines a change adds to the TypeScript a
repository mutates, in path order. The verdict job names each range left
out, in its log and in the run's summary, and the weekly run judges it:
the cap changes when a survivor there is found, never whether.

The gate judges only what a pull request touches, on the pull request's own run
(#3059). The merge queue and the push to the default branch mutate nothing: they
would judge the same lines again. The push builds what the Rust mutation jobs
start from, each package alone and all together, and judges nothing ([#3370]).
It deletes a cache entry it has replaced in the step after the one that saves
its replacement ([#3951]), and once its jobs have ended, what no save of its own
replaced ([#3908]). It saves a Rust test
build and a Go build again where the repository's own code changed ([#3934]). It
fills what the Python mutation jobs start from too: mutmut's mutants of the
whole package and its map of which tests reach which function ([#3310]). A
mutant not killed on that map is run once more, on one made of the pull
request's own tree. A change that touches none of a language's code starts none
of its runners. A change to a mutation tool or to its config, the repository's
own or the belt's, can move the verdict on lines nobody touched: that is the
weekly run's, which judges every mutant.

Mutation in the gate has one switch for every language, the GitHub
Actions variable `GATE_MUTANTS`, set on a repository or on the
organisation, a repository's own value winning: `off` skips it from the
next run that starts, and any other value, or none, runs it. The gate's
summary says when it is off. The switch changes when a survivor is
found, never whether: the weekly run reads no switch.

Anything that is random (the random half of property testing), needs a
second toolchain (Rust branch coverage), re-runs the suite at
several times its cost (Go condition coverage) or builds two trees and
reads times that are a machine's (`audit:speed`) runs in the deep
tests (`deep-tests`), never on a pull request. One exception reads the
network, by name (#2727): a release commit in the merge queue is
triaged against the advisory feed, because that merge is the release's
commitment point. Every other commit, and every pull-request run, stays
deterministic.

Each search of the deep tests that steers by coverage (`audit:fuzz` and
`audit:go-fuzz` for one target, `audit:python-fuzz` for every `prop_*.py`)
runs for five hours, the largest round figure that leaves room in GitHub's
six for what the job does outside its search (#3807). Code that takes a
processor's own path runs other instructions on each, so the searches of one
target run on a runner of each Linux platform the repository's `shards.toml`
names, and so does each audit the repository defines itself; one that names
no Linux platform has the canon's default ([#3910]). A repository whose
runner minutes are billed names another in the GitHub Actions variable
`FUZZ_SECONDS`, a whole number of seconds, set on a repository or on the
organisation, a repository's own value winning. It holds from the next run
that starts. It is not a switch: a value that leaves a search no second is
red.

The Python search has one runner and no shard, since it moves its time to
the tests still finding new behaviour. It starts from the database the last
run on the default branch kept, the artifact `hypothesis-example-db`, and
keeps its own there after it ([#3808]). A failing input stays in the
database, and every search is red on it until the code holds.

Every job has a time limit (`missing-timeout`, held by `lint:actions`),
except those whose time is the repository's own code at a size the canon
does not know: the jobs of the mutation run and the deep tests that
mutate, fuzz, measure or run property tests, the public API check, a
repository's own audits, the job that waits while the latest release is
rebuilt at its tag, and the job that keeps the Release PR, which runs
the repository's suite where the gate kept no figures. They grow with
the code, so a limit sized from one run would cut off a healthy one
later. GitHub ends any job at six hours, and the report job holds a leg
that reached it red (#3167).

### Every defect issue carries the regression line

A defect's Done-when includes a test that fails before the fix and
passes after, named in the issue — or, when no test can reach the
logic, the file it lives in. The mechanism issue template says so in
its "Done when" description, because work is done from sealed issues.

### Run every test a repository already has

A test the gate does not collect is not a test. A suite under a task
name that `ci` never collects runs only when someone remembers it
(found in monumental-archive#337).

Nor is one that skips where it should run. A test skips for what the
machine is, by its system, never for a tool that a lookup did not find:
a lookup cannot tell a machine that has no such tool from one that lost
it, and the second then stays green with the test not run (#3633). A
tool the suite's task provides is required, and a missing one is red by
its name. What only one system has is skipped on the others, and
required on that one.

## Licensing

By contributing, you agree that your contributions are licensed under the
repository's existing license.

A repository takes contributions on one of two footings. Every one asks
for the sign-off below, and for most that is all. A repository whose
`CLA.md` exists asks for your acceptance of that agreement as well.

### Developer Certificate of Origin

Every commit must carry a sign-off asserting you have the right to submit
it under that license — the [Developer Certificate of Origin
1.1](https://developercertificate.org/):

```bash
git commit -s
```

That appends a `Signed-off-by:` trailer using your git identity, which must
match the commit author. The gate rejects commits without one, and the
commit-msg hook catches it locally first, where redoing the commit is
cheaper than rebasing. To sign off a branch you already wrote:

```bash
git rebase --signoff origin/main
```

Automation signs off too — the release commit and Renovate both add the
trailer — so there is no exemption list to fall out of date.

### Contributor agreement

The sign-off says you may submit the work under the repository's license.
It grants no other terms. A repository that needs more has a contributor
agreement, `CLA.md` at its root, and a record of who accepted it,
`CLA-SIGNERS.md` ([#3906]). Where there is no `CLA.md`, skip this section.

Read `CLA.md`. To accept it, add your own row to the record, in a commit
of your own, in your first pull request:

```bash
printf '| %s | <%s> | %s | `%s` |\n' "$(git config user.name)" \
  "$(git config user.email)" "$(date +%F)" \
  "$(openssl dgst -sha256 -r CLA.md | cut -c 1-64)" >> CLA-SIGNERS.md
git commit -s -m "docs: accept the contributor agreement" CLA-SIGNERS.md
```

The row holds your name, the email of your commits, the date, and the
SHA-256 of the agreement as you accepted it. On a pull request the gate
(`lint:agreement`) asks that the author of every commit has a row for
`CLA.md` as it is there, and that each row was added by a commit of the
person it names, so nobody accepts for you. You do it once. When the
agreement changes, your next pull request adds a row for the new text, by
the same two commands.

The record only grows. No row is changed or removed, by anyone, yours by
you included: a row with a mistake in it stays, and a right one follows it.
Only the holder, whom the record's first row names, changes the agreement
or takes it away. The release commit, the organisation's proposal commits
and Renovate need no row: they author no work of their own.

[#3906]: https://github.com/monumental-archive/.github/issues/3906
