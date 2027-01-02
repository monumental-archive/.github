# Changelog

All notable changes to this project are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html)
over the surface named in [MAINTENANCE.md](MAINTENANCE.md).

## [13.0.3](https://github.com/monumental-archive/.github/compare/v13.0.2...v13.0.3) - 2027-01-02

### Documentation

- settle a lane's base before its pull request opens (#4051) ([#4052](https://github.com/monumental-archive/.github/pull/4052))

### Dependencies

- update monumental-archive/signer to 6d82ab3 ([#4049](https://github.com/monumental-archive/.github/pull/4049))

## [13.0.2](https://github.com/monumental-archive/.github/compare/v13.0.1...v13.0.2) - 2027-01-02

### Fixed

- a nextest test task of a few thousand tests can run from its platform's build, or in shards that large, on Windows. It was red before a test ran, with nextest's `thread 'main' has overflowed its stack`. ([#4042](https://github.com/monumental-archive/.github/pull/4042))
- a nextest test task that runs from its platform's build may write a short cargo option with its value on (`-pname`, `-Fname`), or several short options as one word (`-rpname`, `-vpname`). It was red at its listing with nextest's usage text, exit 2. ([#4041](https://github.com/monumental-archive/.github/pull/4041))
- a nextest, pytest or vitest test task may write `--` on its command (`cargo nextest run --workspace -- --skip slow`, `pytest -- -odd.py`). nextest's was red where the task is split or runs from its platform's build, with "failed to parse test binary arguments `--message-format`: arguments are unsupported"; pytest's was red in every run, with "file or directory not found: -c"; and vitest's coverage was not measured. ([#4043](https://github.com/monumental-archive/.github/pull/4043))

### Documentation

- leave the footer a cloud machine adds after the sign-off ([#4039](https://github.com/monumental-archive/.github/pull/4039))

## [13.0.1](https://github.com/monumental-archive/.github/compare/v13.0.0...v13.0.1) - 2027-01-02

### Fixed

- a nextest test task may say on its command how its tests are run and reported (`--success-output final`, `--retries 2`, `-j 2`) and still be split, or run from its platform's build. It was red with "`cargo nextest list … --success-output final --message-format json` failed (exit 2), so the share cannot be listed". ([#4034](https://github.com/monumental-archive/.github/pull/4034))

### Documentation

- drop the conflict lists a pull request's opening measures ([#4028](https://github.com/monumental-archive/.github/pull/4028))

### Dependencies

- update monumental-archive/signer to 9771963 ([#4030](https://github.com/monumental-archive/.github/pull/4030))

## [13.0.0](https://github.com/monumental-archive/.github/compare/v12.0.0...v13.0.0) - 2027-01-01

### Breaking

- `lint:canon-files` is red until a repository tracks `.claude/settings.json`, which takes away the line Claude Code adds to a pull request's description. In the pull request that takes this version, run `mise run fix:canon-files` and `git add` the file. A setting of one person's goes in `.claude/settings.local.json`. ([#4026](https://github.com/monumental-archive/.github/pull/4026))

### Added

- **gate:** a test task whose file says `# gate: platform-build` runs from one build on each platform, shared with every other task that says so and with the Rust test tasks on several shards. Each such task compiled its own and kept its own cargo cache. All of them name the same cargo options and set the same values on the command, and one that differs in either is red with both shown. ([#4020](https://github.com/monumental-archive/.github/pull/4020))

### Changed

- ask git about a belt command's own tree with no root ([#4021](https://github.com/monumental-archive/.github/pull/4021))

### Fixed

- a Rust release's `THIRD-PARTY-LICENSES/` no longer names an optional dependency that a feature names weakly (`dep?/feature`) and nothing turns on. `lint:notices` and the release no longer refuse a change because such a crate ships no licence file. A tracked `THIRD-PARTY-LICENSES/<name>@<version>/` for one can be deleted. ([#4006](https://github.com/monumental-archive/.github/pull/4006))
- `lint:reuse` and `lint:trivy` no longer need `rsync` on the machine. Without it they ended `rsync: No such file or directory`, status 127, and on macOS they were red on a tracked link that names nothing. A tracked file missing from disk is now named in one line, `lint:trivy: gone.txt: could not be copied: No such file or directory`, with status 1 where it was 23. ([#4009](https://github.com/monumental-archive/.github/pull/4009))
- `lint:msrv` takes a crate's `rust-version` from the crates a build of it compiles. Before, a dependency that was locked but turned on by no feature could raise the number the lint asks for. The Rust tasks no longer read `CLIPPY_FEATURES`: every crate but a pgrx extension is compiled with `--all-features`. ([#4008](https://github.com/monumental-archive/.github/pull/4008))
- `lint:reuse` and `lint:trivy` leave out a tracked file that is gone from disk. A deletion not yet committed turned both red, `lint:trivy: gone.txt: could not be copied: No such file or directory`. `audit:go-fuzz` gives the system's reason for a file it cannot copy. ([#4015](https://github.com/monumental-archive/.github/pull/4015))
- name what a test's machine lacks, and hide the pr footer ([#4026](https://github.com/monumental-archive/.github/pull/4026))
- **belt:** `lint:go` and `fix:go` no longer fail while another golangci-lint runs on the same machine. Where golangci-lint could not judge a module (a timeout, no Go file), `lint:go` now says `golangci-lint exited 5: it could not judge every file, and says why above`, where it said `findings above — run fix:go`. ([#4003](https://github.com/monumental-archive/.github/pull/4003))
- **belt:** `lint:python`, `lint:python-types`, `lint:markdown` and `lint:sql` no longer report findings where their tool could not judge. With a config rumdl cannot read, `lint:markdown` now says `rumdl exited 2: it could not judge every file, and says why above` and ends with 2, where it said `findings above — run fix:markdown` and ended with 1. ([#4004](https://github.com/monumental-archive/.github/pull/4004))

### Documentation

- give a cloud lane its text and let no lane wait on a run ([#4002](https://github.com/monumental-archive/.github/pull/4002))
- keep stacks by rebase and chain lanes by need alone ([#4025](https://github.com/monumental-archive/.github/pull/4025))

## [12.0.0](https://github.com/monumental-archive/.github/compare/v11.0.0...v12.0.0) - 2027-01-01

### Breaking

- a Go module's `.golangci.yml` holds its own bans alone: `linters.settings.forbidigo.forbid`, `linters.settings.depguard.rules` and `linters.exclusions.rules` for `forbidigo`. `lint:go` refuses any other key by name: delete it. The policy is the canon's `mise/golangci-org.yml`. ([#3991](https://github.com/monumental-archive/.github/pull/3991))
- **release:** a `wasm-npm` release is refused before the build where the repository does not pin `wasm-bindgen` and `binaryen` in its mise config. Add both, for example as `github:wasm-bindgen/wasm-bindgen`, at the version `Cargo.lock` holds for the crate, and `github:WebAssembly/binaryen`, and pin the crate exactly in its manifest (`wasm-bindgen = "=<version>"`). ([#3984](https://github.com/monumental-archive/.github/pull/3984))

### Added

- `lint:go` and `fix:go` run on the org's policy with no `.golangci.yml` in the repository. A module's own file adds its own bans to it. ([#3991](https://github.com/monumental-archive/.github/pull/3991))
- **audit:** a repository's own audits and its fuzz search run on every Linux platform its `shards.toml` names, each row named for its platform where there are several. Before, they ran on x86-64 alone. ([#3992](https://github.com/monumental-archive/.github/pull/3992))
- **gate:** a repository can take contributions under a contributor agreement. Name its file as `agreement` in `.github/canon.toml`, and `lint:agreement` holds each pull request's authors to a row of their own in `CLA-SIGNERS.md`. A repository that sets no such key is unchanged. ([#3994](https://github.com/monumental-archive/.github/pull/3994))
- **release:** a `wasm-npm` release builds with the `wasm-bindgen` and `wasm-opt` the repository pins, and wasm-pack downloads neither. A `wasm-bindgen` at another version than the crate's in `Cargo.lock` ends the build. ([#3984](https://github.com/monumental-archive/.github/pull/3984))

### Fixed

- `mise run fix` no longer writes a CITATION.cff into a repository whose publish workflow does not pass `mint-doi: true`; `fix:citation` says `no mint-doi request, skipped`. Where such a repository tracks a CITATION.cff, `lint:citation` is now red and says to delete it. ([#3988](https://github.com/monumental-archive/.github/pull/3988))
- `lint:biome` refuses every line that holds `biome-ignore-all`, `biome-ignore-start` or `biome-ignore-end`, and `lint:coverage-exclusions` every place a script or a Go file holds a coverage hint's words, such as `v8 ignore`, on one line or over two. Some such comments passed before, as one below a backtick in JSX text did. The words in a string, a template or a regex are now refused too: write that text so that the file does not hold them. ([#3982](https://github.com/monumental-archive/.github/pull/3982))
- The belt refuses a URL that is `http` or `https` alone, by name. It used to build a request to `http://` or `https://`. ([#3998](https://github.com/monumental-archive/.github/pull/3998))
- **audit:** `audit:fuzz` reports an input that takes nine seconds or more, and keeps it for the corpus as it keeps a crash. Before, an input was reported as slow only after twenty minutes. The finding now reads "<target> failed", where it read "<target> crashed". ([#3997](https://github.com/monumental-archive/.github/pull/3997))
- **belt:** `lint:task-shell` is red on a comment line that mise reads as a directive, such as `# MISE_TASK_DIR names it`, and names the file and the line. A pgrx job's log no longer opens with `invalid usage spec in task file`. ([#3987](https://github.com/monumental-archive/.github/pull/3987))
- **biome:** `lint:biome` quotes a domain value it refuses as `biome.json` holds it: `"react": true` is no longer shown as `"react": "True"`. ([#3979](https://github.com/monumental-archive/.github/pull/3979))
- **biome:** `lint:biome` no longer reports `noNodejsModules` on the `tests/smoke.mjs` of a crate the publish stub ships as `wasm-npm`. No tsconfig and no `biome-ignore` is needed for it. ([#3986](https://github.com/monumental-archive/.github/pull/3986))
- **gate:** A gate run is no longer red because a push to the default branch replaced the stored shard times while the run's shards were starting. Every shard of a run takes the times from the run's own artifact, `shard-times`. ([#3985](https://github.com/monumental-archive/.github/pull/3985))
- **python-fuzz:** start each searched test clean of the job ([#3996](https://github.com/monumental-archive/.github/pull/3996))
- **standing-issue:** a red-check issue shows every whole last line of a log that fits its limit. A failing step whose last line is over 12,000 characters shows that line's end. Before, it showed only `(1 earlier lines not shown)`. ([#3981](https://github.com/monumental-archive/.github/pull/3981))

## [11.0.0](https://github.com/monumental-archive/.github/compare/v10.0.0...v11.0.0) - 2027-01-01

### Breaking

- **pgrx:** a pgrx extension built from this release on does not install or update in a database whose encoding is not UTF8. Move the data to a UTF8 database first. ([#3966](https://github.com/monumental-archive/.github/pull/3966))
- **release:** a `wasm-npm` release is refused before the build where the crate directory tracks no `tests/smoke.mjs`. Add the file: it takes the path of the package's entry as its one argument, imports it, and exits non-zero on the first thing wrong. ([#3967](https://github.com/monumental-archive/.github/pull/3967))

### Added

- **audit:** `audit:rust-properties` also runs a pgrx extension's suite, `test:pgrx`, at the seed it draws, after the repository's `test`. Before, a property inside the extension was drawn at the gate's seed alone. Each red task is named with the line that reproduces it. ([#3968](https://github.com/monumental-archive/.github/pull/3968))
- **pgrx:** a pgrx extension's install and update scripts refuse a database whose encoding is not UTF8. Before, `CREATE EXTENSION` succeeded in a LATIN1 or SQL_ASCII database, and the first query over text that is not ASCII failed. Now `CREATE EXTENSION` itself fails, and its error names the extension, its version and the encoding it found. ([#3966](https://github.com/monumental-archive/.github/pull/3966))
- **release:** a `wasm-npm` release installs the tarball it packed and runs the crate's `tests/smoke.mjs` on the package's entry. A package the file fails on is not signed or published. ([#3967](https://github.com/monumental-archive/.github/pull/3967))

### Documentation

- keep the build and the gate out of a triage session (#3960) ([#3961](https://github.com/monumental-archive/.github/pull/3961))

### Dependencies

- update hypothesis to ==6.179.0 ([#3964](https://github.com/monumental-archive/.github/pull/3964))
- update monumental-archive/signer to 3793f91 ([#3972](https://github.com/monumental-archive/.github/pull/3972))

## [10.0.0](https://github.com/monumental-archive/.github/compare/v9.0.3...v10.0.0) - 2027-01-01

### Breaking

- **gate:** `test-platform.yml` asks for `actions: write` beside `contents: read`. ci.yml calls it and grants it, and a gate stub already grants ci.yml the same, so no repository changes anything. ([#3956](https://github.com/monumental-archive/.github/pull/3956))
- `surface.snapshot.txt`: 1 of the 410 lines v9.0.3 recorded are changed or gone

### Added

- `lint:deny` passes in a workspace that has cargo-hakari's config, `.config/hakari.toml`. The crate the tool generates may name a package with a version of its own. Every package it names is still judged by licence, source, build script and version. ([#3950](https://github.com/monumental-archive/.github/pull/3950))
- **gate:** in a gate whose test leg runs on several platforms, coverage is measured on Linux x64 alone, and the other platforms run the suite plain. Before, each platform measured and the reports were merged. A line only another platform builds no longer counts in the figure. ([#3955](https://github.com/monumental-archive/.github/pull/3955))
- **gate:** a push to the default branch deletes a cache entry in the step after the one that saves its replacement, and no longer at the end of the run, so a repository near GitHub's 10 GB limit keeps the entries its pull requests restore. ([#3956](https://github.com/monumental-archive/.github/pull/3956))

## [9.0.3](https://github.com/monumental-archive/.github/compare/v9.0.2...v9.0.3) - 2027-01-01

### Dependencies

- update monumental-archive/signer to 8ecd039 ([#3947](https://github.com/monumental-archive/.github/pull/3947))

## [9.0.2](https://github.com/monumental-archive/.github/compare/v9.0.1...v9.0.2) - 2027-01-01

### Fixed

- A test, or code a test runs, that starts git with the environment it inherited is now red wherever the belt runs the suite. Before, `git -C <dir> add .` in such a test staged into your real clone when the suite ran from a push hook in a linked worktree, and passed. Now git ends with status 128 and names `belt/no_repository.py`, which says how to fix the call. ([#3944](https://github.com/monumental-archive/.github/pull/3944))

## [9.0.1](https://github.com/monumental-archive/.github/compare/v9.0.0...v9.0.1) - 2026-12-31

### Fixed

- `belt lock-follow` and `belt canon-bump` write the same mise lock on a Mac and on Linux. A `conda:` tool is solved for one fixed machine (macOS 13.0, glibc 2.28), where a Mac used to lock it for its own macOS. To move a pin by hand, run `MISE_LOCKED=0 mise run belt -- lock-follow` in place of `mise lock`. `mise run fix` rewrites the comment at the head of `mise.toml`. ([#3940](https://github.com/monumental-archive/.github/pull/3940))

### Performance

- a Rust test row and a Go row of the gate start from a build of the default branch's current code: a push to the default branch that changes it saves the row's cache entry again. ([#3935](https://github.com/monumental-archive/.github/pull/3935))

### Documentation

- file a repository's half under the change's own issue (#3930) ([#3931](https://github.com/monumental-archive/.github/pull/3931))

### Dependencies

- update monumental-archive/signer to 960ab68 ([#3937](https://github.com/monumental-archive/.github/pull/3937))

## [9.0.0](https://github.com/monumental-archive/.github/compare/v8.0.1...v9.0.0) - 2026-12-31

### Breaking

- **gate:** the job that calls `ci.yml` has to grant `actions: write` beside `contents: read`. Without it the gate starts no job. `mise run fix:canon-files` writes the grant into the gate stub. ([#3920](https://github.com/monumental-archive/.github/pull/3920))
- `surface.snapshot.txt`: 1 of the 410 lines v8.0.1 recorded are changed or gone

### Added

- the gate's Python mutation jobs, and the weekly run's, start from what `gate (python mutation build)`, a new job on the push to the default branch, made, where each made every mutant and ran the whole suite first. mutmut now also mutates decorated functions and the methods of nested classes. ([#3885](https://github.com/monumental-archive/.github/pull/3885))
- `lint:vendored` accepts a `PINNED.toml` that pins a published archive, with `archive` (its http or https address), `sha256` (the archive's own) and `upstream_path`, where there is no repository and commit to name. Before, it was red with `is missing required key 'commit'`. A manifest that has keys of both forms is red. A tracked file under `vendor/` is no longer spell-checked by `lint:typos`, in its name or its text. ([#3923](https://github.com/monumental-archive/.github/pull/3923))
- **gate:** a push to the default branch deletes the cache entries it has replaced, in a new job of the gate, `gate (cache prune)`, so the entries a pull request restores are no longer ejected to make room for them. ([#3920](https://github.com/monumental-archive/.github/pull/3920))

### Fixed

- `gate (python mutation build)` starts `test:python-mutants`, so it has the tools a repository's `[tasks."test:python-mutants"]` names. Before, it had the `python` environment's alone, and was red where the suite starts another. ([#3895](https://github.com/monumental-archive/.github/pull/3895))
- In a mutation run of Rust, a quick test that has caught a mutant starts first for every mutant after it. Before, each mutant waited for every quick test named before the one that catches it. ([#3914](https://github.com/monumental-archive/.github/pull/3914))
- The Python mutation leg runs a newer mutmut. A mutant that raises `KeyboardInterrupt` now counts as killed; it was red. The build on the default branch runs `mutmut prepare` and judges no mutant. ([#3924](https://github.com/monumental-archive/.github/pull/3924))
- **belt:** `audit:python-fuzz` names a failure once where the search ended while saving its shrunk form. Before, it also named the same failure as an input saved without its account, for the next search to try again. ([#3927](https://github.com/monumental-archive/.github/pull/3927))
- **mutants:** In the gate, a surviving Rust mutant no longer starts a coverage run, and its doc tests judge the change's lines alone. A survivor no test reaches is named `survived` there, and `not covered` in the weekly run alone. ([#3921](https://github.com/monumental-archive/.github/pull/3921))

### Performance

- Every belt command starts with less work: it no longer loads Python's HTTP modules unless it asks a host, and the launcher builds its argument parser only for a wrong command. ([#3925](https://github.com/monumental-archive/.github/pull/3925))

### Documentation

- run a lane's lints together, not one at a time (#3899) ([#3900](https://github.com/monumental-archive/.github/pull/3900))
- keep a repository's upstream waits in one issue (#3912) ([#3913](https://github.com/monumental-archive/.github/pull/3913))

### Dependencies

- update monumental-archive/signer to 33dd0f2 ([#3890](https://github.com/monumental-archive/.github/pull/3890))
- update jdx/mise-action to v5.7.0 ([#3901](https://github.com/monumental-archive/.github/pull/3901))
- update monumental-archive/signer to 97d9fdf ([#3902](https://github.com/monumental-archive/.github/pull/3902))
- update hypothesis to ==6.177.4 ([#3903](https://github.com/monumental-archive/.github/pull/3903))
- update hypothesis to ==6.177.5 ([#3904](https://github.com/monumental-archive/.github/pull/3904))
- update hypothesis to ==6.178.0 ([#3905](https://github.com/monumental-archive/.github/pull/3905))
- a job that installs mise tries the download again when github.com answers `403`; before, the first `403` ended the job. ([#3918](https://github.com/monumental-archive/.github/pull/3918))

## [8.0.1](https://github.com/monumental-archive/.github/compare/v8.0.0...v8.0.1) - 2026-12-30

### Fixed

- `mise run fix` keeps a repository's own rules in `renovate.json`, and writes the file only where there is none. `lint:canon-files` is red on it only where its `extends` does not name the org's preset at a version, or where it cannot be read. Before, any key of the repository's own was red, and `fix` deleted it. ([#3887](https://github.com/monumental-archive/.github/pull/3887))

## [8.0.0](https://github.com/monumental-archive/.github/compare/v7.0.0...v8.0.0) - 2026-12-30

### Breaking

- `repro-check.yml` refuses a run on a branch. In the pull request that takes this pin, a caller calls `repro-latest.yml`, with `actions: write`, where `github.ref_type` is `branch`, and `repro-check.yml` where it is `tag`, and names `github.ref` in its `concurrency` group. The header of `repro-check.yml` gives the file. ([#3867](https://github.com/monumental-archive/.github/pull/3867))
- `lint:canon-files` is red on a `mise.toml` or a `mise.<env>.toml` with no marker line, and on a `renovate.json` with a key of its own. Put the line the lint prints below the canon's includes and above the repository's own part, then run `mise run fix`. ([#3873](https://github.com/monumental-archive/.github/pull/3873))
- a repository's `deny.toml` holds the lists of its tree alone. `lint:deny` refuses any other key by name: delete the settings, and write each entry as a table under a header of its own, such as `[[bans.skip]]`. The policy is the canon's `mise/deny-org.toml`. ([#3879](https://github.com/monumental-archive/.github/pull/3879))

### Added

- `lint:notices` is new. On a pull request it names each package a release would compile in that ships no licence file and has none tracked in `THIRD-PARTY-LICENSES/`, and each licence the canon holds no text for. Before, the release's build was the first to say so. ([#3876](https://github.com/monumental-archive/.github/pull/3876))
- `mise run fix` writes the belt's includes in `mise.toml` and in each `mise.<env>.toml`, at the gate stub's commit and version, and the whole of `renovate.json`. `lint:canon-files` is red where one differs. The org's Renovate preset runs `go mod tidy` after a Go module update, so a repository no longer sets `gomodTidy`. ([#3873](https://github.com/monumental-archive/.github/pull/3873))
- `lint:deny` is red on any cargo-deny warning, such as a build script allowed for a crate that is not in the graph, and on a build script the repository does not list. `audit:std-replacements` names optional dependencies too. ([#3879](https://github.com/monumental-archive/.github/pull/3879))

### Fixed

- where biome could not run, as on a config it refuses, `lint:biome` and `lint:biome-types` say that it exited with its status and wrote no report. Before, they said its JSON summary had changed shape. ([#3849](https://github.com/monumental-archive/.github/pull/3849))
- The gate of a push to the default branch no longer ends red on a Windows platform with `belt gate-cache-key: error: unrecognized arguments`. The check that failed there now runs on pull requests too. ([#3865](https://github.com/monumental-archive/.github/pull/3865))
- `lint:coverage-exclusions` names a Rust coverage exclusion wherever its attribute stands and however it is laid out, such as `fn a() {} #[coverage(off)] fn b() {}` or a `#[cfg_attr(...)]` over several lines, and one conditioned on `coverage_nightly`. It also names `node:coverage ignore` comments in TypeScript and JavaScript. Each passed before. ([#3868](https://github.com/monumental-archive/.github/pull/3868))
- `lint:biome` and `lint:biome-types` no longer fail at random with "No such file or directory" on a `.belt-` folder when they run side by side. Biome's generated config now stays in a clone, at `.belt/biome-org.generated.json`, which git ignores. ([#3869](https://github.com/monumental-archive/.github/pull/3869))
- `lint:canon-files` and `fix:canon-files` refuse a whole number past 9007199254740991 in `.github/canon.toml`, where they wrote a different number before. `audit:badges` reads a shield whose number follows a control character as 0, where it ended in a traceback. ([#3877](https://github.com/monumental-archive/.github/pull/3877))
- the scheduled reproducibility audit rebuilds a release with the canon that built it, so a newer canon that changes an artifact no longer turns it red. A red one names the run at the release's tag. ([#3867](https://github.com/monumental-archive/.github/pull/3867))
- **biome:** `lint:biome` and `lint:biome-types` run biome 2.6.12, with its sixteen new nursery rules on. The one with findings today is `noExcessiveNestedCalls`, which reports calls nested more than three deep in each other's arguments; name the inner value. ([#3720](https://github.com/monumental-archive/.github/pull/3720))
- **biome:** `lint:biome` and `fix:biome` refuse a domain in `biome.json` for its own reason. `"github"` is now `"github" is the org's to set — a repository claims a domain only for what it depends on`, and `"raect"` is `"raect" is no domain of the pinned biome's`. Before, both were told that project, types and test are org strictness. ([#3870](https://github.com/monumental-archive/.github/pull/3870))

### Documentation

- keep file lists off a batch card (#3856) ([#3857](https://github.com/monumental-archive/.github/pull/3857))
- cap what a lane runs on the shared machine (#3874) ([#3875](https://github.com/monumental-archive/.github/pull/3875))

### Dependencies

- update monumental-archive/signer to 7db64a0 ([#3852](https://github.com/monumental-archive/.github/pull/3852))
- update codecov/codecov-action to v7.2.0 ([#3854](https://github.com/monumental-archive/.github/pull/3854))
- update monumental-archive/signer to b47612e ([#3866](https://github.com/monumental-archive/.github/pull/3866))

## [7.0.0](https://github.com/monumental-archive/.github/compare/v6.0.1...v7.0.0) - 2026-12-30

### Breaking

- the task `lint:tsc-flags` and the command `belt tsc-flags` are removed. Delete any call of your own to either; the canon's tests now make the check, and nothing replaces it in a repository. ([#3684](https://github.com/monumental-archive/.github/pull/3684))
- a caller of `repro-check.yml` grants its job `actions: read` and `checks: read` beside `contents: read` and `issues: write`. ([#3710](https://github.com/monumental-archive/.github/pull/3710))
- `lint:toolbelt-lock` is red on a `pipx:` tool whose lock entry names no dependency tree. Run `MISE_ENV=<env> mise lock --upgrade` for the environment that pins it, or `mise lock --upgrade` where `mise.toml` does, and commit the locks and the files under `.mise/locks/` that it writes. ([#3632](https://github.com/monumental-archive/.github/pull/3632))
- **deps:** a clone needs mise 2026.12.22 or later. mise refuses the belt by name under an older one, and `mise self-update` brings it. A tool a repository's lock does not hold now ends the command that needs it, where mise ran another copy from `PATH`: `mise lock` adds it. ([#3819](https://github.com/monumental-archive/.github/pull/3819))
- `surface.snapshot.txt`: 2 of the 406 lines v6.0.1 recorded are changed or gone

### Added

- `audit:python-properties` now also searches a repository's `prop_*.py` files by coverage, with HypoFuzz, for FUZZ_SECONDS (1800 by default) after its random run. A failing input it saves is replayed by pytest and is red, with the input printed. Each shard of the deep tests' Python job takes that much longer. ([#3705](https://github.com/monumental-archive/.github/pull/3705))
- each nightly fuzz search runs for five hours, where it ran for 30 minutes: a Rust or Go target, and the coverage-guided pass over a shard of the Python properties. A repository names another figure, in seconds, in the GitHub Actions variable `FUZZ_SECONDS`, its own or the organisation's. One whose runner minutes are billed sets it before it takes this release. ([#3830](https://github.com/monumental-archive/.github/pull/3830))
- the deep tests search the Python properties by coverage in a job of their own, `python-fuzz`, for all files at once. Each night starts from the database the last one kept, the artifact `hypothesis-example-db`, and a failing input stays red until the code holds. `audit:python-properties` is the random run alone. ([#3840](https://github.com/monumental-archive/.github/pull/3840))

### Changed

- remove three uncalled belt commands, one mode (#3743) ([#3775](https://github.com/monumental-archive/.github/pull/3775))

### Fixed

- `audit:rust-properties` names the file proptest writes a failure to by where the test is: `<file>.proptest-regressions` beside a test under `tests/`, `proptest-regressions/<path under src>.txt` at the crate's root for one under `src/`, where it named the first for both. It also says that the line is a seed, not the input. ([#3678](https://github.com/monumental-archive/.github/pull/3678))
- the Release PR no longer waits on a second coverage measurement when the gate already measured the commit. The release job read one artifact of the commit's figures, and measured again if the run that kept it was still going; it now reads the figures of any merge-group or push run of the commit that finished successfully. ([#3680](https://github.com/monumental-archive/.github/pull/3680))
- a repository that tracks no `tsconfig.json` no longer needs `mise.typescript.toml` and its lock. No belt task asks for the TypeScript compiler there, so both files can be deleted. ([#3684](https://github.com/monumental-archive/.github/pull/3684))
- `lint:python` and `fix:python` skip in a repository with no Python whose only `pyproject.toml` has no `[tool.ruff]` table. Such a repository no longer needs `mise.python.toml` and its locks. ([#3696](https://github.com/monumental-archive/.github/pull/3696))
- the belt type-checks with TypeScript 7.1.2, up from 7.0.2. `lint:types` ends with status 2, not 1, where tsc finds a type error. Where a repository has a Node project, `lint:biome` and `fix:biome` now refuse a project whose `include` matches no file, with tsc's TS18003. ([#3702](https://github.com/monumental-archive/.github/pull/3702))
- A pgrx extension's release stops when readelf cannot read a packaged library, or lists no versioned glibc symbol in it, with what readelf said. Both passed before, with the notice "no versioned glibc symbols (static or unusual link)". Every packaged library is checked, where the first one found was. ([#3699](https://github.com/monumental-archive/.github/pull/3699))
- a report or a listing that holds a number too large, a path no file can have or half of a surrogate pair is refused by name. It ended the task in a traceback before. ([#3709](https://github.com/monumental-archive/.github/pull/3709))
- mise tries a download that github.com refuses nine times more, over at least 48 seconds, where it gave up after about four. A repository takes this with the line `mise run fix` adds to its `.config/mise/conf.d/canon.toml`. And a gate job, or a scheduled one that publishes nothing, restores what mise fetched of the canon for the repository's config instead of cloning it again, until a mise config changes. ([#3717](https://github.com/monumental-archive/.github/pull/3717))
- a failed reproducibility audit opens one `red-check` issue for its job, which a later red run updates and a green one closes, in place of a new unlabelled issue each run. The issues of the scheduled security release and of the certificate watch carry `red-check`, and the security release closes its own once a run needs nobody. ([#3710](https://github.com/monumental-archive/.github/pull/3710))
- the jobs that propose a regenerated `mise.lock` or new fuzz inputs refuse by name an artifact they cannot read (a file where its directory goes, a summary that is no file or cannot be read), where they ended in a traceback or did not end. ([#3707](https://github.com/monumental-archive/.github/pull/3707))
- a release is refused, by name, where two Rust programs would be one file, a vendored Go module's licence files cannot be read, or an image's licence directory could not be copied out. A crate whose `license-file` is outside its directory has the file in its own `THIRD-PARTY-LICENSES/` directory, and one that is not from crates.io has its source in that directory's name: `<name>@<version>@<source>/`. ([#3715](https://github.com/monumental-archive/.github/pull/3715))
- A `fix` commit that changes indentation, or text after an unusual character, no longer counts as a pin bump in the weekly count of fixes that came with a test. ([#3738](https://github.com/monumental-archive/.github/pull/3738))
- `lint:biome` and `lint:biome-types` are red on a file biome could not read, such as one that is not UTF-8, and name it; they called it clean. Where biome reads no file they skip, and so does `fix:biome`, which ended 1. `audit:go-vulns` names a go.mod that go cannot read, in go's own words, where it ended in a traceback. `lint:tsconfig-dials` refuses a dial stated as `1` or `0`. A task whose biome or lychee is not installed says so by name and ends 127, or 126 where it is there and cannot be started; it ended 1 or in a traceback. ([#3744](https://github.com/monumental-archive/.github/pull/3744))
- a file's name can no longer add an output to the gate or to a publish job. Before, a file in `mise-tasks/test` whose name held a newline and `rows=...` could replace the gate's own list of test jobs, and a `mise.<env>.toml` whose name held a newline and `install=...` could choose the package a publish job installs and runs beside its signing identity. ([#3728](https://github.com/monumental-archive/.github/pull/3728))
- pytest collects `test_*.py` alone. A test in a file named `<x>_test.py` no longer runs until the file is renamed, and a property file named `prop_<x>_test.py` no longer runs in the ordinary suite. ([#3772](https://github.com/monumental-archive/.github/pull/3772))
- a finding on a file that holds a form feed, U+0085, U+2028 or a lone carriage return names the line git names. Before, each such character above it moved the number by one, and a right mutation record in a Go file was called stale. A task file with U+0085 or U+2028 in its `#MISE` description is read, where it was refused as broken TOML. A workflow or action file that holds a lone carriage return, U+0085, U+2028 or U+2029 is now refused with its file and line. ([#3716](https://github.com/monumental-archive/.github/pull/3716))
- These are refused by name now: a mise config that includes a file that is not there, a mise that cannot be started, and a tool that `caller-pins` reads under a key, at a version or in a config whose name holds a line end. `audit:lock-arch` finds a native asset however its release spells the architecture, and no longer takes a macOS asset for a Windows one. `audit:lock-idempotent` goes on to the next lock past one that cannot be read, and refuses an `include` from outside the repository. `canon-bump` moves a quoted `uses`. ([#3727](https://github.com/monumental-archive/.github/pull/3727))
- a lint or an audit that reads a tracked file you deleted and did not stage names the file and says it is not there. Several ended in a Python traceback. ([#3732](https://github.com/monumental-archive/.github/pull/3732))
- `lint:vex-one-per-merge` and vex-attest count one VEX decision as one whatever its file name holds. A name with a space was two, and was refused. The merge queue's check, the squash message's and `lint:workflow-shell` name what they cannot read where they ended in a traceback. ([#3733](https://github.com/monumental-archive/.github/pull/3733))
- the Python and TypeScript mutation legs name what they cannot read, where they ended in a traceback: a `%` in `setup.cfg`'s `[mutmut]` section, a `PYTEST_ADDOPTS` with an open quote, output of mutmut's that is not UTF-8, and a StrykerJS answer, plugin note or runner's result of another shape. A `mutate` entry of `stryker.config.json` may hold a plain comma list (`{ts,tsx}`); any other brace or bracket (`{1..3}`, `[ab]`) is refused by name, where it was matched before. A literal one takes a backslash. ([#3719](https://github.com/monumental-archive/.github/pull/3719))
- a scheduled job's proposal whose text holds a NUL opens its pull request, with U+FFFD in the NUL's place. It ended in a traceback and opened nothing. ([#3729](https://github.com/monumental-archive/.github/pull/3729))
- a red scheduled job whose log holds a NUL opens its issue, with U+FFFD in the NUL's place, where the report ended in a traceback. A byte of a log that is not UTF-8 is shown as its escape, `\xff`, where it was U+FFFD. An issue saved with CRLF line ends keeps its count of runs. The citations audit no longer reads a longer name's end, or another owner's repository, as a release of this org. ([#3746](https://github.com/monumental-archive/.github/pull/3746))
- `audit:actions` reads arbitre's findings in a file whose name has a space or another character a URI encodes. It refused the whole report before. An arbitre that is not on PATH ends it with 127, where it was 1. ([#3741](https://github.com/monumental-archive/.github/pull/3741))
- the scheduled fuzz search refuses by name a `FUZZ_SECONDS` that leaves a pass no second (0 searched for ever), two fuzz targets whose names give one artifact name (`a_b` and `a-b`), and a tool's output that is not UTF-8. A Go target with a letter outside ASCII after `Fuzz` is now searched. ([#3739](https://github.com/monumental-archive/.github/pull/3739))
- the org's audits (`audit:badges`, `audit:org-pins`, `audit:signer-surface`, the settings baseline) name an answer they cannot read, where some answers ended them in a Python traceback. A shield whose URL holds a `&` or a title is audited as it is written. ([#3756](https://github.com/monumental-archive/.github/pull/3756))
- The Rust, Go and pgrx checks refuse by name what ended in a traceback before. That is output of a tool that is not text, a version number too long to be one, a Cargo.toml linked from outside the repository, and a tool the machine cannot start. A Go check refuses a `go` that does not say its root or its version, where it could take the machine's own instead of the repository's. In every refusal `lint:workspace-inherit` names the workspace, and a missing tool is reported as "No such file or directory", by its name. ([#3759](https://github.com/monumental-archive/.github/pull/3759))
- The shell lints and the line ceiling now read a `run:` script that a step reaches only through an alias, such as `steps: *s` with the list under `strategy.matrix`; before, no lint read it. A script written once and run under two shells is linted under each. A folded `run:` below its anchor or behind a tag now counts against the ceiling. The lints that read workflows no longer crash on a list with an anchor (`steps: &s`) or refuse a file that starts with a byte order mark. ([#3722](https://github.com/monumental-archive/.github/pull/3722))
- the pgrx release steps refuse by name what they could not read. A `--version` that is no version, a listing that is not UTF-8 and a notice in a tarball that links to nothing each ended in a traceback. A tarball's own `image/` directory no longer reaches the image. ([#3740](https://github.com/monumental-archive/.github/pull/3740))
- `audit:speed` refuses by name a `speed.toml` whose command line holds a NUL or whose request path holds a character a request cannot carry. Both ended in a Python traceback. ([#3754](https://github.com/monumental-archive/.github/pull/3754))
- `measured go test ./... -run exec` and `go test cover` run: a word with no dash is no measuring flag. `go test -cover; …` is refused, as `go test -cover` was. A coverage report, a `ps` listing or a tool's output the belt cannot read ends in a refusal that names it and no longer in a traceback. ([#3755](https://github.com/monumental-archive/.github/pull/3755))
- `lint:canon-files` and `fix:canon-files` take an `.editorconfig` or a CLAUDE.md whose last line has no line break, name the workflow they cannot read, and leave `$default-branch` inside a workflow's input as it is written. `lint:canon-pins` is red on a Renovate config where any reference to the canon has no version, and ends 2 on a mise config that does not decode. ([#3749](https://github.com/monumental-archive/.github/pull/3749))
- a finding's detail in a red-check issue stays inside its code block when it holds a line of blanks such as U+00A0. Before, such a line ended the block, and the text after it was shown as Markdown, its links and mentions live. ([#3791](https://github.com/monumental-archive/.github/pull/3791))
- with `MISE_OFFLINE=1`, `fix:actions` writes the fixes that need no lookup and asks GitHub nothing. It failed there on each lookup it could not make. `fix:go`, `fix:go-tidy`, `fix:rust`, `fix:pg-schema` and their lints tell go and cargo to make no request either. Without it, each runs as before. ([#3794](https://github.com/monumental-archive/.github/pull/3794))
- a release step that reads an answer it cannot use (output that is not UTF-8, a malformed advisory finding, a directory among the release's files) ends with one line naming it, where it ended in a Python traceback. ([#3758](https://github.com/monumental-archive/.github/pull/3758))
- a release step that meets a damaged archive or zip, or a URL, a token or a tool's output it cannot read, now ends in a refusal that names it, where it ended in a traceback. The image inventory refuses an export that names another image than the one pushed. ([#3736](https://github.com/monumental-archive/.github/pull/3736))
- a fixer or a lint of file contents passes over a tracked file that is deleted and not staged, a link and a submodule, where some ended in a traceback (`mise run fix:yaml` in the middle of an edit). `lint:licence`, `lint:bestpractices` and a release's licence texts refuse one by name, where each ended in a traceback. A `static` line of `.badge-states` names its file as git lists it: a pattern, a directory or `./docs/a.md` is not a tracked file. ([#3764](https://github.com/monumental-archive/.github/pull/3764))
- the Go, Rust and TypeScript mutation legs name what they cannot read, where they ended in a traceback: a pull request that turns a file into a symbolic link, a record whose column has thousands of digits, and output of cargo-mutants' that is not UTF-8. ([#3767](https://github.com/monumental-archive/.github/pull/3767))
- `test:python-properties` and `audit:python-properties` run each `prop_*.py` file in a process of its own, so a property draws the same inputs whichever files run beside it, and a failing file is named: `prop_x.py: pytest exited 1; its output is above`. A property whose signature prints a memory address, as `dict[str, X]` does with `X` imported under `TYPE_CHECKING`, is refused by name: give the annotation a `type` alias. ([#3800](https://github.com/monumental-archive/.github/pull/3800))
- a test runner's report or listing the gate cannot read, or a runner that is missing, is refused by name. It ended the shard in a traceback before. ([#3768](https://github.com/monumental-archive/.github/pull/3768))
- `lint:shell` and `fix:shell` say which tool is missing or failed, and why, where they ended in a Python traceback, and read a file whose name holds a newline. `lint:types` and `lint:python-types` no longer end in one on output that is not UTF-8. `lint:coverage-exclusions` names git's line for a marker below a lone carriage return. ([#3773](https://github.com/monumental-archive/.github/pull/3773))
- a file's name or a tool's text can no longer start a workflow command from a line the belt prints. A newline in it is printed as `\n`, and a leading `::` with a backslash before it. ([#3742](https://github.com/monumental-archive/.github/pull/3742))
- in the shared gate and release workflows, a line end in a file's name, a file's text or a program's output can no longer add or replace a step's output. A fact or a class the release tool gives twice now ends the step and is named (`the program gave the output facts twice`), where the last one stood. ([#3769](https://github.com/monumental-archive/.github/pull/3769))
- a release or image step run with a `GITHUB_REPOSITORY` that is not `owner/name` ends in a refusal that holds the text, `'o' is not a repository's owner/name`, where it ended in a `ValueError`. ([#3803](https://github.com/monumental-archive/.github/pull/3803))
- `belt pgrx-images stage` refuses a release tarball with a link among its notices, and names it: `LICENSES/up is a link; notices are files and directories alone`. A link to a directory above it ended in a `shutil.Error` traceback, and one to a file was followed. ([#3812](https://github.com/monumental-archive/.github/pull/3812))
- `audit:python-properties` with an `ORG_PROPERTY_SEED` that is no number, such as `seven`, ends in a refusal with status 2, where it ran at a seed of its own. `audit:typescript-properties` refuses a seed of 2147483648 or more, where it ran another. The property audits say it in one wording, with the range each takes. ([#3813](https://github.com/monumental-archive/.github/pull/3813))
- the guided pass of `audit:python-properties` no longer copies what a property writes to stderr into the job's log for every input tried. The fuzzer's output is printed only above a finding that points at it: the pass ended before its budget, or reached no test. ([#3814](https://github.com/monumental-archive/.github/pull/3814))
- the upgrade script derived for a pgrx extension is right where a schema quotes a comma, a bracket or a run of spaces. Dropping `"f"(a text DEFAULT 'x,y', b int)` gives `DROP FUNCTION "f"(a text, b int);`, where it gave `DROP FUNCTION "f"(a text, y', b int);`. A change inside a literal is now a change, and a function defined twice in one schema, or a quote that never closes, is refused by name. ([#3824](https://github.com/monumental-archive/.github/pull/3824))
- the belt's `reuse`, `yamllint`, `mypy` and `sqlfluff` are installed in the gate with every package they depend on held to a hash. Before, their dependencies were whatever PyPI served that day. `lint:toml` and `fix:toml` no longer read the files `mise lock` writes under `.mise/locks/`. ([#3632](https://github.com/monumental-archive/.github/pull/3632))
- the Release PR of a pgrx extension is now red where the derived upgrade script leaves any member, comment, privilege or configuration table different from a fresh install's. Before, a table, a view, a sequence, an operator or a cast was compared by name alone, and a comment or a privilege not at all. ([#3821](https://github.com/monumental-archive/.github/pull/3821))
- A belt command that needs a lazy tool (cargo-fuzz, cargo-mutants, gomu, gobco, govulncheck) no longer runs `mise install` for one that is not there. It starts the tool's version command, and mise's shim installs it. ([#3823](https://github.com/monumental-archive/.github/pull/3823))
- TypeScript mutation testing takes a `mutate` list in any form StrykerJS reads, such as `src/{01..03}.ts`, which was refused. A source file named with a glob character, such as `[id].ts`, is now mutated, where it was passed over. A pull request that changes only a test file now starts a mutation job, which finds no mutant and ends. ([#3825](https://github.com/monumental-archive/.github/pull/3825))
- `lint:pg-schema` sees a change inside a literal, or after a comment mark inside one. With `a TEXT DEFAULT '--', b INT`, changing `b` to `TEXT` passed and is now red. A `;` inside a literal no longer splits a statement in two, and a snapshot or a generated schema that ends inside a statement, a quote or a comment is refused by its file. ([#3832](https://github.com/monumental-archive/.github/pull/3832))
- `lint:python-types` names a `no_type_check` below a lone carriage return on the line git gives it. In a file whose second line holds one, a use on line 3 was named on line 4. ([#3831](https://github.com/monumental-archive/.github/pull/3831))
- On a push to the default branch, the gate is red where mise's copy of the canon would be cached without one of its directories. It names the directory. Before, the cache was saved without it, or not at all, and the gate stayed green. ([#3833](https://github.com/monumental-archive/.github/pull/3833))
- A byte that is not UTF-8 in what a tool prints is shown as its escape, `\xff`, in a fuzz search's log, gomu's output, a failed Postgres major's log and a "left running after" finding, where it was U+FFFD. Where the belt reads an answer from the tool, it is one named refusal, where it was a Python traceback. A lone carriage return in a tool's output no longer starts a new line. ([#3839](https://github.com/monumental-archive/.github/pull/3839))
- On a pull request, the gate counts the mutants of the Python functions the change touches, in a job of its own, `gate (python mutants listing)`, and starts one mutation runner for every 20, each dealt as many mutants as the next or one fewer. It started a runner for each function before, whatever the function held. `[mutants] python` in `GATE_SHARDS` is the most runners a change may start. ([#3837](https://github.com/monumental-archive/.github/pull/3837))
- `audit:python-properties` is now red on every failing input its coverage-guided search records, by the test's name, the input and the traceback. It passed over a failure of any test that is not parametrized, and said "no failing input saved". ([#3836](https://github.com/monumental-archive/.github/pull/3836))
- `lint:python-types`, `lint:coverage-exclusions` and the Python mutation leg now find a comment that follows a lone carriage return, such as `a = 1`, a carriage return and `# mypy: ignore-errors`. The tools obeyed it and the lints said nothing. The mutation leg refuses a Python file that is not UTF-8. ([#3841](https://github.com/monumental-archive/.github/pull/3841))

### Documentation

- run a batch by its plan, stacks and messages (#3778) ([#3779](https://github.com/monumental-archive/.github/pull/3779))
- keep an issue a spec and let a decision wait (#3781) ([#3782](https://github.com/monumental-archive/.github/pull/3782))
- disarm at a takeover and stay silent on no change (#3792) ([#3793](https://github.com/monumental-archive/.github/pull/3793))
- review a stack from the bottom, merge unasked (#3801) ([#3802](https://github.com/monumental-archive/.github/pull/3802))
- stack on a need or a conflict alone (#3826) ([#3827](https://github.com/monumental-archive/.github/pull/3827))

### Dependencies

- update monumental-archive/signer to 426f5e9 ([#3642](https://github.com/monumental-archive/.github/pull/3642))
- update aqua:google/osv-scanner to 2.8.1 ([#3643](https://github.com/monumental-archive/.github/pull/3643))
- update hypothesis to ==6.177.3 ([#3645](https://github.com/monumental-archive/.github/pull/3645))
- update postgres to a3b4811 ([#3670](https://github.com/monumental-archive/.github/pull/3670))
- update macos to 26-intel ([#3502](https://github.com/monumental-archive/.github/pull/3502))
- update postgres to 00bac32 ([#3714](https://github.com/monumental-archive/.github/pull/3714))
- update postgres to 8c56a5f ([#3776](https://github.com/monumental-archive/.github/pull/3776))
- move mise to 2026.12.22 (#3810) ([#3819](https://github.com/monumental-archive/.github/pull/3819))

## [6.0.1](https://github.com/monumental-archive/.github/compare/v6.0.0...v6.0.1) - 2026-12-28

### Changed

- ask one place what a test run left ([#3602](https://github.com/monumental-archive/.github/pull/3602))

### Fixed

- a `*-linux-musl` binary or image carries musl's own notice at `THIRD-PARTY-LICENSES/musl@<version>/COPYRIGHT`, at the version it links, and no longer `_toolchain/COPYRIGHT.html`, which did not hold it. It is 14.3 MB smaller unpacked. A toolchain with a musl the canon holds no notice for refuses the release, naming the file to add. ([#3615](https://github.com/monumental-archive/.github/pull/3615))
- in a repository that tracks a `package.json`, `lint:biome` no longer reports an import of a package as unresolved, or an ignore for a type-aware rule as unused, in the gate's first run. `lint:biome-types` judges both, with every other rule of biome's `project` and `types` domains, after the install. ([#3617](https://github.com/monumental-archive/.github/pull/3617))
- `measured` reads a test command behind `env NAME=value`, so `mise run belt -- measured env CGO_ENABLED=1 go test ./...` sets the value, and pytest, vitest and nextest behind `env` are measured and sharded as they are alone. `lint:task-shell` reports a task that sets a variable the `[env]` of a tracked mise config also sets and then starts `mise run`, where the task's value was lost and nothing said so. ([#3619](https://github.com/monumental-archive/.github/pull/3619))
- a belt task that starts cargo-fuzz, cargo-mutants, gomu, gobco or govulncheck has mise install it first where it is not there yet. `lint:fuzz-build` no longer says "cargo-fuzz missing" on a clean runner, and a gomu or gobco built by an older Go is built again. ([#3624](https://github.com/monumental-archive/.github/pull/3624))
- a gomu or gobco built with cgo on is no longer refused as carrying no Go build information, so Go mutation and Go condition coverage run in a repository that leaves cgo on. ([#3628](https://github.com/monumental-archive/.github/pull/3628))
- A name a task puts on its test command by `env` is now read with the rest of its environment. `belt measured env GOFLAGS=-v go test ./...` merges `GOFLAGS` with the measurement's, and a name that would replace the measurement (`GOCOVERDIR`, `CARGO_TARGET_DIR`, `RUSTC_WRAPPER`, `LLVM_PROFILE_FILE`) is refused by name, where the run was unmeasured and `coverage:check` named another cause. An `env` with an option (`-i`, `-u`) is refused. ([#3631](https://github.com/monumental-archive/.github/pull/3631))
- `lint:task-shell` sees a `mise run` inside a quoted substitution: `out="$(mise run x)"` passed and is now red, as `out=$(mise run x)` was. It also names a variable a task sets that the `[env]` of an included file sets too, the belt's `PROPTEST_TIMEOUT` for one, and is red on a task file shfmt cannot parse. ([#3630](https://github.com/monumental-archive/.github/pull/3630))
- **lint:** `lint:python` and `fix:python` no longer read the `pyproject.toml` files `mise lock` writes under `.mise/locks/`. Before, a repository with no Python was red until it tracked `mise.python.toml`; now both skip there, and it needs no such file. ([#3616](https://github.com/monumental-archive/.github/pull/3616))

### Documentation

- drop the two retired token names ([#3603](https://github.com/monumental-archive/.github/pull/3603))
- say by name which licence files take an annotation ([#3608](https://github.com/monumental-archive/.github/pull/3608))
- name the three standing personal tokens ([#3627](https://github.com/monumental-archive/.github/pull/3627))
- name the org's one codecov upload token ([#3634](https://github.com/monumental-archive/.github/pull/3634))

### Dependencies

- update monumental-archive/signer to 3b9b0d1 ([#3613](https://github.com/monumental-archive/.github/pull/3613))

## [6.0.0](https://github.com/monumental-archive/.github/compare/v5.5.1...v6.0.0) - 2026-12-28

### Breaking

- `mise run audit` is gone, and a repository's own audits are a job each. Run one by its name, `mise run audit:<name>`. ([#3472](https://github.com/monumental-archive/.github/pull/3472))
- `lint:yaml` is red on a YAML file whose first line is not `---`, such as a workflow with its header comment above it. Run `mise run fix:yaml` in the pull request that takes this version: it moves the comment below the `---`. ([#3504](https://github.com/monumental-archive/.github/pull/3504))
- `lint:canon-files` replaces `lint:gate-stub`, and is red until a repository adopts it. Copy `scaffold/.github/canon.toml` to `.github/canon.toml`, with a table for each workflow the repository runs; rename a `gate.yml` stub to `ci.yml`; `git add` them. Run `mise run fix:canon-files`: it leaves an `.editorconfig` with no marker line and prints the line, which goes above the sections that are the repository's own. Put it there, run the fixer again, commit what it wrote, and check it with `mise run lint:canon-files`. ([#3490](https://github.com/monumental-archive/.github/pull/3490))
- the belt is no longer delivered by a hook or a global config. In each repository, copy the `include`, `[settings]` and `[task_config]` of `scaffold/mise.toml` into `mise.toml`, with the gate stub's commit in place of each `<sha>` and its version beside it, and run `mise lock`. Delete `.config/mise/`. Replace `"${ORG_PYTHON:?…}" -I "${ORG_CANON_DIR:?}"` in a task with `mise run belt --`. `org_tracked` and its siblings are gone: a task lists files with git, or through the belt. A repository that publishes a crate or an npm package pins `rust` or `node` by that plain key. ([#3519](https://github.com/monumental-archive/.github/pull/3519))
- a repository includes the belt's file for each kind of work it has from its own `mise.<env>.toml`, moves its own pins for that work there, and names the environment in the header of each of its own tasks that starts them. It drops its own cargo-fuzz and govulncheck pins. mise 2026.12.20 or later is needed. ([#3529](https://github.com/monumental-archive/.github/pull/3529))
- mise refuses every task of a repository whose `mise.toml` has no `[task_templates.cached]`. In the change that takes the pin, add that stanza, empty, from `scaffold/mise.toml`, and run `mise run fix:canon-files`, which writes `mise.linux.toml` and `.miserc.toml`; `git add` both. ([#3528](https://github.com/monumental-archive/.github/pull/3528))
- the secret `app-private-key` of the shared workflows is now `release-app-private-key` (release, publish, attach-release, security-release) or `propose-app-private-key` (repo-dependencies, repo-deep-tests), and a release stub takes no `release` trigger. Run `mise run fix:canon-files` with the pin that carries this. The tag job needs the repository's trust policy on the tag-mint App. ([#3557](https://github.com/monumental-archive/.github/pull/3557))
- `lint:actions` holds a repository's workflows to arbitre's pedantic profile, and `lint:runner-pin`, `lint:action-pins` and `lint:actions-allowed` are gone. Run `mise run fix:canon-files` and `mise run fix:actions` with the pin that carries this, fix what is left by hand, and delete a tracked `.github/actionlint.yaml`. `attach-release.yml` and `build-oci-image.yml` take no `version` input. ([#3564](https://github.com/monumental-archive/.github/pull/3564))
- a value a repository sets in `[env]` under a name the belt does not document no longer reaches a belt task that carries no `# gate: repository-toolchain` marker, and a `mise_env` table on such a task is refused. A tracked `schema.snapshot.sql` that is no pgrx extension's is refused by `lint:pg-schema`, where `lint:sql` read it. ([#3560](https://github.com/monumental-archive/.github/pull/3560))
- the tasks `lint:zizmor` and `audit:action-pins` are gone, and zizmor is no longer in the belt. A repository that names one of the tasks drops the name with the pin that carries this, and runs `mise run fix:canon-files`. ([#3576](https://github.com/monumental-archive/.github/pull/3576))
- `reuse` and `yamllint` come from a new environment, `pypi`. A repository adds the scaffold's `mise.pypi.toml`, at its pin, and its lock (`MISE_ENV=pypi mise lock`), in the pull request that moves its pin. Without the file `lint:reuse` and `lint:yaml` are red in a clone, naming it. A workflow that passes `tools` to the canon action drops the input. ([#3587](https://github.com/monumental-archive/.github/pull/3587))
- a repository that tracks Rust, Go or JavaScript the belt builds, and pins no toolchain for it, is red where it ran the runner image's. Pin the toolchain in the repository's mise config. ([#3585](https://github.com/monumental-archive/.github/pull/3585))
- a repository that lacks the file of an environment a belt lint that applies to it names is red in its gate, where it was green. Every repository needs `mise.pypi.toml` and `mise.typescript.toml`, and one for each language it has: copy the canon's `scaffold/mise.<env>.toml` and run `MISE_ENV=<env> mise lock`. ([#3595](https://github.com/monumental-archive/.github/pull/3595))
- a repository whose own mise config sets a setting that `.config/mise/conf.d/canon.toml` sets is red at `lint:canon-files`. Run `mise run fix:canon-files` first, then delete those keys and `[task_templates.cached]` from `mise.toml`: with them gone and the file not yet written, mise has no task of the belt's to run, the fixer included. ([#3599](https://github.com/monumental-archive/.github/pull/3599))
- **release:** an image whose Dockerfile does not copy its licence texts in is refused at the pin that carries this. With `binary-crate`, copy `dist/LICENSES/` and `dist/THIRD-PARTY-LICENSES/` to `/usr/share/licenses/<repository>/`. Without it, copy the tracked `LICENSES/` there. Do it in the pull request that takes the pin. ([#3511](https://github.com/monumental-archive/.github/pull/3511))
- **release:** a release of a repository with a pgrx extension is refused where a crate compiled into it ships no licence file. Before or with the pin that carries this, track the text of each such crate at `THIRD-PARTY-LICENSES/<name>@<version>/`, the version the lock resolves, annotated in `REUSE.toml`. For pgrx 0.20.1 they are pgrx, pgrx-macros, pgrx-pg-sys and pgrx-sql-entity-graph. ([#3510](https://github.com/monumental-archive/.github/pull/3510))

### Added

- a repository's own `audit:*` tasks each run in a job of their own, and each red one has a `red-check` issue titled for its task. A red fuzz target has an issue of its own too, `red: fuzz search survives a bounded run: fuzz-<target> (deep-tests)`, where every target shared `red: fuzz targets survive a bounded run (deep-tests)`. ([#3472](https://github.com/monumental-archive/.github/pull/3472))
- `audit:speed` also counts the instructions of each command case in `speed.toml`, and is red where the tree executes more than 1.05 times as many as the last release. Before, a command doing a third more work passed as long as its time stayed under 1.25 times. ([#3476](https://github.com/monumental-archive/.github/pull/3476))
- a canon release that removes or renames a belt task, a tool, a delivered config, an `ORG_` variable, an artifact class, or a shared workflow's input or secret, or changes what such a workflow requires or the permissions it needs, is always a major; before, it was one only where its author declared it. ([#3478](https://github.com/monumental-archive/.github/pull/3478))
- a rust-binary archive holds `LICENSES/` and `THIRD-PARTY-LICENSES/` beside the program: the repository's licence texts, each compiled-in crate's own licence and notice files, the Rust standard library's notices and the full text of each licence named. A release is refused, naming the crate and version, where a crate ships no licence file and the repository tracks none for it at `THIRD-PARTY-LICENSES/<name>@<version>/`. ([#3500](https://github.com/monumental-archive/.github/pull/3500))
- a wasm-npm package holds `LICENSES/` and `THIRD-PARTY-LICENSES/` beside its code: the repository's licence texts, each compiled-in crate's own licence and notice files, the Rust standard library's notices and the full text of each licence named. A release is refused, naming the crate and version, where a crate ships no licence file and the repository tracks none for it at `THIRD-PARTY-LICENSES/<name>@<version>/`. ([#3513](https://github.com/monumental-archive/.github/pull/3513))
- a go-binary archive now holds `LICENSES/` and `THIRD-PARTY-LICENSES/` beside its programs: the repository's licence texts and those of every module, and the Go, compiled into them. It held the programs alone. A release is refused where a module ships no licence file and the repository tracks none for it. ([#3496](https://github.com/monumental-archive/.github/pull/3496))
- `mise run fix` writes a repository's workflow stubs, `.editorconfig`, `CODEOWNERS`, `.miserc.toml`, `lefthook.yml` and `CLAUDE.md`'s code-standard section from the canon's masters and the values in `.github/canon.toml`, and `lint:canon-files` is red on one that differs. An input a shared workflow does not take is red in the gate, where it was found when the workflow ran. ([#3490](https://github.com/monumental-archive/.github/pull/3490))
- a repository takes the belt by two includes in its own `mise.toml`, at the commit its gate stub pins, and `mise run belt -- <command>` starts the belt's Python. No git hook delivers it. ([#3519](https://github.com/monumental-archive/.github/pull/3519))
- A task installs the tools of its own kind of work, not the whole belt. ([#3529](https://github.com/monumental-archive/.github/pull/3529))
- A pull request that moves the canon's pin, or a tool the belt includes, gains its lock files as a second commit. A repository's `dependencies` workflow needs the `pull_request` trigger and the concurrency group of `workflow-templates/dependencies.yml`. `belt canon-bump` makes the same bump by hand. ([#3523](https://github.com/monumental-archive/.github/pull/3523))
- a release tag is minted with no stored key. The release App and the propose App do the rest, each with its own key. ([#3557](https://github.com/monumental-archive/.github/pull/3557))
- read the org in the audits with no stored key ([#3562](https://github.com/monumental-archive/.github/pull/3562))
- a repository's own workflows are now read by arbitre at its strictest profile, in place of actionlint and pinact. Findings that were silent before are red: a `run:` step with no `shell:`, a job with no `timeout-minutes`, an `if:` outside `${{ }}`, a pull-request workflow with no `concurrency:`. `mise run fix:actions` writes the fixes arbitre has. ([#3564](https://github.com/monumental-archive/.github/pull/3564))
- `mise run audit:actions` now runs arbitre's online rules over workflows, actions and templates, and needs `GH_TOKEN`. It also reports an action whose owner's name anyone can register, and one whose own steps or image are not pinned. ([#3576](https://github.com/monumental-archive/.github/pull/3576))
- `mise run audit:actions` now runs arbitre's whole config online. A call to another repository's workflow that passes an input or a secret it does not define, or lacks one it requires, is red there, and so is a step that passes an action an input it does not define. ([#3586](https://github.com/monumental-archive/.github/pull/3586))
- **gate:** a repository with Rust whose `shards.toml` names another platform gets a gate row there, `lint-platform:rust on <platform>`, that runs clippy on it. Code only that platform builds was read by no clippy lint before, so a finding there is red from this version. ([#3475](https://github.com/monumental-archive/.github/pull/3475))
- **release:** the oci-image class refuses an image that holds no file under `/usr/share/licenses/<repository>/LICENSES/`, or, where the caller declares `binary-crate`, under `THIRD-PARTY-LICENSES/` beside it. The refusal names each path, before the image is smoked or pushed. ([#3511](https://github.com/monumental-archive/.github/pull/3511))
- **release:** a pgrx extension's archives, the `-debug` one included, hold `LICENSES/` and `THIRD-PARTY-LICENSES/` beside `pkgroot` and `debugroot`, and its images hold them under `/usr/share/licenses/<extension>/`. PostgreSQL's own notice is among them, since its header code is compiled in. A release is refused, naming the crate and version, where a crate ships no licence file and the repository tracks none for it at `THIRD-PARTY-LICENSES/<name>@<version>/`. ([#3510](https://github.com/monumental-archive/.github/pull/3510))

### Changed

- the gate's test job does not measure each Rust test's CPU and clock time: #3506 added that and this takes it back before any release held it. What stays from #3506: a push to the default branch keeps its lint shards' times where no test leg is split, so the next run deals the lints by them. ([#3527](https://github.com/monumental-archive/.github/pull/3527))
- place a branch by one forge call ([#3532](https://github.com/monumental-archive/.github/pull/3532))
- fan the pgrx suite out by mise's task matrix ([#3525](https://github.com/monumental-archive/.github/pull/3525))
- ask rustc for its sysroot in one place ([#3556](https://github.com/monumental-archive/.github/pull/3556))

### Fixed

- `audit:go-fuzz` runs an input at most 100 times to shrink it, where Go's default let it spend 60 seconds on each, so a target with large seeds searches for most of its budget. A Go target may fail that did not before: the search has found something. ([#3468](https://github.com/monumental-archive/.github/pull/3468))
- a `fix:*` task waits only for another fixer of the same tree; before, it waited for the fixers of every repository on the machine. A repository with a fixer of its own changes that task's line to `lock = "worktree {{config_root}}"` in the pull request that takes this version, or its fixer and the belt's can write the tree at once. ([#3470](https://github.com/monumental-archive/.github/pull/3470))
- a release run that cannot read a branch from GitHub ends on `could not read the head of <branch>`; before, it took the branch as absent and failed on creating it. ([#3469](https://github.com/monumental-archive/.github/pull/3469))
- `belt repo-baseline` no longer makes or checks a `blocked by: <repo>` and a `blocks: <repo>` label for each other repository; a block is the issue's blocked-by link alone. ([#3473](https://github.com/monumental-archive/.github/pull/3473))
- on macOS, `lint:fuzz-build` and `audit:fuzz` link where a dependency of the fuzz crate declares a `cdylib`; before, the build stopped at "Undefined symbols for architecture arm64", naming the `___sanitizer_cov_*` hooks. ([#3471](https://github.com/monumental-archive/.github/pull/3471))
- A release is now built on the images the gate tests on: `ubuntu-26.04`, `ubuntu-26.04-arm` and `macos-26`, in place of `ubuntu-24.04`, `ubuntu-24.04-arm` and `macos-15`. Intel macOS stays on `macos-15-intel` and Windows on `windows-2025`. ([#3480](https://github.com/monumental-archive/.github/pull/3480))
- `lint:capability-boundary` is red on a `workflow_call` workflow with `permissions: write-all`, or a quoted `"id-token": write`, and no marker; both passed before. `lint:nested-permissions` is red on a `uses:` job with no permissions whose id is quoted or that is in flow style. Both refuse a workflow that is not valid YAML, by name. ([#3489](https://github.com/monumental-archive/.github/pull/3489))
- `lint:bash-portability` judges only the bash and sh `run` values of a workflow or an action, not its names and descriptions. Each finding names the file's own line: `mapfile x` on line 5 of a script, below `#!` and two comment lines, was reported as `2:mapfile x` and is now `5:mapfile x`. A workflow that is not valid YAML or not UTF-8 is refused by name. ([#3505](https://github.com/monumental-archive/.github/pull/3505))
- rebuild a restored cargo target older than the checkout ([#3507](https://github.com/monumental-archive/.github/pull/3507))
- `mise run fix` now writes `SECURITY-INSIGHTS.yml` in every repository whose `REUSE.toml` declares a licence, and the file passes the Security Insights v2.2.0 schema. Before, it was copied by hand, failed that schema, and claimed an SBOM attestation no release makes. ([#3484](https://github.com/monumental-archive/.github/pull/3484))
- `lint:runner-pin`, `lint:installer-pinned` and `lint:actions-allowed` read the parsed workflow. A `jdx/mise-action` step with no `version` of its own is red even beside another action's `version`, and is named by file and line; each unpinned label of a `runs-on` list or group is named; a quoted `uses` is judged. ([#3485](https://github.com/monumental-archive/.github/pull/3485))
- `lint:installer-pinned` is red on a tree whose `jdx/mise-action` steps pin more than one version of mise, and names each pin by file, line and version. ([#3503](https://github.com/monumental-archive/.github/pull/3503))
- `lint:canon-pins` finds a canon pin or checkout however the YAML is written, and is red on a pin Renovate cannot read, such as `"uses": <pin>`, which passed before. Two spaces before a pin's version comment are now accepted. A YAML file that does not parse is refused. ([#3479](https://github.com/monumental-archive/.github/pull/3479))
- `audit:org-pins` counts a canon pin under a quoted key, or with its version written `#v1.2.3`, which it left out before. It takes one version from a comment that holds two. A YAML file it cannot parse is a finding that names the file, and it goes on to the next repository. ([#3499](https://github.com/monumental-archive/.github/pull/3499))
- `lint:cold-attested` is red on an unmarked cache step whose `uses` key is quoted, and `lint:input-forwarding` reads a quoted input name and a `with` in flow style. `lint:cold-attested` no longer reads a line of a `run` block as a marker, and lists a file's findings by line. Both refuse a workflow that is not valid YAML or not UTF-8, by name. ([#3498](https://github.com/monumental-archive/.github/pull/3498))
- `fix:badges`, `lint:badges`, `lint:plan-producers`, `lint:audit-scheduled` and `audit:signer-surface` read a workflow through the YAML parser. A quoted key and a flow mapping are read as what they mean, and a comment that names a command, an input or a predicate type no longer counts as one. A workflow that is not valid YAML is refused by name. ([#3494](https://github.com/monumental-archive/.github/pull/3494))
- `lint:citation` reads `mint-doi` through the YAML parser, from the job that calls publish.yml. A quoted key, or `true` on the next line, now requires a CITATION.cff, and a `mint-doi` input of any other workflow no longer does. A workflow that is not valid YAML is refused by name. ([#3497](https://github.com/monumental-archive/.github/pull/3497))
- `belt repo-baseline` tells an entry `publish.yml` from a reusable one by the events its `on` names. One that only mentions `workflow_call` in a comment is an entry, and is held to a `publish` environment; one that is not YAML is reported as unreadable. ([#3508](https://github.com/monumental-archive/.github/pull/3508))
- `lint:release-phases` is red on a pre-barrier or record job with `permissions: write-all`, which passed before, and on a `# phase:` marker anywhere but directly above a job id. ([#3515](https://github.com/monumental-archive/.github/pull/3515))
- `lint:release-phases` is red where a job before the commit point, or a record job, takes `id-token: write` from the workflow's `permissions`, and where a job before the commit point takes `contents: write` from there; both passed before. `lint:capability-boundary` is green where every job overrides a workflow's `id-token: write`, which was red. Both refuse a reusable workflow with a job whose permissions neither it nor the workflow states. ([#3533](https://github.com/monumental-archive/.github/pull/3533))
- `lint:trivy` is judged by the checks embedded in the trivy the belt pins. It downloads no rules, makes no version check and sends no telemetry. It no longer reads a repository's `trivy.yaml` or `trivy-secret.yaml`, or loads the modules in `~/.trivy/modules`: a tracked `trivy.yaml` with `severity: [CRITICAL]`, or a tracked `trivy-secret.yaml` that disables a rule, used to turn a finding green, and the finding is now red. Each run logs one line, `ERROR [misconfig] Falling back to embedded checks`, which is expected. ([#3534](https://github.com/monumental-archive/.github/pull/3534))
- A lint that builds Rust or Go stays on its shard of the gate, and the shard's cargo, Go and tool caches are named by the lints that built them. A shard no longer restores another lint's build and compiles again. ([#3514](https://github.com/monumental-archive/.github/pull/3514))
- the gate has a new job, `gate (source controls)`, which judges sign-offs and the capability boundary from the canon's own tree. The gate's plan job now refuses a repository task that has a belt task's name, and any `[task_config] includes` entry other than the belt's tasks and `mise-tasks`. ([#3553](https://github.com/monumental-archive/.github/pull/3553))
- `lint:toolbelt-lock` is now red on any lock entry that a locked install would refuse, in mise's own words: a version with no download or checksum on some platform, a version other than the pin, pinned tools with no lock file, and a lock file git does not track. Before, it asked only that the tool had an entry, and skipped a tree with no tracked lock. `lock-follow` refuses the same lock instead of saying it is current. Renovate offers an `aqua:` tool only a version that has a release. ([#3558](https://github.com/monumental-archive/.github/pull/3558))
- take back an area label whose scope is no longer declared ([#3574](https://github.com/monumental-archive/.github/pull/3574))
- The canon action runs on a Windows runner, so a release that names `x86_64-pc-windows-msvc` builds it. The action's `path` output there is `D:/a/…`, which every program reads, and no longer `/d/a/…`, which only Git Bash's own programs do. ([#3578](https://github.com/monumental-archive/.github/pull/3578))
- a belt command starts `gh`, `yq`, `jq` and `stele` from the belt's own install alone. A job that starts one without installing it ran the runner image's copy. It is now red, naming the tool and what to do, which is to name it in the job's `tools`. ([#3565](https://github.com/monumental-archive/.github/pull/3565))
- a repository's level workflow (`level.yml`) installs the osv-scanner and jq it calls. Without the scanner a run cannot read a release's inventories, publishes a lowered dependency level and ends red. No released version had the fault. ([#3581](https://github.com/monumental-archive/.github/pull/3581))
- in the gate, a belt check that starts only the belt's own tools no longer reads the repository's mise config. It is given `ORG_COMMIT_SCOPES`, `ORG_SQL_KEYWORD_COLUMNS` and `FUZZ_TOOLCHAIN` from `[env]`, and takes its tools from the canon's locks. A check that runs the repository's toolchain, and its own tasks, are as before. `lint:biome-types` is new: it runs biome again with the installed dependencies' types, where a package.json is tracked. ([#3560](https://github.com/monumental-archive/.github/pull/3560))
- The source policy names the new tag-mint App, 6436842, as the only actor that may create a release tag. It named 4534781. ([#3588](https://github.com/monumental-archive/.github/pull/3588))
- a job that takes the canon action has every tool the belt pins for it. The action has no `tools` input: one that is still passed does nothing, and is to be dropped. ([#3587](https://github.com/monumental-archive/.github/pull/3587))
- The canon's own source verdicts are judged by the policy of the commit that was pushed. `policy.uri` in them names that commit, where it named the canon's last release. ([#3591](https://github.com/monumental-archive/.github/pull/3591))
- a cached lint no longer fails with "failed open: biome-org.generated.json" when `lint:biome` runs beside it. The config biome is given is written in a folder git ignores, no longer at the repository's root. The first run adds the line `.belt-*/` to the clone's `.git/info/exclude`. ([#3590](https://github.com/monumental-archive/.github/pull/3590))
- A belt task that needs cargo, go or node runs the one your mise config pins, and is red, naming the command and the fix, where it pins none. It used to run whatever the machine had. ([#3585](https://github.com/monumental-archive/.github/pull/3585))
- a belt command starts `gh`, `yq`, `jq` and `stele` as the job's install gives them, the first copy on PATH, and is red, naming the tool, only where the tool is not there. This takes the place of what the entry for #3565 says in this same release, that a copy from outside the belt's own install is refused. A job names no `tools` for it either, since the canon action installs the belt whole (#3580). ([#3593](https://github.com/monumental-archive/.github/pull/3593))
- A belt lint whose tool is pinned in an environment file the repository does not track is now red in the gate as it is in a clone. With clean Python and no `mise.python.toml`, `lint:python` passed in the gate; it now ends red and names `mise.python.toml` and the scaffold's copy of it. ([#3595](https://github.com/monumental-archive/.github/pull/3595))
- install the belt's base alone in the gate's own jobs ([#3597](https://github.com/monumental-archive/.github/pull/3597))
- the mise settings the canon decides are a generated file, `.config/mise/conf.d/canon.toml`. `mise run fix:canon-files` writes it, and `lint:canon-files` is red where it differs from the canon's. ([#3599](https://github.com/monumental-archive/.github/pull/3599))

### Performance

- on a push to the default branch, the gate's test job also measures the CPU time and the clock time of each Rust test a nextest run passes, and keeps them with the shard times. ([#3506](https://github.com/monumental-archive/.github/pull/3506))
- on Linux a lint of the gate that reads only tracked files is skipped while they are unchanged since the default branch's last push, and prints what it said then. Before, every lint ran in full on every run. ([#3528](https://github.com/monumental-archive/.github/pull/3528))
- The nightly deep tests of a repository that fuzzes Rust keep one fuzz build in the Actions cache. A new job, "build what the fuzz searches start from", makes it when Cargo.lock or a pinned tool has changed, and each target's runner starts from it. ([#3552](https://github.com/monumental-archive/.github/pull/3552))
- on Linux, starting mise in a repository that takes the belt runs no git for `mise.linux.toml`. Before, each start ran `git rev-parse` dozens of times. Run `mise run fix:canon-files` in the change that takes the pin: it rewrites the file. ([#3554](https://github.com/monumental-archive/.github/pull/3554))
- **belt:** the gate's Rust builds carry no debugging information; a failing test's backtrace names functions without file and line. ([#3512](https://github.com/monumental-archive/.github/pull/3512))
- **belt:** the gate's Rust test rows rebuild a repository's own crates incrementally. A cargo cache entry grows by the incremental data, about 650 MB for iiif-server. ([#3521](https://github.com/monumental-archive/.github/pull/3521))
- **gate:** a Rust test task given a count in `GATE_SHARDS` is built once on each platform, in a job of its own, and its shards run that build, waiting for no other platform's. Before, every shard built the whole workspace. ([#3522](https://github.com/monumental-archive/.github/pull/3522))

### Documentation

- start independent probes together in the triage brief (#3444) ([#3445](https://github.com/monumental-archive/.github/pull/3445))
- run the lane prompt's first command through mise ([#3467](https://github.com/monumental-archive/.github/pull/3467))
- name the triage session in every batch block (#3492) ([#3495](https://github.com/monumental-archive/.github/pull/3495))
- say which session id a batch block gives (#3492) ([#3501](https://github.com/monumental-archive/.github/pull/3501))
- order each brief's own read in full ([#3537](https://github.com/monumental-archive/.github/pull/3537))

### Dependencies

- lock file maintenance ([#3438](https://github.com/monumental-archive/.github/pull/3438))
- update aqua:sigstore/gitsign to 0.18.1 ([#2804](https://github.com/monumental-archive/.github/pull/2804))
- the release workflow signs tags with gitsign 0.18.0 again. 0.18.1, which a dependency update had moved to, has no published binary, and the workflow could not start. ([#3549](https://github.com/monumental-archive/.github/pull/3549))
- `lint:caller-permissions` reads a workflow call written `$/.github/workflows/<file>` as a call into the same repository. Before, it refused one with "a remote workflow call names a ref after `@`". stele moves from v0.35.0 to v0.35.1. ([#3571](https://github.com/monumental-archive/.github/pull/3571))

## [5.5.1](https://github.com/monumental-archive/.github/compare/v5.5.0...v5.5.1) - 2026-12-27

### Fixed

- `lint:lock-platforms` reads a caller's release targets in any YAML string form. Before, a folded `binary-targets` was refused with "'>-' is not a plain comma-separated scalar". ([#3433](https://github.com/monumental-archive/.github/pull/3433))
- `lint:gate-surface` reads a publish stub's `classes` in any YAML string form; before, a folded `classes` was read as no class and the stub's Postgres majors went unchecked. ([#3434](https://github.com/monumental-archive/.github/pull/3434))

## [5.5.0](https://github.com/monumental-archive/.github/compare/v5.4.0...v5.5.0) - 2026-12-27

### Added

- every repository's belt now delivers `gh` at one version, 2.108.0, checksummed and attested, with its telemetry off. Before, a belt task ran whatever `gh` the machine or runner image held. ([#3424](https://github.com/monumental-archive/.github/pull/3424))

### Fixed

- on the default branch a gate row that ends red or is cut off keeps what it built for the next row, which a green row then replaces with the whole. ([#3425](https://github.com/monumental-archive/.github/pull/3425))
- a Windows job that uses the canon action no longer has to set `MISE_WINDOWS_DEFAULT_INLINE_SHELL_ARGS` itself. ([#3426](https://github.com/monumental-archive/.github/pull/3426))
- **gate:** a pull request stacked on another that changes the same lines is no longer removed from the merge queue with "conflicts with the group's base", and a group that dropped a stacked pull request's own change is refused. ([#3423](https://github.com/monumental-archive/.github/pull/3423))
- **gate:** on a Windows gate row a tool installed from conda starts by its own path, about ten times faster than through mise's shim. ([#3429](https://github.com/monumental-archive/.github/pull/3429))

### Documentation

- state the organisation's plan once (#3410) ([#3422](https://github.com/monumental-archive/.github/pull/3422))

## [5.4.0](https://github.com/monumental-archive/.github/compare/v5.3.5...v5.4.0) - 2026-12-27

### Added

- the `rust-binary` class builds `x86_64-pc-windows-msvc`. A release that names it in `binary-targets` carries `<repo>-<version>-x86_64-pc-windows-msvc.tar.gz`, holding the `.exe`. The default targets are unchanged. ([#3382](https://github.com/monumental-archive/.github/pull/3382))
- **gate:** a repository can name `windows-x64` in its `shards.toml`, and its test leg then runs on Windows too. ([#3357](https://github.com/monumental-archive/.github/pull/3357))
- **gate:** a new repository's `.miserc.toml` no longer stops mise on Windows with "Invalid TOML in config file". ([#3357](https://github.com/monumental-archive/.github/pull/3357))

### Performance

- **gate:** a Rust test row split by `GATE_SHARDS` in a repository with a coverage floor builds its tests once, where it built them twice. ([#3392](https://github.com/monumental-archive/.github/pull/3392))

## [5.3.5](https://github.com/monumental-archive/.github/compare/v5.3.4...v5.3.5) - 2026-12-27

### Fixed

- two builds of a macOS binary that links C compiled with debug information are now the same bytes. The binary no longer holds a debug map, so each darwin archive differs once from one built before. ([#3395](https://github.com/monumental-archive/.github/pull/3395))
- a Linux binary or image the class builds no longer holds the debug sections of the standard library and of C dependencies: iiif-server's x86_64 binary is 22.6 MB where it was 27.1 MB. A backtrace keeps function names and loses the file and line of the standard library's own frames. ([#3405](https://github.com/monumental-archive/.github/pull/3405))

### Documentation

- stack dependent lanes in the briefs ([#3413](https://github.com/monumental-archive/.github/pull/3413))
- make a list of work a parent and its sub-issues ([#3414](https://github.com/monumental-archive/.github/pull/3414))

## [5.3.4](https://github.com/monumental-archive/.github/compare/v5.3.3...v5.3.4) - 2026-12-27

### Fixed

- After a version burns, the next push opens a Release PR even when every commit since is a `chore`, `ci` or `docs` one; before, the run said `nothing to release`. The release commit records the burned tag in `.burned-tags`, and the release that publishes completes the burn's `Fixed forward in` line. A pull request whose body has a line that cuts a changelog entry is now red, with the line's first word named. ([#3397](https://github.com/monumental-archive/.github/pull/3397))

## [5.3.3](https://github.com/monumental-archive/.github/compare/v5.3.2...v5.3.3) - 2026-12-27

### Fixed

- a release is no longer refused with "workspace members disagree on version" because its workspace holds a cargo-fuzz harness at 0.0.0. ([#3386](https://github.com/monumental-archive/.github/pull/3386))
- Rust coverage reports name each file by its path from the workspace root, so a repository tested on several platforms has each file counted once. Before, `SF:/home/runner/.../src/lib.rs` and `SF:/Users/runner/.../src/lib.rs` were two files; now both are `SF:src/lib.rs`. ([#3387](https://github.com/monumental-archive/.github/pull/3387))
- the policy says where a release is built, in `build.refs`: at its own tag. The toolbelt's stele is v0.33.0, which refuses a policy that does not say, and refuses provenance whose source revision is not the commit the release tag points at. ([#3391](https://github.com/monumental-archive/.github/pull/3391))

## [5.3.2](https://github.com/monumental-archive/.github/compare/v5.3.1...v5.3.2) - 2026-12-27

### Fixed

- in a repository that adopts Rust mutation, the push to the default branch runs one more job, `gate (rust mutation build)`, which saves the build the mutation jobs start from. The gate's and the weekly run's Rust mutation jobs start from it instead of compiling from nothing, and the weekly run saves no cache. ([#3375](https://github.com/monumental-archive/.github/pull/3375))
- A Rust mutation run no longer writes proptest's failing cases into the repository, nor replays the committed ones, so a mutant only a committed case catches is now a survivor: write that case as a test. A run that leaves a tracked file changed is still red, and now names its survivors and counts too. ([#3376](https://github.com/monumental-archive/.github/pull/3376))

## [5.3.1](https://github.com/monumental-archive/.github/compare/v5.3.0...v5.3.1) - 2026-12-26

### Fixed

- the `rust-binary` class builds the workspace's default members, where it built every member, so a crate that `default-members` leaves out no longer has its binaries in the release archives or an inventory of its own. The class no longer runs `cargo test` on its release legs: the gate runs the suite before the merge, and `binary-smoke-test` proves the binaries that ship. ([#3356](https://github.com/monumental-archive/.github/pull/3356))
- the Rust mutation leg no longer reports a mutant in a file its platform does not build (a `#[cfg(windows)] mod`, on Linux) as a survivor. It names it `not built here`, and is not red for it. ([#3365](https://github.com/monumental-archive/.github/pull/3365))
- **belt:** `mise install` no longer changes the belt's lock in a clone, so a new clone's tasks run after the four setup commands. A tool that is not in a lock is refused on a machine as it is in CI, and `mise use <tool>@<version>` is refused: a pin is moved by editing `mise.toml` and running `mise lock <tool>`. ([#3358](https://github.com/monumental-archive/.github/pull/3358))
- **belt:** a level run that goes red because it could not see now says so. Before: `a cell that was judged before cannot be judged now — investigate; good reports were not overwritten`. After: `a cell says less than it did because this run could not see — investigate; the board holds what was measured`. ([#3369](https://github.com/monumental-archive/.github/pull/3369))

### Build

- regenerate mise.lock to what mise lock writes today ([#3351](https://github.com/monumental-archive/.github/pull/3351))

## [5.3.0](https://github.com/monumental-archive/.github/compare/v5.2.0...v5.3.0) - 2026-12-26

### Added

- A tracked root `speed.toml` adopts a nightly check of a repository's commands or requests against its last release. The belt's `audit:speed` builds both, each with its own pins, on one machine, and is red where a case takes more than 1.25 times as long. It is red too where no case could be compared, because the release's program knows none of them. A repository with no such file, or with no `v*` tag, sees the job skipped. ([#3343](https://github.com/monumental-archive/.github/pull/3343))

### Fixed

- the fuzz corpus and `mise.lock` pull requests are rebuilt on the default branch by every run. A commit pushed to their branches is lost, inputs for a fuzz target that is gone are dropped and named, and a proposal with nothing left to add is closed. A crash is fixed in a pull request of its own that carries the crashing input. ([#3337](https://github.com/monumental-archive/.github/pull/3337))

### Dependencies

- update monumental-archive/signer to 5e1a405 ([#3349](https://github.com/monumental-archive/.github/pull/3349))

## [5.2.0](https://github.com/monumental-archive/.github/compare/v5.1.1...v5.2.0) - 2026-12-26

### Added

- `belt repo-baseline` holds two more labels on every repository, for each other repository of the org: `blocked by: <repo>` and `blocks: <repo>`. `check` reports a missing one as drift, and `apply` creates it. ([#3304](https://github.com/monumental-archive/.github/pull/3304))
- retire the labels nobody chose (#3312) ([#3333](https://github.com/monumental-archive/.github/pull/3333))
- **gate:** a repository can name `windows-x64` in its `shards.toml`, and its gate's test leg then runs on a Windows runner as well. ([#3340](https://github.com/monumental-archive/.github/pull/3340))

### Fixed

- In a repository that sets `ORG_COMMIT_SCOPES`, a commit scoped `deps` or `canon` now passes `lint:commits` without either being listed; before, it was refused with "Disallowed scope". The pull request the nightly fuzz search opens is titled `test: add inputs that reach new code`, with no scope. A `fix(canon)` commit is listed under Dependencies in the changelog, no longer under Fixed. ([#3322](https://github.com/monumental-archive/.github/pull/3322))
- **belt:** a `red-check` issue whose job was renamed or removed is closed at the next scheduled run of its workflow, red or not. Before, it stayed open until a run in which no job was red or cancelled. ([#3327](https://github.com/monumental-archive/.github/pull/3327))
- **deny:** `lint:deny` no longer reads the network or `$TMPDIR` for cargo-deny's list of crates the standard library replaces, so it gives the same answer on every machine. Such a crate is now reported by the weekly `audit:std-replacements`, in every Rust repository, where it was reported on a pull request in a repository whose `deny.toml` asked for it. ([#3328](https://github.com/monumental-archive/.github/pull/3328))
- **hooks:** `.config/mise/` in a clone holds copies of the belt's config and lock, where it held links into the machine's cache, so `mise lock` in one clone no longer changes any other clone's tools. A belt task refuses a copy changed since the last hook and names the remedy, `mise x lefthook -- lefthook run post-checkout`. ([#3331](https://github.com/monumental-archive/.github/pull/3331))
- **mutants:** a Go repository's weekly mutation shard is no longer red where gomu's two engines report one mutant as killed and as timed out. The log says it is the same verdict by both. The shard is still red where one engine kills a mutant the other lets survive. ([#3323](https://github.com/monumental-archive/.github/pull/3323))

### Performance

- **mutants:** a pull request that touches Rust gets its mutation verdict sooner. A mutant's slow tests start last, so one that a quick test catches does not wait for them, its build carries no debug information, and the gate starts one runner for every 20 mutants on the change's lines, where it started one for each, up to the repository's count. ([#3316](https://github.com/monumental-archive/.github/pull/3316))

### Documentation

- name in the briefs what github holds itself (#3317) ([#3318](https://github.com/monumental-archive/.github/pull/3318))
- say a hand-made bump is announced by a breaking footer ([#3319](https://github.com/monumental-archive/.github/pull/3319))
- say what a random test owes and what must have one ([#3321](https://github.com/monumental-archive/.github/pull/3321))
- open a batch block with its goal (#3324) ([#3326](https://github.com/monumental-archive/.github/pull/3326))
- lay the batches out around their blocks (#3334) ([#3335](https://github.com/monumental-archive/.github/pull/3335))

### Dependencies

- update postgres to 6ffe8a1 ([#3299](https://github.com/monumental-archive/.github/pull/3299))
- update postgres to 13549a9 ([#3307](https://github.com/monumental-archive/.github/pull/3307))
- update monumental-archive/stele to v0.32.0 ([#3306](https://github.com/monumental-archive/.github/pull/3306))
- update postgres to d010eed ([#3309](https://github.com/monumental-archive/.github/pull/3309))
- update postgres to b05ed04 ([#3308](https://github.com/monumental-archive/.github/pull/3308))
- update postgres to d779f60 ([#3329](https://github.com/monumental-archive/.github/pull/3329))
- a second local `lint:markdown` run no longer reports an exempt `CHANGELOG.md`, or hides a finding, when another tracked file has the same bytes. rumdl moves from 0.4.2 to 0.4.4. ([#3325](https://github.com/monumental-archive/.github/pull/3325))

## [5.1.1](https://github.com/monumental-archive/.github/compare/v5.1.0...v5.1.1) - 2026-12-26

### Fixed

- **lint:** `lint:markdown` no longer holds any `CHANGELOG.md` to 80 columns, whether or not the file carries a `rumdl-disable MD013` comment. Before: "CHANGELOG.md:13:81: [MD013] Line length 187 exceeds 80 characters". After: no finding. ([#3282](https://github.com/monumental-archive/.github/pull/3282))
- **lint:** an npm: tool pinned in mise.toml must have its dependencies locked, or lint:toolbelt-lock is red. Before: a lock entry with a version alone passed. After: run `mise lock --upgrade` and commit mise.lock and .mise/locks/. lint:yaml, lint:editorconfig, lint:biome and lint:types leave that directory alone. A repository with no npm: tool changes nothing. ([#3284](https://github.com/monumental-archive/.github/pull/3284))

### Dependencies

- update postgres to 5bf055c ([#3285](https://github.com/monumental-archive/.github/pull/3285))
- update postgres to 4883da9 ([#3286](https://github.com/monumental-archive/.github/pull/3286))

## [5.1.0](https://github.com/monumental-archive/.github/compare/v5.0.2...v5.1.0) - 2026-12-26

### Added

- hold an area label for each declared commit scope ([#3271](https://github.com/monumental-archive/.github/pull/3271))

### Fixed

- run the canon on stele v0.31.0 (#3242) ([#3263](https://github.com/monumental-archive/.github/pull/3263))
- judge release tags alone through stele v0.31.1 (#3243) ([#3268](https://github.com/monumental-archive/.github/pull/3268))
- **canon:** update monumental-archive/stele to v0.31.1 ([#3270](https://github.com/monumental-archive/.github/pull/3270))
- **canon:** update monumental-archive/signer to 75aacd1 ([#3274](https://github.com/monumental-archive/.github/pull/3274))
- **release:** changelogs no longer list test, ci and chore(deps) commits, and a fix(deps) commit is listed under Dependencies. Before: "Fixed: **deps:** lock file maintenance". After: "Dependencies: lock file maintenance". ([#3272](https://github.com/monumental-archive/.github/pull/3272))

## [5.0.2](https://github.com/monumental-archive/.github/compare/v5.0.1...v5.0.2) - 2026-12-26

### Fixed

- **clippy:** read a type's impl blocks by module (#3258) ([#3259](https://github.com/monumental-archive/.github/pull/3259))

## [5.0.1](https://github.com/monumental-archive/.github/compare/v5.0.0...v5.0.1) - 2026-12-26

### Fixed

- **clippy:** exclude redundant_pub_crate (#3253) ([#3254](https://github.com/monumental-archive/.github/pull/3254))

## [5.0.0](https://github.com/monumental-archive/.github/compare/v4.1.0...v5.0.0) - 2026-12-25

### Breaking

- **clippy:** an expectation that names one of the eleven lints, and one of `missing_panics_doc`, `missing_errors_doc` or `missing_safety_doc` over private items only, is red at the pin that carries this. Delete it in the pull request that takes the pin. ([#3233](https://github.com/monumental-archive/.github/pull/3233))
- **gate:** a shard count in a tracked `shards.toml` is red by name at the pin that carries this. Set the repository's Actions variable `GATE_SHARDS` to the same TOML, less `platforms`, and remove the counts from the file in the pull request that takes the pin. A file that holds `platforms` alone, or no file, needs nothing. ([#3247](https://github.com/monumental-archive/.github/pull/3247))
- **lint:** an `expect` on a module or a crate, inner or outer, plain or under `cfg_attr`, is red at the pin that carries this. Move it to each item it is for, with a reason true of that item, in the pull request that takes the pin. ([#3241](https://github.com/monumental-archive/.github/pull/3241))
- **mutants:** a Go repository that adopts the mutation leg has its records held against the mutants this gomu makes. A record of one it no longer makes is stale and is deleted, and a guard's record names the body's `empty_block`. `//gomu:ignore` is red. ([#3244](https://github.com/monumental-archive/.github/pull/3244))

### Added

- **gate:** read shard counts from an actions variable (#3245) ([#3247](https://github.com/monumental-archive/.github/pull/3247))
- **mutants:** judge rust with nextest and every feature ([#3232](https://github.com/monumental-archive/.github/pull/3232))
- **mutants:** judge go by line with gomu's own engine (#3237) ([#3244](https://github.com/monumental-archive/.github/pull/3244))

### Fixed

- read schema 11 documents through stele v0.30.0 (#3218) ([#3246](https://github.com/monumental-archive/.github/pull/3246))
- ask stele whether a pull request declares a break (#3221) ([#3251](https://github.com/monumental-archive/.github/pull/3251))
- hold every compatibility record to its lines (#3218) ([#3252](https://github.com/monumental-archive/.github/pull/3252))
- **biome:** name and audit every nursery rule (#3228) ([#3234](https://github.com/monumental-archive/.github/pull/3234))
- **clippy:** exclude eleven more lints on evidence (#3215) ([#3233](https://github.com/monumental-archive/.github/pull/3233))
- **clippy:** name an exclusion the day it is decided (#3236) ([#3240](https://github.com/monumental-archive/.github/pull/3240))
- **deps:** update create-github-app-token to v3.5.0 ([#3220](https://github.com/monumental-archive/.github/pull/3220))
- **deps:** update aqua:hadolint/hadolint to 2.17.0 ([#3219](https://github.com/monumental-archive/.github/pull/3219))
- **lint:** leave a go fuzz corpus out of typos (#3224) ([#3225](https://github.com/monumental-archive/.github/pull/3225))
- **lint:** turn the unstable rule groups on whole (#2943) ([#3235](https://github.com/monumental-archive/.github/pull/3235))
- **lint:** refuse an expectation wider than one item (#3230) ([#3241](https://github.com/monumental-archive/.github/pull/3241))
- **mutants:** cap memory in use and name each run it ends ([#3226](https://github.com/monumental-archive/.github/pull/3226))
- **test:** fetch a test image through the belt (#3227) ([#3231](https://github.com/monumental-archive/.github/pull/3231))

### Documentation

- name each language's unit in the module rule ([#3239](https://github.com/monumental-archive/.github/pull/3239))

## [4.1.0](https://github.com/monumental-archive/.github/compare/v4.0.0...v4.1.0) - 2026-12-25

### Added

- carry a label for issues that wait on upstream ([#3208](https://github.com/monumental-archive/.github/pull/3208))

### Fixed

- update monumental-archive/signer to 7162e25 ([#3205](https://github.com/monumental-archive/.github/pull/3205))
- update editorconfig-checker to 4.1.0 ([#3207](https://github.com/monumental-archive/.github/pull/3207))
- say why a mutant was not judged (#3209) ([#3212](https://github.com/monumental-archive/.github/pull/3212))

### Dependencies

- update monumental-archive-db to 885032a ([#3204](https://github.com/monumental-archive/.github/pull/3204))

## [4.0.0](https://github.com/monumental-archive/.github/compare/v3.1.0...v4.0.0) - 2026-12-25

### Breaking

- a job that calls one of the canon's scheduled
workflows must grant `checks: read` beside `actions: read`, or that
workflow does not start. Add the one line to each scheduled stub in
the pull request that moves the pin to this release. A copied
`scorecard.yml` adds it to its own report job. ([#3189](https://github.com/monumental-archive/.github/pull/3189))

### Added

- restore a cache in every mutation job (#3158) ([#3172](https://github.com/monumental-archive/.github/pull/3172))
- share the session and learn a cpu limit (#3173) ([#3186](https://github.com/monumental-archive/.github/pull/3186))
- give the python leg what the others have (#3177) ([#3190](https://github.com/monumental-archive/.github/pull/3190))
- list, bound and narrate the rust leg (#3175) ([#3193](https://github.com/monumental-archive/.github/pull/3193))
- give the go leg a listing and a cpu limit (#3176) ([#3191](https://github.com/monumental-archive/.github/pull/3191))
- say what ended an unjudged python mutant (#3198) ([#3200](https://github.com/monumental-archive/.github/pull/3200))

### Changed

- gather the typescript leg's refusals one way (#3201) ([#3202](https://github.com/monumental-archive/.github/pull/3202))

### Fixed

- update aqua:astral-sh/uv to 0.14.0 ([#3160](https://github.com/monumental-archive/.github/pull/3160))
- read the change's head from the run (#3156) ([#3170](https://github.com/monumental-archive/.github/pull/3170))
- build fuzz targets with cargo's own profile ([#3169](https://github.com/monumental-archive/.github/pull/3169))
- take the time limits off scheduled runs ([#3171](https://github.com/monumental-archive/.github/pull/3171))
- say where a go shard is as it runs (#3165) ([#3181](https://github.com/monumental-archive/.github/pull/3181))
- judge a search's finds in growing groups (#3168) ([#3182](https://github.com/monumental-archive/.github/pull/3182))
- tell a leg that ran out of time from a cancelled one ([#3174](https://github.com/monumental-archive/.github/pull/3174))
- bound go mutants and use every core (#3164) ([#3183](https://github.com/monumental-archive/.github/pull/3183))
- close no red issue on a job that was never asked ([#3185](https://github.com/monumental-archive/.github/pull/3185))
- list a finding in the issue of the job that wrote it ([#3187](https://github.com/monumental-archive/.github/pull/3187))
- scale typescript limits by the runners (#3154) ([#3192](https://github.com/monumental-archive/.github/pull/3192))
- end every member of a tool's session (#3194) ([#3195](https://github.com/monumental-archive/.github/pull/3195))

### Testing

- hold each half of a red issue's title ([#3199](https://github.com/monumental-archive/.github/pull/3199))

## [3.1.0](https://github.com/monumental-archive/.github/compare/v3.0.0...v3.1.0) - 2026-12-24

### Added

- record an untaken go guard once (#3155) ([#3157](https://github.com/monumental-archive/.github/pull/3157))

## [3.0.0](https://github.com/monumental-archive/.github/compare/v2.1.1...v3.0.0) - 2026-12-24

### Breaking

- a `//mutants:equivalent <type> <reason>` record in Go
is red until it names its mutant's column, what it replaced and what it
wrote:
`//mutants:equivalent <type> <column> <original> <written> <reason>`.
--------- ([#3137](https://github.com/monumental-archive/.github/pull/3137))
- an expectation that names
`clippy::pattern_type_mismatch` is unfulfilled, and red, at the pin
that carries this. Delete it in the pull request that takes the pin. ([#3138](https://github.com/monumental-archive/.github/pull/3138))

### Added

- judge the python a pull request touches ([#3087](https://github.com/monumental-archive/.github/pull/3087))
- record a go mutant no test can reach (#3134) ([#3141](https://github.com/monumental-archive/.github/pull/3141))

### Changed

- recognise a pytest run where it is sharded ([#3091](https://github.com/monumental-archive/.github/pull/3091))
- clear the mutants of the typescript leg ([#3092](https://github.com/monumental-archive/.github/pull/3092))
- name only the languages that take no share ([#3093](https://github.com/monumental-archive/.github/pull/3093))
- put each format's reader beside its writer ([#3104](https://github.com/monumental-archive/.github/pull/3104))
- divide it by who uses each part ([#3112](https://github.com/monumental-archive/.github/pull/3112))

### Fixed

- update monumental-archive/signer to be62291 ([#3096](https://github.com/monumental-archive/.github/pull/3096))
- refuse a rust count the deep tests never read ([#3101](https://github.com/monumental-archive/.github/pull/3101))
- hold a listed block to its exact count ([#3106](https://github.com/monumental-archive/.github/pull/3106))
- read pnpm's lockfile alone, in one place ([#3102](https://github.com/monumental-archive/.github/pull/3102))
- name a vitest that cannot start, split the lint ([#3109](https://github.com/monumental-archive/.github/pull/3109))
- search each go target in a copy of its own ([#3108](https://github.com/monumental-archive/.github/pull/3108))
- recognise a test command once, where it is run ([#3110](https://github.com/monumental-archive/.github/pull/3110))
- let the merge queue wait 30 minutes for a gate ([#3117](https://github.com/monumental-archive/.github/pull/3117))
- decode a mise config once, as mise does ([#3119](https://github.com/monumental-archive/.github/pull/3119))
- record each run under its own test's name ([#3120](https://github.com/monumental-archive/.github/pull/3120))
- judge every file that opens with a shebang ([#3118](https://github.com/monumental-archive/.github/pull/3118))
- hold every task file to its opening ([#3122](https://github.com/monumental-archive/.github/pull/3122))
- update ruff to 0.17.8 ([#3125](https://github.com/monumental-archive/.github/pull/3125))
- share out the weekly typescript run by mutant ([#3127](https://github.com/monumental-archive/.github/pull/3127))
- name the file a document was read from ([#3126](https://github.com/monumental-archive/.github/pull/3126))
- read actions, and accept no cache in one ([#3129](https://github.com/monumental-archive/.github/pull/3129))
- update aqua:sigstore/cosign to 3.1.7 ([#3131](https://github.com/monumental-archive/.github/pull/3131))
- stop a go mutant at its first failing test (#3136) ([#3139](https://github.com/monumental-archive/.github/pull/3139))
- keep coverage tables in a careful link (#3132) ([#3140](https://github.com/monumental-archive/.github/pull/3140))
- say not covered only of an unrun go block (#3135) ([#3142](https://github.com/monumental-archive/.github/pull/3142))
- end all a go mutation tool started (#3143) ([#3144](https://github.com/monumental-archive/.github/pull/3144))
- measure rust in a nextest run only (#3145) ([#3148](https://github.com/monumental-archive/.github/pull/3148))
- clear the typescript leg's survivors (#2091) ([#3150](https://github.com/monumental-archive/.github/pull/3150))
- use the aqua registry mise carries, no file (#3146) ([#3152](https://github.com/monumental-archive/.github/pull/3152))

### Performance

- judge the python functions a change touches ([#3105](https://github.com/monumental-archive/.github/pull/3105))
- list typescript mutants before the runners start ([#3123](https://github.com/monumental-archive/.github/pull/3123))

### Testing

- cut the planted steps from ci.yml, never a copy (#3149) ([#3151](https://github.com/monumental-archive/.github/pull/3151))

### Dependencies

- update monumental-archive-db to acecdbc ([#3111](https://github.com/monumental-archive/.github/pull/3111))

## [2.1.1](https://github.com/monumental-archive/.github/compare/v2.1.0...v2.1.1) - 2026-12-24

### Changed

- read the TypeScript runner in one statement ([#3080](https://github.com/monumental-archive/.github/pull/3080))

### Fixed

- turn off useDefaultSwitchClause ([#2997](https://github.com/monumental-archive/.github/pull/2997))
- update monumental-archive/signer to 05befe8 ([#2999](https://github.com/monumental-archive/.github/pull/2999))
- say what filled a typescript mutation shard's disk ([#3000](https://github.com/monumental-archive/.github/pull/3000))
- pin repo-baseline's behaviour in the unit suite ([#3002](https://github.com/monumental-archive/.github/pull/3002))
- pin the python leg's runs, counts and refusals ([#3003](https://github.com/monumental-archive/.github/pull/3003))
- judge the security-config audit by unit rows ([#3004](https://github.com/monumental-archive/.github/pull/3004))
- pin every shield from the unit suite ([#3005](https://github.com/monumental-archive/.github/pull/3005))
- hold the gate-stub fixer's writes in unit rows ([#3006](https://github.com/monumental-archive/.github/pull/3006))
- pin prepare-release's behaviour in the unit suite ([#3007](https://github.com/monumental-archive/.github/pull/3007))
- pin scaffold-assembly's runs, probe and refusals ([#3009](https://github.com/monumental-archive/.github/pull/3009))
- read the concurrency block as the lint reads it ([#3012](https://github.com/monumental-archive/.github/pull/3012))
- pin the pgrx images' proof in the unit suite ([#3011](https://github.com/monumental-archive/.github/pull/3011))
- pin python-types' behaviour in the unit suite ([#3010](https://github.com/monumental-archive/.github/pull/3010))
- say what each malformed input is ([#3013](https://github.com/monumental-archive/.github/pull/3013))
- read each state line once and refuse an empty one ([#3014](https://github.com/monumental-archive/.github/pull/3014))
- pin the shard times' readers in the unit suite ([#3015](https://github.com/monumental-archive/.github/pull/3015))
- read no git setting of the machine's ([#3016](https://github.com/monumental-archive/.github/pull/3016))
- pin package-crates' behaviour in the unit suite ([#3018](https://github.com/monumental-archive/.github/pull/3018))
- pin types-lint's behaviour in the unit suite ([#3017](https://github.com/monumental-archive/.github/pull/3017))
- pin what the pgrx provisioning reads and refuses ([#3019](https://github.com/monumental-archive/.github/pull/3019))
- pin the gate plan's refusals and status ([#3020](https://github.com/monumental-archive/.github/pull/3020))
- pin measured's go reader and delete belt_scripts ([#3021](https://github.com/monumental-archive/.github/pull/3021))
- pin what the plpgsql reader refuses and runs ([#3022](https://github.com/monumental-archive/.github/pull/3022))
- pin the org-pins walk's inputs and verdict ([#3024](https://github.com/monumental-archive/.github/pull/3024))
- pin every refusal of the coverage floor ([#3023](https://github.com/monumental-archive/.github/pull/3023))
- pin the shard deal and its stored times ([#3025](https://github.com/monumental-archive/.github/pull/3025))
- read a dropped connection as no answer ([#3026](https://github.com/monumental-archive/.github/pull/3026))
- read the drafts walk's verdict from its findings ([#3028](https://github.com/monumental-archive/.github/pull/3028))
- leave lint:rust's red to the launcher ([#3027](https://github.com/monumental-archive/.github/pull/3027))
- pin what coverage-measure runs and refuses ([#3030](https://github.com/monumental-archive/.github/pull/3030))
- pin each runner's share, read every valued flag ([#3029](https://github.com/monumental-archive/.github/pull/3029))
- read a helper's tools in one match ([#3032](https://github.com/monumental-archive/.github/pull/3032))
- give the typescript share's subject once ([#3031](https://github.com/monumental-archive/.github/pull/3031))
- pin what the release proposers and upgrades say ([#3035](https://github.com/monumental-archive/.github/pull/3035))
- refuse a dropped registry connection by name ([#3036](https://github.com/monumental-archive/.github/pull/3036))
- pin the release commands' refusals and help ([#3037](https://github.com/monumental-archive/.github/pull/3037))
- pin the pgrx suite's refusals and tool help ([#3040](https://github.com/monumental-archive/.github/pull/3040))
- read every HTTP answer one way ([#3044](https://github.com/monumental-archive/.github/pull/3044))
- pin five audits' refusals and unread repositories ([#3039](https://github.com/monumental-archive/.github/pull/3039))
- tag the release commit the branch holds (#3008) ([#3038](https://github.com/monumental-archive/.github/pull/3038))
- refuse an org listing gh cannot give ([#3045](https://github.com/monumental-archive/.github/pull/3045))
- leave the rust lints' red to the launcher ([#3047](https://github.com/monumental-archive/.github/pull/3047))
- pin the pin lints and refuse an unstartable rustc ([#3046](https://github.com/monumental-archive/.github/pull/3046))
- pin the licence and citation checks' inputs ([#3048](https://github.com/monumental-archive/.github/pull/3048))
- pin the text linters' help and lint:toml's red ([#3049](https://github.com/monumental-archive/.github/pull/3049))
- refuse an unread history and ask git one way ([#3050](https://github.com/monumental-archive/.github/pull/3050))
- pin the language lints and see every test timeout ([#3051](https://github.com/monumental-archive/.github/pull/3051))
- pin the coverage commands, drop two uncalled ([#3041](https://github.com/monumental-archive/.github/pull/3041))
- red a commit lint git cannot answer ([#3052](https://github.com/monumental-archive/.github/pull/3052))
- ask git one way ([#3054](https://github.com/monumental-archive/.github/pull/3054))
- update pipx:mypy to 2.5.0 ([#3055](https://github.com/monumental-archive/.github/pull/3055))
- pin what the git questions say and refuse ([#3056](https://github.com/monumental-archive/.github/pull/3056))
- ask git one way ([#3053](https://github.com/monumental-archive/.github/pull/3053))
- update aqua:astral-sh/uv to 0.13.17 ([#3060](https://github.com/monumental-archive/.github/pull/3060))
- state every command's help one way ([#3061](https://github.com/monumental-archive/.github/pull/3061))
- read inputs once and pin how commands end ([#3062](https://github.com/monumental-archive/.github/pull/3062))
- update hypothesis to ==6.177.1 ([#3064](https://github.com/monumental-archive/.github/pull/3064))
- update pipx:sqlfluff to 4.6.1 ([#3065](https://github.com/monumental-archive/.github/pull/3065))
- refuse a malformed marker layout from one reader ([#3071](https://github.com/monumental-archive/.github/pull/3071))
- name a verified crate the second run lost ([#3070](https://github.com/monumental-archive/.github/pull/3070))
- deselect pytest's share and list go's by build flag ([#3072](https://github.com/monumental-archive/.github/pull/3072))
- print each python survivor's diff ([#3073](https://github.com/monumental-archive/.github/pull/3073))
- ask git through one runner ([#3075](https://github.com/monumental-archive/.github/pull/3075))
- update aqua:google/osv-scanner to 2.8.0 ([#3076](https://github.com/monumental-archive/.github/pull/3076))
- refuse a deal with no unit in it ([#3077](https://github.com/monumental-archive/.github/pull/3077))
- judge only what a pull request touches ([#3078](https://github.com/monumental-archive/.github/pull/3078))
- prove typescript runs from fast-check ([#3079](https://github.com/monumental-archive/.github/pull/3079))
- write the marker refusal's detail once ([#3081](https://github.com/monumental-archive/.github/pull/3081))
- read go flags and pytest runs by their form ([#3083](https://github.com/monumental-archive/.github/pull/3083))
- judge typescript from a listing, in one verdict ([#3086](https://github.com/monumental-archive/.github/pull/3086))

### Testing

- name a go proposal that cannot be placed ([#3082](https://github.com/monumental-archive/.github/pull/3082))

### Dependencies

- update monumental-archive-db to 8e28136 ([#2992](https://github.com/monumental-archive/.github/pull/2992))
- update monumental-archive-db to 6b8c417 ([#2998](https://github.com/monumental-archive/.github/pull/2998))

### Reverted

- take back the v2.1.1 release commit (#3008) ([#3034](https://github.com/monumental-archive/.github/pull/3034))

## [2.1.0](https://github.com/monumental-archive/.github/compare/v2.0.0...v2.1.0) - 2026-12-23

### Added

- mutate the rust, go and typescript a change touches ([#2983](https://github.com/monumental-archive/.github/pull/2983))
- refuse a rust pin that names no rustup profile ([#2987](https://github.com/monumental-archive/.github/pull/2987))

### Fixed

- describe fuzzing as the belt runs it ([#2985](https://github.com/monumental-archive/.github/pull/2985))
- update jdx/mise to 2026.12.10 ([#2989](https://github.com/monumental-archive/.github/pull/2989))
- build every rust mutant incrementally under ci ([#2991](https://github.com/monumental-archive/.github/pull/2991))

## [2.0.0](https://github.com/monumental-archive/.github/compare/v1.84.2...v2.0.0) - 2026-12-23

### Breaking

- the `exclude` input of the shared release workflows is
removed. The release derives what it leaves out: every pgrx extension
and every cargo-fuzz harness. A caller that passes `exclude` deletes the
line when it takes this pin.
--------- ([#2984](https://github.com/monumental-archive/.github/pull/2984))

### Added

- run the image smoke hook through one action ([#2980](https://github.com/monumental-archive/.github/pull/2980))

### Fixed

- read one policy document through stele v0.29.0 ([#2957](https://github.com/monumental-archive/.github/pull/2957))
- update monumental-archive/signer to 23d7532 ([#2969](https://github.com/monumental-archive/.github/pull/2969))
- update aqua:astral-sh/uv to 0.13.16 ([#2973](https://github.com/monumental-archive/.github/pull/2973))
- update jdx/mise-action to v5.6.2 ([#2974](https://github.com/monumental-archive/.github/pull/2974))
- update hypothesis to ==6.177.0 ([#2978](https://github.com/monumental-archive/.github/pull/2978))
- name what holds a deep-tests subject, never the day ([#2979](https://github.com/monumental-archive/.github/pull/2979))

### Dependencies

- update monumental-archive-db to 6ff7e49 ([#2968](https://github.com/monumental-archive/.github/pull/2968))

## [1.84.2](https://github.com/monumental-archive/.github/compare/v1.84.1...v1.84.2) - 2026-12-22

### Fixed

- leave a member fuzz harness out of every release class ([#2961](https://github.com/monumental-archive/.github/pull/2961))

## [1.84.1](https://github.com/monumental-archive/.github/compare/v1.84.0...v1.84.1) - 2026-12-22

### Fixed

- hold only a crate that publishes to a minimum rust ([#2956](https://github.com/monumental-archive/.github/pull/2956))
- update hypothesis to ==6.175.0 ([#2958](https://github.com/monumental-archive/.github/pull/2958))

### Documentation

- say which package shape clippy accepts expect in ([#2955](https://github.com/monumental-archive/.github/pull/2955))

## [1.84.0](https://github.com/monumental-archive/.github/compare/v1.83.7...v1.84.0) - 2026-12-22

### Added

- run the test leg on the runners a repository names ([#2937](https://github.com/monumental-archive/.github/pull/2937))
- accept expect in a Rust test ([#2948](https://github.com/monumental-archive/.github/pull/2948))

### Changed

- ask each audit command whether its job applies ([#2898](https://github.com/monumental-archive/.github/pull/2898))

### Fixed

- raise the refusals of the mutation and property commands ([#2900](https://github.com/monumental-archive/.github/pull/2900))
- raise the refusal where a release command cannot go on ([#2901](https://github.com/monumental-archive/.github/pull/2901))
- read the coverage floor in each command, only ratchet it ([#2902](https://github.com/monumental-archive/.github/pull/2902))
- raise where a belt command cannot go on ([#2906](https://github.com/monumental-archive/.github/pull/2906))
- update monumental-archive/stele to v0.28.4 ([#2907](https://github.com/monumental-archive/.github/pull/2907))
- ask each mutation leg whether the tree adopts it ([#2908](https://github.com/monumental-archive/.github/pull/2908))
- raise where a belt command ended red in its own words ([#2912](https://github.com/monumental-archive/.github/pull/2912))
- refuse an archive that does not read whole ([#2911](https://github.com/monumental-archive/.github/pull/2911))
- name gofumpt's three extra rules ([#2915](https://github.com/monumental-archive/.github/pull/2915))
- read a belt input and refuse it unset in one call ([#2916](https://github.com/monumental-archive/.github/pull/2916))
- hold every coverage floor to the one band ([#2919](https://github.com/monumental-archive/.github/pull/2919))
- raise where a belt function could not judge ([#2918](https://github.com/monumental-archive/.github/pull/2918))
- read the reporting commands' inputs through the one reader ([#2920](https://github.com/monumental-archive/.github/pull/2920))
- refuse an unset input of the release's build steps by name ([#2921](https://github.com/monumental-archive/.github/pull/2921))
- refuse a release record's or publisher's unset input ([#2922](https://github.com/monumental-archive/.github/pull/2922))
- read each release proposer's inputs once and hand them down ([#2924](https://github.com/monumental-archive/.github/pull/2924))
- read the gate's inputs through the one reader ([#2923](https://github.com/monumental-archive/.github/pull/2923))
- refuse to attach a release when DRY_RUN is not set ([#2925](https://github.com/monumental-archive/.github/pull/2925))
- set up and repair a tree with mise and git alone ([#2936](https://github.com/monumental-archive/.github/pull/2936))
- name each clippy nursery lint in the ladder ([#2944](https://github.com/monumental-archive/.github/pull/2944))
- hold the fuzz harness to the repository's one workspace ([#2942](https://github.com/monumental-archive/.github/pull/2942))
- update monumental-archive/signer to 14c6b3a ([#2951](https://github.com/monumental-archive/.github/pull/2951))
- have a repository name platforms, not runner images ([#2950](https://github.com/monumental-archive/.github/pull/2950))

### Documentation

- record that gosec does not run on test files ([#2934](https://github.com/monumental-archive/.github/pull/2934))
- name the gate template instead of a line count ([#2947](https://github.com/monumental-archive/.github/pull/2947))

### Testing

- ask the stub log's reader which command ran ([#2949](https://github.com/monumental-archive/.github/pull/2949))

### Dependencies

- update monumental-archive-db to b722d21 ([#2914](https://github.com/monumental-archive/.github/pull/2914))
- update monumental-archive-db to a510949 ([#2945](https://github.com/monumental-archive/.github/pull/2945))

## [1.83.7](https://github.com/monumental-archive/.github/compare/v1.83.6...v1.83.7) - 2026-12-22

### Changed

- install the whole belt in the gate ([#2888](https://github.com/monumental-archive/.github/pull/2888))
- clear the job's environment for test collection ([#2889](https://github.com/monumental-archive/.github/pull/2889))
- remove the gate's atlas-token secret and checker ([#2894](https://github.com/monumental-archive/.github/pull/2894))

### Fixed

- update monumental-archive/signer to 80c3f79 ([#2862](https://github.com/monumental-archive/.github/pull/2862))
- update yq to 4.55.1 ([#2864](https://github.com/monumental-archive/.github/pull/2864))
- lock file maintenance ([#2868](https://github.com/monumental-archive/.github/pull/2868))
- update hypothesis to ==6.173.3 ([#2869](https://github.com/monumental-archive/.github/pull/2869))
- update jdx/mise to 2026.12.8 ([#2870](https://github.com/monumental-archive/.github/pull/2870))
- update github/codeql-action to v4.39.7 ([#2874](https://github.com/monumental-archive/.github/pull/2874))
- update jdx/mise-action to v5.6.1 ([#2875](https://github.com/monumental-archive/.github/pull/2875))
- delete audit:template-pins, which org-pins covers (#2871) ([#2873](https://github.com/monumental-archive/.github/pull/2873))
- update monumental-archive/signer to 8887835 ([#2877](https://github.com/monumental-archive/.github/pull/2877))
- update github:nextest-rs/nextest to 0.9.154 ([#2878](https://github.com/monumental-archive/.github/pull/2878))
- update lefthook to 2.3.3 ([#2879](https://github.com/monumental-archive/.github/pull/2879))
- report a language's mutation shards and totals as one job ([#2880](https://github.com/monumental-archive/.github/pull/2880))
- update hypothesis to ==6.174.1 ([#2881](https://github.com/monumental-archive/.github/pull/2881))
- hand ruff its own config in lint:python and fix:python ([#2882](https://github.com/monumental-archive/.github/pull/2882))
- say a leg's or a subject's skip through skipped() ([#2890](https://github.com/monumental-archive/.github/pull/2890))
- update jdx/mise to 2026.12.9 ([#2891](https://github.com/monumental-archive/.github/pull/2891))
- print thirteen plain belt skips through skipped() ([#2892](https://github.com/monumental-archive/.github/pull/2892))

### Documentation

- answer regression_tests_added50 met, 422 of 608 ([#2866](https://github.com/monumental-archive/.github/pull/2866))

### Dependencies

- update monumental-archive-db to ea8b887 ([#2861](https://github.com/monumental-archive/.github/pull/2861))
- update monumental-archive-db to b6589ee ([#2876](https://github.com/monumental-archive/.github/pull/2876))

## [1.83.6](https://github.com/monumental-archive/.github/compare/v1.83.5...v1.83.6) - 2026-12-19

### Fixed

- update first-party canon ([#2853](https://github.com/monumental-archive/.github/pull/2853))
- update hypothesis to ==6.173.2 ([#2855](https://github.com/monumental-archive/.github/pull/2855))
- update pytest-xdist to ==3.9.0 ([#2856](https://github.com/monumental-archive/.github/pull/2856))
- update aqua:astral-sh/uv to 0.13.15 ([#2857](https://github.com/monumental-archive/.github/pull/2857))
- update jdx/mise to 2026.12.7 ([#2858](https://github.com/monumental-archive/.github/pull/2858))
- update github:biomejs/biome to 2.6.11 ([#2859](https://github.com/monumental-archive/.github/pull/2859))

### Dependencies

- update monumental-archive-db to 0ae4026 ([#2852](https://github.com/monumental-archive/.github/pull/2852))

## [1.83.5](https://github.com/monumental-archive/.github/compare/v1.83.4...v1.83.5) - 2026-12-18

### Fixed

- update monumental-archive/stele to v0.28.3 ([#2842](https://github.com/monumental-archive/.github/pull/2842))
- update aqua:astral-sh/uv to 0.13.14 ([#2843](https://github.com/monumental-archive/.github/pull/2843))
- update monumental-archive/signer to b57477f ([#2847](https://github.com/monumental-archive/.github/pull/2847))
- update ruff to 0.17.7 ([#2848](https://github.com/monumental-archive/.github/pull/2848))
- update aqua:rvben/rumdl to 0.4.2 ([#2849](https://github.com/monumental-archive/.github/pull/2849))
- update hypothesis to ==6.173.0 ([#2850](https://github.com/monumental-archive/.github/pull/2850))

### Dependencies

- update monumental-archive-db to d848fe1 ([#2845](https://github.com/monumental-archive/.github/pull/2845))

## [1.83.4](https://github.com/monumental-archive/.github/compare/v1.83.3...v1.83.4) - 2026-12-17

### Fixed

- update python to 3.15.3 ([#2829](https://github.com/monumental-archive/.github/pull/2829))
- update hypothesis to ==6.170.35 ([#2831](https://github.com/monumental-archive/.github/pull/2831))
- update aqua:rvben/rumdl to 0.4.1 ([#2832](https://github.com/monumental-archive/.github/pull/2832))
- update jdx/mise-action to v5.6.0 ([#2834](https://github.com/monumental-archive/.github/pull/2834))
- update github/codeql-action to v4.39.6 ([#2836](https://github.com/monumental-archive/.github/pull/2836))
- update first-party canon ([#2833](https://github.com/monumental-archive/.github/pull/2833))
- update hypothesis to ==6.170.36 ([#2837](https://github.com/monumental-archive/.github/pull/2837))
- update jdx/mise to 2026.12.6 ([#2838](https://github.com/monumental-archive/.github/pull/2838))
- update hypothesis to ==6.170.37 ([#2839](https://github.com/monumental-archive/.github/pull/2839))
- update aqua:golangci/golangci-lint to 2.16.0 ([#2840](https://github.com/monumental-archive/.github/pull/2840))
- decide the chrono 0.4.46 unmaintained notice ([#2841](https://github.com/monumental-archive/.github/pull/2841))

### Dependencies

- update monumental-archive-db to 6228f3f ([#2835](https://github.com/monumental-archive/.github/pull/2835))

## [1.83.3](https://github.com/monumental-archive/.github/compare/v1.83.2...v1.83.3) - 2026-12-15

### Fixed

- update hypothesis to ==6.170.32 ([#2821](https://github.com/monumental-archive/.github/pull/2821))
- update jdx/mise to 2026.12.5 ([#2823](https://github.com/monumental-archive/.github/pull/2823))
- update lefthook to 2.3.2 ([#2824](https://github.com/monumental-archive/.github/pull/2824))
- update hypothesis to ==6.170.33 ([#2826](https://github.com/monumental-archive/.github/pull/2826))
- update aqua:hadolint/hadolint to 2.16.1 ([#2827](https://github.com/monumental-archive/.github/pull/2827))

## [1.83.2](https://github.com/monumental-archive/.github/compare/v1.83.1...v1.83.2) - 2026-12-13

### Fixed

- update aqua:taiki-e/cargo-llvm-cov to 0.9.4 ([#2818](https://github.com/monumental-archive/.github/pull/2818))

## [1.83.1](https://github.com/monumental-archive/.github/compare/v1.83.0...v1.83.1) - 2026-12-13

### Changed

- build the two suites and the one refusal ([#2759](https://github.com/monumental-archive/.github/pull/2759))
- make seven workflow lints one command each ([#2768](https://github.com/monumental-archive/.github/pull/2768))
- move the canon audits to one command and refusal ([#2771](https://github.com/monumental-archive/.github/pull/2771))
- one command and one refusal for canon audits 2 ([#2770](https://github.com/monumental-archive/.github/pull/2770))
- run the pin and stub lints as one command each ([#2780](https://github.com/monumental-archive/.github/pull/2780))
- convert the badge, citation and licence modules ([#2779](https://github.com/monumental-archive/.github/pull/2779))
- make coverage one command and one refusal ([#2778](https://github.com/monumental-archive/.github/pull/2778))
- make seven more workflow lints one command each ([#2777](https://github.com/monumental-archive/.github/pull/2777))
- rework the lock and task-listing commands ([#2769](https://github.com/monumental-archive/.github/pull/2769))
- one command and one refusal for the fuzz tasks ([#2766](https://github.com/monumental-archive/.github/pull/2766))
- move the properties and file linters ([#2774](https://github.com/monumental-archive/.github/pull/2774))
- make the first release helpers refuse one way ([#2786](https://github.com/monumental-archive/.github/pull/2786))
- move the typescript commands and mutants walk ([#2788](https://github.com/monumental-archive/.github/pull/2788))
- make the go and deny tasks one command each ([#2789](https://github.com/monumental-archive/.github/pull/2789))
- sort the property files of no listed module ([#2796](https://github.com/monumental-archive/.github/pull/2796))
- rework the postgres tasks and refusals ([#2794](https://github.com/monumental-archive/.github/pull/2794))
- one command and one refusal for release 3 ([#2791](https://github.com/monumental-archive/.github/pull/2791))
- sort slice 23's test files into unit and repo ([#2798](https://github.com/monumental-archive/.github/pull/2798))
- give nineteen tool tasks a command each ([#2793](https://github.com/monumental-archive/.github/pull/2793))
- make the rust tasks one command each ([#2792](https://github.com/monumental-archive/.github/pull/2792))
- make the release 2 builders one refusal ([#2790](https://github.com/monumental-archive/.github/pull/2790))
- sort the pgrx-to-types tests into two suites ([#2799](https://github.com/monumental-archive/.github/pull/2799))
- rework the gate plumbing's refusals and tests ([#2795](https://github.com/monumental-archive/.github/pull/2795))
- split the root and retire the typed wrappers ([#2801](https://github.com/monumental-archive/.github/pull/2801))

### Fixed

- update first-party canon ([#2761](https://github.com/monumental-archive/.github/pull/2761))
- update aqua:taiki-e/cargo-llvm-cov to 0.9.3 ([#2763](https://github.com/monumental-archive/.github/pull/2763))
- update hypothesis to ==6.170.28 ([#2764](https://github.com/monumental-archive/.github/pull/2764))
- update jdx/mise to 2026.12.3 ([#2767](https://github.com/monumental-archive/.github/pull/2767))
- name source-vsa's policy files as needs ([#2783](https://github.com/monumental-archive/.github/pull/2783))
- update aqua:astral-sh/uv to 0.13.13 ([#2785](https://github.com/monumental-archive/.github/pull/2785))
- copy security/ into mutmut's tree ([#2802](https://github.com/monumental-archive/.github/pull/2802))
- update lefthook to 2.3.1 ([#2805](https://github.com/monumental-archive/.github/pull/2805))
- update aqua:rvben/rumdl to 0.3.11 ([#2806](https://github.com/monumental-archive/.github/pull/2806))
- end the two causes of suspicious python mutants ([#2808](https://github.com/monumental-archive/.github/pull/2808))
- end fallible work at a test module's import ([#2811](https://github.com/monumental-archive/.github/pull/2811))
- update hypothesis to ==6.170.29 ([#2812](https://github.com/monumental-archive/.github/pull/2812))
- update jdx/mise to 2026.12.4 ([#2815](https://github.com/monumental-archive/.github/pull/2815))
- turn a nursery rule on only when named ([#2814](https://github.com/monumental-archive/.github/pull/2814))

### Testing

- read the leg coverage_floor.audited is handed ([#2775](https://github.com/monumental-archive/.github/pull/2775))
- read a command's guard from its python ([#2776](https://github.com/monumental-archive/.github/pull/2776))
- count only process starts before a guard ([#2781](https://github.com/monumental-archive/.github/pull/2781))
- sort the typos-to-workflow-yaml files into the two suites ([#2797](https://github.com/monumental-archive/.github/pull/2797))
- sort the archives-to-dco test files into the two suites ([#2800](https://github.com/monumental-archive/.github/pull/2800))
- sort the release and rekor tests into two suites ([#2784](https://github.com/monumental-archive/.github/pull/2784))

### Dependencies

- update monumental-archive-db to d32a32a ([#2760](https://github.com/monumental-archive/.github/pull/2760))

## [1.83.0](https://github.com/monumental-archive/.github/compare/v1.82.2...v1.83.0) - 2026-12-10

### Added

- triage a release commit in the merge queue ([#2748](https://github.com/monumental-archive/.github/pull/2748))
- propose a drifted mise.lock as a pull request ([#2752](https://github.com/monumental-archive/.github/pull/2752))

### Fixed

- update pipx:sqlfluff to 4.6.0 ([#2750](https://github.com/monumental-archive/.github/pull/2750))
- name the preview rules and free the inline raise ([#2753](https://github.com/monumental-archive/.github/pull/2753))
- start the belt as the tree, its launcher at the top ([#2751](https://github.com/monumental-archive/.github/pull/2751))

### Testing

- list beside the planted repository, never its .git ([#2756](https://github.com/monumental-archive/.github/pull/2756))

### Dependencies

- update monumental-archive-db to 6756e3e ([#2749](https://github.com/monumental-archive/.github/pull/2749))

## [1.82.2](https://github.com/monumental-archive/.github/compare/v1.82.1...v1.82.2) - 2026-12-10

### Fixed

- update first-party canon ([#2721](https://github.com/monumental-archive/.github/pull/2721))
- update aqua:astral-sh/uv to 0.13.12 ([#2722](https://github.com/monumental-archive/.github/pull/2722))
- update cargo-semver-checks to v0.52.0 ([#2725](https://github.com/monumental-archive/.github/pull/2725))
- update mutmut to ==3.10.0 ([#2730](https://github.com/monumental-archive/.github/pull/2730))
- update shellcheck to 0.12.0 ([#2731](https://github.com/monumental-archive/.github/pull/2731))
- merge plpgsql branches across databases ([#2733](https://github.com/monumental-archive/.github/pull/2733))
- update aqua:embarkstudios/cargo-deny to 0.22.3 ([#2734](https://github.com/monumental-archive/.github/pull/2734))
- update github:biomejs/biome to 2.6.10 ([#2735](https://github.com/monumental-archive/.github/pull/2735))
- hold vitest to its share, every shard to its times ([#2737](https://github.com/monumental-archive/.github/pull/2737))
- hand a shard its share through the sequencer ([#2738](https://github.com/monumental-archive/.github/pull/2738))
- read vitest's JSON listing for the share ([#2740](https://github.com/monumental-archive/.github/pull/2740))

### Dependencies

- update monumental-archive-db to b28af97 ([#2729](https://github.com/monumental-archive/.github/pull/2729))

## [1.82.1](https://github.com/monumental-archive/.github/compare/v1.82.0...v1.82.1) - 2026-12-08

### Fixed

- see a call behind measured in the gate's tool scan ([#2718](https://github.com/monumental-archive/.github/pull/2718))

## [1.82.0](https://github.com/monumental-archive/.github/compare/v1.81.5...v1.82.0) - 2026-12-08

### Added

- deal each shard by measured time and pin cargo-nextest ([#2693](https://github.com/monumental-archive/.github/pull/2693))
- deal each property runner's share by measured time ([#2699](https://github.com/monumental-archive/.github/pull/2699))
- judge python mutants from one tree, child rows left out ([#2702](https://github.com/monumental-archive/.github/pull/2702))

### Changed

- read LOOKUPS directly, dropping python_runs.finders ([#2643](https://github.com/monumental-archive/.github/pull/2643))

### Fixed

- end go-test-exec in os.execvp, as measured does ([#2642](https://github.com/monumental-archive/.github/pull/2642))
- run the property tests on a worker at every setting ([#2644](https://github.com/monumental-archive/.github/pull/2644))
- drop the same() test helper for pytest's assert (#2602) ([#2648](https://github.com/monumental-archive/.github/pull/2648))
- start cargo and mise by their bare names ([#2647](https://github.com/monumental-archive/.github/pull/2647))
- make the pytest environment a uv project renovate reads ([#2649](https://github.com/monumental-archive/.github/pull/2649))
- update hypothesis to ==6.170.26 ([#2651](https://github.com/monumental-archive/.github/pull/2651))
- update coverage to ==7.18.0 ([#2652](https://github.com/monumental-archive/.github/pull/2652))
- add decoded.load_text and clear slice 4's mutants ([#2653](https://github.com/monumental-archive/.github/pull/2653))
- update hypothesis to ==6.170.27 ([#2654](https://github.com/monumental-archive/.github/pull/2654))
- clear slice 1's mutants and its text and canon reads ([#2657](https://github.com/monumental-archive/.github/pull/2657))
- clear slice 5's mutants and read its text through decoded ([#2659](https://github.com/monumental-archive/.github/pull/2659))
- read load_text with universal newlines ([#2658](https://github.com/monumental-archive/.github/pull/2658))
- clear slice 9's mutants and read text through decoded ([#2660](https://github.com/monumental-archive/.github/pull/2660))
- clear slice 2's mutants and read its text through decoded ([#2662](https://github.com/monumental-archive/.github/pull/2662))
- clear slice 3's mutants and read its text through decoded ([#2663](https://github.com/monumental-archive/.github/pull/2663))
- clear slice 6 mutants, red lock-arch on an unread lock ([#2668](https://github.com/monumental-archive/.github/pull/2668))
- update mutmut to ==3.9.0 ([#2655](https://github.com/monumental-archive/.github/pull/2655))
- clear slice 7's mutants and print ts survivors' tests ([#2670](https://github.com/monumental-archive/.github/pull/2670))
- count a python mutant that times out as killed ([#2673](https://github.com/monumental-archive/.github/pull/2673))
- update monumental-archive/signer to 86819e0 ([#2674](https://github.com/monumental-archive/.github/pull/2674))
- clear slice 8's mutants and read patches by position ([#2669](https://github.com/monumental-archive/.github/pull/2669))
- clear slice 10's release mutants ([#2671](https://github.com/monumental-archive/.github/pull/2671))
- read slice 12's text files through decoded.load_text ([#2661](https://github.com/monumental-archive/.github/pull/2661))
- read slice 11's text files through decoded.load_text ([#2656](https://github.com/monumental-archive/.github/pull/2656))
- read the belt and the canon tree from belt.tree (#2638) ([#2680](https://github.com/monumental-archive/.github/pull/2680))
- read the belt's own files from belt.tree ([#2684](https://github.com/monumental-archive/.github/pull/2684))
- assert the canon link against belt.tree's root (#2685) ([#2686](https://github.com/monumental-archive/.github/pull/2686))
- carry each refusal's finding and delete CLIPPY_EXCLUDE ([#2691](https://github.com/monumental-archive/.github/pull/2691))
- read each test database as one JSON document ([#2692](https://github.com/monumental-archive/.github/pull/2692))
- update typos to 1.53.0 ([#2694](https://github.com/monumental-archive/.github/pull/2694))
- update trivy to 0.77.0 ([#2700](https://github.com/monumental-archive/.github/pull/2700))
- give every belt refusal its words and end red in ended ([#2705](https://github.com/monumental-archive/.github/pull/2705))
- take the deb datasource out of the age floor ([#2712](https://github.com/monumental-archive/.github/pull/2712))
- pin rumdl by its aqua key and drop its renovate rule ([#2713](https://github.com/monumental-archive/.github/pull/2713))
- update aqua:astral-sh/uv to 0.13.11 ([#2714](https://github.com/monumental-archive/.github/pull/2714))
- update shfmt to 3.15.0 ([#2715](https://github.com/monumental-archive/.github/pull/2715))
- mount mise's cargo-auditable in the pgrx build ([#2716](https://github.com/monumental-archive/.github/pull/2716))

### Testing

- mark the git-decoy rows that run the belt's test task ([#2708](https://github.com/monumental-archive/.github/pull/2708))

## [1.81.5](https://github.com/monumental-archive/.github/compare/v1.81.4...v1.81.5) - 2026-12-07

### Changed

- clear queue_head and regression_count for slice 27 ([#2581](https://github.com/monumental-archive/.github/pull/2581))
- clear slice 19 of the one pass over belt python ([#2580](https://github.com/monumental-archive/.github/pull/2580))
- clear slice 30's mutants, spellings and loads ([#2579](https://github.com/monumental-archive/.github/pull/2579))
- read the forge's output as bytes ([#2586](https://github.com/monumental-archive/.github/pull/2586))
- clear slice 15 of the fuzz search modules ([#2587](https://github.com/monumental-archive/.github/pull/2587))
- clear slice 26 of the one pass over belt python ([#2589](https://github.com/monumental-archive/.github/pull/2589))
- clear the slice 28 survivors in the rekor monitor ([#2583](https://github.com/monumental-archive/.github/pull/2583))
- clear the slice 22 survivors of the mutation legs ([#2590](https://github.com/monumental-archive/.github/pull/2590))
- clear the slice 21 survivors and workaround spellings ([#2585](https://github.com/monumental-archive/.github/pull/2585))
- clear slice 25's mutants, spellings and loads ([#2591](https://github.com/monumental-archive/.github/pull/2591))
- clear slice 17 of the one pass over belt python ([#2592](https://github.com/monumental-archive/.github/pull/2592))
- clear slice 23 of the one pass over belt python ([#2596](https://github.com/monumental-archive/.github/pull/2596))
- clear slice 20's survivors, spellings and loads ([#2594](https://github.com/monumental-archive/.github/pull/2594))
- clear slice 16's survivors and ruff workarounds ([#2595](https://github.com/monumental-archive/.github/pull/2595))
- clear the slice 39 survivors in security-release ([#2593](https://github.com/monumental-archive/.github/pull/2593))
- clear slice 29 of the one pass over belt python ([#2598](https://github.com/monumental-archive/.github/pull/2598))
- clear slice 18 of the one pass over belt python ([#2600](https://github.com/monumental-archive/.github/pull/2600))
- clear slice 41 of the one pass over belt python ([#2601](https://github.com/monumental-archive/.github/pull/2601))
- clear slice 37 of the one pass over belt python ([#2604](https://github.com/monumental-archive/.github/pull/2604))
- clear slice 40 of the one pass over belt python ([#2605](https://github.com/monumental-archive/.github/pull/2605))
- clear slice 36 of the one pass over belt python ([#2606](https://github.com/monumental-archive/.github/pull/2606))
- clear slice 47 of the one pass over belt python ([#2609](https://github.com/monumental-archive/.github/pull/2609))
- clear slice 38 of the one pass over belt python ([#2610](https://github.com/monumental-archive/.github/pull/2610))
- clear slice 31, mint_doi, of the one pass ([#2607](https://github.com/monumental-archive/.github/pull/2607))
- clear the slice 32 survivors in the release helpers ([#2608](https://github.com/monumental-archive/.github/pull/2608))
- clear slice 24 of the one pass over belt python ([#2611](https://github.com/monumental-archive/.github/pull/2611))
- clear slice 44 of the scaffold and security modules ([#2614](https://github.com/monumental-archive/.github/pull/2614))
- clear slice 42 of the one pass over belt python ([#2613](https://github.com/monumental-archive/.github/pull/2613))
- clear box p3b of the one pass over belt python ([#2612](https://github.com/monumental-archive/.github/pull/2612))
- clear slice 33 of the one pass over belt python ([#2617](https://github.com/monumental-archive/.github/pull/2617))
- clear box p1's ruff workarounds and loader bytes ([#2615](https://github.com/monumental-archive/.github/pull/2615))
- clear p3a's second pass over belt python ([#2616](https://github.com/monumental-archive/.github/pull/2616))
- clear slice 46 of the one pass over belt python ([#2618](https://github.com/monumental-archive/.github/pull/2618))
- clear slice 48 of the one pass over belt python ([#2619](https://github.com/monumental-archive/.github/pull/2619))
- clear box p2 of the one pass over belt python ([#2620](https://github.com/monumental-archive/.github/pull/2620))
- clear slice 50 of the one pass over belt python ([#2623](https://github.com/monumental-archive/.github/pull/2623))
- clear slice 45 of the one pass over belt python ([#2624](https://github.com/monumental-archive/.github/pull/2624))
- clear box p4b of the one pass over belt python ([#2628](https://github.com/monumental-archive/.github/pull/2628))
- clear box p4a of the one pass over belt python ([#2626](https://github.com/monumental-archive/.github/pull/2626))
- clear slice 51 of the one pass over belt python ([#2630](https://github.com/monumental-archive/.github/pull/2630))
- read each zizmor finding whole in zizmor-signer ([#2631](https://github.com/monumental-archive/.github/pull/2631))
- clear slice 43, the rust helpers, of the one pass ([#2629](https://github.com/monumental-archive/.github/pull/2629))
- start every tool by its bare name, last-1 (#2478) ([#2633](https://github.com/monumental-archive/.github/pull/2633))
- hand the loaders bytes alone, last-2 (#2478) ([#2634](https://github.com/monumental-archive/.github/pull/2634))

### Fixed

- lock file maintenance ([#2603](https://github.com/monumental-archive/.github/pull/2603))
- update monumental-archive/signer to ab6e76f ([#2625](https://github.com/monumental-archive/.github/pull/2625))

### Documentation

- carry #2478's rules in the code standard (#2575) ([#2576](https://github.com/monumental-archive/.github/pull/2576))

### Testing

- clear the slice 49 survivors and take bytes to the loaders ([#2588](https://github.com/monumental-archive/.github/pull/2588))
- clear the slice 34 survivors and take bytes to the loaders ([#2597](https://github.com/monumental-archive/.github/pull/2597))
- clear the slice 35 survivors and drop dead parameters ([#2599](https://github.com/monumental-archive/.github/pull/2599))

### Dependencies

- update monumental-archive-db to 0a408c4 ([#2632](https://github.com/monumental-archive/.github/pull/2632))

## [1.81.4](https://github.com/monumental-archive/.github/compare/v1.81.3...v1.81.4) - 2026-12-06

### Fixed

- turn off noMisleadingReturnType ([#2571](https://github.com/monumental-archive/.github/pull/2571))
- update monumental-archive/signer to 2547a78 ([#2573](https://github.com/monumental-archive/.github/pull/2573))
- update rumdl to 0.3.10 ([#2574](https://github.com/monumental-archive/.github/pull/2574))

### Dependencies

- update monumental-archive-db to 7c08251 ([#2568](https://github.com/monumental-archive/.github/pull/2568))

## [1.81.3](https://github.com/monumental-archive/.github/compare/v1.81.2...v1.81.3) - 2026-12-06

### Fixed

- turn off useEarlyContinue ([#2565](https://github.com/monumental-archive/.github/pull/2565))

## [1.81.2](https://github.com/monumental-archive/.github/compare/v1.81.1...v1.81.2) - 2026-12-06

### Fixed

- leave the mise ceiling to .miserc.toml in the org hooks ([#2557](https://github.com/monumental-archive/.github/pull/2557))
- update first-party canon ([#2560](https://github.com/monumental-archive/.github/pull/2560))
- update monumental-archive/signer to e1fe226 ([#2561](https://github.com/monumental-archive/.github/pull/2561))
- turn off four nursery rules and set declaration style ([#2563](https://github.com/monumental-archive/.github/pull/2563))

### Documentation

- point a new repository's CLAUDE.md at the code standard ([#2556](https://github.com/monumental-archive/.github/pull/2556))

### Dependencies

- update monumental-archive-db to f650160 ([#2559](https://github.com/monumental-archive/.github/pull/2559))

## [1.81.1](https://github.com/monumental-archive/.github/compare/v1.81.0...v1.81.1) - 2026-12-06

### Changed

- read a group the pattern guarantees as a plain str (#2431) ([#2438](https://github.com/monumental-archive/.github/pull/2438))
- read slice 4's held sites in their plainest form ([#2435](https://github.com/monumental-archive/.github/pull/2435))
- read a floor's leg record one way ([#2450](https://github.com/monumental-archive/.github/pull/2450))
- drop the quieted-rule spellings from release tests ([#2474](https://github.com/monumental-archive/.github/pull/2474))
- drop no-op tool lookups and defaults, slices 1-8 ([#2479](https://github.com/monumental-archive/.github/pull/2479))
- drop no-op lookups, checks and encodings, slices 6-12 ([#2477](https://github.com/monumental-archive/.github/pull/2477))
- drop the lint workarounds from embedded_shell ([#2480](https://github.com/monumental-archive/.github/pull/2480))
- drop the ruff workarounds from the slice 11 files ([#2482](https://github.com/monumental-archive/.github/pull/2482))
- hand fuzz_measure.go the module the target carries ([#2483](https://github.com/monumental-archive/.github/pull/2483))
- give each biome fact one typed reader ([#2472](https://github.com/monumental-archive/.github/pull/2472))
- read the workspace once and hand the surface as crates ([#2481](https://github.com/monumental-archive/.github/pull/2481))
- call belt functions in place of rust_task.call ([#2485](https://github.com/monumental-archive/.github/pull/2485))

### Fixed

- test numbers with isdecimal, never isdigit ([#2425](https://github.com/monumental-archive/.github/pull/2425))
- leave a mutation pragma out of a line's width ([#2429](https://github.com/monumental-archive/.github/pull/2429))
- turn off four ruff rules that ask for no-op code ([#2467](https://github.com/monumental-archive/.github/pull/2467))
- give every tree its own mise ceiling in .miserc.toml ([#2470](https://github.com/monumental-archive/.github/pull/2470))
- leave secret scanning to gitleaks, biome's nosecrets off ([#2468](https://github.com/monumental-archive/.github/pull/2468))
- read whole shell words and path parts in embedded_shell ([#2469](https://github.com/monumental-archive/.github/pull/2469))
- judge only a queue entry's own subjects, never a bot's ([#2471](https://github.com/monumental-archive/.github/pull/2471))
- read a pull request body's lone CR as stele does ([#2457](https://github.com/monumental-archive/.github/pull/2457))
- raise one git error from tracked() and report it once ([#2473](https://github.com/monumental-archive/.github/pull/2473))
- update rumdl to 0.3.9 ([#2488](https://github.com/monumental-archive/.github/pull/2488))
- scope the node override to the files tsc lists ([#2493](https://github.com/monumental-archive/.github/pull/2493))
- pin typescript from the repository that releases it ([#2495](https://github.com/monumental-archive/.github/pull/2495))
- pin biome through github with its tag prefix ([#2494](https://github.com/monumental-archive/.github/pull/2494))
- update github:biomejs/biome to 2.6.9 ([#2497](https://github.com/monumental-archive/.github/pull/2497))
- run every lint:shell check before returning red ([#2503](https://github.com/monumental-archive/.github/pull/2503))
- say every rust suppression finding in one run ([#2504](https://github.com/monumental-archive/.github/pull/2504))
- run both of lint:python's checks before going red ([#2505](https://github.com/monumental-archive/.github/pull/2505))
- judge files past an unreadable one in lint:actions-allowed ([#2506](https://github.com/monumental-archive/.github/pull/2506))
- judge every repository in audit:drafts, name every missing input ([#2507](https://github.com/monumental-archive/.github/pull/2507))
- name every adoption red when a member cannot be read ([#2508](https://github.com/monumental-archive/.github/pull/2508))
- judge both biome domain tables in one run ([#2509](https://github.com/monumental-archive/.github/pull/2509))
- say every audit:badges finding before going red ([#2510](https://github.com/monumental-archive/.github/pull/2510))
- judge every biome file past one that is not utf-8 ([#2511](https://github.com/monumental-archive/.github/pull/2511))
- say a missing input and a missing owner in one run ([#2513](https://github.com/monumental-archive/.github/pull/2513))
- name a non-merge head and a missing cargo in one run ([#2514](https://github.com/monumental-archive/.github/pull/2514))
- name a missing docs/ and an unreached org in one run ([#2512](https://github.com/monumental-archive/.github/pull/2512))
- say every biome-rules finding before going red ([#2515](https://github.com/monumental-archive/.github/pull/2515))
- say a refused floor and a bad input in one coverage run ([#2517](https://github.com/monumental-archive/.github/pull/2517))
- name a bad gate-tools table and belt config in one run ([#2518](https://github.com/monumental-archive/.github/pull/2518))
- say every missing audit:deny input before going red ([#2519](https://github.com/monumental-archive/.github/pull/2519))
- give every fixer one exit contract and one turn at the tree ([#2516](https://github.com/monumental-archive/.github/pull/2516))
- check a root's policy past a refused advisory ignore ([#2520](https://github.com/monumental-archive/.github/pull/2520))
- ask every lock-arch release past one that does not read ([#2521](https://github.com/monumental-archive/.github/pull/2521))
- judge every workflow past one that cannot be read ([#2523](https://github.com/monumental-archive/.github/pull/2523))
- judge every lock past one mise lock cannot regenerate ([#2522](https://github.com/monumental-archive/.github/pull/2522))
- say every lint:msrv input and red group in one run ([#2524](https://github.com/monumental-archive/.github/pull/2524))
- say every mutmut refusal and a missing pytest in one run ([#2526](https://github.com/monumental-archive/.github/pull/2526))
- let each caller say a derivation's refusal ([#2527](https://github.com/monumental-archive/.github/pull/2527))
- name every untidy go module in one lint:go-tidy run ([#2528](https://github.com/monumental-archive/.github/pull/2528))
- give run: block formatting its own fixer ([#2529](https://github.com/monumental-archive/.github/pull/2529))
- name every red go module and missing input in one run ([#2530](https://github.com/monumental-archive/.github/pull/2530))
- say every plan-producers input that does not read ([#2531](https://github.com/monumental-archive/.github/pull/2531))
- name a survivor past a refused mutation shard ([#2532](https://github.com/monumental-archive/.github/pull/2532))
- say every unusable pg-schema input before red ([#2533](https://github.com/monumental-archive/.github/pull/2533))
- say every org-pins finding in one run ([#2534](https://github.com/monumental-archive/.github/pull/2534))
- name a bad plan trailer and a parentless head in one run ([#2535](https://github.com/monumental-archive/.github/pull/2535))
- say every typescript mutants refusal before one red ([#2536](https://github.com/monumental-archive/.github/pull/2536))
- judge both stubs and the changelog past an unreadable stub ([#2537](https://github.com/monumental-archive/.github/pull/2537))
- name every template audit:template-pins cannot read ([#2539](https://github.com/monumental-archive/.github/pull/2539))
- say every rust-properties finding before going red ([#2540](https://github.com/monumental-archive/.github/pull/2540))
- say every toml check before lint:toml goes red ([#2541](https://github.com/monumental-archive/.github/pull/2541))
- compare the spec page past missing requirement mappings ([#2542](https://github.com/monumental-archive/.github/pull/2542))
- name an unreadable config and lock in one run ([#2543](https://github.com/monumental-archive/.github/pull/2543))
- say every signer-pin finding in one red run ([#2544](https://github.com/monumental-archive/.github/pull/2544))
- name every missing security-config input in one run ([#2538](https://github.com/monumental-archive/.github/pull/2538))
- judge every workspace past an unreadable root manifest ([#2545](https://github.com/monumental-archive/.github/pull/2545))
- say every unreadable signer-surface input in one run ([#2546](https://github.com/monumental-archive/.github/pull/2546))
- say every lint:types finding and check every project ([#2547](https://github.com/monumental-archive/.github/pull/2547))
- say a broken tsconfig level and a broken config in one run ([#2548](https://github.com/monumental-archive/.github/pull/2548))
- say a bad keyword-columns value past a red sql derivation ([#2549](https://github.com/monumental-archive/.github/pull/2549))
- judge every file past one the shell lints cannot read ([#2550](https://github.com/monumental-archive/.github/pull/2550))
- say every lint:biome refusal before going red ([#2552](https://github.com/monumental-archive/.github/pull/2552))
- say every lint:rust finding a run can make ([#2551](https://github.com/monumental-archive/.github/pull/2551))
- judge every go module in one audit:go-vulns run ([#2553](https://github.com/monumental-archive/.github/pull/2553))
- say a stray shield beside a drift or refusal in lint:badges ([#2554](https://github.com/monumental-archive/.github/pull/2554))
- say every badge derivation refusal before one red ([#2555](https://github.com/monumental-archive/.github/pull/2555))

### Documentation

- write the reviewer test into the testing standard (#2478) ([#2484](https://github.com/monumental-archive/.github/pull/2484))
- state the org's code standard in CONTRIBUTING.md (#2486) ([#2487](https://github.com/monumental-archive/.github/pull/2487))
- add four rules to the code standard (#2486) ([#2489](https://github.com/monumental-archive/.github/pull/2489))
- place the eslint task with the repository that runs it ([#2502](https://github.com/monumental-archive/.github/pull/2502))

### Testing

- pass the matrix request after -- as its callers do ([#2424](https://github.com/monumental-archive/.github/pull/2424))
- kill the slice 4 survivors of the python leg ([#2427](https://github.com/monumental-archive/.github/pull/2427))
- kill the slice 2 survivors of the python leg ([#2430](https://github.com/monumental-archive/.github/pull/2430))
- kill the slice 1 survivors of the python leg ([#2432](https://github.com/monumental-archive/.github/pull/2432))
- kill the slice 7 survivors of the python leg ([#2437](https://github.com/monumental-archive/.github/pull/2437))
- record slice 1's four format-held equivalents ([#2440](https://github.com/monumental-archive/.github/pull/2440))
- add the flushed fixture that tells a flushed print apart ([#2442](https://github.com/monumental-archive/.github/pull/2442))
- kill the slice 8 survivors of the python leg ([#2443](https://github.com/monumental-archive/.github/pull/2443))
- pragma slice 7's equivalents the formatter would have moved ([#2445](https://github.com/monumental-archive/.github/pull/2445))
- clear the slice 9 survivors of the python leg ([#2446](https://github.com/monumental-archive/.github/pull/2446))
- record slice 2's pragmas and kill its flush mutants ([#2434](https://github.com/monumental-archive/.github/pull/2434))
- kill the slice 6 survivors of the python leg ([#2449](https://github.com/monumental-archive/.github/pull/2449))
- kill the slice 5 survivors of the python leg ([#2447](https://github.com/monumental-archive/.github/pull/2447))
- kill the slice 3 survivors of the python leg ([#2441](https://github.com/monumental-archive/.github/pull/2441))
- clear the slice 10 survivors of the python leg ([#2452](https://github.com/monumental-archive/.github/pull/2452))
- clear the slice 13 survivors of the python leg ([#2464](https://github.com/monumental-archive/.github/pull/2464))
- key the gate-tools caches by the belt they read ([#2461](https://github.com/monumental-archive/.github/pull/2461))
- clear the slice 12 survivors of the python leg (#1872) ([#2458](https://github.com/monumental-archive/.github/pull/2458))
- clear the slice 11 survivors of the python leg (#1872) ([#2466](https://github.com/monumental-archive/.github/pull/2466))
- clear the slice 14 survivors of the python leg ([#2475](https://github.com/monumental-archive/.github/pull/2475))
- drop check=False and utf-8 from no-slice tests, part D ([#2476](https://github.com/monumental-archive/.github/pull/2476))

## [1.81.0](https://github.com/monumental-archive/.github/compare/v1.80.1...v1.81.0) - 2026-12-05

### Added

- refuse the escapes sqlfluff, hadolint and trivy read ([#2418](https://github.com/monumental-archive/.github/pull/2418))

### Changed

- remove lint:belt-current now that mise refuses itself ([#2420](https://github.com/monumental-archive/.github/pull/2420))

### Fixed

- let a python mutation shard hold no mutant ([#2408](https://github.com/monumental-archive/.github/pull/2408))
- say a row's task once; one report dir per vitest task ([#2412](https://github.com/monumental-archive/.github/pull/2412))
- name the package's tree once and assert against that name ([#2410](https://github.com/monumental-archive/.github/pull/2410))
- state the gate's mise as the belt's min_version ([#2416](https://github.com/monumental-archive/.github/pull/2416))

### Documentation

- say what sql the canon tracks and lints ([#2421](https://github.com/monumental-archive/.github/pull/2421))

### Dependencies

- update monumental-archive-db to ac040ab ([#2409](https://github.com/monumental-archive/.github/pull/2409))

## [1.80.1](https://github.com/monumental-archive/.github/compare/v1.80.0...v1.80.1) - 2026-12-05

### Fixed

- update first-party canon ([#2399](https://github.com/monumental-archive/.github/pull/2399))
- give every belt pytest run the belt's config and tree ([#2402](https://github.com/monumental-archive/.github/pull/2402))
- start the level run from each shared workflow (#2397) ([#2403](https://github.com/monumental-archive/.github/pull/2403))

### Dependencies

- update monumental-archive-db to 9ae95a9 ([#2398](https://github.com/monumental-archive/.github/pull/2398))

## [1.80.0](https://github.com/monumental-archive/.github/compare/v1.79.2...v1.80.0) - 2026-12-04

### Added

- red a zizmor ignore that suppresses nothing ([#2382](https://github.com/monumental-archive/.github/pull/2382))

### Changed

- move audit:attestations into belt canon-assert ([#2254](https://github.com/monumental-archive/.github/pull/2254))
- move the release pr writers into the belt ([#2258](https://github.com/monumental-archive/.github/pull/2258))
- move audit:biome-rules into belt biome-rules ([#2260](https://github.com/monumental-archive/.github/pull/2260))
- move the rust api judges into the belt ([#2261](https://github.com/monumental-archive/.github/pull/2261))
- move audit:blast-radius onto belt canon-assert ([#2262](https://github.com/monumental-archive/.github/pull/2262))
- move the action selection and its lints into the belt ([#2270](https://github.com/monumental-archive/.github/pull/2270))
- move measured and its family into the belt package ([#2271](https://github.com/monumental-archive/.github/pull/2271))
- move tag-release into the belt ([#2269](https://github.com/monumental-archive/.github/pull/2269))
- move the lint:dco body into the belt package ([#2253](https://github.com/monumental-archive/.github/pull/2253))
- move lint:tracks and tracks.sh into belt tracks ([#2275](https://github.com/monumental-archive/.github/pull/2275))
- move audit:caller-permissions onto belt canon-assert ([#2268](https://github.com/monumental-archive/.github/pull/2268))
- move the deny checks and roots reader into the belt ([#2274](https://github.com/monumental-archive/.github/pull/2274))
- move vex-decisions into belt vex-decisions ([#2277](https://github.com/monumental-archive/.github/pull/2277))
- move levels-publish into the belt ([#2276](https://github.com/monumental-archive/.github/pull/2276))
- move the fuzz search into the belt ([#2278](https://github.com/monumental-archive/.github/pull/2278))
- move the lint:gate-surface body into the belt package ([#2257](https://github.com/monumental-archive/.github/pull/2257))
- move citation.sh into belt citation ([#2286](https://github.com/monumental-archive/.github/pull/2286))
- move generate-pgrx-upgrade into the belt ([#2285](https://github.com/monumental-archive/.github/pull/2285))
- move the lint:exec-bits body into the belt package ([#2255](https://github.com/monumental-archive/.github/pull/2255))
- move mutation-totals.sh into belt mutation-totals ([#2289](https://github.com/monumental-archive/.github/pull/2289))
- move lint:belt-current into belt belt-current ([#2288](https://github.com/monumental-archive/.github/pull/2288))
- move lint:scaffold-assembly into the belt ([#2290](https://github.com/monumental-archive/.github/pull/2290))
- move pg-upgrade-path into the belt ([#2297](https://github.com/monumental-archive/.github/pull/2297))
- move audit:mutants' body into belt mutants ([#2294](https://github.com/monumental-archive/.github/pull/2294))
- move the lint:go and fix:go bodies into the belt package ([#2259](https://github.com/monumental-archive/.github/pull/2259))
- move pg-snapshots, lint:sql and fix:sql into the belt ([#2283](https://github.com/monumental-archive/.github/pull/2283))
- move the biome and tsconfig shell into the belt ([#2300](https://github.com/monumental-archive/.github/pull/2300))
- move lint:from-digests and its FROM reader into belt ([#2292](https://github.com/monumental-archive/.github/pull/2292))
- move the lint:go-fuzz-seeds body into the belt package ([#2266](https://github.com/monumental-archive/.github/pull/2266))
- move pgrx-env.sh into the belt package ([#2273](https://github.com/monumental-archive/.github/pull/2273))
- move pgrx-plan.sh into belt pgrx-plan ([#2293](https://github.com/monumental-archive/.github/pull/2293))
- move pgrx-image-proof.sh into belt pgrx-images prove ([#2296](https://github.com/monumental-archive/.github/pull/2296))
- move mutants-typescript into the belt ([#2299](https://github.com/monumental-archive/.github/pull/2299))
- move python-types.sh into belt python-types ([#2301](https://github.com/monumental-archive/.github/pull/2301))
- move committed.sh and lint:commits into belt commits ([#2291](https://github.com/monumental-archive/.github/pull/2291))
- move the clippy ladder into the belt package ([#2303](https://github.com/monumental-archive/.github/pull/2303))
- move lint:vendored into the belt package ([#2305](https://github.com/monumental-archive/.github/pull/2305))
- move the go mutation leg into the belt package ([#2298](https://github.com/monumental-archive/.github/pull/2298))
- move the go-tidy bodies into the belt package ([#2304](https://github.com/monumental-archive/.github/pull/2304))
- move propose-fuzz-corpus into the belt ([#2308](https://github.com/monumental-archive/.github/pull/2308))
- move prepare-release into the belt package ([#2309](https://github.com/monumental-archive/.github/pull/2309))
- move identity.sh and audit-badges.sh into the belt ([#2287](https://github.com/monumental-archive/.github/pull/2287))
- move the repository baseline into belt ([#2311](https://github.com/monumental-archive/.github/pull/2311))
- run source-attest's emit step inline, drop chain.sh ([#2306](https://github.com/monumental-archive/.github/pull/2306))
- run the coverage clean in process under once ([#2312](https://github.com/monumental-archive/.github/pull/2312))
- move the rust mutation leg into the belt package ([#2315](https://github.com/monumental-archive/.github/pull/2315))
- move lint:fuzz-build onto belt fuzz-corpus ([#2307](https://github.com/monumental-archive/.github/pull/2307))
- move own-audits.sh and the audit body into the belt ([#2317](https://github.com/monumental-archive/.github/pull/2317))
- move roster-reconcile and audit:org-pins into the belt ([#2320](https://github.com/monumental-archive/.github/pull/2320))
- move pgrx-test.sh into belt pgrx-test ([#2316](https://github.com/monumental-archive/.github/pull/2316))
- move the security-release decision into the belt ([#2322](https://github.com/monumental-archive/.github/pull/2322))
- move audit:adoption's walk into the belt package ([#2323](https://github.com/monumental-archive/.github/pull/2323))
- move coverage-adopt.sh into belt coverage-adopt ([#2324](https://github.com/monumental-archive/.github/pull/2324))
- move the audit:go-vulns body into the belt ([#2328](https://github.com/monumental-archive/.github/pull/2328))
- move derive-badges.sh and lint:badges into the belt ([#2318](https://github.com/monumental-archive/.github/pull/2318))
- move audit:signer-surface into the belt ([#2330](https://github.com/monumental-archive/.github/pull/2330))
- move lint:release-phases into the belt package ([#2329](https://github.com/monumental-archive/.github/pull/2329))
- move pg-schema.sh into belt pg-schema ([#2314](https://github.com/monumental-archive/.github/pull/2314))
- move derive-coverage-floor.sh into the belt (#2191) ([#2333](https://github.com/monumental-archive/.github/pull/2333))
- move coverage-go-branches.sh into belt coverage-go-branches ([#2331](https://github.com/monumental-archive/.github/pull/2331))
- move python-properties.sh into belt python-properties ([#2334](https://github.com/monumental-archive/.github/pull/2334))
- move lint:bestpractices into the belt package ([#2338](https://github.com/monumental-archive/.github/pull/2338))
- delete audit:canon-pins, keep its judgment for org-pins ([#2327](https://github.com/monumental-archive/.github/pull/2327))
- move typescript-properties.sh into the belt ([#2337](https://github.com/monumental-archive/.github/pull/2337))
- move record-draft and audit:drafts into the belt ([#2325](https://github.com/monumental-archive/.github/pull/2325))
- move audit:lock-arch into the belt package ([#2342](https://github.com/monumental-archive/.github/pull/2342))
- move audit:spec-drift into belt spec-drift ([#2343](https://github.com/monumental-archive/.github/pull/2343))
- move crates-io-members.sh into belt crates_io_members ([#2344](https://github.com/monumental-archive/.github/pull/2344))
- move unpack-go-legs.sh into belt unpack-go-legs ([#2345](https://github.com/monumental-archive/.github/pull/2345))
- move rust-build.sh into belt rust-build ([#2346](https://github.com/monumental-archive/.github/pull/2346))
- move rust-properties.sh into belt rust-properties ([#2348](https://github.com/monumental-archive/.github/pull/2348))
- move the two inventory steps into the belt package ([#2349](https://github.com/monumental-archive/.github/pull/2349))
- move derive-facts and derive-vex into belt derive-release ([#2351](https://github.com/monumental-archive/.github/pull/2351))
- move lint:biome-domains into belt biome-domains ([#2350](https://github.com/monumental-archive/.github/pull/2350))
- move audit:lock-idempotent into the belt package ([#2341](https://github.com/monumental-archive/.github/pull/2341))
- move the security-config preconditions into the belt ([#2353](https://github.com/monumental-archive/.github/pull/2353))
- cull audit:source-vsa's checks that stele already makes ([#2352](https://github.com/monumental-archive/.github/pull/2352))
- move lint:release-planned into belt release-planned ([#2357](https://github.com/monumental-archive/.github/pull/2357))
- move lint:release-stub into the belt package ([#2339](https://github.com/monumental-archive/.github/pull/2339))
- move audit:release-tags onto belt canon-assert ([#2355](https://github.com/monumental-archive/.github/pull/2355))
- move lint:tsc-flags into belt tsc-flags ([#2356](https://github.com/monumental-archive/.github/pull/2356))
- move lint:policy-load's body into belt policy-load ([#2354](https://github.com/monumental-archive/.github/pull/2354))
- move lint:toolbelt-lock into belt toolbelt-lock ([#2358](https://github.com/monumental-archive/.github/pull/2358))
- move coverage-measure.sh into belt coverage-measure ([#2335](https://github.com/monumental-archive/.github/pull/2335))
- let yamllint drop the lockfiles lint:yaml skips ([#2361](https://github.com/monumental-archive/.github/pull/2361))
- move lint:toml into belt toml-lint ([#2364](https://github.com/monumental-archive/.github/pull/2364))
- start the belt from ORG_CANON_DIR in workflows ([#2362](https://github.com/monumental-archive/.github/pull/2362))
- move lint:shell and fix:shell into belt shell ([#2366](https://github.com/monumental-archive/.github/pull/2366))
- read only stele's exit status in tag-release ([#2373](https://github.com/monumental-archive/.github/pull/2373))
- drop standing-issue states nothing reaches ([#2376](https://github.com/monumental-archive/.github/pull/2376))
- state the canon's belt unconditionally ([#2380](https://github.com/monumental-archive/.github/pull/2380))
- unpack every belt archive through belt.archives ([#2383](https://github.com/monumental-archive/.github/pull/2383))
- read a go binary's build info through one json reader ([#2388](https://github.com/monumental-archive/.github/pull/2388))
- ask mise about tasks through one query ([#2387](https://github.com/monumental-archive/.github/pull/2387))
- delete lint:source-attest and its fixtures ([#2390](https://github.com/monumental-archive/.github/pull/2390))
- select every shared file kind from one registry ([#2394](https://github.com/monumental-archive/.github/pull/2394))

### Fixed

- update jdx/mise to 2026.12.2 ([#2263](https://github.com/monumental-archive/.github/pull/2263))
- update jdx/mise-action to v5.5.0 ([#2265](https://github.com/monumental-archive/.github/pull/2265))
- update postgres to ce81150 ([#2282](https://github.com/monumental-archive/.github/pull/2282))
- update postgres to 868b5ee ([#2281](https://github.com/monumental-archive/.github/pull/2281))
- make a stale task-shell debt entry a notice ([#2336](https://github.com/monumental-archive/.github/pull/2336))
- update aqua:embarkstudios/cargo-deny to 0.22.2 ([#2363](https://github.com/monumental-archive/.github/pull/2363))
- list each unexplained draft on its own detail line ([#2372](https://github.com/monumental-archive/.github/pull/2372))
- drop sqlfluff's deprecated --force from fix:sql ([#2375](https://github.com/monumental-archive/.github/pull/2375))
- say an unmeasured canon pin age as its own finding ([#2378](https://github.com/monumental-archive/.github/pull/2378))
- end measured and go-test-exec in os.execve, s606 off ([#2377](https://github.com/monumental-archive/.github/pull/2377))
- cache belt_imports, shard canon tests on eight (#2384) ([#2385](https://github.com/monumental-archive/.github/pull/2385))
- resolve source-attest's tools in the steps that run them ([#2381](https://github.com/monumental-archive/.github/pull/2381))
- make a belt command that wrote a finding exit 1 ([#2386](https://github.com/monumental-archive/.github/pull/2386))
- start the level workflow from the publish caller's last job ([#2374](https://github.com/monumental-archive/.github/pull/2374))
- report a stray shield at its readme line ([#2379](https://github.com/monumental-archive/.github/pull/2379))
- judge go list failures before the go fuzz skip ([#2389](https://github.com/monumental-archive/.github/pull/2389))
- inline BASH_ENV functions in the gate-tools table ([#2393](https://github.com/monumental-archive/.github/pull/2393))
- refuse every shellcheck disable directive ([#2392](https://github.com/monumental-archive/.github/pull/2392))
- delete the task-shell debt file, restore the stale red ([#2395](https://github.com/monumental-archive/.github/pull/2395))
- update rumdl to 0.3.8 ([#2396](https://github.com/monumental-archive/.github/pull/2396))

### Documentation

- name the three places shell stays ([#2267](https://github.com/monumental-archive/.github/pull/2267))
- name the draft filter that finds the previous release ([#2371](https://github.com/monumental-archive/.github/pull/2371))

### Dependencies

- update monumental-archive-db to b800d24 ([#2251](https://github.com/monumental-archive/.github/pull/2251))
- update monumental-archive-db to ff3a1df ([#2302](https://github.com/monumental-archive/.github/pull/2302))

## [1.79.2](https://github.com/monumental-archive/.github/compare/v1.79.1...v1.79.2) - 2026-12-03

### Changed

- make the belt's python one package ([#2185](https://github.com/monumental-archive/.github/pull/2185))
- delete four lints that guard nothing ([#2241](https://github.com/monumental-archive/.github/pull/2241))
- move task shell into file tasks ([#2250](https://github.com/monumental-archive/.github/pull/2250))

### Fixed

- update monumental-archive/signer to 2d429c2 ([#2194](https://github.com/monumental-archive/.github/pull/2194))
- update jdx/mise to 2026.11.12 ([#2196](https://github.com/monumental-archive/.github/pull/2196))
- update jdx/mise-action to v5.3.0 ([#2198](https://github.com/monumental-archive/.github/pull/2198))
- update zizmor to 1.33.0 ([#2201](https://github.com/monumental-archive/.github/pull/2201))
- update zizmor to 1.33.1 ([#2202](https://github.com/monumental-archive/.github/pull/2202))
- lock file maintenance ([#2203](https://github.com/monumental-archive/.github/pull/2203))
- update jdx/mise to 2026.11.13 ([#2207](https://github.com/monumental-archive/.github/pull/2207))
- update postgres to 0cb9256 ([#2208](https://github.com/monumental-archive/.github/pull/2208))
- update postgres to 1eff563 ([#2209](https://github.com/monumental-archive/.github/pull/2209))
- update postgres to e742a26 ([#2211](https://github.com/monumental-archive/.github/pull/2211))
- update postgres to cd0e951 ([#2210](https://github.com/monumental-archive/.github/pull/2210))
- update postgres to f8b8264 ([#2213](https://github.com/monumental-archive/.github/pull/2213))
- update aqua:astral-sh/uv to 0.13.10 ([#2214](https://github.com/monumental-archive/.github/pull/2214))
- update aqua:embarkstudios/cargo-deny to 0.22.1 ([#2215](https://github.com/monumental-archive/.github/pull/2215))
- update aqua:sigstore/cosign to 3.1.5 ([#2216](https://github.com/monumental-archive/.github/pull/2216))
- update github/codeql-action to v4.39.5 ([#2217](https://github.com/monumental-archive/.github/pull/2217))
- update lefthook to 2.2.3 ([#2219](https://github.com/monumental-archive/.github/pull/2219))
- update jdx/mise to 2026.11.14 ([#2218](https://github.com/monumental-archive/.github/pull/2218))
- update rumdl to 0.3.6 ([#2220](https://github.com/monumental-archive/.github/pull/2220))
- update aqua:sigstore/cosign to 3.1.6 ([#2221](https://github.com/monumental-archive/.github/pull/2221))
- make the red-check step a canon action ([#2226](https://github.com/monumental-archive/.github/pull/2226))
- update lefthook to 2.2.4 ([#2228](https://github.com/monumental-archive/.github/pull/2228))
- update postgres to 64c8b0d ([#2233](https://github.com/monumental-archive/.github/pull/2233))
- update postgres to 4ea94de ([#2232](https://github.com/monumental-archive/.github/pull/2232))
- record dependabot reachability in both security records (#2222) ([#2239](https://github.com/monumental-archive/.github/pull/2239))
- update rumdl to 0.3.7 ([#2240](https://github.com/monumental-archive/.github/pull/2240))
- delete lint:subject-budget, which guards nothing ([#2242](https://github.com/monumental-archive/.github/pull/2242))
- judge both security shapes as live enforced configurations (#2223) ([#2243](https://github.com/monumental-archive/.github/pull/2243))
- state the belt's path from each carrier ([#2244](https://github.com/monumental-archive/.github/pull/2244))
- count shards from 1 and ask git for the tree ([#2225](https://github.com/monumental-archive/.github/pull/2225))
- check each python environment on its own interpreter ([#2246](https://github.com/monumental-archive/.github/pull/2246))
- update postgres to 97fb533 ([#2247](https://github.com/monumental-archive/.github/pull/2247))
- run the canon's python mutation leg on sixteen shards (#2248) ([#2249](https://github.com/monumental-archive/.github/pull/2249))

### Documentation

- list the hypofuzz watch with the others ([#2184](https://github.com/monumental-archive/.github/pull/2184))
- make idiomatic code the written default ([#2188](https://github.com/monumental-archive/.github/pull/2188))
- say the canon is the org's own plumbing (#2230) ([#2231](https://github.com/monumental-archive/.github/pull/2231))

### Dependencies

- update monumental-archive-db to fb14ff4 ([#2183](https://github.com/monumental-archive/.github/pull/2183))
- update monumental-archive-db to 37257a5 ([#2193](https://github.com/monumental-archive/.github/pull/2193))
- update monumental-archive-db to 8ccfd9c ([#2212](https://github.com/monumental-archive/.github/pull/2212))
- update monumental-archive-db to 5ee5cdf ([#2227](https://github.com/monumental-archive/.github/pull/2227))

## [1.79.1](https://github.com/monumental-archive/.github/compare/v1.79.0...v1.79.1) - 2026-11-28

### Fixed

- carry each row artifact's name inside it ([#2179](https://github.com/monumental-archive/.github/pull/2179))

## [1.79.0](https://github.com/monumental-archive/.github/compare/v1.78.6...v1.79.0) - 2026-11-27

### Added

- carry the kind: labels in the repo baseline ([#2155](https://github.com/monumental-archive/.github/pull/2155))
- split and shard each repository's suites itself ([#2175](https://github.com/monumental-archive/.github/pull/2175))

### Fixed

- update pipx:hypothesis to 6.170.16 ([#2147](https://github.com/monumental-archive/.github/pull/2147))
- update monumental-archive/signer to fa0f874 ([#2149](https://github.com/monumental-archive/.github/pull/2149))
- update monumental-archive/signer to 44a462f ([#2150](https://github.com/monumental-archive/.github/pull/2150))
- update github/codeql-action to v4.39.4 ([#2151](https://github.com/monumental-archive/.github/pull/2151))
- update pipx:hypothesis to 6.170.17 ([#2152](https://github.com/monumental-archive/.github/pull/2152))
- offer the merge queue by plan, not visibility ([#2156](https://github.com/monumental-archive/.github/pull/2156))
- update aqua:taiki-e/cargo-llvm-cov to 0.9.2 ([#2157](https://github.com/monumental-archive/.github/pull/2157))
- update jdx/mise to 2026.11.11 ([#2158](https://github.com/monumental-archive/.github/pull/2158))
- update pipx:coverage to 7.17.4 ([#2159](https://github.com/monumental-archive/.github/pull/2159))
- never limit lock maintenance or the canon bump ([#2164](https://github.com/monumental-archive/.github/pull/2164))
- name the installed version in a lock-file bump ([#2167](https://github.com/monumental-archive/.github/pull/2167))
- give typescript properties no per-test time limit ([#2166](https://github.com/monumental-archive/.github/pull/2166))
- lint sql files of every size ([#2165](https://github.com/monumental-archive/.github/pull/2165))
- shard the typescript leg by file ([#2168](https://github.com/monumental-archive/.github/pull/2168))
- ask best practices entries past the shared cache ([#2170](https://github.com/monumental-archive/.github/pull/2170))
- give first-party images the zero age ([#2173](https://github.com/monumental-archive/.github/pull/2173))
- hold each coverage leg to a floor of its own ([#2171](https://github.com/monumental-archive/.github/pull/2171))
- merge the PL/pgSQL leg over every test database ([#2174](https://github.com/monumental-archive/.github/pull/2174))

## [1.78.6](https://github.com/monumental-archive/.github/compare/v1.78.5...v1.78.6) - 2026-11-26

### Fixed

- refuse a file-wide or range biome ignore ([#2138](https://github.com/monumental-archive/.github/pull/2138))

## [1.78.5](https://github.com/monumental-archive/.github/compare/v1.78.4...v1.78.5) - 2026-11-26

### Fixed

- update monumental-archive/signer to ebb82cb ([#2101](https://github.com/monumental-archive/.github/pull/2101))
- update dependency-review-action to v5.0.1 ([#2102](https://github.com/monumental-archive/.github/pull/2102))
- update jdx/mise to 2026.11.10 ([#2108](https://github.com/monumental-archive/.github/pull/2108))
- update jdx/mise-action to v5.2.10 ([#2109](https://github.com/monumental-archive/.github/pull/2109))
- update create-github-app-token to v3.4.0 ([#2111](https://github.com/monumental-archive/.github/pull/2111))
- update monumental-archive/signer to cf4638e ([#2112](https://github.com/monumental-archive/.github/pull/2112))
- update ossf/scorecard-action to v2.6.0 ([#2113](https://github.com/monumental-archive/.github/pull/2113))
- update rumdl to 0.3.5 ([#2110](https://github.com/monumental-archive/.github/pull/2110))
- update ruff to 0.17.6 ([#2121](https://github.com/monumental-archive/.github/pull/2121))
- turn off noAwaitInLoops in the biome test override ([#2122](https://github.com/monumental-archive/.github/pull/2122))
- seed every vitest project the property leg runs ([#2123](https://github.com/monumental-archive/.github/pull/2123))
- let the plpgsql collect call name its client ([#2125](https://github.com/monumental-archive/.github/pull/2125))
- update aqua:embarkstudios/cargo-deny to 0.22.0 ([#2124](https://github.com/monumental-archive/.github/pull/2124))
- make each nightly crash its own finding (#2120) ([#2128](https://github.com/monumental-archive/.github/pull/2128))
- name the file on disk in relative imports ([#2127](https://github.com/monumental-archive/.github/pull/2127))
- build a cargo-fuzz crate with --cfg fuzzing ([#2126](https://github.com/monumental-archive/.github/pull/2126))
- turn noNodejsModules off for projects typed with node ([#2129](https://github.com/monumental-archive/.github/pull/2129))
- take the fuzz legs out of the coverage floor (#2090) ([#2130](https://github.com/monumental-archive/.github/pull/2130))
- measure vitest in the test run, not a second one ([#2131](https://github.com/monumental-archive/.github/pull/2131))
- ask tsc what a tsconfig says, in one place (#2133) ([#2134](https://github.com/monumental-archive/.github/pull/2134))

### Documentation

- db image carries plpgsql_check, loaded by none ([#2132](https://github.com/monumental-archive/.github/pull/2132))
- say what typescript 6.0 does with a bad tsconfig (#2135) ([#2136](https://github.com/monumental-archive/.github/pull/2136))

## [1.78.4](https://github.com/monumental-archive/.github/compare/v1.78.3...v1.78.4) - 2026-11-24

### Fixed

- update monumental-archive/signer to f68e071 ([#2094](https://github.com/monumental-archive/.github/pull/2094))
- put the release-age floor first (#2097) ([#2098](https://github.com/monumental-archive/.github/pull/2098))
- update aqua:astral-sh/uv to 0.13.9 ([#2099](https://github.com/monumental-archive/.github/pull/2099))

## [1.78.3](https://github.com/monumental-archive/.github/compare/v1.78.2...v1.78.3) - 2026-11-23

### Fixed

- keep a fuzz floor line that dips within the band ([#2082](https://github.com/monumental-archive/.github/pull/2082))

## [1.78.2](https://github.com/monumental-archive/.github/compare/v1.78.1...v1.78.2) - 2026-11-23

### Fixed

- update aqua:embarkstudios/cargo-deny to 0.21.0 ([#2074](https://github.com/monumental-archive/.github/pull/2074))
- exclude the fuzz corpus from lint:typos ([#2080](https://github.com/monumental-archive/.github/pull/2080))

## [1.78.1](https://github.com/monumental-archive/.github/compare/v1.78.0...v1.78.1) - 2026-11-23

### Fixed

- tag the claimed coverage directory so cargo cleans it ([#2071](https://github.com/monumental-archive/.github/pull/2071))

## [1.78.0](https://github.com/monumental-archive/.github/compare/v1.77.0...v1.78.0) - 2026-11-23

### Added

- balance test shards and run test roots side by side ([#2057](https://github.com/monumental-archive/.github/pull/2057))

### Fixed

- read what a python helper runs by construction ([#2058](https://github.com/monumental-archive/.github/pull/2058))
- clean the workspace before each show-env coverage run ([#2063](https://github.com/monumental-archive/.github/pull/2063))
- claim a coverage build directory for one run ([#2064](https://github.com/monumental-archive/.github/pull/2064))
- name the toolchain, not the image build, in the cargo key ([#2067](https://github.com/monumental-archive/.github/pull/2067))
- update monumental-archive/signer to 06f903c ([#2068](https://github.com/monumental-archive/.github/pull/2068))
- update jdx/mise to 2026.11.9 ([#2069](https://github.com/monumental-archive/.github/pull/2069))

## [1.77.0](https://github.com/monumental-archive/.github/compare/v1.76.0...v1.77.0) - 2026-11-23

### Added

- run the gate's lint leg as four shards ([#2050](https://github.com/monumental-archive/.github/pull/2050))
- shard the canon's test leg and judge coverage once over all ([#2055](https://github.com/monumental-archive/.github/pull/2055))

### Changed

- extract audit:template-pins into a helper ([#2021](https://github.com/monumental-archive/.github/pull/2021))
- extract lint:capability-boundary into a helper ([#2019](https://github.com/monumental-archive/.github/pull/2019))
- move lint:rust and fix:rust into mise/rust_lint.py ([#2023](https://github.com/monumental-archive/.github/pull/2023))
- extract lint:signer-pin into a helper ([#2027](https://github.com/monumental-archive/.github/pull/2027))
- extract lint:nested-permissions into a helper ([#2020](https://github.com/monumental-archive/.github/pull/2020))
- extract lint:installer-pinned into a helper ([#2028](https://github.com/monumental-archive/.github/pull/2028))
- extract lint:runner-pin into a helper ([#2033](https://github.com/monumental-archive/.github/pull/2033))
- extract lint:lock-platforms into a helper ([#2038](https://github.com/monumental-archive/.github/pull/2038))
- extract lint:audit-scheduled into a helper ([#2036](https://github.com/monumental-archive/.github/pull/2036))
- extract lint:gate-stub into a helper ([#2024](https://github.com/monumental-archive/.github/pull/2024))
- move lint:pg-clippy into mise/pg_clippy.py ([#2032](https://github.com/monumental-archive/.github/pull/2032))
- extract lint:cold-attested into a helper ([#2030](https://github.com/monumental-archive/.github/pull/2030))
- extract audit:citations into a helper ([#2034](https://github.com/monumental-archive/.github/pull/2034))
- extract lint:bash-portability into a helper ([#2043](https://github.com/monumental-archive/.github/pull/2043))
- extract lint:canon-pins into a helper ([#2039](https://github.com/monumental-archive/.github/pull/2039))
- extract lint:caller-permissions into a helper ([#2025](https://github.com/monumental-archive/.github/pull/2025))
- extract lint:citation into a helper ([#2042](https://github.com/monumental-archive/.github/pull/2042))
- move lint:msrv's body into mise/msrv_lint.py ([#2031](https://github.com/monumental-archive/.github/pull/2031))

### Fixed

- pass lint:machete the tracked manifests ([#2015](https://github.com/monumental-archive/.github/pull/2015))
- update monumental-archive/signer to d86057d ([#2026](https://github.com/monumental-archive/.github/pull/2026))
- derive the tree's rust workspace roots in one helper ([#2035](https://github.com/monumental-archive/.github/pull/2035))
- judge workspace inheritance once per workspace root ([#2040](https://github.com/monumental-archive/.github/pull/2040))
- follow a belt script a python helper runs in gate-tools ([#2041](https://github.com/monumental-archive/.github/pull/2041))
- run lint:deny and audit:deny once per workspace ([#2044](https://github.com/monumental-archive/.github/pull/2044))
- run the Rust lints once per tracked workspace ([#2047](https://github.com/monumental-archive/.github/pull/2047))
- select the workflows and templates through one selector ([#2046](https://github.com/monumental-archive/.github/pull/2046))
- key the cargo caches on every input of their builds ([#2051](https://github.com/monumental-archive/.github/pull/2051))
- name pgrx's clang driver so it watches no PATH directory ([#2052](https://github.com/monumental-archive/.github/pull/2052))
- hold every tracked workspace to its declared msrv ([#2048](https://github.com/monumental-archive/.github/pull/2048))
- ask git whether a file is tracked, never the filesystem ([#2029](https://github.com/monumental-archive/.github/pull/2029))
- read the belt pin from tracked workflows only ([#2053](https://github.com/monumental-archive/.github/pull/2053))

## [1.76.0](https://github.com/monumental-archive/.github/compare/v1.75.0...v1.76.0) - 2026-11-22

### Added

- record audit:links' broken links from lychee (#1955) ([#1969](https://github.com/monumental-archive/.github/pull/1969))
- keep one red-check issue per red job (#1966) ([#1974](https://github.com/monumental-archive/.github/pull/1974))
- record audit:action-pins' findings from pinact (#1955) ([#1971](https://github.com/monumental-archive/.github/pull/1971))
- record audit:actions' findings from zizmor (#1955) ([#1978](https://github.com/monumental-archive/.github/pull/1978))
- record a rust equivalent mutant at its site (#1987) ([#1992](https://github.com/monumental-archive/.github/pull/1992))
- serve postgres 19 from the pgrx base-image mapping ([#1999](https://github.com/monumental-archive/.github/pull/1999))

### Changed

- write the audit tasks' findings through org_finding ([#1956](https://github.com/monumental-archive/.github/pull/1956))
- write the first lint tasks' findings through org_finding ([#1960](https://github.com/monumental-archive/.github/pull/1960))
- write the later lint tasks' findings through org_finding ([#1961](https://github.com/monumental-archive/.github/pull/1961))
- write the other tasks' findings through org_finding ([#1963](https://github.com/monumental-archive/.github/pull/1963))
- write the belt scripts' findings through org_finding ([#1965](https://github.com/monumental-archive/.github/pull/1965))
- route rekor and docker findings through writers (#1934) ([#1972](https://github.com/monumental-archive/.github/pull/1972))
- write a-l helpers' findings through the writer (#1934) ([#1975](https://github.com/monumental-archive/.github/pull/1975))
- write workflow findings through the writer (#1934) ([#1973](https://github.com/monumental-archive/.github/pull/1973))
- write m-z helpers' findings through the writer (#1934) ([#1982](https://github.com/monumental-archive/.github/pull/1982))
- write release/ and settings/ findings by writer (#1934) ([#1980](https://github.com/monumental-archive/.github/pull/1980))

### Fixed

- update monumental-archive/signer to 8b1eea0 ([#1962](https://github.com/monumental-archive/.github/pull/1962))
- print the codecov-token remedy as block yaml (#1923) ([#1968](https://github.com/monumental-archive/.github/pull/1968))
- update jdx/mise-action to v5.2.9 ([#1970](https://github.com/monumental-archive/.github/pull/1970))
- report a stalled signer-identity watch once (#1967) ([#1983](https://github.com/monumental-archive/.github/pull/1983))
- update github:bnjbvr/cargo-machete to v0.10.1 ([#1914](https://github.com/monumental-archive/.github/pull/1914))
- export a script's task name to its children (#1979) ([#1989](https://github.com/monumental-archive/.github/pull/1989))
- record a character utf-8 cannot carry as its escape (#1984) ([#1990](https://github.com/monumental-archive/.github/pull/1990))
- link the belt at every hook, refuse another pin's belt ([#1993](https://github.com/monumental-archive/.github/pull/1993))
- give each pgrx build its own postgres, never run pgrx init ([#1996](https://github.com/monumental-archive/.github/pull/1996))
- have the writer name its findings file, every job upload it ([#1998](https://github.com/monumental-archive/.github/pull/1998))
- capture each producer before its loop reads it (#2001) ([#2002](https://github.com/monumental-archive/.github/pull/2002))
- hold sc2310 off in the shellcheck level, check two callees ([#2005](https://github.com/monumental-archive/.github/pull/2005))
- exclude single_call_fn and tests_outside_test_module ([#2003](https://github.com/monumental-archive/.github/pull/2003))
- list every linter's files from one tracked-file producer ([#2006](https://github.com/monumental-archive/.github/pull/2006))

### Documentation

- give a mutation survivor a third outcome, delete it ([#1985](https://github.com/monumental-archive/.github/pull/1985))

### Testing

- decide three belt rows without a clock ([#1991](https://github.com/monumental-archive/.github/pull/1991))

## [1.75.0](https://github.com/monumental-archive/.github/compare/v1.74.0...v1.75.0) - 2026-11-21

### Added

- record stele's findings through one adapter ([#1949](https://github.com/monumental-archive/.github/pull/1949))
- hand every job's findings to the report job ([#1950](https://github.com/monumental-archive/.github/pull/1950))

### Fixed

- update monumental-archive/stele to v0.28.1 ([#1954](https://github.com/monumental-archive/.github/pull/1954))
- judge the rust lock through stele, refuse advisory ignores ([#1957](https://github.com/monumental-archive/.github/pull/1957))

## [1.74.0](https://github.com/monumental-archive/.github/compare/v1.73.0...v1.74.0) - 2026-11-21

### Added

- hold rust property tests to the belt's seed ([#1943](https://github.com/monumental-archive/.github/pull/1943))
- hold a pull request's title to what it breaks (#1906) ([#1947](https://github.com/monumental-archive/.github/pull/1947))
- report every finding through one writer, as a record ([#1946](https://github.com/monumental-archive/.github/pull/1946))

### Fixed

- hand the scheduled test runs the gate's atlas-token ([#1937](https://github.com/monumental-archive/.github/pull/1937))
- update monumental-archive/signer to cd4cfbf ([#1938](https://github.com/monumental-archive/.github/pull/1938))
- refuse text after a breaking-change footer (#1924) ([#1941](https://github.com/monumental-archive/.github/pull/1941))
- show the failing step's output in red-check issues ([#1942](https://github.com/monumental-archive/.github/pull/1942))
- keep the canon link out of the caller's git tree (#1944) ([#1945](https://github.com/monumental-archive/.github/pull/1945))

## [1.73.0](https://github.com/monumental-archive/.github/compare/v1.72.0...v1.73.0) - 2026-11-21

### Added

- require mutation and coverage adoption files in the gate ([#1921](https://github.com/monumental-archive/.github/pull/1921))
- hold every fuzz target's corpus depth in the coverage floor ([#1922](https://github.com/monumental-archive/.github/pull/1922))
- propose what the scheduled fuzz search finds ([#1928](https://github.com/monumental-archive/.github/pull/1928))
- run the deep tests nightly, one runner per fuzz target ([#1929](https://github.com/monumental-archive/.github/pull/1929))

### Fixed

- hold every member to the derived rust-version ([#1917](https://github.com/monumental-archive/.github/pull/1917))
- update first-party canon ([#1918](https://github.com/monumental-archive/.github/pull/1918))
- read a python helper through its syntax tree alone ([#1919](https://github.com/monumental-archive/.github/pull/1919))

## [1.72.0](https://github.com/monumental-archive/.github/compare/v1.71.1...v1.72.0) - 2026-11-21

### Added

- derive each crate's rust-version from debian and its deps ([#1908](https://github.com/monumental-archive/.github/pull/1908))
- report each scheduled run in one red-check issue ([#1912](https://github.com/monumental-archive/.github/pull/1912))

### Fixed

- update monumental-archive/signer to 8e4d3b0 ([#1881](https://github.com/monumental-archive/.github/pull/1881))
- group pgrx's packages by their source url ([#1892](https://github.com/monumental-archive/.github/pull/1892))
- decode the plan's majors as json in both consumers ([#1893](https://github.com/monumental-archive/.github/pull/1893))
- refuse suppressions clippy cannot see in lint:rust ([#1894](https://github.com/monumental-archive/.github/pull/1894))
- split the weekly audit into one workflow per subject ([#1900](https://github.com/monumental-archive/.github/pull/1900))
- name every coverage directory for its compiler ([#1895](https://github.com/monumental-archive/.github/pull/1895))
- require and replay a committed fuzz corpus ([#1904](https://github.com/monumental-archive/.github/pull/1904))
- split the canon's scheduled legs into subject workflows ([#1907](https://github.com/monumental-archive/.github/pull/1907))
- run the slsa walks once, not in two groups ([#1913](https://github.com/monumental-archive/.github/pull/1913))
- decide each scheduled job's applicability before its runner ([#1915](https://github.com/monumental-archive/.github/pull/1915))

### Documentation

- point the lab's major range at the mapping (#1902) ([#1905](https://github.com/monumental-archive/.github/pull/1905))

## [1.71.1](https://github.com/monumental-archive/.github/compare/v1.71.0...v1.71.1) - 2026-11-21

### Fixed

- unlink every planted stub before writing it (#1869) ([#1871](https://github.com/monumental-archive/.github/pull/1871))
- update monumental-archive/signer to e0e7b86 ([#1873](https://github.com/monumental-archive/.github/pull/1873))
- judge each coverage leg in the one job that owns it ([#1876](https://github.com/monumental-archive/.github/pull/1876))

### Testing

- run python mutants in 48 shards of 180 min (#1530) ([#1870](https://github.com/monumental-archive/.github/pull/1870))
- cut rust mutant shards round-robin, 60 min timeout ([#1878](https://github.com/monumental-archive/.github/pull/1878))

## [1.71.0](https://github.com/monumental-archive/.github/compare/v1.70.7...v1.71.0) - 2026-11-20

### Added

- read workflow yaml through one module on a pinned yq ([#1855](https://github.com/monumental-archive/.github/pull/1855))

### Changed

- remove the two helpers only tests call ([#1852](https://github.com/monumental-archive/.github/pull/1852))

### Fixed

- install the clang driver and llvm in pgrx builds ([#1856](https://github.com/monumental-archive/.github/pull/1856))
- turn off ruff's two audit-prompt rules (#1838) ([#1859](https://github.com/monumental-archive/.github/pull/1859))
- retire pg14 and hold pg-majors to the canon's mapping ([#1862](https://github.com/monumental-archive/.github/pull/1862))
- read every run: value through the parser ([#1860](https://github.com/monumental-archive/.github/pull/1860))
- read only steps' run values, every scalar as its text ([#1863](https://github.com/monumental-archive/.github/pull/1863))
- key the cargo caches on the compiler that fills them ([#1866](https://github.com/monumental-archive/.github/pull/1866))

### Documentation

- describe the removed biome wrapper, not its name ([#1854](https://github.com/monumental-archive/.github/pull/1854))

### Testing

- delete the skipped server oracle for the upgrade guard ([#1851](https://github.com/monumental-archive/.github/pull/1851))

## [1.70.7](https://github.com/monumental-archive/.github/compare/v1.70.6...v1.70.7) - 2026-11-20

### Fixed

- serve ICU headers per Postgres major on a Mac ([#1794](https://github.com/monumental-archive/.github/pull/1794))
- hold MOVING's stale entries until #1604 lands (#1604) ([#1816](https://github.com/monumental-archive/.github/pull/1816))
- red every type-ignore comment, coded ones too (#1604) ([#1826](https://github.com/monumental-archive/.github/pull/1826))
- re-export pinned_names from gate_tools (#1604) ([#1828](https://github.com/monumental-archive/.github/pull/1828))
- gate mypy as lint:python-types (#1604) ([#1830](https://github.com/monumental-archive/.github/pull/1830))
- remove lint:in-process, a law with no reason left (#1790) ([#1834](https://github.com/monumental-archive/.github/pull/1834))
- cap each mutant test file's processes ([#1836](https://github.com/monumental-archive/.github/pull/1836))
- read every block header in steps() (#1837) ([#1839](https://github.com/monumental-archive/.github/pull/1839))
- read prose from the shell parser in job-installs (#1785) ([#1841](https://github.com/monumental-archive/.github/pull/1841))
- derive each pgrx extension's major once (#1795) ([#1842](https://github.com/monumental-archive/.github/pull/1842))
- restore each file a python mutant writes (#1832) ([#1835](https://github.com/monumental-archive/.github/pull/1835))
- ask the tool-venv interpreter check in one helper (#1788) ([#1844](https://github.com/monumental-archive/.github/pull/1844))

### Documentation

- record the gate's lazy-tools design (#1785) ([#1825](https://github.com/monumental-archive/.github/pull/1825))

### Testing

- type slice 1's property files to zero (#1604) ([#1799](https://github.com/monumental-archive/.github/pull/1799))
- type slice 5's test files under strict mypy (#1604) ([#1798](https://github.com/monumental-archive/.github/pull/1798))
- type slice 17's property files to zero (#1604) ([#1803](https://github.com/monumental-archive/.github/pull/1803))
- type slice 21's test files at mypy's strictest (#1604) ([#1801](https://github.com/monumental-archive/.github/pull/1801))
- bring slice 9's tests to zero mypy findings (#1604) ([#1796](https://github.com/monumental-archive/.github/pull/1796))
- type slice 14 test files to zero (#1604) ([#1804](https://github.com/monumental-archive/.github/pull/1804))
- type slice 2's property files to zero (#1604) ([#1805](https://github.com/monumental-archive/.github/pull/1805))
- type slice 23's property files at mypy's strictest (#1604) ([#1813](https://github.com/monumental-archive/.github/pull/1813))
- type slice 7's test files under strict mypy (#1604) ([#1815](https://github.com/monumental-archive/.github/pull/1815))
- type slice 13, test_subject_budget, to zero (#1604) ([#1797](https://github.com/monumental-archive/.github/pull/1797))
- type slice 6's test files under strict mypy (#1604) ([#1824](https://github.com/monumental-archive/.github/pull/1824))
- type slice 24's test files at mypy's strictest (#1604) ([#1818](https://github.com/monumental-archive/.github/pull/1818))
- bring slice 10's tests to zero mypy findings (#1604) ([#1811](https://github.com/monumental-archive/.github/pull/1811))
- bring slice 12's tests to zero mypy findings (#1604) ([#1823](https://github.com/monumental-archive/.github/pull/1823))
- bring slice 11's tests to zero mypy findings (#1604) ([#1821](https://github.com/monumental-archive/.github/pull/1821))
- type slice 19's files to zero (#1604) ([#1817](https://github.com/monumental-archive/.github/pull/1817))
- type slice 15 test files to zero (#1604) ([#1808](https://github.com/monumental-archive/.github/pull/1808))
- type slice 18's files to zero (#1604) ([#1814](https://github.com/monumental-archive/.github/pull/1814))
- type slice 3's test files to zero (#1604) ([#1809](https://github.com/monumental-archive/.github/pull/1809))
- type slice 20's files to zero (#1604) ([#1822](https://github.com/monumental-archive/.github/pull/1822))
- type slice 22's test files at mypy's strictest (#1604) ([#1806](https://github.com/monumental-archive/.github/pull/1806))
- type slice 4's test files to zero (#1604) ([#1819](https://github.com/monumental-archive/.github/pull/1819))
- type slice 8's test files under strict mypy (#1604) ([#1820](https://github.com/monumental-archive/.github/pull/1820))
- type slice 16, test_zizmor_signer, to zero (#1604) ([#1812](https://github.com/monumental-archive/.github/pull/1812))
- type the coverage rows' planted keywords (#1604) ([#1827](https://github.com/monumental-archive/.github/pull/1827))
- type slice 25's test files under strict mypy (#1604) ([#1829](https://github.com/monumental-archive/.github/pull/1829))
- let every python shard finish at 360 minutes (#1530) ([#1843](https://github.com/monumental-archive/.github/pull/1843))

## [1.70.6](https://github.com/monumental-archive/.github/compare/v1.70.5...v1.70.6) - 2026-11-20

### Changed

- remove what only mutmut's copy needed (#1772) ([#1784](https://github.com/monumental-archive/.github/pull/1784))

### Fixed

- mutate the python leg in place with cosmic-ray (#1771) ([#1775](https://github.com/monumental-archive/.github/pull/1775))
- make the debt directory before generating it (#1746) ([#1776](https://github.com/monumental-archive/.github/pull/1776))
- delete the default task shell setting (#1745) ([#1779](https://github.com/monumental-archive/.github/pull/1779))
- take the held-out list out of org_pgrx_provision ([#1781](https://github.com/monumental-archive/.github/pull/1781))
- move every entry of an array mise pin (#1773) ([#1778](https://github.com/monumental-archive/.github/pull/1778))
- read a :? expansion's message as prose (#1782) ([#1783](https://github.com/monumental-archive/.github/pull/1783))
- update monumental-archive/signer to f8157c8 ([#1789](https://github.com/monumental-archive/.github/pull/1789))
- drop the machine-belt source and its note (#1739) ([#1780](https://github.com/monumental-archive/.github/pull/1780))
- cap the floor at 90 and release on the gate's line ([#1791](https://github.com/monumental-archive/.github/pull/1791))

### Testing

- reach each refusal of the python mutation leg (#1771) ([#1787](https://github.com/monumental-archive/.github/pull/1787))

## [1.70.5](https://github.com/monumental-archive/.github/compare/v1.70.4...v1.70.5) - 2026-11-20

### Fixed

- look up mise conda tools on conda-forge (#1743) ([#1748](https://github.com/monumental-archive/.github/pull/1748))
- update jdx/mise to 2026.11.8 ([#1751](https://github.com/monumental-archive/.github/pull/1751))
- update monumental-archive/signer to 8e69dcf ([#1750](https://github.com/monumental-archive/.github/pull/1750))
- run zizmor at the auditor persona in the gate (#1719) ([#1752](https://github.com/monumental-archive/.github/pull/1752))
- refuse two files of one module name at the gate (#1737) ([#1749](https://github.com/monumental-archive/.github/pull/1749))
- find the clone's belt link under a git hook (#1744) ([#1753](https://github.com/monumental-archive/.github/pull/1753))
- read the repository's source in every law (#1726) ([#1755](https://github.com/monumental-archive/.github/pull/1755))
- replace each per-clone link by rename (#1731) ([#1756](https://github.com/monumental-archive/.github/pull/1756))
- take the go toolchain out of the canon (#1733) ([#1759](https://github.com/monumental-archive/.github/pull/1759))
- run the gate as three legs side by side (#1740) ([#1762](https://github.com/monumental-archive/.github/pull/1762))
- print each root's slowest test files (#1732) ([#1763](https://github.com/monumental-archive/.github/pull/1763))
- measure rust coverage on the test task's own run (#1653) ([#1761](https://github.com/monumental-archive/.github/pull/1761))
- fan the property runner out over its own shards (#1741) ([#1764](https://github.com/monumental-archive/.github/pull/1764))

### Testing

- call the release helpers in-process (#1698) ([#1765](https://github.com/monumental-archive/.github/pull/1765))

## [1.70.4](https://github.com/monumental-archive/.github/compare/v1.70.3...v1.70.4) - 2026-11-20

### Changed

- move the badge walk into a delivered script (#1633) ([#1639](https://github.com/monumental-archive/.github/pull/1639))

### Fixed

- update ruff to 0.17.5 ([#1620](https://github.com/monumental-archive/.github/pull/1620))
- update jdx/mise-action to v5.2.8 ([#1619](https://github.com/monumental-archive/.github/pull/1619))
- stage mypy as audit:python-types (#1604) ([#1625](https://github.com/monumental-archive/.github/pull/1625))
- measure coverage once, in the gate ([#1566](https://github.com/monumental-archive/.github/pull/1566))
- ask scorecard through the audit's one asker (#1621) ([#1630](https://github.com/monumental-archive/.github/pull/1630))
- group a push gate by its commit (#1617) ([#1626](https://github.com/monumental-archive/.github/pull/1626))
- refuse two vex decisions on the pull request (#1603) ([#1611](https://github.com/monumental-archive/.github/pull/1611))
- deliver a typed given for property files (#1604) ([#1642](https://github.com/monumental-archive/.github/pull/1642))
- list a tree's tracked files from a copy of it ([#1632](https://github.com/monumental-archive/.github/pull/1632))
- hold a go condition floor with gobco (#1546) ([#1597](https://github.com/monumental-archive/.github/pull/1597))
- sign a decision a merge renamed (#1615) ([#1644](https://github.com/monumental-archive/.github/pull/1644))
- ask every badge issuer through one asker (#1633) ([#1647](https://github.com/monumental-archive/.github/pull/1647))
- read first-match probes to the end (#1637) ([#1648](https://github.com/monumental-archive/.github/pull/1648))
- run the suite's test files in parallel (#1623) ([#1635](https://github.com/monumental-archive/.github/pull/1635))
- read a stale cached answer as unanswered (#1649) ([#1650](https://github.com/monumental-archive/.github/pull/1650))
- measure PL/pgSQL coverage with plpgsql_check (#1547) ([#1607](https://github.com/monumental-archive/.github/pull/1607))
- test captured listings, not grep -q on a pipe (#1637) ([#1654](https://github.com/monumental-archive/.github/pull/1654))
- escape pack-wasm's refusal as one workflow command ([#1658](https://github.com/monumental-archive/.github/pull/1658))
- read the environment law from the syntax tree ([#1657](https://github.com/monumental-archive/.github/pull/1657))
- read the test task through one walk in every leg (#1608) ([#1645](https://github.com/monumental-archive/.github/pull/1645))
- keep an x_ method name in mutants-python (#1555) ([#1664](https://github.com/monumental-archive/.github/pull/1664))
- run test once where the measurement already runs it (#1623) ([#1663](https://github.com/monumental-archive/.github/pull/1663))
- write coverage reports outside the working tree (#1628) ([#1646](https://github.com/monumental-archive/.github/pull/1646))
- update rumdl to 0.3.4 ([#1672](https://github.com/monumental-archive/.github/pull/1672))
- import every helper as a module (#1634) ([#1643](https://github.com/monumental-archive/.github/pull/1643))
- judge a stale presence, bound answers by the week (#1649) ([#1669](https://github.com/monumental-archive/.github/pull/1669))
- measure a pgrx extension through test:pgrx (#1656) ([#1665](https://github.com/monumental-archive/.github/pull/1665))
- ask codecov one question, its branch route (#1668) ([#1671](https://github.com/monumental-archive/.github/pull/1671))
- hand a child the mutation leg's environment ([#1674](https://github.com/monumental-archive/.github/pull/1674))
- record the legs a coverage floor holds (#1666) ([#1675](https://github.com/monumental-archive/.github/pull/1675))
- write workflow commands through one escaping module ([#1685](https://github.com/monumental-archive/.github/pull/1685))
- parse every document through one strict typed loader (#1676) ([#1687](https://github.com/monumental-archive/.github/pull/1687))
- test the default branch by its name in the gate (#1693) ([#1700](https://github.com/monumental-archive/.github/pull/1700))
- scan load_json's depth in one linear pass (#1676) ([#1706](https://github.com/monumental-archive/.github/pull/1706))
- look test tools up by name, type results (#1684) ([#1690](https://github.com/monumental-archive/.github/pull/1690))
- decode subject_budget's documents once, typed (#1677) ([#1691](https://github.com/monumental-archive/.github/pull/1691))
- decode the shell and badge-audit helpers, typed (#1681) ([#1704](https://github.com/monumental-archive/.github/pull/1704))
- chain every start-up hook to the next on the path ([#1689](https://github.com/monumental-archive/.github/pull/1689))
- check PL/pgSQL bodies with plpgsql_check (#1605) ([#1694](https://github.com/monumental-archive/.github/pull/1694))
- decode gate and security-config documents (#1678) ([#1695](https://github.com/monumental-archive/.github/pull/1695))
- type the mutation, coverage and runner helpers (#1679) ([#1707](https://github.com/monumental-archive/.github/pull/1707))
- type the rekor-monitor helpers' documents (#1683) ([#1702](https://github.com/monumental-archive/.github/pull/1702))
- load each clone's belt from its own pin (#1686) ([#1703](https://github.com/monumental-archive/.github/pull/1703))
- read the gate's coverage figures (#1622) ([#1688](https://github.com/monumental-archive/.github/pull/1688))
- decode the cargo, lockfile and tool-config helpers (#1680) ([#1701](https://github.com/monumental-archive/.github/pull/1701))
- test helper logic in-process, per function (#1673) ([#1705](https://github.com/monumental-archive/.github/pull/1705))
- refuse every plain ls-files, whatever the root ([#1716](https://github.com/monumental-archive/.github/pull/1716))
- type the release/ helpers clean under mypy (#1682) ([#1709](https://github.com/monumental-archive/.github/pull/1709))
- read each pgrx job's coverage figure (#1692) ([#1708](https://github.com/monumental-archive/.github/pull/1708))
- declare the audit environment for vex-attest's plan (#1602) ([#1721](https://github.com/monumental-archive/.github/pull/1721))
- measure coverage in the one test run (#1667) ([#1712](https://github.com/monumental-archive/.github/pull/1712))
- update monumental-archive/signer to 5edff31 ([#1723](https://github.com/monumental-archive/.github/pull/1723))
- write the shell's workflow commands through one writer ([#1710](https://github.com/monumental-archive/.github/pull/1710))
- run the weekly properties in eight timed shards (#1631) ([#1724](https://github.com/monumental-archive/.github/pull/1724))
- measure go coverage in the test task's run (#1651) ([#1729](https://github.com/monumental-archive/.github/pull/1729))
- tell shellcheck where .org-canon is, on every machine ([#1720](https://github.com/monumental-archive/.github/pull/1720))

### Documentation

- record the exhaustruct_v5 measurement (stele#317) ([#1627](https://github.com/monumental-archive/.github/pull/1627))

### Testing

- vary the inputs of mutants-python (#1555) ([#1613](https://github.com/monumental-archive/.github/pull/1613))
- hold the debt round trip to the umbrella rule (#1555) ([#1624](https://github.com/monumental-archive/.github/pull/1624))
- state the hookless child's PYTHONPATH ([#1655](https://github.com/monumental-archive/.github/pull/1655))
- compare, not subtract, in the quantise property (#1555) ([#1662](https://github.com/monumental-archive/.github/pull/1662))
- take the untested helper branches (#1659) ([#1661](https://github.com/monumental-archive/.github/pull/1661))
- take the coverage helpers' untaken branches (#1659) ([#1670](https://github.com/monumental-archive/.github/pull/1670))
- call plpgsql_coverage in-process (#1711) ([#1713](https://github.com/monumental-archive/.github/pull/1713))
- call the remaining mise helpers in-process (#1697) ([#1722](https://github.com/monumental-archive/.github/pull/1722))
- plant whole belts and canons through hermetic (#1714) ([#1718](https://github.com/monumental-archive/.github/pull/1718))
- test the mutation and runner helpers in-process (#1696) ([#1725](https://github.com/monumental-archive/.github/pull/1725))
- test the rekor-monitor helpers in-process (#1699) ([#1717](https://github.com/monumental-archive/.github/pull/1717))
- hold the squash properties to the committer guard (#1727) ([#1730](https://github.com/monumental-archive/.github/pull/1730))

## [1.70.3](https://github.com/monumental-archive/.github/compare/v1.70.2...v1.70.3) - 2026-11-19

### Fixed

- update first-party canon ([#1539](https://github.com/monumental-archive/.github/pull/1539))
- update jdx/mise to 2026.11.7 ([#1541](https://github.com/monumental-archive/.github/pull/1541))
- validate pgrx majors in one place ([#1553](https://github.com/monumental-archive/.github/pull/1553))
- update aqua:astral-sh/uv to 0.13.8 ([#1561](https://github.com/monumental-archive/.github/pull/1561))
- update jdx/mise-action to v5.2.8 ([#1563](https://github.com/monumental-archive/.github/pull/1563))
- decide the humantime and chrono unmaintained notices ([#1551](https://github.com/monumental-archive/.github/pull/1551))
- hold task bodies to the 15-line shell ceiling ([#1560](https://github.com/monumental-archive/.github/pull/1560))
- red any tracked codecov config by name ([#1552](https://github.com/monumental-archive/.github/pull/1552))
- compare the bestpractices.dev entry with its file ([#1559](https://github.com/monumental-archive/.github/pull/1559))
- load a child's config where the run does ([#1554](https://github.com/monumental-archive/.github/pull/1554))
- refuse a body line starting with committer (#1529) ([#1571](https://github.com/monumental-archive/.github/pull/1571))
- refuse a spelled go stamp and non-table pins (#1556) ([#1572](https://github.com/monumental-archive/.github/pull/1572))
- refuse malformed manifests by name (#1556) ([#1577](https://github.com/monumental-archive/.github/pull/1577))
- update pipx:coverage to 7.17.3 ([#1581](https://github.com/monumental-archive/.github/pull/1581))
- refuse a queue group built from an old head (#1422) ([#1558](https://github.com/monumental-archive/.github/pull/1558))
- name an undecodable file in mutmut-pragmas (#1555) ([#1579](https://github.com/monumental-archive/.github/pull/1579))
- update jdx/mise-action to v5.2.8 ([#1580](https://github.com/monumental-archive/.github/pull/1580))
- drop only the one skip in each deny variant (#1555) ([#1583](https://github.com/monumental-archive/.github/pull/1583))
- refuse an unread index and malformed base rows (#1556) ([#1585](https://github.com/monumental-archive/.github/pull/1585))
- run fast-check properties at the belt's seed (#1549) ([#1569](https://github.com/monumental-archive/.github/pull/1569))
- add a typescript mutation leg (#1358) ([#1575](https://github.com/monumental-archive/.github/pull/1575))
- refuse a pgrx package that is not a table (#1556) ([#1587](https://github.com/monumental-archive/.github/pull/1587))
- record a wrong-shaped manifest in subject-budget (#1555) ([#1588](https://github.com/monumental-archive/.github/pull/1588))
- run every helper under the belt's python ([#1565](https://github.com/monumental-archive/.github/pull/1565))
- read an [[env]] array in belt-shell (#1555) ([#1593](https://github.com/monumental-archive/.github/pull/1593))
- read past a task reference in coverage-js-runner (#1555) ([#1595](https://github.com/monumental-archive/.github/pull/1595))
- read only ASCII digits as a version in msrv-plan (#1555) ([#1596](https://github.com/monumental-archive/.github/pull/1596))
- read only ASCII digits as a major in pgrx-postgres (#1555) ([#1598](https://github.com/monumental-archive/.github/pull/1598))
- refuse a non-object config in tsconfig-dials (#1555) ([#1599](https://github.com/monumental-archive/.github/pull/1599))
- keep a wrong-shaped finding in zizmor-signer (#1555) ([#1601](https://github.com/monumental-archive/.github/pull/1601))
- refuse a non-object cargo metadata in gate-surface (#1555) ([#1606](https://github.com/monumental-archive/.github/pull/1606))
- read a step shell key wherever it sits (#1555) ([#1612](https://github.com/monumental-archive/.github/pull/1612))
- read the population with the audit app token (#1602) ([#1609](https://github.com/monumental-archive/.github/pull/1609))
- label copied fixtures with their source's licence (#1589) ([#1594](https://github.com/monumental-archive/.github/pull/1594))
- start task helpers under the belt's python (#1582) ([#1614](https://github.com/monumental-archive/.github/pull/1614))
- name the pgrx predecessor by one function (#1592) ([#1610](https://github.com/monumental-archive/.github/pull/1610))

### Documentation

- re-answer regression_tests_added50 from the backfill (#1545) ([#1590](https://github.com/monumental-archive/.github/pull/1590))

### Testing

- vary three small readers (#1555) ([#1562](https://github.com/monumental-archive/.github/pull/1562))
- vary five file judges (#1555) ([#1567](https://github.com/monumental-archive/.github/pull/1567))
- vary five environment readers (#1555) ([#1568](https://github.com/monumental-archive/.github/pull/1568))
- vary coverage and gate readers (#1555) ([#1574](https://github.com/monumental-archive/.github/pull/1574))
- backfill regression rows, second part (#1545) ([#1570](https://github.com/monumental-archive/.github/pull/1570))
- property tests for the three helpers (#1557) ([#1573](https://github.com/monumental-archive/.github/pull/1573))
- backfill regression rows, first part (#1545) ([#1564](https://github.com/monumental-archive/.github/pull/1564))
- vary cargo, lock and plan readers (#1555) ([#1576](https://github.com/monumental-archive/.github/pull/1576))
- backfill regression rows, third part (#1545) ([#1578](https://github.com/monumental-archive/.github/pull/1578))
- vary four large judges (#1555) ([#1584](https://github.com/monumental-archive/.github/pull/1584))
- vary the inputs of mutants-rust (#1555) ([#1586](https://github.com/monumental-archive/.github/pull/1586))
- refuse a nested mise in the real lint:badges (#1545) ([#1600](https://github.com/monumental-archive/.github/pull/1600))

## [1.70.2](https://github.com/monumental-archive/.github/compare/v1.70.1...v1.70.2) - 2026-11-18

### Fixed

- update first-party canon ([#1534](https://github.com/monumental-archive/.github/pull/1534))
- sign a tag's source verdict before attach (#1350) ([#1535](https://github.com/monumental-archive/.github/pull/1535))
- owe the source verdict from v1.70.2 ([#1538](https://github.com/monumental-archive/.github/pull/1538))

## [1.70.1](https://github.com/monumental-archive/.github/compare/v1.70.0...v1.70.1) - 2026-11-18

### Changed

- compare gomu's build go in python ([#1525](https://github.com/monumental-archive/.github/pull/1525))

### Fixed

- update monumental-archive/signer to f1bb0d6 ([#1518](https://github.com/monumental-archive/.github/pull/1518))
- let mutmut's child processes import mutmut ([#1503](https://github.com/monumental-archive/.github/pull/1503))
- build every fixture environment through one allow-list ([#1521](https://github.com/monumental-archive/.github/pull/1521))
- build gomu with the repository's own go ([#1524](https://github.com/monumental-archive/.github/pull/1524))
- enforce the no-coverage-exclusions rule ([#1523](https://github.com/monumental-archive/.github/pull/1523))
- update monumental-archive/signer to 54e77ff ([#1527](https://github.com/monumental-archive/.github/pull/1527))

## [1.70.0](https://github.com/monumental-archive/.github/compare/v1.69.3...v1.70.0) - 2026-11-18

### Added

- adopt the canon's own python coverage floor ([#1492](https://github.com/monumental-archive/.github/pull/1492))

### Fixed

- run the canon's suite with git aimed at a decoy ([#1470](https://github.com/monumental-archive/.github/pull/1470))
- time out the rust mutation shards at 25 minutes ([#1474](https://github.com/monumental-archive/.github/pull/1474))
- vary python inputs with a hypothesis property leg ([#1475](https://github.com/monumental-archive/.github/pull/1475))
- land a release only where it was planned ([#1477](https://github.com/monumental-archive/.github/pull/1477))
- read mutmut pragmas from comments, not strings ([#1478](https://github.com/monumental-archive/.github/pull/1478))
- read the plan's majors as the strings it prints ([#1480](https://github.com/monumental-archive/.github/pull/1480))
- move registry operations into a tested helper (#1382) ([#1464](https://github.com/monumental-archive/.github/pull/1464))
- show the output of a gomu run that fails ([#1484](https://github.com/monumental-archive/.github/pull/1484))
- read the actions allowlist from one list ([#1485](https://github.com/monumental-archive/.github/pull/1485))
- run gomu's binary, never mise's shim ([#1487](https://github.com/monumental-archive/.github/pull/1487))
- copy the canon's whole tree into mutmut's mutants/ ([#1489](https://github.com/monumental-archive/.github/pull/1489))
- move the rust and python mutation legs' logic to python ([#1493](https://github.com/monumental-archive/.github/pull/1493))
- measure the test task's own vitest run ([#1494](https://github.com/monumental-archive/.github/pull/1494))
- name a test that leaves the process elsewhere ([#1495](https://github.com/monumental-archive/.github/pull/1495))
- take the pgrx init lock from the kernel ([#1490](https://github.com/monumental-archive/.github/pull/1490))
- move the canon to stele v0.25.0 at schema 9 ([#1497](https://github.com/monumental-archive/.github/pull/1497))
- drop python comments by token in test_job_installs ([#1498](https://github.com/monumental-archive/.github/pull/1498))
- read the command a python helper runs as a call ([#1501](https://github.com/monumental-archive/.github/pull/1501))
- derive the declared classes with stele (#1378) ([#1505](https://github.com/monumental-archive/.github/pull/1505))
- open the commit point with stele (#1374) ([#1506](https://github.com/monumental-archive/.github/pull/1506))
- derive build subjects with one stele call (#1364) ([#1507](https://github.com/monumental-archive/.github/pull/1507))
- take the population from stele (#1379) ([#1509](https://github.com/monumental-archive/.github/pull/1509))
- update typos to 1.52.2 ([#1510](https://github.com/monumental-archive/.github/pull/1510))
- verify releases through stele calls (#1363) ([#1513](https://github.com/monumental-archive/.github/pull/1513))
- verify base images with stele (#1377) ([#1515](https://github.com/monumental-archive/.github/pull/1515))
- compare builds with stele verify repro (#1376) ([#1511](https://github.com/monumental-archive/.github/pull/1511))
- give a fixture only the environment its row names ([#1512](https://github.com/monumental-archive/.github/pull/1512))
- derive inventories through stele calls (#1371) ([#1516](https://github.com/monumental-archive/.github/pull/1516))
- update monumental-archive/stele to v0.26.0 ([#1500](https://github.com/monumental-archive/.github/pull/1500))
- dequeue and regenerate a queued release pr ([#1517](https://github.com/monumental-archive/.github/pull/1517))

### Documentation

- record the pgrx test class cargo-mutants mutates ([#1479](https://github.com/monumental-archive/.github/pull/1479))
- re-answer regression tests from the checklist ([#1482](https://github.com/monumental-archive/.github/pull/1482))
- name both belt test legs in CLAUDE.md ([#1488](https://github.com/monumental-archive/.github/pull/1488))
- count the pgrx init lock row in the answer ([#1502](https://github.com/monumental-archive/.github/pull/1502))

### Testing

- hold the baseline check and the pgrx init to their bugs ([#1454](https://github.com/monumental-archive/.github/pull/1454))

## [1.69.3](https://github.com/monumental-archive/.github/compare/v1.69.2...v1.69.3) - 2026-11-18

### Fixed

- stop counting a bare fixtures directory as a test ([#1456](https://github.com/monumental-archive/.github/pull/1456))
- publish crates and npm via tested helpers (#1383) ([#1457](https://github.com/monumental-archive/.github/pull/1457))
- package and build go through tested helpers (#1384) ([#1459](https://github.com/monumental-archive/.github/pull/1459))
- read every action file in the action lints (#1448) ([#1461](https://github.com/monumental-archive/.github/pull/1461))
- update first-party canon ([#1460](https://github.com/monumental-archive/.github/pull/1460))
- stand up the python leg of mutation testing ([#1450](https://github.com/monumental-archive/.github/pull/1450))
- hold a rust branch floor on the monday audit ([#1455](https://github.com/monumental-archive/.github/pull/1455))
- run the pre-push gate inline, never from the cache ([#1465](https://github.com/monumental-archive/.github/pull/1465))
- prove the extension the pgrx image ships (#1439) ([#1467](https://github.com/monumental-archive/.github/pull/1467))

### Testing

- hold the badge derivation's image and licence to their bugs ([#1466](https://github.com/monumental-archive/.github/pull/1466))

## [1.69.2](https://github.com/monumental-archive/.github/compare/v1.69.1...v1.69.2) - 2026-11-17

### Fixed

- pgrx images staging and proof as helpers (#1381) ([#1449](https://github.com/monumental-archive/.github/pull/1449))
- measure typescript with vitest's own provider ([#1451](https://github.com/monumental-archive/.github/pull/1451))

## [1.69.1](https://github.com/monumental-archive/.github/compare/v1.69.0...v1.69.1) - 2026-11-17

### Fixed

- update rumdl to 0.3.3 ([#1442](https://github.com/monumental-archive/.github/pull/1442))
- keep blank lines after a run: block out of shfmt ([#1443](https://github.com/monumental-archive/.github/pull/1443))
- derive the build matrices in one tested helper (#1385) ([#1445](https://github.com/monumental-archive/.github/pull/1445))
- stand up the go leg of mutation testing ([#1446](https://github.com/monumental-archive/.github/pull/1446))

### Testing

- hold the oldest canon fixes to their reverted bugs ([#1440](https://github.com/monumental-archive/.github/pull/1440))

## [1.69.0](https://github.com/monumental-archive/.github/compare/v1.68.12...v1.69.0) - 2026-11-17

### Added

- measure python with a statement and branch leg ([#1434](https://github.com/monumental-archive/.github/pull/1434))

### Fixed

- count the fixes that arrived with a regression test ([#1437](https://github.com/monumental-archive/.github/pull/1437))
- let the rust selector measure the rust leg ([#1438](https://github.com/monumental-archive/.github/pull/1438))
- stand up the rust leg of mutation testing ([#1429](https://github.com/monumental-archive/.github/pull/1429))

## [1.68.12](https://github.com/monumental-archive/.github/compare/v1.68.11...v1.68.12) - 2026-11-17

### Fixed

- install biome wherever lint:biome runs (#1410) ([#1428](https://github.com/monumental-archive/.github/pull/1428))

## [1.68.11](https://github.com/monumental-archive/.github/compare/v1.68.10...v1.68.11) - 2026-11-17

### Fixed

- run go fuzz seeds only where a target is declared ([#1423](https://github.com/monumental-archive/.github/pull/1423))
- install only the belt tools a tree's gate tasks call ([#1424](https://github.com/monumental-archive/.github/pull/1424))

## [1.68.10](https://github.com/monumental-archive/.github/compare/v1.68.9...v1.68.10) - 2026-11-17

### Fixed

- update first-party canon ([#1420](https://github.com/monumental-archive/.github/pull/1420))
- give the pgrx legs and coverage upload a named install list ([#1415](https://github.com/monumental-archive/.github/pull/1415))

### Documentation

- write the org testing standard ([#1419](https://github.com/monumental-archive/.github/pull/1419))

## [1.68.9](https://github.com/monumental-archive/.github/compare/v1.68.8...v1.68.9) - 2026-11-17

### Fixed

- save gate caches from the default branch only ([#1411](https://github.com/monumental-archive/.github/pull/1411))
- cut the signer watch over to stele's reader ([#1407](https://github.com/monumental-archive/.github/pull/1407))
- key the gate's tool cache on the belt's lockfile ([#1418](https://github.com/monumental-archive/.github/pull/1418))
- keep mise run from installing past the named list ([#1416](https://github.com/monumental-archive/.github/pull/1416))

## [1.68.8](https://github.com/monumental-archive/.github/compare/v1.68.7...v1.68.8) - 2026-11-17

### Fixed

- update monumental-archive/stele to v0.23.0 ([#1402](https://github.com/monumental-archive/.github/pull/1402))
- update first-party canon ([#1404](https://github.com/monumental-archive/.github/pull/1404))
- lint folded run: blocks as the text bash receives ([#1405](https://github.com/monumental-archive/.github/pull/1405))

## [1.68.7](https://github.com/monumental-archive/.github/compare/v1.68.6...v1.68.7) - 2026-11-17

### Fixed

- hold workflow run: blocks to a 15-line ceiling ([#1399](https://github.com/monumental-archive/.github/pull/1399))

## [1.68.6](https://github.com/monumental-archive/.github/compare/v1.68.5...v1.68.6) - 2026-11-17

### Fixed

- keep one standing issue while the watch is behind ([#1392](https://github.com/monumental-archive/.github/pull/1392))
- ask the first-mint title guard the full title ([#1397](https://github.com/monumental-archive/.github/pull/1397))
- give the prebuilt cargo-auditable key a short topic ([#1398](https://github.com/monumental-archive/.github/pull/1398))

## [1.68.5](https://github.com/monumental-archive/.github/compare/v1.68.4...v1.68.5) - 2026-11-17

### Fixed

- update aqua:google/osv-scanner to 2.7.1 ([#1337](https://github.com/monumental-archive/.github/pull/1337))
- update monumental-archive/signer to b746956 ([#1345](https://github.com/monumental-archive/.github/pull/1345))
- update typos to 1.52.1 ([#1347](https://github.com/monumental-archive/.github/pull/1347))
- pass the job token to the links check ([#1366](https://github.com/monumental-archive/.github/pull/1366))
- update jdx/mise to 2026.11.6 ([#1367](https://github.com/monumental-archive/.github/pull/1367))
- declare release-lab's continuous stream on the roster ([#1368](https://github.com/monumental-archive/.github/pull/1368))
- drop ref-version-mismatch on the signer's pins ([#1369](https://github.com/monumental-archive/.github/pull/1369))
- install a named tool list in every release job ([#1370](https://github.com/monumental-archive/.github/pull/1370))
- check npm package links against the registry ([#1390](https://github.com/monumental-archive/.github/pull/1390))
- pin cargo-auditable in its prebuilt github: form ([#1387](https://github.com/monumental-archive/.github/pull/1387))
- move the zenodo client into a tested mint-doi helper ([#1388](https://github.com/monumental-archive/.github/pull/1388))
- judge each crate on its own in audit:semver ([#1391](https://github.com/monumental-archive/.github/pull/1391))

## [1.68.4](https://github.com/monumental-archive/.github/compare/v1.68.3...v1.68.4) - 2026-11-16

### Fixed

- make the pgrx upgrade proof read the catalog ([#1326](https://github.com/monumental-archive/.github/pull/1326))

## [1.68.3](https://github.com/monumental-archive/.github/compare/v1.68.2...v1.68.3) - 2026-11-16

### Fixed

- update first-party canon ([#1320](https://github.com/monumental-archive/.github/pull/1320))
- mint the tag first and name a workflows refusal ([#1323](https://github.com/monumental-archive/.github/pull/1323))
- update jdx/mise to 2026.11.5 ([#1325](https://github.com/monumental-archive/.github/pull/1325))

### Documentation

- say both archetypes bear build and dependency evidence ([#1319](https://github.com/monumental-archive/.github/pull/1319))

## [1.68.2](https://github.com/monumental-archive/.github/compare/v1.68.1...v1.68.2) - 2026-11-16

### Fixed

- update first-party canon ([#1315](https://github.com/monumental-archive/.github/pull/1315))
- declare the dependency track on the db ([#1317](https://github.com/monumental-archive/.github/pull/1317))
- update monumental-archive/stele to v0.22.3 ([#1318](https://github.com/monumental-archive/.github/pull/1318))

## [1.68.1](https://github.com/monumental-archive/.github/compare/v1.68.0...v1.68.1) - 2026-11-15

### Fixed

- update monumental-archive/stele to v0.22.2 ([#1313](https://github.com/monumental-archive/.github/pull/1313))

## [1.68.0](https://github.com/monumental-archive/.github/compare/v1.67.4...v1.68.0) - 2026-11-15

### Added

- ship one image layout and prove both consumers ([#1305](https://github.com/monumental-archive/.github/pull/1305))
- strip with a debug sibling, pack once, state the floor ([#1312](https://github.com/monumental-archive/.github/pull/1312))

### Fixed

- rule the struct-field pattern pair for the new lint ([#1300](https://github.com/monumental-archive/.github/pull/1300))
- render the ghcr shield of a continuous publisher ([#1306](https://github.com/monumental-archive/.github/pull/1306))
- publish per cargo's key, exclude only compiles ([#1307](https://github.com/monumental-archive/.github/pull/1307))
- publish the decisions where the level judge reads ([#1309](https://github.com/monumental-archive/.github/pull/1309))
- apply registry tags last, after attach ([#1308](https://github.com/monumental-archive/.github/pull/1308))
- ship only the crates crates.io will receive ([#1311](https://github.com/monumental-archive/.github/pull/1311))

### Documentation

- record the audit token's issues read grant ([#1304](https://github.com/monumental-archive/.github/pull/1304))

## [1.67.4](https://github.com/monumental-archive/.github/compare/v1.67.3...v1.67.4) - 2026-11-15

### Fixed

- update monumental-archive/signer to dd3d082 ([#1295](https://github.com/monumental-archive/.github/pull/1295))

## [1.67.3](https://github.com/monumental-archive/.github/compare/v1.67.2...v1.67.3) - 2026-11-15

### Fixed

- correct the db repo's floor and roster reason ([#1275](https://github.com/monumental-archive/.github/pull/1275))
- name the call a refused release-pr step died on ([#1270](https://github.com/monumental-archive/.github/pull/1270))
- reconcile each signer certificate with a signing ([#1271](https://github.com/monumental-archive/.github/pull/1271))
- name the signer by the canon's owner ([#1284](https://github.com/monumental-archive/.github/pull/1284))
- restore the gate's go cache only on an exact key ([#1287](https://github.com/monumental-archive/.github/pull/1287))
- run the pre-push gate as a script so it is never skipped ([#1282](https://github.com/monumental-archive/.github/pull/1282))
- pre-set only org-level answers in the bestpractices stub ([#1289](https://github.com/monumental-archive/.github/pull/1289))
- update monumental-archive/signer to 3dc4846 ([#1292](https://github.com/monumental-archive/.github/pull/1292))
- call a fuzz probe failure stale only when it is ([#1294](https://github.com/monumental-archive/.github/pull/1294))

### Documentation

- state stub permission grants in the caller's terms ([#1286](https://github.com/monumental-archive/.github/pull/1286))
- commit to crediting vulnerability reporters ([#1293](https://github.com/monumental-archive/.github/pull/1293))

## [1.67.2](https://github.com/monumental-archive/.github/compare/v1.67.1...v1.67.2) - 2026-11-15

### Fixed

- update first-party canon ([#1259](https://github.com/monumental-archive/.github/pull/1259))
- update monumental-archive/signer to 1b66989 ([#1266](https://github.com/monumental-archive/.github/pull/1266))
- mint a version doi for every licence the tree states ([#1255](https://github.com/monumental-archive/.github/pull/1255))
- watch fulcio's certificate log, not rekor ([#1254](https://github.com/monumental-archive/.github/pull/1254))
- say no verdict when the compare never ran ([#1265](https://github.com/monumental-archive/.github/pull/1265))
- never open or keep a Release PR from a stale plan ([#1268](https://github.com/monumental-archive/.github/pull/1268))
- roster the ledger on the source track (#1264) ([#1269](https://github.com/monumental-archive/.github/pull/1269))

### Documentation

- point the project links at the org ([#1267](https://github.com/monumental-archive/.github/pull/1267))

## [1.67.1](https://github.com/monumental-archive/.github/compare/v1.67.0...v1.67.1) - 2026-11-15

### Fixed

- update monumental-archive/signer to 3ede177 ([#1244](https://github.com/monumental-archive/.github/pull/1244))
- skip short commit shas in the delivered typos config ([#1252](https://github.com/monumental-archive/.github/pull/1252))
- leave pg-schema snapshots out of lint:sql and fix:sql ([#1253](https://github.com/monumental-archive/.github/pull/1253))
- accept a posix exit-trap guard with no waiver ([#1256](https://github.com/monumental-archive/.github/pull/1256))

## [1.67.0](https://github.com/monumental-archive/.github/compare/v1.66.0...v1.67.0) - 2026-11-15

### Added

- hold the security records to the live org ([#1239](https://github.com/monumental-archive/.github/pull/1239))

### Fixed

- stop the local gate at the tree it runs in ([#1234](https://github.com/monumental-archive/.github/pull/1234))
- fail an EXIT-trapped script that never reached its end ([#1238](https://github.com/monumental-archive/.github/pull/1238))
- print where a hung monitor is stuck ([#1211](https://github.com/monumental-archive/.github/pull/1211))
- refuse go-binary beside a plan-emitting class ([#1242](https://github.com/monumental-archive/.github/pull/1242))
- drop stale-action-refs findings on the signer in the audit ([#1243](https://github.com/monumental-archive/.github/pull/1243))

## [1.66.0](https://github.com/monumental-archive/.github/compare/v1.65.0...v1.66.0) - 2026-11-14

### Added

- pin every tracked file under vendor/ with lint:vendored ([#1221](https://github.com/monumental-archive/.github/pull/1221))
- lint the lock against the declared release platforms ([#1227](https://github.com/monumental-archive/.github/pull/1227))
- ship the security-release stub and the hold label ([#1226](https://github.com/monumental-archive/.github/pull/1226))
- audit each mise.lock against a fresh mise lock ([#1231](https://github.com/monumental-archive/.github/pull/1231))
- check pgrx sql surfaces against their snapshot ([#1223](https://github.com/monumental-archive/.github/pull/1223))

### Fixed

- update first-party canon ([#1192](https://github.com/monumental-archive/.github/pull/1192))
- update jdx/mise to 2026.11.4 ([#1193](https://github.com/monumental-archive/.github/pull/1193))
- update monumental-archive/stele to v0.22.0 ([#1206](https://github.com/monumental-archive/.github/pull/1206))
- pin pgrx headers to the image's server version ([#1207](https://github.com/monumental-archive/.github/pull/1207))
- write checksums.txt outside the directory it hashes ([#1208](https://github.com/monumental-archive/.github/pull/1208))
- skip the release age for go patch updates ([#1209](https://github.com/monumental-archive/.github/pull/1209))
- group pull request runs by number, never cancel main ([#1210](https://github.com/monumental-archive/.github/pull/1210))
- turn off dependabot security updates, keep alerts ([#1212](https://github.com/monumental-archive/.github/pull/1212))
- name each lint's fixer and document hand-made bumps ([#1214](https://github.com/monumental-archive/.github/pull/1214))
- drop the wasm-pack registry correction ([#1217](https://github.com/monumental-archive/.github/pull/1217))
- red a Best Practices entry bound to another repository ([#1219](https://github.com/monumental-archive/.github/pull/1219))
- wait out a registry 404, fail fast on anything else ([#1220](https://github.com/monumental-archive/.github/pull/1220))
- reconcile the org listing against the roster by name ([#1222](https://github.com/monumental-archive/.github/pull/1222))
- drop the three exclusions that exclude nothing ([#1216](https://github.com/monumental-archive/.github/pull/1216))
- pin the aqua registry to the corrected file ([#1229](https://github.com/monumental-archive/.github/pull/1229))
- skip crates already on the index when publishing ([#1230](https://github.com/monumental-archive/.github/pull/1230))

### Documentation

- stop naming a lab release as a gate ([#1200](https://github.com/monumental-archive/.github/pull/1200))
- state grants in stubs, never the callee's internals ([#1215](https://github.com/monumental-archive/.github/pull/1215))
- stop naming the dropped exclusions in audit:links ([#1228](https://github.com/monumental-archive/.github/pull/1228))

### Testing

- thread mise's data directory through the pgrx fixture ([#1205](https://github.com/monumental-archive/.github/pull/1205))

## [1.65.0](https://github.com/monumental-archive/.github/compare/v1.64.4...v1.65.0) - 2026-11-14

### Added

- pin stele v0.21.0 and name what a registry holds ([#1187](https://github.com/monumental-archive/.github/pull/1187))
- let a fixed main release itself ([#1184](https://github.com/monumental-archive/.github/pull/1184))

### Fixed

- rename the tool cache so it is saved with the toolchains ([#1182](https://github.com/monumental-archive/.github/pull/1182))
- update first-party canon ([#1183](https://github.com/monumental-archive/.github/pull/1183))

## [1.64.4](https://github.com/monumental-archive/.github/compare/v1.64.3...v1.64.4) - 2026-11-14

### Fixed

- run the coverage upload where no pgrx leg runs ([#1176](https://github.com/monumental-archive/.github/pull/1176))

## [1.64.3](https://github.com/monumental-archive/.github/compare/v1.64.2...v1.64.3) - 2026-11-14

### Fixed

- render every shield and ask each issuer one way ([#1174](https://github.com/monumental-archive/.github/pull/1174))

## [1.64.2](https://github.com/monumental-archive/.github/compare/v1.64.1...v1.64.2) - 2026-11-14

### Fixed

- take the org level walk back off a personal token ([#1162](https://github.com/monumental-archive/.github/pull/1162))
- update monumental-archive/signer to 50c2de6 ([#1170](https://github.com/monumental-archive/.github/pull/1170))
- give the org walks a budget of their own ([#1171](https://github.com/monumental-archive/.github/pull/1171))
- ask crates.io by name and derive the pgrx image ([#1172](https://github.com/monumental-archive/.github/pull/1172))
- stop rebuilding pgrx and rust toolchains every job ([#1173](https://github.com/monumental-archive/.github/pull/1173))

### Documentation

- record that an expect depends on the clippy config ([#1159](https://github.com/monumental-archive/.github/pull/1159))

## [1.64.1](https://github.com/monumental-archive/.github/compare/v1.64.0...v1.64.1) - 2026-11-14

### Fixed

- let the population walks see the private member ([#1154](https://github.com/monumental-archive/.github/pull/1154))
- update the postgres base images to the november minors ([#1156](https://github.com/monumental-archive/.github/pull/1156))

### Documentation

- record the actions binding on the required check ([#1158](https://github.com/monumental-archive/.github/pull/1158))

## [1.64.0](https://github.com/monumental-archive/.github/compare/v1.63.2...v1.64.0) - 2026-11-14

### Added

- run a pgrx extension one major per leg ([#1153](https://github.com/monumental-archive/.github/pull/1153))

### Fixed

- make a dead rekor monitor say so ([#1149](https://github.com/monumental-archive/.github/pull/1149))
- ask whether a base digest resolves by digest alone ([#1151](https://github.com/monumental-archive/.github/pull/1151))

## [1.63.2](https://github.com/monumental-archive/.github/compare/v1.63.1...v1.63.2) - 2026-11-13

### Fixed

- supply ICU's headers to a pgrx build on macOS ([#1137](https://github.com/monumental-archive/.github/pull/1137))
- initialise a pgrx Postgres one task at a time ([#1140](https://github.com/monumental-archive/.github/pull/1140))

## [1.63.1](https://github.com/monumental-archive/.github/compare/v1.63.0...v1.63.1) - 2026-11-13

### Fixed

- disable exhaustruct's successor in the Go stub ([#1133](https://github.com/monumental-archive/.github/pull/1133))
- update monumental-archive/signer to 0ea8f64 ([#1135](https://github.com/monumental-archive/.github/pull/1135))
- give coverage a Postgres and the pin a short title ([#1136](https://github.com/monumental-archive/.github/pull/1136))

## [1.63.0](https://github.com/monumental-archive/.github/compare/v1.62.0...v1.63.0) - 2026-11-13

### Added

- catch a machine running behind the toolchain CI uses ([#1129](https://github.com/monumental-archive/.github/pull/1129))

### Fixed

- update first-party canon ([#1130](https://github.com/monumental-archive/.github/pull/1130))

## [1.62.0](https://github.com/monumental-archive/.github/compare/v1.61.1...v1.62.0) - 2026-11-13

### Added

- run the gate for the merge queue ([#1117](https://github.com/monumental-archive/.github/pull/1117))
- make the merge queue the org's baseline ([#1127](https://github.com/monumental-archive/.github/pull/1127))

### Fixed

- update monumental-archive/signer to acd15d0 ([#920](https://github.com/monumental-archive/.github/pull/920))
- update aqua:google/osv-scanner to 2.5.1 ([#919](https://github.com/monumental-archive/.github/pull/919))
- update rumdl to 0.2.56 ([#921](https://github.com/monumental-archive/.github/pull/921))
- update rumdl to 0.2.58 ([#923](https://github.com/monumental-archive/.github/pull/923))
- update aqua:golangci/golangci-lint to 2.13.0 ([#924](https://github.com/monumental-archive/.github/pull/924))
- update aqua:golangci/golangci-lint to 2.13.1 ([#925](https://github.com/monumental-archive/.github/pull/925))
- update ruff to 0.16.4 ([#926](https://github.com/monumental-archive/.github/pull/926))
- update lefthook to 2.1.11 ([#927](https://github.com/monumental-archive/.github/pull/927))
- update github/codeql-action to v4.37.8 ([#928](https://github.com/monumental-archive/.github/pull/928))
- update monumental-archive/signer to 9c52c01 ([#929](https://github.com/monumental-archive/.github/pull/929))
- update rumdl to 0.2.60 ([#930](https://github.com/monumental-archive/.github/pull/930))
- update jdx/mise to 2026.8.11 ([#931](https://github.com/monumental-archive/.github/pull/931))
- lock file maintenance ([#932](https://github.com/monumental-archive/.github/pull/932))
- update jdx/mise to 2026.8.12 ([#933](https://github.com/monumental-archive/.github/pull/933))
- update postgres to 5d1d70e ([#935](https://github.com/monumental-archive/.github/pull/935))
- update postgres to 1c59e2c ([#934](https://github.com/monumental-archive/.github/pull/934))
- update postgres to 185c7c7 ([#937](https://github.com/monumental-archive/.github/pull/937))
- update postgres to 051f7b7 ([#936](https://github.com/monumental-archive/.github/pull/936))
- update postgres to bb3e1a5 ([#938](https://github.com/monumental-archive/.github/pull/938))
- update aqua:astral-sh/uv to 0.12.6 ([#939](https://github.com/monumental-archive/.github/pull/939))
- update postgres to 67f4172 ([#944](https://github.com/monumental-archive/.github/pull/944))
- update monumental-archive/signer to 8018458 ([#945](https://github.com/monumental-archive/.github/pull/945))
- update postgres to 4ef4dbc ([#943](https://github.com/monumental-archive/.github/pull/943))
- update postgres to 156f0b2 ([#946](https://github.com/monumental-archive/.github/pull/946))
- update postgres to f1c3376 ([#947](https://github.com/monumental-archive/.github/pull/947))
- update aqua:astral-sh/uv to 0.12.7 ([#951](https://github.com/monumental-archive/.github/pull/951))
- update postgres to 9b1d34a ([#954](https://github.com/monumental-archive/.github/pull/954))
- update aqua:golangci/golangci-lint to 2.13.2 ([#952](https://github.com/monumental-archive/.github/pull/952))
- update github/codeql-action to v4.37.9 ([#948](https://github.com/monumental-archive/.github/pull/948))
- update editorconfig-checker to 3.11.2 ([#940](https://github.com/monumental-archive/.github/pull/940))
- update jdx/mise to 2026.8.14 ([#941](https://github.com/monumental-archive/.github/pull/941))
- update lefthook to 2.1.12 ([#955](https://github.com/monumental-archive/.github/pull/955))
- update ruff to 0.16.5 ([#949](https://github.com/monumental-archive/.github/pull/949))
- update rumdl to 0.2.62 ([#950](https://github.com/monumental-archive/.github/pull/950))
- update jdx/mise-action to v4.3.0 ([#942](https://github.com/monumental-archive/.github/pull/942))
- update shfmt to 3.14.0 ([#956](https://github.com/monumental-archive/.github/pull/956))
- update typos to 1.49.1 ([#953](https://github.com/monumental-archive/.github/pull/953))
- update jdx/mise to 2026.8.15 ([#957](https://github.com/monumental-archive/.github/pull/957))
- update aqua:astral-sh/uv to 0.12.8 ([#959](https://github.com/monumental-archive/.github/pull/959))
- update jdx/mise to 2026.8.16 ([#960](https://github.com/monumental-archive/.github/pull/960))
- update jdx/mise to 2026.9.0 ([#961](https://github.com/monumental-archive/.github/pull/961))
- update typos to 1.50.1 ([#962](https://github.com/monumental-archive/.github/pull/962))
- update aqua:astral-sh/uv to 0.12.9 ([#963](https://github.com/monumental-archive/.github/pull/963))
- update jdx/mise to 2026.9.1 ([#964](https://github.com/monumental-archive/.github/pull/964))
- update rumdl to 0.2.63 ([#965](https://github.com/monumental-archive/.github/pull/965))
- update rumdl to 0.2.64 ([#966](https://github.com/monumental-archive/.github/pull/966))
- update editorconfig-checker to 3.11.3 ([#967](https://github.com/monumental-archive/.github/pull/967))
- update ruff to 0.16.6 ([#968](https://github.com/monumental-archive/.github/pull/968))
- update aqua:astral-sh/uv to 0.12.10 ([#970](https://github.com/monumental-archive/.github/pull/970))
- update rumdl to 0.2.65 ([#971](https://github.com/monumental-archive/.github/pull/971))
- update rumdl to 0.2.66 ([#972](https://github.com/monumental-archive/.github/pull/972))
- update aqua:taiki-e/cargo-llvm-cov to 0.9.1 ([#973](https://github.com/monumental-archive/.github/pull/973))
- update rumdl to 0.2.67 ([#975](https://github.com/monumental-archive/.github/pull/975))
- update shfmt to 3.14.1 ([#974](https://github.com/monumental-archive/.github/pull/974))
- lock file maintenance ([#976](https://github.com/monumental-archive/.github/pull/976))
- update rumdl to 0.2.68 ([#977](https://github.com/monumental-archive/.github/pull/977))
- update jdx/mise to 2026.9.2 ([#978](https://github.com/monumental-archive/.github/pull/978))
- update jdx/mise to 2026.9.3 ([#979](https://github.com/monumental-archive/.github/pull/979))
- update aqua:astral-sh/uv to 0.12.11 ([#980](https://github.com/monumental-archive/.github/pull/980))
- update rumdl to 0.2.69 ([#981](https://github.com/monumental-archive/.github/pull/981))
- update github/codeql-action to v4.38.0 ([#982](https://github.com/monumental-archive/.github/pull/982))
- update monumental-archive/signer to 324ef8c ([#983](https://github.com/monumental-archive/.github/pull/983))
- update aqua:astral-sh/uv to 0.12.12 ([#984](https://github.com/monumental-archive/.github/pull/984))
- update jdx/mise to 2026.9.4 ([#985](https://github.com/monumental-archive/.github/pull/985))
- update aqua:astral-sh/uv to 0.12.13 ([#986](https://github.com/monumental-archive/.github/pull/986))
- update jdx/mise to 2026.9.5 ([#988](https://github.com/monumental-archive/.github/pull/988))
- update ruff to 0.16.7 ([#987](https://github.com/monumental-archive/.github/pull/987))
- update rumdl to 0.2.71 ([#989](https://github.com/monumental-archive/.github/pull/989))
- update rumdl to 0.2.73 ([#990](https://github.com/monumental-archive/.github/pull/990))
- update jdx/mise to 2026.9.6 ([#992](https://github.com/monumental-archive/.github/pull/992))
- update jdx/mise to 2026.9.7 ([#993](https://github.com/monumental-archive/.github/pull/993))
- update aqua:google/osv-scanner to 2.6.0 ([#994](https://github.com/monumental-archive/.github/pull/994))
- update lefthook to 2.1.14 ([#995](https://github.com/monumental-archive/.github/pull/995))
- update jdx/mise to 2026.9.8 ([#996](https://github.com/monumental-archive/.github/pull/996))
- update codecov/codecov-action to v7.1.0 ([#998](https://github.com/monumental-archive/.github/pull/998))
- update aqua:astral-sh/uv to 0.12.14 ([#997](https://github.com/monumental-archive/.github/pull/997))
- update aqua:astral-sh/uv to 0.12.15 ([#1000](https://github.com/monumental-archive/.github/pull/1000))
- update jdx/mise to 2026.9.9 ([#999](https://github.com/monumental-archive/.github/pull/999))
- update jdx/mise to 2026.9.10 ([#1002](https://github.com/monumental-archive/.github/pull/1002))
- update codecov/codecov-action to v7.1.1 ([#1004](https://github.com/monumental-archive/.github/pull/1004))
- update aqua:astral-sh/uv to 0.12.16 ([#1005](https://github.com/monumental-archive/.github/pull/1005))
- update monumental-archive/signer to ac555a3 ([#1007](https://github.com/monumental-archive/.github/pull/1007))
- update github/codeql-action to v4.38.1 ([#1008](https://github.com/monumental-archive/.github/pull/1008))
- update aqua:astral-sh/uv to 0.12.17 ([#1009](https://github.com/monumental-archive/.github/pull/1009))
- update jdx/mise to 2026.9.11 ([#1006](https://github.com/monumental-archive/.github/pull/1006))
- update postgres to 539ceaa ([#1011](https://github.com/monumental-archive/.github/pull/1011))
- update postgres to 3725f4e ([#1013](https://github.com/monumental-archive/.github/pull/1013))
- update postgres to dcc2ca9 ([#1014](https://github.com/monumental-archive/.github/pull/1014))
- update postgres to 639ab7c ([#1012](https://github.com/monumental-archive/.github/pull/1012))
- update postgres to efedf35 ([#1015](https://github.com/monumental-archive/.github/pull/1015))
- update rumdl to 0.2.74 ([#1010](https://github.com/monumental-archive/.github/pull/1010))
- update ruff to 0.16.8 ([#1003](https://github.com/monumental-archive/.github/pull/1003))
- update jdx/mise to 2026.9.12 ([#1016](https://github.com/monumental-archive/.github/pull/1016))
- update typos to 1.50.2 ([#1001](https://github.com/monumental-archive/.github/pull/1001))
- update rumdl to 0.2.75 ([#1017](https://github.com/monumental-archive/.github/pull/1017))
- lock file maintenance ([#1018](https://github.com/monumental-archive/.github/pull/1018))
- update aqua:astral-sh/uv to 0.12.18 ([#1019](https://github.com/monumental-archive/.github/pull/1019))
- update rumdl to 0.2.76 ([#1020](https://github.com/monumental-archive/.github/pull/1020))
- update rumdl to 0.2.77 ([#1021](https://github.com/monumental-archive/.github/pull/1021))
- update monumental-archive/signer to b09e968 ([#1022](https://github.com/monumental-archive/.github/pull/1022))
- update postgres to 1a6ab3f ([#1024](https://github.com/monumental-archive/.github/pull/1024))
- update postgres to 5a5a84b ([#1023](https://github.com/monumental-archive/.github/pull/1023))
- update postgres to 724292d ([#1025](https://github.com/monumental-archive/.github/pull/1025))
- update postgres to d74eeac ([#1027](https://github.com/monumental-archive/.github/pull/1027))
- update postgres to c2427de ([#1026](https://github.com/monumental-archive/.github/pull/1026))
- update aqua:astral-sh/uv to 0.12.19 ([#1028](https://github.com/monumental-archive/.github/pull/1028))
- update github/codeql-action to v4.38.2 ([#1029](https://github.com/monumental-archive/.github/pull/1029))
- update jdx/mise to 2026.9.13 ([#1030](https://github.com/monumental-archive/.github/pull/1030))
- update ruff to 0.16.9 ([#1031](https://github.com/monumental-archive/.github/pull/1031))
- update typos to 1.50.3 ([#1033](https://github.com/monumental-archive/.github/pull/1033))
- update aqua:golangci/golangci-lint to 2.14.0 ([#1032](https://github.com/monumental-archive/.github/pull/1032))
- update jdx/mise to 2026.9.15 ([#1034](https://github.com/monumental-archive/.github/pull/1034))
- lock file maintenance ([#1035](https://github.com/monumental-archive/.github/pull/1035))
- update aqua:astral-sh/uv to 0.12.20 ([#1038](https://github.com/monumental-archive/.github/pull/1038))
- update aqua:astral-sh/uv to 0.12.21 ([#1039](https://github.com/monumental-archive/.github/pull/1039))
- update lefthook to 2.1.15 ([#1040](https://github.com/monumental-archive/.github/pull/1040))
- update rumdl to 0.2.78 ([#1041](https://github.com/monumental-archive/.github/pull/1041))
- update python to 3.14.8 ([#1042](https://github.com/monumental-archive/.github/pull/1042))
- update trivy to 0.75.0 ([#1043](https://github.com/monumental-archive/.github/pull/1043))
- update ruff to 0.16.10 ([#1045](https://github.com/monumental-archive/.github/pull/1045))
- update lefthook to 2.1.16 ([#1044](https://github.com/monumental-archive/.github/pull/1044))
- update aqua:astral-sh/uv to 0.12.22 ([#1046](https://github.com/monumental-archive/.github/pull/1046))
- update pipx:sqlfluff to 4.4.0 ([#1047](https://github.com/monumental-archive/.github/pull/1047))
- update aqua:astral-sh/uv to 0.12.23 ([#1048](https://github.com/monumental-archive/.github/pull/1048))
- update cargo-semver-checks to v0.51.0 ([#1049](https://github.com/monumental-archive/.github/pull/1049))
- lock file maintenance ([#1050](https://github.com/monumental-archive/.github/pull/1050))
- update lefthook to 2.1.17 ([#1051](https://github.com/monumental-archive/.github/pull/1051))
- update postgres to 5a05f61 ([#1053](https://github.com/monumental-archive/.github/pull/1053))
- update postgres to 0ea6700 ([#1052](https://github.com/monumental-archive/.github/pull/1052))
- update postgres to 3645570 ([#1054](https://github.com/monumental-archive/.github/pull/1054))
- update postgres to afc7e2d ([#1055](https://github.com/monumental-archive/.github/pull/1055))
- update postgres to d4a8e1f ([#1056](https://github.com/monumental-archive/.github/pull/1056))
- update typos to 1.51.0 ([#1057](https://github.com/monumental-archive/.github/pull/1057))
- update monumental-archive/signer to 62c42e8 ([#1058](https://github.com/monumental-archive/.github/pull/1058))
- update actions/download-artifact to v8.0.2 ([#1059](https://github.com/monumental-archive/.github/pull/1059))
- update postgres to 2d2b899 ([#1060](https://github.com/monumental-archive/.github/pull/1060))
- update postgres to 74935e7 ([#1062](https://github.com/monumental-archive/.github/pull/1062))
- update postgres to 14bfab5 ([#1061](https://github.com/monumental-archive/.github/pull/1061))
- update postgres to c961aa2 ([#1063](https://github.com/monumental-archive/.github/pull/1063))
- update postgres to ca0bd48 ([#1064](https://github.com/monumental-archive/.github/pull/1064))
- update github/codeql-action to v4.38.3 ([#1066](https://github.com/monumental-archive/.github/pull/1066))
- update actions/upload-artifact to v7.0.2 ([#1065](https://github.com/monumental-archive/.github/pull/1065))
- update rumdl to 0.2.79 ([#1067](https://github.com/monumental-archive/.github/pull/1067))
- update aqua:astral-sh/uv to 0.13.0 ([#1068](https://github.com/monumental-archive/.github/pull/1068))
- update lefthook to 2.2.1 ([#1069](https://github.com/monumental-archive/.github/pull/1069))
- update ruff to 0.17.0 ([#1071](https://github.com/monumental-archive/.github/pull/1071))
- update python to 3.15.0 ([#1070](https://github.com/monumental-archive/.github/pull/1070))
- update aqua:google/osv-scanner to 2.7.0 ([#1073](https://github.com/monumental-archive/.github/pull/1073))
- update monumental-archive/signer to 639cefb ([#1075](https://github.com/monumental-archive/.github/pull/1075))
- update create-github-app-token to v3.3.0 ([#1077](https://github.com/monumental-archive/.github/pull/1077))
- update lefthook to 2.2.2 ([#1076](https://github.com/monumental-archive/.github/pull/1076))
- update ossf/scorecard-action to v2.5.0 ([#1074](https://github.com/monumental-archive/.github/pull/1074))
- update jdx/mise to 2026.9.16 ([#1036](https://github.com/monumental-archive/.github/pull/1036))
- lock file maintenance ([#1072](https://github.com/monumental-archive/.github/pull/1072))
- update aqua:astral-sh/uv to 0.13.1 ([#1079](https://github.com/monumental-archive/.github/pull/1079))
- update trivy to 0.76.0 ([#1081](https://github.com/monumental-archive/.github/pull/1081))
- update jdx/mise to 2026.10.10 ([#1080](https://github.com/monumental-archive/.github/pull/1080))
- update monumental-archive/signer to aa070b2 ([#1082](https://github.com/monumental-archive/.github/pull/1082))
- update jdx/mise to 2026.10.11 ([#1083](https://github.com/monumental-archive/.github/pull/1083))
- update ruff to 0.17.1 ([#1084](https://github.com/monumental-archive/.github/pull/1084))
- update github/codeql-action to v4.39.0 ([#1085](https://github.com/monumental-archive/.github/pull/1085))
- update aqua:golangci/golangci-lint to 2.15.0 ([#1086](https://github.com/monumental-archive/.github/pull/1086))
- update jdx/mise to 2026.10.12 ([#1087](https://github.com/monumental-archive/.github/pull/1087))
- update rumdl to 0.3.0 ([#1088](https://github.com/monumental-archive/.github/pull/1088))
- update jdx/mise to 2026.10.13 ([#1089](https://github.com/monumental-archive/.github/pull/1089))
- update jdx/mise to 2026.10.14 ([#1090](https://github.com/monumental-archive/.github/pull/1090))
- lock file maintenance ([#1091](https://github.com/monumental-archive/.github/pull/1091))
- update jdx/mise to 2026.10.15 ([#1092](https://github.com/monumental-archive/.github/pull/1092))
- update aqua:astral-sh/uv to 0.13.2 ([#1093](https://github.com/monumental-archive/.github/pull/1093))
- update aqua:astral-sh/uv to 0.13.3 ([#1094](https://github.com/monumental-archive/.github/pull/1094))
- update aqua:astral-sh/uv to 0.13.4 ([#1095](https://github.com/monumental-archive/.github/pull/1095))
- update aqua:sigstore/cosign to 3.1.4 ([#1096](https://github.com/monumental-archive/.github/pull/1096))
- update aqua:sigstore/gitsign to 0.18.0 ([#1097](https://github.com/monumental-archive/.github/pull/1097))
- update jdx/mise to 2026.10.17 ([#1098](https://github.com/monumental-archive/.github/pull/1098))
- update python to 3.15.1 ([#1099](https://github.com/monumental-archive/.github/pull/1099))
- update github/codeql-action to v4.39.1 ([#1101](https://github.com/monumental-archive/.github/pull/1101))
- update monumental-archive/signer to deecf02 ([#1102](https://github.com/monumental-archive/.github/pull/1102))
- update trivy to 0.76.1 ([#1100](https://github.com/monumental-archive/.github/pull/1100))
- update aqua:astral-sh/uv to 0.13.5 ([#1103](https://github.com/monumental-archive/.github/pull/1103))
- update ruff to 0.17.2 ([#1104](https://github.com/monumental-archive/.github/pull/1104))
- update jdx/mise to 2026.10.18 ([#1105](https://github.com/monumental-archive/.github/pull/1105))
- update jdx/mise to 2026.10.19 ([#1106](https://github.com/monumental-archive/.github/pull/1106))
- update monumental-archive/signer to da6af99 ([#1108](https://github.com/monumental-archive/.github/pull/1108))
- let actionlint pass the ubuntu-26.04 runner labels ([#1111](https://github.com/monumental-archive/.github/pull/1111))
- update aqua:astral-sh/uv to 0.13.7 ([#1109](https://github.com/monumental-archive/.github/pull/1109))
- move to editorconfig-checker 4 and its new name ([#1110](https://github.com/monumental-archive/.github/pull/1110))
- update github/codeql-action to v4.39.3 ([#1114](https://github.com/monumental-archive/.github/pull/1114))
- update committed to 1.1.12 ([#1113](https://github.com/monumental-archive/.github/pull/1113))
- spell pinact's long flags with two dashes ([#1107](https://github.com/monumental-archive/.github/pull/1107))
- give the gate job a thirty-minute timeout ([#1112](https://github.com/monumental-archive/.github/pull/1112))
- update ubuntu to 26.04 ([#1078](https://github.com/monumental-archive/.github/pull/1078))
- update jdx/mise-action to v5.2.6 ([#1037](https://github.com/monumental-archive/.github/pull/1037))
- move to zizmor 1.32 and keep local workflow calls ([#1115](https://github.com/monumental-archive/.github/pull/1115))
- update python to 3.15.2 ([#1118](https://github.com/monumental-archive/.github/pull/1118))
- update ruff to 0.17.4 ([#1119](https://github.com/monumental-archive/.github/pull/1119))
- update rumdl to 0.3.2 ([#1121](https://github.com/monumental-archive/.github/pull/1121))
- update trivy to 0.76.2 ([#1122](https://github.com/monumental-archive/.github/pull/1122))
- update jdx/mise to 2026.11.3 ([#1123](https://github.com/monumental-archive/.github/pull/1123))
- update pipx:reuse to 6.3.0 ([#1124](https://github.com/monumental-archive/.github/pull/1124))
- update pipx:sqlfluff to 4.5.0 ([#1125](https://github.com/monumental-archive/.github/pull/1125))
- update typos to 1.52.0 ([#1126](https://github.com/monumental-archive/.github/pull/1126))
- update jdx/mise-action to v5.2.7 ([#1120](https://github.com/monumental-archive/.github/pull/1120))
- judge only the subject of a queued squash commit ([#1128](https://github.com/monumental-archive/.github/pull/1128))
- update aqua:suzuki-shunsuke/pinact to 5.0.2 ([#991](https://github.com/monumental-archive/.github/pull/991))

## [1.61.1](https://github.com/monumental-archive/.github/compare/v1.61.0...v1.61.1) - 2026-08-24

### Fixed

- let fix:rust write the tree it formatted (#892) ([#906](https://github.com/monumental-archive/.github/pull/906))
- lock file maintenance ([#909](https://github.com/monumental-archive/.github/pull/909))
- name the org in every registry curl (#907) ([#910](https://github.com/monumental-archive/.github/pull/910))
- let derive-badges say what it found (#905) ([#913](https://github.com/monumental-archive/.github/pull/913))
- let citation.sh say which field is missing (#911) ([#915](https://github.com/monumental-archive/.github/pull/915))
- say why npm could not use trusted publishing (#907) ([#914](https://github.com/monumental-archive/.github/pull/914))

## [1.61.0](https://github.com/monumental-archive/.github/compare/v1.60.0...v1.61.0) - 2026-08-24

### Added

- add the wasm-pack arch correction and audit (#811) ([#870](https://github.com/monumental-archive/.github/pull/870))
- record and guard the org-wide grant model (#751) ([#853](https://github.com/monumental-archive/.github/pull/853))
- run the scaffold as a repository in the gate (#777) ([#877](https://github.com/monumental-archive/.github/pull/877))
- report classic branch protection as drift (#761) ([#874](https://github.com/monumental-archive/.github/pull/874))
- select the delivered aqua registry (#811) ([#882](https://github.com/monumental-archive/.github/pull/882))
- stage the committed arch correction (#854) ([#885](https://github.com/monumental-archive/.github/pull/885))
- correct the committed architecture (#854) ([#898](https://github.com/monumental-archive/.github/pull/898))
- refuse a [workspace.package] key nobody inherits (#863) ([#890](https://github.com/monumental-archive/.github/pull/890))
- report a repo's own rulesets as drift (#876) ([#897](https://github.com/monumental-archive/.github/pull/897))
- move to stele v0.20.0 and jsonx epoch 7 ([#901](https://github.com/monumental-archive/.github/pull/901))
- compile the declared MSRV at its pinned rustc (#820) ([#865](https://github.com/monumental-archive/.github/pull/865))
- compile the pgrx crate the gate never saw (#813) ([#900](https://github.com/monumental-archive/.github/pull/900))

### Fixed

- guard canon-only legs on identity, red on inputs (#738) ([#855](https://github.com/monumental-archive/.github/pull/855))
- scrub git's environment from the pgrx harness (#857) ([#869](https://github.com/monumental-archive/.github/pull/869))
- read installability from the release path's record ([#871](https://github.com/monumental-archive/.github/pull/871))
- let the canon track its own delivered rust configs ([#856](https://github.com/monumental-archive/.github/pull/856))
- guard canon-only lints on identity and file shape (#858) ([#879](https://github.com/monumental-archive/.github/pull/879))
- resolve a repo's own top-level message fields (#725) ([#873](https://github.com/monumental-archive/.github/pull/873))
- catch a gate measuring another belt (#867) ([#878](https://github.com/monumental-archive/.github/pull/878))
- declare the contents grant the tag job spends ([#883](https://github.com/monumental-archive/.github/pull/883))
- update monumental-archive/signer to 32fa844 ([#888](https://github.com/monumental-archive/.github/pull/888))
- refuse a nested mise run inside a task body (#764) ([#866](https://github.com/monumental-archive/.github/pull/866))
- resume from HEAD's tag, not from the plan's (#864) ([#889](https://github.com/monumental-archive/.github/pull/889))
- key the evidence by the digests consumers pull ([#887](https://github.com/monumental-archive/.github/pull/887))
- name the endpoint and grant on a failed read (#862) ([#895](https://github.com/monumental-archive/.github/pull/895))
- guard every fixer on what it rewrites (#860) ([#893](https://github.com/monumental-archive/.github/pull/893))
- hold the squash body to the commit canon (#880) ([#886](https://github.com/monumental-archive/.github/pull/886))
- map each ts extension to the js one tsc resolves (#868) ([#894](https://github.com/monumental-archive/.github/pull/894))
- lock file maintenance ([#902](https://github.com/monumental-archive/.github/pull/902))
- relock five tools onto their musl assets (#899) ([#903](https://github.com/monumental-archive/.github/pull/903))

### Testing

- table-test the release scripts' decisions (#772) ([#881](https://github.com/monumental-archive/.github/pull/881))

## [1.60.0](https://github.com/monumental-archive/.github/compare/v1.59.0...v1.60.0) - 2026-08-24

### Added

- split the crate-built image into its own evidence class ([#844](https://github.com/monumental-archive/.github/pull/844))
- require a root changelog in versioned repos (#742) ([#847](https://github.com/monumental-archive/.github/pull/847))
- emit the rust-crate plan and lint the join (#833) ([#861](https://github.com/monumental-archive/.github/pull/861))

### Fixed

- update first-party canon ([#835](https://github.com/monumental-archive/.github/pull/835))
- update postgres to 06cad38 ([#837](https://github.com/monumental-archive/.github/pull/837))
- update postgres to e384114 ([#838](https://github.com/monumental-archive/.github/pull/838))
- update postgres to 5f72c7b ([#839](https://github.com/monumental-archive/.github/pull/839))
- update postgres to e17e860 ([#840](https://github.com/monumental-archive/.github/pull/840))
- update postgres to 2fdfb9b ([#841](https://github.com/monumental-archive/.github/pull/841))
- update aqua:taiki-e/cargo-llvm-cov to 0.9.0 ([#842](https://github.com/monumental-archive/.github/pull/842))
- draw the org-wide walks from AUDIT_TOKEN (#749) ([#845](https://github.com/monumental-archive/.github/pull/845))
- count the clippy exclusions the run applied ([#846](https://github.com/monumental-archive/.github/pull/846))
- refuse a PR title ending in its own reference (#800) ([#848](https://github.com/monumental-archive/.github/pull/848))
- drop the GITHUB_TOKEN no release step reads (#741) ([#849](https://github.com/monumental-archive/.github/pull/849))
- catch the setup-* family's silent cache (#732) ([#851](https://github.com/monumental-archive/.github/pull/851))
- read every matcher a packageRule carries (#724) ([#852](https://github.com/monumental-archive/.github/pull/852))

## [1.59.0](https://github.com/monumental-archive/.github/compare/v1.58.11...v1.59.0) - 2026-08-21

### Added

- accept a discretionary atlas-token secret ([#831](https://github.com/monumental-archive/.github/pull/831))

## [1.58.11](https://github.com/monumental-archive/.github/compare/v1.58.10...v1.58.11) - 2026-08-21

### Fixed

- mint canon bumps under the topic canon ([#827](https://github.com/monumental-archive/.github/pull/827))

## [1.58.10](https://github.com/monumental-archive/.github/compare/v1.58.9...v1.58.10) - 2026-08-21

### Fixed

- judge pg-upgrade-path from installable predecessors ([#822](https://github.com/monumental-archive/.github/pull/822))

## [1.58.9](https://github.com/monumental-archive/.github/compare/v1.58.8...v1.58.9) - 2026-08-21

### Fixed

- derive the predecessor from what is installable ([#818](https://github.com/monumental-archive/.github/pull/818))

### Documentation

- name the image subject in the stranger recipe ([#817](https://github.com/monumental-archive/.github/pull/817))

## [1.58.8](https://github.com/monumental-archive/.github/compare/v1.58.7...v1.58.8) - 2026-08-21

### Fixed

- stop judging describe callbacks by their case count ([#814](https://github.com/monumental-archive/.github/pull/814))

## [1.58.7](https://github.com/monumental-archive/.github/compare/v1.58.6...v1.58.7) - 2026-08-21

### Fixed

- update aqua:astral-sh/uv to 0.12.5 ([#807](https://github.com/monumental-archive/.github/pull/807))

## [1.58.6](https://github.com/monumental-archive/.github/compare/v1.58.5...v1.58.6) - 2026-08-21

### Fixed

- update first-party canon ([#806](https://github.com/monumental-archive/.github/pull/806))

## [1.58.5](https://github.com/monumental-archive/.github/compare/v1.58.4...v1.58.5) - 2026-08-21

### Fixed

- shorten the psql guard, and keep it on one line ([#801](https://github.com/monumental-archive/.github/pull/801))

## [1.58.4](https://github.com/monumental-archive/.github/compare/v1.58.3...v1.58.4) - 2026-08-21

### Fixed

- turn noConditionalExpect off, all 8 were false (#788) (#797) ([#797](https://github.com/monumental-archive/.github/pull/797))

## [1.58.3](https://github.com/monumental-archive/.github/compare/v1.58.2...v1.58.3) - 2026-08-21

### Fixed

- exempt test files from two literal rules (#783) (#793) ([#793](https://github.com/monumental-archive/.github/pull/793))

## [1.58.2](https://github.com/monumental-archive/.github/compare/v1.58.1...v1.58.2) - 2026-08-21

### Fixed

- keep the generated psql guard inside 80 columns ([#794](https://github.com/monumental-archive/.github/pull/794))

## [1.58.1](https://github.com/monumental-archive/.github/compare/v1.58.0...v1.58.1) - 2026-08-21

### Fixed

- pin the LTO mode, the fourth determinism input (#778) ([#789](https://github.com/monumental-archive/.github/pull/789))

## [1.58.0](https://github.com/monumental-archive/.github/compare/v1.57.3...v1.58.0) - 2026-08-21

### Added

- declare the oci-image class's binary (#775) ([#785](https://github.com/monumental-archive/.github/pull/785))

## [1.57.3](https://github.com/monumental-archive/.github/compare/v1.57.2...v1.57.3) - 2026-08-21

### Fixed

- derive where the previous package tree is, once ([#781](https://github.com/monumental-archive/.github/pull/781))

## [1.57.2](https://github.com/monumental-archive/.github/compare/v1.57.1...v1.57.2) - 2026-08-21

### Fixed

- rule the two rules a database boundary breaks (#767) ([#774](https://github.com/monumental-archive/.github/pull/774))

## [1.57.1](https://github.com/monumental-archive/.github/compare/v1.57.0...v1.57.1) - 2026-08-21

### Fixed

- stop two biome safe fixes from breaking code (#758) ([#770](https://github.com/monumental-archive/.github/pull/770))

## [1.57.0](https://github.com/monumental-archive/.github/compare/v1.56.0...v1.57.0) - 2026-08-21

### Added

- give continuous a dependency commit point (#717) ([#765](https://github.com/monumental-archive/.github/pull/765))

### Fixed

- derive the pgrx upgrade baseline from the extension ([#766](https://github.com/monumental-archive/.github/pull/766))
- turn useLiteralKeys off, it contradicts a tsc dial (#759) ([#763](https://github.com/monumental-archive/.github/pull/763))

## [1.56.0](https://github.com/monumental-archive/.github/compare/v1.55.1...v1.56.0) - 2026-08-21

### Added

- verify a caller's first-party FROM before the build (#715) ([#755](https://github.com/monumental-archive/.github/pull/755))

### Fixed

- deliver the org shellcheck config (#696) ([#733](https://github.com/monumental-archive/.github/pull/733))

## [1.55.1](https://github.com/monumental-archive/.github/compare/v1.55.0...v1.55.1) - 2026-08-21

### Fixed

- apply a repo's domains to biome's nursery rules (#720) ([#744](https://github.com/monumental-archive/.github/pull/744))
- lint the whole workspace, crate by crate (#726) ([#750](https://github.com/monumental-archive/.github/pull/750))
- feed the badge the profile the gate measures ([#753](https://github.com/monumental-archive/.github/pull/753))

## [1.55.0](https://github.com/monumental-archive/.github/compare/v1.54.0...v1.55.0) - 2026-08-21

### Added

- collect a repo's own audit:* tasks (#704) ([#736](https://github.com/monumental-archive/.github/pull/736))
- declare edtf in the population, epoch and floors ([#739](https://github.com/monumental-archive/.github/pull/739))

### Fixed

- model the advisory subject in the subject budget ([#735](https://github.com/monumental-archive/.github/pull/735))
- authenticate the org walks and name the unreadable (#692) ([#730](https://github.com/monumental-archive/.github/pull/730))
- anchor the unattested-path marker at its cache step ([#729](https://github.com/monumental-archive/.github/pull/729))
- deliver the org TOML format (#691) ([#745](https://github.com/monumental-archive/.github/pull/745))
- retire the head -1 idiom in the thirteen sites ([#747](https://github.com/monumental-archive/.github/pull/747))
- derive adoption from the roster, not the listing (#693) ([#748](https://github.com/monumental-archive/.github/pull/748))

### Documentation

- name the delivered configs, not stubs that never existed (#689) ([#737](https://github.com/monumental-archive/.github/pull/737))
- record sqlfluff's two escapes and the noqa trap (#708) ([#740](https://github.com/monumental-archive/.github/pull/740))

## [1.54.0](https://github.com/monumental-archive/.github/compare/v1.53.1...v1.54.0) - 2026-08-21

### Added

- let a repo declare its biome domains (#695) ([#719](https://github.com/monumental-archive/.github/pull/719))
- check links and workflows in every repo (#681) ([#727](https://github.com/monumental-archive/.github/pull/727))

### Fixed

- lint:yaml is for YAML a human wrote (#718) ([#721](https://github.com/monumental-archive/.github/pull/721))
- fold repo packageRules into the subject budget ([#722](https://github.com/monumental-archive/.github/pull/722))
- require the org's dials in a repo's tsconfig (#699) ([#731](https://github.com/monumental-archive/.github/pull/731))

## [1.53.1](https://github.com/monumental-archive/.github/compare/v1.53.0...v1.53.1) - 2026-08-21

### Fixed

- reach repo tasks with the strict task shell ([#710](https://github.com/monumental-archive/.github/pull/710))

## [1.53.0](https://github.com/monumental-archive/.github/compare/v1.52.0...v1.53.0) - 2026-08-21

### Added

- derive the coverage floor and only ever raise it ([#706](https://github.com/monumental-archive/.github/pull/706))

### Fixed

- declare iiif-server, raise population guards to nine ([#705](https://github.com/monumental-archive/.github/pull/705))

## [1.52.0](https://github.com/monumental-archive/.github/compare/v1.51.1...v1.52.0) - 2026-08-21

### Added

- exclude the tenth restriction contradiction ([#701](https://github.com/monumental-archive/.github/pull/701))

### Fixed

- read first lines with sed -n 1p, not head -1 ([#679](https://github.com/monumental-archive/.github/pull/679))
- declare the shipped set's security cadence ([#685](https://github.com/monumental-archive/.github/pull/685))

## [1.51.1](https://github.com/monumental-archive/.github/compare/v1.51.0...v1.51.1) - 2026-08-21

### Fixed

- mint fix for the canon's shipped managers ([#675](https://github.com/monumental-archive/.github/pull/675))

### CI

- warm the unsigned gate's toolchain cache ([#674](https://github.com/monumental-archive/.github/pull/674))

### Dependencies

- update jdx/mise to 2026.8.10 ([#663](https://github.com/monumental-archive/.github/pull/663))
- update dependency ruff to v0.16.3 ([#603](https://github.com/monumental-archive/.github/pull/603))
- update trivy to 0.74.0 ([#664](https://github.com/monumental-archive/.github/pull/664))
- lock file maintenance ([#665](https://github.com/monumental-archive/.github/pull/665))

## [1.51.0](https://github.com/monumental-archive/.github/compare/v1.50.0...v1.51.0) - 2026-08-20

### Added

- audit:go-vulns joins through stele ([#647](https://github.com/monumental-archive/.github/pull/647))

### Fixed

- judge the targets a rebuild declared, not the class ([#653](https://github.com/monumental-archive/.github/pull/653))

## [1.50.0](https://github.com/monumental-archive/.github/compare/v1.49.0...v1.50.0) - 2026-08-20

### Added

- lint the shell inside mise task bodies ([#646](https://github.com/monumental-archive/.github/pull/646))

### Fixed

- refuse to rewrite a body a list `run` shares ([#651](https://github.com/monumental-archive/.github/pull/651))

## [1.49.0](https://github.com/monumental-archive/.github/compare/v1.48.0...v1.49.0) - 2026-08-20

### Added

- load every committed policy against the pinned engine ([#643](https://github.com/monumental-archive/.github/pull/643))

### Fixed

- judge the class under rebuild, not the whole release ([#638](https://github.com/monumental-archive/.github/pull/638))

### Documentation

- describe slsa shields as measured levels ([#634](https://github.com/monumental-archive/.github/pull/634))
- make a delivered config's deletion ride the pin bump ([#636](https://github.com/monumental-archive/.github/pull/636))

### Dependencies

- update aqua:astral-sh/uv to 0.12.4 ([#642](https://github.com/monumental-archive/.github/pull/642))

## [1.48.0](https://github.com/monumental-archive/.github/compare/v1.47.0...v1.48.0) - 2026-08-20

### Added

- point every badge at the branch its own repo publishes ([#629](https://github.com/monumental-archive/.github/pull/629))

## [1.47.0](https://github.com/monumental-archive/.github/compare/v1.46.0...v1.47.0) - 2026-08-20

### Added

- make a leftover draft the record of its own burn ([#600](https://github.com/monumental-archive/.github/pull/600))
- deliver the commit canon and budget what it mints ([#608](https://github.com/monumental-archive/.github/pull/608))
- move org identity out of the belt's text into data ([#614](https://github.com/monumental-archive/.github/pull/614))
- give the go advisory leg a written-decision exit ([#623](https://github.com/monumental-archive/.github/pull/623))
- cross to stele schema 6 with the manifest class split ([#626](https://github.com/monumental-archive/.github/pull/626))
- let each repository publish its own measured levels ([#625](https://github.com/monumental-archive/.github/pull/625))

### Fixed

- recover every decision the store does not hold ([#607](https://github.com/monumental-archive/.github/pull/607))
- prove draft visibility by making a draft ([#609](https://github.com/monumental-archive/.github/pull/609))
- match the citation form, not every semver in docs ([#612](https://github.com/monumental-archive/.github/pull/612))
- alias stele's nine over-budget go modules ([#616](https://github.com/monumental-archive/.github/pull/616))
- give golangci-lint a per-checkout cache ([#621](https://github.com/monumental-archive/.github/pull/621))
- mint fix(deps) for cargo and npm bumps ([#622](https://github.com/monumental-archive/.github/pull/622))

### Documentation

- give the runbook the vex consumer recipe ([#613](https://github.com/monumental-archive/.github/pull/613))

## [1.46.0](https://github.com/monumental-archive/.github/compare/v1.45.2...v1.46.0) - 2026-08-20

### Added

- mint tags that carry their own Rekor receipt ([#593](https://github.com/monumental-archive/.github/pull/593))

## [1.45.2](https://github.com/monumental-archive/.github/compare/v1.45.1...v1.45.2) - 2026-08-20

### Fixed

- check out before the artifacts land, not after ([#590](https://github.com/monumental-archive/.github/pull/590))

## [1.45.1](https://github.com/monumental-archive/.github/compare/v1.45.0...v1.45.1) - 2026-08-20

### Fixed

- write the manifest where every asset exists ([#588](https://github.com/monumental-archive/.github/pull/588))

## [1.45.0](https://github.com/monumental-archive/.github/compare/v1.44.3...v1.45.0) - 2026-08-20

### Added

- declare the population, the floor and the join ([#577](https://github.com/monumental-archive/.github/pull/577))
- move the permissions join into the engine ([#580](https://github.com/monumental-archive/.github/pull/580))
- derive the affected releases in the engine ([#582](https://github.com/monumental-archive/.github/pull/582))
- publish the board from the engine ([#584](https://github.com/monumental-archive/.github/pull/584))
- bear the release decision per planned inventory ([#585](https://github.com/monumental-archive/.github/pull/585))
- execute the plan the engine emits ([#587](https://github.com/monumental-archive/.github/pull/587))

### Fixed

- let the belt-dir template resolve empty instead of crashing ([#570](https://github.com/monumental-archive/.github/pull/570))
- pass the released manifest whole ([#581](https://github.com/monumental-archive/.github/pull/581))
- stamp the manifest's entries and iterate the judged plans ([#583](https://github.com/monumental-archive/.github/pull/583))
- converge a resume on the build subjects ([#586](https://github.com/monumental-archive/.github/pull/586))

### Documentation

- add the mechanism-change issue template ([#563](https://github.com/monumental-archive/.github/pull/563))
- ask for dependencies and mechanics in the mechanism template ([#566](https://github.com/monumental-archive/.github/pull/566))
- name the mechanism template in the repo instructions ([#573](https://github.com/monumental-archive/.github/pull/573))

### Dependencies

- update dependency rumdl to v0.2.55 ([#567](https://github.com/monumental-archive/.github/pull/567))
- update jdx/mise-action action to v4.2.5 ([#575](https://github.com/monumental-archive/.github/pull/575))
- update github/codeql-action action to v4.37.7 ([#578](https://github.com/monumental-archive/.github/pull/578))

## [1.44.3](https://github.com/monumental-archive/.github/compare/v1.44.2...v1.44.3) - 2026-08-19

### Fixed

- install the belt where the image facts are asserted ([#561](https://github.com/monumental-archive/.github/pull/561))

## [1.44.2](https://github.com/monumental-archive/.github/compare/v1.44.1...v1.44.2) - 2026-08-19

### Fixed

- treat a track a repo does not do as absent, not broken ([#555](https://github.com/monumental-archive/.github/pull/555))
- compare only the artifacts a rebuild can produce ([#559](https://github.com/monumental-archive/.github/pull/559))

## [1.44.1](https://github.com/monumental-archive/.github/compare/v1.44.0...v1.44.1) - 2026-08-19

### Fixed

- grant the verdict job the read it now needs ([#551](https://github.com/monumental-archive/.github/pull/551))

## [1.44.0](https://github.com/monumental-archive/.github/compare/v1.43.0...v1.44.0) - 2026-08-19

### Added

- hand the last audits and guards to stele ([#547](https://github.com/monumental-archive/.github/pull/547))

## [1.43.0](https://github.com/monumental-archive/.github/compare/v1.42.0...v1.43.0) - 2026-08-19

### Added

- build legs emit the inventory plans their artifacts owe ([#541](https://github.com/monumental-archive/.github/pull/541))

### Dependencies

- update dependency jdx/mise to v2026.8.5 ([#538](https://github.com/monumental-archive/.github/pull/538))

## [1.42.0](https://github.com/monumental-archive/.github/compare/v1.41.0...v1.42.0) - 2026-08-19

### Added

- adopt stele 0.14.0, wire pgrx and own the obligations ([#535](https://github.com/monumental-archive/.github/pull/535))

## [1.41.0](https://github.com/monumental-archive/.github/compare/v1.40.0...v1.41.0) - 2026-08-19

### Added

- cut derive over to stele and adopt the declared contracts ([#529](https://github.com/monumental-archive/.github/pull/529))

## [1.40.0](https://github.com/monumental-archive/.github/compare/v1.39.0...v1.40.0) - 2026-08-18

### Added

- warm go and cargo caches on the unsigned gate ([#525](https://github.com/monumental-archive/.github/pull/525))

### Fixed

- exempt the merged release commit from the mirror gate ([#523](https://github.com/monumental-archive/.github/pull/523))

## [1.39.0](https://github.com/monumental-archive/.github/compare/v1.38.0...v1.39.0) - 2026-08-18

### Added

- version-mirror drift gate via stele derive bump --check ([#521](https://github.com/monumental-archive/.github/pull/521))

## [1.38.0](https://github.com/monumental-archive/.github/compare/v1.37.0...v1.38.0) - 2026-08-18

### Added

- version mirrors move by stele derive bump, not seds ([#520](https://github.com/monumental-archive/.github/pull/520))

### Fixed

- prove the versioned archetype by tags, not by cliff.toml ([#510](https://github.com/monumental-archive/.github/pull/510))
- policy schema 2 and the /v3 source-provenance URI ([#518](https://github.com/monumental-archive/.github/pull/518))
- pin stele 0.11.0 and move both policies to schema 3 ([#519](https://github.com/monumental-archive/.github/pull/519))

### Documentation

- name stele derive where git-cliff was still claimed ([#513](https://github.com/monumental-archive/.github/pull/513))
- hand the chain format spec to stele and correct the recipes ([#515](https://github.com/monumental-archive/.github/pull/515))

## [1.37.0](https://github.com/monumental-archive/.github/compare/v1.36.0...v1.37.0) - 2026-08-18

### Added

- adopt stele 0.8.0 — neutral policy names and the tag audit ([#504](https://github.com/monumental-archive/.github/pull/504))
- derive versions and notes with stele, retire git-cliff ([#507](https://github.com/monumental-archive/.github/pull/507))

### Fixed

- drop the identity export the guard removal orphaned ([#502](https://github.com/monumental-archive/.github/pull/502))

### Dependencies

- update dependency rumdl to v0.2.54 ([#498](https://github.com/monumental-archive/.github/pull/498))

## [1.36.0](https://github.com/monumental-archive/.github/compare/v1.35.1...v1.36.0) - 2026-08-18

### Added

- cut the evidence audits over to stele assert ([#495](https://github.com/monumental-archive/.github/pull/495))
- retire preflight.sh and the yaml identity guard ([#499](https://github.com/monumental-archive/.github/pull/499))

### Dependencies

- update dependency jdx/mise to v2026.8.4 ([#497](https://github.com/monumental-archive/.github/pull/497))

### Fixed

- converge on the published record, never on curl's exit code ([#501](https://github.com/monumental-archive/.github/pull/501))

## [1.35.1](https://github.com/monumental-archive/.github/compare/v1.35.0...v1.35.1) - 2026-08-17

### Fixed

- scan the tree unless the binaries are the release ([#489](https://github.com/monumental-archive/.github/pull/489))

## [1.35.0](https://github.com/monumental-archive/.github/compare/v1.34.1...v1.35.0) - 2026-08-17

### Added

- derive the go-binary sbom from the shipped binaries ([#486](https://github.com/monumental-archive/.github/pull/486))

## [1.34.1](https://github.com/monumental-archive/.github/compare/v1.34.0...v1.34.1) - 2026-08-17

### Fixed

- let the verdict step resolve the stele shim ([#482](https://github.com/monumental-archive/.github/pull/482))

## [1.34.0](https://github.com/monumental-archive/.github/compare/v1.33.2...v1.34.0) - 2026-08-17

### Added

- pin stele as a belt tool, retiring the go run bootstrap ([#478](https://github.com/monumental-archive/.github/pull/478))

### Fixed

- install stele where the callers actually need it ([#481](https://github.com/monumental-archive/.github/pull/481))

## [1.33.2](https://github.com/monumental-archive/.github/compare/v1.33.1...v1.33.2) - 2026-08-17

### Fixed

- stamp the Go root module's version into the SBOM ([#476](https://github.com/monumental-archive/.github/pull/476))

## [1.33.1](https://github.com/monumental-archive/.github/compare/v1.33.0...v1.33.1) - 2026-08-17

### Fixed

- coverage measures every tracked language, not the first one ([#471](https://github.com/monumental-archive/.github/pull/471))

## [1.33.0](https://github.com/monumental-archive/.github/compare/v1.32.1...v1.33.0) - 2026-08-17

### Added

- adopt tsc as the type checking layer (#445) ([#465](https://github.com/monumental-archive/.github/pull/465))
- wire go mod tidy and go fuzzing into the belt (#445) ([#467](https://github.com/monumental-archive/.github/pull/467))
- stand up the go-binary class, repro-gated (stele#7) ([#469](https://github.com/monumental-archive/.github/pull/469))

### Dependencies

- update dependency rumdl to v0.2.53 ([#470](https://github.com/monumental-archive/.github/pull/470))

### Documentation

- stop sending readers to scaffold files that moved ([#460](https://github.com/monumental-archive/.github/pull/460))
- tell a Go repo what it gets and what it must write (#445) ([#468](https://github.com/monumental-archive/.github/pull/468))

### Fixed

- run every biome rule, fail on any severity (#445) ([#463](https://github.com/monumental-archive/.github/pull/463))

## [1.32.1](https://github.com/monumental-archive/.github/compare/v1.32.0...v1.32.1) - 2026-08-16

### Fixed

- read a rust pin that is a list of toolchains ([#457](https://github.com/monumental-archive/.github/pull/457))

## [1.32.0](https://github.com/monumental-archive/.github/compare/v1.31.0...v1.32.0) - 2026-08-16

### Added

- deliver the language tool configs too, minus two ([#455](https://github.com/monumental-archive/.github/pull/455))

### Documentation

- record what the belt now delivers, and that skips expire ([#453](https://github.com/monumental-archive/.github/pull/453))

## [1.31.0](https://github.com/monumental-archive/.github/compare/v1.30.0...v1.31.0) - 2026-08-16

### Added

- deliver tool configs from the canon, not copies ([#451](https://github.com/monumental-archive/.github/pull/451))

## [1.30.0](https://github.com/monumental-archive/.github/compare/v1.29.1...v1.30.0) - 2026-08-16

### Added

- stand up clippy at every group ([#446](https://github.com/monumental-archive/.github/pull/446))
- stand up rustfmt at its stable maximum ([#447](https://github.com/monumental-archive/.github/pull/447))
- fuzz under AddressSanitizer, stop the lint writing ([#448](https://github.com/monumental-archive/.github/pull/448))

### Documentation

- record the emit cutover — #434 closed, the chains green ([#443](https://github.com/monumental-archive/.github/pull/443))

## [1.29.1](https://github.com/monumental-archive/.github/compare/v1.29.0...v1.29.1) - 2026-08-15

### Fixed

- read the trusted root without a pipeline the pipefail kills ([#438](https://github.com/monumental-archive/.github/pull/438))

## [1.29.0](https://github.com/monumental-archive/.github/compare/v1.28.1...v1.29.0) - 2026-08-15

### Added

- lint gate stubs for trigger closure over gate inputs ([#432](https://github.com/monumental-archive/.github/pull/432))
- audit:source-vsa verifies through stele, the verify cutover ([#436](https://github.com/monumental-archive/.github/pull/436))
- cut the emitter and verdict assembly over to stele emit ([#437](https://github.com/monumental-archive/.github/pull/437))

### Documentation

- document the ledger-fork heal path ([#435](https://github.com/monumental-archive/.github/pull/435))

### Fixed

- trigger on edited so title and base changes re-run the gate ([#430](https://github.com/monumental-archive/.github/pull/430))

## [1.28.1](https://github.com/monumental-archive/.github/compare/v1.28.0...v1.28.1) - 2026-08-15

### Fixed

- exclude vendor trees from every enumerating ls-files walk ([#429](https://github.com/monumental-archive/.github/pull/429))

### Miscellaneous

- untrack the compiled embedded-shell bytecode ([#426](https://github.com/monumental-archive/.github/pull/426))

## [1.28.0](https://github.com/monumental-archive/.github/compare/v1.27.0...v1.28.0) - 2026-08-15

### Added

- cap standalone shell at 130 columns (#403) ([#423](https://github.com/monumental-archive/.github/pull/423))

## [1.27.0](https://github.com/monumental-archive/.github/compare/v1.26.2...v1.27.0) - 2026-08-15

### Added

- stand up yamllint at full inventory (#403) ([#413](https://github.com/monumental-archive/.github/pull/413))
- adopt editorconfig-checker (#403) ([#416](https://github.com/monumental-archive/.github/pull/416))
- adopt gitleaks at commit depth (#403) ([#417](https://github.com/monumental-archive/.github/pull/417))
- adopt hadolint at style threshold (#403) ([#418](https://github.com/monumental-archive/.github/pull/418))
- adopt cargo-machete, static, github backend (#403) ([#419](https://github.com/monumental-archive/.github/pull/419))
- adopt cargo-semver-checks as a repo audit (#403) ([#420](https://github.com/monumental-archive/.github/pull/420))
- adopt sqlfluff, third pipx exception (#403) ([#422](https://github.com/monumental-archive/.github/pull/422))

### Fixed

- refresh stale postgres digest pins ([#415](https://github.com/monumental-archive/.github/pull/415))
- unset ec indent_style for Go — raw literals red (#403) ([#421](https://github.com/monumental-archive/.github/pull/421))

## [1.26.2](https://github.com/monumental-archive/.github/compare/v1.26.1...v1.26.2) - 2026-08-15

### Fixed

- gate the squash subject like a commit ([#411](https://github.com/monumental-archive/.github/pull/411))

### Miscellaneous

- record stele's scorecard floor ([#407](https://github.com/monumental-archive/.github/pull/407))
- stele's source chain is founded — retire the optout row ([#409](https://github.com/monumental-archive/.github/pull/409))

## [1.26.1](https://github.com/monumental-archive/.github/compare/v1.26.0...v1.26.1) - 2026-08-15

### Fixed

- carry the stele proof run back into the scaffold ([#405](https://github.com/monumental-archive/.github/pull/405))

## [1.26.0](https://github.com/monumental-archive/.github/compare/v1.25.0...v1.26.0) - 2026-08-15

### Added

- adopt biome at preset all as the js/ts/json layer ([#385](https://github.com/monumental-archive/.github/pull/385))
- adopt ruff at select ALL and clear the python it found ([#387](https://github.com/monumental-archive/.github/pull/387))
- adopt pinact and point zizmor at the composite actions ([#391](https://github.com/monumental-archive/.github/pull/391))
- stand up the go layer — lint:go, coverage leg, govulncheck (#392) ([#404](https://github.com/monumental-archive/.github/pull/404))

### Dependencies

- update dependency python to v3.14.7 ([#389](https://github.com/monumental-archive/.github/pull/389))
- update dependency aqua:google/osv-scanner to v2.5.0 ([#395](https://github.com/monumental-archive/.github/pull/395))
- update dependency ruff to v0.16.2 ([#396](https://github.com/monumental-archive/.github/pull/396))

### Documentation

- seed .bestpractices.json and correct the crib's stale claims ([#375](https://github.com/monumental-archive/.github/pull/375))
- correct the badge catalogue's stale coverage entry ([#382](https://github.com/monumental-archive/.github/pull/382))
- revoke the bash test framework and record the belt-shell verdict ([#399](https://github.com/monumental-archive/.github/pull/399))
- correct the set -e verdict, which now contradicts the belt ([#402](https://github.com/monumental-archive/.github/pull/402))

### Fixed

- rename the baseline keys the JSON pre-fill silently dropped ([#379](https://github.com/monumental-archive/.github/pull/379))
- report a burned release instead of reddening the audit forever ([#380](https://github.com/monumental-archive/.github/pull/380))
- stop citing an upstream revision as if it were an org tag ([#381](https://github.com/monumental-archive/.github/pull/381))
- state BuildEnv L0 as attribution rather than a chosen ceiling ([#383](https://github.com/monumental-archive/.github/pull/383))
- make the spec-drift audit check coverage, not just movement ([#384](https://github.com/monumental-archive/.github/pull/384))
- carry the release-age floor into python, and adjudicate uv ([#388](https://github.com/monumental-archive/.github/pull/388))
- pin jq, a gate dependency that never was ([#390](https://github.com/monumental-archive/.github/pull/390))
- lint and format every line of shell, wherever it lives ([#393](https://github.com/monumental-archive/.github/pull/393))
- stop lint:badges nesting mise, which made the gate unrunnable ([#394](https://github.com/monumental-archive/.github/pull/394))
- verify link fragments, and say why trivy skips licences ([#400](https://github.com/monumental-archive/.github/pull/400))
- make every task fail on error, by default ([#401](https://github.com/monumental-archive/.github/pull/401))

## [1.25.0](https://github.com/monumental-archive/.github/compare/v1.24.1...v1.25.0) - 2026-08-13

### Added

- check a consumer's caller grants in its own gate ([#372](https://github.com/monumental-archive/.github/pull/372))

## [1.24.1](https://github.com/monumental-archive/.github/compare/v1.24.0...v1.24.1) - 2026-08-13

### Documentation

- canon releases first and cheaply; the lab is the full-width proof ([#369](https://github.com/monumental-archive/.github/pull/369))

### Fixed

- drop the decision subject check that refused a correct verdict ([#367](https://github.com/monumental-archive/.github/pull/367))

## [1.24.0](https://github.com/monumental-archive/.github/compare/v1.23.2...v1.24.0) - 2026-08-13

### Added

- guard the seam class so a release cannot be its first test ([#365](https://github.com/monumental-archive/.github/pull/365))

### Fixed

- derive the coverage shield, and say blocked where we said permanent ([#362](https://github.com/monumental-archive/.github/pull/362))

## [1.23.2](https://github.com/monumental-archive/.github/compare/v1.23.1...v1.23.2) - 2026-08-13

### Fixed

- schedule the two unrun audit legs, and ask the shield's question ([#356](https://github.com/monumental-archive/.github/pull/356))
- move the lab's tag-signing epoch to its first signed tag ([#359](https://github.com/monumental-archive/.github/pull/359))
- find the SBOM the decision covers, not the first one alphabetically ([#361](https://github.com/monumental-archive/.github/pull/361))

## [1.23.1](https://github.com/monumental-archive/.github/compare/v1.23.0...v1.23.1) - 2026-08-13

### Documentation

- record how the badge registrations actually work ([#351](https://github.com/monumental-archive/.github/pull/351))

### Fixed

- floor the signer at its lower scorecard reading ([#348](https://github.com/monumental-archive/.github/pull/348))
- close #349 and the #347 doc surface — barrier, blind-audit repairs, full S-series ([#353](https://github.com/monumental-archive/.github/pull/353))

## [1.23.0](https://github.com/monumental-archive/.github/compare/v1.22.2...v1.23.0) - 2026-08-13

### Added

- wear the REUSE shield the tree already earned ([#343](https://github.com/monumental-archive/.github/pull/343))
- wear the best-practices and OSPS baseline shields ([#345](https://github.com/monumental-archive/.github/pull/345))

### Fixed

- strip inline comments so the badge walk reads shields ([#341](https://github.com/monumental-archive/.github/pull/341))
- report a failed codecov upload instead of passing ([#346](https://github.com/monumental-archive/.github/pull/346))

## [1.22.2](https://github.com/monumental-archive/.github/compare/v1.22.1...v1.22.2) - 2026-08-13

### Fixed

- share one exclusion set between the ratchet and the badge feed ([#339](https://github.com/monumental-archive/.github/pull/339))

## [1.22.1](https://github.com/monumental-archive/.github/compare/v1.22.0...v1.22.1) - 2026-08-13

### Fixed

- follow the concept-record redirect on resolve ([#337](https://github.com/monumental-archive/.github/pull/337))

## [1.22.0](https://github.com/monumental-archive/.github/compare/v1.21.0...v1.22.0) - 2026-08-13

### Added

- machine-check REUSE compliance before registration ([#336](https://github.com/monumental-archive/.github/pull/336))

### Documentation

- record the codecov registration model and two scorecard caps ([#334](https://github.com/monumental-archive/.github/pull/334))

### Fixed

- serialise release runs on the workflow, not the commit ([#335](https://github.com/monumental-archive/.github/pull/335))

### Miscellaneous

- record the concept DOI from the first mint ([#331](https://github.com/monumental-archive/.github/pull/331))

## [1.21.0](https://github.com/monumental-archive/.github/compare/v1.20.0...v1.21.0) - 2026-08-13

### Added

- run audit:fuzz from the shared repo audit ([#328](https://github.com/monumental-archive/.github/pull/328))

### Fixed

- converge attach on an immutable release so the mint can resume ([#330](https://github.com/monumental-archive/.github/pull/330))

## [1.20.0](https://github.com/monumental-archive/.github/compare/v1.19.0...v1.20.0) - 2026-08-13

### Added

- stand up coverage and fuzz as belt machinery ([#323](https://github.com/monumental-archive/.github/pull/323))
- mint the canon's own DOI on self-publish ([#326](https://github.com/monumental-archive/.github/pull/326))

### Fixed

- render date-released unquoted, matching the release stamper ([#327](https://github.com/monumental-archive/.github/pull/327))

## [1.19.0](https://github.com/monumental-archive/.github/compare/v1.18.0...v1.19.0) - 2026-08-13

### Added

- derive CITATION.cff from REUSE.toml and mint the DOI from it ([#320](https://github.com/monumental-archive/.github/pull/320))
- delete the zenodo sandbox lever — every mint is real ([#321](https://github.com/monumental-archive/.github/pull/321))
- derive the badge block — the canon consumes its own machinery ([#322](https://github.com/monumental-archive/.github/pull/322))

### Fixed

- single-source the signer identity and unstick the gate ([#317](https://github.com/monumental-archive/.github/pull/317))
- claim only the base images a class actually instantiated ([#319](https://github.com/monumental-archive/.github/pull/319))

## [1.18.0](https://github.com/monumental-archive/.github/compare/v1.17.0...v1.18.0) - 2026-08-13

### Added

- derive --signer-digest from the tree's own sign.yml pin ([#315](https://github.com/monumental-archive/.github/pull/315))

### Fixed

- correct the four findings of the #310 audit re-run ([#311](https://github.com/monumental-archive/.github/pull/311))

## [1.17.0](https://github.com/monumental-archive/.github/compare/v1.16.1...v1.17.0) - 2026-08-13

### Added

- declare each input's forwarding class where it is born ([#306](https://github.com/monumental-archive/.github/pull/306))

### Fixed

- give the prepare compile SOURCE_DATE_EPOCH, the real #295 cause ([#308](https://github.com/monumental-archive/.github/pull/308))

## [1.16.1](https://github.com/monumental-archive/.github/compare/v1.16.0...v1.16.1) - 2026-08-13

### Fixed

- thread prepare through the continuous archetype too ([#302](https://github.com/monumental-archive/.github/pull/302))

## [1.16.0](https://github.com/monumental-archive/.github/compare/v1.15.1...v1.16.0) - 2026-08-13

### Added

- move the oci-image compile out of the dockerfile (#295) ([#299](https://github.com/monumental-archive/.github/pull/299))

### Fixed

- correct the seven findings of the #290 audit pass ([#296](https://github.com/monumental-archive/.github/pull/296))
- repair the signer-pin bumper, which ate its own marker ([#301](https://github.com/monumental-archive/.github/pull/301))

## [1.15.1](https://github.com/monumental-archive/.github/compare/v1.15.0...v1.15.1) - 2026-08-12

### Fixed

- make the image builds deterministic, as the gate demanded ([#291](https://github.com/monumental-archive/.github/pull/291))

## [1.15.0](https://github.com/monumental-archive/.github/compare/v1.14.1...v1.15.0) - 2026-08-12

### Added

- stand up the canon's badge surface ([#284](https://github.com/monumental-archive/.github/pull/284))
- re-check every shield against its source of truth ([#287](https://github.com/monumental-archive/.github/pull/287))
- verify the upstream base provenance and sign the result ([#288](https://github.com/monumental-archive/.github/pull/288))
- block every irreversible step on a bit-for-bit rebuild ([#289](https://github.com/monumental-archive/.github/pull/289))

### Documentation

- retire the claims the final pass made stale ([#283](https://github.com/monumental-archive/.github/pull/283))

### Miscellaneous

- bump the emitter pin to v1.14.1 ([#281](https://github.com/monumental-archive/.github/pull/281))

## [1.14.1](https://github.com/monumental-archive/.github/compare/v1.14.0...v1.14.1) - 2026-08-12

### Fixed

- hand the genesis flag to the emit step too ([#278](https://github.com/monumental-archive/.github/pull/278))

### Miscellaneous

- bump the emitter pin to v1.14.0 ([#276](https://github.com/monumental-archive/.github/pull/276))

## [1.14.0](https://github.com/monumental-archive/.github/compare/v1.13.0...v1.14.0) - 2026-08-12

### Added

- carry the VSA SHOULDs in the source VSA via one shared assembler ([#269](https://github.com/monumental-archive/.github/pull/269))
- heal chain holes on every push, with computed levels ([#270](https://github.com/monumental-archive/.github/pull/270))
- sign the verdict with the verifier's own identity ([#271](https://github.com/monumental-archive/.github/pull/271))
- sign the implicit build facts as a verifier-computed enrichment ([#272](https://github.com/monumental-archive/.github/pull/272))
- make an unactivated repo a finding, not a skip ([#273](https://github.com/monumental-archive/.github/pull/273))
- land the canon's licence and make the licence a step ([#274](https://github.com/monumental-archive/.github/pull/274))

### Documentation

- record the measured release-path triage run ([#261](https://github.com/monumental-archive/.github/pull/261))
- correct the claims the third conformance pass falsified ([#268](https://github.com/monumental-archive/.github/pull/268))
- complete the docs set — build-track, verdict register, provenance format ([#275](https://github.com/monumental-archive/.github/pull/275))

## [1.13.0](https://github.com/monumental-archive/.github/compare/v1.12.1...v1.13.0) - 2026-08-12

### Added

- verify buildType and externalParameters in the verdict ([#256](https://github.com/monumental-archive/.github/pull/256))
- triage the tagged lock on the release path ([#260](https://github.com/monumental-archive/.github/pull/260))
- render a verdict for every class after publish ([#259](https://github.com/monumental-archive/.github/pull/259))

## [1.12.1](https://github.com/monumental-archive/.github/compare/v1.12.0...v1.12.1) - 2026-08-12

### Fixed

- skip the signer-pin lint where no pin is declared ([#254](https://github.com/monumental-archive/.github/pull/254))

## [1.12.0](https://github.com/monumental-archive/.github/compare/v1.11.1...v1.12.0) - 2026-08-12

### Added

- activate the canon's own source-track emitter ([#248](https://github.com/monumental-archive/.github/pull/248))
- record the source track at Level 3, emitted and verifiable ([#249](https://github.com/monumental-archive/.github/pull/249))
- verify the evidence the vsa summarises ([#253](https://github.com/monumental-archive/.github/pull/253))

### Documentation

- record the measured token grant for the claims job ([#246](https://github.com/monumental-archive/.github/pull/246))
- retire the pre-activation language across the doc set ([#250](https://github.com/monumental-archive/.github/pull/250))
- correct the source-attest template metadata ([#251](https://github.com/monumental-archive/.github/pull/251))

### Fixed

- pair the two-stage template with the release that understands it ([#244](https://github.com/monumental-archive/.github/pull/244))

## [1.11.1](https://github.com/monumental-archive/.github/compare/v1.11.0...v1.11.1) - 2026-08-12

### Fixed

- make an unreadable tag-ruleset read loud, split the emitter's capabilities ([#241](https://github.com/monumental-archive/.github/pull/241))

## [1.11.0](https://github.com/monumental-archive/.github/compare/v1.10.1...v1.11.0) - 2026-08-12

### Added

- require template pins to name a released tag ([#235](https://github.com/monumental-archive/.github/pull/235))
- give the source emitter an environment contract ([#237](https://github.com/monumental-archive/.github/pull/237))

### Documentation

- name v1.10.0 as the activation minimum, not v1.9.0 ([#225](https://github.com/monumental-archive/.github/pull/225))

### Fixed

- stop renovate majoring the pgrx base-image matrix flat ([#238](https://github.com/monumental-archive/.github/pull/238))

## [1.10.1](https://github.com/monumental-archive/.github/compare/v1.10.0...v1.10.1) - 2026-08-12

### Fixed

- stop the self-pin release loop with a chore(canon) scope ([#231](https://github.com/monumental-archive/.github/pull/231))

## [1.10.0](https://github.com/monumental-archive/.github/compare/v1.9.0...v1.10.0) - 2026-08-12

### Added

- lint every uses: against the org actions allowlist ([#222](https://github.com/monumental-archive/.github/pull/222))

### Documentation

- name the expected red run in the activation checklist ([#219](https://github.com/monumental-archive/.github/pull/219))

### Fixed

- take cosign from the belt, not sigstore's installer ([#221](https://github.com/monumental-archive/.github/pull/221))

## [1.9.0](https://github.com/monumental-archive/.github/compare/v1.8.0...v1.9.0) - 2026-08-12

### Added

- key vex decisions by dependency, derive coverage everywhere ([#216](https://github.com/monumental-archive/.github/pull/216))
- point blast-radius at the remediation and the inert decisions ([#217](https://github.com/monumental-archive/.github/pull/217))
- emit source provenance and VSAs in-org ([#218](https://github.com/monumental-archive/.github/pull/218))

### Dependencies

- update monumental-archive/signer digest to b05fe88 ([#204](https://github.com/monumental-archive/.github/pull/204))

### Documentation

- correct the buildenv claim and the base-image measurement ([#203](https://github.com/monumental-archive/.github/pull/203))

## [1.8.0](https://github.com/monumental-archive/.github/compare/v1.7.1...v1.8.0) - 2026-08-12

### Added

- freeze the source-track claims contract, reserve the identity ([#201](https://github.com/monumental-archive/.github/pull/201))

### Documentation

- fill signer's boundary-b start revision in the ledger ([#202](https://github.com/monumental-archive/.github/pull/202))

### Fixed

- scope the audit token to a dedicated environment ([#194](https://github.com/monumental-archive/.github/pull/194))
- teach audit:links the scaffold's placeholder tokens ([#197](https://github.com/monumental-archive/.github/pull/197))
- render the slsa badge from shields, not slsa.dev ([#198](https://github.com/monumental-archive/.github/pull/198))

## [1.7.1](https://github.com/monumental-archive/.github/compare/v1.7.0...v1.7.1) - 2026-08-11

### Fixed

- pin mise itself on the build legs — the installer is a build input ([#191](https://github.com/monumental-archive/.github/pull/191))

## [1.7.0](https://github.com/monumental-archive/.github/compare/v1.6.0...v1.7.0) - 2026-08-11

### Added

- close the build track's unattested-input holes (#117) ([#188](https://github.com/monumental-archive/.github/pull/188))

## [1.6.0](https://github.com/monumental-archive/.github/compare/v1.5.3...v1.6.0) - 2026-08-11

### Added

- triage-class the blast radius and decide the base-layer set ([#186](https://github.com/monumental-archive/.github/pull/186))

### Fixed

- extend the serde_cbor decision to v0.18.1 ([#185](https://github.com/monumental-archive/.github/pull/185))

## [1.5.3](https://github.com/monumental-archive/.github/compare/v1.5.2...v1.5.3) - 2026-08-11

### Fixed

- reach assert-image-facts through the canon tree in the pgrx image cells ([#180](https://github.com/monumental-archive/.github/pull/180))

## [1.5.2](https://github.com/monumental-archive/.github/compare/v1.5.1...v1.5.2) - 2026-08-11

### Fixed

- serialize lint:deny behind the rust-driving tasks ([#177](https://github.com/monumental-archive/.github/pull/177))
- complete the rust task serialization chain ([#179](https://github.com/monumental-archive/.github/pull/179))

## [1.5.1](https://github.com/monumental-archive/.github/compare/v1.5.0...v1.5.1) - 2026-08-11

### Fixed

- restore the executable bit on collect-vex.sh, and gate script modes ([#174](https://github.com/monumental-archive/.github/pull/174))

## [1.5.0](https://github.com/monumental-archive/.github/compare/v1.4.1...v1.5.0) - 2026-08-11

### Added

- the dependency track, complete — deny, blast-radius, class-shaped sboms, auditable binaries, vex live ([#172](https://github.com/monumental-archive/.github/pull/172))

### Documentation

- stand up the dependency track at its chosen ceiling ([#169](https://github.com/monumental-archive/.github/pull/169))

### Fixed

- generate the changelog md013 waiver from the cliff header ([#173](https://github.com/monumental-archive/.github/pull/173))

## [1.4.1](https://github.com/monumental-archive/.github/compare/v1.4.0...v1.4.1) - 2026-08-11

### Documentation

- correct two image-metadata claims the lab disproved ([#159](https://github.com/monumental-archive/.github/pull/159))
- state the direction and the slsa ceiling ([#162](https://github.com/monumental-archive/.github/pull/162))
- correct the vsa stranger one-liner to the bundle form ([#163](https://github.com/monumental-archive/.github/pull/163))

### Fixed

- stamp the canon pin as a literal the release commit writes ([#164](https://github.com/monumental-archive/.github/pull/164))
- consume the canon through $/ self-repository resolution ([#167](https://github.com/monumental-archive/.github/pull/167))

## [1.4.0](https://github.com/monumental-archive/.github/compare/v1.3.2...v1.4.0) - 2026-08-11

### Added

- emit oci image metadata from one resolved facts map ([#155](https://github.com/monumental-archive/.github/pull/155))

## [1.3.2](https://github.com/monumental-archive/.github/compare/v1.3.1...v1.3.2) - 2026-08-11

### Fixed

- hand work-dir ownership back before cleaning up ([#152](https://github.com/monumental-archive/.github/pull/152))

## [1.3.1](https://github.com/monumental-archive/.github/compare/v1.3.0...v1.3.1) - 2026-08-11

### Fixed

- let postgres traverse the derive work directory ([#149](https://github.com/monumental-archive/.github/pull/149))

## [1.3.0](https://github.com/monumental-archive/.github/compare/v1.2.2...v1.3.0) - 2026-08-11

### Added

- derive and prove pgrx upgrade scripts on the release pr ([#147](https://github.com/monumental-archive/.github/pull/147))

### Dependencies

- update monumental-archive/signer digest to e50552b ([#148](https://github.com/monumental-archive/.github/pull/148))

## [1.2.2](https://github.com/monumental-archive/.github/compare/v1.2.1...v1.2.2) - 2026-08-10

### Fixed

- widen the zero-cooldown rule to all first-party packages ([#142](https://github.com/monumental-archive/.github/pull/142))

## [1.2.1](https://github.com/monumental-archive/.github/compare/v1.2.0...v1.2.1) - 2026-08-10

### Fixed

- grant self-publish the orchestrator's full permission union ([#140](https://github.com/monumental-archive/.github/pull/140))

## [1.2.0](https://github.com/monumental-archive/.github/compare/v1.1.0...v1.2.0) - 2026-08-10

### Added

- publish the canon through the pipeline — the source-archive class ([#138](https://github.com/monumental-archive/.github/pull/138))

## [1.1.0](https://github.com/monumental-archive/.github/compare/v1.0.0...v1.1.0) - 2026-08-10

### Added

- pin every canon reference to v1.0.0 and alarm the bump loop ([#136](https://github.com/monumental-archive/.github/pull/136))

## [1.0.0](https://github.com/monumental-archive/.github/releases/tag/v1.0.0) - 2026-08-10

### Added

- the org rulesets, as reviewable JSON
- mise toolbelt skeleton with actionlint + shellcheck ([#5](https://github.com/monumental-archive/.github/pull/5))
- shellcheck at max — every optional check, no rc escape hatch ([#6](https://github.com/monumental-archive/.github/pull/6))
- the security configuration, as reviewable JSON ([#7](https://github.com/monumental-archive/.github/pull/7))
- the repo baseline — settings GitHub gives no org lever for ([#10](https://github.com/monumental-archive/.github/pull/10))
- org Renovate preset (default.json) + toolbelt rename ([#11](https://github.com/monumental-archive/.github/pull/11))
- the canonical task contract ([#12](https://github.com/monumental-archive/.github/pull/12))
- typos standup — spell-check in the belt ([#14](https://github.com/monumental-archive/.github/pull/14))
- lefthook standup — shared git hooks via remotes ([#15](https://github.com/monumental-archive/.github/pull/15))
- trivy standup — deterministic scanners in the gate ([#16](https://github.com/monumental-archive/.github/pull/16))
- zizmor standup — Actions security audit in the gate ([#17](https://github.com/monumental-archive/.github/pull/17))
- committed standup — conventional commits enforced ([#18](https://github.com/monumental-archive/.github/pull/18))
- taplo standup — TOML canon in the gate ([#19](https://github.com/monumental-archive/.github/pull/19))
- shfmt standup — shell formatting in the gate ([#20](https://github.com/monumental-archive/.github/pull/20))
- rumdl standup — markdown linting in the gate ([#21](https://github.com/monumental-archive/.github/pull/21))
- lychee standup — link auditing, deliberately outside the gate ([#22](https://github.com/monumental-archive/.github/pull/22))
- shared CI workflow — enforcement goes remote ([#23](https://github.com/monumental-archive/.github/pull/23))
- workflow template + new-repo scaffold ([#25](https://github.com/monumental-archive/.github/pull/25))
- org-default community health files ([#26](https://github.com/monumental-archive/.github/pull/26))
- shared release phase-1 workflow and canonical scripts ([#34](https://github.com/monumental-archive/.github/pull/34))
- wire the tag-mint app into the release-tag ruleset ([#35](https://github.com/monumental-archive/.github/pull/35))
- git-cliff standup — the phase-1 version decision joins the belt ([#37](https://github.com/monumental-archive/.github/pull/37))
- flip the v* creation lock to active ([#39](https://github.com/monumental-archive/.github/pull/39))
- narrow the id-token rule and enforce it; close three belt gaps ([#41](https://github.com/monumental-archive/.github/pull/41))
- require a DCO sign-off on every commit ([#42](https://github.com/monumental-archive/.github/pull/42))
- make immutable OIDC subject claims part of the repo baseline ([#44](https://github.com/monumental-archive/.github/pull/44))
- harden the toolbelt settings to the standard two repos already use ([#46](https://github.com/monumental-archive/.github/pull/46))
- exempt code blocks from the markdown line-length rule ([#48](https://github.com/monumental-archive/.github/pull/48))
- add the phase-2 publish orchestrator and the rust-crate class ([#57](https://github.com/monumental-archive/.github/pull/57))
- lint nested permissions, and add the phase-2 caller stub ([#59](https://github.com/monumental-archive/.github/pull/59))
- forbid bash 4+ syntax in belt tasks and release scripts ([#64](https://github.com/monumental-archive/.github/pull/64))
- detect packages left private under a public repository ([#70](https://github.com/monumental-archive/.github/pull/70))
- add the oci-image artifact class ([#65](https://github.com/monumental-archive/.github/pull/65))
- add the rust-binary and wasm-npm artifact classes ([#71](https://github.com/monumental-archive/.github/pull/71))
- add the badge layer — scorecard, dependency review, insights, continuity ([#75](https://github.com/monumental-archive/.github/pull/75))
- add the continuous archetype workflow ([#76](https://github.com/monumental-archive/.github/pull/76))
- watch the transparency log for the signer's identity ([#78](https://github.com/monumental-archive/.github/pull/78))
- prove releases rebuild to the published bytes ([#81](https://github.com/monumental-archive/.github/pull/81))
- add the pgrx-extension artifact class ([#84](https://github.com/monumental-archive/.github/pull/84))
- let the crate and binary classes exclude container-built members ([#85](https://github.com/monumental-archive/.github/pull/85))
- let the wasm-npm class publish under an npm scope ([#90](https://github.com/monumental-archive/.github/pull/90))
- add the runbook, the doi job, and the container-owned cnpg mirror ([#91](https://github.com/monumental-archive/.github/pull/91))
- make canon score-ready — coverage ratchet, badge feed, scaffolds ([#93](https://github.com/monumental-archive/.github/pull/93))
- let the bump rename pending upgrade scripts ([#99](https://github.com/monumental-archive/.github/pull/99))
- add lint:template-pins to the belt ([#113](https://github.com/monumental-archive/.github/pull/113))
- sign the artifact VSA — the verdict beside the evidence ([#115](https://github.com/monumental-archive/.github/pull/115))
- add source-track policies, org-owned ([#128](https://github.com/monumental-archive/.github/pull/128))
- share one source policy across the org ([#129](https://github.com/monumental-archive/.github/pull/129))
- move the policy clock past genesis ([#130](https://github.com/monumental-archive/.github/pull/130))
- version the canon and generalise the phase-1 version source ([#134](https://github.com/monumental-archive/.github/pull/134))

### Documentation

- what this repo is, and the rule that keeps L3 intact
- anything shared lives here, renovate-config included
- the UI applies what the API refuses — record the applied config ([#9](https://github.com/monumental-archive/.github/pull/9))
- rewrite CLAUDE.md, README, org profile; fix drift-audit token ([#29](https://github.com/monumental-archive/.github/pull/29))
- record the real AUDIT_TOKEN permission requirement ([#31](https://github.com/monumental-archive/.github/pull/31))
- repo migration playbook ([#32](https://github.com/monumental-archive/.github/pull/32))
- org release canon; stage v* tag-creation ruleset ([#33](https://github.com/monumental-archive/.github/pull/33))
- record the tag lock as proven, and why evaluate mode proves nothing ([#38](https://github.com/monumental-archive/.github/pull/38))
- SLSA and attestation reference from primary sources ([#40](https://github.com/monumental-archive/.github/pull/40))
- rename the lab to release-lab; record the OIDC claim measurement ([#43](https://github.com/monumental-archive/.github/pull/43))
- point the canon at signer, not trusted-builder ([#49](https://github.com/monumental-archive/.github/pull/49))
- correct the phase-2 canon on where publish steps may live ([#51](https://github.com/monumental-archive/.github/pull/51))
- settle experiment 1 and the subject-claim reading ([#52](https://github.com/monumental-archive/.github/pull/52))
- record that environment secrets do not reach a reusable ([#53](https://github.com/monumental-archive/.github/pull/53))
- retract the runner-hardening agent from the canon ([#54](https://github.com/monumental-archive/.github/pull/54))
- correct the fuzzing score route and the ruleset blocker ([#56](https://github.com/monumental-archive/.github/pull/56))
- canonise the image build rules and the scanning obligation ([#60](https://github.com/monumental-archive/.github/pull/60))
- settle the multi-arch attestation subject ([#63](https://github.com/monumental-archive/.github/pull/63))
- treat shared-workflow permissions as a public contract ([#68](https://github.com/monumental-archive/.github/pull/68))
- record the release pass as complete ([#109](https://github.com/monumental-archive/.github/pull/109))
- bring every doc in line with what is now true ([#112](https://github.com/monumental-archive/.github/pull/112))

### Fixed

- restore imperative commit subjects ([#24](https://github.com/monumental-archive/.github/pull/24))
- REST-only repo listing in the drift check ([#30](https://github.com/monumental-archive/.github/pull/30))
- canon checkouts must ride job_workflow_sha, not workflow_sha ([#36](https://github.com/monumental-archive/.github/pull/36))
- capability-boundary must not match id-token in comments ([#45](https://github.com/monumental-archive/.github/pull/45))
- stop narrowing lockfile_platforms; move locked back to CI ([#47](https://github.com/monumental-archive/.github/pull/47))
- quote the DCO hook message so the shared config parses ([#50](https://github.com/monumental-archive/.github/pull/50))
- carry the full commit-type list into the scaffold ([#55](https://github.com/monumental-archive/.github/pull/55))
- derive the release sign-off without the user endpoint ([#58](https://github.com/monumental-archive/.github/pull/58))
- correct the branch-protection scoring and record org application ([#61](https://github.com/monumental-archive/.github/pull/61))
- keep exactly one release branch and one release PR ([#62](https://github.com/monumental-archive/.github/pull/62))
- authenticate git-cliff so releases stop failing on rate limits ([#66](https://github.com/monumental-archive/.github/pull/66))
- make every caller state its grant, and lint for it ([#67](https://github.com/monumental-archive/.github/pull/67))
- identify the app by client id, and stop callers carrying it ([#69](https://github.com/monumental-archive/.github/pull/69))
- build legs install the caller's toolchain, never the belt ([#73](https://github.com/monumental-archive/.github/pull/73))
- survive download-artifact's single-bundle flattening ([#74](https://github.com/monumental-archive/.github/pull/74))
- run the rekor monitor ourselves, github-owned actions only ([#79](https://github.com/monumental-archive/.github/pull/79))
- keep trivy out of the toolbelt checkout ([#86](https://github.com/monumental-archive/.github/pull/86))
- require an upgrade path only from a release that shipped the extension ([#87](https://github.com/monumental-archive/.github/pull/87))
- run the pgrx build and tests as the unprivileged postgres user ([#89](https://github.com/monumental-archive/.github/pull/89))
- publish the tarball as a path, execute upgrades, teach repro-check classes ([#95](https://github.com/monumental-archive/.github/pull/95))
- refuse a wasm package whose repository does not name the caller ([#96](https://github.com/monumental-archive/.github/pull/96))
- gate the doi on attach explicitly and ship the upgrade scripts ([#97](https://github.com/monumental-archive/.github/pull/97))
- authenticate git-cliff in the tag job ([#100](https://github.com/monumental-archive/.github/pull/100))
- commit the renamed upgrade script's old path as a deletion ([#101](https://github.com/monumental-archive/.github/pull/101))
- probe for CITATION.cff by gh's exit status ([#103](https://github.com/monumental-archive/.github/pull/103))
- adapt the baseline to org-enforced signoff and entry-only environments ([#104](https://github.com/monumental-archive/.github/pull/104))
- let repro-check exclude workspace members like the publish does ([#105](https://github.com/monumental-archive/.github/pull/105))

### Miscellaneous

- move the stub pins to the four-class orchestrator ([#72](https://github.com/monumental-archive/.github/pull/72))
- move the stub pins to the continuous-archetype orchestrator ([#77](https://github.com/monumental-archive/.github/pull/77))
- remove the deprecated app-id input ([#80](https://github.com/monumental-archive/.github/pull/80))
- complete the badge block — registry shields and passive observers ([#94](https://github.com/monumental-archive/.github/pull/94))
- add the codeowners scaffold ([#98](https://github.com/monumental-archive/.github/pull/98))
- chore/publish env baseline ([#102](https://github.com/monumental-archive/.github/pull/102))
- move the workflow-template pins to today's canon ([#110](https://github.com/monumental-archive/.github/pull/110))
- bump the workflow-template pins to current canon ([#114](https://github.com/monumental-archive/.github/pull/114))
- move the workflow-template pins to today's canon ([#116](https://github.com/monumental-archive/.github/pull/116))
- replace the ruleset JSON mirror with docs/rulesets.md ([#127](https://github.com/monumental-archive/.github/pull/127))
- park the source track until upstream is org-ready ([#131](https://github.com/monumental-archive/.github/pull/131))
