# The tooling verdict register

Every SLSA/OpenSSF-adjacent tool the org has considered, with verdict,
reason and re-examination trigger — written once, here, so a settled
decision stops being re-litigated and a stranger's "why not X?" is
answerable by a link (#213). Where another document argues a verdict
at length, this register links rather than restates; where a verdict
existed only in a closed PR or an issue body, this is now its record.

The general priors behind most rows: zero standing infrastructure
(nothing in the org runs and stays up), keyless identity (no
self-held key custody), aqua-backed tools with checksums and
attestations, and a single-maintainer headcount that some doors are
honestly blocked on.

## Adopted, or adopted-in-equivalent

| Tool | Discharges |
| --- | --- |
| mise + aqua belt (`mise/include/`, a base and an environment for each kind of work, + each repository's locks) | Pinned, checksummed, attestation-verified toolchain, org-wide |
| Sigstore keyless (cosign, `actions/attest`) | All signing: provenance, VSAs, VEX, source chain |
| GitHub attestation store + evidence bundles | Provenance distribution (Build L1/L2) |
| cargo-deny | Advisory gate in `ci`; the release path's refusal mechanism |
| cargo-auditable | Dependency tree in-artifact; the SBOM's image-side closure |
| trivy | Published-image scanning by digest, misconfig + secrets in the gate |
| arbitre (`mise/arbitre.yaml`, its strictest profile; offline in the gate, online for `audit:actions` and `fix:actions`) | Workflow hygiene, the pinning convention's version comment, the capability-boundary's supporting cast |
| OpenSSF Scorecard (org-owned workflow) | The external report card; publishes because monitoring beats blindness |
| CodeQL (org security configuration) | Code scanning across the org |
| rekor-monitor (org-owned workflow) | Fulcio certificate-log watch for forged signer identities (#1237), run by `stele assert signer-certificates` (#1339) — the reason the id-token rule was narrowed |
| Renovate (org preset, zero-age canon fan-out) | Pin freshness; the release-age quarantine |
| OSV via `audit:blast-radius` | Malicious-package and advisory sweep over every published SBOM |
| cargo-llvm-cov + `.coverage-floor` ratchet | Derived coverage floor in the gate (`coverage:check`), measured on the repository's own `test` run through `measured` and rendered by `cargo llvm-cov report` (#1653), re-derived by the release path, codecov badge feed off-gate; Rust branches as a floor of their own (`rust-branches`, #1359), measured with `--branch` on the repo's dated nightly and held in the deep tests (`audit:coverage-branches`), never the gate |
| coverage.py (`pipx:` backend via aqua-backed uv) | The `python` and `python-branches` legs of the same ratchet (#1331): the repository's own `test` task run under coverage, child processes included, statements and branches |
| vitest's own coverage provider (the repository's, not the belt's) | The `typescript` and `typescript-branches` legs of the same ratchet (#1357): the repository's vitest under the provider its lockfile pins, lines and branches; the belt pins neither |
| plpgsql_check (present in the org's database image, loaded only where a consumer's tests start the image with it preloaded; the belt pins nothing) | The `plpgsql` and `plpgsql-branches` legs of the same ratchet (#1547): `belt/plpgsql_coverage.py` reads the profiler's statement and branch coverage in each test database's teardown, through the repository's own `psql` or the client the call names, and merges every database's report (#2163) |
| Hypothesis (`pipx:` backend via aqua-backed uv) | Python property testing (#1332): every tracked `prop_*.py`, fixed seed in the gate (`test:python-properties`), random seed and wider bounds in the deep tests (`audit:python-properties`) |
| HypoFuzz (Hypothesis's own `fuzz` extra, in the belt's pytest environment) | Coverage-guided search over the same `prop_*.py` files (#3671): `audit:python-fuzz`, for `FUZZ_SECONDS`, one session over every file, from the database the last run kept (#3808), its verdict HypoFuzz's own record of the failures (#3806); never the gate |
| fast-check (the repository's, not the belt's) | TypeScript property testing (#1549): every tracked `*.prop.test.{ts,tsx,mts,cts}` under the repository's own vitest, fixed seed in the gate (`test:typescript-properties`), random seed and 10,000 runs in the deep tests (`audit:typescript-properties`), no per-test time limit in either (#2144), each property's seed and run count proven from what fast-check reports (#3057); `lint:typescript-properties` refuses an import outside a property file, a restated seed or run count, and a time a property sets itself; the belt pins neither tool |
| proptest (the repository's, not the belt's) | Rust property testing (#1930): the repository's own `test` task and a pgrx extension's suite (`test:pgrx`) draw from seed 1 in the gate (the belt's `[env]` sets `PROPTEST_RNG_SEED`), and from one fresh printed seed in the deep tests (`audit:rust-properties`); `lint:rust-properties` refuses a locked proptest below 1.7.0, which ignores the variable; the belt pins nothing |
| cargo-fuzz (`cargo:` backend, the belt's `fuzz` environment) | Fuzz targets: in the gate (`lint:fuzz-build`, stable, no sanitizer) a build proof, a committed corpus required per target, and that corpus replayed once with no mutation (#1889); bounded runs under AddressSanitizer on the cron (`audit:fuzz`, repo-declared nightly), starting from the corpus the gate holds, and keeping as a finding, as a crash is, an input that takes 9 seconds (`-timeout`, one figure for the org, #3909), where libFuzzer's own limit is twenty minutes; on Linux those runs link with `-z nostart-stop-gc`, because the link `--careful` makes can lose part of the fuzzer's coverage tables and libFuzzer then refuses to start (#3132), until cargo-fuzz carries the setting: rust-fuzz/cargo-fuzz issue 197 (that error) and issue 422 (`--careful` not working), both open; every fuzz build the belt starts, in the gate and on the cron, takes cargo's own release profile and never the repository's, because one that asks for link-time optimisation leaves the sanitized target unlinked (#3163); on macOS every one of them names each coverage hook to the linker (`-U`), because Apple's refuses a dependency's `cdylib` while the hooks it calls are undefined (#3353); built from source by the repository's own toolchain, a cost only a repository that includes `mise/include/fuzz.toml` pays (#3460) |
| reuse (`pipx:` backend via aqua-backed uv, the belt's `pypi` environment) | REUSE-spec compliance in the gate (`lint:reuse`), pre-registration |
| uv (`aqua:astral-sh/uv`) | The installer behind every `pipx:` belt tool; carries the org's release-age floor into Python |
| jq (`aqua:jqlang/jq`) | JSON on the command line for eleven belt tasks, one of them in the gate |
| yq (`aqua:mikefarah/yq`) | The one YAML parser the canon's laws read a workflow or an action through, by `belt/workflow_yaml.py` (#1840) |
| gh (`aqua:cli/cli`) | GitHub from the command line for the belt's Python: the audits, the settings commands and the release path (#3409), run with telemetry off |
| cue (`aqua:cue-lang/cue`) | The validator of the Security Insights schema (#3341): the canon's tests run `cue vet` over the security statement the belt renders; no task and no repository's gate runs it |
| lychee (`aqua:lycheeverse/lychee`) | Link liveness over tracked markdown (`audit:links` — network, Monday cron, per repo since #681), org policy in the canon's `mise/lychee.toml` |
| biome (`github:biomejs/biome`, `version_prefix = "@biomejs/biome@"`: the tag prefix is written where Renovate reads it, which an `aqua:` pin's registry is not, so the `aqua:` pin froze at 2.5.7 for four months with no update shown, #2491) | JS/TS/JSON lint + format + assist in the gate (`lint:biome`) at `preset: "all"` and every nursery rule named, on or off (`audit:biome-rules` is red on one that is not, #3228), domains from the repo's own `biome.json` and applied to nursery too (`lint:biome-domains`). **On this tool the pinned binary is the authority and the published docs are the cross-check, not the other way round:** biome's own configuration reference documents neither `linter.domains` nor `assist.actions.preset`, both of which exist in the schema and both of which the org's config uses. Measure, then cite. Five stable rules are excluded — `complexity/useLiteralKeys`, a mechanical contradiction with the org's `noPropertyAccessFromIndexSignature` tsc dial (#759), the same class as clippy's `arbitrary_source_item_ordering` in #701, `style/noTernary`, whose remedy does not exist in expression position (#767), `security/noSecrets`, because `lint:gitleaks` is the org's one secret scanner and the rule reports prose at its default threshold (#2456), `style/useDefaultSwitchClause`, whose remedy on an exhaustive switch is dead code the type-aware exhaustiveness check refuses (#2995), and `suspicious/noConditionalExpect` (nursery until 2.6), whose first real tree gave only false positives, one in production code; half its expiry is met upstream ([biomejs/biome#11455](https://github.com/biomejs/biome/issues/11455)) and the other half, a branch whose every path asserts, is still reported on 2.6.9 (#788). Eight nursery rules are off (seven 2026-12-06, biome 2.6.9: four #2562, one #2564, one #2570; one 2026-12-25, biome 2.6.11, #3228): `usePackageJsonCpu`, which demands a `cpu` list in every package.json and cannot say "any"; `noNull`, which demands `undefined` for "no value" where SQL and JSON both carry `null` — postgres.js throws on an `undefined` parameter and returns `null` in rows, and `JSON.stringify` drops an `undefined` key; `useValidTestTitle`, which reports `describe(parse, …)`, the exact form `useDescribeFunctionTitle` demands, and has no option for its literal check; `noExcessiveStatementsPerFunction`, which counts highest the function that is a flat list of named steps a split does not improve, while size is already bounded by `noExcessiveLinesPerFunction` and `noExcessiveCognitiveComplexity`; `noMapSpread`, which reports any `.map()` whose callback spreads, a fast-check arbitrary's included, and whose remedy is `Object.assign` onto the input; `useEarlyContinue`, whose remedy is the `continue` that the preset's `style/noContinue` reports, and whose finding is the guarded block a reviewer chooses; `noMixedReturns`, whose remedy on an exhaustive switch is the `return` that tsc reports as unreachable (#3228); and `noMisleadingReturnType`, whose inference of a function's returns disagrees with TypeScript's, so it reports an annotation that is the compiler's own (`string | null` over a literal, a template string and `null`), and which can be turned back on when a biome release closes the gap ([biomejs/biome#9810](https://github.com/biomejs/biome/issues/9810)). One nursery rule carries an option: `useConsistentFunctionStyle` is at `style: "declaration"`, because its default, `"expression"`, has to exempt overloads, which only a declaration can write; `allowArrowFunctions` stays false, so there is one style. Four more are off for TEST FILES only, through the org's one `overrides` entry — `style/noMagicNumbers` and `performance/useTopLevelRegex`, because in a test the literal IS the specification (#783), `complexity/noExcessiveLinesPerFunction`, because a `describe` callback's span is the sum of its tests (#804), and `performance/noAwaitInLoops`, 2026-11-26 (#2117), because the override holds the rules that judge production cost or shape and a test's steps are ordered on purpose; outside tests each rule stays on; the glob list is closed, measured from every JS/TS file in the org, and a repository cannot widen it. A repository's `biome.json` carries `linter.domains` and nothing else, not even `$schema`, whose version would go stale on every bump. |
| ruff (`aqua:astral-sh/ruff`) | Python and ruff config lint + format in the gate (`lint:python`) at `select = ["ALL"]`, preview rules included (#2943) |
| mypy (`pipx:` backend via aqua-backed uv) | Python type checking at its strictest (#1604), config delivered as `mise/mypy.ini`: `lint:python-types` in the gate |
| golangci-lint (`aqua:golangci/golangci-lint`) | Go lint + format in the gate (`lint:go`) at `default: all` + curated disables; gofumpt (extra rules) + gci as its formatters |
| govulncheck (`go:` backend, the belt's `go` environment) | Call-graph-aware Go advisory scan (`audit:go-vulns`, network — Monday cron) |
| gomu (`go:` backend, built by the repository's own go, lazy, sumdb-verified) | Go mutation testing (`audit:mutants`' Go leg — its own weekly workflow, `repo-mutants.yml`; and `test:go-mutants`, the gate's own jobs, on the lines a change adds, #2977, #3237): no unexplained surviving mutant, adopted per repo by a pattern-free `.gomuignore` — chosen over gremlins and go-mutesting on a measured comparison (#1356) |
| gobco (`go:` backend, built by the repository's own go, lazy, sumdb-verified) | Go condition coverage as a floor of its own (`go-branches`, #1546), held in the deep tests (`audit:coverage-go-branches`), never the gate: each operand of `&&` and `\|\|` taken both ways, one package per call; chosen over gocoverageplus on a measured comparison |
| yamllint (`pipx:` backend via aqua-backed uv, the belt's `pypi` environment) | YAML lint in the gate (`lint:yaml`), full rule inventory at error + `--strict`; the belt adds the one check it lacks, a file opens with `---`, its header comment below (#3464), which `fix:yaml` writes |
| typos (`typos`, the belt pin) | Spelling of contents and file names in the gate (`lint:typos`), config delivered as `mise/typos.toml`; given git's tracked list, `vendor/` left out (`belt/typos.py`, #3917), with `--force-exclude`, never its own directory walk, so untracked output (`mutants.out/`) is not read and tracked hidden paths (`.github/`), which the walk skipped, are (#1986) |
| editorconfig-checker (`aqua:`, binary `editorconfig-checker`) | Whole-file hygiene in the gate (`lint:editorconfig`) against `.editorconfig`, the org's one written indentation rule |
| gitleaks (`aqua:gitleaks/gitleaks`) | Secret scanning at commit depth in the gate (`lint:gitleaks`, full history, `--redact`) |
| hadolint (`aqua:hadolint/hadolint`) | Dockerfile lint in the gate (`lint:hadolint`), every severity fails (`--failure-threshold style`) |
| cargo-machete (`github:` backend, upstream sha256s) | Unused Rust dependencies in the gate (`lint:machete`, static) — proven first in a consumer |
| cargo-nextest (`github:nextest-rs/nextest`, `version_prefix = "cargo-nextest-"`) | The Rust test runner a repository's `test` task runs through `measured`, the one a mutant of a plain package is judged by (#3217), and the one a Rust test task can be sharded on (#2666): its adapter deals each shard its tests by exact filterset (#2664). It runs no doctests, so a Rust repository runs `cargo test --doc` as a task of its own, `test:doc`, through `measured` for the shard refusal (#3094); that task measures no Rust (#3145). Defaults, no retries; a mutant's run alone is given an order, its slowest tests last and a quicker one that has caught a mutant first (#3249, #3898) |
| Valgrind (`conda:valgrind`, conda-forge's build, a sha256 for every package, no attestation, Linux only) | The instruction count of a command case in `audit:speed` (#3313), in the deep tests, never the gate: `cachegrind`'s "I refs", which repeats run to run where a time does not. A Go program's does not repeat, and on arm64 it crashes under Valgrind as its runtime starts (measured on stele, #3313): such a case is judged by its time alone. Upstream releases source alone, and the runner's package manager would leave it unpinned. Renovate moves the pin through the preset's conda-forge rule (#1743) |
| cargo-semver-checks (`github:` backend, TOFU checksum) | Public API vs published baseline (`audit:semver` — network, Monday cron, per repo), and vs a pull request's base (`break:check`, the gate's lint leg, #1906) — proven first in a consumer |
| cargo-mutants (`cargo:` backend, compiled `--locked`, pinned `lazy`) | Rust mutation testing (`audit:mutants`' Rust leg — its own weekly workflow, `repo-mutants.yml`, never the audit; and `test:rust-mutants`, the gate's own job, on the lines a change touches, #2977): no unexplained surviving mutant, never a score; adoption is a tracked `.cargo/mutants.toml`; an equivalent mutant is recorded at its site, `// mutants:equivalent <mutation>: <reason>`, from which the leg derives the exclusion (#1355, #1987) — proven first on release-lab |
| pytest, with pytest-xdist, coverage, Hypothesis and mutmut (one uv project in the belt, `mise/pytest/`, every package pinned exact and locked by hash, mutmut by commit, #2498, #3310) | Python's test runner (#2177): the canon's suite and every repository's `test` run pytest under the belt's `mise/pytest.toml` (`-c`, every warning an error but pytest's own temp-cleanup warning, #2807), measured by `measured`; mutmut is `audit:mutants`' Python leg (its own jobs in `repo-mutants.yml`, never the audit) and `test:python-mutants`, the gate's own jobs on every mutant of the Python functions a pull request touches (#2698, #3089): no unexplained surviving mutant; adoption is a tracked `setup.cfg` `[mutmut]` section, each exclusion a `# pragma: no mutate -- <reason>` on the mutant's line; mutmut keeps its own map of which tests reach each function from one whole-suite run, which a push to the default branch makes for the runs after it (#3310), and judges each mutant by the tests that run its line; a mutant no test reaches in process is red (#2177, superseding cosmic-ray, #1771); mutmut is given its inputs by its three documented routes, its own `[mutmut]` section for the unit suite it judges by and what the copy holds beside the package, `PYTEST_ADDOPTS` for the belt's `-c`, and its two xdist keys with their one warning filter (#2706) |
| StrykerJS (the repository's own, from its lockfile; the belt pins nothing) | TypeScript mutation testing (`audit:mutants`' TypeScript leg — its own jobs in `repo-mutants.yml`, never the audit; and `test:typescript-mutants`, the gate's own job, on the lines a change adds, #2977): no unexplained surviving mutant; adoption is a tracked root `stryker.config.json`, each exclusion a `// Stryker disable next-line <Mutator>: <reason>` at its site; run `--inPlace` (#1358) — proven first on monumental-archive |
| `lint:test-adoption` (the belt's own rule, `belt/testing_adoption.py`; no tool) | Adoption is required, not opt-in (#1910): the four mutation legs and `coverage:check` skip clean where their file is absent, so the gate requires adoption — a repository that ships Rust (a `Cargo.toml` outside `vendor/` and `fuzz/`), Go (a root `go.mod`), Python (a `*.py` that is not `test_*.py`, `prop_*.py` or `conftest.py`) or TypeScript (a source that is not a declaration, test or spec) adopts that language's mutation leg and tracks a `.coverage-floor`, red by name otherwise; file names say what is shipped, and each leg's own first step says whether it is adopted (#2895) |
| cargo-auditable (`github:rust-secure-code/cargo-auditable`, repo-side pin, upstream sha256s) | Release build input of every class that ships a Rust binary (#1334), prebuilt where the `cargo:` backend compiled it per job (187–252 s on edtf v1.3.5). The pgrx-extension class takes the same prebuilt binary: mise installs it on the runner from the caller's pin and lock, and the build mounts it read-only into the container at `/usr/local/bin` (#2710), where it had compiled it with `cargo install` from the same pin, a release tag handed to an installer that takes a crate version. Not `aqua:`: mise's baked registry has no entry (mise 2026.11.6: `no aqua-registry found for rust-secure-code/cargo-auditable`). `mise lock` at 0.7.7 records, for all four platforms, checksums equal to upstream's `.tar.xz.sha256` files (measured 2026-11-17); on Linux mise selects the `unknown-linux-gnu` asset, not musl. A locked install took 2.9 s. Reopen when a mise release's baked aqua registry carries the package |
| sqlfluff (`pipx:` backend via aqua-backed uv) | SQL lint in the gate (`lint:sql`, all core rules, dialect postgres) + `fix:sql` — proven first in monumental-archive-db |
| shellcheck + shfmt over mise task files (`lint:shell`) | Task shell lives in files (#2189): every belt task is an executable bash file under `mise/tasks/`, named by its stanza's `file =`, and `shfmt --find` names it by its shebang, so `lint:shell` holds it at the delivered level (`enable=all`, SC2310 held off, #1997) as it holds every shell file — plus `fix:shell`. `lint:task-shell` reds shell in a `run`, a task file that does not open with that shebang and strict mode (#3114), and a comment that opens as a mise directive and is none, which mise warns of at each start (#3969). `belt/belt_shell.py`, the extractor that linted TOML strings (#619), is deleted with `lint:belt-shell` and `fix:belt-shell` |
| clippy (rustup component of the repo's own pin) | Rust lint in the gate (`lint:rust`): every group at deny, restriction and nursery (#2943) included, minus twenty-six named exclusions (#3215), `-D warnings`, org knobs in the canon's `mise/clippy.toml`, every member of every workspace the tree tracks linted as its own package, workspace by workspace (#2004), and every entry of the repo's `rust` pin naming its rustup profile (#2982); in the gate its passes also run on each other platform the repository's `shards.toml` names (`lint-platform:rust`, #3361) — plus `fix:rust` |
| rustfmt (rustup component of the repo's own pin) | Rust format check in the gate (`lint:rust`, same task): the canon's `mise/rustfmt.toml` at rustfmt's **stable** maximum, `style_edition` pinned, over every workspace the tree tracks (#2004) — plus `fix:rust` |
| a second pinned `rust` toolchain (`core:rust`, repo-side) | The declared minimum compiled in the gate (`lint:msrv`): every crate that publishes is built at a pin of exactly the `rust-version` it declares, and `belt/msrv_plan.py` holds `Cargo.toml` and `mise.toml` in agreement about which version that is |
| `aqua:theseus-rs/postgresql-binaries` (repo-side, one pin per major) | A real Postgres for the gate: the pgrx extension compiles (`lint:pg-clippy`) and its suite runs at every declared major (`test:pgrx`), with `belt/pgrx_postgres.py` holding the crate's `pgNN` features and the repository's pins in agreement |
| `github:unicode-org/icu` (repo-side, macOS only, TOFU checksum) | ICU's headers for building a pgrx extension on a Mac: the prebuilt Postgres is configured `--with-icu` and ships the dylibs without the headers, and pgrx binds every Postgres header from 0.19.3. `belt/pgrx_env.py` adds them per Postgres major, and holds one release per ICU major the pinned Postgres builds name: the single-table form for one, the array form for more (#1774) |
| a canon-written check, no tool (`belt/vendored.py`, `belt vendored`) | Every tracked file under any `vendor/` directory pinned byte for byte to an upstream commit or archive (`lint:vendored`), against the `PINNED.toml` beside it — the other half of every `:!vendor/**` in the belt |

**clippy, and the three things standing it up settled** (#445). The
belt's Rust gate, `lint:rust`. Three rulings worth keeping, because each
was reached by running the tool rather than reading about it.

*The ladder is stated as groups minus exclusions, never as a list of
lints to enable.* Both forms measured identically at standup — 97
findings on release-lab either way — and they fail in opposite
directions. A list of lints to enable is fail-open: when a toolchain bump
adds restriction lints, they are absent from the list, so enforcement
quietly fails to grow and nothing goes red. Stated as
`-D clippy::restriction` minus named exclusions it is fail-closed: a new
lint arrives already enforced with no canon edit, and a name that upstream
renames away stops excluding anything, so the finding it was hiding
fires and the gate reddens where someone reads it. The same reasoning
governs every belt list of rules, an unstable group's included, where
the tool has a group switch that takes exceptions.

*Nursery is on as a group, as a stable one is (#2943).* It is clippy's
unstable group. From 2026-12-22 (#2931) to 2026-12-25 the ladder named
each of its lints, so one a Rust bump added was off, nothing said it
existed, and it stayed unread. The ladder denies `clippy::nursery` as a
group, and a lint a bump adds arrives on: the bump's pull request is red
where the code meets it, and there it is read as a question about the
code. A nursery lint's remedy can change what a program does or costs,
so none is applied unread: one that changes behaviour is decided in an
issue, and one the Code standard refuses turns the lint off, by name in
`EXCLUSIONS`, with its reason here.

The change moved no finding: the group's 52 lints at Rust 1.100.1 are
the 52 the ladder named. One has left since, `redundant_pub_crate`
(#3253), below.

*An exclusion is named the day it is decided (#3236).* The ladder is one
list, and each repository runs it on its own Rust. Under `-D warnings` a
name a toolchain does not know is an error (E0602), so a lint Rust N
added could not be excluded while any repository was on N-1. The ladder
passes `-A unknown_lints`, rustc's own lint for that, after the groups
and before the first exclusion: rustc reads the words in order, so a
group clippy does not have is still an error, and an allow after the
unknown name would change nothing. Measured at 1.97.1, 1.99.1 and
1.100.1: an exclusion the toolchain does not know is clean, and one
clippy renamed or removed is still red. The cost: a misspelt lint name
in a repository's own `#[expect]` is no longer reported. Such an
expectation excuses nothing, so the finding it was written for is still
red.

*A lint name the toolchain does not hold is red wherever it is written
(#3236).* cargo passes a manifest's `[lints]` entries ahead of the
ladder's words, so neither `-D warnings` nor the allow reaches them:
rustc warns that the name is unknown, renamed or removed, and exits 0.
Such an entry turns nothing on, and the repository believes it does. So
`lint:rust` reads the three out of clippy's output and sends each name
to where it is written: one requested with `-A` to the ladder, one at
any other level to the repository's `[lints]` or `[workspace.lints]`
table, and one with a source span to that attribute. `lint:pg-clippy`
reads clippy's status alone: no extension crate has a table of its own,
and `lint:rust` judges the workspace's table on its other members.

`suboptimal_flops` is on by the owner's ruling (2026-12-22). Its remedy,
`mul_add`, was probed on iiif-server's rotation sampler at 1.100.1. It
changes output bytes: of 36 rotated outputs, the 45°, 135° and 225° ones
differ, 12 to 70 pixels each, by one level in one channel. On an x86-64
musl build, whose baseline CPU has no fused multiply, rotating a
2000×2000 image went from about 800 ms to about 1,010 ms (emulated on an
arm64 host, so the ratio is indicative); on arm64 there was no
difference. The lint stands: the cost is a question about that build
target, and is iiif-server's.

*A lint is excluded by name, on evidence (#3215).* Its group stays on,
so one a Rust bump adds arrives enforced: the bump's
pull request goes red where the code meets it, and it is judged there.
A lint leaves when its own page gives a purpose the org's code does not
have, or its remedy changes nothing or changes behaviour, and the org's
sites show it: every one expected, or conformed to by a spelling that
changes nothing. A category is never the reason. `EXCLUSIONS` in
`belt/clippy_ladder.py` is the one list, twenty-six names, and the
evidence for each is below.

Until 2026-12-25 the bar was a contradiction, and that is still the
evidence for most of the first fourteen. clippy's own book says
the restriction group must not be enabled wholesale, because its lints
contradict each other — enabling it as a group even makes clippy lint
you for doing so (`blanket_clippy_restriction_lints`, allowed here with
exactly that as its reason). Nine are the pairs where obeying one
lint disobeys another: `implicit_return` against style's
`needless_return`; `question_mark_used` against `question_mark`;
`self_named_module_files` against `mod_module_files` (the org enforces
the 2018 self-named layout); `pub_with_shorthand`, whose name is
inverted — it *bans* `pub(crate)`, so the org runs `pub_without_shorthand`
instead; `semicolon_outside_block` against `semicolon_inside_block`,
which is on; `separated_literal_suffix`, since the
org writes `1_u32`; `big_endian_bytes` and `little_endian_bytes`, because
all three endianness lints together ban every byte conversion and what
the org actually wants banned is target-dependent `_ne_bytes`, explicit
endianness being what reproducibility requires; and
`inline_asm_x86_intel_syntax`, Rust's own `asm!` default being Intel.
`multiple_crate_versions` is allowed for a different reason entirely —
the duplicate policy is stated once, in `mise/deny-org.toml`, and its
exceptions in the `deny.toml` of the repo whose tree they describe
(docs/dependency-track.md).

The tenth, `arbitrary_source_item_ordering`, is a contradiction of the
same kind, just with an org ruling on the other side rather than another
clippy lint. It demands alphabetical source items, and this organisation
has already decided that question twice the other way: `rustfmt.toml`
keeps `reorder_keys` off because "alphabetical reordering destroys
semantic grouping", and `yamllint.yaml` disables key-ordering with the
same reason recorded. A lint that contradicts two standing rulings is
mechanical to exclude; leaving it on would have meant the belt enforcing
in Rust exactly what the belt forbids in TOML and YAML.

The eleventh, `unneeded_field_pattern`, is the first pair ruled
*against* the idiomatic form (2026-11-15, iiif-server#181). Rust 1.99
added `rest_pattern_accessible_field` to the restriction group, and the
two lints are mirror images: each one's "use instead" example is the
other's finding. Measured at 1.99.1 with both on, all four ways of
ignoring a field fail — `A { .. }` and `A { w, .. }` on the new lint,
`A { w: _, h: _ }` and `A { w, h: _ }` on the old — so no repository
could conform, and the bump reddened iiif-server (75 findings) and edtf
(11) on arrival. Which of the two goes was decided on their stated
reasons. The old lint's is brevity: `..` "is shorter". The new lint's is
correctness: a rest pattern "might lead to unhandled fields when the
struct changes". That is the argument the ladder already enforces for
enums through `wildcard_enum_match_arm`, where a catch-all arm is banned
so that a new variant must be handled; keeping `..` for struct fields
would have been the inconsistent ruling. So the old lint is excluded and
the new one stands. On a toolchain older than 1.99 the exclusion costs
only the old lint, since the new one does not exist there.

The twelfth, `single_call_fn`, was excluded on two measurements
(2026-11-23, #1995), at this ladder on a scratch two-crate workspace,
cargo 1.97.1, clippy 0.1.97. It reports any function with one caller,
and its remedy is to inline it. First, it contradicts pedantic's
`too_many_lines`: one function of 107 lines is `this function has too
many lines (107/100)`, and the same body split into two named steps is
`this function is only used once` on each step, so a body over the
threshold can satisfy neither. That contradiction is conditional: it
bites only when a function passes 100 lines, where `implicit_return`'s
bites at every site. Second, its premise is false wherever a caller is
outside the crate. A `pub fn` with one caller at home and a second in
another workspace member is still `only used once`, because clippy
lints one crate and the org holds `avoid-breaking-exported-api = false`
on purpose; the same holds for a caller in JS across the wasm boundary
and for a caller a macro generates (pgrx's `#[pg_extern]` wrappers, its
`#[pg_test]` runners, and the `pg_test::setup` /
`postgresql_conf_options` hooks its runner calls once per test, which
reddened edtf when a change left one `#[pg_test]`). Which of the pair
goes was decided on their stated reasons: `too_many_lines` stays,
because its reason is a bound on what a reader holds at once, and
`single_call_fn` goes, because its own documentation concedes that
splitting a large function "often improves readability by giving names
to its parts" — the split it forbids. Every site in the org suppressed
it: 46 of 46 across edtf, iiif-server and release-lab, none recording
an inlining.

The thirteenth, `tests_outside_test_module`, is not a pair outside
pgrx. It reports a `#[test]` outside a `#[cfg(test)]` module, and it
fires in the one place that module gates nothing: measured the same
day, a top-level `#[test]` in `tests/top.rs` — the layout the Cargo
Book gives for integration tests — is a finding, and the same test
wrapped in `#[cfg(test)] mod` in `tests/wrapped.rs` is clean. A
`tests/` file is compiled only as a test target, where `cfg(test)` is
always true, so the remedy changes nothing a compiler or a reader
gains. It is excluded because its remedy gates nothing where it fires,
and because every site suppressed it — 29 files across edtf and
iiif-server, every one a test target, none under `src/` — which is the
waiver #694 refused under another name. In a pgrx crate it is a strict
contradiction, below.

The fourteenth, `pattern_type_mismatch`, is a pair with `ref_patterns`
(2026-12-24, #3133). Each one's remedy is the other's finding, so a
`match` that borrows from a reference had no accepted form. Measured at
this ladder on a scratch crate, Rust 1.100.1, where `Failure::Other`
holds a `String`:

```rust
pub fn modern(failure: &Failure) -> &str {
    match failure {
        Failure::Missing => "missing",
        Failure::Other(words) => words,
    }
}

pub fn asked_for(failure: &Failure) -> &str {
    match *failure {
        Failure::Missing => "missing",
        Failure::Other(ref words) => words,
    }
}
```

`modern` is `type of pattern does not match the expression type`
(`pattern_type_mismatch`), whose remedy is to dereference with `*` and
bind with `ref`. That is `asked_for`, and it is `usage of ref pattern`
(`ref_patterns`). `String` is not `Copy`, so there is no third form.
With `pattern_type_mismatch` allowed, `modern` is clean and `asked_for`
is still a finding. `ref_patterns` is the one kept, because the form it
accepts is the language's own since default binding modes (Rust 1.26,
2018), and is what the org's files already write. The excluded lint's
stated reason is that it "increases ownership hints in the code", for
which its own page recommends an editor's type display. The pair was
live wherever a value was matched behind a reference: 16 sites in 7
files of iiif-server at `311a48f`, 11 of them with no accepted form,
under file-wide expectations that hid each new site.

*Eleven more are for other code, or ask for nothing (#3215).* Each was
read on its own page (`cargo clippy --explain`, Rust 1.100) and measured
2026-12-25 on the three repositories that track Rust: edtf at
`84e4d2f`, iiif-server at `41e3508`, release-lab at `b460731`. No issue
or pull request in the org records a bug any of them caught.

| Lint | What its page says it is for | In the org, and why it is off |
| --- | --- | --- |
| `integer_division_remainder_used` | "In cryptographic contexts", timing side channels | Every site expected: 21 in edtf under file-wide blocks, 4 expectations in iiif-server. The org has no constant-time code |
| `float_arithmetic` | "some embedded systems or kernel development" | 7 function-level expectations in iiif-server, where iiif-server#311 found the Image API's arithmetic "has no other form" |
| `missing_trait_methods` | "should typically be enabled on a specific trait `impl` item rather than globally" | 73 sites in edtf, 60 of them one `impl Iterator`; 9 expectations in iiif-server. The remedy writes out defaults the trait already gives |
| `missing_inline_in_public_items` | Crates that want their methods inlined across crates "even when LTO is disabled" | edtf builds with `lto = "fat"` and expects 159 sites; iiif-server publishes nothing and carried 23 `#[inline]` on 22 public functions; release-lab 6 on 6 |
| `modulo_arithmetic` | "If you interop with different languages" | 3 expectations in iiif-server, and no rewrite |
| `integer_division` | "very often a mistake" outside "very specific algorithms" | 10 sites in edtf and 4 expectations in iiif-server, all date and pixel arithmetic. Its only remedy, a float division, changes the result: iiif-server#390's exact rounding had to expect it |
| `non_ascii_literal` | "editors and other programs out there that don't work well with Unicode" | 28 expectations in edtf. The remedy is an escape nobody can read |
| `else_if_without_else` | "Some coding guidelines require this (e.g., MISRA-C:2004 Rule 14.10)" | 1 expectation. The remedy is an empty `else {}`, which changes nothing |
| `min_ident_chars` | "can be very noisy when enabled; it may be desirable to only enable it temporarily" | 527 sites in edtf. It reports the `e` of an error passed on and `c` for a character as it reports `y` and `m` in date arithmetic |
| `cognitive_complexity` | "We used to think it measured how hard a method is to understand", left in restriction "so as to not mislead users" | 1 expectation. Its page names `too_many_lines` instead, which the ladder holds |
| `pub_use` | "A project may wish to limit `pub use` instances" | 5 `pub use` in the org, all of them edtf's public surface, all under one expectation |

*The twenty-sixth, `redundant_pub_crate`, is a pair with rustc's
`unreachable_pub` (#3253).* It is the one nursery lint that is off. Each
one's remedy is the other's finding, so an item of a private module that
a sibling module uses had no accepted form. `unreachable_pub` is allowed
by default; edtf and iiif-server set it to `warn` in their own
`[workspace.lints]`, and the ladder's `-D warnings` makes it an error.
Measured 2026-12-25 on a scratch crate that sets it, Rust 1.100, one
function in a private module, called from the crate root:

| Written | Finding |
| --- | --- |
| `pub(crate) fn` | `redundant_pub_crate` |
| `pub(super) fn` | `redundant_pub_crate` |
| `pub(in crate) fn` | `redundant_pub_crate` |
| `pub(crate) fn` in a `pub(crate) mod` | `redundant_pub_crate` |
| `pub fn` | `unreachable_pub` |

With `redundant_pub_crate` excluded, `pub(crate)` and `pub(super)` are
clean, and `pub` is still a finding. Which of the two goes was decided
on what each guards. The excluded lint's page gives a preference in
style: "Writing `pub(crate)` is misleading when it's redundant due to
the parent module's visibility." `unreachable_pub` keeps `pub` meaning
exported, so it guards the crate's public surface. The pair was found at
13 items of edtf, 6 in `edtf-normalize` and 7 in `edtf-core`.

*What stays on, recorded so it is not proposed again (#3215).*
`indexing_slicing`, `string_slice`, `arithmetic_side_effects`,
`as_conversions`, `unwrap_used`, `expect_used`, `panic` and their kind
are what the ladder is for. `module_name_repetitions` is the standard
library's own naming, and iiif-server's 13 expectations of it each give
a reason of their own. `exhaustive_enums` and `exhaustive_structs` hold
a real promise of a published crate. `std_instead_of_core` and its two
siblings serve edtf's `no_std` crates. The three `shadow_*`,
`absolute_paths` and `default_numeric_fallback` each have an accepted
form: a scratch file written in the forms a parser takes had 15
findings under the ladder before the eleven left, and none after.

*An expectation of a lint the ladder allows is refused (#3215).* An
`#[expect]` sets the lint's level where it stands, whatever the command
line says, so an excluded lint's expectations stay fulfilled and silent:
probed at 1.100.0, `#[expect(clippy::float_arithmetic)]` on a function
that multiplies floats is no finding under a ladder that allows the
lint. #1995's were removed by hand in two repositories. So `lint:rust`
refuses every one by file, line and lint, reading the names from the
ladder's own flags: the exclusions, `unknown_lints`,
`multiple_crate_versions` and `blanket_clippy_restriction_lints`. It is
a guard, and is named as one: no clippy setting reports an expectation
of an allowed lint.

*Private items are held as clippy ships (#3215).* `mise/clippy.toml`
set `check-private-items = true` until 2026-12-25. Clippy ships it
false, and has no setting that holds private items and lets a test go.
So `missing_panics_doc` fired on every test that asserts, and all 62
test files in edtf (28) and iiif-server (34) opened with a file-wide
expectation of it, the one line #2946 had left; in edtf it also held 17
private functions to `missing_errors_doc`. The four lints that read the
setting (`missing_errors_doc`, `missing_panics_doc`,
`missing_safety_doc`, `unnecessary_safety_doc`) now stop at `pub`.
`missing_docs_in_private_items` does not read it and is in the group, so
a private item still needs its doc comment, and an `unsafe` block, public
or not, its `undocumented_unsafe_blocks` comment. The rule for a boolean
there is the tool's maximum where the tool has a form for what is left.

Two settings went with it, because no lint on the ladder reads them:
`allow-comparison-to-zero` is `modulo_arithmetic`'s alone, and
`module-items-ordered-within-groupings` is
`arbitrary_source_item_ordering`'s, off since #687 (clippy's
configuration reference).

*A type's `impl` blocks are read one module at a time (#3258).*
`multiple_inherent_impl` stays on, and `mise/clippy.toml` sets
`inherent-impl-lint-scope = "module"`. The lint's page gives its reason,
"Splitting the implementation of a type makes the code harder to
navigate", and three scopes: `crate`, the default, `file` and `module`.
At the default it reports a type whose methods live in the module that
owns each concern, which is how edtf-core is built. Measured 2026-12-25
on edtf at `84e4d2f`, with its file-wide expectations deleted: five
findings, four of them `impl Edtf`, one block per concern
(`enumerate.rs`, `relation.rs`, `summary.rs`, `types.rs`), and one true,
`impl ValueError` written twice in `types.rs`. With the setting, the
last alone. The four had no accepted form: forwarding methods in one
file widen four modules' helpers to `pub(crate)` and move public docs
away from their code, and the other answer is one reason written on four
blocks. `file` was not taken: edtf's modules are one file each, and the
module is the unit its architecture is stated in. So the rule in
`mise/clippy.toml` has a case for a setting that is neither a boolean
nor a threshold: one that narrows what a lint reads is taken where the
wider reading has no accepted form in the org's code and the narrower
one still finds the real case.

*`.expect("…")` is how a Rust test makes a fallible step (#2933).* A
test's failure signal is a panic, and the ladder refused every form a
test had for one. `mise/clippy.toml` sets `allow-expect-in-tests = true`
since 2026-12-22. It is the one `allow-*-in-tests` setting that is on,
because it is the one case with no accepted form: `.expect("…")` is
`unwrap_used`'s own remedy, while `assert!` satisfies `panic` and
`.get()` satisfies `indexing_slicing`.

Measured the same day on one scratch package in two shapes, at its
workspace root and as the member `crates/probe` of a workspace, each
form in a target of its kind, at Rust 1.97.1, 1.99.1, 1.100.0 and
1.100.1 (clippy 0.1.97, 0.1.99 and, for both 1.100s, 0.1.100).
`$LADDER` is the words `flags()` in `belt/clippy_ladder.py` returns, and
`$CONF` a directory holding `mise/clippy.toml`, with the setting and
without it:

```bash
CLIPPY_CONF_DIR="$CONF" rustup run "$TOOLCHAIN" \
  cargo clippy --all-targets --keep-going -- $LADDER
```

Without the setting, every `.expect("…")` below is `expect_used` at all
four, in both shapes. With it, a row that names no shape reads the same
in both:

| Form | 1.97.1, 1.99.1 | 1.100.0, 1.100.1 |
| --- | --- | --- |
| `.expect("…")` in a `#[test]` function | accepted | accepted |
| `.expect("…")` in a helper in a `#[cfg(test)]` module | accepted | accepted |
| `.expect("…")` in a helper in a `tests/` file, package at the workspace root | `expect_used` | accepted |
| `.expect("…")` in a helper in a `tests/` file, workspace member | `expect_used` | `expect_used` |
| `.expect("…")` in `benches/` (`harness = false`) or `examples/` | `expect_used` | `expect_used` |
| `.unwrap()` in a `#[test]` function | `unwrap_used` | `unwrap_used` |

The two `tests/` rows part on the path rustc is given. From 1.100
clippy's `is_in_test` also accepts an integration test file, which it
knows by a path that starts with `tests`
([rust-lang/rust-clippy#16786](https://github.com/rust-lang/rust-clippy/pull/16786)).
Cargo runs rustc from the workspace root, so a member's test file never
matches:

```text
root:   rustc --crate-name t --edition=2021 tests/t.rs
member: rustc --crate-name t --edition=2021 crates/probe/tests/t.rs
```

[rust-lang/rust-clippy#13981](https://github.com/rust-lang/rust-clippy/issues/13981),
on test settings in integration tests, examples and benches, is open.
Clippy's 1.100 changelog names the change for `unwrap_used` alone; that
`expect_used` moved in the same release is measured here, not read
there. Every org Rust package with a `tests/` directory is a workspace
member, so the org's form is #2946's: a helper outside a test function
returns its `Result` or `Option` to the test, which expects it there.
`allow-expect-in-tests` is the only setting in `mise/clippy.toml` that
is on and acts through `is_in_test`, so no other setting's record
depends on this detection.

One finding is the same at all four, in both shapes, with the setting
and without it: a test that returns `Result` and uses `?` is
`panic_in_result_fn` for its assertion, so `?` is not the way out. That
day it was `missing_errors_doc` too, and a test that only asserts was
`missing_panics_doc`, because `check-private-items = true` held private
functions to both; the setting is gone (#3215, above).

*The ladder was recalibrated against a real codebase (#687).* The 97
findings above are release-lab's — a fixture of small crates — and the
canon tracks no Rust at all, so until 2026-08-21 nothing had run this
ladder over a production tree. Importing edtf (#669) did: **955 errors
across roughly thirty restriction lints** from `mise run lint:rust` at
belt `1818749`, on a tree `cargo check` compiles cleanly. (The same tree
read 896 at belt `511af95` earlier the same day; a count from this ladder
is only meaningful with the belt SHA that produced it, which is why both
are stamped.) One of them, `arbitrary_source_item_ordering` at 113
findings, was the exclusion above. The rest stood, and edtf
conformed to them per site with `#[expect(..., reason = "...")]` — the
decision being that the ladder is right and the codebase answers to it,
not the reverse. Read the 97 as what a fixture measures, never as what
this ladder costs a real repository.

*In a pgrx crate the thirteenth is a strict contradiction (#813).* It
was first excluded for pgrx crates only, on this measurement, and has
been excluded for every crate since #1995. `tests_outside_test_module`
demands `#[cfg(test)]`. pgrx demands
`#[cfg(any(test, feature = "pg_test"))]`, because `cargo pgrx test`
compiles the tests INTO the extension under that feature and runs them
inside a live Postgres; under a bare `#[cfg(test)]` they are not built
into the extension at all and the suite finds nothing. Two tools, one
module, incompatible attributes — the same test the ones above pass, with
pgrx standing where the other lint usually stands. Measured on edtf's
extension crate the first time it was ever linted at this level: **7 of
73 findings** were this lint, one per `#[pg_test]`, on a module carrying
exactly the cfg pgrx documents. It is named in `belt/clippy_ladder.py`
rather than left to seven `#[expect]` attributes in every pgrx crate in
the org forever. Since #1995 there is one ladder for every crate, and
`lint:pg-clippy` lints an extension at exactly what `lint:rust` uses.

*What that first linting cost, recorded so the next one is not a
surprise.* The remaining **66** findings on `edtf-postgres` are ordinary
import debt of the #687 kind, not structural: 26 `missing_assert_message`,
13 `single_call_fn`, 9 `missing_panics_doc`, 5 `min_ident_chars`, 3
`default_numeric_fallback`, 2 each `missing_inline_in_public_items` and
`too_long_first_doc_paragraph`, and singletons including `wildcard_imports`
on `pgrx::prelude::*` and `inline_modules` on the `pub mod pg_test`
harness. release-lab's `lab-pg` reads 20 of the same classes. Each was
checked against pgrx's requirements and ruled no contradiction — which
is why they were debt to work through rather than exclusions to add.
That ruling was wrong for the 13 `single_call_fn`: they were the
contradiction measured later (#1995), and the lint is excluded now. So
are `min_ident_chars` and `missing_inline_in_public_items`, and
`missing_panics_doc` stops at `pub` (#3215).
The crate carried the debt for forty releases because `CLIPPY_EXCLUDE`
hid it.

*An `#[expect]` is written against a clippy configuration, not a lint
name (edtf#201).* So a crate can be held at exactly one. Measured on
`edtf@3106121`: seven `#[expect(clippy::missing_panics_doc)]` on private
`#[pg_test]` functions were correct under `lint:pg-clippy`, which
delivers the org `clippy.toml`, then with `check-private-items = true`
(until #3215), and a hard error under the repo's own `pg:lint`, which
set no `CLIPPY_CONF_DIR`: there the lint stops at the `pub` boundary, never
fires, and an expectation that does not fire is an error under
`-D warnings`. Neither run was wrong about the code. The suppression
itself depends on the configuration, which is why a repo-local clippy
task beside the belt's is not a second opinion but a contradiction, and
why the remedy was to delete `pg:lint` rather than teach it the org
ladder. Two corollaries from the same work. An expectation on an
allow-by-default lint is silent wherever that lint is off, so it proves
nothing there. And an expectation on a lint that counts callers cannot be
unconditional if the test module also calls the function: with tests
compiled the lint has two callers and goes quiet, so the shape that
survives both targets is
`#[cfg_attr(not(any(test, feature = "pg_test")), expect(...))]`. The
lint this was measured on, `single_call_fn`, is excluded since #1995;
the point holds for any expectation whose finding depends on which
targets are compiled.

*The whole workspace is linted every run, one crate at a time (#726).*
Under `-D warnings` a clippy finding IS a compile error, so a red crate
emits no metadata and every crate that depends on it is never linted at
all — which means the counts in the paragraph above are not what they
say they are. The 955 was `edtf-core` alone, with four crates behind it
unseen; iiif-server's 24 became 319 the moment the last `iiif-core`
finding was cleared, because the S3 backend behind it had never once
been linted (#669, #671). `--keep-going` is the flag cargo offers for
this and it is not enough: the Cargo Book defines it as building "as
many crates in the dependency graph as possible, rather than aborting
the build on the first one that fails to build", which covers siblings
and never a dependent, because a dependent has nothing to compile
against. Measured at `-j1` on a two-crate fixture carrying this ladder —
independent crates, the plain run reported 1 of 2 and `--keep-going` 2
of 2; the second crate depending on the first, both runs reported the
first alone. So each member is now linted as its own primary package,
with `cargo metadata`'s `workspace_members` naming the population and
the clippy book's `--no-deps` keeping a red dependency from failing the
pass before its dependent is ever reached. The task prints the crates it
linted and the crates that went red, in both directions, so a truncated
run can never read as a whole one. On the iiif-server import branch
that is 194 finding sites in one crate before and 470 across three
after, with `iiif-server` and
`iiif-sources` linted for the first time; on the edtf branch the verdict
is unchanged and the green line now names all five crates it covers.
`fix:rust` mirrors the population — `--workspace` rather than the
workspace's default members — but not the mechanism: `cargo fix` caps
lint denials to warnings and says so in its own note, so one pass
already reaches every crate (measured, both).

*Every workspace the tree tracks, not the root's alone* (#2004). The
task decided a repository had Rust from its tracked `Cargo.toml` files
and took the crates from the root workspace, so a tracked crate outside
it was never formatted, linted or fixed — in all three Rust
repositories that was `fuzz/Cargo.toml`, a cargo-fuzz crate that was its
own root until #2930 made it a member, and three unformatted fuzz
targets passed a green gate in edtf. Each tracked manifest is now
resolved to its workspace root by
`cargo locate-project --workspace`, and `lint:rust`, `fix:rust` and
`lint:pg-clippy` run their cargo legs once per root, with
`--manifest-path`, the same ladder and the same features; the
population line names its root, and a root outside the checkout is
red. Measured 2026-11-23 on the three
repositories' fuzz crates at this ladder: 6, 13 and 27 findings, 6 to
14 s cold each.

*A cargo-fuzz crate is built as cargo-fuzz builds it* (#2093,
2026-11-26): a member whose manifest carries `[package.metadata]
cargo-fuzz = true` gets `--cfg fuzzing` appended to its `RUSTFLAGS` (or
`CARGO_ENCODED_RUSTFLAGS`) in `lint:rust`, `fix:rust` and `lint:msrv`,
so the targets a fuzzer runs are linted ungated; `lint:deny` reads the
manifest, not a build, and is unchanged. The flags are the harness's own
cargo call's and no other member's (#2930): set for the workspace they
would lint product code under a cfg no ordinary build has.

*The exception mechanism is `#[expect(..., reason = "...")]` and nothing
else, and its scope is one item.* No clippy flag can beat a source
attribute: a crate-level `#![allow(clippy::pedantic)]` silences every
level the task sets and exits 0, and `-F` only downgrades that to a
warning it still exits 0 on. `--force-warn` defeats attributes but is
capped at warn, so it cannot fail a gate. Two checks close it together.
restriction's own
`allow_attributes` and `allow_attributes_without_reason` — both
arriving with the group — make an OUTER `#[allow]` (plain or under
`cfg_attr`) a hard error and an unreasoned suppression a hard error.
They see nothing else: an inner `#![allow(…)]`, plain or under
`cfg_attr`, and an `allow` level in a manifest's `[lints.*]` or
`[workspace.lints.*]` tables compile past them and exit 0 under the
belt's own command (measured, #1857; a `[lints.rust]` allow silences
rustc's lint today, since `-D warnings` raises only warn-level lints).
So `lint:rust` refuses those forms itself, over tracked files:
`rust_suppressions.py` takes the sources' attributes from
`belt/rust_source.py`, the belt's one reader of them (#3838), and reads
every `Cargo.toml` with `tomllib`. What is left is `#[expect]`, which
errors the moment it stops being needed, except in two cases the same
module refuses. Where the ladder allows its lint, it never errors
(#3215, above). Where it stands on a module or a crate, one site fulfils
it as well as a hundred do, so it hides each site added under it, and
the org had removed the form by hand four times (#3230). That is an
inner attribute at the top of a file or an inline module and an outer
one on a `mod`, for any lint, plain or under `cfg_attr`; the expectation
goes on the item, with a reason true of that item. The task also refuses
crate-level suppression of a whole group by name. All four are policing
rather than construction, and are named as such: no clippy setting
bounds an expectation's scope.

**rustfmt, and why its maximum is smaller than it looks** (#445). The
format half of `lint:rust`, sharing the task with clippy on the
lint:go/lint:python precedent — one language, one subject-named task.

*The ceiling is stable's, and that is the whole design.* Nearly every
rustfmt option that would tighten anything is nightly-only:
`error_on_line_overflow`, `error_on_unformatted`, `wrap_comments`,
`comment_width`, `format_strings`, `format_code_in_doc_comments`,
`normalize_comments`, `normalize_doc_attributes`, `imports_granularity`,
`group_imports`, `reorder_impl_items`, `format_macro_matchers`,
`condense_wildcard_suffixes` — and `required_version`, which would have
pinned the formatter itself. What remains stable is mostly already at
maximum by default, because rustfmt's defaults *are* the Rust Style
Guide. So the org's config is short by necessity, not by restraint.

*Two fail-open surfaces, both measured, both turned into checks.* An
unknown key in `rustfmt.toml` is a warning with **exit 0**, and a
nightly-only option on a stable toolchain is a warning with **exit 0**
(`Warning: can't set wrap_comments = true, unstable features are only
available in nightly channel`). Either one formats to a weaker standard
behind a green gate, so `lint:rust` fails on any rustfmt warning rather
than trusting the exit code. This also caught `hex_literal_case`, which
the online reference lists as stable and 1.97.1 rejects — the reference
documents master, not any released toolchain, exactly as it did for the
clippy config. The option is wanted and blocked until it is stable in a
toolchain the org pins.

*`style_edition = "2024"` is the one setting that fixes a defect rather
than tightening taste.* rustfmt invoked directly defaults to style
edition 2015 while `cargo fmt` infers it from Cargo.toml, so the same
file formats two ways depending on how it was called — upstream's own
README warns about it. Pinned, both agree, and every repo formats to the
current Style Guide whatever edition its crate declares.

*Suppression is held to clippy's standard, minus the mechanism.*
`#[rustfmt::skip]` takes no reason and has no `#[expect]` analogue, so it
can never retire itself. A whole-file `#![rustfmt::skip]` is refused
outright; a narrow one must carry a `// rustfmt-skip: <why>` marker, the
idiom `lint:capability-boundary` already uses. All four states — a
formatting diff, a whole-file skip, an unmarked skip, and a marked one —
were run against a throwaway crate before this landed, because a check
that cannot go red is a claim.

*`cargo fmt` rather than tracked files*, which inverts the belt's usual
rule. rustfmt walks each target's module tree, so a `.rs` file no crate
references is never visited — but such a file is not a build input
either, and rustc cannot see it any more than rustfmt can. Feeding
it the tracked list would additionally mean choosing an edition in the belt,
when Cargo.toml states it per crate and `cargo fmt` reads it there.

**The nightly question, open and deliberately not answered here.**
Adopting a pinned nightly would unlock rustfmt's unstable options and,
more importantly, cargo-fuzz's sanitizers — the actual gap behind "already
on the belt, not at maximum" (#445). mise can pin a dated nightly
(`rust = { version = "nightly-2026-07-20", ... }` installs and locks), so
determinism survives; a bare `nightly` would not, and is excluded by the
gate rule. The two tools pull differently, though. Fuzzing is per-repo
and belongs to `audit:fuzz` on the cron, so nightly there is opt-in by
the repos that fuzz and never touches the gate — which also lets
`lint:fuzz-build` become a lint that only reads (#374). A formatter is
org-wide-or-nothing: a half-nightly org formats to two standards with
nothing red. Costs on both: a dated nightly is not Renovate-bumpable, so
it would be the org's only hand-maintained version pin. *Reopen:* the
cargo-fuzz standup, where the payoff is finding memory bugs rather than
wrapping comments.

**Two gaps recorded rather than closed.** clippy cannot be belt-pinned:
it is a rustup component of each repo's own toolchain, so repos can in
principle run different clippy versions and a Rust bump changes what is
enforced with no canon change. Renovate bumping every repo to the same
version is what keeps them level in practice, and the levels
being stated as groups means a newer toolchain is strictly stricter
rather than differently strict — so the skew is bounded in the safe direction,
and a guard asserting version equality would be machinery policing
machinery. Rust also stays out of the belt deliberately: the belt carries
what the *belt* needs to run (Go for `go run stele`, Python for the
`pipx:` venvs), while repos carry what they *build* with — and every
cargo-needing belt task skips clean without a Cargo.toml, so nothing in
the belt needs cargo in a non-Rust repo. Second gap: `mise/clippy.toml`
is an allow-list of knobs, and unlike the lint levels it cannot
self-extend, so a future clippy option with a permissive default would be
missed silently. An unknown key is a hard error, so removals and renames
fail loudly — `min-ident-chars-lint-trait-impl`, taken from clippy's
online reference, which documents master rather than any released
toolchain, was rejected by 1.97.1 on the first real run. Closing the
remaining half would take an `audit:*` task diffing the config against
the toolchain's accepted key list.

**Zero Rust in the canon** — `lint:rust` skips clean here, like biome,
golangci-lint, sqlfluff and the existing Rust pair, so the rule set is
exercised first in release-lab. Stated outright rather than left to be
discovered: at adoption the full set measured 97 findings there across
ten lints, 72 of them one missing manifest block, and the task's own
plumbing (config delivery, component assertion, exit path) was run
against that repo before this landed.

**One lint enabled but inert.** `clippy::excessive_nesting` ships with
`excessive-nesting-threshold = 0`, which disables it. Any other value is
a number the org invented rather than the tool's maximum, so it stays
enabled and silent until someone argues a threshold. *Reopen:* a nesting
depth the org actually wants to refuse.

**The declared minimum is compiled, not asserted** (#820). `rust-version`
is a public API: cargo refuses to resolve the package for a consumer on
an older toolchain, so raising the real minimum without saying so is a
silent breaking change. edtf carried an `msrv:` job as a **required**
status check before its import; it vanished on conformance and nobody
ruled that it should — the same class as #813, a check that stopped
existing rather than one that went red. `lint:msrv` replaces it in the
belt, applicability-guarded on a tracked `Cargo.toml` and skipping clean
otherwise.

*The repository pins its MSRV toolchain; the gate does not fetch one.*
`cargo msrv verify` is the tool built for this and is refused on the
gate's one hard law — it resolves the declared toolchain through rustup
at run time, and nothing network-dependent belongs in `ci`. So the MSRV
toolchain is a second entry in the repo's `rust` list, carried by
`mise.lock` like every other input, and `lint:msrv` compiles at it with
`RUSTUP_TOOLCHAIN`. That works because mise's rust backend installs
*through* rustup — measured: `mise install rust@1.82.0` puts
`1.82.0-<host>` in `~/.rustup/toolchains`, and `RUSTUP_TOOLCHAIN=1.82.0
rustc --version` reports 1.82.0 — the same mechanism `audit:fuzz` uses to
reach a repo's dated nightly.

*Which makes the version a fact in two files, so the two are compared
rather than either trusted.* `Cargo.toml` stays the source: the promise
is read from `cargo metadata`, which resolves `rust-version.workspace =
true` inheritance, and a declared minimum with no pin of exactly that
version is red with a remedy naming both files. The failure this
prevents is not "no check" — it is a **green check at the wrong
version**, which bumping the pin alone would otherwise buy. Matching is
patch-exact on the zero-padded form: `rust-version = "1.82"` promises
that 1.82.0 builds, and a green run at 1.82.1 answers a question nobody
asked. That is not pedantry about a hypothetical, either — mise publishes
rust `1.82.0` and no bare `1.82`, so the org's declared form and the
org's pinnable form differ by exactly this component.

*Measured on the two repos that declare a minimum, before this landed.*
edtf declares 1.82 and pinned no toolchain at it: red, with both files
named. With `{ version = "1.82.0" }` added to its `rust` list its five
gate-compiled members build clean at 1.82.0 — the promise was true, and
had simply gone unverified since the import. Planting `u64::midpoint`
(stabilised 1.85) in `edtf-core` then reds the same run at E0658 while
the stable pin compiles it without complaint, which is the whole shape
of the defect in one diff. release-lab needs no second toolchain at all
— its minimum *is* its build pin — but it exposed a defect of its own on
the first run: its `[workspace.package] rust-version` is inherited by no
member, so cargo reports `null` for all four and the declaration reaches
neither a consumer nor clippy's `incompatible_msrv`, contradicting the
comment written beside it. An inert declaration is invisible to
everything except a check that reads cargo's account rather than the
file's text.

*The number is derived from what a build compiles* (#1850, #4000). A
publishing crate declares the higher of Debian stable's rustc and the
highest `rust-version` among the crates outside the workspace it is built
with. Which those are is `cargo tree`'s answer for that crate, over normal
and build edges, for every target, with the features `lint:msrv` compiles
it with, every one or a pgrx extension's own major; what each
declares is `cargo metadata`'s. The graph `cargo metadata` prints is not
read for it: that is the graph cargo locks, unified across the workspace,
and it holds an optional dependency that is off where a feature that is on
names it weakly (`dep?/feature`). Measured 2027-01-01 with cargo 1.100.1:
a walk of it reached 13 crates from release-lab's `lab-cli`, whose tree
lists 8, and took 1.85 from `jobserver`, which no build of it compiles.

*What is compiled is what is promised: every member that publishes.* No
exclusion holds one out (#2676), so each is compiled at the minimum it
declares, with every feature on, or a pgrx extension's highest major
alone. A repository names no other set of features: none has features
that cannot all be on at once, so the switch that named one was removed
(#4000, 2027-01-01).

*A member that does not publish declares no minimum* (#2953,
2026-12-22). A `rust-version` is a promise to someone who compiles the
crate on a toolchain of their own. A crate with `publish = false` has no
such person: whoever builds it builds a clone, on the toolchain the
clone pins. So `lint:msrv` derives nothing for it, compiles it at no
minimum, and reds a number it declares; a crate that publishes is held
as before, one that declares none included (#1909). Measured that day at
belt `.github@v1.84.0`: iiif-server publishes no crate, yet declared
1.97 on all four members and pinned `1.97.0` beside its stable, and a
std-only member (iiif-server#202) derived 1.85 and owed a third
toolchain, 1.1 GB on macOS arm64. The number also governs the lockfile:
under resolver 3 cargo resolves to the lowest `rust-version` in the
workspace, so on a copy with that member at 1.85, `cargo update
--dry-run` (cargo 1.100.1) locked to "highest Rust 1.85 compatible
versions" and downgraded crc-fast and icu_collections; with none
declared it locks to "highest Rust 1.100.1 compatible versions". #1909
had refused an opt-out for an unpublished crate because a dependency's
number already covers it: that answers a crate someone consumes, and
this one has no consumer. The key is cargo's own, not a switch: a crate
that sets it cannot reach a registry. *Refused:* one number per
workspace, which would hold edtf-core's users (1.85) to edtf-postgres's
1.99.1 for nothing; the workspace's number for such a member, verified
for nobody and still in the resolution; and leaving it free to declare,
which is a picked number again.

**The gate compiles what the publish path builds** (#813). edtf's v1.3.0
publish failed all ten pgrx jobs on a parse error, and the gate had been
green: it had never compiled that crate. A task existed and could not
matter — `pg:lint` sat outside the `lint:*` wildcard, so `ci` never
collected it, and it exited 101 on an unmodified tree, so it had never
once passed. #687's class exactly: not a test that was skipped, a test
that could not fail. release-lab carried the identical blind spot and had
simply not published into it yet.

*What replaced it.* `lint:pg-clippy` lints the extension at the org's
level, `test:pgrx` runs its suite at every major the crate declares, and
`lint:gate-surface` holds the publish stub's majors to the crate's
features. All three are belt tasks, because a
repo-local task is what failed: the fix for a check nothing collected is
not a better-written repo task but a task the wildcard takes, in a file no
repository edits.

*Nothing is declared that can be derived.* A member is a pgrx extension
when it depends on `pgrx` **and** carries `pgNN` features; its majors are
those features. So `CLIPPY_EXCLUDE = "edtf-postgres"` — the line that hid
the crate for forty releases — is deleted rather than corrected, in both
repositories, and `belt/gate_surface.py` is the single reader that
`lint:rust`, `lint:msrv`, `lint:pg-clippy`, `test:pgrx` and `fix:rust` all
consume. Four copies of that answer would have drifted; the exclusion was
the first copy to.

*The switch itself is deleted* (#2676). No org repository set
`CLIPPY_EXCLUDE` once #813 removed it from edtf and release-lab, yet
every Rust task still read it, and `test:pgrx` honoured it while
`lint:pg-schema` did not: one surface filtered two ways, on a value
nothing set. The belt no longer reads it. Every member of the workspace
is on the gate's compile surface, compiled, linted and tested, and no
derivation can filter one out; a repository's `CLIPPY_EXCLUDE` is
ignored.

*Postgres is pinned by the repository and everything else is the belt's.*
Belt tools install in every repository in the org, so five majors in
`mise/include/base.toml` would cost stele, monumental-archive, iiif-server and
the canon ~200M each for a Postgres they never use — and the org's own
rule already settles it: the belt carries what the belt needs to run,
repositories carry what they build with. So the repository pins
`aqua:theseus-rs/postgresql-binaries` once per major, and the belt owns
the task, the derivation and the agreement check that every declared major
has a pin. The full provisioning measurement — both platforms, both
mechanisms, what each costs — is recorded on #813; the short version is
that the aqua package installs in seconds with a checksum, carries
`include/server`, needs no apt or brew package on either platform, and
leaves the mise install directory untouched after a full `cargo pgrx
test`.

*The fan-out is mise's matrix* (#3463). `test:pgrx:major` runs once per
pinned Postgres, side by side under `test:pgrx` and a runner each in the
gate, whose matrix is what `mise run --matrix-json` prints. Task matrices
are an experimental mise feature. The pins are read in the `pgrx`
environment, `mise.pgrx.toml`, held to the majors the crate declares, and
handed over with `--matrix`, because a task's own `matrix` is a literal
map that reads no pin (mise v2026.12.20). A cell runs on its own version;
mise installs every version the file pins, about two seconds more a row
for five (run 52222875294). Rejected: a `matrix` in each repository's
`mise.toml`, which states every version twice.

*The one correction the belt supplies.* The prebuilt macOS `pg_config`
reports its BUILD machine's flags — an `-isysroot` into an Xcode that does
not exist here and an `-I` into a Homebrew that does not either — and
pgrx hands them to clang, so bindgen dies on `inttypes.h`. `pgrx_env.py`
prepends the machine's real SDK to both `BINDGEN_EXTRA_CLANG_ARGS` and
`CFLAGS`; both are needed, because the cshim is compiled by cc-rs, which
never reads a bindgen variable. Linux needs no correction.

*And the second, which arrived with pgrx 0.19.3.* The same `pg_config`
records `-I/opt/homebrew/opt/icu4c@78/include`: the prebuilt Postgres is
configured `--with-icu`, and it ships ICU's dylibs and none of its
headers. Through 0.19.2 that was invisible, because pgrx bound a chosen
subset of Postgres's headers and none reached ICU. 0.19.3 binds all of
them, `pg_locale.h` includes `unicode/ucol.h`, and on a Mac without
Homebrew's icu4c the build dies in bindgen — measured on release-lab at
pg14 and pg18 alike, in `test:pgrx`, `lint:pg-clippy` and
`coverage:check` together. The runner is unaffected: `libicu-dev` is in
the image. A gate that cannot run locally is the promise in CLAUDE.md
broken for one class of crate, so the headers are supplied rather than
the gap excused.

They are pinned by the repository, beside its Postgres and by the same
rule: `github:unicode-org/icu`, the project's own source archive
(`asset_pattern = "icu4c-*-sources.tgz"`), restricted with `os =
["macos"]` so the runner never downloads what it already has. Not aqua —
ICU publishes no macOS binary and no attestation, only a source archive
with a detached GPG signature mise does not check, so the lockfile's
checksum is trust-on-first-use, the cargo-semver-checks precedent and
stated as such. It costs 28M to fetch and 121M on disk, on a Mac, in a
repository that builds an extension; in the belt it would cost every
repository that. Nothing is compiled: bindgen and the cshim read two
header directories, and the extension links against nothing of ICU's —
the server that loads it carries its own.

Which ICU is derived, not declared. `pgrx_env.py` reads the major out of
each pinned Postgres's own `pg_config --cppflags` and reds if no pin of
that major exists, naming the line to add, or if the pin is not the
source archive; headers from another major would bind declarations the
shipped dylibs do not have, and nothing downstream would say so.

One release per ICU major the pinned Postgres builds name (#1774). ICU
renames its symbols per major, so a repository that holds one Postgres
major back across a release where upstream's ICU moved needs two sets of
headers, and one include path cannot serve both. It does not have to:
every cargo call that compiles the extension names one Postgres major,
so each adds that major's headers in a subshell with that one call, and
no major's include path reaches the next. One ICU major is the
single-table pin; more is the array form, one table per major, which
mise installs side by side:

```toml
"github:unicode-org/icu" = [
  { version = "78.3", version_prefix = "release-", asset_pattern = "icu4c-*-sources.tgz", os = ["macos"] },
  { version = "79.1", version_prefix = "release-", asset_pattern = "icu4c-*-sources.tgz", os = ["macos"] },
]
```

A mixed set is a supported state. Every task checks each major it will
build before anything compiles, and reds once, naming every ICU major
with no headers pinned and the whole pin to write. The accepted cost,
the owner's decision on #1774: an ICU major new to a repository is seen
only on a Mac, so a Postgres bump that brings one is green on the runner
and red on the first Mac run, by name, with the pin line to add. No
macOS job is in the gate for it. Only ACTIVE mise entries
count, on both sides — a copy installed by hand is not a pin, and the
first draft of this check passed on exactly that. The preset disables
major updates for the package for the same reason: an ICU major moves
when a Postgres build moves, by hand, never because a newer one exists.
Measured on release-lab at pgrx 0.19.3: `cargo pgrx test` green at pg14
and pg18 with the headers supplied, red without.

*A trap worth the line it costs.* These tasks pass records to bash `read`
loops with `IFS` set to tab, and **tab is a whitespace separator, so bash
collapses a run of them**: an empty field does not arrive empty, it
vanishes and every field after it shifts left. Measured here as a plain
crate whose empty major list made its directory arrive as its majors,
which then handed cargo a package spec as a positional argument. Every
record field is therefore non-empty by construction (`-`, `default`), and
a table test asserts it so the placeholders are not tidied away later.

**Config delivery: the belt hands its own configs to its own tools**
(#445). A config only a belt tool reads lives in `mise/` and is passed to
the tool by the task — `CLIPPY_CONF_DIR`, `--config-path`, `--config` —
rather than copied into every repo. Copies were the older shape, and
their weakness was that a scaffold improvement reached no existing repo
and nothing compared a repo's copy to it (a file that has to be tracked
is now generated and compared, `lint:canon-files`, #3344). Measured rather
than feared: release-lab was missing EIGHT scaffold files for five
releases, found only by running a newer belt against it. The fix is
deletion, not detection — a repo with no copy has nothing to drift, and
no check needed writing.

**mise delivers the belt itself (#3459, 2026-12-28).** `include` merges
the belt's tools and environment into a repository's `mise.toml`, and a
`git::` entry of `[task_config] includes` brings its tasks, both from one
commit, to a laptop and to a runner alike. It replaced a hook, a cache of
trees, two copied files, a statement of where they were and a check on
them. The task include is experimental, so every repository's mise runs at
`experimental = true`; mise is pinned, so the feature moves only in a
bump, whose own gate shows a break. Two limits shape the files. An
included file carries no `[settings]` and no tasks, so the settings are a
fragment of the repository's own config, `.config/mise/conf.d/canon.toml`,
which the canon writes and `lint:canon-files` holds (#3598), and every task
is a file with `#MISE` lines. mise reads that fragment before the root's
`mise.toml`, which overrides it, so the lint also refuses a setting the
fragment makes in any other config. And a mise
started inside a task first undoes what `[env]` set, so nothing a task
hands to `mise run belt` rides in `[env]` (belt/coverage_run.py).

What made it possible: mise has no template for a global config's own
directory (`{{config_root}}` is the home directory for one), so tasks had
begun carrying private resolution blocks — six of them. `ORG_BELT_DIR` is
computed once in the belt's `[env]` via `exec()`, covering both carriers
(CI's `MISE_GLOBAL_CONFIG_FILE`, the local `conf.d` symlink) in one
expression, identifying the belt by a file only the belt has so a
differently-named symlink still resolves. 28ms per invocation. That
`exec()` needed six fixes, each one way its inspection of the machine
landed on the wrong tree, and was deleted (#2190), and the variable went
after it (#3459): a task is a file in the canon's tree and finds the
configs beside it from its own place.

**taplo was the last belt linter with no delivered config, and TOML width
was per-repo by accident** (#691, 2026-08-21). `lint:toml` passed no
`--config` at all, so taplo auto-discovered a repo-local `taplo.toml` and
the org's TOML format was whatever each repo happened to say — edtf at
`column_width = 120`, this repo at taplo's default 80, neither written
down. Not the vacuous-green trap (taplo's defaults are a real standard)
but the quieter one, where a verdict depends on a file nothing tells a
repo to carry, and where the org had no *stated* answer.

Delivered as `mise/taplo-org.toml`, and the width question was settled by
the org's own recorded rule rather than by the number in the issue. The
rule is rustfmt's — "a width the org invented is our opinion, not the
tool's" — so a tool's default stands unless a MECHANICAL constraint
derives another, the way yamllint's 130 comes from unbreakable pin lines.
No such constraint exists for TOML: `column_width` decides when arrays
expand and collapse, and it does not wrap strings. So 80, taplo's own
default, at which this repo's sixteen TOML files were already clean.

The "120-column org canon" both #691 and edtf's own `taplo.toml` cite
does not exist — measured against the delivered configs: 130
(`.editorconfig`, yaml and sh), 100 (rustfmt, its default, left alone),
80 (rumdl prose, its default). edtf cites "yamllint, markdownlint" for
its 120 and neither says 120. edtf reformats four files at its pin bump,
all of it `mise run fix:toml`.

`allowed_blank_lines = 1` is the one setting raised above taplo's
default, and it is the only knob here with a strictness axis rather than
a taste: the default of 2 lets an author choose one blank line or two,
and a format check accepting two spellings of one thing checks less than
one accepting a single spelling. Free for this repo, measured. The
options NOT taken are recorded in the file with their costs
(`indent_tables` 2 files here and 8 in edtf, `compact_inline_tables` 2
and 11, `align_entries` 11 and 14) — each rewrites the corpus to an
aesthetic nobody chose, which is a style, not a level. `reorder_keys`,
`reorder_arrays` and `reorder_inline_tables` are written out as false
because this file is where someone would go to turn them on, and the
category call against alphabetical reordering was already made for
yamllint's `key-ordering`.

Two mechanics decided the guards, and both are the shellcheck pair
from #696 in another costume. `--config` REPLACES a discovered config rather
than merging with it (measured: with the belt's file passed, a local
`array_trailing_comma = false` has no effect), so a repo-local
`taplo.toml` cannot lower the format — which is why it is refused rather
than tolerated: it could only be a file someone believes in that does
nothing. And an unreadable `--config` is a WARN at **exit 0**, taplo
formatting on at its own defaults, so the task checks the file before
running — without that check a belt that never arrived reports a green
gate at a level nobody chose (mutation-checked). #2191 culled that
check: the file is delivered from the belt's own tree, beside the task
that reads it, so a belt that never arrived has no task to run either.

The delivered file is `taplo-org.toml`, not `taplo.toml`, for the reason
`biome-org.json` carries its suffix: the belt lives inside the canon, and
a delivered file under the discovered name is caught by the very refusal
it enforces. Measured, not predicted — with the natural name this repo's
own gate reported `tracked: mise/taplo.toml` and exited 1. The same
collision sat latent in `lint:rust`, which refuses `*/clippy.toml` and
`*/rustfmt.toml` while the belt delivers both under exactly those names;
it was invisible only because that task skips a repo with no tracked
`Cargo.toml`, and the canon tracks none.

**For clippy the rename road is closed, and closed in the fail-open
direction** (#746, 2026-08-24). `CLIPPY_CONF_DIR` names a *directory*,
and clippy reads `clippy.toml` or `.clippy.toml` inside it and nothing
else — measured three ways on release-lab with one deliberately invalid
key in the file: under `clippy.toml` and under `.clippy.toml` clippy
refuses to start, and under `clippy-org.toml` there is no error at all,
clippy lints on at its own defaults and exits 0. A `-org` rename here
would not fail to deliver loudly; it would deliver nothing quietly,
which is the exact trap the delivery rule exists to prevent. Renaming
`rustfmt.toml` alone would then put the two Rust configs on two
different roads to buy nothing, so the road is refused whole.

`lint:rust` instead excludes the two literal delivered paths when — and
only when — the tree tracks `security/identity.toml`, the canon's own
identity declaration (#579). The guard is identity, not path: a consumer
that tracks its own `mise/clippy.toml` is refused exactly as before, so
no shadow config hides behind the belt's directory layout. This is not
the `ORG_BELT_DIR` comparison #691 rejected, which assumed the belt
directory and the working tree name one checkout and went false-negative
on a second clone; an identity file assumes nothing about where the belt
arrived from.

The boundary needed a third clause, and #445 supplied it by measurement:
**a config may only be delivered when the tool treats it as data.** The
moment a tool derives its project root from the config's LOCATION,
handing it one from outside the tree silently changes what the tool
sees. biome does exactly that. Given `--config-path` into the belt
directory, its scanner looks for the project beside that copy, finds
none, and every project- or type-aware rule stops working while the
syntactic ones carry on — no error, no warning, a green gate. One
byte-identical config in two locations, measured on monumental-archive:
**69 findings never reported** — `noUnnecessaryConditions` 65,
`noUnresolvedImports` 2, `useImportExtensions` 1, `useArraySortCompare`
1 — and **73 false ones invented**, `noUndeclaredDependencies` reading
93 where the truth is 20, because it was hunting for `package.json` in
the canon. All 17 of biome's type-aware rules were dead the whole time.

So biome's config is now **generated inside the tree and kept there**,
at `.belt/biome-org.generated.json`, which a line in the clone's
`.git/info/exclude` ignores (`belt/scratch.py`): correct anchoring, and
nothing for a repo to `.gitignore`. It was at the root itself until a
cached lint, whose sources are the files git does not ignore, failed when
the file vanished under it (#3584), and then in a folder made for each
run until one task's folder vanished under another task's biome, which
scans the whole tree and judged nothing (#3858). So it has one place and
stays, and a run writes it only where its bytes differ. Not a repo-root
`biome.json` that `extends` the belt's copy — that anchors correctly
too, but a repo's own config merges ON TOP and can switch an org rule
off (proven), and a kept file that every run composes afresh has no
repo-side surface to lower. Since #695 the repo root may track a
`biome.json` again, but it carries the repo's DOMAINS and nothing else
and is merged in by the belt rather than read by biome — a nested or
`.jsonc` one is still refused outright, and that plus the generation is
the entire enforcement. The other eight delivered configs were swept
against the same test: ruff was the plausible suspect — its isort
first-party detection could have keyed on the config directory — and
measured identical from both locations; the rest carry no paths at all.

The boundary, stated once: **who reads the file, whose content it is,
and whether the tool reads it as data.** Twelve configs are delivered —
clippy, rustfmt, arbitre, typos, ruff, biome (generated in the tree, per
above), yamllint, rumdl, sqlfluff, committed, cargo-deny's policy,
composed per run with the repo's own lists (#3861), and golangci-lint's,
composed per run with each module's path, read from its `go.mod`, and its
own bans (#3864). Two stay repo-side for content rather than readership:
`deny.toml` holds those lists, which describe one tree, and a module's
`.golangci.yml` those bans. biome additionally forced a rename:
it walks the tree and treats any `biome.json` below the root as a nested
root config that hard-fails, so the belt's copy is `biome-org.json`, a
name its discovery ignores. Otherwise: An editor
(`.editorconfig`, and the language configs whose LSPs read them), GitHub
(`renovate.json`), or the repo itself (`deny.toml`'s lists,
`.golangci.yml`'s bans, licences,
`REUSE.toml`) — those stay in the repo. Everything else is delivered.
*Reopen:* the language configs
(ruff, biome, golangci, sqlfluff, yamllint) are the live question — one
home versus in-editor linting on a fresh checkout.

**`committed.toml` is delivered, and the mixed-file case has an answer**
(#576). It was the boundary's hardest instance: the RULES are org
policy, but `allowed_scopes` is repo identity — as a Go module's own
bans are — and the two lived in one file. Five copies, four
distinct blobs, three still citing a `cliff.toml` retired in #507. Two
measurements decided the shape. `committed --config` REPLACES a
repo-local `committed.toml` rather than merging with it, so the typos
`-c` precedent does not carry over and the scope list cannot simply
stay beside the delivered file; and a partial `committed.toml` left in
a repo would silently become the WHOLE config for any bare `committed`,
which is a de-enforcement, not a compromise. So the belt COMPOSES:
`belt commits` (once `mise/committed.sh`, #2191) concatenates the
delivered rules with the scopes a repo declares as `ORG_COMMIT_SCOPES`
in its `mise.toml` `[env]` — the `FUZZ_TOOLCHAIN` pattern, a
repo-declared belt input — beside the canon's own, `deps` and `canon`
(#3292), and passes the result to committed. A
token that is not a scope fails the task rather than corrupting the
TOML. The old objection, that the commit-msg hook runs outside mise's
env, was answered by routing the hook through mise like every other
lefthook job (`commits:check`).

One more thing the delivery bought: `lint:commits` and the
squash-subject step both guarded on `[[ -f committed.toml ]]` and
skipped clean without one. A repo that never copied the file answered
to no commit canon at all and nothing said so. Delivered, the guard has
nothing left to skip on.

**The commit ceiling is wrap-aware, and that is now written down**
(#576). committed's `subject_length` fails a subject only when
whitespace sits past the limit — an over-long UNWRAPPABLE tail is
exempt. Measured on 1.1.11: the last space at index 72 passes, at 73
fails, whatever the total length. That is why roughly forty subjects
over 72 columns are on main, the longest 86, while `chore(canon):
update dependency github:monumental-archive/stele to v0.16.0 (#574)`
at 81 could not merge. `hard_line_length` is the knob that makes 72
literal for everyone; it is deliberately unset (a human subject ending
in a URL has an excuse). A bot's title is not held to the gate at all:
the squash-message step skips a pull request a bot authored, because
the bot regenerates its title and nobody present can fix it (#576),
and in the merge queue `lint:commits` skips a squash commit whose
author is a GitHub App, judging the entry's own commits alone (#2454).

**Duplicate-version skips now expire** (#445). An exception written for an
upstream lag outlives it by however long nobody looks — the failure
`#[expect]` exists to prevent. cargo-deny 0.22.3 says when one is dead:
`unmatched-skip`, `unnecessary-skip` and `unmatched-skip-root` are
warnings, as is every other allowance nothing uses, and `lint:deny` runs
it with `-D warnings` (#3861). The one it does not say is a `skip-tree`
whose root is in the graph and hides no duplicate, so `lint:deny` removes
each `skip-tree` in turn and re-runs; a variant that still passes proves
its entry is dead and the gate names it. `belt/deny_skips.py` writes the
variants from the decoded config: cargo-deny alone reads them, so no
comment is lost. The removal found a real one on its first run:
release-lab had a `pgrx` skip subsumed by `pgrx-tests`.

**shellcheck, retained despite the abandonment flag** (#290 finding 6).
Renovate's `abandonments:recommended` sweep flags shellcheck (last
release 2025-08-04) as past the abandonment threshold. Verdict:
retained, as a written exception rather than a silent one. shellcheck
is mature and feature-complete — a slow release cadence is its normal,
not its death — and it is the only engine arbitre can delegate
`run:` script analysis to, so dropping it would lower the belt's
enforcement to add none back. The exposure is also small: it parses
the org's own tracked scripts, offline, with no network surface.
*Reopen:* a shellcheck CVE, aqua dropping or freezing the package,
arbitre growing or switching script engines, or a maintained fork
becoming the community's canonical line.

**arbitre reads every workflow, and actionlint left** (#3538).
actionlint 1.7.12, released 2026-03-30, was still its newest version in
December: it did not parse the `$/` self-repository syntax, did not know
the `ubuntu-26.04` labels, and type-checked a call's inputs only in the
`./` form. The belt had grown two `-ignore` flags, 42 zizmor ignores and
lints of its own around it, and mise's registry marked it deprecated in
favour of arbitre, an actively maintained fork. Measured 2026-12-28 on
arbitre 3.2.0:

- mise's `packslip:github.com/jdx/arbitre` backend verifies a sigstore
  signature of arbitre's own release workflow, and the lock holds a
  checksum, a URL and the signer for each of the seven platforms.
- An undefined input to a `$/` workflow call is `unknown-workflow-input`,
  which actionlint passed. `tests/unit/test_actions_lint.py` holds a row
  for that and one for each bad case a retired lint of the belt's held.
- The strictest profile found two defects nothing else had:
  `dependency-review.yml` asked for a comment its token could not post,
  and `attach-release.yml` checked out with no `contents: read`, which a
  private repository refuses.

`mise/arbitre.yaml` is the one config, handed over with `--config-file`,
so a repository's own is never read: `profile: pedantic` and
`strict-exit: true`, every finding red whatever its level. Its settings,
each with its reason:

- `missing-timeout` is ignored for the jobs whose time is the repository's
  own code at a size the canon does not know, each by its file and its
  job: those of `repo-mutants.yml` and `repo-deep-tests.yml` that mutate,
  fuzz, measure or run property tests, `semver` in `repo-public-api.yml`,
  `audit` in `repo-own-audits.yml`, `rebuild` in `repro-latest.yml`,
  which waits for a release's rebuild, and `release-pr` in
  `release.yml`, which runs the suite where the gate kept no figures. A stated 360
  minutes would say nothing GitHub does not already do.
- `continue-on-error` is ignored for `coverage-upload` in `ci.yml`. The job
  judges nothing: it hands the gate's own reports to Codecov. Without the
  key a refused upload reds every repository's push run, and
  `belt/release/coverage_figures.py` refuses the figures of a run that did
  not succeed.
  Its option `steps` stays off: the two steps it reports in the org are
  stele's negative tests of its verify action, each followed by a step
  that fails unless the first one did.
- `max-run-lines` is off, because `lint:workflow-shell` holds the ceiling
  and the two count differently: arbitre counts a folded block of 16 lines
  as one, counts comment lines, and is quiet when an ignored block grows.
  One ceiling is counted one way, the one `lint:task-shell` shares.
- `unmatched-paths-filter` is ignored for the `dependencies` stub, its
  master and the canon's own copy: one text for every repository, and
  which of its paths match a file differs by repository.
- `shellcheck` has `reenable: [SC1091]`: a step that sources a file that
  is not there is named (#1715).
- `secrets-outside-env` allows four org secrets by name:
  `RELEASE_APP_PRIVATE_KEY`, `PROPOSE_APP_PRIVATE_KEY`, `ZENODO_TOKEN`
  and `CODECOV_TOKEN`. An org secret is set once for every repository,
  and GitHub has no environment at the org's level (#3543).
- `forbidden-uses` holds the org's Actions allowlist, the one copy in the
  belt; `audit:actions-allowlist` compares it with the live setting.
- `unused-ignore` judges zizmor's comments too (`zizmor: true`), which
  arbitre obeys whatever the config says.
- `generated-files: report` and `unpinned-uses: {actions-lock: false}`
  close two ways a file could be read less strictly: a comment saying a
  tool wrote it, and a tag pinned in a lock file beside the workflows.
- `config-secrets` and `config-variables` list the names a workflow may
  read. A misspelt one is an empty string at run time, with nothing red.
  The two lists are kept by hand, in the change that reads a new name.
- `timeout-too-long: {max: 60}` is the top step of the limits a job takes.
- `workflow-secret-scope: {job-level: true}`: a secret in a job's `env:`
  reaches every step of it, third-party actions included.
- `unsound-prefix-match: {refs: true}`: a test of how a branch's name
  starts passes for a branch anyone names to match.
- `agentic-actions: {any-trigger: true}`: an agent that may run any
  command is unsafe whoever can start it.
- `self-hosted-runner: {providers: []}`: the org runs GitHub's hosted
  runners alone, so another service's label is an unknown one.

shellcheck is named on the command line, because arbitre passes over one
it cannot find and refuses one it was told to use. The lint is not
cached (#3462): `unmatched-paths-filter` judges by the name of every file
in the repository.

Rejected, recorded so they are not re-proposed: waiting for an
actionlint release; the `correctness` profile as a like-for-like swap,
which misses both defects; arbitre's baseline, a debt list for findings
the code can take the form to remove; and `arbitre update` in place of
Renovate, which moves the pins.
*Reopen:* arbitre going unreleased as actionlint did, or its releases
losing their signature.

**The version comment beside a pin, and the age of what it names**
(#82, #3538). CLAUDE.md requires every `uses:` to carry "a full commit SHA with
a trailing version comment", and a check of the SHA is blind to what
follows it. The comment is what a human and Renovate read to judge
whether a pin is current, so its absence is a defect and a comment that
*lies* is a worse one. pinact held this until arbitre did,
and left the belt with actionlint. Three legs, split by what each needs:

- `lint:actions` — arbitre's `unpinned-uses` and
  `missing-version-comment` ask GitHub nothing.
- `audit:actions` — `ref-version-mismatch` resolves each SHA back to
  its tag to prove the comment is true, and `action-release-cooldown`
  (`days: 7`) carries the org's release-age floor to the one layer that
  lacked it (`minimum_release_age` governs mise tools,
  `UV_EXCLUDE_NEWER` Python dependencies). Both need the API and both
  move with the clock, so both are Monday-cron work, online in arbitre's
  `strict` mode: a lookup GitHub did not answer is red. Measured
  2026-12-28: `jdx/mise-action` v5.7.1, two days old, is reported, and a
  comment naming v7.0.0 beside v7.0.1's commit is.
- `fix:actions` — `arbitre --online=strict --fix` writes a tag as its commit with
  the version beside it. It moves no pin to a newer version: that is
  Renovate's job.

Two exemptions, each an `ignores` entry in `mise/arbitre.yaml`. The org's
own releases fan out at zero age, by design, so the cooldown passes over
`monumental-archive/*`. And **the signer is permanently unpublished, and
that is correct**: `monumental-archive/signer` has no tags and no
releases by design, so `stale-action-refs`, which reports a commit no tag
points to, passes over it. Its pins are commented `# main`, which says
only which line the commit came from; arbitre takes a branch's name as a
comment that follows the branch on purpose, and so accepts `# main` beside
any action. That is its documented choice, and the org takes it: what
`lint:action-pins` held beyond it was a case nobody needs. So does
`lint:actions` take `mutable-runner-label` as arbitre has it, which reads
`runs-on` and the matrix it selects from, and not a label another
expression gives (`lint:runner-pin` read every string of the file).

**zizmor left, and one tool reads the workflows** (#3569). zizmor entered
the belt as the only tool with its audits. arbitre has a rule for each,
in the config the gate already runs, so zizmor was a second pin, a second
ignore syntax and 620 lines of belt Python for findings one tool gives.
Measured 2026-12-28, zizmor 1.33.1 at its `auditor` persona against
arbitre 3.2.0 with the delivered config:

- On the canon's workflows, actions and templates, every ignore stripped:
  zizmor reports `self-repository` 50 times and `github-app` 9, arbitre
  the same, and `secrets-outside-env` 6 times besides.
- On the 209 workflows of zizmor's own test data, offline, zizmor reports
  an audit on a file 383 times. arbitre reports its rule for that audit
  on the same file, or the same finding under another rule, in all but
  six shapes, none of them in the org's workflows:
  - `persist-credentials: "true"` written out on a checkout (arbitre
    reports a checkout that leaves the key out);
  - a build cache (`Mozilla-Actions/sccache-action` and three more
    cases) in a job that publishes on a tag or a release;
  - a step whose `with:` is one expression, which hides its inputs;
  - an expression in the `title_template` and `body_template` of
    `tibdex/backport`;
  - `allow-unsafe-pr-checkout: true` in a workflow only `push` starts,
    which arbitre's documentation gives as its choice;
  - an `id-token: write` with a comment above it, which arbitre counts as
    documented.
- On the same data, online, arbitre reports `impostor-commit`,
  `known-vulnerable-actions`, `ref-confusion`, `stale-action-refs` and
  `archived-uses` wherever zizmor does, and four archived actions more.
  It does not report a pin commented `# v1` whose commit is not that tag;
  it reports the full-version form.

`audit:actions` runs arbitre's whole config, the gate's own, and selects
no rule, so one a bump adds arrives on (#3579). Two things are the belt's:
no `GH_TOKEN` is red, because arbitre goes on without a token, at 60
requests an hour, and a lookup it skips is red (`--online=strict`).
arbitre's offline rules read more online: a call into another repository
against the workflow it pins (`unknown-workflow-input`,
`missing-workflow-secret` and their two siblings), and a step's inputs
against the action's own `action.yml` (`unknown-action-input`). The
templates are read with no exception. They pin the last release, so an
input or a secret renamed since is red from its merge to the next release,
which is true of them. In the gate, `lint:canon-files` holds each one to
the shared workflow and the canon actions beside it.

Its one exception beside the two above is `unpinnable-action` on
`ossf/scorecard-action`: the action's own `action.yml` names its image by
tag, so no pin of the org's freezes it, and Scorecard publishes only from
that action. `ref-version-mismatch` needs none for the signer: it reads a
version, and `# main` is not one (#1340).

What two issues asked of zizmor stays held in the gate, each by a row of
`tests/unit/test_actions_lint.py`: a job that reads an environment's
secret with no `environment:` (`secrets-outside-env`, #1602, #1719), and
an ignore that suppresses nothing (`unused-ignore`, #2370). arbitre goes
on obeying a `# zizmor: ignore[...]` comment, whatever the config says, so
its option `zizmor` stays on: a dead one is red, as a dead ignore in
arbitre's own form is. `arbitre --migrate-ignores` rewrites the first into
the second.

Rejected, recorded so they are not re-proposed: keeping zizmor for the
six shapes, each a case of one audit arbitre holds in its other cases; a
belt lint for any of them; and reporting them to arbitre, whose rules take
reports of problems met in use.
*Reopen:* one of the six shapes in a workflow of the org's.

**A defect class this standup found in the belt itself, now closed.**
mise ran task bodies without `set -e`, so a task whose failure signal is
a tool's exit status silently passed if anything followed that tool.
`lint:python` ran `ruff check` then `ruff format --check`, so a lint
error was masked by the formatter passing — verified by introducing a
real violation and watching the gate stay green — and the action-pin legs
had the same shape with a trailing `echo`.

The cure is **global**: `[task_config] shell = "bash -euo pipefail -c"`.
All 78 bodies inherit it and none carries a `set` line of its own.
(Since #2189 task shell lives in files that run on their shebang, so
the same flags are every file's opening line, `set -euo pipefail`.)

This entry previously recorded the opposite — "the obvious one-line cure
does not work" and "the cure is per-task, not global" — and the
correction is worth keeping, because the measurement behind it was
right and only the conclusion drawn from it was wrong. The measurement
showed that flipping the shell reddens `audit:citations`. That is not
evidence the flag is wrong; it is the flag doing its job. Running the
whole set afterwards settled it:

| Task | old shell | strict | verdict |
| --- | --- | --- | --- |
| `audit:attestations` | red | red | pre-existing |
| `audit:actions` | red | red | pre-existing (GH_TOKEN unset locally) |
| `audit:template-pins` | red | red | pre-existing (pins behind canon) |
| `audit:citations` | green | red | the one real regression |

One task out of 78. A static scan had flagged 25 as candidates and
nearly all were already guarded or happened to hold on this tree, which
is exactly why the question was settled by running every task rather
than by reading them.

`audit:citations` collects with `xargs grep`, and **grep exits 1 for
"matched nothing"** — a legitimate answer, not an error. Both collectors
now end `|| true` with the reason beside them. Isolated rather than
guessed: the version collector matches 17 and exits 0, the run-URL
collector matches nothing and exits 1, because the docs cite no Actions
runs today. Since #1911 the walk is `belt/citations.py`, whose
collectors are regular expressions with no exit status to mistake, so
the `|| true` went with the shell.

The direction matters and is the general rule, not a detail of this
change. Strict-by-default with a named exception at each genuine site
beats a permissive default plus a preamble in every body: the second is
the same reading with a worse result — unsafe by default, opt-in, and no
way to prove every body was covered. Only 11 of 78 had remembered. A
rule you have to remember to apply is not a rule.

Worth recording how nearly the measurement was missed. A first
comparison run showed `audit:citations` failing under *both* shells,
which read as "pre-existing, not caused by the change", and the flip was
briefly treated as cleared. It was failing for an unrelated reason at
the time — a fake version string this very document had introduced as an
example, which `audit:citations` correctly flagged as a version cited in
docs and tagged nowhere. Fixing that unmasked the real result. A
confounded control looks exactly like a clean one, which is why the
settling run controlled every failure against the old shell
individually.

**jq, and the check for its whole class that was tried and abandoned**
(#82). jq is pinned at 1.8.2 because eleven belt tasks invoke it — nine
audit tasks parsing GitHub API responses, `fix:tracks`, and
`lint:bestpractices` in the gate — and it was never pinned at all. It sat
in the same position as `python3` and `curl`: a hard dependency of the
gate, satisfied by whatever the machine happened to have.

The interesting part is why nobody noticed. The belt's availability
canary looked like the check that would catch it, and was not: its tool
list was **hand-maintained**, so it proved the tools someone remembered
to list were present, and said nothing about the tools a task actually
invokes. jq was never missed by a check; there was no check. That canary
has since been deleted for exactly this, the entry below.

**The obvious fix does not work, and the attempt is recorded so it is not
retried blind.** A lint that parses task bodies, extracts invoked
binaries and asserts each is pinned or explicitly baseline was
prototyped against this repo. It produced roughly a hundred false
positives against a handful of real hits: bash keywords (`do`, `esac`,
`fi`), shell builtins, loop variables, and ordinary English from inside
`echo` strings are all indistinguishable from commands under a
first-word regex. Doing it correctly needs a real bash parser, not a
pattern. The class defect is therefore **open and known**, not closed —
which is the honest state, and better than a noisy check that would be
suppressed within a week.

One adjacent observation, recorded rather than acted on: 13 of the
belt's 72 jq invocations use `-e`. Without it jq exits 0 even when the
filter yields `null`, so a task reading a field that has moved gets an
empty value and a green line — the vacuous-success class the
audit-claims contract exists to forbid. Not blanket-fixable, since many
of those filters legitimately yield nothing and are checked by the
surrounding bash; it wants a per-site pass.

**yq, the one reader of workflow YAML** (#1840). The canon's laws read
workflow and action files by hand, line by line from indentation, and
each hand reader was a guess at the grammar patched shape by shape
(#1352, #1396, #1431, #1837). Measured 2026-11-20 at `cfcffe29` against
a real parser over the canon's 49 workflows, 181 jobs and 562 steps:
`tests/repo/release/test_job_installs.py`'s `steps()` missed no real step, and
returned 184 things that were not steps, in 50 jobs (every entry of a
`needs:` list sits at a step's indent), and 13 single-quoted `run:`
values with their quotes on. #1837 was a 40-line step body no law read,
because its block header carried a comment. No parser was available:
the belt pinned `jq`, `taplo`, `actionlint` and `yamllint`, and no YAML
reader.

yq 4.54.3 is pinned from the aqua registry (`mise tool yq` resolves the
short name to `aqua:mikefarah/yq`), its release publishes `checksums`
with a signature bundle, and the lock records cosign provenance for all
seven platforms. `belt/workflow_yaml.py` reads through it and nothing
else does: `document(path)` is `yq -o=json '.'` decoded by
`belt/decoded.py`, a file yq cannot parse is a `ValueError` carrying
yq's message, and `runs(path)` places every `run:` value (line, style,
the text after folding and chomping, name, shell, path, alias) by one
expression. The probe, on a scratch workflow holding a commented block
header, a flow mapping, a quoted `"run"` key, a folded block, an
anchored block, an alias and a quoted value, returned all of them; `on`
stays the string `on`; all 65 tracked YAML files in one call took
0.12 s. The module's own fixture holds every one of those shapes.

Rejected, recorded so they are not re-proposed:

- **PyYAML.** On the machine only inside yamllint's install, as a
  dependency no lockfile pins; a law cannot read through a parser whose
  version nobody chose.
- **The workflow linter as the reader.** It parses workflows and does not
  print what it parsed.
- **stele.** It parses workflows in Go, but it is the release engine,
  not a belt helper a test can call.
- **Patching the hand readers shape by shape.** That is the four issues
  named above.

**gh, a belt tool that was never stood up** (#3409). The belt's Python
starts `gh` across the audits, the settings commands and the release
path, and the belt pinned none, because every runner image and laptop
already had one. Measured 2026-12-27: the shared Mac ran 2.87.3, placed
by hand in February, and the gate's image 2.107.0, so one belt commit met
two sets of flags, and `gh issue edit --add-blocked-by` (2.94.0) existed
on one of them.

gh 2.108.0 is pinned by its registry name (`gh` resolves to
`aqua:cli/cli`), and the lock records a checksum and
`provenance = "github-attestations"` for all seven platforms. It is not
lazy: 23 modules call it, and it is in the base, which every task has, and
every job that takes the canon action (#3580). gh has sent
usage telemetry by default since 2.91.0 (`gh help telemetry`), so the
belt's `[env]` sets `GH_TELEMETRY = "false"`: a belt command reports to
nobody but its caller. Belt Python is also started outside a mise task,
where PATH may hold no `gh`: `belt/pinned.py` finds `gh`, `yq`, `jq`,
`stele`, and since #3580 `reuse` and `yamllint`, and refuses one PATH does
not give, so each command says what is missing itself (#3544). Which copy
comes first on PATH is mise's to settle, by its install, and the belt has
no test of its own for it (#3583). The last two are refused, found or not,
in a tree that tracks no `mise.pypi.toml`: an image's `yamllint` would
stand in for the belt's in the gate and not in a clone (#3589).
`tests/repo/test_belt_gh.py` runs a task under a real mise and holds the
version and the variable.

**A repository's own toolchain is found another way** (#3568). The image
carries a `cargo`, a `go` and a `node` too, and one that a repository
did not pin judged its code and was green (runs 52340081325 and
52340537385). The path does not tell them apart: mise installs Rust
through rustup, so a pinned `cargo` is the file the image's is,
`~/.cargo/bin/cargo`. So the belt starts `cargo`, `rustc`, `rustup`,
`go`, `node` and `npm` from the path `mise which` gives, through
`pinned.toolchain`. It ends 1 for a tool no config names and for one not
installed (runs 52344927921 and 52345181914), and the belt then refuses,
naming the command and the pin. Rejected: a job PATH of the system
directories alone, which still holds the image's `/usr/bin/go`.

Rejected, recorded so they are not re-proposed:

- **A machine-wide `gh` through `mise use -g`.** Inside a checkout mise
  is locked: it refuses a global tool its lockfile does not hold, warns
  on every call and falls back to the older binary. There is no
  machine-wide belt (#1739).
- **Leaving it to the runner image and each machine.** That is the gap
  measured above.
- **The canon action installing `gh` in every job** (#3544). It answers
  one tool; the image carries others, and a job that needs `yq` would
  still run the image's.
- **A test that relates each job's `tools` to what its commands start,
  with no refusal in the belt** (#3544). It is a list kept beside the code
  it describes; the command that is wrong says so.
- **A test in the belt that a tool is inside mise's installs directory**
  (#3544, taken out by #3583). It was for jobs that named their tools by
  hand and left `gh` out, and #3580 has the canon action install the whole
  config. It spelled a directory that mise names otherwise on Windows, and
  refused the belt's own install there (run 52353528665).
- **Asking mise, from inside a task, which copy is the belt's** (#3583). A
  cached lint's sandbox refuses mise the config and locks it reads (run
  52357079103), and mise names no `yamllint` or `reuse` from the canon's
  tree where a repository's lock holds their dependency graph (run
  52361152882).
- **Excusing `gh` by name in `test_job_installs.py`.** The release path
  would keep the image's `gh`, the gap measured above.
- **`github:cli/cli` with a version prefix.** The registry's entry
  already resolves checksums and attestations; the prefix route is for
  tags Renovate cannot read otherwise (#2491).

**The belt installed whole by the canon action, with no list** (#3580).
Each job that took the action named the tools its steps start, 65 lists at
the end, and a test held the lists to a reading of what each job calls. A
tool left off a list was found by the run: three times on 2026-12-28.
Now the action runs mise's own install on the canon's tree, the base with
`release` and `rust`; a job whose work is another kind names its own
environments in the action's `environments` input, and the gate's jobs name
none (#3596). Measured cold that day (run 52351116098): eight
seconds on Linux and macOS and sixteen on Windows, against two for a list,
which fails on Windows, where stele has no build.

A job that signs takes the action, so nothing in those three files comes
from a package index, whose lock entry held a version and no checksum. That
is so still of a `cargo:` or a `go:` tool. A `pipx:` or an `npm:` one is
locked with a hash for each package it installs (#3618), and the lock names
no provenance for them, as it does for an attested release.
reuse and yamllint moved to an environment of their own, `pypi`. The action
holds it with mise's own setting: `MISE_DISABLE_BACKENDS` names the
backends mise's docs call language package backends (`cargo`, `go`, `npm`,
`pypi`, `gem`, `dotnet`), and `spm`, whose tools Swift's package manager
builds, so a tool of one there ends the install. `cargo:cargo-mutants`,
pinned `lazy` in `rust`, is not installed and ends nothing. The variable
replaces the `disable_backends` of `mise.toml`, so it names `asdf` too;
`ubi` is gone from mise.

Rejected, recorded so they are not re-proposed:

- **A better reader of what a job calls**, each belt command stating its
  tools, or stele saying what its commands start. Each keeps the list and
  writes its account again.
- **The whole install with the two left in the base.** It installs
  packages with no provenance in the jobs that sign, and then with no
  checksum either.
- **The setting alone, the two left where they are.** The install ends 1
  (run 52351583930).
- **The lists kept because they are faster.** Two seconds against eight.

**cue, for the schema a published file declares** (#3341). The security
statement each repository publishes declares OpenSSF Security Insights
v2.2.0, whose schema is CUE. Measured 2026-12-28 with `cue vet` 0.18.1:
the two files the org published both failed it, on keys the schema does
not have and on required ones they lacked, and no gate had said so.

cue 0.18.1 is pinned by its registry name (`cue` resolves to
`aqua:cue-lang/cue`), and the lock records a checksum for all seven
platforms; upstream publishes no attestation. The schema is vendored
unedited at `security/security-insights.cue`, so the check reads no
network. The canon's own tests are its one caller: a repository's file
equals a rendering they validated. So the pin sits in the canon's own
`mise.python.toml`, and no other repository installs it (#3460).

Rejected, recorded so they are not re-proposed:

- **`cue vet` in every repository's gate.** A check of what the belt
  itself wrote.
- **A hand-written file per repository, validated.** Valid and stale are
  different faults (#3344).
- **Dropping the file because nothing of the org's reads it.** Its
  readers are outside the org.

**`lint:belt-available` — deleted; the disposal is the record** (#658,
2026-08-21). The belt's availability canary is gone. It is written up
here on the revoke-in-place precedent (#619, #646) rather than vanishing
with its lines, because "the belt checks that its own tools are present"
is precisely the claim a stranger expects to find, and would re-propose
from scratch. Both halves died, for different reasons, both measured on
canon main at `511af95`:

- **The tool list was a hand restatement of a declaration that already
  existed.** The description promised that *every* belt tool resolves;
  the loop named **19** tools against a `[tools]` table declaring
  **34**. Nothing joined the two, so it drifted the way restatements
  drift. `ruff` happened to be on the list and was caught once (#603);
  the **15** that never were are `uv`, `lychee`, `python`, `stele`,
  `cosign`, `gitsign`, `hadolint`, `gitleaks`, `sqlfluff`, `yamllint`,
  `editorconfig-checker`, `typescript-go`, `cargo-llvm-cov`,
  `cargo-machete` and `cargo-semver-checks`.
- **The layer check's premise had been eliminated at the root.** Its
  comment said an absent belt makes every guarded lint task "skip
  clean" so the gate goes green having checked nothing. That was true
  at #445 and is not true now. The belt holds **42** `command -v`
  guards and every one of them ends in `exit 1` with a pointed message
  — the 42nd being this canary's own loop. `command -v` is the belt's
  only tool-presence idiom: no `which`, `type -p`, `hash` or `[[ -x ]]`
  probe appears anywhere in a task body. And every `exit 0` skip in the
  belt is keyed on FILES — no `go.mod`, no `Cargo.toml`, no tracked
  shell — which is *applicability*, a different axis. So: **no belt
  task skips on a missing tool.** A missing tool either meets an
  explicit `exit 1` or dies as `command not found` under
  `set -euo pipefail`.

An absent belt is not quiet either, because `ci` is itself belt-defined.
In a tree whose `mise.toml` includes no belt, `mise run ci` exits 1
with `mise ERROR unknown command: ci` (mise 2026.8.3) — there is no gate
left to go green.

**The one real loss, recorded so nobody rediscovers it as a surprise.**
The canary's message was friendlier than the failures that replace it —
it named both carriers and said which to fix. `unknown command: ci` is
loud and terser. The messages that used to defer to it by name
(`identity.sh`, `committed.sh`, a Python helper twice since deleted
by #2235, `audit:go-vulns`) now state both carriers in place, so the
guidance survives at the points a reader actually meets it.

**This is not a verdict against canaries as a class**, and the contrast
is the whole reason to record it. `audit:blast-radius` pins a
known-vulnerable canary package with the opposite epistemics: a positive
control that goes RED when detection silently breaks, where "a zero
population or a missed canary is CANNOT_JUDGE, never PASS". A canary
whose absence is a failure is sound. `lint:belt-available` went GREEN
when nothing had been checked — the #82 defect it was itself the
evidence for, since shellcheck sat on its list, present and green, while
no task ran it. Same word, opposite direction; leave the good one alone.

*Reopen:* a belt task found to *skip* rather than fail on a missing
tool. That would restore the failure mode the canary existed for, and
reopens the delete-or-derive fork #658 closed on the measurement above.

**uv, adjudicated late — it entered as an implementation detail and was
never stood up** (#82). uv arrived inside the `reuse` adoption as "the
`pipx:` backend rides aqua-backed uv" and got no verdict of its own,
which is how the belt ended up with a supply-chain policy that stopped at
the language boundary without anyone deciding it should. The tool itself
is not in question — aqua-backed, checksummed, attested, and the reason
no `pipx` binary is pinned. What needed deciding is the property of the
path it carries. Measured, not assumed:

- **A `pipx:` or `npm:` tool's tree is locked by hash, and must be**
  (#3280, #3618). In a lock of format 5 (`lockfile_version = 5`) mise
  records the whole dependency tree of such an entry: a path under
  `.mise/locks/` and a digest of the directory there, which holds the
  lockfile with a hash for each package and the manifest it was resolved
  from. For a `pipx:` tool the entry's key is `uv` and the files are
  `uv.lock` and `pyproject.toml`; for an `npm:` one, `aube`,
  `aube-lock.yaml` and `package.json`. The install refuses a tree that is
  missing or that the digest does not match, and for a `pipx:` tool uv
  installs what `uv.lock` names, resolving nothing. Measured 2026-12-28
  with `pipx:yamllint` 1.38.0, mise 2026.12.20 and uv 0.14.0: the locked
  install from the intact tree is green, and `uv sync --frozen` on the
  tree with one package's hash altered is a hash mismatch, exit 1. In an
  older format the entry is a version and a backend, and
  `MISE_LOCKED=1 mise install` is green on whatever the index serves
  (measured on mise 2026.12.16 with `npm:azurite` 3.38.0, 349 packages),
  and so is `mise lock --check` (2026.12.20). So `lint:toolbelt-lock`,
  which runs that check, is red of its own on a `pipx:` or `npm:` tool
  with no tracked tree. `mise lock --upgrade` moves a lock to format 5,
  under `MISE_ENV=<env>` for an environment's, and a plain `mise lock`
  does not. A `cargo:` or `go:` entry holds a version alone in format 5
  too (2026.12.20, `cargo:cargo-mutants` 27.1.0 and
  `go:github.com/rillig/gobco` 1.3.4), so neither is asked for more.
  The verdict here before was that hashes were impossible for a `pipx:`
  tool: mise then ran `uv tool install`, which has no `--require-hashes`
  and ignored a wrong hash given through `--constraints` or
  `--with-requirements`. *Reopen:* `mise lock` recording a tree or a hash
  for a `cargo:` or a `go:` tool, or an aqua package appearing for a
  pipx-only one.
  The tree is mise's own output, so `lint:yaml`, `lint:toml`, `fix:toml`,
  `lint:editorconfig`, `lint:biome`, `fix:biome` and every selection of
  `belt/selections.py`, `lint:python`'s and `fix:python`'s among them
  (#3605), leave `.mise/locks/` out, at any depth. The gate's config for
  the belt's own tasks carries the canon's trees beside the canon's locks
  (`belt/gate_config.py`). An npm tree's `package.json` declares nothing of
  the repository's, so it claims no biome domain and `lint:types` asks for no
  `node_modules` for it.
  `audit:lock-idempotent` copies it with its lock.
- **A repo-level `uv.toml` cannot help.** uv states it plainly: for
  `tool` commands, which operate at the user level, local configuration
  files are ignored and only user-level config is read. So the canon
  cannot ship a `uv.toml` and have it apply; the only repo-controlled
  routes are the command line and the environment.
- **The floor did not reach Python, and now does.** `minimum_release_age
  = "168h"` governs how mise resolves a tool's own version; it does not
  reach inside the install, where uv resolves the package's entire
  transitive closure. Standing up reuse pulled six further packages with
  no floor and no checksum. `UV_EXCLUDE_NEWER = "7 days"` in the belt's
  `[env]` closes it, verified two ways: mise's `[env]` demonstrably
  reaches the install subprocess (an absurd cutoff set there made the
  install fail), and the value demonstrably bites (at `1825 days`
  resolution drops to a reuse old enough that its build fails; at
  `7 days` it resolves 6.2.0 unchanged). uv accepts a **relative
  duration**, so it tracks with the clock and never needs bumping — which
  is what makes this workable where a fixed date would have silently
  frozen resolution. Since the trees are locked (#3618) uv resolves when
  `mise lock` writes one, so that is where the floor acts, and an install
  takes what the tree names.
- **`UV_INDEX_STRATEGY = "first-index"` is pinned although it is already
  the default**, on the `ruby.compile` precedent: a default flip would
  arrive unattended through an automerged bump, and this default is the
  one standing between a `pipx:` install and dependency confusion.

**And the interpreter it was hiding.** uv does not only install packages;
when the system Python is unsuitable it downloads one. Measured: this
maintainer's Mac built reuse on a uv-fetched CPython 3.12.13 (macOS ships
3.9.6, too old), while CI built the same reuse on whatever the runner
shipped — two interpreters for one tool, neither pinned, neither in
`mise.lock`, neither in any verdict. "No Python on the belt" was never
true; there was simply no record of the Python that was there.

`python = "3.14.6"` in `[tools]` plus `UV_NO_MANAGED_PYTHON` and
`UV_PYTHON_DOWNLOADS = "never"` in `[env]` put it under the same two
tools as everything else: mise pins and locks it, Renovate bumps it.
Verified by inspecting the tool venv's `pyvenv.cfg` before and after —
`home` moves from uv's own tree to the pinned install. The earlier
objection that this was "a whole runtime for one script" rested on the
belief that the belt had no interpreter, which was false: the runtime was
already being fetched, invisibly. Precompiled, so a cold install is about
four seconds rather than the minutes a source build would cost — and the
lock coverage turned out to be **full**, not the reduced `core:` tier
mise's own backend table implies: per-platform checksum, URL and
`provenance = "github-attestations"`, the same entry an aqua tool gets.
The interpreter is now the best-attested thing in this whole path.

One consequence worth stating because it looks like a coincidence: with
the interpreter pinned, `python3` inside a belt task now resolves to it
on every machine, which turned ruff's `target-version` from a defensive
floor into a fact. It rose from `py39` to `py314` at zero finding cost.
Claiming a newer Python than the pin is the one direction that produces
code the runner cannot execute; both values are the org's own, and the
target moves only when somebody edits it (#2234).

Defaults left alone, having been checked rather than assumed:
`keyring-provider` is already `disabled`, `no-index` false with
`allow-insecure-host` empty, and `resolution = "highest"` stays — the
conservative-looking `lowest` would pin the closure to ancient releases,
which is worse. `no-binary` is refused outright: building from source is
a larger attack surface, not a smaller one.

The timing matters. When this was written the belt carried one `pipx:`
tool; **yamllint (now landed, #403) and sqlfluff are both pipx-only and
both already agreed**, so this path was about to carry three dependency
closures instead of one — which is exactly what it now does.

**ruff at `select = ["ALL"]`, and the file it was adopted for** (#82).
One aqua-backed Rust binary that lints *and* formats Python and needs
no Python interpreter to do it — so the org gains Python coverage
without Python joining the belt. It was adopted against a real hole,
not a hypothetical one: `security/workflow-permissions.py` computed the
caller/callee permissions join that guards the Build L3 boundary, and
it was the one tracked file in a language no belt tool covered. Nothing
checked it.

That file is gone — stele#148 replaced the join with `stele assert
permissions`, and the adoption reason went with it. Re-adjudicated
2026-08-20 and **kept**: the belt's own helpers are Python
(`belt/deny_skips.py`, `belt/embedded_shell.py`), so the language a
belt tool must cover is still in the tree, and a universal layer that
dropped Python because the canon's own count fell from three files to
two would have to re-adopt it for the first adopter who writes one.

`ALL` in ruff means every *stable* rule, and with `preview = true` every
preview rule too. Both are set, so **a preview rule is on as a stable
one is** (#2943): one a bump adds arrives on, and the bump's pull
request is where it is read. It is red where the code meets the rule,
and then the code is fixed or the rule joins `ignore` by name, on
evidence. A preview rule's remedy can change what a program does, so
none is applied unread: one that changes behaviour is decided in an
issue, and one the Code standard refuses turns the rule off, with its
reason below.

From 2026-12-10 (#2746) to 2026-12-25 a preview rule was on only when
`extend-select` named it, under `explicit-preview-rules = true`. The
reason was that nine had arrived in four of seven bumps from 0.15.22 to
0.17.6 and nobody chose one. Naming them left every later one unread: a rule a
bump added was off, and nothing said it existed. At 0.17.8 three were
unread (`empty-percent-format-cell`,
`unnecessary-comprehension-in-reduction` and
`unnecessary-reversed-call-around-sorted`). Measured 2026-12-25 on
0.17.8 over the canon's Python, every preview rule on: findings from two
rules only, `suspicious-subprocess-import` and `unspecified-encoding`,
both judged below. Five preview rules are in `ignore`: those two, and
the three of the formatter's list.

A name in `ignore` that ruff removes is a warning on every run and
changes nothing (probed on 0.17.8). One it renames is remapped without a
word in the config ruff runs under: 0.17.7 renamed 197 rules, and its
bump went red only where a test reads a rule's name from ruff's output
(#2848). So `lint:python` hands ruff every tracked ruff config of the
repository's own as an input beside the Python (#2851), and
`renamed-rule`, a preview rule, is red on an old name; `fix:python`
writes the new one.

Both apply where the repository has Python, a `ruff.toml` or
`.ruff.toml`, or a `pyproject.toml` that holds a `[tool.ruff]` table
(#3638). A `pyproject.toml` alone is another tool's file and starts no
ruff, so a repository with none of those pins neither ruff nor mypy.
There `invalid-pyproject-toml` (`RUF200`) does not run (owner,
2026-12-29).

The 140 preview rules on before #2943 were read in full and each
candidate probed: `unused-self` fires on a pytest test method in a
class, and the tree has no test class; `reimplemented-starmap`'s own
page says `starmap` is the slower form since Python 3.12, and the tree's
two sites are a form a reviewer could choose; the twelve
`suspicious-*-import` rules are audit prompts like `S404`, with no site
in the tree that meets one; `compare-to-empty-string` keeps the scope
of #2602; `pytest-fixture-autouse` stays (owner, 2026-12-10). Its one
suppression is on `hermetic` in `tests/conftest.py` (#3881), which gives
every test its starting state under the search that runs no hook.
`tests/unit/test_ruff_config.py` plants an autouse fixture, red by name.
Ruff is pre-1.0 and its **minor versions may change lint results
deliberately** (rules promoted to stable, behaviour changed).

The config is the belt's, delivered (#445), never ruff's default
selection: the same script yields **48 findings under `ALL` and zero
under ruff's defaults** (E4/E7/E9/F), a green gate that looked at almost
nothing. `lint:python` and `fix:python` both pass
`--config mise/ruff.toml`, and neither checks for a config of the
repository's own. One that is there sets nothing: probed 2026-12-22 on
ruff 0.17.7, a `pkg/ruff.toml` ignoring `unused-import` leaves an unused
import in `pkg/m.py` red under that call. It is read only as an input,
linted like any other (#2851).

The settings below are not preferences:

- **The formatter-incompatible ignore list** (`W191`, `E111`, `E114`,
  `E117`, `D206`, `D300`, `Q000`–`Q004`, `COM812`, `COM819`, `ISC002`) is
  published by ruff itself; those rules demand output `ruff format` will
  not produce, and the formatter warns on every run while they are
  enabled. Two halves of one tool contradicting each other, not taste.
  `D203`/`D213` join them for a narrower reason: ruff *already* disables
  each as one half of a mutually-exclusive pair, so naming them changes
  no enforcement and only silences two warnings printed on every gate run
  forever. Three of the list (`E111`, `E114`, `E117`) are preview
  rules, in `ignore` like the rest (#2943).

- **`CPY001` is off**, and the reasoning previously on record for the
  wider policy was weak. "A header travels wrongly when the file is
  copied" is half-backwards — this repo is uniformly 0BSD and a 0BSD
  header would stay true anywhere. The real argument is that `lint:reuse`
  already proves REUSE-spec compliance in the gate, so a per-file header
  is a second copy of a machine-verified fact: nothing gained, drift to
  lose, and drift is exactly how an MIT header reached a 0BSD tree
  (#316). The scaffold sharpens it — those files are copied into repos
  deliberately licensed differently.

- **`S404` and `S603` are off** (#1838). Both port bandit's audit
  prompts (B404, B603), "a process starts here, have someone look",
  and neither is a finding code can fix. `S404` fires on the line
  `import subprocess`; `S603` on any process call whose argument is
  not a string literal. Probed on ruff 0.17.5 under the delivered
  config: `subprocess.run(["/usr/bin/git", "status"], check=True)`
  passes, and `subprocess.run([GIT, "status"], check=True)` with
  `GIT` a module constant fires, as does a call passing
  `str(path)`. Ruff does not trace where an argument came from, so
  it cannot tell a trusted one from an untrusted one, and a call
  that takes any input cannot pass. Every site answered with a
  comment: 460 of the tree's 534 `# ruff: ignore[...]` (141 `S404`,
  319 `S603`), so reading the tree for "what did we waive" returned
  the pair six times in seven. All 460 were deleted with the switch:
  a comment left behind is itself red
  (`unused-suppression-comment`), so there is no state between
  "rules on" and "comments gone". The shell rules
  stay on — `shell=True` (`S602`, `S604`, `S605`) is a finding code
  can pass — and `tests/unit/test_ruff_config.py` plants a red row for
  `S602` by rule name, and a clean row for each rule the config
  turns off: a helper passing a constant and a given path, an
  `os.execve`, and a tool started by its bare name (`S607`, below).
  `S606`, the third audit
  prompt (bandit's B606), went off with #2313: it fires on every
  `os.exec*`, an absolute path included, so a belt command that wraps
  another could not become it, and the child-and-handlers stand-in
  dropped signals (three merge-queue drops; 21 of 400 local runs left
  the command running). `measured` and `go-test-exec` end in
  `tool_run.become`, the belt's one `os.execvpe`; the planted file's
  clean row covers the call, and the import that `S404`, a preview
  rule, reports.

- **`S607`, `PLW1510`, `PLW1514` and `S311` are off** (#2460). Each
  made the belt write code that changes nothing, at about 460 sites;
  two of them sat under 34 of `belt/`'s 71 mutation pragmas.
  Measured 2026-12-05 on ruff 0.17.6 under this config, Python
  3.15.2:

  | Rule | What it asks | What the belt wrote to pass it | Sites in `belt/` |
  |---|---|---|---|
  | `S607` `start-process-with-partial-path` | a full path to every program | `shutil.which("x") or "x"` (48, 29 of them module constants resolved at import) and `typed_std.on_path("x")` (60) | 108 |
  | `PLW1510` `subprocess-run-without-check` | `check=` written on every `subprocess.run` | `check=False`, the default | 178 of 198 |
  | `PLW1514` `unspecified-encoding` | `encoding=` on every text read and write | `encoding="utf-8"` (168) or a positional `"utf-8"` (7), the interpreter's default | 175 |
  | `S311` `suspicious-non-cryptographic-random-usage` | no `random` | `secrets` for a file-name suffix and a test seed, where nothing is secret | 2 |

  `S607`: its remedy is a full path the belt cannot write — mise
  installs its tools at a path per machine, and PATH is how they are
  found — and the lookup that silences it is the one Python already
  does, on the PATH of the environment the child is given. A lookup
  at import was worse than a no-op: six calls handed an `env=` ran
  the tool found on the importer's PATH, not the child's. `PLW1510`:
  it asks for a default to be written out, and the written default
  is a mutant no test can tell from its absence. `PLW1514`: the same,
  for an encoding that is the interpreter's default (PEP 686: under
  `LC_ALL=C` the pinned interpreter reports `utf8_mode 1`). `S311`:
  an audit prompt; `random` is the tool for a value that is not a
  secret. No rule was added to keep the old spellings out: each one
  that returned would be two survivors on the mutation leg.
  `PLW1514` is a preview rule, in `ignore` like the rest (#2943).

- **`PLC1901` is off for test and property files** (#2602, decided
  2026-12-07). `compare-to-empty-string` asks for `not out` in place
  of `out == ""`, and a test asserts the exact outcome: `assert not
  out` passes on `None`, `[]` or `0`, where `assert out == ""` fails
  and prints the difference. Ruff 0.17.6's own page for the rule
  (`ruff rule PLC1901`) says it is in preview, that the two forms
  are not equivalent where the value can be another falsy thing, and
  that its false-positive rate is high because it does not consider
  the value's type. The rule had been kept quiet by a wrapper: a
  helper `same(got, want)`, copied into 36 test files, whose calls
  ruff does not read as comparisons. With the helper gone, 45 of the
  80 findings it hid were this rule; the other 35 (magic values,
  `== None`, long lines) were fixed in the code. The ignore joins
  `S101` in `[lint.per-file-ignores]` for `test_*.py` and
  `prop_*.py`, and the rule stays on for every other file;
  `tests/unit/test_ruff_config.py` plants a clean row in a test file and
  a red row, by rule name, in any other. It is a preview rule.

- **`S101` is off under every `tests/` directory** (#2706, the
  closing pull request). The helpers a suite's two halves share moved
  out of the test files into `tests/support/<subject>.py`, and four of
  them assert as the rows they came from do. S101 is written for
  production code that `python -O` would strip an assert from; nothing
  under `tests/` is production code or run that way, the reason it was
  already off for `test_*.py` and `prop_*.py`. `tests/unit/
  test_ruff_config.py` holds an assert in a planted `tests/helper.py`
  clean and the same assert outside `tests/` red. ruff matches a
  directory's glob on the resolved path (measured on 0.17.6: a file
  reached through macOS's `/var` link is not matched), so the rows plant
  under the resolved temporary directory.

- **`E402` is off for `conftest.py`** (#2706, the closing pull
  request). The helpers in `tests/support/` assert as the rows they
  came from did, and pytest rewrites a module's asserts, so that a
  failing one shows its values, only for a test module, a conftest, or
  a package named to `pytest.register_assert_rewrite` before its first
  import. pytest's documentation (its plugin-writing how-to,
  "Assertion Rewriting") places that call in the root conftest; the
  conftest then imports the package, so `module-import-not-at-top-
  of-file` reds the import after it, and ruff's allowances for E402
  (`sys.path`, `os.environ`, `pytest.importorskip`) do not name it.
  The two `__init__` modules cannot hold the call either
  (`non-empty-init-module`). `tests/unit/test_ruff_config.py` holds an
  import after the call clean in a `conftest.py` and red in any other
  file; `tests/unit/test_conftest.py` holds a failing helper assert
  showing its values.

- **`PLR2004` is off for test and property files** (#2706, the
  owner's word 2026-12-10). `magic-value-comparison` refuses `== 4`
  in an assertion, and its remedy is a module constant holding one
  small number: measured 2026-12-10, a test file written as pytest,
  Hypothesis and functools document was refused for exactly that
  under ruff 0.17.6, and 167 module constants in test files held one
  small number each. A test asserts the exact outcome, and the
  literal is the expected value; a constant stays where it names
  something a reader needs named (`support.USAGE`, a tool's exit
  status). It joins `S101` and `PLC1901` for `test_*.py` and
  `prop_*.py`, for the same reason as `PLC1901`, and stays on
  everywhere else; `tests/repo/test_python_types.py` holds a test file
  with `== 4` clean and an autouse fixture red. `pytest-fixture-autouse`
  stays on: what a test depends on is in its signature. One fixture,
  `hermetic` in `tests/conftest.py`, suppresses it on its own line (#3881):
  a state every test starts in, asked for or not, is no one signature's to
  say.

- **mypy's `disallow_any_expr` and `disallow_any_decorated` are off
  for the test package** (#2706, the owner's word 2026-12-10), one
  override in `mise/mypy.ini`, `[mypy-tests.*]`. `@pytest.fixture`,
  `@functools.cache` and Hypothesis's `@given` are typed `Any` by
  their own stubs. Measured 2026-12-10 under mypy 2.4.1, a test file
  written as the three libraries document: 4 errors under the config
  as it was (every one of those decorators), 1 without
  `disallow_any_expr`, 0 without both. The remedy the two flags ask
  for was a re-typed wrapper of each library's own decorator
  (`belt/testing/typed_pytest.py`, `typed_hypothesis.py`,
  `typed_functools.py`), imported by every test file in every
  repository, and the belt's tree put on every pytest, mypy and
  mutmut path so they could import it. Belt code keeps both flags:
  they are what sends every JSON and TOML read through
  `belt/decoded.py`, and with the override a package module holding
  `int(json.loads(text)["n"])` is still refused, `Expression has type
  "Any"`. `tests/repo/test_python_types.py` holds both answers on the
  real mypy.

- **`warn_unused_configs` is off** (#2706, the owner's word
  2026-12-10), with the override above. A config delivered to every
  repository holds a section some runs never use: measured on mypy
  2.4.1, a run with no `tests.*` module prints `mise/mypy.ini: note:
  unused section(s): [mypy-tests.*]` and exits 0, and
  `belt/python_types.py` reds every line naming the config, so
  `lint:python-types` was red on the canon's own belt population
  (223 files, no test module) and in every repository whose run holds
  none. The load check stays whole: excusing that one note in it was
  rejected.

- **A one-line docstring owes no sections** (#2746, decided
  2026-12-10): `[lint.pydoclint] ignore-one-line-docstrings = true`,
  ruff's own setting ("Skip docstrings which fit on a single line")
  and the default of pydoclint, which the `DOC` rules port.
  `missing-docstring-returns-section` (`DOC201`, preview) fired on
  `"""Return a doubled."""`, a docstring that already says what is
  returned. Measured on `38a5e4c0`, ruff 0.17.6, every tracked Python
  file's syntax tree (555 files): 3,663 `Returns:` sections, 2,928
  distinct; most are documentation, and 1,040 are three words or
  fewer ("Its bytes.", "Its exit status."), 817 in test files and 223
  in belt code. 3,064 of the 3,663 follow a one-line summary with no
  other prose. The same config over code as its authors write it
  (pytest 9.2.0 `_pytest`, Hypothesis 6.170.17 and ten modules of
  Python 3.15.2's standard library, 105,037 lines) gave 1,069
  `DOC201`. The setting covers every `DOC` rule and has no per-rule
  form; a docstring of more than one line still owes `Returns:` and
  `Raises:`. `DOC201` stays on: most of its sections are
  documentation. `tests/unit/test_ruff_config.py` plants a clean row for
  a one-line docstring and a red row, by rule name, for each of
  `missing-docstring-returns-section` and
  `undocumented-raised-exception`.

- **`TRY003`, `EM101`, `EM102` and `EM103` are off** (#2746, decided
  2026-12-10): a raise carries its words.
  `raise-exception-with-message` (`TRY003`) asks for the message to
  be defined in the exception
  class, one class per message, which #2706 decides against (one
  refusal, the words at the raise); probed, it fires on
  `raise findings.RefusedError(f"{path} is not tracked by git here", subject=path)`
  and is silent on the same message bound to `msg` first, which does
  nothing the rule asks. `string-literal-in-exception`,
  `f-string-in-exception` and `str-format-in-exception` (`EM101`,
  `EM102`, `EM103`) share one page, whose only reason is a message
  printed twice in a traceback, and whose remedy is `msg = ...` then
  `raise X(msg)`; a belt refusal is written by the launcher as a
  finding and reaches no traceback. The tree held 511 `msg =` lines
  (472 in belt code, 39 in tests); the code over 105,037 lines above
  gave 826 `TRY003`, 567 `EM102`, 284 `EM101` and 13 `EM103`. The
  code is not rewritten here: every `msg =` still passes, and
  #2706's slices take up the freed form in the files they hold. No
  rule keeps `msg =` out. `tests/unit/test_ruff_config.py` plants a raise
  with a literal and one with an f-string, clean. With these four the
  enabled set fell from 931 coded rules to 927, the difference these
  four and nothing else.

- **`target-version = "py314"` is a fact, not an aspiration.** It is
  the interpreter the belt pins (#82): mise pins Python, and every
  caller runs inside a mise task, so `python3` resolves to the pinned
  build on every machine and in CI alike. It may not name a newer
  Python than the pin, because the pyupgrade rules rewrite code into
  whatever it names; a lower target stays legal for a repository that
  publishes a library for older interpreters. It was `py39` while the
  belt ran on ambient `python3` (macOS's 3.9.6), and rose with the
  pin at zero finding cost.

**`T201` is off** — `print` is the belt's Python CLI's output mechanism,
not a debugging leftover, and the rule exists to catch strays in library
code. **`EXE001` was fixed rather than ignored**: the script carried a
shebang with mode 644. `lint:exec-bits` exists because a missing
executable bit burned `.github@v1.5.0` with exit 126 after an immutable
tag. It covered shell only when ruff found the same defect in Python; it
now reads every tracked file outside `vendor/` that opens with a
shebang, whatever its language or name (#3103).

The remaining ~28 findings were fixed, not silenced, and the refactor was
verified behaviourally rather than by inspection: the pre-change
`requirements` and `check` outputs were captured and diffed against the
post-change ones, byte-identical both times. That caught one real bug the
refactor introduced — collapsing the workflow-level grant with `or`
silently discarded an explicit `permissions: {}`, because an empty dict
is falsy and that empty grant is the meaningful org-wide default.

**golangci-lint at `default: all`, and the disables that are not**
(#392). The Go layer, stood up docs-first for the stele standup: the
full 105-linter catalogue was read from the pinned binary itself
(`help linters`, v2.12.2) and the v2 reference config, and every
departure from `all` carries a written reason in
`mise/golangci-org.yml` — the reasons live beside the keys they
govern. The file is delivered, never copied (#3864). The
disables fall in exactly three classes, none of them reach: one winner
per rule family (five complexity linters → gocognit; misspell → the
belt's typos; nakedret vacuous under nonamedreturns), rules wrong for
this org permanently (per-file headers → the reuse verdict; forbidigo →
the ruff `T201` shape, and on for a module that states patterns of its own;
exhaustruct → the decode layer distinguishes
absent from zero by omission; tagliatelle → tag names are spec facts),
and blank-line style with no defect story (wsl, nlreturn). Everything
else is on, including every library-specific linter — one that finds no
library finds nothing, and costs nothing.

Three settings are not preferences: `nolintlint` requires every
`//nolint` to name its linter and carry a reason — the disabled-rule law
at line granularity; `depguard` bans `math/rand` for `math/rand/v2`; and
`max-issues-per-linter`/`max-same-issues` are 0 — a capped report reads
as complete when it is not. stele's ban on `encoding/json` outside its
`internal/jsonx` is that module's own rule, in its own file (#3864): a
decoder that turns absent into zero is hostile in a tool that asserts
facts are present, and the package the rule names is stele's.

**gosec does not run on test files.** It models input an attacker
controls reaching a path, a subprocess or a mode, and a test's inputs
are its own. gosec's own command leaves test files out unless `-tests`
is given; golangci-lint analyses them for every linter (`run.tests` is
true by default), so without an exclusion gosec runs where its
authors do not. Measured 2026-12-22 in stele at golangci-lint 2.16.0
(monumental-archive/stele#597): 105 of gosec's 167 findings were in
`_test.go` files, each silenced by a comment, and with the exclusion
the linter reported those comments unused and nothing else new. The
policy carries the exclusion for every module, and the same one of
`goconst` and `gochecknoglobals` (#3864); without the three, stele has
137, 1,657 and 43 findings. Production code stays under every rule. In a
module with no test one applies to, `warn-unused` says so in a warning,
which is no finding.

Like biome, **golangci-lint cannot be proven in this repository**: the
canon tracks no Go, so `lint:go` skips clean here by construction and
the rule set is exercised first in stele. Recorded rather than glossed,
the biome precedent exactly. What the composed config makes of a planted
module, the real tool says in `tests/repo/test_go_lint.py` (#3864).

**A Go module's own bans are composed with the policy** (#3864), since
golangci-lint reads one config. It reads a key in lower case and splits it
at each dot: a `depguard` rule named `Stdlib`, or a key `stdlib.files`,
wrote over the policy's `stdlib`, and `math/rand` passed (measured,
2.16.0). So the belt refuses a rule name of either form.

**govulncheck, and the third backend exception** (#392). No upstream
binary releases and no aqua package exist, so the `go:` backend builds
it from a pinned source version with the repo's own pinned toolchain —
the documented exception class `cargo:` and `pipx:` established. The pin
is the belt's since #3460, in `mise/include/go.toml`, which only a Go
repository includes; before that each Go repository pinned it. It is
pinned `lazy`, for gomu's reason: `audit:go-vulns` alone starts it, so no
other Go task compiles it. It earns the slot over feed-matching alternatives by
being call-graph aware: it reds only when a vulnerable function is
REACHABLE from the module's code, which is the precision the VEX triage
wants as input. Network-bound against <https://vuln.go.dev>, so
`audit:go-vulns`, never the gate; osv-scanner still reads go modules in
`audit:blast-radius`, and the two answer different questions (shipped
SBOMs vs source reachability). Since #615 the triage is not only its
input but also its exit: the task parses `-json` and clears a reachable
finding only against a written decision in `security/vex/`, because in
JSON mode govulncheck exits 0 whether or not it found anything
(measured, v1.7.0) and an unfixable advisory otherwise burns every
release. *Reopen:* upstream shipping attested binaries, or an aqua
package appearing.

**biome at every rule it has, and the two that are not** (#82, corrected
by #445). Adopted as the org's JS/TS/JSON layer: one prebuilt binary,
checksums and GitHub attestations on all seven lock platforms, rules
compiled in. Pinned to an explicit backend rather than the `biome`
short name, which resolves to aqua **and** npm — an npm resolution
records no attestation in the lock, and in one older than format 5 no
checksum (#3280). The backend is
`github:` with `version_prefix` since #2491, not the `aqua:` it was
adopted on: the same release assets, checksums and attestations, but
the tag prefix is written where Renovate can read it.

**This entry claimed "all 525 rules across all eight groups are on,
nursery included" for three days, and all three claims were false.**
Measured against the pinned 2.5.7 rather than read: there are **514**
rules, `preset: "all"` enables **427** of them, and of those 427 only
304 could fail anything. Three defects, one root cause — the canon has
no JavaScript, so its own gate can never contradict a claim about biome.

- **`preset: "all"` does not include nursery.** 87 rules, off. Biome's
  documentation says nursery rules "require explicit opt-in via
  configuration on stable versions" and never says the preset excludes
  them; reading it as "all means all" was not unreasonable, it was
  unverified. Group-level `"nursery": {"preset": "all"}` does nothing,
  so `mise/biome-org.json` names all 87. (Amended 2026-12-25, #3228:
  the group as a string, `"nursery": "error"`, does turn it on, measured
  at 2.6.11, for the 179 of 402 rules that carry no domain. The org does
  not use it: it takes no exception and reaches no rule with a domain.
  Every nursery rule is named, on or off, and a rule a bump ADDS is off
  until it is, with `audit:biome-rules` red until then.) Biome hard-errors on an
  unknown key, so a graduated or renamed rule reddens the gate.
- **`--error-on-warnings` is not a severity floor.** 123 of the 427
  enabled rules default to `info`, and an info diagnostic prints and
  exits 0. Proven against the live config: a file whose only fault is a
  magic number reports `noMagicNumbers` and passes green; on
  monumental-archive it is 1,442 findings that could never fail
  anything. `lint:biome` now reads the JSON reporter's summary and fails
  on any diagnostic at any severity — a floor that needs no rule list,
  and which fails closed if that (experimental) reporter changes shape.
- **A config delivered by `--config-path` from the belt directory breaks
  every project-aware rule.** See the delivery entry below: biome takes
  the directory its config sits in as the project root.

Nursery is outside semver by Biome's own statement, but a pinned version
bumped through Renovate turns that into a red bump PR, never a surprise
in `main`.

Two deliberate departures, both settled against evidence rather than
taste:

- **`assist/source/useSortedKeys` is off**, and since #695 so are the six
  other alphabetisers beside it, each named rather than inherited. It
  does not fire at Biome's own default assist level — `preset: "all"` is
  what turns it on — and every peer tool defaults the same way: ESLint's
  `sort-keys` is off and frozen, Prettier preserves authored order and
  needs a third-party plugin to sort. The ecosystem's convergent answer
  for hand-authored config is `sort-package-json`'s: keep the
  conventional lead keys, sort the bulk underneath. Alphabetising
  top-to-bottom here put `name` last in the workflow-template metadata
  and buried `extends` — the line that says what a Renovate config
  inherits — under a twenty-line `customManagers` block. The fix is safe
  and automatic, so this is not a migration-cost objection; it is that
  four independent tools ship the behaviour off. *Reopen:* a repo whose
  JSON is generated rather than authored, where stable key placement
  beats reading order.
- **`indentStyle` is space/2, not Biome's tab default.** Tabs cannot be
  uniform here: YAML forbids tab indentation by spec, which is 49 of the
  canon's 153 tracked files. Space is the only setting that can hold
  across every format, and `lint:shell` already overrides shfmt's own
  tab default to 2-space for the same reason. This was practice plus
  two tool settings until #403 item 2: the written convention now
  lives in `.editorconfig`, enforced by `lint:editorconfig`.

One trap, found by running the standup rather than reading about it: the
belt copy is `mise/biome-org.json` — a name biome's own
discovery ignores, since it walks the tree regardless of the path it is
given and hard-fails on a second `biome.json` below the root (#455).
Biome discovers configuration by walking the tree independently of the
paths it is handed, so a second `biome.json` below the root is a *nested
root configuration* and every invocation hard-fails — including ones
that never touch `scaffold/`. Identical in shape to the REUSE stub that
"parsed as a real nested REUSE.toml" in #316, and the same `.stub`
suffix is the same cure.

**biome cannot be proven in this repository**, and that is a first. Every
other belt tool is verified here before anywhere else; the canon has 22
JSON files and no JavaScript, so `preset: "all"` finds **zero** lint
violations here by construction — the run that adopted it exercised the
formatter and one assist action, nothing more. Its linter is exercised
first in a consumer. Recorded rather than glossed: a green canon gate is
not evidence about biome's rule set.

That sentence was written at adoption and then not acted on. Three
defects rode in behind it and survived three days of green gates, and
none of them needed a consumer to find — a probe file and a run of the
tool would have caught all three the same afternoon. The rule the
episode leaves behind: **for a tool the canon cannot exercise, a claim
about its rule set is not recorded until it has been run against code
that violates it.** Not a fixture committed to the tree — a probe,
thrown away, whose result is what the doc then states.

**The domains trigger fired, and declaring what you are did nothing**
(#695). The scaffold had written the condition down in advance: the
first repo in the org to track a framework moves `biome.json` back to
`scaffold/`. monumental-archive is that repo — React in `apps/web`, a
Hono server in `apps/door` — and it arrived with ten
`useQwikValidLexicalScope` findings, a Qwik rule judging a React
component, plus 33 `noNodejsModules` on a service whose entire job is to
be a Node service.

What the issue assumed, and what measurement says, are different things,
and the mechanism turns on the difference. Measured on that tree against
2.5.7, one variable at a time:

| `linter.domains` | diagnostics | Qwik findings |
|---|---|---|
| absent (the shipped state) | 2164 | 10 |
| `{react: all, project: all, types: all, test: all}` | **2164** | **10** |
| the above plus `qwik: "none"` | 2154 | 0 |

Declaring what the repo IS changes nothing, because `preset: "all"` has
already turned every domain on. **Only the negative has an effect** —
and a repository writing "none" is a repository switching an org rule
off, which is the thing this whole layer exists to prevent (#694).

So the two halves are split by who can honestly state them. The repo
writes `biome.json` carrying `linter.domains` and nothing else, values
`"all"` and nothing else, over the domains that are identity;
`belt/biome_config.py` merges it with the org's rules and writes every
`"none"` itself. A repo cannot write `"none"`, cannot name a domain that
is the org's or no domain of biome's, cannot carry a rule or an
`overrides` block, and cannot stay silent about a framework its own
package.json declares — that last one is the hole this mechanism would
otherwise open, since silence would turn react's rules off for a React
repo.

Which domains are identity is biome's metadata, not a judgement: each
one is auto-enabled by a dependency, and the org's domains have no
dependency trigger, `test` excepted. `test` has one and is still
org-fixed, for the one reason worth arguing: a repo testing under
`node:test` declares no runner package, and making `test` claimable
would hand it a way to have no test rules and look conformant.
`mise/biome-domains.tsv` records the table; `lint:biome-domains`
re-derives every row from `biome explain` in the canon's own gate, and
`audit:biome-rules` holds the domain LIST against the stable rules of
the published schema, because a domain one of them carries and the
table lacks would stay on everywhere.

The generated config is what biome is run against, so the declaration
never reaches the tool even if it lies: proven by planting a `biome.json`
that claimed `qwik` and switched `noNodejsModules` off, and measuring no
change to either (0 Qwik findings, 33 `noNodejsModules`).

**Two "safe" fixes were not safe, and one of them deleted tests**
(#758). `fix:biome` promises a fixer runnable without reading its diff
first. On monumental-archive it made two edits that broke the code.

`nursery/useConsistentTestIt` rewrote `test.prop(...)` to `it.prop(...)`
and left `import { test } from "@fast-check/vitest"` untouched, so the
module threw on load: **22 files / 337 tests became 21 / 335**, and
nothing in the output said a fixer had removed coverage. Swapping the
rule's preferred direction does not help — measured, with
`options.function: "test"` an `it` imported by name from vitest is
renamed to `test(...)` and its import is left behind identically. The
defect is renaming a call whose callee is an **imported binding**, in
either direction, so the rule's FIX is off and its diagnostic stays on.

**The exclusion carries an expiry**, which is the difference between an
exception and scar tissue: reported upstream as
[biomejs/biome#11453](https://github.com/biomejs/biome/issues/11453),
after searching for an existing report and confirming the symmetric
reproduction on the pinned 2.5.7. When biome reclassifies the fix or
stops firing on an imported binding, the `fix` key comes out.

`correctness/useImportExtensions` rewrote `from "./App"` to
`from "./App.tsx"`, which `moduleResolution: bundler` without
`allowImportingTsExtensions` rejects (TS5097). The 2026-08 answer
(#758, #868) configured the rule with `extensionMappings` — `ts`→`js`,
`tsx`→`js`, `mts`→`mjs`, `cts`→`cjs` — measured as `fix:biome`, then
`tsc`, then `biome`, across three project shapes and four source
extensions. That measurement never ran the code.

**Expired 2026-12-06 (biome 2.6.9).** The `useConsistentTestIt`
expiry above came due: probed with the same `@fast-check/vitest` file,
the fix now renames the binding with the call (`import { test as it }`).
The `fix: "none"` key is gone, and the rule, stable in `style` since
2.6, runs through `preset: "all"` unnamed.

**Withdrawn 2026-11-26 (#2107): one import form, the file on disk.**
A repository whose server runs as `node src/index.ts` had 433
specifiers in 105 files rewritten from `./app.ts` to `./app.js`, and
every entry point then failed at its first import with
`ERR_MODULE_NOT_FOUND`. Node loads a specifier as written; only
TypeScript and bundlers map `.js` back to `.ts`. The mapping was chosen
to satisfy the type checker in projects that lack one compiler option,
and the option was never an org dial. It is one now:
`--allowImportingTsExtensions` is in `mise/tsc-flags.txt`, so
`lint:types` passes it and `lint:tsconfig-dials` requires it in every
tracked `tsconfig.json`, and it is legal everywhere because the belt
forces `--noEmit` too. The rule runs with no options: `preset: "all"`
keeps it on at its default, which writes the file on disk. A repository
that emits JavaScript with tsc does so from its own build config with
`rewriteRelativeImportExtensions`.

Measured 2026-11-26 (biome 2.5.7, Node 24.12.0; the tsc columns again on
7.1.2, 2026-12-29, the same): a two-file
project per shape, the dials of `mise/tsc-flags.txt` on tsc's command
line, one relative import of a `.ts` file and one of a `.mts` file.
"flag" is `--allowImportingTsExtensions`; "biome default" is the rule
with no options; "mapped" is the withdrawn `extensionMappings`.

| shape | `./helper.ts` `./hm.mts`: tsc | tsc + flag | biome default | node | `./helper.js` `./hm.mjs`: tsc | biome mapped | node |
|---|---|---|---|---|---|---|---|
| bundler, no flag | TS5097 | ok | clean | runs | ok | clean | `ERR_MODULE_NOT_FOUND` |
| nodenext + flag | ok | ok | clean | runs | ok | clean | `ERR_MODULE_NOT_FOUND` |
| nodenext, plain | TS5097 | ok | clean | runs | ok | clean | `ERR_MODULE_NOT_FOUND` |

The `.ts` form with the flag is the only column set clean in every tool
and every shape. The fixer writes it: `biome lint --write` with the
default rule turned `./helper.js` into `./helper.ts` and `./hm.mjs`
into `./hm.mts`, as a safe fix. Produced, per shape, in a tree holding
`package.json` (`"type": "module"`), `tsconfig.json` (the shape's
`module` and `moduleResolution`, `lib: ["es2025"]`, `types: []`),
`src/helper.ts`, `src/hm.mts` and `src/main.ts`, by:

```sh
tsc -p tsconfig.json $(grep -v '^#' mise/tsc-flags.txt | sed 's/#.*//')
tsc -p tsconfig.json <the same> --allowImportingTsExtensions
biome lint src    # biome.json: the rule alone, default or mapped
node src/main.ts
biome lint --write src    # the rule at its default, on the .js form
```

with the 2026-11-26 flags file, which did not yet name the flag.
`tests/repo/test_import_extensions.py` keeps the fixture in the suite: the
`.ts` form clean in `lint:biome-types` and `lint:types`, the `.js` form
red in `lint:biome-types` naming the rule.

Proven end to end on the fixture: after the change the fixer leaves
`test.prop` alone, rewrites `./App` to `./App.js` (the mapping withdrawn
above), still touches 73 files, and the tree comes out with `TS5097: 0`,
22 test files and 337 tests passing.

What this costs the belt is a smaller promise, stated where the promise
lives: `fix:biome` applies every fix biome calls safe **minus the ones
the org has measured breaking code**. A rule that starts miscategorising
tomorrow will still get through; the mitigation is that a fixer runs on
a branch and its diff reaches a gate, not that the tool is infallible.

**The preset had never met TypeScript that crosses a database
boundary** (#759, #767), and three of its four largest rules broke on
that one seam. monumental-archive is the first repo in the org where
column names and row types enter TypeScript as Postgres spells them —
901 of 1494 remaining diagnostics, none of them careless code.

| rule | sites | verdict |
|---|---|---|
| `complexity/useLiteralKeys` | 590 | **off** — contradicts the org's `noPropertyAccessFromIndexSignature` dial (#759) |
| `style/useNamingConvention` | 157 | **narrowed** — two property selectors admit the names a database or a container owns |
| `style/noTernary` | 164 | **off** — 123 sites are expression positions with no statement form |
| `security/noSecrets` | 6 | **off** — `lint:gitleaks` is the one secret scanner; at biome's default threshold (41) the rule reported four of five prose literals (a Getty AAT label, two hash preimages, the Noid alphabet) where gitleaks reported no prose and every key with a known format or telling name but AWS's published example; what neither now reports is a random string with neither (#2456) |

`noTernary` is off because its remedy is mostly impossible:
`...(c ? { k: v } : {})` has no if/else form, since an object literal
admits expressions and not statements. The 41 convertible sites measured
a wash — `const x = c ? a : b` becomes `let` plus if/else, trading the
finding for a formatting finding and costing the `const`.

`useNamingConvention` stays **on** and is narrowed to the two selectors
that touch the boundary: `typeProperty` and `objectLiteralProperty`
admit `snake_case` and `CONSTANT_CASE` beside `camelCase`. The org
already ruled this one tool over — sqlfluff's `RF04` flags
`public`/`method`/`label`, and #672 concluded that renaming a column is
a migration and not a lint fix — so the same column seen from
TypeScript cannot become a naming defect. A name the **environment**
owns is the same class of fact (a container reads `POSTGRES_DB` by that
exact key) and lands on the same selectors. The widening holds to the
selector, never to the case style at large, and that is planted rather
than asserted: on one file carrying `merged_ark`, `POSTGRES_DB`,
`bad_function_name`, `bad_variable_name`, `bad_class_name` and
`bad_type_name`, the two property names pass and the other four are
still reported.

Two corrections to the issue, both from re-deriving rather than
re-reading. It is **157** findings, not 147, and the split is the point:
147 are properties and the other **10 are function-scoped
`CONSTANT_CASE` consts in that repo's own tests**, owned by nothing
outside TypeScript and still enforced. After the narrowing **11**
remain — those 10, plus one PascalCase `TextEncoder` in a type literal.
One per-site `biome-ignore` is what per-site suppression is for; 147 of
them would have been the waiver #694 refused.

**In a test the literal is the specification** (#783), so two rules are
off for test files and nowhere else. This is the first `overrides`
entry the org delivers, and it is applicability declared once and owned
by the org — the #718 shape — rather than a suppression at every site,
which #694 refused.

| rule | sites | after the override |
|---|---|---|
| `style/noMagicNumbers` | 40 | **2** — both genuine, in production |
| `performance/useTopLevelRegex` | 19 | **0** — 19/19 were in tests |
| `complexity/noExcessiveLinesPerFunction` | 40 in tests, 27 of them `describe` callbacks | **0 in describes** — 33/60 groups exceeded 50 lines at 4.7 cases each (#804) |

`expect(x).toBe(3)` and `rejects.toThrow(/append-only/u)` are the thing
the test asserts; `expect(x).toBe(EXPECTED_ACT_COUNT)` hides it behind a
constant. For the regex the rule's own payoff is absent as well — not
recompiling a literal in a hot loop is worth nothing for a regex
evaluated once — and 16 of the 19 are `toThrow(/…/u)` and kin, the error
contract being asserted.

**One correction to the issue**, from re-deriving rather than
re-reading: it is **38 of the 40**, not 40 of 40. The other two are real
production magic numbers in `packages/ark/src/index.ts` — a
rejection-sampling bound (`if (b < 232)`) and a prefix width
(`s.slice(4)`) — and they still red, which is the rule working. They are
that repository's two-line fix, not the canon's.

**A describe's span is the sum of its tests** (#804), so the third rule
in the same entry is `complexity/noExcessiveLinesPerFunction`. The bound
of 50 is right about test bodies — 215 cases on monumental-archive #262
have a median of 20 lines and only 9% exceed it — but splitting a long
test makes its `describe` longer, and the only compliant move, fewer
cases per group, turns 33 groups into ~133: complying with a measurement
of the wrong thing. The other two structural rules stay on in tests; a
1,400-line test file genuinely splits and a test body's branching is
real. The cost is per-file and stated: the rule's 2.5.7 options are
`maxLines`, `skipBlankLines` and `skipIifes`, no per-construct selector,
so a 60-line helper in a `.test.ts` file goes quiet too. Planted both
directions on the pinned binary: a 60-line production function still
reds, a 60-line describe and a 60-line helper in `tests/` do not. One
trap: `biome lint --only=<rule>` bypasses `overrides` entirely — never
measure an override with it.

**The glob list is closed and measured**, not a guess at what a test
file might be called. Every JS/TS file in the org was enumerated:
release-lab, stele, signer and this repo have **zero**, so
monumental-archive is the entire population, and across its branches and
its history the only shapes that exist are `*.test.ts` (21 files) under
`apps/door/test/` and `tests/unit/`. The list is therefore
`**/*.test.ts`, `**/test/**`, `**/tests/**` — the two directory globs
also carrying that repo's test support (`stack.ts`, `global-setup.ts`),
which hold fixture literals for the same reason. Looked for and **not**
found anywhere, so deliberately unnamed: `*.spec.*`, `__tests__/**`,
`*.test.tsx`, `*.test.js`. A repo needing one of those comes here, which
is the mechanism rather than a gap — a repository cannot widen the list,
because `overrides` is refused by name in its own `biome.json` and the
generated config is what biome is run against.

**That an override merges with `preset: "all"` is measured, not read.**
The reference says only that a matched pattern "will be override the
top-level configuration", which read strictly could mean a test file
loses every other rule. Planted on six files with a control rule:
`noDebugger` still fires in all four test-glob files while the two named
rules go silent, and on the real tree no other rule moved by a single
finding. Both directions and the near miss:

| file | `noMagicNumbers` / `useTopLevelRegex` |
|---|---|
| `src/prod.ts` | **reported** |
| `src/probe-test.ts` — test-shaped, hyphen not dot | **reported** |
| `probe.test.ts`, `src/colocated.test.ts` | clean |
| `test/probe.test.ts`, `tests/unit/probe.test.ts` | clean |

One entry in the delivered file. The docs state that when a file
matches several patterns "only the first one is used", but biome 2.5.7
applies every entry a file matches, in either order (measured for
issue 2116), so the generated Node entry composes with it.

**`suspicious/noMisplacedAssertion` is deliberately not in it.** Its 8
findings on the same tree are all false, but not because they are in
test files: six are the assertion-helper pattern (a helper literally
named `expectValidArk`) and two are the rule not recognising
`test.prop(...)` from `@fast-check/vitest`. A test-glob override would
remove the one class it guards — an `expect` genuinely stranded outside
`it`/`test` reports nothing and the suite passes green. So the rule
stays on, the eight sites take per-site `biome-ignore`, and the library
blindness went upstream as
[biomejs/biome#11454](https://github.com/biomejs/biome/issues/11454) —
searched first, no existing report, confirmed on the pinned 2.5.7
against the control that `test.each` (fixed in biomejs/biome#10680) is
clean in the same run. Same library as #11453: two rules, one
unrecognised test API.

**A detector with zero true positives, switched off** (#788).
`nursery/noConditionalExpect` produced 8 findings on the same tree and
all 8 are false, re-derived site by site against the pinned 2.5.7:

| site | what it actually is |
|---|---|
| `apps/door/src/submit.ts:176` | **production code** — the door's `assert` VERB read as a test assertion |
| `matrix.test.ts:224,227,229,324,325` | `try`/`catch` where **both** branches assert; at 324 the `try` ends in `throw new Error("unreachable")`, so the `catch` is guaranteed |
| `boundary.test.ts:682`, `replay.test.ts:925` | `expect` under a **filter over data**, not a control-flow branch |

The rule cannot tell a filter from a branch — "for every act with a null
payload, assert a tombstone exists" is vacuously true when no act
qualifies, which is the correct meaning, and it looks identical to a
branch that might never be taken. And the vacuous-assertion class the
rule exists to catch was not found anywhere on the tree.

**#783's test-file override could not have contained this**, which is
why the two are separate rulings: the first site is in `apps/door/src`.
The `test` domain is org-fixed at `"all"` and is switched on by a
`vitest` devDependency, so the rule reaches every file in the project,
and the defect is not file-shaped. Per-site suppression is refused for
the other reason — a rule wrong as a class, suppressed at every site, is
the waiver #694 refused.

**The cost is planted rather than asserted, and it is a real cost.** A
genuinely vacuous test — `try { await doThing() } catch (e) { expect(…) }`
— which passes having run no assertion at all when the call succeeds, is
reported with the rule on and **silent** with it off. The org is losing
a detector; what it is not losing is a true positive, because on the
first real tree the rule met there were none, and there was one false
positive in production code.

**The exclusion carries an expiry.** Reported upstream as
[biomejs/biome#11455](https://github.com/biomejs/biome/issues/11455) —
searched first (`noConditionalExpect in:title` returned nothing),
confirmed on the pinned 2.5.7 with a minimal reproduction of both
classes and the control that renaming the imported `assert` to
`applyVerb` clears the production finding while changing nothing else.
The rule returns when biome stops reporting a `try`/`catch` in which
every branch asserts, and stops reading a call whose callee is not an
assertion import as an assertion — its own sibling
`noMisplacedAssertion` already carries the import allowlist that would
fix the second, and in the same run is silent on the file this rule
reports:

| import of `assert` | `noMisplacedAssertion` | `noConditionalExpect` |
|---|---|---|
| `./verb.js` (local) | clean | **reports** |
| `node:assert` | reports | reports |

The rule is **named `"off"` rather than deleted** from the nursery
block: `preset: "all"` does not reach nursery, so a nursery rule is on
only when the org names it, and a deleted name is indistinguishable
from a rule nobody has ruled on. `lint:biome-domains` holds the block
against `biome-nursery-domains.tsv` in both directions.

**Amended 2026-12-06 (biome 2.6.9).** The rule is stable in
`suspicious` since 2.6, so the named "off" there is the ruling: delete
it and `preset: "all"` turns the rule on. Half of the expiry is met —
biomejs/biome#11455 closed 2026-08-26, and the production finding is
gone on 2.6.9. The other half is not: every finding on the same tree
is now a try/catch or if/else whose every branch asserts, or a
type-narrowing guard before an assertion. The rule stays off.

**Two org controls demanded the opposite edit on the same line**
(#759). `complexity/useLiteralKeys` wants `row["id"]` written `row.id`.
`noPropertyAccessFromIndexSignature` — an org tsc dial, named in
`tsc-flags.txt`, forced on the compiler's command line and, since #731,
required in every repo's own `tsconfig.json` — makes exactly that
rewrite an error. Proven on two files rather than inferred from a
bulk conversion, given an index-signature type:

| form | biome | tsc at the org's flags |
|---|---|---|
| `row["id"]` | `useLiteralKeys` | clean |
| `row.id` | clean | `TS4111` |

There is no order of edits in which both are green. On
monumental-archive that is **590** sites, every one a database row read
through `postgres`'s index-signature `Row` type — and 590 per-site
`biome-ignore` comments for a rule wrong as a CLASS is the shape #694
refused: a waiver, not an exception.

The tsc dial wins, and the reason is not seniority. It is the
correctness distinction — it marks an index-signature lookup as one,
which is why it was adjudicated into the flag file — where the biome
rule is a style preference recommending the one form TypeScript
rejects. Measured: naming the rule does not reset its group under
`preset: "all"`, and the other five complexity rules that fire on that
tree are unchanged. The pair is pinned by a cross-file test rather than
by prose, because `lint:biome` reads one file and `lint:types` the
other, and each was green in isolation the whole time the pair was
unsatisfiable — which is precisely how it survived.

**A default no input reaches** (#2995). `style/useDefaultSwitchClause`
demands a `default:` in every `switch`. In TypeScript a switch over a
closed union that names every case is proven complete by the compiler,
so the `default:` demanded there cannot run, and a mutant inside it
survives because no test can reach it. The rule reads no types and
stands in for a check that does. Probed 2026-12-23 in the consumer
where this was met, with `@typescript-eslint/switch-exhaustiveness-check`
at `requireDefaultForNonUnion: true` and
`allowDefaultCaseForExhaustiveSwitch: false`:

| switch | that check says |
|---|---|
| over a union, every case and a `default:` | the default case is unnecessary |
| over a string, no `default:` | not exhaustive, `default` not matched |

The remedy of the one is the finding of the other, so the rule is off,
and the type-aware check, which a TypeScript repository runs, demands a
default exactly where one can run. Measured with the org's config on
biome 2.6.11, the rule on and then off: the exhaustive switch goes from
one finding to none, and a union switch with a case missing is still
reported, by `nursery/useExhaustiveSwitchCases`.

`nursery/noMixedReturns` is off for the same switch (#3228, 2026-12-25).
It reports a function that returns a value on one path and can reach its
end on another, and by its own page it "only looks at syntax, not
types", so an exhaustive switch reads to it as a path with no value.
Measured on scratch files with the org's config on biome 2.6.11 and tsc
7.1.2 at every flag in `mise/tsc-flags.txt`:

| function | biome, the rule on | tsc |
|---|---|---|
| exhaustive switch, no `default:` | `noMixedReturns` | clean |
| the same, with a `return` after it | clean | TS7027, unreachable |
| a case missing | `noMixedReturns`, `useExhaustiveSwitchCases` | TS7030 |
| `if` returns a value, the end does not | `noMixedReturns` | TS7030 |
| a value return, then a bare `return;` | `noMixedReturns`, `noUselessReturn` | clean |

Its one remedy is tsc's finding and the other, a `default:`, is the dead
branch above. What it would have caught is still caught, by TS7030
(`noImplicitReturns`, the check its page points to) or by
`noUselessReturn`. JavaScript that no tsc checks loses the rule.

**A zero can mean "did not look".** The lane that found #759 first
measured `TS4111: 0` after converting the tree, and believed it long
enough to write it down. One line of the conversion had produced a
syntax error, and a project that does not PARSE never reaches semantic
checking — so tsc reported the parse error and nothing else. Fixing
that single line surfaced all 587. This is the org's own sqlfluff `PRS`
trap (#708) in TypeScript: one unparsable unit makes an entire file's
real findings invisible. **When a check that should find something
reports nothing, prove the tool got as far as looking before recording
the zero.**

**Domains stopped at the nursery door, and a named rule beat its own
domain** (#720, found building #695). `preset: "all"` excludes nursery,
so the org names all 87 rules individually — and an explicitly named
rule wins over its domain being `"none"`. The mechanism above was
therefore true of the seven stable groups and false of the eighth.
Measured on the fixture with `reactNative: "none"` throughout:
`noReactNativeRawText` fires **1** with the rule named `"on"` and **0**
with the name removed, nothing else changed. 56 of the 87 carry a
domain, so a React repository was drawing Vue's seven, Playwright's
eleven and Svelte's two whatever it declared.

The generated config now writes `"off"` for a nursery rule whose domain
the repository did not claim. `mise/biome-nursery-domains.tsv` records
which rule belongs to which domain, every row from `biome explain`, with
`-` for the 31 that have none — an explicit statement rather than an
empty column. `lint:biome-domains` re-derives all 87 in the canon's own
gate and holds the file's rule set against the org config's nursery
block **in both directions**, because a rule in one and not the other is
exactly how this escaped the first time.

Measured after: `noReactNativeRawText` 1 → 0; `useExplicitType` 33 and
`useUnicodeRegex` 30 unchanged, which is the proof that domainless rules
still run everywhere; `noConditionalExpect` 8 unchanged, the proof that
the org-fixed domains are untouched — that rule is off since #788, so
the reproducible control is now `useConsistentTestIt`, `test` domain,
2 unchanged on the same fixture. A repo claiming nothing silences
34 rules, one claiming `react` silences 28, and the difference is
exactly react's own six.

The cost was the open question and the estimate was wrong by 4.5×, in
the helpful direction. 87 `biome explain` calls take **1.0s**, not the
~4.5s the issue assumed — a call is ~12ms. That made deriving at run
time in every repo genuinely arguable, so it was measured rather than
dismissed: the recorded-table shape adds **no measurable time at all**
to a consumer's `lint:biome` (20 generator runs took 0.818s with the
table populated and 0.818s with every row blank), against 2.64s for one
`biome ci` over the same tree. One second per repo per gate run, versus
zero, for a file with an alarm on it.

**One rule domains cannot reach, recorded so its absence is not read as
an oversight.** `noNodejsModules` has no domain at all — `biome explain`
says so — so no belt mechanism can scope it to browser code. It is not
turned off org-wide, because it is a real check for the browser code the
org will import next. A Node application answers it where every other
exception in this org is answered: in the repo, per file,
`biome-ignore-all lint/correctness/noNodejsModules:` with a reason.

**Amended 2026-11-26 (#2116): the rule is scoped per project after
all, from a fact the repository already states.** Whether a project
runs on Node is written in each `tsconfig.json`'s
`compilerOptions.types`. `lint:biome` and `fix:biome` now resolve every
tracked tsconfig with `tsc -p <config> --showConfig`, as
`lint:tsconfig-dials` does, and the generator appends one override per
project whose resolved `types` holds `node`, switching the rule off
under that tsconfig's directory (`**` for a root one). The repository
writes nothing, and its `biome.json` still may state only domains. It
stays on everywhere else: in a browser project tsc refuses `node:fs`
(TS2591) only until a dependency's own types pull Node in (vite's do),
so biome's rule is the only check there. Measured on
monumental-archive with its 46 per-file comments removed:
`noNodejsModules` 55 → 0, every diagnostic 583 → 528. The per-file
comments above are no longer the answer for a project that declares
Node's types.

**Amended 2026-12-06 (#2490): the rule is off for the files a Node
project lists, not under its directory.** A tsconfig states a list of
files, and `tsc --showConfig` already prints it as `files`, relative
to the tsconfig's directory. A directory stood in for that list, and
directories nest: a root project's directory is the whole tree, so a
repository could call its root config files Node only by switching
the rule off for every browser project under them. The generator now
joins each `files` entry to its tsconfig's directory, and the rule
goes off for a file only when every project that lists it is Node, in
one override naming each such file literally (each of
`\ * ? [ ] { } !` written with a backslash before it, since biome
reads `includes` as globs). A file no project lists keeps the rule.
No directory pattern is written and there is no root case; this
replaces "under that tsconfig's directory (`**` for a root one)"
above. The file selection is still tsc's: the belt parses no
`include`, which is why #2116's alternative, following each project's
`include` globs, stays refused. Measured on 2.5.7 on
monumental-archive: `biome ci` reports the same counts at every
severity under either config.

**Amended 2027-01-01 (#3976): the rule is off for a smoke file too.** A
release of the `wasm-npm` class starts `tests/smoke.mjs` under its
`crate-dir` with node (#3962), so the canon holds the fact a tsconfig
would state, and the two repositories of the class track no tsconfig.
The generator reads each such crate from the publish stub and puts its
tracked smoke file beside the Node projects' files, in the one override.
A project of another kind that lists the file keeps the rule on it, so
tsc is asked for every project's files where there is a smoke file, as
where there is a Node project.

**Amended 2026-11-26 (#2137): a file-wide or range ignore is refused
outright.** biome reports a one-line `biome-ignore` that suppresses
nothing (`suppressions/unused`) and never a `biome-ignore-all`,
`biome-ignore-start` or `biome-ignore-end` — measured on 2.5.7 with
nothing in the file to suppress. Those are biome's `allow`, the form
`lint:rust` refuses for Rust (#1857): they outlive their reason
silently and widen to hide new findings in the same file. On
monumental-archive one file-wide `noUnresolvedImports` ignore
suppressed nothing for three months, and its twin hid a finding under
a false reason. `lint:biome` now refuses all three forms before biome
runs: `belt/biome_suppressions.py` reads the tracked list biome is
handed and names each line that holds one of the three. It looks for no
comment (#3863): that takes the language's parser, and a reader written
by hand passed over comments biome honours, below a backtick in JSX text
or in a regex after a parenthesis. So the words are refused in a string,
a template literal and a regex too, where biome passes over them, and
such text is written so that the line does not hold them. The answer
is a one-line `biome-ignore` above the line the finding lands on,
which expires, or a config change where the rule is wrong for a class
of file (this entry's #2116 route, and #2117's test-glob override). So
the per-file `biome-ignore-all` above is no longer an answer at all.

**Nursery stays on, and this is the ruling rather than the default.**
Biome prints "not yet stable and may change in the future" beside all 87
rules, and #695 asked whether a gate whose rule set can move in a patch
release belongs in `ci`. It does, because the version is pinned exact
with `minimum_release_age` at 168h: a changed rule set can only arrive
as a Renovate bump, which reddens that pull request and never `main`. A
gate that goes red on a version bump is the gate working. Nothing in the
87 was a mechanical contradiction on the fixture — the large tail
(`useExplicitType` 33, `useUnicodeRegex` 30, `useExplicitReturnType` 26)
is style the repo has never answered to, which is work, not a defect.

**Amended 2026-12-06: biome 2.6.9, and what a bump moves.** 2.6
promoted 59 of the named nursery rules into the stable groups, renamed
`useSortedClasses` to `useTailwindSortedClasses`, and added 330 more,
so the config names 358. A promoted rule leaves the nursery block
rather than following `biome migrate`, which keeps each one named "on"
in its new group: a named rule beats its own domain being "none", so
the migrated config would have run React Native, Vue and Playwright
rules in every repository. Unnamed, it is reached by `preset: "all"`
and governed by its domain. 2.6 also added four domains: `astro` and
`tanstackQuery` (identity), `biomePlugin` (org: no trigger, and its
rules judge only code importing biome's plugin runtime), and `convex`,
which no rule carries yet. `audit:biome-rules` now explains every rule
the schema names and requires the domains they carry, because a
declared domain with no rule switches nothing and could never be given
a row. The bump went red in the first place on `$schema`: the scaffold
stub pinned 2.5.7 in every repository's `biome.json`, and 2.6.9
reports the mismatch. A repository's `biome.json` now carries
`linter.domains` and nothing else.

**Amended 2026-12-13 (biome 2.6.10, #2813): a bump adds no nursery
rule.** 2.6.10, a patch release, added 36 nursery rules, and
`audit:biome-rules` went red demanding each be named (#2782), with
`convex`, which only those 36 carry. Naming them on a bump is the
adoption #2746 ruled out for ruff's preview, and nursery is biome's
unstable tier. So biome follows that rule: the 358 named rules stay on
in the gate as they are, a nursery rule a bump adds is off, and one is
named only after its own page is read and its remedy probed. The audit
holds only the domains the stable groups carry, since only those are
on through `preset: "all"`; a named nursery rule's domain is held in
the gate by `lint:biome-domains`, which refuses a nursery row whose
domain has no row in `biome-domains.tsv`. `"nursery": "on"` was
probed and refused: it takes the 172 no-domain rules on at every bump,
reaches none of the 222 that carry a domain, and as a string holds no
rule set to `"off"`.

**Amended 2026-12-25 (biome 2.6.11, #3228): every nursery rule is named,
and the audit is red on one that is not.** This replaces the ruling of
2026-12-13. An unnamed rule is off, and with the audit's alarm gone
nothing said one had arrived: 2.6.10 and 2.6.11 added 44, and none was
read. So `audit:biome-rules` again holds every nursery rule the pinned
version's schema names against `mise/biome-org.json`, beside the domains
of the stable rules. Of the 44, 43 are named `"on"` and `noMixedReturns`
`"off"`, its reason beside #2995's above, which makes 402 named, eight
of them off; and `convex`, which eleven of the 44 carry, takes its row
in `biome-domains.tsv`. That red is how a new rule is read: the answer
names it `"on"` with its table row, or `"off"` on evidence, its reason
here. Naming stays because biome has no group switch that takes
exceptions: `"nursery": "error"` turns on the 179 rules that carry no
domain and none of the 223 that carry one, whatever `linter.domains`
says, and the object form, which can hold an `"off"`, turns on nothing
it does not name. The rule list is read from the published schema
because the pinned binary has no command that lists its rules, so the
check is a network read and stays out of the gate.

**The sorting family is ruled one action at a time**, because the issue
that reported it named the wrong rule and that is the lesson.
`fix:biome` did rewrite `package.json`, but `useSortedKeys` was already
off and provably so — delete the `assist.actions.source` block and it
fires, as shipped, zero. The action that actually rewrote the file was
`useSortedPackageJson`, never named and inheriting `preset: "all"`. The
`knip.jsonc` rewrite blamed on sorting was the formatter expanding an
array. Whole-tree assist inventory on the fixture: `organizeImports` 48,
`useSortedInterfaceMembers` 46, `useSortedPackageJson` 3,
`useSortedAttributes` 1, and `useSortedKeys` 0 with the block against
**622** without it.

All ten source actions are now named so none can be silently inherited
again. Seven are off on the org's existing reason — alphabetical order
destroys semantic grouping, already recorded for taplo (`reorder_keys`
off) and yamllint (`key-ordering` disabled) — and CSS property order
decides which declaration wins, so `useSortedProperties` is a
correctness argument as well as a legibility one.
`useSortedPackageJson` is ON and is not the exception it looks like: it
does not alphabetise. Measured, it rewrote
`name,private,type,engines,devDependencies` to
`name,private,type,devDependencies,engines` — neither the input order nor
alphabetical, but the conventional field order its own documentation
attributes to `sort-package-json`. Imposing a semantic grouping is what
the anti-alphabetisation ruling is FOR. `organizeImports` and
`noDuplicateClasses` stay on for plainer reasons: import statements carry
no author-chosen order, and removing a duplicate class is not sorting.

2.6 added three GraphQL actions to the family —
`useGraphqlSortedArguments`, `useGraphqlSortedDefinitions` and
`useGraphqlSortedVariables` — and each alphabetises an order its author
chose, like `useSortedSelectionSet` beside them. All three are off,
and named, so the preset never turns one on unruled.

**This was ruled twice in one day, and the record of the reversal is the
point.** The first ruling read the standing rule as "everything complies
with the tools at max, not the other way round" and deleted the block
outright; the canon reformatted 24 of its own JSON files to comply. It
was reversed the same day because the org's rule is narrower than *max
always*: **max by default, and an exclusion only where max is measurably
worse, with the measurement written down.** Alphabetising a
hand-authored file is that case; it had already been adjudicated twice,
for two other tools, on evidence; and one tool shipping a behaviour is
not itself evidence against a ruling made on evidence. The consistent
position is biome's alphabetisers off here, clippy's
`arbitrary_source_item_ordering` excluded in #701, and
`rustfmt`/`yamllint` key ordering off — all four the same ruling, not
four preferences.

Issue #695 asked for one of two answers: make `useSortedKeys` agree with
the taplo and yamllint rulings, or record why JSON is different. The
answer is the first: it agrees, it always did, and now the other six
agree with it too.

One claim checked and withdrawn before it was written down:
`useSortedEnumMembers` is a SAFE-tier fix, which looked like a
value-changing hazard for numeric TypeScript enums. It is not — the rule
sorts only enums with string initializers, and a planted numeric enum
came back in its original order.

**Nested configs are refused, and biome's own documentation is the
reason.** biome 2.x supports a package-level `biome.json` carrying
`"root": false` and `"extends": "//"`, and the worked example in its
monorepo guide is a nested package switching `noConsole` off. That is
the mechanism working as designed and it is exactly the surface the org
does not have: a subtree lowering an org rule. So a nested or `.jsonc`
config fails the gate, the root `biome.json` carries domains only, and
the config biome actually reads is generated — `--config-path` "disables
the default configuration file resolution mechanism", which is why the
declaration cannot reach the tool even if it lies. Per-path IDENTITY is
expressible in the pinned schema (`overrides[].linter.domains`) and is
deliberately not built here: the omission cross-check is repo-wide, and
scoping identity by path needs per-path manifest attribution that no
issue has asked for yet.

**The flag that beats the repo does not reach the other readers**
(#699). `lint:types` forces every dial on the command line, and this
document recorded the consequence as settled: a repo's `tsconfig.json`
carries no strictness at all, because a copy would be "either
duplication or a lie". That reasoning assumes ONE consumer. There are
at least three — `tsc`, typescript-eslint and biome — and only the first
one sees a command line.

Measured on monumental-archive, three states, one variable changed:

| `tsconfig.json` | `eslint --max-warnings 0` |
|---|---|
| its own config, strictness present | 0 errors |
| stripped, per the scaffold instruction | **935 errors** |
| raised to the full org level | 0 errors |

The 935 are typescript-eslint reading a weaker program:
`@typescript-eslint/dot-notation` 590 once
`noPropertyAccessFromIndexSignature` is gone, and
`@typescript-eslint/no-unnecessary-condition` 345 once the null-checking
dials move. Nothing about the code changed; the org's enforcement did,
downward, silently, in the direction the design document called
impossible. biome is exposed identically — its `types` and `project`
domains resolve the same TypeScript program.

So the keys are neither duplication nor a lie. They are the only
statement of the level the second reader can see, and the command line
is the redundant copy for `tsc` alone. The org already accepts exactly
this arrangement and says so about `.editorconfig`: a cap stated there
never fights a belt formatter, it states the same fact where every
editor can read it.

`lint:tsconfig-dials` makes it enforcement rather than advice. The
comparison is derived from `mise/tsc-flags.txt` — the same file
`lint:types` passes to the compiler and the canon's
`tests/repo/test_tsc_flags.py` holds against `tsc --all` — and never from
a second list, because the list that drifted low would look exactly like
enforcement. A bare flag demands `true`, `--flag false` demands `false`,
**absent fails** because absent is the defect, and stricter is never
inspected: the hazard is one-directional.

Two mechanics worth recording, both measured rather than assumed:

- The config judged is what `tsc -p <cfg> --showConfig` **resolves**,
  not the file's text. That is TypeScript's own parser, so JSONC
  comments, trailing commas and `extends` behave exactly as they do for
  the compiler, and a monorepo that states the dials once in a root
  config and extends it passes without writing them twice. Crucially,
  `--showConfig` does **not** materialise a default for a dial the
  config never mentions — which is the only reason "absent" is
  detectable at all.
  **Amended 2026-12-29 (#3674):** `--showConfig`'s exit status is the
  verdict on the config. Until v7.1.2 it was not: the Go port printed
  the keys it could read from a config it could not parse, with exit 0
  and no diagnostic, so a config stating every dial beside one unknown
  option passed this check. That was reported as
  microsoft/TypeScript#65700 (#2133), is fixed in the pin, and the
  second run of tsc that worked round it is gone. The resolving is one
  resolver, `belt/tsconfig.py`, for this task and
  `lint:biome`/`fix:biome`, and one run: `--showConfig` over a scratch
  tsconfig that `extends` the real one and states an empty program
  (`files` and `include` both `[]`). Only the config's own diagnostics can be raised
  there, so a source that does not parse, an `include` matching nothing
  (the canon's own `scaffold/tsconfig.json`, which v7.1.2 refuses with
  TS18003 when asked directly) and a type package that is not installed
  stay `lint:types`' to report. A project's own files are asked apart,
  of the config itself, by the biome generator alone: of every project
  where any is Node or a `wasm-npm` smoke file is tracked (#3976), since
  a file another project lists keeps `noNodejsModules` (#2490), and of
  none otherwise.
  v7.1.2 also adds `--runExternalCode`, which loads plugins that execute
  code during compilation. No belt command passes it, and a config that
  states it is refused by tsc itself: `TS6266`, "can only be specified
  on command line".
  #2133 removed the other two ways a tsconfig was read
  apart. The selection of projects was written three times
  (`lint:types`, this task, the biome generator), kept alike by hand;
  it is one function, `belt/tsconfig.py`'s `projects`, and its two deeper
  pathspecs are gone (measured: git's `*` crosses `/`, so they
  selected nothing). And `lint:types` found `references` by a grep of
  each config's text, which refused a project whose config says the
  word in a comment; it read the resolved document after that, and
  #2191 deleted the refusal, which guarded nothing: tsc refuses a
  project that declares `references` beside a program of its own,
  because the config it names must be composite (TS6306) and may not
  state `noEmit` (TS6310), a dial every config states; and a solution
  config checks nothing while each project it names is checked on its
  own. No belt task reads a tsconfig's text.
- `declaration` is a required key, not an emit-only one. Setting
  `isolatedDeclarations` without it is `TS5069`, a hard config error, so
  a config carrying one and not the other does not load for any reader.
  That settled a split this build was otherwise about to invent a second
  list for: every flag in `tsc-flags.txt` is required, with no
  exceptions and no new grammar.

The fixture was already failing this on both counts when the check was
first run against it: monumental-archive's six tsconfigs each state
`"skipLibCheck": true` against the org's `false` — actively weaker, not
merely absent — and each omits `noImplicitReturns`,
`noUncheckedSideEffectImports`, `skipDefaultLibCheck`,
`erasableSyntaxOnly`, `isolatedDeclarations` and `declaration`. Raising
them to the org's level costs zero new eslint findings, which is the
third row of the table above.

**tsc, and the flag that beats the repo** (#445). The type checker joins
the belt as `lint:types` — the only tool on it that reasons about what a
value *is*. Biome reads the same files and never resolves a type.

The pin was only possible because the tool changed shape: **TypeScript 7
is the Go port**, so `tsc` is a native executable and the checker lands
without dragging Node onto the belt. Third `github:` backend, and the
weakest of the three on provenance — the release carries no attestation
(`gh attestation verify` 404s on the asset) while mise still narrates
"verify SLSA provenance" and passes under
`locked_verify_provenance = true`. The lock's per-platform checksums are
the only integrity control, recorded here rather than assumed away.
The pin names `microsoft/TypeScript`, the repository that releases the
compiler, by its tag (`v7.1.2`), as the other `github:` pins are named
(#2492): the Go port was adopted from `microsoft/typescript-go`, which
upstream archived after moving its releases, and an updater watching an
archived repository reports nothing. The assets are byte-identical
across the move (all seven lock checksums unchanged), and re-measured
2026-12-29 on v7.1.2 the new repository's asset 404s `gh attestation
verify` too.

Everything below was proven by running the compiler, not read, and again
on 7.1.2 (2026-12-29), the file rate aside:

- **A compiler flag beats the same key in `tsconfig.json`, even under
  `-p`.** So the belt forces every dial from the command line and a repo
  cannot lower the org's level from its own config — stronger than
  clippy, where a source attribute still wins. (`--flag=false` is
  `TS5023`; the accepted form is `--flag false`.)
- **`tsc -b` refuses every compiler option it is handed (`TS5094`).** So
  following project references and enforcing the org's flags are
  mutually exclusive, and enforcement wins: **project references are
  never followed** (refused by name until #2191; tsc itself now
  refuses a referencing project with a program of its own). TS 7
  checks ~360 files a second, so the build orchestration references
  exist for is not a problem the org has.
- **`tsc -p` on a solution config (`files: []` + `references`) exits 0
  having checked nothing.** Harmless here: each project it names is a
  tracked tsconfig `lint:types` checks on its own, and every tracked
  file must be in some project's program.
- **Without `--noEmit` the checker writes `.js` beside the sources — and
  writes it when checking FAILED**, since `noEmitOnError` defaults
  false. `.tsbuildinfo` goes to a temp dir for the same reason (#374).
- **A file list is refused outright when a project exists (`TS5112`)**,
  so this is the one belt linter that cannot be driven by `git
  ls-files`. Hence the coverage check: every tracked `.ts` must appear
  in some project's program, because `exclude` is otherwise a green
  gate. Unlike clippy and rustfmt, an unknown or removed option is a
  hard error (`TS5023`/`TS5102`), so a stale config cannot fail open.
- **Suppression is clippy's ladder exactly**: `@ts-expect-error`
  self-retires (`TS2578` when the error goes) and survives, with a
  written reason; `@ts-ignore` is forever and silent, already banned by
  biome's `noTsIgnore`; `@ts-nocheck` silences a whole file, nothing
  catches it — biome ran clean over one — so the belt greps, as it does
  for crate-level `#![allow]`.

**The flag list is an enable-list, and this one closes offline.**
TypeScript cannot express its checks as a group minus exclusions the way
clippy can: `--strict` grows on its own between versions, but every dial
outside that family is named one at a time, so a strictness option added
by a toolchain bump would simply be absent and enforcement would stop
growing silently. `mise/tsc-flags.txt` is the single source both halves
read — `lint:types` passes what it lists, and
`tests/repo/test_tsc_flags.py` holds it against `tsc --all`, the pinned
compiler's own account of what it has. Every type-checking boolean must
be passed or carry an `adjudicated:` line with its reason; eleven do
(nine implied by `--strict`, plus `deduplicatePackages` and
`stableTypeOrdering`, which are resolution and determinism rather than
checks). No network and no vendored list, so unlike `audit:biome-rules`
this one lives in the gate: the canon's own, as a row of its tests
(#3676). Both files it compares, the list and the
pin, are the canon's, so no other repository runs it or installs the
compiler for it.

`skipLibCheck: false` is the one setting worth its own note, because it
is the tool's maximum and the org has no exception mechanism for it. It
checks the type declarations *inside* dependencies. Measured on
monumental-archive: 51 failures, **all of them the repo's own missing
declarations** — 48 vanished by declaring `geojson` in `types`, 3 by
declaring the web-API lib — not sloppy libraries. Where a library truly
ships broken types the routes are to patch, replace, or drop it. Ruled
by Carl 2026-08-17: no escape hatch, repos conform to the org and the
tools rather than the reverse. Note that no SLSA level bears on this:
the dependency track is about a package's provenance, never about
whether its `.d.ts` is coherent.

`tsconfig.json` stays repo-side and carries **no strictness settings at
all** — the belt forces those, so a copy here would be duplication or a
lie. What is left is what the belt cannot invent: which files, server or
browser, which module system. Two consequences ride along: no
`references` (above), and **no `allowJs`**, because TypeScript refuses
`isolatedDeclarations` alongside it (`TS5053`) and a flag the belt
quietly drops for some repos is a hole.

Like biome, **tsc cannot be proven in this repository** — the canon
tracks no TypeScript, so `lint:types` skips clean here. Every guard was
therefore exercised against a throwaway probe (missing config,
`@ts-nocheck`, reasonless `@ts-expect-error`, an uncovered file,
declared references, and the clean pass) and the checker itself against
monumental-archive, where it finds real work: one `erasableSyntaxOnly`
violation, ten `isolatedDeclarations` annotations, three
dependency-declaration errors. One exception since #699:
`lint:tsconfig-dials` DOES run here, because the canon tracks
`scaffold/tsconfig.json` and a scaffold that fails the org's own check
would be worse than no scaffold at all. It is the one TypeScript claim
this repository can prove about itself. *Reopen:* the first repo that
needs project references, with evidence that per-project checking is
insufficient.

**`go mod tidy -diff` and `go test -fuzz`, both already in the toolchain**
(#445). Two of the seven needed no new binary at all — the belt pins `go`
already, and these are subcommands of it. Neither had been wired.

`lint:go-tidy` catches what golangci-lint structurally cannot: it reads
packages and never reads the manifest, so a dependency imported but not
required, a requirement nothing imports, or a `go.sum` that drifted from
either are all invisible to it. This is the `cargo-machete` gap in Go
form, answered by the toolchain rather than another tool. `-diff` is what
makes it a gate check rather than a fixer — it prints the unified diff
and exits non-zero without writing, proven in both untidy directions.
One honest limit: for a *missing* requirement tidy resolves the latest
version over the network, so the suggested diff is time-dependent. The
verdict is not, and a repo in that state is already failing.

Go fuzzing splits the way the Rust half does, for the same two reasons —
it is time-bound and it writes — but it is much cheaper to stand up: the
engine is in the toolchain, coverage instrumentation is built in on amd64
and arm64, and there is no sanitizer flag and **no nightly**, which was
the whole cost of the cargo-fuzz standup. `audit:go-fuzz` runs one target
per invocation (`-fuzz` matches exactly one target in one package by
design) with `-fuzztime` set, because **the documented default is to run
forever** — a task that forgot it would hang the cron rather than fail
it. The pre-fuzz unit-test pass is left at its default, on.

Shrinking is bounded by a count, `-fuzzminimizetime 100x`, on both
passes (#3378). Go's default is 60 s for each input it tries to shrink,
and on a target with a large or structured seed that was most of the
budget: the worst of stele's 63 targets spent 88% of its plain pass at
one execution a second or fewer. A count bounds the work on one input
whatever the runner's speed. Not `0s`, which turns shrinking off, and not
`1s`: both kept inputs two to seven times larger on three of the five
targets measured, and kept inputs are proposed as seeds (#1897).

**Two passes per target, plain then race, rather than a choice.** The
race detector is Go's nearest equivalent to the AddressSanitizer the
Rust cron runs, and it costs **31× throughput** — measured on a probe at
425,319 execs/sec plain against 13,605 under `-race`. The two find
different things: the plain pass explores for panics and logic failures,
the race pass observes concurrency in targets whose code is concurrent
at all. Picking one drops a class of finding, and the org's answer to
instrumentation cost in the deep tests is already on record from the
`--careful` ruling — more seconds, not fewer checks. Both passes were
shown to catch a real bug. The gate's seed run carries `-race` too,
where it costs 0.33s → 1.35s, which is nothing.

`CGO_ENABLED=1` rides with it in the belt task, the measured exception
stele already documents for its own tests: `-race` needs cgo on linux,
the gate runner, while darwin tolerates it without — so without this a
local run stays green over a red CI. It is a test instrument; repos that
ship `CGO_ENABLED=0` binaries keep doing so.

The gate half, `lint:go-fuzz-seeds`, is the part worth explaining. A seed
corpus IS the regression suite: a crasher the deep tests find is proposed
into `testdata/fuzz/<Target>/` by pull request (#1897), and wherever that
file is, plain `go test` fails on it. Proven on a probe — a 15-second
run found an invalid-UTF-8 reverse, wrote the input, and the next
ordinary run went red on it. That is why the seeds run under the belt
rather than under whatever a repo happens to define as `test`, which
`ci` runs only if it exists. Without `-fuzz` the engine never generates
and never writes, so the gate half is deterministic by construction.

At the standup neither could be measured against a corpus that exercises
them: stele, the org's only Go repo, had no fuzz targets, so
`lint:go-tidy` was proven there (clean, and both failure directions on a
probe) while the fuzzing pair was proven end to end on a throwaway
module — clean seeds, a crash found and written, the gate then red on
the committed input. stele has had fuzz targets since 2026-08-18, and
both halves run on them. Each target's budget is five hours, or what the
repository's Actions variable `FUZZ_SECONDS` names (#3807), half to the
plain pass and half to the race pass (#1899).

**mypy at its strictest, chosen against ty and pyright** (#1604,
2026-11-19). Nothing type-checked the belt's Python, and the property
tests of #1555-#1557 had just found the cost: 25 bugs, 14 of them one
class, a `json.loads` or `tomllib` value of the wrong type reaching
`.get`, `in` or an index. The owner chose ty; the amendment ran three
checkers side by side, each at its strictest, from scratch
environments over the canon's 61 non-test helpers at `610447d`, and
over each buggy helper at the commit before its fix:

| | ty 0.0.101 | pyright 1.1.414 | mypy 2.4.1 |
| --- | --- | --- | --- |
| strictest setting | `--error all` (150 rules) | `strict` + every rule it leaves off | `--strict` + every `--disallow-any-*` + 13 optional codes |
| findings, 61 helpers | 181 | 1361 | 1701 |
| wall-clock, cold | 0.2 s | 2.2 s | 2.2 s |
| wrong-type bugs reported, of 14 | 1 | 8 (2 directly) | 14 (3 directly) |
| install under the belt | `aqua:`, sha256 + GitHub attestation | Node, or a run-time download | `pipx:` via uv |

The other 11 bugs (undecodable bytes, recursion depth, `isdigit` on
non-ASCII digits, logic) are not type errors and no checker reports
them. The 14 are the whole argument. Every one of those values is
typed `Any`, and **ty never reports `Any` where it is used**: its
`unsound-*` rules fire only at a typed return, assignment or yield,
and no rule refuses an explicit `Any`, so its own config cannot close
the hole. pyright strict reports *Unknown* but not explicit `Any`, so
it caught these only where a parameter was a bare `dict`.
`disallow_any_expr` refuses every expression of type `Any`, which is
the issue's sentence exactly: the class refused where the value is
first read. The cost is the same fact from the other side: 1701
findings, 1541 of them `Any` that must be validated into a typed
shape, which is the fix the properties forced one helper at a time.
ty's and pyright's refusals are under Skipped.

Proven by running 2.4.1:

- **`--config-file` replaces discovery.** A tracked `mypy.ini` and a
  `pyproject.toml` `[tool.mypy]`, each saying `ignore_errors`, change
  nothing beside it; alone, they silence the run. So the belt's
  `mise/mypy.ini` is delivered, never copied, and a repository cannot
  lower it from a config file.
- **The strictest setting is read from the tool.** `strict` is named,
  never spelled out, because it is a group that grows with mypy (the
  clippy rule: a group fails closed, an enable-list fails open). On
  top of it, every boolean `--strict` leaves at its lax value
  (`disallow_any_expr`, `_explicit`, `_decorated`, `_unimported`,
  `warn_unreachable`, `strict_equality_for_none`, and
  `warn_unused_configs` until #2706 turned it off with the
  `[mypy-tests.*]` override), and every error code `mypy.errorcodes`
  marks off by default (13). No Python version: mypy takes the
  interpreter's, asserted to be the belt's pin.
- **A missing config refuses (exit 2), but an unknown key and an
  unparsable file each warn and exit 0 under mypy's defaults.** The
  task reds any line mypy prints about the config file.
- **Three seams in a source file lower the level and mypy reports none
  of them**: an inline `# mypy:` comment (`ignore-errors`,
  `allow-any-expr`, `disable-error-code`); a `# type: ignore`, which
  hides a finding (a bare one before the first statement ignores the
  module, and `ignore-without-code` does not fire on it); and
  `typing.no_type_check`, silent even under `disallow_any_decorated`.
  `belt/python_types_seams.py` names each, read with `tokenize` and
  `ast` so the text in a string is not a finding. No suppression is
  left (owner, #1604): a coded `# type: ignore[<code>]` is red too,
  since mypy reds it only once it suppresses nothing, and while it
  suppresses it hides the finding; the code is typed instead.
- **Hyphenated names and `importlib` loads (#1634).** No checker
  follows a `spec_from_file_location` load, so a helper loaded that
  way was a `ModuleType` and every use of it untyped: 2,439 findings.
  Every helper now has a module name (since #2177 every helper is in
  a package, where ruff's N999 reds a hyphenated `.py` by name) and
  is imported by it. A file reaching a sibling root names
  it from its own `__file__` with a `sys.path` entry, which holds under
  every runner and inside mutmut's copy; a law row in
  `tests/repo/test_helper_imports.py` refuses a load by path. mypy follows
  neither a script's own directory nor that entry, so
  `belt/python_types.py` passes the roots as `MYPYPATH`, derived from
  the tracked files by `belt/python_roots.py` and never listed in the
  delivered config.
- Two files that would be one module stop mypy ("Duplicate module");
  `belt/python_roots.py` names them and the task refuses them first,
  and `explicit_package_bases` keeps every other file's module name its
  path. `cache_dir = /dev/null`: the task writes nothing.
- mypy is run once per environment the code runs in (#2229), since a
  run has one interpreter to resolve imports through. A test, a
  property, a `conftest.py`, a `.py` in or under a directory tracking
  a `conftest.py`, and a `.py` under a package named `testing`
  (`belt/testing/`) are checked on the pytest venv's interpreter
  (without it, 54 `import-not-found` in the properties), asserted to
  be the same Python as the repository's `python3`; everything else is
  checked on `python3`, where a belt command runs with nothing
  installed. Read from the path by `belt/python_populations.py`, with
  no package named: one run against the venv let a command import
  `pytest` green (#2229). With no pytest installed, every file is on
  `python3`.
- **The standard library's `Any` takes no flag off** (#2746,
  probed 2026-12-10, mypy 2.4.1, the delivered config). A regular
  expression's group where it is used (`str | Any`),
  `sys.stdin.read()` and `urlopen`'s answer are each refused, and
  none is without `disallow_any_expr`. That flag is what refuses an
  unvalidated `json.loads` where it is first read (#1604), and mypy
  has no narrower switch. `belt/typed_std.py` and `belt/answers.py`
  are its cost in belt code: 59 calls (`required` 39, `group` 6,
  `request` 6, `urlopen` 6, `stdin_text` 1, which lost its caller
  since and went (#3651), `stdin_bytes` 1), each returning the honest
  type or refusing by name, and they stay (#2706, section D). No other
  flag beyond `strict` has a measured site.

**`given`, typed by the belt** (ruled on #1604). Hypothesis types
`given(...)` as returning `Callable[..., None]`, so on every property
the strict config reds the decorator expression (`disallow_any_expr`,
191 on `301cf46`) and the decorated test (`disallow_any_decorated`,
197). Neither is the property's fault, and neither flag comes off:
`belt/testing/typed_hypothesis.py` gives `given` an exact type
instead, one overload per arity, each strategy's value type tied to its
parameter after `self` and the decorated test taking `self` alone. Every
`@given` in the canon's 54 property files is that shape (positional strategies
on a `unittest.TestCase` method, 1 to 6 of them, `st.data()` and stacked
`@example` included), so 1 to 6 overloads cover all 191. It is stricter
than Hypothesis's own type: `@given(st.integers())` over `n: str` is
`Argument 1 has incompatible type`, and a seventh strategy is "no
overload variant" until one is written. One `cast`, in the module,
meets Hypothesis's type; no `type: ignore` anywhere. Measured after: 0
decorator and 0 decorated findings from `given`'s own type. 36
`@given` lines stay red because the STRATEGY passed carries `Any` in
its value type (recursive JSON strategies, values from helpers loaded
untyped): that is the strategy's type, answered by typing it. Rejected
on the way: two mypy passes with the decorated flag off for property
files (it left the 191 red and was a second run), a per-module section
(mypy refuses `prop_*` as a pattern, and a property file's module name
depends on where it sits), and a per-site ignore. `@st.composite` is
typed precisely by Hypothesis; its six findings were bare `dict`/`set`
return annotations (five, typed here) and a type from a helper loaded
through `importlib` (one, which #1634's rename answers). Reach: the
properties runner puts the belt's directory on the path for the run,
the types task adds it to `MYPYPATH` after the derived roots, and
the belt's mypy reds a property file that takes `given` from
`hypothesis` (its decorated-`Any` finding, so #2191 dropped
`test:python-properties`' second check of it), so a repository needs only
`from belt.testing.typed_hypothesis import given`.

**Staged, then gated.** The canon held 10 874 findings over its 226
tracked files when the pin landed: 1719 in the helpers (`mise/` 1295,
`release/` 335, the rest 89) and 9155 in their tests. A `ci` task
would have stopped every merge until the last was fixed, so the task
landed as `audit:python-types`, run by the canon's Monday audit and
red there; the findings were run down one lane per slice, and the
pull request that cleared the last renamed it `lint:python-types`,
which `ci` collects, and dropped the audit leg. `pipx:mypy` is the
seventh `pipx:` exception; its five dependencies (`typing_extensions`,
`mypy_extensions`, `pathspec`, `librt`, `ast-serialize`) are locked by
hash in the tree `mise.python.lock` names, as mypy is (#3618); until then
they were unhashed. *Reopen:* an aqua package.

**gomu, the Go leg of `audit:mutants`, chosen against two others**
(#1356, under #1336's property 1, "fails when any behaviour changes").
Coverage counts a line as covered when a test runs it, whether or not
any test would notice a change to it, and Go's own coverage has no
branch figure either (gobco's condition figure, below, answers that
half since #1546). The leg
(`belt mutants-go`, `belt/mutants_go.py`) judges every mutant in the
weekly run, never in `ci`, because the run repeats the suite once per
mutant; `tests/repo/test_task_contract.py` holds `ci` to reaching no
audit task. On a pull request the gate's `go-mutants` jobs run the
mutants on the lines the change adds (#2977, #3237), and one job after them
judges.

*Three candidates, measured on stele* (`9a4923d`, Go 1.27.4, the real
toolchain first on PATH; wall-clock taken at load averages of 186–226 on
a shared Mac, so not comparable between tools):

| | gremlins 0.6.0 | go-mutesting v2.3.1 | gomu v0.3.0 |
| --- | --- | --- | --- |
| Four-package sample | 226 mutants: 172 killed, 16 lived, 38 not covered; 150 s | not run on stele | convcommit 230 mutants (gremlins: 37), 175 killed, 29 survived, 26 not viable; workflow 452, 323 killed |
| A mutant that does not compile | killed (`go test` exits 1 on a build failure too) | killed (same reading) | NOT_VIABLE, from its own `go build` before the test |
| Lines no test executes | NOT COVERED, from its coverage step | run, reported escaped | run, reported SURVIVED |
| Per-site exclusion with a reason | none: file regexps | a next-line comment, but a reason after the mutator list silently breaks it, and an excluded mutant is never generated, so a stale one cannot be seen | none: `.gomuignore`, file patterns |
| How it mutates | a copy of the module per worker | the working tree, in place | `go build -overlay` / `go test -overlay` |
| Pin | `github:`, upstream checksums | `go:` at a pseudo-version only: v2.3.1 has no `/v2` module path, so the tag cannot be installed | `github:`, upstream checksums |

*Why gomu.* It produces eleven kinds of mutant gremlins cannot produce
even with every gremlins mutator enabled — a returned `err` replaced
with `nil`, return values flipped or zeroed, `if` and loop conditions
forced, statements, assignments and expressions removed, blocks
emptied, switch cases emptied, string and integer literals shifted, and
`!` removed — and those are the mutants that ask whether the error paths
and early returns of an evidence engine are tested at all. Its compile
check keeps a mutant that does not build out of the killed count; the
other two count it killed. Chosen by the owner, 2026-11-17.

*Why not gremlins.* Eleven months without a release, five default
mutators, and a run that killed everything and was wrong: the first full
run on stele read 4042 killed, 0 lived, in twenty seconds, because
gremlins runs `go test` in a temporary copy of the module, mise's `go`
shim refused the copy's untrusted `mise.toml` with exit 1, and gremlins
reads exit 1 as KILLED (`internal/engine/executor.go`).

*Why not go-mutesting.* Pinnable only at a pseudo-version, and it
rewrites the working tree in place, one mutant at a time — a job killed
mid-run leaves a mutated file behind.

*Why its unreleased main* (#3237, 2026-12-25). v0.3.0 builds a program for
every mutant, runs every test of the package against it, and takes whole
files. gomu's main builds each package once with its mutants switchable, runs
a mutant against the tests that reach it, takes the lines of a change and
deals a run over machines, and none of that is in a release. Measured on
stele `5bb03a8`, 4 CPUs and 10 GB, go 1.27.5:

```text
                              v0.3.0                 2b8cab1f
internal/assert/chains.go     139 s, 108 mutants     11 s, 63 mutants
internal/cli/level.go         over two hours (est.)  288 s, 1111 mutants
```

On `chains.go` every one of the 63 has v0.3.0's verdict; of the 45 left out
26 do not compile, 18 were killed, and one was a survivor stele records as
equivalent. The pin is a commit, taken before it was seven days old on the
owner's word of that day, and goes back to a release when one holds the
commit (#3210).

*What the leg does for gomu, each measured on that commit* (its source, and
the reports in `tests/testdata/gomu` that `tests/unit/test_mutants_go.py`
judges; no row runs gomu, since the canon has no Go):

- **Adoption is a tracked root `.gomuignore` with no pattern.** gomu
  has no config file; `.gomuignore` is the one file it reads. A pattern
  in any tracked one — gomu walks up from each file to the nearest — is
  red by name: it drops whole files from the run and the count, a
  denominator bought. gomu's own comment, `//gomu:ignore`, is red for the
  same reason: it asks for none, and cannot be seen to be stale.
- **An equivalent mutant is recorded at its site**:
  `//mutants:equivalent <type> <column> <original> <written> <reason>`
  (#3130), trailing the line or alone above it, where records stack: a
  run of record-only lines has the line below it as its site. The leg
  reads `type`, `column`, `original` and `mutated` from the report, does
  not judge a report without them, and names each mutant as
  `path:line:column type original -> mutated`. The record is that name
  with the arrow left out. One function spells each text as a word no
  other text shares: a backslash doubled, whitespace as its escape
  (`\s` for a space, `\t`, `\n`, `\r`, any other `\uXXXX`), an empty
  text `\0`. A record explains the one survivor it names (a guard's,
  below, explains more), and a record matched by type and line alone hid
  the rest. Red by name with no reason, in
  the form before #3130, when only other mutants survive at its site,
  each of which the message names, on a mutant no test runs, beside
  another record of the same mutant, or matching nothing (stale). In the
  gate a record is held to its mutant only on a line the change adds, since
  gomu makes few of the others'. "Excluded" is the number of sound records
  in the tree, of this mark and the next.
- **A mutant on a line no test can run is recorded as unreachable**
  (#3134): `//mutants:unreachable`, the same fields, read, matched and
  stacked the same way. It explains the one NOT COVERED survivor it
  names: an error return after a call that cannot fail for the inputs
  the code gives it, which Go puts on a line of its own. Measured
  2026-12-24 on stele: `os.Setenv` with a constant key, `os.Executable`
  in a running test binary, a JSON encoding of a `[]string`. The reason
  says which call cannot fail and why, and is held at review. Red by
  name wherever an equivalent record is, and on a survivor the leg does
  not report NOT COVERED; an `equivalent` record on a NOT COVERED one
  stays red and names this mark. It is not a coverage exclusion: the
  coverage leg still counts the line as not run, against the
  repository's floor, the mutation leg alone reads the mark, and a test
  that reaches the line turns it red, where a `no cover` pragma outlives
  its claim.
- **An unreachable branch is recorded once, on its guard** (#3155, #3237).
  gomu empties the body of an `if err != nil` no input takes, and reports it
  NOT_COVERED, with every mutant inside. It forces the condition to `false`
  only where the condition calls a function, an `else` follows, or the
  emptied body would not compile (it held an import's only use): that one
  survives, since the `if` runs, and the `empty_block` is NOT_VIABLE. An
  `unreachable` record names the `empty_block`, or in the last case the
  `false`, and explains it and every NOT_COVERED mutant that starts between
  the block's offsets, which gomu reports whatever became of it. For the
  `false` the block is the one after the condition with every brace before
  it closed, so a function literal in the init is not taken for the body.
  Red by name where a test runs a mutant in the body, where the condition of
  the second form holds a call or a receive, which `false` removes as well,
  and, weekly, where the report has no such block. In the gate a change to
  the first line of a condition over two selects the `false` and not the
  block (measured), nor any mutant in it, so the record explains its one
  mutant and the weekly run judges the claim. No Go is parsed, and no error
  guard is skipped by its shape: a guard a test can provoke and none does
  keeps its mutants.
- **Two mutants can have one name.** In `x && x && x && x` gomu writes `==`
  for the second operator and for the first, both at the column of the
  first `x`, told apart by their offsets alone. v0.3.0 applied both to one
  operator, and the leg counted them once; they are two now, and each that
  survives takes a record.
- **A comparison's equivalent mutant is not the leg's to classify**
  (#3130). A length is never negative and no string sorts before the empty
  one, and v0.3.0 wrote a mutant no input can tell on each such comparison
  (sivchari/gomu#95). The leg holds no types, so it asked for a record. This
  gomu leaves them out: of `s == ""`, `s > ""`, `len(s) == 0` and
  `cap(s) > 0` it writes `>=` and `false`, and one test killed all eight.
- **NOT COVERED is gomu's word** (#3237). It runs every test alone once and
  records what each reaches, so the leg's own coverage run is gone. A
  package with no test file has no such record: its mutants are SURVIVED.
- **Not viable is its own count**, never killed; TIMED_OUT is killed, and
  the log names each. A mutant that keeps the test package from compiling is
  not viable too (#3237): gomu gives it ERROR, `failed to build the tests:
  exit status 1`, and the compiler's line is in `output`. Recorded: a `[1 +
  1]int` result made shorter than the index a test reads. No test and no
  record could answer it, which overrules #3209 for this case, and gomu has
  built the unmutated tests before. Any other ERROR is red as not judged,
  with the first line of its `error` and after it the first line of its
  `output` that names a `.go` file, line and column. The one ERROR v0.3.0
  gave for a mutant of its own making, a receive or a send removed from a
  `select` case (sivchari/gomu#142), is not made any more.
- **The limits are gomu's** (#3237): ten times what the tests that reach a
  mutant took unmutated, a count of iterations that ends a loop, and a heap
  of 1 GiB or four times what the unmutated tests needed. So the leg passes
  `go test` no flag. An `-exec` would hold a test program to the belt's own
  limits, and gomu then goes back to one program per mutant.
- **No shard judges** (#3237). gomu deals a package of 40 mutants or more
  out one by one (`internal/shard/shard.go`, `Assign`), so a guard's
  mutants, and a record's, fall in any part. Measured on the recorded module
  of 63 mutants in three parts: judged alone, a part is red on mutants its
  neighbour's explains, and calls its neighbours' records stale. So each
  shard keeps its report and one job has `gomu merge` join them, which exits
  2 on a missing part, a second copy, or parts of other code, gomu or
  options. Merged, the three have the mutants, statuses and offsets of the
  unsplit run. A run of one part is not merged, which gomu refuses.
- **The gate counts a change's mutants before a runner starts** (#3176).
  `gomu run --changed-lines --base-sha <base> --dry-run` runs none and ends
  in `Total: N mutant(s) across M file(s)`, or says that nothing is
  selected. gomu gives a part no fewer than 20 mutants of a package, so
  there is a runner for every 20. Any other answer is red.
- **Some verdicts are given twice.** Each weekly shard passes `--verify 20`:
  gomu runs that many of its mutants again, one program each, and says where
  the two engines' statuses differ. It uses the second and exits 0, so the
  leg reads its words, and is red where the two are different verdicts. A
  mutant killed by one and timed out by the other is killed by both: it is
  said in the log and is not red (#3262). Recorded: stele's weekly shard 2,
  2026-12-26, red for one such mutant alone.
- **gomu exits 2 where it could not tell**: a package whose tests fail
  unmutated, a file it cannot parse. The leg is red with the end of its
  output, and a report that counts other mutants than it holds is refused.
- **What gomu writes is taken away.** `mutation-report.json` goes to its
  working directory and `.gomu/` to the module's root, so it runs at the
  root, and the leg removes both once the report is read, but a `.gomu/`
  that was there before. `--fresh`, always.
- **What a tool started ends with it** (#3143). gomu gives each test
  program a process group and kills the group; a program that left it, as a
  daemon does, lives on. On stele, 2026-12-24, a mutant that made a test
  start copies of its own suite ran the runner out of memory under v0.3.0,
  and the job's post steps then waited up to 45 minutes on the copies. So
  the leg starts gomu as the leader of a new session, and ends every member
  of the session (`belt/session.py`, #3194): a terminate signal when gomu
  returns or when the leg is told to stop, and a kill some two seconds later
  to whatever is left. The output goes to a file: a process left behind
  holds a pipe open, and a leg reading one waits for that process (probed on
  a shell with two background sleeps of 8 s: the shell returned in 0.01 s,
  its pipe closed after 8.01 s).
- **The real toolchain first on PATH**, and the leg refuses to run if
  `go` resolves elsewhere: a `go test` that fails for an environment
  reason is killed to gomu as well (probed on a module of one function).
- **gomu's binary, never mise's shim.** Called through the shim, gomu
  runs under mise's own environment, which puts the shims back ahead of
  that toolchain: its `go build` reached the `go` shim, which refused a
  directory that pins no go, and every mutant read NOT_VIABLE. Measured
  on a one-function module: the v1.69.1 leg reported 4 mutants, 0
  killed, 4 not viable, green; the binary itself, 3 killed and 1 not
  viable. stele's first run (44207892842) exited 2 on every file under
  the same shim. So the leg resolves a shim with `mise which gomu`, and
  a NOT_VIABLE counts only when its error is the compiler's, naming a
  `.go` file and line; any other is red as not judged.
- **A worker per CPU on Linux, and one on a Mac**, which ran out of memory
  (93 GB) while four ran on stele, before gomu bounded a test program's heap.

*A memory cap on every test program* (#3164, #3211), Rust's alone since
gomu bounds its own (#3237). cargo's runner starts each test program through
`belt limited` (`belt/limited.py`), which gives it a cgroup of its own with
a `memory.max` of 2 GiB and no swap. It counts the memory in use. At the cap
the kernel kills the process that holds the most and counts the kill in the
group's `memory.events`; the leg's log then says how many test runs the cap
ended. One mutant of stele's `jsonx.go`, an `if err != nil` forced to
`false` in a decoding loop, took 2 GB in 2 seconds; four workers at the cap
are half of a 16 GiB runner. cargo and the compiler have no cap: only a test
program runs mutated code. Only Linux has cgroups.

*Memory in use, not memory reserved* (#3211). Until then the ceiling was a
limit on what a program reserves, enforced by refusal, which the kernel
reports to nobody. `RLIMIT_AS` refused Go's address space, and
`RLIMIT_DATA` thread stacks: two of iiif-server's tests start 600 and 513
threads, and its Rust mutation leg was red on a suite its `test` job
passed. Measured 2026-12-25 on `ubuntu-26.04` (run 51801569660), 1,113
threads of 2 MiB stack each, then a program that allocates without end:

```text
== RLIMIT_DATA 2 GiB, 1113 threads
thread 1007 refused: can't start new thread
exit 3
== cgroup 2 GiB, 1113 threads
1113 threads ok
exit 0
ms 2069; peak 61849600 bytes; max 0 oom 0 oom_kill 0
== cgroup 2 GiB, allocate without end
Killed
exit 137
ms 741; peak 2147483648 bytes; max 37 oom 1 oom_kill 1
```

*Where the groups come from.* A process makes a cgroup only in one its
user owns, so `belt/session.py` starts every leg's tool in a scope that
systemd's user manager delegates (`systemd-run --user --scope -p
Delegate=yes`), with no root and no change to the runner: the runner's
user is lingering and its manager holds the memory controller, and the
tool keeps its process, its directory and its environment (run
51802274249, `ubuntu-26.04` and `ubuntu-26.04-arm`).
`--expand-environment=no` goes with it: systemd-run otherwise rewrites a
`${NAME}` in the tool's arguments (run 51837066284, systemd 259:
`a${HOME}b` arrived as `a/home/runnerb`). Rejected: a scope for each test
program, 20 ms a program against 6, and gone with its kill count when the
program ends; one cap on a Rust or Go session, which the compiler would
share; a watcher that sums memory and kills, which is what the kernel
does; and running uncapped where there is no user manager: there
systemd-run exits 1 in its own words and the leg is red. #1833 and #3164
had rejected cgroups for needing a user systemd a stranger's runner may
not give; the canon's runners give one.

*Pin: built from source, never the release binary.*
`go:github.com/sivchari/gomu/cmd/gomu` at
`0.3.1-0.20261225130408-2b8cab1f8f6e`, the Go pseudo-version of commit
`2b8cab1f8f6ecea9cc5a4238be091383560dfd47`,
pinned lazy so that only a repository that adopts it installs it, after
its own go pin: the weekly `mutants-go` and `mutants-go-totals` jobs and
the gate's three Go mutation jobs, which find it in the tool cache
`go-mutants-build` saves on the push to the default branch (#3460). Off an
exact hit the entry may hold a gomu another Go built, which the leg has mise
build again (#3611). v0.3.0 was first pinned
on the `github:` backend, the prebuilt binary with checksums equal to
upstream's `gomu_0.3.0_checksums.txt`, and that binary could not do the
job: gomu type-checks each file through export data that the
repository's `go` writes, its importer is the one it was built with, and
the release is built with Go 1.24.13. Against Go 1.27 it panicked on the
first import of every file — `cannot decode "fmt", export data version 5
is greater than maximum supported version 2` — in all four shards of
stele's run 44266340133, and on a Mac once `GOROOT` was exported as mise
exports it (without it the probes passed, which is how the panic got
past them). `go install` of the same v0.3.0 with Go 1.27.4 — the module
verified by Go's checksum database,
`h1:Msjp6gpKH/pPGrD/IWMVFhD4NG8t3nXkUiNZn+4jS64=` — ran the same probe
clean. Built by the toolchain whose export data it reads, the two match
by construction, so a Go bump cannot strand it; the lock records the
version and the checksum database is the trust. The leg holds it there:
a gomu whose build Go (`go version -m`) is older than the `go` it runs
under is refused by name before it runs — measured, the release binary
is red that way and the source-built one runs. One maintainer, recorded
as the risk it is.

*Not proven on a Mac, by ruling.* No full mutation run is made locally:
the first real run is stele's dispatched audit, which gives the survivor
list and the count where they matter. **Reopen** when
a Go release ships that gomu cannot type-check or build against, or when
gomu's own per-site comment asks for a reason and names one that is stale
(the leg would then defer to it).

**The go statement leg measures the repository's own `go test`**
(#1651). The leg ran a command of its own, `go test ./...
-coverpkg=./... -coverprofile=… -covermode=atomic`, a second run of the
suite without the repository's flags. Measured on stele at `1d775be`,
whose `test` is `go test -race ./...` with `GOFLAGS=-trimpath`: the
task's own command with the cover flags gave the same 15884 of 16450
statements, the identical covered blocks, in 91 s against the leg's
85 s plus the plain run's 100 s.

The flags reach the repository's command through `measured` (#1667),
appended to the GOFLAGS the command has: `-cover -coverpkg=./...
-covermode=atomic`, and an `-exec` that starts the belt's
`go-test-exec` (#2191: its words quoted, which GOFLAGS and `-exec`
both split, probed on go 1.27.4). Measured on go 1.27.4:

- A `-coverprofile` in GOFLAGS names one path, and two `go test` runs
  in one command overwrite it; the figure reads low and nothing is red.
  So no profile path is used.
- `go test` ignores GOCOVERDIR, and sets it, per test process, to a
  temporary directory of its own. `-test.gocoverdir` cannot go through
  GOFLAGS ("unknown flag").
- `-exec` can. go starts each test binary through the program, handing
  it go's own `-test.gocoverdir` among the leading `-test.*` arguments.
  go-test-exec adds `-test.gocoverdir=$ORG_COVERAGE_RUN/go` after them,
  and the later flag wins. Every test process then writes its counters
  into the run's directory, named by hash, process and time. Two
  separate `go test` runs left two counter files, and `go tool covdata
  textfmt` merged them into one atomic profile covering both. Under
  `-race`, atomic mode, the same holds.
- `go build`, `go vet` and `go list` ignore the flags. `-exec` also
  applies to `go run`, so a binary that is not `*.test` runs unchanged.

A `-cover`, `-coverprofile`, `-coverpkg`, `-covermode` or `-exec` of
the test command's own, on a `go test` in the command or in GOFLAGS, and
a GOCOVERDIR already set, are refused by `measured` by name: each would
measure a second way or replace the program this rests on. A tree with
go.mod and no `test` task keeps the leg's own command, named.

**The rust leg measures the repository's own `test` task, once**
(#1653). The leg ran a build and a command of its own, `cargo llvm-cov
--workspace --locked …`: a second build and a second run of the suite,
with the belt's flags and not the repository's, no doctest and none of
its features. Measured cold on 2026-11-19: release-lab's `test` took
9 s, the leg 86 s, the task's own command instrumented 10 s; edtf's
25 s, 89 s and 27 to 29 s. Apart from the pgrx crate every file's
covered lines were identical between the two forms.

`measured` instruments the command's nextest run where it runs, and no
other command (#3145). In a tree with `Cargo.toml` it exports
CARGO_TARGET_DIR as `<target_directory>/llvm-cov-target-<digest>/target`
(#1877: `<digest>` is the first 16 hex of the sha256 of `rustc -vV`,
`gate_cache_key.directory_digest`; `target`, so that a packed build goes
back where it was made, #3384) and then what
`cargo llvm-cov show-env --sh` prints for it, so the nextest run builds
instrumented there; the rust leg runs `cargo llvm-cov report` under the
same environment and builds nothing. The two share one derivation,
`belt/coverage_run.py`. Measured with cargo-llvm-cov 0.9.1 on
release-lab:

- The order is the mechanism. With CARGO_TARGET_DIR exported first,
  LLVM_PROFILE_FILE is under it: the task's command wrote 3 profiles
  and `report` rendered 24 lines in 3 files. Exported after, the
  profiles went to the repository's own `target/` and `report` failed.
- `--remap-path-prefix`, on `show-env` and on every `report` (#3372):
  the build records each file by its path from the workspace root, so
  every row names one file one way, wherever its checkout is. Probed
  with 0.9.4 on iiif-server, Linux and macOS: both carrying it gave
  the same 32 files on each; the build alone gave 67, test files among
  them; the report alone gave none, all with status 0.
  `--ignore-filename-regex` matches the remapped name.
- A directory of its own, never the plain build's. The
  instrumentation rides RUSTC_WRAPPER, which cargo's fingerprint does
  not see: an instrumented run into a directory a plain `cargo test`
  had just built reused its binaries and wrote no profile.
- `report` exits 0 after a failed suite. The suite's exit status gates
  the figure: `coverage:check` depends on `test`, so mise never runs
  it after a red one.
- `report` reads every workspace executable in the directory,
  whatever built it (#2061). A version bump renames every workspace
  artifact, so the old ones are never overwritten: edtf's v2.0.0
  release measured 33.85% over a directory v1.3.5 had filled, 67.54%
  after `cargo llvm-cov clean --workspace`, which removes the
  workspace's own artifacts and every profile and keeps the
  dependencies. Rust 1.100 met the same through a compiler change
  (#1877: 99.37% fresh, 95.77% mixed).
- A directory of its own compiler (#1877). Every coverage directory
  (this one, each pgrx major's, the nightly `rust-branches` leg's)
  ends in its compiler's digest. The clean above is the correctness
  guard; the digest keeps the nightly leg, whose one-shot command
  cleans its own directory, away from the stable leg's executables,
  and keeps each compiler's dependencies warm. Nothing prunes an old
  one: the stable and nightly legs run side by side in one tree, and
  `cargo clean` removes it.

The first nextest run `measured` starts in a run cleans the workspace
(`cargo llvm-cov clean --workspace`, #2061) through `belt/once.py`,
under an exclusive lock on its marker, a directory in the run's
directory: a second one in the same run keeps the first one's work, and
one starting beside the first waits for the clean to finish. Each pgrx
major runs the same clean in its own directory before `pgrx test`. The
leg reads profiles only beside that marker: no profile, or none from
this run, is red by name, naming `cargo nextest run` and the `measured`
prefix (#1666). Before any clean, every such run (and each pgrx major's
run) claims the build directory for its run with `coverage_owner.py`:
the directory is the checkout's and the run a process's, so a second run
measuring in the same checkout while the first is live is refused by
name instead of cleaning and reading the first one's directory (#2062).
The claim makes the directory before cargo first builds there, and cargo
writes `CACHEDIR.TAG` only into a directory it creates and refuses to
clean one without it, so the claim writes cargo's tag (#2070). The clean
runs through `coverage_owner.clean`, red by name when cargo did not
clean: cargo-llvm-cov reports a failed `cargo clean` as a warning and
exits 0, and the skipped clean put edtf's 2.0.0 release at 72% against
its 90% floor. The clean would remove the workspace's incremental data
as well, from which its crates are rebuilt in seconds (#3477), and
cargo-llvm-cov 0.9.4 has no flag that keeps it: `coverage_owner.clean`
renames each profile directory's `incremental` to `incremental.kept` for
the length of the clean. Rejected there: removing the workspace's files
by name in the belt, since the names are cargo-llvm-cov's to know (each
target's as well as each package's, in both of cargo's directory
layouts). A pgrx extension the command builds leaves the report by
path (`--ignore-filename-regex` over the extension's directory): its
functions run in the Postgres backend and `test:pgrx` measures them.
COVERAGE_EXCLUDE is removed: the command says what it leaves out, and
the variable set is refused by name in both Rust legs. A
CARGO_TARGET_DIR, RUSTC_WRAPPER or LLVM_PROFILE_FILE already set in a
nextest run's environment is refused by `measured` by name, before
anything runs. The `rust-branches` leg keeps a build and a command of
its own: an instrumented nightly build cannot share the stable run.
Rejected, so they are not re-proposed: adding `--all-features` to the
belt's command (#1623), sharing `target/` with the plain build, a
per-repository coverage-command variable (#1357), keeping the belt's own
command where `test` does not use `measured`, reading the report
whatever the suite's exit status, and a front for `cargo` on PATH
(measured and withdrawn on #1667).

**A doc-test run is not measured** (#3145). `measured` once
instrumented every cargo the command started, a doc-test run included,
and no report can read what one leaves: rustdoc builds its binaries and
keeps none. Measured 2026-12-24 on macOS arm64, rustc 1.100.1,
cargo-llvm-cov 0.9.4, on one crate with a unit test, an integration test
(`tests/it.rs`) and a doc test that is the only caller of `doc_only`,
each run in a fresh directory under `measured`'s environment:

| Run | Profiles | `cargo llvm-cov report --lcov` | `doc_only`'s line |
|---|---|---|---|
| `cargo test --doc` | 2 | exit 1, `not found object files` | none |
| `cargo test --lib`, then `--doc` | 3 | exit 0 | 0 hits |
| `cargo test --test it`, then `--doc` | 3 | exit 0 | 1 hit |
| `cargo test` | 4 | exit 0 | 1 hit |
| `cargo test --doc`, no coverage environment | 0 | not run | none |

On macOS a doc-test binary's profiles count only where another binary in
the directory links the same build of the library, and on Linux the same
run writes none (the gate rows of monumental-archive/iiif-server#387).
So a line only a doc test runs counts as not run, on every platform.
`cargo llvm-cov test --doctests` would measure it, and needs a nightly:
rustdoc on stable refuses `--persist-doctests`. Rejected, so they are
not re-proposed: `test:doc` without `measured`, which loses the shard
refusal (#3094); an exception for `--doc` alone, which leaves plain
`cargo test` instrumenting its doc tests; and a rust leg that also asks
for an object file, which leaves the run instrumented for nothing.

**cargo-nextest, the Rust test runner** (#2666). `cargo test` runs a
workspace's test binaries one after another, so only one binary's tests
run in parallel at a time, and it has no way to run a share of the
tests: a Rust test task could not be sharded. nextest runs every test
in a process of its own, from one pool across every binary; it lists
what a run selects (`cargo nextest list --message-format json`),
selects tests by exact filterset (`binary_id(=<b>) & test(=<t>)`), which
the belt's adapter deals each shard by measured time (#2664) as the
`default-filter` of a profile (#3303), and writes a JUnit report from
that profile. Measured 2026-12-07 on edtf's
suite (`--workspace --locked --all-features --exclude edtf-postgres`),
warm build, 4 test threads, the gate runner's core count:

| Run | Time | Tests |
|---|---|---|
| `cargo test` (doctests included) | 25 s | 453 |
| `cargo nextest run -j 4` | 9 s | 443 |
| `cargo test --doc` | 3 s | 10 |

Coverage through `measured`'s `cargo llvm-cov show-env` environment was
identical that day: `cargo test`, and nextest plus the doctests, both
gave 97.95% of lines, 98.60% of functions and 99.25% of regions. The
nextest run alone is what is measured since #3145.

A platform's tests are built once for every task split across runners
(#3384), and for every task whose file carries `# gate: platform-build`
(#4014). nextest packs a build (`cargo nextest archive`) and runs from one
(`--archive-file`), so the plan gives each platform one build row, and each
shard runs the share the belt deals it from that build and compiles nothing.
nextest takes none of cargo's own options beside an archive, so the belt
writes the ones the build was made with beside it, and every value set on the
command (`measured env RUSTFLAGS=…`), and refuses a task whose command has
others: such tasks choose their tests by `-E`. The values are compared whole,
with no list of the names cargo reads, since a build script can read any.
Probed, nextest
0.9.154 on a workspace of two test binaries and a program one of them
starts: with the target directory moved away, a run from the archive started
that program and compiled nothing. nextest unpacks into a temporary directory
by default, and a test that starts its package's own program by
`env!("CARGO_BIN_EXE_<name>")` then finds none: that path is the one the
build was made at. So the belt has it unpacked there (`--extract-to`),
which nextest can do only for a target directory named `target`. The build
is `cargo nextest archive` under the measurement's own environment, not
`cargo llvm-cov nextest-archive`: cargo-llvm-cov 0.9.4 says a build
command of its own may not work under `show-env`, and that environment is
how the belt measures every other nextest run.

Its one gap is doctests, which nextest does not run. A Rust repository
runs `measured cargo test --doc`, with its suite's arguments, as a task
of its own, `test:doc`, a dependency of `test`, so it gets its own gate
row (#2160). It runs through `measured` for the refusal of a sharded run
(#3094), and measures no Rust (#3145). Enforcement is nextest's defaults
with no retries: a flaky test stays red. A mutant's run is given one
thing more (#3249, #3898), the order of its tests, in a file handed as
`--tool-config-file=belt:<file>`, which nextest reads below the
repository's own `.config/nextest.toml` (the cargo-mutants entry below
has the figures). A test's place is an override's `priority`, from 100,
started first, to -100. Two overrides may name one test, and the earlier
in the file decides: given -5 and then 100, it starts last (probed,
nextest 0.9.154). Not in the aqua registry (mise:
"no aqua-registry found for nextest-rs/nextest"), and its release tags
carry the `cargo-nextest-` prefix, so it is pinned through `github:`
with `version_prefix`, where Renovate reads the prefix (#2491).
Rejected, so they are not re-proposed: deleting the adapter instead of
pinning the tool, which keeps Rust suites at half speed and unshardable;
a `cargo test` adapter that shards by test name, which libtest's
substring filters, `--exact` per binary and names repeated across
binaries make a re-implementation of nextest's listing; and retries.

**gobco, the Go branch figure, chosen against gocoverageplus** (#1546,
under #1336's property 2, "takes every decision both ways"). Go's own
`go test -cover` counts statements, and an `if` with no `else` has no
block for the path not taken, so a statement figure cannot see it; the
request for branch coverage in Go (golang/go#28888) was closed in 2019.
Calling Go's block coverage a branch figure was rejected for that
reason, and nothing was adopted on reputation: gobco's last release,
v1.3.4 (2024-03-08), predates three Go releases.

*Two candidates, measured on stele* (`1d775be`, Go 1.27.4, each built
from source by that Go, the real toolchain first on PATH, one package
at a time with one worker, 2026-11-19, load 15–19 on the Mac). A planted
module carried an untaken `else`, an `if` whose false path no test
takes, and an `a && b` that is true once and false only through `a`;
statement coverage read it as 90.0% and saw one of the three.

| | gobco v1.3.4 (default mode) | gocoverageplus v1.2.0 |
| --- | --- | --- |
| Planted untaken `else` | reported | not reported |
| Planted `if` false path | reported | not reported |
| Planted half-taken `a && b` | reported (`"b"` true, never false) | not reported: 3/3 branches, 100% |
| Every stele package | 46 of 46 clean | crashes on every profile: its `golang.org/x/tools` v0.26.0 fails on Go 1.27 (`package "encoding/base64" without types`), exit 1, no report |
| Figure | 10549/11602 conditions, 90.92% (each package's own tests) | none |
| What counts as a branch | each condition: every `if`, `for` and `switch` case condition and every operand of `&&` and `\|\|`, each needing both outcomes | one per `if` line, covered once the line runs: block coverage relabelled |
| Wall-clock | 1225 s against `go test`'s 199 s, per package in series: 6.15 times | 1–2 s before the crash; it reads an existing profile and runs no tests |
| Tree | untouched: it instruments a copy under `$TMPDIR` | untouched |
| `go test`'s result | unchanged on all 46 (exit 0 both ways) | n/a |

`-branch` mode was measured too and refused: it missed the planted
`a && b` (4/6), the very gap the issue named.

*What the leg does for gobco* (`belt coverage-go-branches`, held by
stub rows in `tests/test_coverage_go_branches.py`; no row runs gobco). A
command of its own rather than a selector of `coverage-measure.sh`: the
gate's tool derivation (#1410) reads every call in a script a gate task
runs, and `coverage:check` runs that one, so a gobco call there would
record the gate as calling a tool it never runs. #2884 removed that
derivation, and since #3460 a task names the environment whose tools it
starts, so nothing reads what its shell calls.

- **One package per call.** v1.3.4 panics on more than one ("checking
  multiple packages doesn't work yet"), so the leg loops `go list ./...`
  and sums the counts. A package that fails under gobco is red by name,
  as is one that prints no count, and 0 of 0 overall is refused, never
  floored.
- **The real Go directory first on PATH**, and the leg refuses to run if
  `go` resolves elsewhere. gobco copies the module, its `mise.toml` with
  it, into a temporary directory and runs `go test` there; through mise's
  `go` shim the copy's config is untrusted and every run died "go test .:
  exit status 1" (measured). gobco's binary, never its shim, as gomu's.
- **A build Go older than the running Go is refused.** gobco parses with
  the go/parser it was built with; the belt builds it with the
  repository's own go, and a stale binary or a cache restored across a
  Go bump is red by name, as gomu's is.
- **Stated limits.** Only a package's own tests count: there is no
  `-coverpkg`, so a condition exercised only by a neighbouring package's
  tests reads untaken (the `go` leg measures with `-coverpkg=./...`). A
  package with no tests counts all its conditions untaken. `select` is
  not covered (gobco's README).

*Where it runs.* Item 2's rule, from the measured cost: 6.15 times
`go test` is far over the fifth of `coverage:check` the gate allows, so
the figure is held by `audit:coverage-go-branches` in the deep tests
(`repo-deep-tests.yml`), beside the Rust branch floor, and never in the
gate.
Its floor is a second line of `.coverage-floor`, `go-branches
<percent>`, derived by `coverage:adopt` under the same law and band as
`rust-branches` and carried through by the release path. Chosen by the
owner, 2026-11-19. The runner's whole-module wall-clock comes from the
first dispatched audit after the pin.

*Pin.* `go:github.com/rillig/gobco` at v1.3.4, lazy, so only what starts
it builds it (#3611), after the repository's own go pin. The
module is verified by Go's checksum database,
`h1:4weHt9u2CyTOnEJ/7z6fAcHZvJHy1pNXm8danDh3TA8=`. BSD-2-Clause. One
maintainer, recorded as the risk it is. **Reopen** when a Go release
ships syntax gobco cannot parse, when gobco gains multi-package runs (the
loop goes), or when Go gains branch coverage of its own (the leg becomes
a flag on the `go` leg and the line folds into the main floor).

**eslint, typescript-eslint and knip stay repo-side** — not a rejection,
a placement. A flat eslint config is a JS module that imports its plugins
from the repo's own `node_modules`, and typescript-eslint's type-aware
rules need the repo's TypeScript program; no central pin can supply
either, and eslint's peerDependency contract would make a canon bump a
simultaneous breaking change to every JS repo. So the binaries, the
config and the plugins are the repo's. The eslint *task* is the repo's
too: a `lint:eslint` and `fix:eslint` it writes, which the gate and
`fix` collect by name like any `lint:*` and `fix:*`, and which follow
the belt's task rules (#2496 for a fixer). The knip task is the belt's
(#466). Biome and eslint are complements, not rivals:
biome does have type-aware rules since v2 (the `types` and `project`
domains, behind its Scanner), but far fewer than typescript-eslint, and
none of eslint's plugin ecosystem. Those rules read the installed
dependencies and are wrong without them, so where a `package.json` is
tracked `lint:biome`, which runs in the gate before an install, skips the
two domains, and `lint:biome-types` judges them after one (#3550, #3610).
Configure both, switch the overlaps off on one side. *Reopen:* nothing pending.

**prettier** — skipped, and recorded because its absence is otherwise
conspicuous. npm-only in the registry (`npm:prettier`, no aqua package),
so it would record version-only in the lock and re-admit the npm backend
one line after markdownlint-cli2 is retired for exactly that. It also
only formats, so it would need a linter beside it in any case, and biome
exists to replace it. The one real gap it would have filled: nothing on
the belt formats YAML — yamllint checks and does not rewrite, and
`fix:yaml` moves a header comment and nothing else. *Reopen:*
an aqua-backed prettier, or YAML formatting becoming worth the backend.

**Renovate `customManagers`: preset and repo arrays concatenate, never
replace** (#314). The open question that issue punted — whether a repo
defining its own `customManagers` while extending `default.json` would
silently drop the preset's lefthook and preset-ref managers — is
settled by Renovate's documented merge semantics: `customManagers` is a
*mergeable* list option, so values "will be added to any existing
object or array that existed with the same name". A repo's array
supplements the preset's; nothing is dropped. The signer-pin manager
this verdict originally governed is now **deleted along with its file**
(#316 finding 2): the manager's URL package name (`git-refs` needs one)
could not match the first-party group's `monumental-archive/**` glob,
so every signer bump split into two branches neither of which could go
green — the canon now states the trusted signer only in its `uses:`
lines, like every consumer, and `verify-release.yml` derives the
verdict identity from them. The merge-semantics fact stands for any
future custom manager. *Reopen:* a value that genuinely cannot live in
a natively-managed representation.

**yamllint, full inventory, the tree conforming to the tool** (#403).
Stood up greenfield from the tool's own documentation — every rule in
the inventory enabled, preset warnings raised to error, and the gate
runs `--strict` so a warning could not hide regardless. The starting
tree measured 642 findings and every one was conformed away rather than
configured away: `---`/`...` document markers on all 52 bare files,
`on:` → `"on":` (it *is* a boolean; the quoted key is better YAML, not
appeasement), bare triggers → `{}` (an honest empty mapping where
`empty-values` rightly forbids null), 54 flow sequences and 5 flow
mappings rewritten to block style, redundant quotes dropped, and every
over-length line rewrapped by hand.

The exceptions were adjudicated one by one against a zero-exceptions
default, and three survive, each with a reason about the rule or a
measured external constraint:

- **`key-ordering` disabled** — alphabetical keys destroy semantic
  order (`on`/`permissions`/`jobs`). The same ruling as taplo's
  `reorder_keys` and biome's `useSortedKeys`. *Reopen:* never; this is
  a category call.
- **`indentation.check-multi-line-strings: false`** — it applies YAML
  indentation rules to the bash inside `run:` blocks. The reason is
  about reach, which normally means the layout is wrong, so it carries
  a filed retirement trigger: #398 turns it on once the shell leaves
  `run:` blocks.
- **`comments.min-spaces-from-content: 1`, not the default 2** —
  arbitre writes exactly one space before its version comment and is
  not configurable; measured on the tree, a belt-internal conflict.
  *Reopen:* arbitre growing a spacing option.
- **`line-length: max: 130` is derived, not chosen** — the mandatory
  pin format (`uses: <path>@<40-char-sha> # vX.Y.Z`, enforced by
  `lint:actions`) produces unbreakable lines measured at up to 127
  characters, and the trailing comment defeats both
  `allow-non-breakable-*` exemptions. Sprinkling ~150 `disable-line`
  directives was rejected as policy-as-confetti. 130 is the tightest
  cap the mandatory format admits; per-language columns tighter than
  this belong to `.editorconfig`, which can express per-type caps.

Two consequences worth recording. First, the `brackets` rule's
flow-to-block rewrite broke `lint:release-phases`, whose awk parser
read only flow-style `needs:` lists — the parser learned block
sequences rather than the tree keeping flow style, because the org
conforms to the tool, not the tool to a parser. (The lint now reads
the graph through yq, where every `needs:` form is one, #2191.)
Second, yamllint lints its own config, which therefore also carries
`---`/`...`.

`lint:yaml` passes `-c mise/yamllint.yaml` from the belt's tree, so the
config is DELIVERED and no repo tracks one (#455). The delivery is what
keeps the ruff/biome/golangci trap shut rather than an assertion: with
no config yamllint falls back silently to its `default` preset, a
fraction of the org policy, on a green gate — but `-c` beats discovery,
so that fallback is unreachable and the belt asserts nothing. yamllint
ships no writer, so its findings are hand edits (prettier's verdict
records the YAML formatting gap). The belt adds one check yamllint
lacks, and `fix:yaml` writes it: a file opens with `---`, its header
comment below, because mise's readers of workflow files refuse a
comment above the document start (#3464). pipx-only — no aqua package
exists (404 in the registry; pure Python, no binary releases) — making
it the second `pipx:` exception after reuse, riding checksummed uv under
the same `UV_*` floor environment, pinned in `[tools]` before first
install so the lock entry is never bare.

`lint:shell` delivers `mise/shellcheckrc` and refuses a repo-local
`.shellcheckrc` — the same trap in a **fifth** costume, and the one that
survived longest because it is invisible from any repo that happens to
carry the file (#696). shellcheck's defaults leave all eleven optional
checks off, and the settings used to be discovered by walking up from
each script, so the canon was strict and every consumer was not:
measured 2026-08-21 in release-lab, an unbraced `$x` was silent at exit
0 without the file and SC2250 at exit 1 with it, on the same belt and
the same tree. Three mechanics decided the shape, each measured on
shellcheck 0.11.0. `--rcfile` beats discovery, so a repo copy could not
win — it could only be a file someone believed in; `--norc` beats
`--rcfile` in either order, so `lint:actions` names the file to arbitre
(`--shellcheck-rcfile`), which otherwise passes `--norc`; and an unreadable
`--rcfile` is a warning at **exit 0**, so the task asserts the file
before linting rather than letting a belt that never arrived read as a
clean run. `severity=` is not an rc directive at all — the floor stays
shellcheck's default `style`, which is already the lowest — and
`--check-sourced` is left off with its reason recorded in the file:
every tracked script is linted directly, so it duplicates findings
rather than adding any.

Ten of the eleven optional checks are on. check-set-e-suppressed
(SC2310) is held off in the delivered level, once (#1997): it reports
each call of a function in an `if`, `!`, `&&` or `||`, because bash
suspends `set -e` inside a function called that way, and the belt
records a red and carries on exactly so. It stood suppressed at all 31
of its sites. Measured on shellcheck 0.11.0 with the delivered rcfile,
it cannot do the job those directives credited it with: it reports
the call and never reads the callee, so a function whose
`base64 -d` is unchecked and one that checks every step get the same
words; it is silent in any file that does not itself `set -e`, which
is every sourced library (`mise/pgrx-env.sh`, until #2191, called
functions in conditions some 25 times, unseen); and bash has no conforming form
for record-and-carry-on — a `try "$@"` helper hides the call and
leaves `set -e` off inside, and `( set -e; f )` restores it and loses
every variable the callee sets for its caller. It fired at the two
real defects behind its sites (`publish_yml_is_entry`'s unchecked
decode, `belt-current.sh`'s unchecked `sort -V`) in the same words as
the 29 careful ones, and caught neither.

The rule this leaves in `mise/shellcheckrc`: a check leaves that file
only when it is measured wrong as a class — it cannot separate its
true findings from its false ones, and every site suppresses it — and
the entry carries that measurement; a check wrong at one site is
fixed by rewriting the site. Since #2365 there is no site directive at
all: shellcheck is silent about one that suppresses nothing, so
`lint:shell` and `lint:shell-embedded` red every `disable=` directive,
and `source=` and `shell=` stay legal. The law SC2310 stood in for, and
that no linter reads: **a function whose status is read checks each
of its own steps and returns a status for each failure**, because
bash suspends `set -e` inside it. Tests are what reach that property —
`tests/unit/test_repo_baseline.py` serves a publish.yml that does not
decode — not a directive at the call.

**editorconfig-checker, and the `.editorconfig` it lands with** (#403).
The point of doing it second: the file is the org's first *written*
indentation rule — until now 2-space was practice plus two tool
settings, a gap this doc recorded under biome. Per-type sections defer
to the formatter that owns each language (ruff/rustfmt 4, gofmt tab,
Makefiles and git-written config files tab), and the per-type
`max_line_length` caps live here because yamllint's single global knob
could not express them. biome reads the file natively
(`useEditorconfig` defaults to true in 2.x); shfmt deliberately does
NOT — any shfmt flag disables its editorconfig reading and `-s`
(simplify) has no editorconfig key, so `lint:shell` keeps its flags
authoritative and `.editorconfig` states the same facts for editors;
drift between the two cannot land silently because both are enforced in
the gate.

One check is off, with the reason about the check:
`-disable-indent-size`. ec's indent test is "leading spaces are a
multiple of N" and cannot know continuation alignment — measured at
standup, 73 of 76 findings were ec disagreeing with ruff-formatted
Python, shfmt-formatted shell, rumdl-clean markdown continuations and
yamllint-clean YAML. Indent *size* is enforced per language by its
owner; ec keeps the checks nothing else covers (indent_style, charset,
end_of_line, insert_final_newline, trim_trailing_whitespace,
max_line_length). The three real findings it did surface were
conformed: two `gh issue create --body` one-liners over 130 columns
(now variable builds) and the gitconfig fixture, which is *correctly*
tab-indented because git itself writes tabs — declared as such rather
than reformatted, on the fixture-is-not-evidence rule. "Indent SIZE is
enforced per language by its owner" turned out to cover indent STYLE
too: `[*.go]` is `indent_style = unset`, because ec's line-based check
cannot distinguish code indentation from bytes inside Go raw string
literals and reds space-indented test fixtures gofumpt must leave
verbatim — measured on stele, the org's first Go consumer, invisible
from the canon which tracks no Go. The line-length deferral was later
completed for the one uncovered format: `[*.sh]` carries
`max_line_length = 130`, matching the cap embedded shell already gets
through yamllint — a standalone script held to a looser bar than the
same code in a `run:` block would be incoherent (35 lines conformed;
markdown and Python need no row, rumdl and ruff cap them). *Reopen:*
ec growing a formatter-aware indent check.

**gitleaks, and why two secret scanners is a split rather than a
duplicate** (#403). The issue's one demand for this item was to state
the overlap with `trivy --scanners secret` explicitly, so: trivy's
secret scanner guards **artifacts** — the Dockerfile context in
`lint:trivy` and published image layers in the release path — at the
surface those artifacts present; gitleaks guards **source at commit
depth** via `gitleaks git`, which reads `git log -p`, so a secret
committed and then deleted — invisible to every tip-of-tree scanner,
still live to anyone who clones — is found. Neither reaches the
other's blind spot; retiring either would open one.

Standup rulings. `git` mode over `dir` mode: history scanning is
tracked-only by construction, so the lefthook-cache walker rule is
satisfied without a file list, and the scan is deterministic over the
commit set (353 commits, 1.9 MB, ~1 s, zero findings at adoption).
`--redact` because a public CI log printing the matched secret would
itself be the disclosure. **No config file, by design**: gitleaks'
default ruleset is its maximum, the exact opposite of the ruff/biome
weak-default trap, so `lint:gitleaks` requires no config and an
unexplained `.gitleaks.toml` appearing in a repo is itself a review
finding — the file exists only when a real finding demanded a written
allowlist. A red is a rotation first, then a fingerprint in
`.gitleaksignore` naming the rotation: the secret is in history, so
tip edits fix nothing. *Reopen:* nothing pending.

**hadolint at `--failure-threshold style`, one Dockerfile, guarded
everywhere else** (#403). The canon tracks exactly one Dockerfile
(`docker/pgrx-artifact.Dockerfile`) and it was clean at the maximum
threshold on the adoption run — so unlike yamllint this standup
conformed nothing, it raised the bar for whatever comes. The threshold
is the ruling: hadolint's default (`info`) exits clean on style
findings, the same silent-sitting-warning class biome's
`--error-on-warnings` exists to prevent. RUN lines get shellcheck
through hadolint itself — the mirror-the-solver rule, not a second
extraction. No `.hadolint.yaml`, same shape as gitleaks: the default
rule set is the maximum, a config only weakens (ignores) or adds label
schema, and an unexplained one is a review finding. Nor is a
`# hadolint ignore=` comment honoured: `--disable-ignore-pragma`
(#2415), and trivy, beside it, is passed `--ignorefile ""` so a
`.trivyignore` is not read; the canon's one entry, DS-0026 on its
`FROM scratch` artifact image, became `HEALTHCHECK NONE`. The trivy
overlap is a split, stated: trivy's misconfig scanner runs the AVD policy
family (root user, exposed ports classes); hadolint runs the DL
best-practice family plus shell analysis inside RUN — they barely
intersect, and each catches classes the other has no rule for.
*Reopen:* a label-schema convention (`--require-label`), if the org
ever standardises OCI image labels beyond what the release path
already stamps.

**cargo-machete, static in the gate, metadata mode kept out of it**
(#403). Every Cargo.toml dependency must be imported somewhere or carry
a written `[package.metadata.cargo-machete] ignored` entry beside the
dependency it excuses — the written-exception culture, never a
task-level skip. Two rulings. First, the gate runs WITHOUT
`--with-metadata`: that flag shells out to `cargo metadata
--all-features` and can rewrite Cargo.lock, and a gate must not mutate
the tree it judges — the imprecision cost is bounded exactly by those
written ignored entries. Second, the backend: not in the aqua registry
(404 at standup), but upstream publishes per-platform tarballs with
sha256s, so the `github:` backend delivers the upstream binary
lock-checksummed across all seven platforms — the closest-to-policy
path without aqua, and the belt's first use of it. Like biome and
golangci-lint this tool is **unprovable in the canon** (no Rust
tracked; `lint:machete` skips clean here) and is exercised first in a
consumer; only the task's file list is held here, by planted rows that
run the real tool (`tests/unit/test_machete.py`, #2008). *Reopen:* an
aqua-registry package appearing (move the pin), or machete growing a
no-write metadata mode (reconsider precision).

**cargo-semver-checks as `audit:semver`, and the recorded deviation
from #403's wording** (#403). The issue's close condition says every
tool gets a `lint:<tool>` task in the gate; this one cannot: the
baseline it checks against is whatever crates.io currently publishes,
fetched at run time, and "the gate is deterministic" is a
rule-that-must-not-be-broken — a red that can arrive with no local
change is a property of the feed, the exact class `audit:*` exists
for. So it rides the Monday cron, per repo, in `repo-public-api.yml`
(#1858; it rode `audit:deny`'s workflow until then). A red means the
public API diverged from the latest release beyond what the next
version number admits: fix the API or
bump the major — never both silently. Guarded to publishable crates
(`publish = false` has no registry baseline). Backend honesty: no aqua
package and, unlike machete, no upstream checksum assets either — the
`github:` backend locks a trust-on-first-use checksum, weaker than a
publisher-stated sum, recorded here rather than glossed. Needs
cargo+rustdoc at run time (repo-side toolchain, the `lint:deny`
shape). Unprovable in the canon — no Rust. *Reopen:* an aqua package
or upstream sha256 assets appearing; or the release path growing a
pre-tag semver leg so the break is caught at the version decision
rather than the Monday after.

**cargo-semver-checks in the gate, as `break:check`** (#1906). The
audit speaks after the merge; the declaration is made on the pull
request, so that is where it is held. The gate's lint leg measures
each pull request against `HEAD^1`, its merge commit's base, and an
undeclared break is red there. Measured 2026-11-21 on 0.51.0, network
off (`CARGO_NET_OFFLINE=true`):

- On edtf at ea076f6, `-p edtf-core --baseline-rev 'ea076f6^'`:
  `--release-type patch` exit 0 in 12 s, then `minor` exit 0 in 2 s.
  The baseline can be any commit, not only a tag.
- On a scratch crate at 0.3.0, each commit against its parent at
  `--release-type minor`: an added `pub fn` exits 0; a removed
  `pub fn` exits 100 ("semver requires new major version"); a removed
  feature exits 100. `--release-type major` exits 0 for all three. So
  the answer does not depend on the crate's version, and the tool
  measures breaks, not additions: exit 100 is a break, any exit but 0
  and 100 is "could not be measured", never a pass.
- With the default target directory, inside the tree, the second run
  fails: "package `zx` is ambiguous", naming the tool's own baseline
  clone under `target/semver-checks/`. With `CARGO_TARGET_DIR` outside
  the tree it does not, so the task sets one.
- edtf's audit job (run 44916195524): the four ordinary library crates
  took 31 s in total; `edtf-postgres` about 2.5 minutes per Postgres
  major. A pgrx crate's Rust API is therefore not built in the gate:
  its contract is the features it is built with and its tracked
  `schema.snapshot.sql`, both read from files.

**mutmut as `audit:mutants`' Python leg** (#1354, under #1336's
testing standard; the shape is cargo-mutants', below). The measure is
no unexplained surviving mutant, never a score. Measured 2026-11-18:
mutmut 3.8.1 (PyPI, `py3-none-any`) installs on the `pipx:` route under
the belt's `python` pin. Its tool venv's `pyvenv.cfg` names mise's
3.15.2 as `home`, so the hidden-Python trap does not bite. libcst,
setproctitle and coverage arrive as cp315 wheels; pyyaml 6.0.3 has no
cp315 wheel and builds its pure-Python fallback from the sdist, with no
compiler. Install took 123 s on an M1 Pro. Pinned `lazy`, like
cargo-mutants, so only `repo-mutants.yml`'s `mutants-python` job
installs it. cosmic-ray, the issue's fallback, was not needed.

Read from mutmut's own source, since no mutation run happens on a
laptop (owner's ruling; the first real run is the canon's, on a
runner):

- **Exclusion at the site.** `# pragma: no mutate` (line), `block`,
  and `start`/`end` regions. mutmut reads only the first word after
  `no mutate`, so the leg requires the reason after ` -- ` in the
  same comment (`end` needs none). The config's `do_not_mutate`,
  `do_not_mutate_patterns` and `only_mutate` entries each need a `#`
  line above them, and `mutate_only_covered_lines = true` is refused:
  it drops every untested line, with no reason anywhere.
- **What counts.** `mutmut results --all true` gives one status per
  mutant. killed, timeout, caught by type check and segfault count as
  killed. survived and "no tests" are survivors. suspicious, skipped,
  not checked and interrupted were never judged, and are red. The
  excluded count is SITES (reasoned pragmas and list entries): mutmut
  never generates an excluded mutant, so there is no mutant to count.
- **Where a survivor is.** `mutmut show` diffs the mutated function
  on its own, so its hunk counts lines from the function's `def`. The
  leg finds the file line from the `def` and the removed line.
- **No sharding.** 3.8.1 has no shard option, so the Python job is
  one job; a shard other than 0/1 is red.
- **Subprocess-run helpers (item 3), measured.** mutmut copies every
  file under its source paths into `mutants/`, and every mutated file
  starts by importing mutmut's trampoline. The canon's runs
  (self-mutants 44213905549) showed that a helper a test runs as a
  child `python3 mise/x.py` then died with "No module named 'mutmut'"
  on the unmutated baseline: the belt's Python has no mutmut. 53 of
  the canon's 56 non-test helpers are run that way. The leg therefore
  writes a start-up hook (`mutants_python.py hook`, owner's ruling on
  item 3): a temporary `sitecustomize` on `PYTHONPATH` that APPENDS
  mutmut's own site directory, derived from the installed tool, the
  way the coverage leg reaches its children, so a child no longer
  dies. What a child can do under a mutant was measured on #1673
  (mutmut 3.8.1, `answer(n): return n + 1`, mutant `n - 1`): a child
  that IMPORTS the helper's module runs the mutant (prints 0); a
  child that runs it AS A SCRIPT prints the original (2), since
  mutmut runs a mutant only when the function's `__module__` equals
  the module in the mutant's name, and a script's functions are in
  `__main__`. mutmut also chooses a mutant's tests from calls
  recorded in the test process, so a function reached only in a
  child comes out "no tests" either way. That is debt, not a judged
  mutant: a helper's logic is tested in-process (CONTRIBUTING.md),
  `lint:in-process` holds it per function, and the functions not yet
  reached are listed in `security/helper-import-debt.txt`, 164 of 697
  when the law landed. Rewriting the child's mutant name and writing
  its statistics back were rejected there: both reach into mutmut's
  internals. The law was removed on #1790 once cosmic-ray judged
  child-reached functions.
- **A child's configuration (#1542), measured.** In the statistics
  pass every mutated function reads mutmut's configuration, which
  mutmut loads lazily from the CURRENT directory; a child a test
  started in a scratch directory found none and died with "Could not
  figure out where the code to mutate is" (self-mutants
  44298570855). The hook therefore also carries the directory the
  leg runs `mutmut run` in, and under a mutant (`MUTANT_UNDER_TEST`
  set) loads the configuration there through mutmut's own
  `config()`, then changes back; a hook that cannot load it fails
  the child by name. Cost, measured on mutmut 3.8.1 with Python
  3.15.2 (macOS, 60 starts each, median): a bare child `python3`
  starts in 30 ms without the load and 75 ms with it, almost all of
  it the import of mutmut's package, which a child running mutated
  code pays anyway. Every Python child of the statistics pass pays
  it once.

*Superseded* by the cosmic-ray verdict below (#1771): no run of mutmut
ever judged the canon.

**mutmut refused for flat scripts; cosmic-ray as `audit:mutants`'
Python leg** (#1771, overruling #1354's "do not switch tools for it",
which was written before any run got past its baseline). The measure
is still no unexplained surviving mutant, never a score.

Why mutmut cannot judge the canon, measured 2026-11-20 on mutmut 3.8.1
and Python 3.15.2. Nine dispatched `self-mutants` runs stopped before
one mutant ran. mutmut's generation step over an export of `44c38eee`
mutated 135 files into 25,370 mutants, each named from the file's
path (`mise.typed_std.x_urlopen__mutmut_1`), while the canon's tests
import the same file as `typed_std`. mutmut runs a mutant only when the
two names are equal (`mutation/trampoline.py`), and its statistics key
on the same name; no tracked `.py` file imports a helper by a qualified
name. In a scratch project in four layouts, helpers in a named
directory imported flat (the canon's layout) stopped with "tests
recorded trampoline hits but none match any mutant key", 9 of 9 not
checked; the three other layouts judged. None of mutmut's 27
configuration keys names an import root: `.`, `src` and `source` are
hard-coded (`utils/file_utils.py`). So every adopter whose code is
flat scripts in a named directory gets "nothing judged": the stranger
test fails.

cosmic-ray 8.9.0 mutates the tracked file in place, one mutant at a
time, and runs the repository's own tests against it: no copy of the
tree, no rewritten imports, nothing a child process must be handed.
Measured 2026-11-20 on Python 3.15.2:

- **The pin.** `pipx:cosmic-ray` at 8.9.0, exact and `lazy`, on the
  route mutmut used. It installs from PyPI into a venv on the belt's
  Python (`pyvenv.cfg` `home` is the pin's 3.15.2, so the
  hidden-Python trap does not bite): 28 distributions, cosmic-ray and
  27 dependencies, one (`yattag`) built from its sdist with no
  compiler. Only `repo-mutants.yml`'s Python jobs install it.
- **What it reaches.** The whole canon is 16,892 mutants in 77 helper
  files. The stock operators put at least one mutant in 727 of the
  816 functions and methods (mutmut: 787); strings, return values and
  calls would need operators of our own, a plugin package and the
  owner's decision.
- **The canon's shape.** A scratch project with flat helpers in a
  named directory, one function reached only through a child script
  started with `-S` and its own `PYTHONPATH`: baseline green first
  time, 34 mutants, all judged, the child-only function's mutants
  killed. Two canon helpers against their own test files:
  `belt/squash_message.py` 52 mutants, 47 killed, 5 survived, 24 s;
  a helper since deleted (#2235) 577, 429 killed, 148 survived,
  139 s. The tree was clean after both. The leg itself reproduced the
  first on the Mac, judging each mutant against the test files
  coverage shows reaching its line: 52, 47, 5, in 80 s.
- **The bytecode trap.** The first scratch run reported 13 survivors,
  9 of them wrong: a mutant the same size as the last, written in the
  same second, is served from the cached `.pyc` (Python checks the
  source's size and its mtime in seconds). The leg removes the
  module's own cached bytecode before and after each mutant; with it,
  4 survivors, each real.
- **Continuation lines.** Coverage reports a statement at its first
  line, so a mutant on the second line of a call read as a line no
  test executes (12 of `squash_message.py`'s 52). The leg judges a
  mutant by the statement that holds its first line.
- **Exclusion at the site.** `# pragma: no mutate -- <reason>` on the
  mutant's first line, read by the leg's tokenizer, never by
  `cr-filter-pragma`, which matches the raw line, strings included.
  Only the line form exists.
- **`excluded-modules`** is Python's `glob.glob(…, recursive=True)`,
  whose `**` skips dot-directories: `**/test_*.py` left the seven
  `.github/rekor-monitor` test and property files in the list. A
  mutant in a file `tests` matches is red by name.
- **Cost and shards.** Every helper's same-named test file, timed alone
  and weighed by its mutants: at most 24.4 core-hours on an M1. Of
  2,789 mutants measured against 29 of 133 test files, 64% are reached
  by one file, 30% by two or three, 4% by none. So the leg runs only
  the files that reach a mutant's line, fastest first, each limited to
  three times its planned time; one plan job lists and measures, and
  the shards judge.
- **Shard count and timeout** (#1530). The first whole run,
  self-mutants 44809148364 on `aff69e8b`, judged 17,079 mutants in
  16 shards at the 360-minute measuring timeout: the slowest shard
  took 171m45s, the fastest 103m44s, and each shard's fixed cost is
  under 3 minutes, so time scales with mutants per shard. 47 shards
  would put the slowest at about 58.5 minutes; 48 is chosen for
  margin, as the spread widens at a finer split, and the timeout is
  180 minutes, about three times the slowest, rounded up. The
  owner's word, 2026-11-21.

Rejected: reshaping the helpers into a package for mutmut (419 import
lines in 245 files, and it would still copy the tree); carrying mutmut
to children (#1758, which never reaches the naming stop); poodle 1.4.0
(it copies the source folder); `cosmic-ray exec` with one whole-suite
command (16,892 suite runs); "a helper's own test file" as the rule (a
naming rule, and 1,403 mutants sit in helpers with none).

*Reopen:* a cosmic-ray release that stops mutating in place, or a tool
that judges flat scripts with sharding of its own.

*Superseded* by the verdict below (#2177): the belt is a package, so
mutmut judges it.

**pytest as Python's test runner; mutmut over the belt package**
(#2177, overruling the "stdlib only (#364)" rule, which cited a bash
standup that never weighed a Python test framework). The belt's Python
is one package, `belt/`, run one way,
`python -I <tree> <command>`, which a repository spells `mise run belt
-- <command>` (#2189, #3459), every command's arguments read by
argparse. Its tests are one root, `tests/`, run in process by pytest
under the belt's `mise/pytest.toml` (`-c`, maximum strictness, every
warning an error but one, pytest's own, named below). Belt logic is
tested in process, and only there: mutmut does not follow children
(#2177's probe: a helper reached only through a child left all 27 of
its mutants `no tests`; called in process, 27 of 29 were killed and
the 2 survivors were a real gap). A
test starts a process to test what is not belt Python (git, stele, a
shell body, a tool); when that process starts `belt <command>`, it runs
the repository's tracked belt under the belt's Python, unseen by coverage
and mutation, and that command's code is tested in process too
(#2199).

- **The environment.** pytest 9.2.0, pytest-xdist 3.8.0, coverage
  7.17.4, Hypothesis 6.170.17 and mutmut 3.8.1, one environment, every
  package exact: mutmut and the properties run pytest in their own
  process, and pytest imports Hypothesis. A uv project in the belt
  since #2498 (the amendment below).
- **Coverage.** `measured` rewrites a `pytest …` command to run under
  coverage from that environment; any other command measures no Python.
  `pytest …` is a run's one spelling (#3094). The start-up hook that
  carried coverage into children is gone with the children.
- **Arguments.** Every pytest run the belt makes carries one list
  (`belt/pytest_run.py`, #2401): `-c` the belt's `pytest.toml`,
  `--rootdir` the working directory, `-o pythonpath=` the tree the
  belt package sits in. `measured` adds it after the command's own
  options, floor or none, so a repository's `test` names only its own
  arguments and its test files import the belt's typed `fixture`.
  mutmut's runs take the config alone, through `PYTEST_ADDOPTS`, and
  nothing on their path (#2706): pytest's `pythonpath` goes to the
  head, ahead of `mutants/`, and in the canon would let every mutant
  live.
- **Mutation.** mutmut mutates a copy of `belt/` (`setup.cfg`'s
  `[mutmut]`), keeps its own map of which tests reach each function
  from one whole-suite run, and judges each mutant by those alone, so the
  per-file map cosmic-ray needed is gone too. A mutant no test reaches
  in process (`no tests`) is red by name. Since #2706 mutmut is given
  the suite it is designed for, and reads the repository's own
  configuration, by its three routes (mutmut 3.10.0, its README).
  First, its `[mutmut]` section names the unit suite,
  `pytest_add_cli_args_test_selection = tests/unit/`, whose rows import
  the package and call it, and `also_copy`, the tracked top-level paths
  those rows read beside it (`.github/`, `docker/`, `mise/`,
  `release/`, `security/`, `settings/`, `slsa/`); the repository rows
  under `tests/repo/` are copied and never run. Second,
  `PYTEST_ADDOPTS`, pytest's own variable, carries the belt's `-c
  mise/pytest.toml` after a caller's value, since the belt's place
  differs per machine and no repository's file can name it. Third, its
  two xdist keys, `pytest_add_cli_args_stats_run` and
  `pytest_add_cli_args_clean_run` (`-n auto`), with one warning filter:
  mutmut loads its own xdist plugin after importing it
  (`mutmut/runners/harness.py`), pytest warns that it cannot rewrite
  that module's asserts, and `filterwarnings = error` stops the pass.
  The filter names that message for that module on those two passes
  only, and goes with the bump to a mutmut that no longer raises it.
  Probed 2026-12-10 on a scratch repository of this shape (#2706): a
  unit row killed its mutants in the copy, the repository row was
  copied and never run, a second run with nothing changed re-ran no
  mutant, and the two passes with no filter stopped on the warning.
  Gone with it: the bootstrap that rewrote mutmut's private
  configuration, the leg's `mutants/.git`, its `-m "not belt_child"`
  and the computed `also_copy` (#2696, #2199). The `belt_child` marks
  go with the rows #2706's slices move, and its last slice deletes the
  marker's registration and `support.source`, the reader of git's
  index for a source file's text.
  Since #2698 the canon runs at the default count, one: its sixteen
  shards had each built a copy and paid the baseline again (measured
  2026-12-24 on one: 35 s generating, 2 min 7 s of stats, 10 s of clean
  run, then about 20 mutants a second), and the time a weekly run takes
  is not a cost. A repository can still name a higher count. The gate's
  `python-mutants` jobs run the same leg on the functions a change
  touches (#3089; by module until then, where a large module set the
  wait), one for every 20 of their mutants, which the job
  `python-mutants-listing` counts first by a generation that runs no
  test, and each hands mutmut its own mutants by name (#3829; by
  function until then, where one runner held 141 mutants and another 2).
  Probed on 3.10.0: a run whose patterns match no mutant exits
  1 and still lists every mutant it generated, so a weekly shard that
  holds none is told from a failed run by the list. Probed 2026-12-30 on
  3.10.0, a package of two functions and seven mutants: a run named three
  mutants of one function judges those three and lists the other four
  `not checked`. Probed 2026-12-24 on
  3.10.0, a scratch package: `mutmut run 'pkg.a.x_one__mutmut_*'` exits
  0 with `one` killed and `one_more`, `Box.size` and `Box.flat` not
  checked, so a pattern reaches one function; `mutmut run
  'pkg.a.x_cached__mutmut_*'` exits 1, since 3.10.0 made no mutant of a
  decorated function; what the pin makes none of is
  told in the amendment of #3310 below.
  Since #3177 mutmut runs in a session (belt/session.py), since #3211
  under one cap on the memory it all uses (belt/limits.py): 2 GiB for each
  CPU, since mutmut has no hook to start each test process through. mutmut
  calls a mutant the kernel killed there `segfault` and keeps -9, and where
  the cap ended anything in the run that mutant is killed. Its redrawn
  status is a line a
  minute in the log, a survivor names the tests that ran, and the weekly
  run holds a pragma that hides no mutant red. mutmut passes over a node
  that starts on the pragma's line, and the hidden mutant can change a
  later one, so the leg asks mutmut and reads no line: does the function
  gain a mutant when this pragma alone is gone? Measured 2026-12-25 on
  macOS, 3.10.0: the canon's 162 pragmas in seven generations, about a
  minute in all, none of them stale.
- **Lint.** `tests/` and `belt/` carry no suppression: no `# ruff:
  ignore`, no `# fmt: skip`, no `# type: ignore`. The config's ignores
  for test and property files are S101, pytest's bare `assert`,
  PLC1901, whose `not out` would weaken an exact assertion (#2602),
  and PLR2004, whose constant would hide the expected value (#2706).
  Each fixture is typed `belt.testing.typed_pytest.fixture`, never
  wrapped.

Removed with the flat shape: the belt's own runner
(`unittest_guarded.py`), the start-up hook (`startup_hook.py`), the
cosmic-ray leg and its map, and `hermetic.py`'s subprocess fixtures
(now `tests/support/shared.py` and the conftest's environment, which every
test runs in).

*Reopen:* a test that needs belt Python in a child to observe what it
tests, or a mutation tool that follows children.

**Amended 2026-12-07 (#2498): the environment is a uv project
Renovate reads.** It was a `pipx:` tool, pytest's, with the four
other packages bolted on through a raw installer argument, a form
made for one command-line app: Renovate's mise manager reads the tool key and
`version` alone, so it moved pytest and none of the four, and the
environment's dependencies were unhashed. It is now `mise/pytest/`,
a `pyproject.toml` pinning the five exact and a `uv.lock` (25
packages, every one hashed) written by `uv lock --project
mise/pytest` with the belt's uv, both delivered like every belt
config. Renovate's pep621 manager reads the pins and re-locks with no
configuration; the canon's `renovate.json` gives its updates `fix`
beside the mise manager's (#668), since they are shipped bytes. The
project states the belt's seven-day floor as `exclude-newer`, because
the lock records it and a lock made where only one side has it is
refused by the other. `belt/pytest_env.py` runs `uv sync --locked
--python <python3 on PATH>` and names the venv's interpreter, which
every caller (`measured`, `coverage:check`, `audit:mutants`,
`test:python-properties`, `lint:python-types`) runs as `python -m`:
`--locked` refuses a lock that does not match the pins and
`--python` rebuilds a venv on another interpreter, so the wrong state
the belt's venv check caught after the fact cannot exist, and the
check is gone.
`measured` runs every pytest run on that interpreter, floor or none.
The owner's word.

Rejected: companions unpinned in mise's `with` (a new major lands on
the next fresh runner with no pull request); unpinned with a major
cap (nothing announces the next major); exact pins in the option
string moved by a regex manager (hosted Renovate re-locks only for
its mise manager, so every bump arrives red); mise's uv dependency
sidecars (Renovate's mise step writes none); `uv run --project …
--locked` at each call site (mypy needs the interpreter as a path,
so one helper returning it is the one way).

**Amended 2026-12-12 (#2807): one named warning filter, pytest's
own.** At the end of every session pytest removes older sessions'
directories under `/tmp/pytest-of-<user>` (`cleanup_numbered_dir`,
`_pytest/pathlib.py`), and a removal that fails warns
`PytestWarning: (rm_rf) error removing …/garbage-<uuid>`. Under
`filterwarnings = error` the warning is an exception: it leaves
pytest's cleanup mid-listing, the abandoned `os.scandir` iterator is
reported at shutdown, and the exception leaves `pytest.main` after the
tests ran, so mutmut reports a killed mutant `suspicious`, which
`audit:mutants` holds red. A mutation run starts tens of thousands of
sessions, so there are always older directories to remove; any
machine that keeps its temp directory between runs can meet it too.
Measured without mutmut: one failing unit row run through
`pytest.main` in forked children, four loops side by side under the
delivered config, raised in 5, 4 and 6 of 160 runs; with
`ignore:\(rm_rf\) error removing:pytest.PytestWarning` after `error`,
0 of 320, and 0 of 320 again with the same filter given as `-W`. Why
pytest's removal fails is pytest's code and is not measured: the
warning is how pytest reports it. So `mise/pytest.toml` names it, by
message and category, after `error`, pytest's documented pattern for
a warning that is not about the repository's code
(`tests/unit/test_pytest_config.py` holds both directions: the
cleanup warning passes, another `PytestWarning` is red). No filter for
the scandir warning: it does not occur once the first is ignored. The
line goes in the pull request that bumps to a pytest whose cleanup no
longer warns.

Rejected (#2807): counting a suspicious mutant as killed (it would
hide the next cause), running mutmut's sessions without warnings as
errors (the mutation run would judge the suite under a config other
than the gate's), a filter for the scandir warning (it would also hide
an unclosed `os.scandir` in the package), and a temp root per worker
(`PYTEST_DEBUG_TEMPROOT` per loop still raised, 3 of 160).

**Amended 2026-12-30 (#3310): mutmut's main, and a kept
`mutants/`.** The pin is
mutmut's main at `d535cc4d` since #3916, and was at `ddfedb6f`, by commit, on
the owner's word, as gomu's is; #3210 takes it back to a release when one
holds the commit.
mutmut is designed to be run again in the `mutants/` of an earlier run,
and 3.10.0 cannot be given one that was kept. Probed on a scratch package
of three modules, a first run's directory copied with its file times into
a freshly written tree:

| Change since the kept run | 3.10.0 | main |
| --- | --- | --- |
| none | every file generated again | `0 files mutated, 3 unmodified` |
| a helper is extracted, no test changes | the helper's mutant is `no tests`, a wrong red | `killed` |
| a test file is deleted and its function replaced | exit 1: the deleted test still runs | exit 0, `killed` |

So the push to the default branch fills the directory
(`mise run test:python-mutants build`, in ci.yml's `python-mutants-build`),
and the gate's runners and the weekly run's start from it. It is the task
the gate's runners start, so the suite has the same tools in both: started
through `belt` with the `python` environment alone, the first build ended on
a row that starts `tsc` (#3894). The entry is keyed by
the digest of `mise/pytest/uv.lock` and the commit, since two commits of
mutmut call themselves one version and mutmut trusts a directory by its
version. Each is made from nothing.

The build is `mutmut prepare`, which generates the mutants, makes the map and
stops, and a scratch copy's mutants are listed after `mutmut prepare
--no-stats`, which only generates them and runs no test (#3916,
boxed/mutmut#753). Until that commit the build named mutmut one mutant whose
result nothing read, and the listing named it a pattern no mutant matches. Probed
2026-12-31 at `d535cc4d`, a package of two functions with a test of one:
`prepare` exits 0 and leaves `mutmut-stats.json` and 3 mutants `not checked`;
in a copy with no `tests/`, `prepare --no-stats` exits 0 and `results --all
true` lists the same 3; and on a package that holds no mutant `prepare` exits
0 and the list is empty, so an empty list is what the leg refuses.

The kept map is trusted for a kill, and made again for anything else.
mutmut compares functions and test files itself, and of a `conftest.py`, or
a file that is not Python, it knows only that it changed, and warns. A map
kept over such a change can lack a test, so a mutant reads `no tests` or
`survived`; it cannot make a kill, which is a test that fails with the
mutant on after it passed with it off. So where the gate's run on the kept
map leaves a mutant that is not killed, the leg removes
`mutants/mutmut-stats.json`, mutmut's own way to have its map made again,
and runs those mutants once more. Probed on a scratch package: two
functions edited, one newly reached through a fixture in `conftest.py` and
one through a data file under `also_copy`, no test file changed. On the
kept map all 8 mutants were `no tests`; with the file removed, and from
nothing, all 8 were killed. The weekly run restores its own commit's
directory, whose map is of its tree, and runs once.

What the commit changes beside, read in its source and changelog: it
mutates decorated functions and the methods of nested classes, and still
passes over a function under a caching decorator, an `@overload`, a
property's setter or deleter and a function defined under an `if`; it
gives a mutant only the tests that ran the line it changes, and calls one
on a line no test runs `no tests` without a run; it ends each test by the
clock at `(its time + 1) * 15`, beside the limits on all of a mutant's
tests together, and a mutant so ended is a timeout, killed as before; and
it stops where a collected test is Hypothesis's, which none is, since the
belt's pytest collects `test_*.py` alone (#3771). `d535cc4d` brings more: the
line recorder leaves `sys.monitoring` tool id 3 to Hypothesis
(boxed/mutmut#754), so a unit row that runs a property traces as it does
outside mutmut; a mutated function keeps its exact signature; a mutant that
raises `KeyboardInterrupt` is killed, where it had a status of its own; a run
stopped as it writes a file's results keeps them; and under the fork server
macOS's logging is off in the tests' processes.

Rejected: `on_dependency_change = rerun`, which makes the whole-suite run on
every runner of a change to any file that is neither Python nor
documentation, 113 of the 170 merges that touch `belt/*.py` among main's
last 300; the weekly run as the one that saves (its directory grows older
all week); the push starting from the last push's (each entry would rest
on every one before it); `confirm_survivors` and
`test_import_time_mutants` (each can only turn into a kill what the leg
holds red and at none, by the whole suite on every runner); `--exit-code`
for the verdict (it counts a timeout as a finding, #2672); `mutmut
junitxml` for the list (it carries no exit code or signal).

**StrykerJS as `audit:mutants`' TypeScript leg** (#1358, under the
testing standard of #1336; the shape is the other legs'). The measure
is no unexplained surviving mutant, never a score. Measured 2026-11-19 on
StrykerJS 10.1.1 (2026-10-23): SLSA v1 provenance on every
`@stryker-mutator/*` package and `npm audit signatures` all verified; it
installs clean from the consumer's lockfile under pnpm's
`trustPolicy: no-downgrade`, the seven-day release age and
`strictDepBuilds` (no build script), and runs vitest 4.1.12. On one
source file with one worker: 144 mutants in 35 s. The consumer's
service-free scope instruments 932 mutants with a 2 s initial run, so
there was one job and no sharding (StrykerJS has none of its own).

The belt pins no copy. StrykerJS is the repository's, in its
devDependencies beside its runner plugin, the way its test runner is;
the leg runs `node_modules/.bin/stryker`.

**On what a change adds, in the gate** (#2977): ci.yml's
`typescript-mutants` job hands StrykerJS its own line ranges,
`--mutate file:a-b`. Read in 10.2.0's source, 2026-12-23: a range takes
a mutant whose code lies wholly inside it (`locationIncluded`).

**The tests are shared out there, and the mutants listed first**
(#2996, measured on 10.1.1 with vitest 5.1.2, 2026-12-24). Before any
mutant StrykerJS runs every test that imports a mutated file, one file
at a time, and stops that run after `dryRunTimeoutMinutes`, default 5:
eight shares of monumental-archive's source each ran 1330 to 1659 tests
first, in 6 to 9 minutes. So every runner is handed the same ranges and,
through `--testFiles`, its own share of `vitest list --filesOnly --json`,
and one job merges their reports. Lines that hold no mutant start no
run, and where the runners are several, no runner: one job lists the
mutants before them (`belt mutants-typescript listing`, #3115). Where
the tests reach no mutated file a run exits 1, or with `--allowEmpty` 0
and no report, so the mutants are taken from `stryker serve stdio`'s
`discover`, which runs no test and leaves the tree unchanged. On
a scratch project of five source files and four test files, 36 mutants,
the merge of one run per test file and one whole run gave no difference.
Both uses pass `--dryRunTimeoutMinutes 360`, GitHub's cap on a job; 0 is
not "no limit" but an immediate timeout.

A mutant's timeout is `netTime * timeoutFactor + timeoutMS + overhead`
(`mutant-test-planner.js`). `netTime` is what its tests took in the first
run, which one test runner makes alone, while the mutants run on several:
read in 10.2.0's `concurrency-token-provider.ts`, one for every CPU up to
four and one fewer than the CPUs above that. At its default factor, 1.5, a
mutant whose failing test came late in the suite passed the limit before
it reached that test, and read as killed with no test failed (#3154). So
both uses pass `--concurrency`, every CPU the leg may use, and a
`--timeoutFactor` of 1.5 for each; `timeoutMS` stays StrykerJS's own.
Measured 2026-12-25 on 10.2.0, on a runner of two CPUs: at 2 and 3 the
mutants that had timed out were each killed by a test. The gate passed
`--timeoutFactor 0 --timeoutMS 300000` until #2996: under a fixed figure,
a mutant whose own tests take longer always times out.

What the leg does, each measured on 10.1.1 and held by a stub row
(`tests/unit/test_mutants_typescript.py`; no row runs StrykerJS):

- **Adoption is a tracked root `stryker.config.json`.** It names the
  paths to mutate, so a repository adopts its service-free code first.
  A tracked StrykerJS config in any other form is red, never a skip:
  the leg reads JSON. Refused in it, by name, because each drops
  mutants with no reason at any site: `mutator.excludedMutations`,
  `ignoreStatic`, `ignorers`, and `thresholds.break` (a score).
- **In place, never in the sandbox.** The sandbox copies the working
  folder without reading `.gitignore`, so a `.env` in the checkout is
  copied. It also links `node_modules` back to the original by
  absolute path, so a workspace package imported by name never sees
  its mutant: on one file, 144 of 144 "survived" and none was killed.
  `--inPlace` gave 106 killed, 5 timed out, 30 survived and 3 not
  covered, the same as a sandbox run with hand-written aliases. The
  leg passes `--inPlace` itself, refuses uncommitted tracked changes
  before the run and is red if one remains after it (orchestrator's
  ruling on #1358; keeping the sandbox with per-package aliases was
  rejected).
- **A runner only.** In place, a mutant runs with whatever
  environment the tree holds, so the leg refuses, by name, where `CI`
  is unset: mutated code never runs beside a workstation's live
  `.env` (same ruling).
- **What counts.** The JSON report (`reports/mutation/mutation.json`,
  schema 1.0) gives one status per mutant. Killed and Timeout are
  killed; one no test failed on is named, with its `statusReason` where
  StrykerJS's hit limit ended it, and counted apart (#3154). Survived is
  a survivor, and NoCoverage is a survivor named `not covered`. Ignored
  is excluded only with a reason: the site comment's reason lands in
  `statusReason`, and with none StrykerJS
  writes `Ignored using a comment`, which is red. CompileError is
  counted as not viable, never as killed. RuntimeError (but one the memory
  cap ended, below), Pending and anything else are not judged, and red,
  as is one Ignored that no site excludes; each is printed with the first
  line of its `statusReason` (#3209), which for a RuntimeError is the
  run's error message (10.2.0, `mutation-test-report-helper.ts`). A
  mutant the listing holds and no report does is `not covered` (#2996).
- **A disable comment that hides no mutant is red** (#3154). StrykerJS
  applies one to the start line of the node it leads and by the mutator's
  name (10.2.0, `directive-bookkeeper.ts`), and says nothing of one that
  matches none, so the leg asks: `discover` on the file as written, and
  again with one comment blanked. The comments come from the parsed file
  (`path.hub.file.ast.comments`, at Program), which the belt's Ignore
  plugin is handed; it logs their lines through the logger StrykerJS gives
  a plugin, and blanks one there, before StrykerJS reads its directives
  from the same objects. Probed 2026-12-25 on five scratch
  files: the list holds a comment over an import, over an interface,
  stacked, and at the end of a block, and none from a string or a template
  literal; blanking on disk gave the same listings, and would leave a
  tree to restore. Rejected: a search of the text, and a rule of the line
  after the comment, which stacked comments and a blank line break.
- **Its own session, Node's heap ceiling and a memory cap** (#3154,
  #3211). StrykerJS is started through `belt/session.py`, and its
  environment's `NODE_OPTIONS` ends with `--max-old-space-size=2048`,
  which every Node process under it inherits. Node ends a script at that
  ceiling by name, and StrykerJS handles it by design: it starts the
  runner again. The ceiling does not count memory outside the JavaScript
  heap, so the session has a cap on the memory it all uses too, 2 GiB for
  each CPU: StrykerJS has no hook to start each runner through. The
  kernel does not say which process it killed, so the match is by signal:
  where the cap ended anything in the run, a RuntimeError whose reason
  holds `(SIGKILL)` is a mutant the cap killed, and with nothing ended it
  was not judged. The measurement is below the list.
- **StrykerJS exits 0 whatever survives**, so the verdict is read
  from the report. A non-zero exit judged nothing, and is red with
  its output.
- **Every mutant, every week: incremental mode is refused**
  (#1358, #2996). A runner starts with no earlier
  results, so `incremental: true` would read as on and do nothing, and
  the config check refuses it by name. Tracking the incremental file
  was rejected: the run rewrites it, which the clean-tree guard reds.
  monumental-archive's first whole run, one job, was lost to its
  runner at 4 h 29 min with no log, and sharding answered that (#2153):
  incremental mode reuses mutant results and still makes the whole
  first run.
- **Sharded by mutant** (#3121; by file until then, #2153). StrykerJS
  has no sharding of its own, and a file is not a share: under a static
  mutant it runs every test, so one file's table can be more than a
  runner's whole work. Every shard lists the whole `mutate` list, and
  the listing is cut into pieces: a node
  mutants change that lies in no other such node is one, and each node
  directly inside it, with all inside that, is one more. Shard `k` of
  `n` (1 <= k <= n, #2199) takes every piece whose index `i` has
  `i % n == k - 1`, the round-robin cut of the other legs. A shard with
  nothing to judge runs nothing. Eight shards by default. The excluded
  count is of what each shard was dealt, so its row says `shard` and the
  totals sum it.
- **StrykerJS reads its own `mutate` list** (#3724). The leg asks which
  files it names, and matches no pattern: `discover` with no `files`
  reads the whole list, and with some, those of them in the list. The
  belt's plugin notes each file StrykerJS reads, at its first node, and
  those notes are the population. Measured 2026-12-30 on 10.1.1
  (`tests/testdata/stryker-10.1.1-population/`): a file of types alone
  is in the notes and not in the answer's `files`, a test file under a
  `!` entry and a file under a dotted folder are in neither, and
  `src/{01..03}.ts` names `src/01.ts`. Red by name: an entry with a
  mutation range (`file:1-5`), since the leg takes whole files, and a
  list StrykerJS reads no file for. Rejected: the answer's `files`,
  which leave out a file whose only disable comment is stale, and a
  second reading of the list beside StrykerJS's, in Python (until #3724,
  where it differed) or through node. The gate's plan has no
  `node_modules`, so no StrykerJS to ask: it counts a change to any file
  of a kind StrykerJS can parse (`getFormat`, 10.1.1), in the list or
  not, and a kind the leg's table does not name is red wherever
  StrykerJS reads one. A file is named after `./`, since StrykerJS reads
  a `mutate` entry that begins with `!` as an exclusion, with each of
  `*`, `?`, `[`, `(` and `{` in a class of its own (`./[[]id].ts`):
  StrykerJS makes every backslash of a pattern a `/`
  (`normalizeFileName`), so an escape names nothing, and it does not
  count a class of one character as a glob, which it refuses beside a
  range. Over 457 generated names each one so written was found, whole
  and by a range. Red by name: braces that hold a comma, and a
  backslash, which no pattern names.
- **A shard's run is told what is its own** (#3121). A `mutate` range
  takes every mutant wholly inside it, never the outer one alone, so the
  leg writes the run a config: the repository's, with `mutate` its
  pieces' ranges (columns from 0, the listing's are from 1) and the
  belt's Ignore plugin, `belt/stryker_dealt.mjs`, in `appendPlugins` and
  `ignorers`. The plugin ignores a node that holds none of the shard's
  own live mutants, whose places are the config's `dealt` key: StrykerJS
  injects its options into a plugin declared with a `factory`. Told
  instead which nodes to skip, 10.2.0 reported mutants no listing holds:
  its `CallExpression` mutant (`f("a");` to `;`) stays only where it is
  the one mutant in its subtree, and ignored ones are not counted. On a
  scratch file of 33 mutants in 15 pieces, shards of 1 to 5 judged each
  mutant once, as the whole run did. The plugin is a plain object: under
  pnpm it cannot import StrykerJS's API. `ignorers` stays refused in a
  repository's config, where it would exclude with no reason at any
  site; the leg's excludes nothing, and one of a shard's own that is
  left out is red by name.
- **Progress in the job log.** The leg adds the built-in
  `progress-append-only` reporter and copies StrykerJS's output to the
  log as it runs, so a shard that is cut off shows how far it got. A
  lost runner keeps no log at all, so short shards are the
  protection there. Each progress line carries the free disk, and a
  weekly shard ends by saying what is on the disk, Docker's objects
  included (#2994).
- **Under pnpm the config must name its runner in `plugins`.** Core
  sits in `.pnpm/` and cannot find its sibling ("no TestRunner
  plugins were loaded").

*Memory outside Node's heap* (#3211). Measured 2026-12-25 on
`ubuntu-26.04` (run 51804065300), StrykerJS 10.2.0, vitest 4.1.12,
`NODE_OPTIONS=--max-old-space-size=2048`, a mutant that pushes
`Buffer.alloc(64 << 20, 1)` without end, the run in a cgroup of 8 GiB. It
reached 8 GiB under the 2 GiB heap ceiling, and with no cgroup nothing
would have bounded it. Of four children at once in a group at its cap, the
kernel killed the one that grew, and the parent and the other three ran on.

```text
RuntimeError AssignmentOperator 7 'at -= 1' Test runner crashed. Tried twice to restart it without any luck. Last time the error message was: Error: Child
--- what the cap ended:
npx: 2 ended at the cap, peak 8589934592
```

The leg was run against StrykerJS's real report once, on the Mac, on
that one file: the summary line, each survivor's file, line and
column, and both kinds of exclusion (with a reason, counted; without,
red) came out as the stub rows state.

*Reopen:* StrykerJS's sandbox resolving workspace packages inside
itself (the sandbox could then carry the run), or StrykerJS gaining
sharding of its own (the leg's share-out gives way to it).

**cargo-mutants as `audit:mutants`' Rust leg, compiled and kept out
of every other job** (#1355, under #1336's testing standard). Coverage
says a test ran a line; a mutation run changes the line and asks
whether any test noticed. The measure is **no unexplained surviving
mutant**, never a score: a percentage can be bought by deleting hard
code and lets the survivor that matters hide in the average. A
survivor has three outcomes, in this order (#1981): code it proves
redundant (another path already decides the result) is deleted, and
nothing is recorded; a survivor a test can tell apart is killed by an
assertion; and only code that must stay, where no input can tell, is
recorded at its site (#1987): `// mutants:equivalent <mutation>:
<reason>`, trailing the mutant's line or alone on the line above it,
`<mutation>` being cargo-mutants' own text without its
`in <function>` suffix. The leg derives
`^<path>:<line>:[0-9]+: <mutation>( in .*)?$` from where the comment
stands and passes it as `--exclude-re`, beside the config's own
(measured on cargo-mutants 27.1.0: command-line exclusions add to the
config's), so the record moves with the code. A record with no
mutation text or no reason, one in a file the run does not mutate,
and one whose pattern matches nothing in the `--no-config` listing
(stale) are each red by name. The tool's own exclusion file was the
record before, and its only handle on a site is a position: measured
on edtf, 19 of 20 entries pinned `:line:col:` and went stale silently
on any edit above them. Shipped code is never changed only to make a
mutant disappear: rewriting an operator into a form the tool does not
mutate hides the question, while deleting redundant code answers it.
`exclude_re` in `.cargo/mutants.toml` is for rules that are not a
site (the pgrx `tests::` pattern): an entry that pins a line and
column, an entry with no `#` reason line, an entry on the
`exclude_re = [` line itself, and `#[mutants::skip]` (a dependency in
shipped code; a comment is not one) are each red by name.
`exclude_globs` is held to the same reason rule — a whole-file
exclusion is an exclusion. Adoption is that file, tracked;
the belt keeps no list of adopters and delivers no exclusions. Every
workspace member is mutated, named one by one: measured on
release-lab, a bare `cargo mutants` follows `default-members` and left
the pgrx crate out. A pgrx extension is mutated in its own run under
its default major with `pg_test`, provisioned as every pgrx task is.

Measured 2026-11-17. **Backend:** v27.1.0 (2026-06-02) still ships
three assets — `x86_64-apple-darwin`, `x86_64-pc-windows-msvc`,
`x86_64-unknown-linux-gnu` — with no macOS arm64, no Linux arm64 and no
checksum file, the same as v27.0.0 and v26.2.0; not in mise's baked
aqua registry. The `github:` backend cannot cover the lock's
platforms, so the pin is `cargo:cargo-mutants`, exact, built with
`--locked` (mise's cargo default): 172 s to compile on an M1 Pro.
**Kept out of every default install:** mise's `lazy = true` (with
`lazy_bins`, which a non-registry backend needs) does it, measured on
mise 2026.11.6 with a probe config — the locked lazy tool is in the
lock, a bare `mise install` skips it, `mise run` of another task does
not install it, and `mise install <tool>` installs it. It sits in the
belt's `rust` environment (#3460), and stays lazy there so that no other
Rust task compiles it; the leg's first start of it does (#3611, below).
It is built only where `.cargo/mutants.toml` is tracked: by ci.yml's
`rust-mutants-build`, on the push to the default
branch, which saves the tool cache that repo-mutants.yml's `mutants-rust`
jobs and ci.yml's `rust-mutants-listing` and `rust-mutants` restore, and by
those on a miss.
**A lazy tool on a clean store** (#3611, #3623). mise installs a lazy tool
the first time a task runs one of its commands, through mise's shim, from
2026.12.22 beside a task that installs a tool of its own too (run
52771243685). On macOS arm64, 2026-12-28: a shim is there with nothing
installed behind it, and `mise which` names no binary; a tool started
through a shim runs under the environment the config states, over the one
its caller gave; and `mise install` keeps a `go:` tool an older Go built,
where `mise install --force` builds it again. So a belt command that starts
one of the five, cargo-fuzz, cargo-mutants, gomu, gobco or govulncheck, asks
`belt/lazy_tools.py` for it: the binary where it is installed, else the one
the shim installs when the tool's version command is started, and a refusal
where that brings none. The pins stay `lazy`,
so a task that skips builds nothing, and a tree with no Rust and no Go, the
canon among them, needs no toolchain. Rejected: an environment for each
tool, with no `lazy` (a tree that tracks one without its toolchain fails
before its task can skip); `#MISE tools=` in the tasks that start one (runs
52392514894 and 52392728838: every repository's lock gains all five, and a
version stands in each header); and the command's own work started on mise's
shim, under the config's environment.
**In place on a runner** (#3158), measured on `ubuntu-26.04`, iiif-server
at `cdb0dd9`, 2026-12-25: the build before the first mutant is 263 to
335 s from nothing, 248 to 279 s from the gate's own cargo entries, and
3 s from an entry cargo-mutants' own in-place build filled, restored in
21 s; `--copy-target=true` from that same entry is 253 s. So where `CI`
is set the leg passes `--in-place`, on a clean tree only and red on a
tracked file left changed. A clone's run still works in the tool's copy.
**The push makes the build both start from** (#3370), with cargo alone and
no mutant judged (`belt mutants-rust build`): the weekly run, its one saver
until then, had saved none, and a build of every package together is not the
one a change in one crate starts from. Measured on `ubuntu-26.04`,
iiif-server, 2026-12-26, 27.1.0: before the first of the mutants in one
crate, 203 s from nothing, 143 s from all five packages built in one
command and 2 s from each built alone and then all together; before the
first of mutants across crates, 298 s, 40 s and 13 s.
**Its own workflow, not an audit leg** (owner's ruling):
`repo-mutants.yml`, called from each repository's
`workflow-templates/mutants.yml` stub on its own Monday slot (07:00,
the audit's is 06:00). Folded into the weekly audit, one survivor
turned the whole weekly audit red and nobody could tell what else had
passed; apart, each run's result means one thing. **Each language has
its own jobs** in that file — `mutants-rust` and `mutants-rust-totals`
— selecting its one leg with `MUTANTS_LEG`, so two adopted languages
are two ticks and two shard counts, and a red names its language.
They run only where an `adoption` job, asking each leg's own command
(`belt audit-legs repo-mutants`, #2895), finds it adopted.
**Sharded from the start** (owner's ruling): a
matrix of four, `--shard k/4`, fail-fast off, each shard printing its
own survivors and summary, and a totals job stating the one
answer across them (`belt mutation-totals`, once
`mise/mutation-totals.sh`). Measured on a nine-mutant
crate: `--list` honours `--shard`, and the default slice sharding cut
it 3/3/3/0 — an empty shard exits 0 and writes no `outcomes.json`, so
the leg says "no mutants in this shard" and stays green. Excluded is a
whole-population figure (a shard is cut after exclusion), reported the
same by every shard and taken once: its row says `whole` (#2153),
where TypeScript's, cut by mutant, says `shard` and is summed. The
first runner run (release-lab, run 44205918375, 2026-11-18) measured
shards of 5m02s to 6m54s, mostly the cold toolchain install (163-221 s)
and lab-pg's pgrx baseline. The larger consumer's run moved both (edtf #107, run
44840394536, 2026-11-21): 1535 mutants, 1300 killed, 130 survived,
12 excluded, shard jobs of 12m36s to 22m47s. The spread was the
default slice sharding: a slice is a run of whole files, so one shard
held only edtf-core (16 minutes of mutation) and another mostly
edtf-normalize (six). The leg now passes `--sharding round-robin` to
the listing and the run alike, as the Go and Python legs already cut
theirs; measured on edtf's population, round-robin gives each of four
shards the same crate mix (193 edtf-core, about 115 edtf-normalize,
45 edtf-calendars, and so on). Each shard pays about five minutes of
installs and about 2.5 of pgrx baseline, so more shards buy little:
four stay, about 19 minutes each. Locally the leg was proven only
against real output on a small crate — five survivors red by name,
then green with five counted excluded under a reasoned `exclude_re`
entry, then the same crate across four shards and their totals.
*Reopen:* upstream
publishing arm64 assets with checksums (move to `github:`), or an aqua
package appearing.

**On what a change touches, in the gate** (#2977): ci.yml's
`rust-mutants` job runs the same leg (`test:rust-mutants`) on the lines
a change touches, through the tool's own `--in-diff`, on the weekly
run's shard counts. Measured on 27.1.0, 2026-12-23: `--in-diff` selects
before `--shard` cuts, an empty diff lists nothing and exits 0, and a
diff printed under `diff.noprefix` or `color.diff=always` is not the one
git prints by default, so the leg pins git's flags. The timeout is
fixed at 300 s, the tool's own figure for a run with no baseline, where
the weekly run keeps the tool's five times the baseline.

**`--baseline=skip` is not taken: every shard runs its own unmutated tests**
(#3466). cargo-mutants reads any failing test as a caught mutant, so without
that run a suite that fails where the tool runs it is a false green: on a
crate whose test needs `.git`, which the tool's copy leaves out, the skip
reported 6 of 7 mutants caught and exited 0, where the run with its baseline
exits 4. That run also gives each test its CPU limit and its place in the
order. It is 2 s of build and 67 s of tests of an iiif-server shard (run
52197997659); three mutants there took 197 s with it and 81 s without (run
52196951928). Three forms of the skip were read, 2026-12-28, and none is both
sound and a shorter wait:

- *The gate's test job as the proof.* It runs the suite on the same commit,
  and not as the leg does: the leg has a 2 GiB cap on each test program, its
  doc tests are under that cap too, and it turns every feature on. With each
  test's limit taken from the default branch's last push, a change that
  rightly makes a test slower trips the limit on unmutated code. Each
  difference reads as every mutant caught.
- *One unmutated run a gate, in a job of its own.* It is sound, on this commit
  and as the shards run. But they need its limits before they start, so it
  stands where each shard's own run stands: the same wait, and a job more.
- *Shards that start beside that job, with no limit yet.* A mutant that loops
  is left to the tool's 300 s timeout. In the weekly runs a limit ended no
  test run of iiif-server's 1,312 mutants (run 51979084845), and the CPU limit
  ended 39 and the cap 8 of edtf's 1,500 (run 51990860992); before the CPU
  limit, 18 of edtf's 1,640 mutants reached the tool's timeout (run
  50847434065).

Nor does a shard run its unmutated tests afterwards, only where a limit ended
one: in edtf that is about half the shards.

**Listed first, said as it runs, held to CPU time** (#3175), measured on
`ubuntu-26.04`, iiif-server at `cdb0dd9`, twenty mutants, 2026-12-25:
`--caught --unviable` print a line for each mutant as it is judged, where
a run without them prints one between `Found` and the summary; and under
`belt limited` a looping mutant is caught in 3 s, where the tool's own
timeout took 20. cargo starts each test program through its
`target.<triple>.runner`, handed as a list in `--config`: cargo 1.97.1 cuts
the variable of the same setting at every blank and reads no quoting. One
job lists the change's mutants before any runner
starts (`belt mutants-rust listing`): every recent run of edtf had started
four runners, each more than four minutes of installs, for none.

**Judged by what the test job runs** (#3217). cargo-mutants' own default is
`cargo test` with default features, where both adopters' `test` task runs
`cargo nextest run --workspace --all-features` and then the doc tests. So the
leg and the gate could disagree about one commit: two of iiif-server's tests
that pass alone met the memory ceiling together as threads of one process
(#3211), and code behind a non-default feature was mutated and never built (a
scratch crate: 4 of 12 mutants missed, none under `--all-features`). The
leg now runs the plain members under `--test-tool=nextest --all-features`,
and what that leaves once more under `cargo test --doc`, each survivor by an
anchored `--re`. A pgrx extension keeps `cargo test` under its one major.

*Not for speed.* What nextest saves over `cargo test` is each crate's own.
iiif-server at `cdb0dd9`, twenty mutants on `ubuntu-26.04`: nothing, a mutant
being 4 to 37 s of build and under 1 s of test. edtf's `edtf-core`, 89 of its
801 mutants, each way on a runner of its own, one run each (run 51833150065):

```text
cargo test                      620 s  1 missed, 79 caught, 7 unviable, 2 timeouts
cargo test --all-features       390 s  the same verdict for every mutant
nextest --all-features          268 s  the same verdict for every mutant
cargo test --all-features --doc 233 s  48 missed, 33 caught, 7 unviable, 1 timeout
```

The one mutant nextest missed, the doc tests miss too. They are run for the
survivors alone, since for every mutant they would nearly double the time.

*Two failures that are not a test's* (measured 2026-12-25, cargo-mutants
27.1.0, nextest 0.9.154, cargo 1.97.1). cargo-mutants reads any non-zero exit
as a caught mutant. nextest exits 4 on a package with no test (`error: no
tests to run`), so the run hands it `--no-tests=pass`: of a scratch
workspace's 21 mutants, 9 in two packages with no test at all read as caught
without it and as missed with it. `cargo test --doc` exits 101 on a package
with no library (`error: no library targets found in package`), so the second
run names only the packages with a target whose `doctest` cargo metadata says
is true. A binary-only crate's survivors, as `edtf-cli`'s would be, stand.

*A test's CPU time is its own.* nextest starts a test binary once to list its
tests and once for each, so a record known by file name and directory was the
listing's, 0.005 s, and held every test to the 30 s floor. `belt limited`
puts the arguments in the record's name. Measured with a floor
of 3 s: a test that takes 1.98 s unmutated is held to 23 s, a quick one to 3.
*A doc test learns none.* rustdoc starts every
one of a package as `rust_out`, in the package's directory, with no argument
(measured, cargo 1.97.1: one program for them all in edition 2024, one each in
2021), so nothing tells one from another, and in a shared record the first
clean one would set the limit of the rest. Their run is held to the memory cap
and to cargo-mutants' own timeout.

**A survivor's doc tests cut to the change, and its line measured weekly**
(#3907). cargo-mutants 27.1.0 does not hold the deletion of a struct field to
its name filters (sourcefrog/cargo-mutants#632, corrected on its main by
sourcefrog/cargo-mutants#634, in no release on 2026-12-31). So the doc tests'
run, which names the survivors by `--re`, mutated every field deletion of every
documented package beside them: 19 for one survivor of iiif-server's (run
52989633537, shard 3/8). It holds every mutant to a diff. Probed on a scratch
crate with a struct expression of two fields and a function `double`, the
change touching `double` alone:

```text
$ cargo mutants --list --re '^src/lib\.rs:14:7: replace \* with \+ in double$'
src/lib.rs:8:9: delete field shared from struct Walker expression in fresh
src/lib.rs:9:9: delete field count from struct Walker expression in fresh
src/lib.rs:14:7: replace * with + in double
$ cargo mutants --list --in-diff change.diff --re '^src/lib\.rs:14:7: replace \* with \+ in double$'
src/lib.rs:14:7: replace * with + in double
```

So in the gate that run is handed the change's `--in-diff` too. The weekly run
has no diff, and keeps the extra mutants, which change no verdict, until a
release holds the correction. No pin at the commit that holds it: the gate
needs nothing of it, and upstream's main moves the population in other ways.
The gate no longer measures which lines the tests run either: a workspace built
from nothing under coverage and every test run once more, for a name,
`not covered`, that changes no verdict. It asks only which files were built,
which does change one. The weekly run asks both.

**The slowest tests started last, built with no debug information**
(#3249). cargo-mutants runs every test of the mutated package for each
mutant, and nextest starts them by name, so a mutant that a quick test
catches waited for the slow ones ahead of it. Measured 2026-12-26 on
`ubuntu-26.04`, iiif-server at `1d2697b`, cargo-mutants 27.1.0, nextest
0.9.154: 33 mutants of five lines, four shards each, no build cache, and the
same verdict for every mutant in each (32 caught, 1 unviable).

| Run | What differed | A mutant: build + tests | Unmutated build | A shard |
| --- | --- | --- | --- | --- |
| 51986134951 | nothing | 4–14 s + 45–67 s | 310–344 s | 855–1119 s |
| 51989623055 | stop at the first failure, at once | 3–13 s + 21–40 s | 249–330 s | 551–812 s |
| 51989628333 | the slow tests at priority -100 | 3–14 s + 0–3 s | 208–340 s | 350–544 s |
| 51986138707 | both | 4–14 s + 0–2 s | 261–321 s | 435–522 s |
| 51986299881 | both, and `debug = "none"` | 2–4 s + 0–2 s | 146–207 s | 270–355 s |

So the plain members' run hands nextest a file of the belt's own for its
order. The file is empty when the run starts. The unmutated run fills it:
`belt limited`, which starts each test, writes in one that took a second or
more, rounded, at a priority of minus those seconds, -100 at the least, and
nextest starts the higher priority first. The first mutant's run reads the
whole order (probed on a scratch crate: 0 s of test a mutant where it was 4).
A block that names a test of a package the mutant's run leaves out is no error
(probed, nextest 0.9.154). `cargo test`, which judges an extension and runs
the doc tests, takes no order.

*A test that has caught a mutant starts first* (#3898). The order above moves
only tests of a second or more: 49 of iiif-server's 2,824. A mutant of its
`iiif-core`, 2,424 tests, waited 31 to 115 s for the quick ones named before
the one that catches it, each started through `belt limited`. So a test that
fails under a mutant is written into the order once, at priority 100. A slow
test keeps the last place, whose block is the earlier. Probed on a scratch
crate: 1,200 tests of a function no mutant is in, named to sort first, and one
test for each of two functions, named to sort last; 22 mutants, cargo-mutants
27.1.0 with `--in-place`, nextest 0.9.154 with four test threads.

| Run | Tests of a mutant | The 22 mutants |
| --- | --- | --- |
| no `belt limited` | 3 s | |
| `belt limited`, the slow tests last | 28–31 s | 12 min |
| and a test that caught one first | 31 s for the first mutant of each function, under 1 s for the other twenty | 2 min |

*Rejected for it:* a place by finer time than whole seconds, since where the
catching test stands has nothing to do with how long it takes; the tests
nearest the mutated file first, a guess, since cargo-mutants has no map from a
test to the code it runs; fewer imports in `belt limited`, whose start is
mostly the standard library's modules; nextest's own time limit for a test in
its place, which is clock time and caps no memory; and a wrapper in a compiled
language, since the belt's logic is Python.

Every run, an extension's and the doc tests' too, is built under
`CARGO_PROFILE_DEV_DEBUG=none` and `CARGO_PROFILE_TEST_DEBUG=none`, over the
repository's profile: cargo-mutants' own advice, since nobody reads the
symbols of a mutant that fails its tests.

*`--max-fail=1:immediate` is not passed.* It gains a second over the order
alone, and nextest 0.9.154 does not do what its `running.md` says of it, a
terminate signal and then a grace period: it kills at once. One test that
fails at 2 s beside one that sleeps, each started through a runner that logs
the signals it is sent, on macOS:

```text
Cancelling due to test failure: immediately terminating 1 test still running
     SIGKILL [   2.098s] (2/2) kill1 tests::slow
    (test aborted with signal 9: SIGKILL)
```

The runner logged none, with a `grace-period` of 10 s set too. `belt limited`
would die with the test, before it could remove the test's memory group: a
process that a stopped test had put in a session of its own was still alive
afterwards. nextest's own default stays: at the first failure it starts no
more tests, and waits for those running, and the slow ones start last.

*One runner for every 20 mutants.* A runner builds the workspace and runs its
tests unmutated before its first mutant, 146 s at the least above, against 2
to 14 s for a mutant, so the listing starts one for every 20, as Go's does.

*Rejected:* the slow tests listed in each repository's
`.config/nextest.toml`, a second copy of what the belt times on every run; a
process outside a test's group that cleans up after a kill, which not killing
makes needless; a `[profile.mutants]` in each repository; and `--jobs`, whose
further copies of the tree find neither the restored build nor the unmutated
run's records.

**A class every pgrx adopter meets: cargo-mutants mutates the pgrx
tests.** A pgrx extension's `#[pg_test]` module is compiled under
`cfg(any(test, feature = "pg_test"))` (pgrx builds the tests into the
extension). cargo-mutants' own test filter skips `#[test]` functions
and `cfg(test)` code and does not recognise that cfg, so it mutates
the tests themselves (`replace tests::answers with ()`). The tests
always pass with such a mutant, so it always survives. Measured on
release-lab's first run (run 44205918375). By the rule it stays a
per-repository exclusion, never belt-delivered, but it is the same
fact in every pgrx repository, so copy this into `.cargo/mutants.toml`
with the crate's own path and nothing broader:

```toml
exclude_re = [
  # <crate>'s `tests::` functions are test code: pgrx compiles its
  # #[pg_test] module under `cfg(any(test, feature = "pg_test"))`, which
  # cargo-mutants' own test filter (it skips `#[test]` and `cfg(test)`)
  # does not recognise, so it mutates the tests themselves.
  '^crates/<crate>/src/lib\.rs:[0-9]+:[0-9]+: replace (tests::|.* in tests::)',
]
```

The two alternatives are cargo-mutants' two name forms: a whole
function replaced (`replace tests::answers with ()`) and a mutant
inside one (`replace == with != in tests::answers`). A file other than
`lib.rs` that holds a `#[pg_test]` module gets its own entry.

A second pgrx fact for the triage: pgrx's generated runner calls
`pg_test::setup` once per test, so adding or removing a `#[pg_test]`
changes how many callers that hook has, and an `#[expect]` whose
finding counts callers goes unfulfilled under `-D warnings` (measured
with `lint:pg-clippy` on release-lab, on `single_call_fn`
expectations). That lint is excluded since #1995, so an assertion no
longer has to ride an existing `#[pg_test]` for its sake; the point
holds for any expectation that depends on the number of tests.

**sqlfluff, the third `pipx:` exception, provable only in
monumental-archive-db** (#403). PyPI-only — no aqua package — so it
rides checksummed uv under the `UV_*` floor environment like reuse and
yamllint, closing the count this doc predicted when the uv layer was
built. sqlfluff's default rule set is its maximum (gitleaks' shape,
not ruff's), so `mise/sqlfluff.cfg` exists for exactly one thing the
tool refuses to guess: the dialect — postgres org-wide, the only SQL
the org ships. `templater = raw`: org SQL is DDL/migrations, not
Jinja, and a templater that expands nothing can corrupt nothing.
`large_file_skip_byte_limit = 0` (#2142): the default skips any file
over 20 000 bytes with a WARNING and exit 0, so every core rule held
only for small files; with no limit, nothing is skipped by size.
`lint:sql` is subject-named (one language, the lint:python rule) and
asserts nothing: the config is delivered with `--config` from
the belt's tree (#455), with `--ignore-local-config` (#2415), so a
repo's own `.sqlfluff`, which sqlfluff otherwise reads over the one it
is handed and which can exclude any rule, is not read, and the
missing-config case cannot arise. `fix:sql` is the write-mode sibling,
non-interactive by sqlfluff's own default since 3.0 and so handed no
`--force` (#2284). **No ignore comment is honoured (#2415)**: the
delivered config sets `disable_noqa`, as a bare `-- noqa` silences
every rule on its line and a coded one is the same escape a line at a
time. A column named for a keyword is a legitimate name and repo
identity, so a repo states its names once as `ORG_SQL_KEYWORD_COLUMNS`
in its `mise.toml` `[env]` (the `ORG_COMMIT_SCOPES` footing), and
`belt sql-lint` composes them onto the delivered config as RF04's
`ignore_words` in a temporary directory; a token that is not a bare
word fails the task. PostgreSQL's ICU root locale, `und-x-icu`, is
RF05's `ignore_words` in the delivered file: it is the database's
spelling and has no other. `.sqlfluffignore` stays sqlfluff's one
escape, repo content honoured even on the explicit paths this task
passes (#708, #694): for GENERATED files, a reason per entry,
`_typos.toml` footing. Rejected: honouring `noqa` for RF04 alone
(`disable_noqa_except`), which uses the one-line escape as a list, the
same few words excused at every site.
**Three SQL files in the canon**, `tests/testdata/release/lab_pg--*.sql`,
are handed to sqlfluff by `lint:sql` here under the delivered config;
it lints one, and skips the two pgrx transcripts `.sqlfluffignore`
names. The rule set's breadth is still exercised first in monumental-archive-db.
*Reopen:* Jinja-templated SQL appearing anywhere in the org (revisit
the raw templater).

**lychee, and the escape the belt could not see** (#681). The link
audit, and the second config the belt delivers for the reason
`mise/clippy.toml` is delivered. Measured on the pinned 0.24.2:

- a repo-local `lychee.toml` in the working directory is
  auto-discovered and obeyed, so `exclude = [".*"]` beside a README
  returns every link in the tree as *excluded*, exit 0, with a summary
  line no different from a clean run;
- an explicit `--config` REPLACES that discovery — the same repo-local
  file present and the same broken link, and the run reds;
- `.lycheeignore` is read from the working directory INDEPENDENTLY of
  `--config`, and is honoured with the belt config in force;
- config `exclude` and CLI `--exclude` merge rather than replace;
- an unknown or mistyped config key refuses to start (exit 3), so a
  delivered config cannot silently become a no-op.

So the judgement #681 left open answers itself, and it answers the
*other* way round from how the question was put: the question was
whether a consumer NEEDS a lychee config, and the measurement is that
every consumer already HAS one available to it and the belt could not
see it. That is a per-repo escape from an org check, which is the one
thing the belt does not have — so the config is delivered, and
`--config` is load-bearing rather than tidy.

`.lycheeignore` stays repo content, on the footing `deny.toml`'s skips
stand on: it is lychee's own per-link mechanism, it survives the
delivered config by construction rather than by permission, and a link
that is dead for a reason only that repo knows — a vendor that 403s
every bot, a login wall — is repo identity. Give each entry a `#`
reason comment above it, as every other per-site escape in the org
does; lychee tolerates the comments, and a comment excludes nothing on
its own (both measured). `--include-fragments` deliberately stays a
command-line flag: its config form takes an enum and the bare flag's
default could not be shown equal to any single value, so moving it
would have changed what the audit means while only tidying where it
was written. *Reopen:* lychee gaining a way to state "no repo-local
config may apply" in-config, which would make the `--config` argument
documentation rather than enforcement.

**rumdl, and the changelog's line length** (#3278). The delivered
`mise/rumdl.toml` turns MD013 (line length, 80) off for every
`CHANGELOG.md`, at any depth. The release path writes its entries from
commit messages, one line each, and an entry taken from a
`Release-Note:` or `BREAKING CHANGE` footer is a sentence of any length.
Every other rule still reads a changelog, and hand-written prose keeps
the width.

The exemption was a `rumdl-disable` comment in the scaffold's changelog
(#173), so it reached only the repositories that had copied it: edtf had
not, and its release pull request went red at its first long entry. A
comment still standing in a repository's changelog does nothing.

Measured on rumdl 0.4.2, run by `lint:markdown`: a tracked symbolic link
is judged under the name of the file it points to, once however many
links reach it. A crate's `CHANGELOG.md` that links to the root's is
exempt; one that links to a file of another name is not.

Rejected: wrapping entries in the release engine, which would put this
org's lint width into a tool others use; and adding the comment to each
repository that lacks it, which keeps the copy as the mechanism.

**lint:vendored, the half the vendor/ exclusions left out**
(#1160). Every belt linter skips tracked files under `vendor/` on
purpose — vendored text is someone else's, and linting it would mean
editing it — and with nothing else asking, a tracked file there was
checked by nothing at all. One repository had built the answer for
itself: monumental-archive's `scripts/check-vendored-pins.sh`, over
`vendor/agent-skills/` and `.md` files only. It moved into the belt
widened to every tracked file under any `vendor/` directory, and its
`PINNED.toml` format to a second source, a published archive (#3917):

- each tracked file is covered by the `PINNED.toml` in its own
  directory, or the nearest one in an ancestor still under that
  `vendor/`; a file with no covering manifest is red;
- a manifest states `upstream_path` and one source, whole. A
  repository's is `repo` and a `commit` of exactly 40 hex characters:
  a branch, a tag or a short SHA moves, and is red. An archive's is
  `archive`, the http or https address it is published at, and
  `sha256`, its own. Keys of both are red;
- every covered file other than the manifest is listed under `[files]`
  with a sha256 that matches: unlisted, listed-and-untracked and
  listed-and-different are each red;
- `[omitted]` is the record of files deliberately not taken, parsed
  past and never checked.

**It never fetches upstream.** Whether the pinned commit or archive
really holds these bytes, and whether the archive has that sha256, is
review's question, asked once when the manifest is written; the gate
is offline, and asks only whether the tree has moved since. Fetching
in the gate was proposed and rejected for exactly that reason. Go's
`vendor/modules.txt` and cargo's `.cargo-checksum.json` are the
toolchains' own vendoring records, and are not recognised: no
repository in the org vendors Go or Rust, so they have no consumer
yet, and that door is #121's. A Go or cargo vendor tree arriving today
would need a `PINNED.toml` like any other. Skips clean when nothing is
tracked under `vendor/`, which on 2026-11-15 was every repository but
one. *Reopen:* a repository vendoring Go modules or crates (#121).

## Skipped, with rationale and reopen trigger

- **cargo-about and go-licenses** (#3416, #3446) — each writes a
  program's third-party notices by recognising licence texts, where a
  copy needs none recognised. Measured 2026-12-28. cargo-about 0.9.3,
  `generate --locked --fail`, on iiif-server for
  `x86_64-unknown-linux-musl`: for 6 of 198 crates, each of which ships
  its licence file, it put in SPDX's generic text, with no copyright
  line, said so at debug level alone and exited 0; 15 more on
  `x86_64-pc-windows-msvc`. It carries no `NOTICE` file. go-licenses
  2.0.1 leaves Go's standard library out on purpose, and called three
  of stele's modules unknown that ship a `LICENSE`. The toolchains list
  what is compiled in themselves, so `belt/release/notices.py` copies
  each package's own files, and no tool is added. *Reopen:* a tool that copies a
  package's own licence and notice files whole and fails on a package
  that has none.
- **Mutation testing of PL/pgSQL** (#1547) — no installable tool.
  Searched 2026-11-19, the web and GitHub: what exists is a tool for
  Oracle's PL/SQL (muPLSQL, a 2022 paper), a patent, and a SELECT-query
  mutator that is not published. PL/pgSQL is held by its coverage
  floor alone. *Reopen:* a maintained tool that mutates PL/pgSQL
  function bodies.
- **A property-testing tool inside the database** (#1547) — searched
  the same day: SqlProof is an early alpha that says not to rely on
  it, and pgTAP is example-based. A repository's PL/pgSQL is varied
  through its own language's property tests against the real
  database, which is that repository's work. *Reopen:* a maintained
  in-database property-testing tool past alpha.
- **Allstar / Minder** — continuous org-policy enforcement services.
  The org enforces settings as code (`belt repo-baseline`,
  org rulesets) and audits drift on Mondays with zero standing
  infrastructure. *Reopen:* drift the Monday audit structurally cannot
  see, or an org too large for a weekly sweep.
- **witness / Archivista** — in-toto attestation framework plus a
  standing attestation store. The GitHub attestation store already
  serves every consumer recipe, and Archivista is a service to keep
  up. *Reopen:* attestation needs the GitHub store cannot express
  (cross-org graphs, non-GitHub consumers at volume).
- **FRSCA / Tekton Chains** — a different build platform with signing
  in its control plane. The org's platform is GitHub Actions with the
  signer split providing the same property. *Reopen:* leaving GitHub
  Actions.
- **sigstore policy-controller** — admission control for Kubernetes.
  The org operates no cluster; verification happens at consumption via
  documented recipes. *Reopen:* an org-operated deployment surface.
- **cargo-audit** — skipped-subsumed: same RustSec DB, strictly a
  subset of `cargo deny check advisories`
  ([`dependency-track.md`](dependency-track.md), recorded verdicts).
- **cargo-msrv** — verifies (or bisects) a crate's declared minimum
  Rust version. Right about the thing that matters — one source of
  truth, no second pin to keep honest — and refused on the gate's one
  hard law: `cargo msrv verify` resolves the declared toolchain through
  rustup at run time, and nothing network-dependent belongs in `ci`.
  The org buys the same property with a pinned second toolchain and an
  agreement check (`lint:msrv`, above). *Reopen:* a verify mode that
  takes an already-installed toolchain and fetches nothing, or the org
  deciding a network fetch of a pinned, checksummed toolchain is not a
  network dependency in the sense the law means.
- **cargo-crev** — web-of-trust dependency review. Same boundary as
  cargo-vet below: with one maintainer the web has one node.
  *Reopen:* with cargo-vet.
- **cargo-vet + cackle** — the L4-track pair. The corrected record
  (#203): cargo-vet is **not** technically sequenced behind anything —
  it needs no vendoring and could run tomorrow. Its blocker is
  headcount: one maintainer becomes the auditor of last resort and
  Renovate queues behind a reading list
  ([`dependency-track.md`](dependency-track.md), #122). *Reopen:* a
  second maintainer.
- **reuse, adjudicated late and the lateness recorded** (#316): the
  scaffold cited "tool adjudication in #82" — a verdict never made, the
  cffconvert phantom class — and in the gap three compliance defects
  shipped past `lint:licence`, which proves only that a licence was
  chosen. Adopted at 6.2.0: PyPI-only (no aqua package), so the `pipx:`
  backend rides aqua-backed uv — the second documented exception to
  aqua-first after `cargo:` — with its own `charset-normalizer` extra,
  `extras = "charset-normalizer"` (macOS has no `file` bindings; the
  bare install crashes on import; a raw installer argument until
  #2498). Runs in the gate over a scratch tree
  of tracked files, deterministic and offline. Per-file SPDX headers
  are refused as a matter of design, not tooling: a file inherits the
  repo's `REUSE.toml` declaration, and a hardcoded header both
  overrides it and travels wrongly when the file is copied (#214).
  *Reopen:* an aqua package appearing, or a repo genuinely needing
  per-file licence variance.
- **Hypothesis, adopted for Python property testing (#1332,
  2026-11-17).** Property 3 of the testing standard (#1336), "varies its
  inputs", had a Rust leg and a Go leg and nothing for the canon's own
  language. Adopted at 6.170.15 as `pipx:hypothesis`, the sixth `pipx:`
  exception, after mutmut (#1354); PyPI-only, no aqua package. `abi3`
  wheels for macOS arm64 and x86_64 and manylinux x86_64 and aarch64,
  plus an sdist, published 2026-11-06 and so past the seven-day floor;
  one dependency, `sortedcontainers` (2.4.0 resolved). The first
  third-party library the belt's tests import, and only from `prop_*.py`
  files: a repository's `test` task never collects them, so its ordinary
  suites stay stdlib `unittest` and run on an interpreter with nothing
  installed, and `test:python-properties` reds a tracked non-property
  file that imports Hypothesis. #364's refusal of a test framework does
  not reach this: it refused one for code being ported away, and the
  ordinary suites still take none. The tool venv's interpreter is the
  belt's `python` pin, read from its `pyvenv.cfg` (`home =
  …/installs/python/3.15.2/bin`, `version_info = 3.15.2`) and asserted
  by both tasks against the repository's `python3` before anything runs.
  **Its hash and its dependency's are in `mise/pytest/uv.lock`,** the
  environment it moved to (#2498). As a `pipx:` tool it was locked by a
  version alone; that backend's entries carry a hash for each package too
  since #3618. The profiles are the belt's
  (`belt/testing/property_profiles.py`): the gate derandomizes with a
  bounded `max_examples`, no example database and no deadline, so two
  runs print the same bytes; the cron takes a random seed it prints
  first. A test restating a bound is refused. *Reopen:* an aqua package.
- **HypoFuzz, adopted for coverage-guided search over the Python
  properties (#3671, 2026-12-29).** Hypothesis draws and shrinks, and
  never asks which code an input reached. HypoFuzz runs the same tests,
  keeps an input that reached a new branch, and mutates it: what
  `audit:fuzz` and `audit:go-fuzz` do for Rust and Go. It closes the
  watch in #2182, a release that runs on the belt's Python. Measured on
  the belt's 3.15.3, macOS arm64:
  - **It is part of Hypothesis**, as the extra `hypothesis[fuzz]` at the
    belt's own pin (6.177.3), and gives the command `hypothesis fuzz`.
    Without the extra the command refuses to run. The `hypofuzz` package
    (26.12.1) says on import that it is no longer needed.
  - **The extra brings 27 packages** to an environment of pytest and
    Hypothesis alone: a web server for its dashboard, a formatter for the
    patch it writes, and utilities. The belt's lock gains 22, two of them
    (`cffi`, `pycparser`) for other platforms, since mutmut had brought
    the rest. All are locked by hash. They stay whole: the extra is
    Hypothesis's own unit.
  - **It runs the properties as they are**, collected by pytest, and it
    runs until it is stopped. It prints which tests it fuzzes and nothing
    of what it finds.
  - **What it finds is in Hypothesis's example database**, `examples` in
    the storage directory, each failing input with its reason and its
    traceback, and each test it could not run.
    `HYPOTHESIS_STORAGE_DIRECTORY` names that directory. On CI Hypothesis
    loads a profile of its own with no database, and the fuzzer then
    refuses to start, so the belt's `fuzz` profile names one.
  - **It runs none of pytest's hooks around a test**, only its fixtures.
    So what a test starts in is given by a fixture where the search is to
    see it too (#3881): the canon's is an autouse session fixture, set up
    before any other. The search itself runs in the job's environment, with
    no list of names taken out. Nor has it pytest's `tmp_path_factory` or a
    `request` to give a test: a property takes neither, and a fixture a
    property takes makes its directory with `tempfile`.
  - **So the search is three steps** in `belt/testing/property_runner.py`:
    start the fuzzer over the files on every core, end its session at
    `FUZZ_SECONDS`, and read its record. The record is the verdict. A
    fuzzer that ended early, or never reached a test, is red as well: one
    that reached none added no entry to the database. The gate, the random
    run and a mutation run still record nothing (#3374).
  - **It is a job of its own, on one runner, and its database is kept**
    (#3808, 2026-12-30), as the Hypothesis project runs it. Until then it
    was the second pass of each shard of `audit:python-properties`, and
    started from nothing every night. The fuzzer moves its time to the
    tests still finding new behaviour, which it can do only among the tests
    one session holds. The database holds the covering inputs, the failing
    ones and the progress, and a search tries what it holds first.
    `repo-deep-tests.yml` keeps it as the artifact `hypothesis-example-db`,
    Hypothesis's own name for it, whose newest one from the default branch
    `belt kept-examples` names. A developer reads it with Hypothesis's
    `GitHubArtifactDatabase`.
  - **A failing input stays in the database**, and every search tries it
    again until the code holds, when HypoFuzz marks it fixed. HypoFuzz writes
    an input's choices first and its observation second, and passes over a
    failure with no observation, so one whose search ended between the two
    would be red every night, whatever the code became. The belt moves it to
    the test's corpus, which every search replays: the next one records it
    whole while the code fails, and drops it once the code holds. A finding
    names it only where the test has no whole failure (#3882): HypoFuzz saves
    a failure shrunk before it deletes it unshrunk, so it can be a second copy
    of one already named. Refused: deleting it, since the next search might
    not find it again on code that still fails.
  - **The record is read, and nothing is run a second time** (#3806,
    2026-12-30). The tests are collected as the fuzzer collects them
    (`hypothesis.extra.hypofuzz.collection`), in a process of its own, and
    each is looked up in its database
    (`hypothesis.extra.hypofuzz.database`), the two modules its dashboard
    reads. Until then a pytest run tried the saved inputs again, and passed
    over every test that is not parametrized: HypoFuzz adds the node id to
    every test's key, Hypothesis's pytest plugin to a parametrized one's
    alone (HypothesisWorks/hypothesis#5114, #3799). Refused: giving that
    run the fuzzer's key, which copies an internal, and asking the
    dashboard's API, which has to be served.
  - **What it does not do:** it writes no property, and it varies nothing
    a property holds constant. An input that fails once and not again is
    red: HypoFuzz keeps it, unshrunk. One in the state fixed is not: the
    fuzzer tried it again, and it held.
  - **Refused:** the dashboard, a server nobody would read; the fuzzer on
    a pull request, since it is random and has no end; a database for each
    shard, since a file changes shard when the list changes; and
    `actions/cache` for the database, which shares its room with the gate's
    entries, and which `GitHubArtifactDatabase` cannot read.
  - **Atheris was weighed and not taken:** 3.1.0 has wheels for cp312 to
    cp314 only, and it needs a harness written for every entry point where
    HypoFuzz needs none.
- **fast-check, adopted for TypeScript property testing (#1549,
  2026-11-19), the repository's own.** The TypeScript half of
  property 3 (#1336), #1332's shape. The belt pins neither fast-check
  nor vitest: both are read from the repository's lockfile, the
  coverage leg's rule (#1357). The decision was how the seed reaches
  fast-check, and it was measured on monumental-archive at `f060c67`
  (vitest 4.1.12, `@fast-check/vitest` 0.5.0, fast-check 4.9.0 as
  its pnpm lockfile pins them, installed `--frozen-lockfile`):
  - fast-check 4.9.0 reads **no environment variable** (no
    `process.env` in its `lib/`); unseeded, every run is a fresh
    seed. Only `fc.configureGlobal`, inside the test process, sets it.
  - vitest **refuses a setup file on its command line**: `vitest run
    --setupFiles <f>` exits on `CACError: Unknown option
    --setupFiles`. Item 4(a) by flag is not available.
  - Item 4(a) **through a wrapper config works**, so it is the design
    and (b) is not needed: the leg writes, in a scratch directory, a
    config that imports the repository's own unchanged (a function
    config is called), adds the belt's setup file to `setupFiles`,
    narrows `include` to exactly the tracked property files, resets
    `exclude` to vitest's default and adds a JSON report, and hands it
    to the repository's vitest with `-c` and `--root`. Nothing is
    written into the repository. monumental-archive's real config
    (a custom sequencer, `globalSetup`, `include`) loaded through it
    intact. A project does not inherit root `setupFiles`, so the
    config with `test.projects` was at first refused by name; #2104
    (2026-11-26) replaced the refusal. The wrapper leaves `projects`
    untouched and adds a reporter whose `onInit` runs once, after
    vitest has resolved every project however it was declared (inline,
    a string, a glob), and appends the setup file to each project's
    `setupFiles` and resets its `exclude`, the root project included,
    so a config without projects takes the seed the same way and still
    has `include` narrowed to the tracked property files. With projects,
    the file filters put each property file in the project whose
    `include` matches it; one no project includes does not run, and
    `unproven` reds it by name. Measured on vitest 5.1.1 and
    `@fast-check/vitest` 0.5.0, two inline projects (one with a
    `globalSetup`) and a `"packages/*"` entry: each project's property
    printed `seed 1336`, the `globalSetup` ran, the orphan was red.
    `onInit` changing a project's config is not a contract vitest
    documents, so a file in the report that left no record of a
    property (below) is red by name. A Vite plugin's
    `configureVitest` reaches the root project only, and is refused.
  - The setup file must import what the repository locks: a bare
    `import "fast-check"` from it fails in that tree (`Cannot find
    package 'fast-check'`: pnpm keeps a transitive dependency off the
    top level), while the `fc` that `@fast-check/vitest` re-exports
    resolves and is the instance the tests use. The setup configures
    every one of the two that imports.
  - Behaviour, one probe property at 3 runs, examples printed by the
    property: seed 42 gave `9, -994490854, -1536816376` on two runs;
    seed 7 gave `-897639049, 922382085, 1907858427`. The global
    configuration reached all four forms the org writes —
    `test.prop` with a tuple and with a record, `fc.assert` on a
    property and on an async property. A failing property still throws
    fast-check's own report: counterexample `[10]` for `n < 10`,
    shrunk, with its replay path.
  - **The run is proven from what fast-check reports** (#3057,
    2026-12-24). At first the belt set a `reporter` that printed a line
    per property and `verbose: 2`, which keeps every example; fast-check
    5 has no `reporter`, so the lines went and the leg stayed green, and
    at 10,000 runs the kept examples held 122 MiB of heap against 28.
    Now the setup file installs one plugin (`fc.installGlobalPlugin`,
    fast-check's own mechanism since 4.10.0, kept in 5): it digests each
    example as it runs and keeps none, and appends one record per
    property to the file `ORG_PROPERTY_RECORDS` names (file, test, runs,
    seed, interrupted, digest, failed, replay path). The belt reds a
    record at another seed or run count than it dealt, an interrupted
    one, and a file with none, and prints each record as one line
    (`fast-check: <test>: <n> runs, seed <s>, examples <digest>`), so
    two gate runs of one commit print the same lines. A record is
    written before fast-check throws, so a counterexample outlives a
    vitest that dies later: the belt prints its replay parameters, and a
    vitest that left no JSON report is `the run did not finish`, not a
    counterexample. Measured through the leg on fast-check 5.0.1 and
    4.10.3, `@fast-check/vitest` 0.6.0, vitest 5.1.2: the same digests
    on both; a property under `fc.interruptAfterTimeLimit(100)` recorded
    21 of 200 runs, interrupted.
  - **A record names the test its property ran in** (#3107, 2026-12-24).
    At first the name was `expect.getState().currentTestName`, one value
    for the whole worker, set as each test starts: under
    `describe.concurrent` every record took the name of the last test
    started, and a replay line named a property that had not failed. The
    setup file now keeps each test's own context, in an
    `AsyncLocalStorage` that vitest's `aroundEach` enters around the
    test, and records its `fullTestName`, spelled as `currentTestName`
    was. Probed on vitest 5.1.2 and fast-check 4.11.0, three properties
    in one `describe.concurrent` (A holds and is slow, B fails, C holds),
    20 runs each, vitest naming B as the failure. Before, the records
    (digest, runs) were all C's: `d6021ed1` 20, `824f95c0` 20 and the
    failed `090b871b` 6. After, the same three in the same order are
    `side by side > C mid holds`, `side by side > A slow holds` and
    `side by side > B fast fails`, the failed one B's.
    A property in `beforeAll` left one record, `outside a test`, and two
    awaited together in one test left two under that test's name. The
    store is made once per worker, under a registered symbol on
    `globalThis`: with vitest's `isolate: false` the setup file runs
    again for each file a worker takes, while fast-check stays loaded
    with the first run's plugin. Measured through the leg on vitest
    5.1.2 and fast-check 5.0.1, one worker, `isolate: false`: a store
    made on each run left every property of every file after the first
    `outside a test`, and the worker's one store named each by its own
    test, as under the default isolation. The
    records come in the order the properties ended, so the belt sorts
    them by file, test and digest before it prints them.
  - **A shard is a share of the runs, not of the files** (#3057): a file
    cannot be split and its runs can. `ORG_SHARD=k/n` runs every
    property file at its share of the 200 or the 10,000, at the seed
    `k - 1` above the run's, in the gate and on the cron. A shorter run
    at one seed is the start of a longer one, so a shard's failure
    replays unsharded at the seed it printed.
  - A `*.prop.test.ts` file also matches vitest's default
    `*.test.ts` include, so a repository's own `vitest run` would
    run its properties a second time, unseeded, in the same gate.
    Ruled 2026-11-19 (on #1549): the gate leg asks vitest which files
    the repository's own config collects (`vitest list --filesOnly
    --json`, which evaluates the config and, measured on
    monumental-archive's, runs no `globalSetup`) and is red by name on
    any property file in that set, with the line to add:
    `exclude: [...configDefaults.exclude, "**/*.prop.test.*"]`. With
    that line the probe tree's leg held; without it the leg was red
    before running anything. Renaming properties outside the default
    include (`*.prop.ts`) and a lint reading the config as text are
    refused in the ruling.
  - The time bound is the belt's too (#2144, 2026-11-28): the cron's
    50 times the gate's examples met vitest's 5000 ms default per
    test, and an audit red on a timeout alone showed no
    counterexample. The wrapper's `onInit` sets each project's
    `testTimeout` to 0, beside the seed, so the job's end is the only
    bound, as `deadline=None` is for Python: the gate's job has a
    `timeout-minutes`, and a scheduled one has GitHub's six hours
    (#3161). Measured on vitest 4.1.12, fast-check 4.9.0,
    `@fast-check/vitest` 0.2.4: `testTimeout: 0` is no limit (a
    6000 ms test passed; unset, it failed at 5005 ms); `hookTimeout`
    still fired (`Hook timed out in 100ms`); a root `test.testTimeout`
    did not reach an inline project (failed at 5006 ms), while
    `onInit`'s did, with or without projects. Through the leg, a
    property at 1 ms an example passed the audit's 10,000 runs in
    11,795 ms, red at 5003 ms on the wrapper before; at 30 ms an
    example the gate's 200 passed in 6227 ms.
  The gate's seed is fixed (1336) at 200 runs; the cron's is fresh,
  printed first and taken from `ORG_PROPERTY_SEED` when set, at
  10,000. A property restating `seed`, `numRuns` or
  `configureGlobal(...)` is refused by `lint:typescript-properties`,
  as a restated bound is for Python, and so is a time a property sets
  itself: a vitest per-test timeout (`test()`'s third argument or a
  `timeout` option), `vi.setConfig`, and fast-check's `timeout`,
  `interruptAfterTimeLimit` and `skipAllAfterTimeLimit` (#2144). In
  fast-check 5 the first two are plugins and the third is gone, so
  `fc.timeout(...)` and `interruptAfterTimeLimit(...)` are refused too,
  with `installGlobalPlugin(...)`, `noGlobalPlugins` and
  `noDefaultPlugins` (#3057); so is a fast-check import outside a
  `*.prop.test.*` file. A second
  property library pinned by the belt, an unseeded gate, and a
  coverage-guided TypeScript fuzzer are refused in the issue.
  *Reopen:* vitest accepting `setupFiles` on its command line (the
  wrapper retires), or fast-check reading a seed from the environment.
- **proptest, adopted for Rust property testing (#1930,
  2026-11-21), the repository's own.** The Rust half of property 3
  (#1336), #1332's and #1549's split: a fixed seed in the gate, a
  drawn one on the scheduled run. The belt pins nothing: proptest is
  the repository's dependency, and its tests run in the repository's
  own `test` task, or in a pgrx extension's suite (`test:pgrx`, #3958).
  Measured on edtf `2fc6191`, its three
  `tests/props.rs` under cargo-llvm-cov: two runs as the gate ran them
  covered 2,192 and then 2,204 of 2,881 lines and reached different
  functions (43 and then 39 unreached); two runs with
  `PROPTEST_RNG_SEED=1` were identical to the execution count of every
  function. So the gate was not deterministic for a repository with
  proptest. Proptest 1.12.0 (what edtf and iiif-server lock), on
  scratch crates:
  - `PROPTEST_RNG_SEED=1` twice drew the same inputs; unset twice,
    different ones.
  - A seed written in the test (`rng_seed: RngSeed::Fixed(99)`) loses
    to the environment's: at seeds 1 and 2 the test drew different
    inputs. So no rule refuses a seed in code.
  - `PROPTEST_CASES=20` beats `ProptestConfig::with_cases(7)`. Raising
    it is not safe: at `PROPTEST_CASES=20000`, edtf's
    `masked_date_values_equal_brute_force` aborts with "Too many global
    rejects" (5,665 successes, 1,024 rejects), the reject limit being a
    fixed 1,024 whatever the case count. So the deep tests set no
    case count; their depth is a fresh seed every run.
  - A planted rare failure at 256 cases: seed 2 fails with
    `x = 91777`, twice the same; seeds 1 and 3 to 12 pass. With the
    regression file seed 2 wrote kept, seed 1 fails on `x = 91777`:
    the committed `*.proptest-regressions` line is replayed first.
  - `timeout: 5` in a test's config, with the `fork` and `timeout`
    features and a 60 ms body, fails; with `PROPTEST_TIMEOUT=0` it
    passes. Without those features the variable changes nothing.
  - `PROPTEST_RNG_SEED=notanumber` exits 0 with random inputs,
    silently. The belt's value is a number in both branches of its
    template, and the audit refuses a seed that is not a u64.
  - The variable is absent from proptest's
    `src/test_runner/config.rs` at v1.4.0, v1.5.0 and v1.6.0 and
    present from v1.7.0 (read at each release tag): hence the lint.
  - Through mise 2026.11.8, the two `[env]` lines in a scratch copy of
    the belt: `mise run test` twice drew seed 1's inputs; a
    `PROPTEST_RNG_SEED=2` the caller exported changed nothing; a
    scratch `audit:rust-properties` printed two different seeds and
    drew different inputs; `ORG_PROPERTY_SEED=2` twice drew the same.
  - edtf's whole `test` command, built, at seed 1: 14 s on the Mac.
  - A property inside a Postgres server (#3958), by pgrx 0.20.1's own
    runner (`pgrx_tests::proptest::PgTestRunner`) in a scratch crate at
    Postgres 18, failing on its first input: the backend read
    `PROPTEST_RNG_SEED` from its environment, `audit:rust-properties`
    at `ORG_PROPERTY_SEED=7` twice drew 12433080904462569883 first, at 8
    1403964567936773958, and `mise run test:pgrx` with none drew at
    seed 1. No regression line was written: the runner takes proptest's
    default configuration, which names no source file.
  The belt's `[env]` sets `PROPTEST_RNG_SEED` from `ORG_PROPERTY_SEED`,
  `1` when unset (every gate run), and `PROPTEST_TIMEOUT=0`.
  `audit:rust-properties` draws 64 bits, prints the seed first and
  runs `mise run test` and then `mise run test:pgrx` under it, both
  whatever the first ended with; proptest's own line for a failure in
  `test` is committed with its fix. The line is a seed, not the input,
  replayed while the test keeps its path and its strategy (#3646), so an
  input that has to keep holding is a test of its own. Refused in the
  issue: a naming rule and a gate leg of their own (they would leave the
  Rust coverage leg's run), a larger case count on the scheduled run, a
  rule refusing a seed or case count in a test, each repository setting
  its own seed, a random seed in the gate, and running only the property
  tests on the scheduled run. *Reopen:* proptest dropping or renaming
  `PROPTEST_RNG_SEED`, or a reject limit that scales with the case
  count.
- **atheris, refused (#1332, 2026-11-17).** The one Python fuzzer
  Scorecard's `Fuzzing` check detects (the literal `import atheris`,
  ossf/scorecard `checks/raw/fuzzing.go`). It cannot be installed
  where the belt runs: 3.1.0 ships three wheels, all
  `manylinux2014_x86_64`, for cp312, cp313 and cp314, and no sdist
  (PyPI, read 2026-11-17) — none for the belt's Python 3.15, and none
  for macOS at all. ClusterFuzzLite is refused with it: it runs
  atheris in Google's Linux images, CI-only and network-bound, and a
  ClusterFuzzLite config kept only so Scorecard detects it would be
  buying the number (#1336). Scorecard `Fuzzing` therefore stays 0 by
  choice; the inputs are varied by Hypothesis, and by coverage under
  HypoFuzz (#3671), which Scorecard does not read for Python.
  *Reopen:* an `abi3` or cp315 wheel plus a macOS wheel.
- **cargo-fuzz's sanitizers — REOPENED AND ADOPTED, 2026-08-16 (#445).**
  This entry read "deliberately `--sanitizer none` on the pinned STABLE
  toolchain (#316)", on the reasoning that ASan needs nightly and a
  nightly in the gate means either a second toolchain pin or mid-run
  rustup, both refused. The reasoning held; the conclusion was drawn one
  step too wide. **`-s address` is cargo-fuzz's own DEFAULT**, so the org
  was running the tool below its default rather than below its maximum —
  a harder thing to justify. What resolves it is splitting by task class
  rather than by tool: `lint:fuzz-build` stays in the gate, on stable,
  `-s none`, proving that targets still COMPILE — a compile check
  needs no sanitizer — while the sanitized run moves entirely to
  `audit:fuzz` in the deep tests, where fuzzing already belonged.
  (Since #1889 the gate also holds the corpus the cron starts from:
  every target needs a tracked file under `fuzz/corpus/<target>/`, and
  `lint:fuzz-build` replays each once, `-runs=0`, from a scratch copy.
  The contract had been a sentence in `audit:fuzz`'s comment, and six
  of seven Rust targets were fuzzing from an empty corpus, green.) The
  gate therefore never sees a nightly, and the second toolchain lands
  only in repos that actually fuzz, declared in their own mise.toml.
  Measured before adopting: mise holds and locks both toolchains
  (`rust = ["1.97.1", "nightly-2026-07-20"]`), `RUSTUP_TOOLCHAIN`
  selects between them without fighting mise, and the lab's real target
  ran 11.7M executions in 13s under ASan. `--careful` rides along (std
  rebuilt with debug assertions and extra const-UB checks). Costs, stated
  plainly: a dated nightly is **581 MB** beside stable's 1.9 GB and
  cannot be Renovate-bumped, making it the one hand-maintained version
  pin in the org. Bare `nightly` is refused outright — a moving channel
  is not a pinned input. The `cargo:` backend remains a documented
  aqua-first exception: version-pinned, no attestations. *Reopen:*
  cargo-fuzz shipping sanitizer support on stable, which would delete the
  nightly entirely.
- **kcov (bash coverage for the canon)** — skipped. The instinct was
  right (#316 addendum: `lint:source-attest` then executed the
  source-attest scripts end-to-end, so instrumenting what runs beat
  adopting a test framework; the task re-tested stele once the scripts
  moved there, and was deleted by #2340) but the tool fails the belt's
  priors on every axis: source-only distribution (v43 ships no binary
  assets), not in aqua, ptrace-based and Linux-only — a coverage number
  the gate could never reproduce locally on macOS. The field is
  exhausted, not merely unsurveyed: shellspec's `--coverage` **is** kcov
  underneath, bats has no coverage mechanism at all (the standard
  pairing is bats + kcov), and bashcov needs a pinned Ruby runtime and
  gem distribution — a worse supply chain than kcov, not a better one.
  **This is blocked, not permanent** (#347). The distinction matters
  and was previously stated the wrong way round: the canon's coverage
  was recorded as "exemplary, no data by construction — a stated
  condition, not deferred work", which reads as a ceiling chosen
  rather than one imposed. A verdict carrying a live reopen trigger is
  blocked work. Consequences, stated so they are not rediscovered:
  Best Practices **Silver** wants ≥80% statement coverage and **Gold**
  90% branch coverage, so the canon cannot earn those criteria until
  this unblocks; the same applies to signer, and not to release-lab,
  which is Rust and measures coverage today. The canon's codecov
  shield was **removed** in #347 rather than left reading "unknown"
  forever — it implied the canon is untested, when what is missing is
  measurement and not tests (`lint:source-attest` then drove the real
  emitter scripts end-to-end against recorded fixtures every commit).
  Removing the shield does not soften the verdict; this entry is where
  it survives. **Resolved by relocation, 2026-08-19 (#392 shipped;
  close-out #398):** the bash whose coverage was unmeasurable no
  longer exists — the logic lives in stele, where `go test -cover`
  supplies the number, `.coverage-floor` ratchets it (≥ 90 committed,
  ~98.6 measured) and the codecov shield renders it. The reopen
  trigger fired the way the 2026-08-15 amendment predicted, with one
  correction to that prediction: the number lives in the tool's repo,
  not this one. The canon tree retains orchestration-only shell
  (one-line task bodies and workflow steps) and its Python belt
  helpers, so the canon takes no `.coverage-floor` and no shield: a
  coverage number over a workflow tree would measure nothing.
  **Amended 2026-08-20 (#576):** the clause that used to sit here — two
  helpers, "no unit-testable corpus of its own" — was true of a
  100-line skip emitter and a shell extractor and stopped being true
  with a 700-line belt helper of manager walks and template
  resolution (#576, deleted by #2235). It had a test file,
  42 stdlib-`unittest` table tests reached by the gate through the
  ordinary `ci` contract (a repo-level `mise.toml` defining `test`,
  which `ci` collects optionally). Nothing joins the belt to run them:
  #364 refused a test framework because adopting one is a further thing
  to port, and that reasoning bites a new dependency, not the batteries
  inside the pinned interpreter. The suite is checked against mutation
  rather than trusted — eight deliberate defects introduced one at a
  time (a fallback where the code must hard-error, indirect Go requires
  counted, a digest measured at its 40-character pin, a `>=`/`>`
  boundary slip, `matchManagers` ignored, growth applied to a
  fixed-width pseudo-version, JS named groups left untranslated, and an
  absent belt config defaulted), all eight caught. The coverage
  criteria are unaffected: there is still no measurement, only tests. The
  Best Practices coverage criteria are re-answered on that basis in
  [best-practices.md](best-practices.md).
  Note what was **revoked** here: this entry previously recorded a
  separable half — that bats and shellspec are both aqua-backed and
  belt-clean, so adopting a bash test framework was not blocked by any
  of this. That standup (#364) is closed and both tools are refused. A
  test framework for code that is being ported is a fourth thing to
  port, and in Go the question is `go test`. The defect class #364
  named — skip-clean guards are the least exercised code in the org and
  a guard that skips when it should run looks exactly like success —
  is real and survives its closure, carried into #392 as a table-test
  requirement.
  **Amended 2026-08-21 (#652):** two defects in the number itself,
  both measured on stele. The floor was a HAND-TYPED number the
  ceiling could drift away from: 98.6 on 08-18, 92.1 two days later
  with four features landed, nothing red and nothing noticed — the
  floor never moved, the ceiling fell into the headroom. And the Go
  leg ran `go test ./...` with no `-coverpkg`, so a statement
  exercised only by a neighbouring package's tests scored uncovered
  and the gate enforced a number below what the tests prove: measured
  94.9 without the flag against 95.4 with it, 0.5 points and 51
  statements. Both are closed by making the floor DERIVED STATE —
  `belt/coverage_floor.py` re-derives it at every release as
  `measured - 2`, it only rises, a release measuring below
  `floor + band` fails loudly, and a hand edit that disagrees with the
  file's own record is refused as drift rather than repaired (since
  #1786 the floor is capped at 90 and the release holds the floor
  itself, the gate's line, not `floor + band`). The
  measurement moved to `mise/coverage-measure.sh`, shared by the gate
  and the release path so the two cannot enforce and derive from
  different flags. Adoption stays opt-in and is now a measurement
  (`mise run coverage:adopt`), not a guess. Tested the way #576's
  helper is: `tests/test_coverage_floor.py`, 33 table rows over every
  guard branch in both directions, mutation-checked with seven
  deliberate defects (the drift check disabled, the ratchet disabled,
  the ratchet loosened by a band, `--adopt` honoured everywhere,
  rounding turned half-up, the weakest leg turned into the strongest,
  and a malformed measurement skipped instead of refused) — all seven
  caught.
  **Amended 2026-08-24 (#772): the release path is tested, and the
  boundary of what that claim covers is three-way.** `release/` had no
  tests at all until #816, and the edtf import (#669) found three
  untested assumptions in a row, each on `main` after a merge. The
  answer is the same shape as the two amendments above — stdlib
  `unittest` table rows reached by the ordinary `ci` contract, no tool
  adopted — and the line it draws is:
  - **In the gate, deterministically:** every pure decision. The
    predecessor search over a recorded forge listing
    (`tests/unit/release/test_generate_pgrx_upgrade.py`, including the
    three tag histories an import can arrive with); the derive-notes input
    contract and `belt prepare-release`'s own tree refusals
    (`test_prepare_release.py`); the upgrade-script generator's whole
    statement-classification table and its psql-guard arithmetic
    (`test_upgrade_script.py`); and the applicability and
    input-validation branches of `belt rust-build`, `belt record-draft`,
    `belt derive-coverage-floor`, `belt release-pr` and
    `belt tag-release` (`test_rust_build.py`, `test_record_draft.py`,
    `test_coverage_figures.py`, `test_release_pr.py`,
    `test_tag_release.py`). Mutation-checked,
    not trusted: eight deliberate defects in the generator, each caught
    by the row that claims it.
  - **Server truth, from the generator's own proof stage.** A linter
    can say a line is 84 columns; it cannot say whether PostgreSQL
    will load the file. #792 is the proof — the three-line guard
    passed `lint:sql` and canon v1.58.2 shipped it, and the server
    rejects a bare `\quit` line because the extension loader ignores
    only lines beginning with `\echo`. That question is answered by a
    real server on every pgrx Release PR, before any tag: the
    `upgrade-proof.sh` stage of `belt generate-pgrx-upgrade` installs the
    previous release's tarball, lands the derived script over it, runs
    `ALTER EXTENSION UPDATE` and compares the catalog with a fresh
    install. It is what refused the three-line guard — edtf's release
    run 32517990596 failed on `syntax error at or near "\"`, no tag
    was minted, nothing published (#801) — and the gate already reds
    on that shape without a server: with the generator emitting the
    v1.58.2 guard, five rows of `test_upgrade_script.py` fail, the
    byte-for-byte reproduction of `lab_pg--0.27.0--0.28.1.sql` and the
    one-line guard row among them (measured for #1807). A server
    oracle in the canon's own gate was probed and refused on
    2026-11-20 (#1807): it works — Postgres 18.7 from
    `aqua:theseus-rs/postgresql-binaries`, a temporary cluster with
    `extension_control_path`, loads the current guard and rejects the
    v1.58.2 one in a second, no container — but it needs a Postgres
    pin and a root `mise.lock` in a repository whose `mise.toml`
    carries no `[tools]` on purpose, a 263 MB install, and it would
    only move an existing red from the next pgrx Release PR to the
    canon's pull request. A belt pin was ruled out by #813: belt tools
    install in every repository.
  - **Full-width integration stays release-lab's.** The candidate
    package build, the ALTER EXTENSION round trip against a live
    catalog, and the five artefact classes across PG 14–18 are proven
    where they always were. Nothing here replaces a lab run; what it
    replaces is discovering a pure input-to-decision bug by spending a
    version number.
  Fixtures are real captures, and where history offered nothing they are
  mutations of one: the pgrx schemas are `cargo pgrx package` output
  extracted unedited from published release-lab tarballs, so
  `.sqlfluffignore` carries them as the generated transcripts they are,
  while the derived upgrade script beside them stays in `lint:sql` —
  #792's ruling (a), that the org's derived files meet the org's own
  rules, held to rather than asserted.
  **Amended 2026-11-17 (#1331): the Python half is measured, and the
  canon takes a floor.** The 2026-08-19 sentence above — that the canon
  "takes no `.coverage-floor` and no shield" because "a coverage number
  over a workflow tree would measure nothing" — stopped describing the
  tree: on 2026-11-16 it tracked 62 Python files (25,610 lines, 41 of
  them `unittest` suites over three roots) against 32 shell files
  (5,626 lines). The canon is a Python codebase with a real test corpus,
  and the machinery could not measure it because every `coverage:*`
  task skipped without `Cargo.toml` or `go.mod`. coverage.py joins the
  belt (`pipx:coverage`, the fourth `pipx:` exception; a measurement
  tool, not a test framework, so #364's refusal does not reach it — the
  suites stay stdlib `unittest`), and `mise/coverage-measure.sh` gains
  a `python` leg: the repository's own `test` task, run under coverage
  with every child `python3` measured, printing `python <percent>`
  (statements) and `python-branches <percent>`. The floor is a minimum
  both hold. Applicability is "tracks `*.py` and defines `test`",
  answered once by the script's `probe` for all three tasks and the
  release path. Measured on the canon at this change: python 93.17,
  python-branches 89.32 with child processes measured, against
  92.45 and 88.66 with the unittest runners alone (3,021 statements,
  1,200 branches; test files omitted, since a suite executes itself
  completely by construction). The canon adopted on 2026-11-18, after
  the release that carried the leg and its upload: 94.9 statements and
  91.1 branches, `.coverage-floor` 89.1, the codecov shield rendered.
  **The bash half is unchanged and still blocked**: kcov is v43 with
  no binary assets and not in aqua, the trigger above stands, and the shell stays
  unmeasured — the floor covers the Python legs only. Rejected, so it
  is not re-proposed: stdlib `trace` (no Codecov format, an order of
  magnitude slower, no branch coverage), and waiting for a bash tool
  before measuring anything.
  **Amended 2026-11-26 (#2090): fuzz targets leave the floor.** #1896
  made every fuzz target a leg of `.coverage-floor`: the line coverage
  of replaying its committed corpus, held in the gate. The figure's
  denominator is every tracked line the target links, most of which it
  can never call, and nothing the belt builds can tell the two apart
  (probed on cargo 1.97.1, cargo-fuzz 0.13.2: `cargo fuzz coverage` and
  `cargo fuzz build` both keep a function nothing calls). So the figure
  moved with the crate, not the corpus. Measured in edtf on 2026-11-23:
  constructors and accessors a parser cannot reach took `fuzz-parse`
  from 58.0 to 54.2 against a floor of 56.0, red, while the parser's own
  file moved 98.4 to 97.7; a test-only module compiled under
  `cfg(fuzzing)` dropped two targets below their floors, re-set by hand.
  A fuzz line had no reset form, so the only route was deleting it and
  adopting again, which records nothing. The gate now measures no fuzz
  target and the floor holds no fuzz line; one left in a floor file is
  refused by name. `lint:fuzz-build` still builds every target and
  replays its corpus. Depth is the fuzz search's (#1897): it compares
  two measurements of one commit, so the denominator cancels, proposes
  every input that reaches new code, and prints each target's figure as
  information. Rejected, so it is not re-proposed: a `reset:` form for
  fuzz lines, counting only reached functions or files (rot drops from
  both sides and goes unseen), the linker's reachable set (probed: it
  keeps unreachable functions), a second instrumented build against the
  base commit in the gate, and documenting delete-and-adopt.
- **TypeScript coverage (#1357)** — measured with the runner the
  repository already has, never a tool the belt pins. The `typescript`
  leg of `belt coverage-measure` applies where a tracked root
  `pnpm-lock.yaml` pins vitest, and reads that vitest's run under the
  coverage provider the same lockfile pins (`@vitest/coverage-v8` or
  `-istanbul`), printing `typescript <lines>` and
  `typescript-branches <branches>`; the floor holds both.
  `belt/coverage_js_runner.py` reads the provider from the lockfile, so
  the version is the repository's. A lockfile with vitest and no
  provider reds with the remedy (add the provider at vitest's version),
  and two providers red rather than being chosen between. The leg
  passes only the
  provider, the `json-summary` and `lcov` reporters and a report
  directory of its own; what the suite includes is the repository's
  vitest config. One consequence, measured from vitest 4's own CLI:
  without `coverage.include`, vitest counts only the files a test
  loaded, so a file no test imports is invisible rather than uncovered
  — a repository adopting the floor sets `coverage.include` over its
  sources. The upload is the measured run's lcov, as
  `lcov-typescript.info` (`lcov.info` is the Rust leg's). Proven on
  monumental-archive, the org's only TypeScript, by that repository's
  own adoption change on top of Renovate's pin bump
  (monumental-archive/monumental-archive#365); its counts live there,
  not here. **Rejected, so it is not re-proposed:** c8 or nyc pinned by the
  belt beside the runner — two instrumentations of one suite, and a
  provider version the belt would own where the repository's lockfile
  should.
  **Amended 2026-11-18: the run measured is the `test` task's own**
  (#707: the suite measured is the suite the gate runs), where the
  first build ran vitest's whole configured suite. A vitest tree with
  no `test` task skips clean, as a Python one does.
  **Amended 2026-11-26 (#2105): the run measured is the `test` run
  itself.** The leg runs nothing: the repository's test command runs
  through `measured` (`… measured pnpm exec vitest run`), as every
  other language's does, and `measured` appends the coverage flags to
  that run, so the suite runs once per gate, not twice. vitest's
  coverage has no environment switch, so `measured` reads its own
  arguments: the first whose basename is `vitest`, behind nothing but
  `pnpm` or `pnpm exec`, is the run (`run` inserted where it has
  no subcommand), and the reports go to the run's `typescript`
  directory, which the leg reads. A coverage flag of the command's own,
  and a second vitest run in one test run, are refused by name (the
  leg measures one suite; several are vitest projects). A floor
  recording the leg with no report there is red, naming the remedy.
  The figures do not move: the flags are the ones the leg passed, to
  the same command. **Rejected, so it is not re-proposed:** a
  `vitest.config.ts` switch read from the environment (every repository
  would carry the belt's mechanism), keeping the second run and caching
  the first (two runs can differ), a `vitest` shim first on PATH
  (`pnpm exec` puts `node_modules/.bin` first, so the shim never
  runs), and merging several vitest runs' reports (vitest's own
  answer to several suites is projects, in one run with one report).
  **Amended 2026-12-05 (#2407): one reports directory per vitest
  task.** A repository may split its suite into tasks of its own
  (#2160), so `measured` writes each task's reports in a directory of
  the task's own under the run's `typescript` (the task's name,
  percent-encoded: an artifact's path takes no colon), and
  coverage-merge and the leg read every one: one figure, summed over
  the tasks, as the gate's rows already were. A second vitest run
  inside one task is still refused by name: one task is one suite,
  and a second is a task of its own or a vitest project. **Rejected,
  so it is not re-proposed:** lifting the refusal with no per-task
  directory (two runs would overwrite one report, and the figure would
  be the last suite's).
  **Amended 2026-12-24 (#3084): pnpm's lockfile alone.** pnpm is the
  org's JavaScript package manager and vitest its test runner, so
  `belt/pnpm_lock.py` reads the root `pnpm-lock.yaml` for every leg
  that asks, and no other lockfile and no `package.json` is read. A
  tree that pins no vitest there has no typescript leg; another runner
  is no longer named and skipped. **Rejected, so it is not
  re-proposed:** one shared list of four lockfiles (it keeps three
  package managers nobody uses), and refusing another manager's
  tracked lockfile (a check on what the org writes itself guards
  nothing).
- **PL/pgSQL coverage (#1547)** — measured with plpgsql_check, which
  the repository's test stack loads and the belt does not. The
  published image carries the extension's files and loads nothing
  new; a consumer's tests start that image with its own command plus
  `plpgsql,plpgsql_check` appended to `shared_preload_libraries` and
  `plpgsql_check.profiler=on`. The database lives only for the suite,
  so the reading is taken inside it: the repository's `test` command
  runs through `measured`, which sets `ORG_PLPGSQL_COVERAGE`
  naming a directory of reports, and the repository's teardown calls
  `belt plpgsql-coverage collect <conninfo>` before it stops each
  database; the leg then calls `totals` on the reports the teardowns
  wrote. A report written is the leg's answer; the leg searches no
  file. **Amended 2026-12-10 (#2169): branches merge too, exactly.**
  plpgsql_check 2.12.0 added `plpgsql_profiler_function_branches_tb`
  (okbob/plpgsql_check#232, from the org's request #231), one row per
  branch: `stmtid`, `branch_num`, `branch_kind` and `exec_count`; the
  org's database image installs 2.12.1. Each report now records every
  function's branch rows, and `totals` merges them as it merges
  statements: by signature, it takes the union by `stmtid` and
  `branch_num`, and a branch is covered when any database took it.
  `plpgsql-branches` is taken branches over all branches, exact over
  any number of databases, so the leg is held to its floor in every
  run and `not-held` is gone, from the reader and from
  `coverage_floor.py` alike. Measured on the pinned image: the rows are
  exactly the branches `plpgsql_coverage_branches` counts (an IF's
  then, each elsif and its else, implicit or written; a CASE's whens
  and its else; a loop's body; a block and each exception handler),
  and a function with no branch has no row. So the one-database figure
  is a count too, not statement-weighted, and the reader no longer
  asks for either fraction; the statement figure was already
  executed over all statements. **Amended 2026-11-28 (#2163): every
  test database, merged.**
  The first build read one report per run, and each teardown's
  `collect` replaced the last, so a suite with a database per test
  file was measured on whichever teardown ran last, and every function
  run only in the others read 0% with nothing naming why
  (monumental-archive/monumental-archive#520). Now each `collect`
  writes a file of its own, created exclusively, and each report
  records, per function, the ids of the statements that ran
  (`exec_stmts > 0`) and a digest of the function's source. `totals`
  merges the reports by signature (the oid differs per database) and
  takes the union of the ids: a statement is covered if any database
  ran it. A signature whose body differs between databases is refused
  by name. After the merge, a function none of whose statements ran in
  any database is red by name, whatever the total (the owner's ruling
  of 2026-11-27). Branches did not merge then (#2169 since merges
  them): two probes on the pinned
  2.10.16 measured that `plpgsql_profiler_function_statements_tb`
  carries `parent_stmtid` and `block_num` but no `parent_note`, so an
  `IF … ELSE` and an `IF … ELSIF` with its implicit else give
  identical rows, an empty branch leaves no row, and the implicit else
  needs `exec_count_cond_err`, which no column returns; and that the
  shared profile is keyed by `db_oid`, so it never unions across
  databases, even template clones with identical oid, xmin and ctid.
  No release through v2.11.1 exposed branch membership. So with one
  report the branch leg was held as below; with more than one it
  printed `plpgsql-branches not-held` and the highest fraction one
  database read per function as a lower bound, and `coverage:check`
  held nothing against it, until #2169. Rejected:
  that highest fraction as the enforced figure (it undercounts whenever
  two databases took different branches), a branch derivation from
  the statement tree, the shared profile, holding the leg red until
  upstream changes, and requiring a suite to use one database. The
  leg's own tests run on the org's database image, digest-pinned in
  `docker/plpgsql-coverage-image.toml` and moved by Renovate.
  **Amended 2026-11-26 (#2106): the extension ships in the
  image, loaded by nothing.** The first build kept a coverage
  extension out of the published image as a test tool and had each
  consumer's tests build a layer over it adding the distribution's
  package, which cost 38–53 s per uncached test run (measured below).
  The property that rule protects is that production does not load a
  test tool, not which files are on disk:
  monumental-archive/monumental-archive-db#86 measured the package at
  786 kB with no new dependency, and a start as shipped loads nothing
  new, so the image carries the files and only a test start preloads
  them. The same amendment drops a walk of the `test` task that #1667
  had already replaced with `measured`.
  **Amended 2026-11-20 (#1666):** the first
  build switched the leg on wherever any tracked file carried the
  `LANGUAGE` clause, so a README or a fixture reddened a gate, and
  narrowing that search to `*.sql` would have missed functions declared
  inside another language's source or created at run time. Instead the
  floor records the legs it holds (`# legs:` in `.coverage-floor`,
  written by every derivation): a recorded leg that reports nothing is
  red by name, a measured leg not yet recorded is held and joins at the
  next derivation, and a leg leaves the record only through
  `# dropped: <leg> <reason>`. `coverage:adopt` always runs the `test`
  task, which is how a repository's PL/pgSQL leg is first found and
  recorded; a floor with no `legs:` line demands nothing until its
  next derivation writes one. Rejected, so it is not re-proposed: a
  `*.sql` search or a deny-list of prose, a search for the teardown's
  call, "no report means not applicable" with no record, a leg list in
  each repository's own configuration, and parsing SQL out of other
  languages' source. The helper lists every
  PL/pgSQL function outside the system schemas that no extension owns,
  asks `plpgsql_coverage_statements` and `plpgsql_coverage_branches`
  for each, and the leg prints `plpgsql <percent>` and
  `plpgsql-branches <percent>`; the floor holds both. Adoption is that
  one teardown call plus the floor. The belt pins no client: it is
  `psql` on `PATH` unless the call names another after `--` (#2114),
  as a repository whose test database runs in a container does:
  `collect <conninfo> -- docker exec -i <container> psql`.
  Measured 2026-11-19 on the proving repository's runner gate, two
  runs per setting (monumental-archive/monumental-archive#373):
  the layer builds from PGDG's `postgresql-18-plpgsql-check`
  2.10.16-1.pgdg13+2 for the image's Postgres 18 (amd64 and arm64
  both carry it), uncached in 38–53 s; a probe function never called
  reads statements 0 and branches 0, and the same body driven down
  both arms of its `IF` reads 1 and 1; the suite read 43.7 s and
  45.6 s with the profiler on against 33.7 s and 37.9 s with it off,
  about +9 s or +25%. The package is 2.10.16 where upstream is at
  2.11.0; both coverage functions and the profiler exist at 2.10.16,
  and the installed extension reports `extversion` 2.10. Three
  readings set the refusals. The functions return a fraction, not a
  percentage. With the profiler off every function reads 0 called or
  not, and one with no branches reads branches 1, so an off profiler
  is refused by reading the setting, never measured as 0%; a profiler
  missing from `shared_preload_libraries` is refused too, because its
  profile is per session and the teardown's session sees none of the
  suite's. postgis owns 22 PL/pgSQL functions in a non-system schema,
  which is why extension members (`pg_depend` `deptype 'e'`) are
  excluded. A function the extension cannot read is listed with its
  error and reds the leg; it is never dropped from the total.
  `plpgsql` is exact: executed statements over all statements, the
  statements being the extension's own denominator, the rows of
  `plpgsql_profiler_function_statements_tb`. `plpgsql-branches` was
  **statement-weighted** until #2169: the extension returned each
  function's branch fraction without the branch count behind it, so
  each fraction was weighted by its function's statement count. A
  branch-free function (fraction 1 with no `IF`, `CASE` or loop) read
  1 whether or not it ran and was left out of the branch total; one
  whose only branches were exception handlers, all taken, was read the
  same way and left out. The leg's log lists every function's
  figures beside the totals, so the totals can be checked by hand.
  The two legs have no upload format (plpgsql_check numbers lines
  within a function, not a file): the report step names them and never
  counts them as writers, so a tree whose only legs are these uploads
  nothing and the badge job skips. The `test` task runs once for every
  leg that reads it: `coverage-measure.sh` walks it and its depends
  (depends first, each task once, each script from its own task's
  `dir`) and runs that walk under the union of the selected legs'
  variables. The python leg reads the same run, so a `test` task whose
  suite sits in a depend now has that depend measured for Python too,
  where it used to run the task's own `run` alone.
  *Reopen the weighting:* plpgsql_check exposing its branch counts,
  which 2.12.0 did; #2169 replaced the weighting with the count.
  **The static check (#1605) rides the same report.** In the same
  teardown call and session, the helper asks
  `plpgsql_check_function_tb` about every listed function (a trigger
  function against each table its triggers sit on, since its `NEW` and
  `OLD` are that table's rows) and writes the findings beside the
  coverage reading; the reader reds every finding by function and line
  before it judges the floor, and refuses a reading with no findings
  answer. There is no second variable, report or record line. Measured
  2026-11-20 at 2.10.16 on the proving repository's runner gate: the
  checks and their defaults are `fatal_errors` (on), `other_warnings`
  (on), `extra_warnings` (on), `performance_warnings` (off),
  `security_warnings` (off) and `compatibility_warnings` (off), with
  `all_warnings`, `without_warnings`, `use_incomment_options` (on),
  `incomment_options_usage_warning` (off) and `constant_tracing` (on)
  beside them. The belt turns every check on and fatal errors off, so
  every error is reported rather than the first. Observed, by check:
  fatal errors, a missing column (level `error`, SQLSTATE 42703);
  other warnings, an unused variable (level `warning`); extra warnings,
  unreachable code (level `warning extra`); performance warnings, a
  routine marked `VOLATILE` that could be `IMMUTABLE` (level
  `performance`, no line); security and compatibility warnings
  reported nothing on the probes or the proving repository. Every
  level is red: a check is on so that what it reports is held. The
  proving repository: 78 checks (six trigger functions across their
  tables), one finding, an extra warning; its detail is that
  repository's own issue. Suppression: an in-comment option in the
  function body, `-- @plpgsql_check_options: <check> = false`, turns
  that check off for that function, and holds with every check asked
  for (measured); it is the only suppression. The helper reads each
  function's source from the database (`pg_proc.prosrc`, never a
  tracked file) and records every options line that turns a check off;
  the reader prints every suppression on every run, by function and
  line, and reds one whose options line has no comment line directly
  above it saying why. A line that only turns checks on is not a
  suppression; `without_warnings = true` is one. The positional pragma
  `plpgsql_check_pragma('disable:<check>')` did not suppress a finding
  in a declaration before it (measured), and is not the mechanism.
  **Rejected, so it is not re-proposed:** adding the extension to the
  published database image (a test tool in a production image); a
  report the repository computes itself (the number would be the
  repository's claim, not the belt's measurement); pgTAP (a test
  framework, where this is a measurement of the tests a repository
  already has); for the branch total, an unweighted mean of the
  functions' fractions, the lowest function's figure, and a branch
  count parsed from the function source (a second PL/pgSQL parser
  beside the one the extension already is).
- **Rust branch coverage in the gate** — skipped, for now
  (#1359, 2026-11-17). `cargo llvm-cov --branch` needs a nightly
  toolchain: measured 2026-11-17 on a one-function crate, the dated
  nightly `nightly-2026-07-20` reported 4 branches, 1 covered (25%),
  while stable 1.97.1 refused the flag and stable without it reported
  a branch count of 0 and a percent of 0. A second instrumented test
  run on a nightly would double a Rust repository's test time on every
  pull request and put a nightly in the deterministic gate, so the
  gate keeps its line leg and the branch figure is measured in the
  deep tests: `audit:coverage-branches` in `repo-deep-tests.yml`, on the
  nightly the repository already declares as `FUZZ_TOOLCHAIN` (no new
  toolchain), with its own build over the workspace, the pgrx
  extensions held out as the `rust` leg holds them (one function in
  `mise/coverage-measure.sh`; #1653 took the `rust` leg onto the
  repository's own run, which a nightly build cannot share). Its floor is a second
  line of `.coverage-floor`, `rust-branches <percent>`, derived by
  `coverage:adopt` from a measurement under the same law and band as
  the main floor; the release path carries it unchanged, since it
  measures on stable. A repository with no such line, or no
  `Cargo.toml`, skips clean. A measurement with no branches at all is
  refused rather than floored, because 0 of 0 is what an
  uninstrumented run reports. Rejected, so it is not re-proposed:
  waiting for branch coverage on stable, which has no date. *Reopen:*
  `--branch` working on a stable toolchain — then the cron leg is
  replaced by one flag on the gate's `rust` leg, and the
  `rust-branches` line folds into the main floor the way
  `python-branches` does.
- **A pgrx extension's coverage through `cargo llvm-cov --workspace`**
  — replaced (#1656, 2026-11-19). #917 put the extension into the rust
  leg so the floor would not omit a published crate, but an extension's
  functions run in the Postgres backend, which that run never collected
  from: measured on #1652, every extension line read uncovered (0 of 18
  on release-lab, 0 of 143 on edtf). The same suite built instrumented
  (`cargo llvm-cov show-env`, a target directory of its own, an
  absolute `LLVM_PROFILE_FILE`) writes backend profiles that survive
  pgrx's own `pg_ctl stop -m fast`: 14 of 18 and 143 of 143, within a
  second of the plain run cold and warm. So `test:pgrx` is the measured
  run where a repository holds a floor: each major prints
  `pgrx-pgNN <percent>` and holds the floor by itself, in its own gate
  job; the rust leg leaves the extension out; `coverage-measure.sh pgrx`
  gives `coverage:adopt` and the release path the same figures.
  Rejected, so they are not re-proposed: a second instrumented run of
  the suite beside the plain one (one run, the owner's ruling); one
  major standing for all (false the day an extension carries per-major
  code); merging the majors into one figure (profiles are per binary,
  and a union hides which major is under-tested); leaving the crate in
  the rust leg too (counted twice, once as zero). *Reopen:* a pgrx
  release whose test harness stops the server in a way no profile
  survives.
- **gocoverageplus for the Go branch figure** — skipped (#1546,
  2026-11-19), measured beside gobco on stele (the table under gobco's
  entry). It crashed on every stele profile under Go 1.27: its pinned
  `golang.org/x/tools` v0.26.0 cannot load the toolchain's packages
  (`internal error: package "encoding/base64" without types was imported
  from ".../internal/dsse"`), exit 1, no report. And what it calls a
  branch is one per `if` line, covered once the line runs, so a
  multi-condition statement is one branch (its own README): on the
  planted module it read 3/3, 100%, over an untaken `else`, an untaken
  `if` path and a half-taken `a && b`. That is block coverage, which the
  issue rejected as a branch figure. *Reopen:* a release that runs every
  stele package on the belt's Go and reports the planted `a && b` at
  condition level.
- **`lint:belt-shell` (shellcheck/shfmt over the belt's own task
  bodies)** — **this skip was revoked and the task built (#619,
  2026-08-20); the task is gone again since #2189, which moved task
  shell into files that `lint:shell` reads directly.** The entry stays
  here rather than being deleted, because the reasoning that skipped it
  belongs beside the reasoning that reversed it. The gap was stated
  correctly and remains the entry's value: `lint:toml` lints the
  *container* (taplo exits **0** on a task body containing an unclosed
  `[[`, a missing `fi` and
  `rm -rf $UNQUOTED` — a TOML string is a string under every
  configuration, so this was never a config gap); `lint:shell` selects
  with `shfmt --find`, which identifies by shebang or extension and
  returns zero hits for the file; `lint:shell-embedded` globs workflows
  and composite actions only; and `lint:bash-portability` reads the same
  two sources.
  What was wrong was the disposal — "building it would mean a third
  extractor … #392 deletes the need for all three". The port completed
  and the need did not go. #392 replaced the bash that made JUDGMENTS
  with `stele` lines; orchestration bodies were never in its scope,
  which its own boundary states ("not the belt"). 105 task bodies
  remain, they ARE the belt, and "a third extractor is evidence the
  layout is wrong" does not survive the question the org asks of any
  reach-shaped exception: the code did not move, so the argument bought
  nothing except the surface staying unlinted for another four months.
  The constraint list recorded here is exactly what the build then met,
  and every item held: strip tera `{% raw %}`; extract through a real
  TOML parse (two bodies use `"""` and carry `\\.` and `\\"`) with a
  separate line scan for anchors, since `tomllib` gives no line numbers;
  single-line `run =` forms that shfmt restructures into block form; and
  hand shellcheck its settings explicitly, because a
  discovered `.shellcheckrc` is not picked up for files written to a
  temp directory — first as literal flags, and since #696 as
  `--rcfile mise/shellcheckrc`, the same level from the one delivered
  definition and also immune to a `$HOME/.shellcheckrc`, which a temp
  path DOES reach. So was the disproved suspicion: shfmt and shellcheck do
  **not** conflict on unquoted `${var}` inside `[[ ]]`.
  Two of the numbers did not survive. The sampled `fix:input-forwarding`
  parse errors were the tera markers, as recorded — an extractor
  artefact, not a defect in the body. And 161 SC2312 was an artefact of
  modelling the wrong interpreter: mise runs a body as
  `bash -euo pipefail -c`, under which an assignment from a command
  substitution does not mask a failure at all. The honest count was 79.
  It is now 0, along with the SC2249 set, which closes #82 finding 2 on
  this surface rather than leaving it live.
- **cffconvert** — `CITATION.cff` validation. Not needed, and recorded
  now because the scaffold previously cited a verdict that was never
  made (#316): the file is generated — `fix:citation` renders it from
  `REUSE.toml`, `lint:citation` diffs the committed file against a
  fresh render — so the generator is its own validator, and a schema
  checker would only re-verify constants the generator wrote. *Reopen:*
  hand-authored CFF fields beyond `title`, or a consumer requiring CFF
  features the generator does not emit.
- **ClusterFuzzLite, refused (re-decided #1899, 2026-11-21).** For
  Rust and Go it drives the engines the belt already runs: libFuzzer
  through cargo-fuzz (`audit:fuzz`) and Go's native fuzzer
  (`audit:go-fuzz`). What it would add is a schedule and a corpus
  store, and the org now has both: #1897 keeps what a search finds as
  a reviewed pull request into the tracked corpus, and #1899 runs the
  search nightly, one runner per target on each Linux platform the
  repository names (#3910), five hours each (#3807). Its
  costs are unchanged: a Dockerfile on a Google-hosted base image
  (`gcr.io/oss-fuzz-base/base-builder:v1`, a floating tag), `gcr.io`
  egress and a Docker dependency
  ([`slsa-reference.md`](slsa-reference.md)). A 24-hour comparison
  run against the belt's task was rejected: both sides run the same
  engine, so it would measure only that more time finds more.
  *Reopen:* a Rust or Go engine or sanitizer ClusterFuzzLite runs that
  the belt cannot.
- **harden-runner** — retracted deliberately after measured breakage;
  required by nothing the org targets; the full argument lives in
  [`release.md`](release.md) ("No runner-hardening agent"). *Reopen:*
  SLSA promotes hermeticity into an actual level — and then derive
  allowlists from audit data, never by construction.
- **gittuf** — v1.2 names it explicitly as an implementation route for
  Identity Management and Protected Named References, and the verdict
  survives that: it substitutes for the ruleset half the org already
  satisfies platform-anchored, **emits no source VSAs** (so it could
  never have moved the level), and its self-held threshold keys
  reintroduce the key custody the keyless design removed — a threshold
  root with one maintainer is a threshold of one
  ([`slsa-reference.md`](slsa-reference.md)). *Reopen:* a second
  maintainer AND a platform-compromise threat model above the org's
  risk line.
- **slsa-github-generator** — deprecated upstream as of 2026-08-07;
  never adopted; the signer split provides the property it existed
  for.
- **upstream `source-tool`** — stood up and proven in the lab, parked
  on four upstream defects, ultimately not adopted as issuer: the org
  built its own emitter (#207). Lives on as a *candidate cross-check*
  of our VSAs, never their issuer — watched as #199.
- **ty, for Python type checking** (#1604, 2026-11-19) — the owner's
  first choice, measured against mypy and pyright (the mypy entry under
  Adopted holds the table). It passes every belt prior: `aqua:`,
  sha256 per asset and a verified GitHub attestation, every one of its
  150 rules holdable at error, a missing or unparsable config refused
  (exit 2), an unknown rule name red (exit 1), `--config-file`
  replacing discovery, and a ruleless or unused `# ty: ignore` red. It
  reports 1 of the 14 wrong-type bugs, because it follows the gradual
  guarantee: an `Any` is never reported where it is used, and no rule
  refuses one. It is also ten times faster. *Reopen:* a ty rule that
  refuses `Any` at a use site (or an explicit `Any`), measured against
  the same 14 pre-fix helpers.
- **pyright, for Python type checking** (#1604) — 8 of the 14
  wrong-type bugs at `strict` with every rule it leaves off turned on,
  and it reports *Unknown* but never explicit `Any`, so `json.loads`
  goes unseen unless the parameter was a bare `dict`. It also fails
  the install prior: it is an npm package, the belt carries no Node
  (tsc is native), and the PyPI wrapper downloads Node and pyright at
  run time. *Reopen:* a native, checksummed pyright release.
- **The gate's guess at a repository's own tools** (#1410, #1785) —
  `belt/gate_tools.py` reads a repository's own task bodies with a
  regex to see which belt tools they call, and disables the rest; a
  call it misses is "command not found" in that repository's gate.
  The design that removes the guess is mise's `lazy` tools: the
  conditional belt tools pinned `lazy`, the table still installing
  what the tree needs by name, and anything it did not predict
  installed the first time something runs it. Probed 2026-11-20 on
  mise 2026.11.8 in a scratch config: a bare `mise install` skips a
  lazy tool; two tasks calling one for the first time at once both
  pass (one installs, the other waits on the install lock); a call
  through a Python `subprocess` or `xargs … bash -c` installs it; a
  lazy `pipx:` tool installs its lazy `uv` first; with no network
  the first use fails by name; under `MISE_LOCKED=1` a tool outside
  the lockfile is refused; and `MISE_TASK_RUN_AUTO_INSTALL=false`
  does not turn it off. Not built, because nothing it fixes has
  happened: the guess is needed in two repositories and no miss is
  recorded, an unpredicted tool would download on every run outside
  the tool cache, a developer's bare `mise install` would stop
  installing those tools, and #1410 refused first-use installs as
  the main path. Dropping the table as well is worse: the tool cache
  is saved before the gate runs and shared by its three legs, so it
  would need a save after the run and a key per leg, and a tool a
  tree starts using would download on every run until the belt's
  lockfile changed, the shape #1414 fixed. *Reopen:* a repository's
  gate red on a belt tool its own task calls and the guess did not
  see. *Removed by #2884 (2026-12-22):* the gate installs the whole
  belt, because the guess and its table had been wrong or blind five
  times (#2717 met the reopen condition) and saved little: every belt
  tool installs from nothing in 13 s. *Settled by #3460 (2026-12-28):*
  a job installs by running its task, and the task names its
  environments in its own header, so nothing guesses. The save after the
  run and the key for each row, refused above, are what that takes, and a
  row's cache is keyed on the locks, so a new tool names a new entry.
- **vulture, for Python defined and never called** (#1831,
  2026-11-20) — counted with vulture 2.14 at `origin/main` `cfcffe29`
  over the canon's 269 tracked `.py`. With the test files in: 798
  hits, every one at 60% confidence and every one in a test file, 787
  of them `unittest` classes and `test_*` methods the framework calls,
  none in the 76 helpers. Over the 76 helpers alone, so a name only
  tests call shows: 8 hits. Two were names only tests called, a
  one-line wrapper over `biome_config.declaration` and
  `gate_tools.python_calls` (21 lines), and #1831 removed them; the
  six left are test support (`call_names.qualifier`,
  `hermetic.call_main`), fixture text three
  test files share (`exit_trap.BASH_GUARD`), a field one test reads
  (`embedded_shell.Run.commented`) and framework overrides
  (`shortDescription`, `redirect_request`). Not a `lint:` task: it
  rates every unused function, class and method at 60% by design, so
  a name a framework calls looks the same to it as a dead one, and
  its two ways to excuse a name — a file of names per repository, or
  a `# noqa: V103` comment the delivered ruff config refuses twice
  (`noqa-comments`, `unknown-rule-in-suppression-comment`) unless
  `V` is declared external — are each a list of exceptions every
  repository keeps,
  which the belt does not carry. It does treat `__all__` as use, so a
  library's declared API is not the objection. Not an `audit:`
  either: an audit red on six names it cannot be told about is red
  for ever. `deadcode` 2.6.2 is worse on the same 76 files: 48 of its
  54 hits are "commented out code" (DC12) in a tree that passes
  ruff's `ERA001`. And scanning with the tests in makes a helper only
  tests call alive by definition, the one case worth finding.
  *Reopen:* a release that tells a framework-called name from a dead
  one without a per-repository list.

## Watched, as filed issues

The trigger lives on the issue, not duplicated here:
[#124](https://github.com/monumental-archive/.github/issues/124)
(GUAC — blast-radius insufficiency, not time),
[#125](https://github.com/monumental-archive/.github/issues/125)
(BuildEnv L2+ — GitHub shipping runner attestation),
[#126](https://github.com/monumental-archive/.github/issues/126)
(Source L4 — a second maintainer, nothing else),
[#168](https://github.com/monumental-archive/.github/issues/168)
(PVTR — recurring Baseline drift),
[#199](https://github.com/monumental-archive/.github/issues/199)
(source-tool as cross-check).

## Neither adopted nor skipped: unreachable

- **`SLSA_BUILD_REPRODUCED`** — requires provenance from two or more
  independently operated build platforms. `repro-check` rebuilds on
  the same platform *by design* (skew-proofing is what makes a
  mismatch mean nondeterminism), so this architecture cannot earn the
  property and nothing here may ever label it so
  ([`slsa-reference.md`](slsa-reference.md)). Recorded as unreachable
  rather than watched: no trigger short of a second build platform
  changes it, and that would be an architecture decision, not a tool
  adoption.
- **`SLSA_SOURCE_TWO_PARTY_REVIEWED`** — headcount-blocked, the Source
  L4 boundary; watched via #126 rather than here.

## The bash-shaped exceptions after the port (#398, closed 2026-08-19)

The port's close-out asked, of every suppression whose stated reason
was bash: does the reason still hold? Measured against this tree, item
by item. The in-scope test was #398's own: an exception survives only
if its reason is about the rule, never about reach.

- **`SHELLCHECK_EXCLUDE` (belt/embedded_shell.py) — kept, reason
  re-measured live.** The premise "no shell in `run:` blocks" did not
  arrive: 98 multi-line `run:` blocks remain in the canon's workflows,
  deliberately — the port moved *logic* to stele and left
  *orchestration* here (the scope boundary in stele's charter: step
  bodies became one `stele <verb>` line where a verb exists; staging,
  artifact plumbing and commit points are workflow orchestration and
  stay). Every excluded code is an artefact of `${{ }}` substitution
  or step `env:` supply, which that orchestration still exhibits.
- **yamllint `indentation.check-multi-line-strings` — stays false**,
  same measurement: the multi-line `run:` blocks it would misjudge
  still exist.
- **`lint:shell-embedded` — kept as is.** The #398 inversion (assert
  every `run:` block is a single line) presumed an end state the org
  decided against; asserting it would red the canon's own publish
  workflow. The task still lints a live surface.
- **`lint:bash-portability` — already gone**; nothing to decide.
- **The `set -e` class (#82 finding 2) — narrowed, not closed.** Task
  bodies that became one `stele` line return real errors; multi-line
  orchestration bodies remain and carry their own guards. The mise
  `shell =` cure stays refused for the reason recorded at #82.
- **Coverage ceiling — resolved by relocation**; the kcov entry above
  carries it.
- **git-cliff — already retired**; `release:preview` runs
  `stele derive version`, `cliff.toml` markers are gone.
- **`security/workflow-permissions.py` — ported and deleted**
  (2026-08-20). This entry previously recorded it as kept, on the
  grounds that porting the caller/callee join was a stele change and
  stele's port was closed. It was reopened as stele#148 with its own
  justification — the join is evidence-layer logic by the port's own
  test — and `stele assert permissions` replaced the 437-line script
  whole, with the three org literals it carried becoming the assert
  policy's `permissions` section. Ruff stays: see the entry above.

## The belt's blind spot is repositories unlike itself (2026-08-24)

Not a tool verdict but a coverage one, recorded here because it is the
standing reason a green canon gate is weaker evidence than it looks.

Four defects closed in three days — #860, #892, #905, #911 — were one
finding wearing four costumes: **each existed only outside the tree the
belt is developed in.** The canon tracks markdown and shell, so
`fix:markdown` and `fix:shell` never met an empty file list. It tracks
no `Cargo.toml`, so `fix:rust` never met its own formatter's output.
It has a level stub and a complete `REUSE.toml`, so `derive-badges.sh`
and `citation.sh` never met an absent field. Every one of them was
green here and broken in a consumer, and none was visible to reading —
each needed a repository shaped differently from this one.

`lint:scaffold-assembly` (#877) exists to shrink exactly this, and it
does: it assembles a repository from `scaffold/` and runs the org's own
fixers and gate over it, which is how two of the four were found. The
residual it cannot reach is worth naming, because its green is
otherwise easy to over-read:

- **Toolchain legs it does not pin.** The belt pins no `rust` or `go`,
  so the assembled repository never exercises those tasks. #892 lived
  there and the check prints that exclusion on every run.
- **Helper inputs the scaffold deliberately does not carry.**
  `REUSE.toml.stub` is declined by the assembly on purpose (its holes
  are the licence identity only the repo can choose, #214), and its
  workflows are the six tables of `scaffold/.github/canon.toml`, none of
  which mints a DOI. So `fix:citation` returns at its first guard
  (#3886) and #911's three sites were never entered, and no level stub
  reaches the badge derivation (#905).
- **Shapes a stub cannot have.** A repo with a Cargo workspace whose
  Rust is not yet canonical, a repo with no level stub, a repo whose
  `REUSE.toml` is half-filled — these are states of a real consumer
  mid-conformance, not of a freshly assembled scaffold.

So the honest reading: the assembly proves the scaffold is *runnable*,
not that the belt is *correct on every consumer*. The complement is
what actually found the other two — run the belt against real consumer
clones (`edtf`, `iiif-server`) with the belt redirected at the branch,
in both directions, before believing a fixer works. No check currently
does that automatically, and standing one up would need those repos'
trees at gate time, which is the reason it does not exist rather than
an oversight.
